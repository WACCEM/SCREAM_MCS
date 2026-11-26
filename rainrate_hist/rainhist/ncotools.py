"""NCO / ESMF helpers: finding the programs, running them, worker counts, building a weight file, reading one.

``find_tool``, ``run_tool``, ``node_kind``, ``physical_cores``, ``memory_gb``, ``default_workers`` and ``read_map`` are copied from
``mcs_environment/monthly/envmonthly/ncotools.py`` (itself copied from ``e3sm_polun/regrid/remap_e3sm.py``) so that this folder does not depend on
another one. ``ncremap`` is a script that calls ``ncks`` by name, so the folder of the program is put first on PATH, and stdin is closed because
ncremap otherwise waits for EOF on a piped stdin.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import netCDF4
import numpy as np

# E3SM-unified's NCO / ESMF programs (the folder the other NERSC remap scripts of this project use)
DEFAULT_NCO_BIN = "/global/common/software/e3sm/anaconda_envs/e3smu_1_13_0/pm-cpu/pixi_login/.pixi/envs/default/bin"
# Native libraries must not start thread teams in every worker; HDF5 file locks fail on some Lustre mounts
ESMF_METHODS = ("conserve", "esmfaave", "aave", "neareststod", "nearestdtos", "bilinear", "esmfbilin", "patch")
THREAD_ENV = {"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "NUMEXPR_NUM_THREADS": "1",
              "HDF5_USE_FILE_LOCKING": "FALSE", "TERM": "dumb"}


def find_tool(name, nco_bin=DEFAULT_NCO_BIN):
    """Path of an NCO / ESMF program.

    Args:
        name: program name, for example ``"ncremap"``.
        nco_bin: folder searched first (default: E3SM-unified bin); PATH is the second choice.

    Returns:
        full path (str). Raises ``FileNotFoundError`` with a hint when the program is nowhere.
    """
    # The configured folder first, then PATH
    cand = Path(nco_bin) / name
    if cand.exists():
        return str(cand)
    found = shutil.which(name)
    if not found:
        raise FileNotFoundError(f"{name} not found in {nco_bin} or on PATH (on NERSC use the E3SM-unified bin folder)")
    return found


def run_tool(cmd, env_extra=None, cwd=None):
    """Run one command with stdin closed and its own folder first on PATH.

    Args:
        cmd: list of command words (the first is the full path of the program).
        env_extra: dictionary of extra environment variables (default None).
        cwd: working directory (default None = current).

    Returns:
        stdout (str). Raises ``RuntimeError`` with the tail of the output when the exit code is not zero.
    """
    # The environment: thread limits, and the program's folder first on PATH (ncremap calls ncks by name)
    env = dict(os.environ, **THREAD_ENV, **(env_extra or {}))
    env["PATH"] = str(Path(cmd[0]).resolve().parent) + os.pathsep + env.get("PATH", "")
    proc = subprocess.run([str(c) for c in cmd], stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env,
                          cwd=str(cwd) if cwd else None)
    if proc.returncode != 0:
        raise RuntimeError(f"{Path(cmd[0]).name} failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()[-1200:]}")
    return proc.stdout or ""


def nco_version(nco_bin=DEFAULT_NCO_BIN):
    """Version line of ``ncks`` (for the file history), or ``"unknown"`` when it cannot be run."""
    try:
        out = subprocess.run([find_tool("ncks", nco_bin), "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        text = (out.stdout + out.stderr).strip().splitlines()
        return text[0].strip() if text else "unknown"
    except (OSError, FileNotFoundError):
        return "unknown"


def node_kind():
    """``"compute"`` inside a Slurm allocation, else ``"login"`` (a shared login node: keep heavy work off it)."""
    return "compute" if "SLURM_JOB_ID" in os.environ else "login"


def physical_cores():
    """Physical cores this process may use (logical CPUs of the affinity mask divided by the SMT width)."""
    # Logical CPUs of the affinity mask
    try:
        logical = len(os.sched_getaffinity(0))
    except AttributeError:
        logical = os.cpu_count() or 1
    # SMT width from the sibling list of cpu0
    try:
        siblings = Path("/sys/devices/system/cpu/cpu0/topology/thread_siblings_list").read_text().strip()
        width = sum((int(p.split("-")[1]) - int(p.split("-")[0]) + 1) if "-" in p else 1 for p in siblings.split(","))
        return max(logical // max(width, 1), 1)
    except (OSError, ValueError, IndexError):
        return logical


def memory_gb():
    """Memory this job may use in GB: the Slurm allocation if given, else the total of the machine (an exclusive node)."""
    env = os.environ
    if env.get("SLURM_MEM_PER_NODE", "").isdigit():
        return int(env["SLURM_MEM_PER_NODE"]) / 1024.0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) / 1024.0 / 1024.0
    except OSError:
        pass
    return 8.0


def default_workers(gb_per_worker=2.0):
    """Worker processes from cores and memory: ``min(cores, 0.8 * memory / gb_per_worker)``, at most 4 on a login node.

    Args:
        gb_per_worker: memory one worker needs in GB (default 2.0).

    Returns:
        number of workers (int >= 1).
    """
    n = max(1, min(physical_cores(), int(0.8 * memory_gb() / max(gb_per_worker, 0.1))))
    return min(n, 4) if node_kind() == "login" else n


def make_weights(src_scrip, dst_scrip, map_out, method, options, nco_bin=DEFAULT_NCO_BIN, overwrite=False):
    """Build an ESMF weight file from two SCRIP grid files with ``ncremap`` (ESMF_RegridWeightGen underneath, serial).

    Args:
        src_scrip, dst_scrip: SCRIP files of the source and the destination grid.
        map_out: weight file to write (written under a temporary name and renamed when complete).
        method: ncremap algorithm name: ``"ncoaave"`` (NCO area average), ``"traave"`` (TempestRemap) or an ESMF method (``"conserve"``,
            ``"neareststod"``, ``"bilinear"``).
        options: ESMF_RegridWeightGen options passed with ``-W`` (replace ncremap's own defaults); used for the ESMF methods only.
        nco_bin: folder of the NCO programs.
        overwrite: False (default) keeps an existing file; True rebuilds it.

    Returns:
        path of the weight file (str).
    """
    map_out = Path(map_out)
    if map_out.exists() and not overwrite:
        return str(map_out)
    map_out.parent.mkdir(parents=True, exist_ok=True)
    part = map_out.with_name("." + map_out.name + ".part")
    try:
        # ESMF drops PET log files into the working directory: run it in a temporary one
        with tempfile.TemporaryDirectory(dir=map_out.parent, prefix=".weights_") as tmp:
            cmd = [find_tool("ncremap", nco_bin), "--no_stdin", "-a", method, "-s", str(Path(src_scrip).resolve()),
                   "-g", str(Path(dst_scrip).resolve()), "-m", str(part), "--devnull=No"]
            if method in ESMF_METHODS:
                cmd += ["-W", options]
            run_tool(cmd, env_extra={"TMPDIR": tmp}, cwd=tmp)
        os.replace(part, map_out)
    finally:
        if part.exists():
            part.unlink()
    return str(map_out)


def read_map(path):
    """Weights of a map file as numpy arrays.

    Args:
        path: ESMF weight file.

    Returns:
        dict with ``row`` (destination cell) and ``col`` (source cell) as 0-based indices, ``S`` weights, ``frac_b`` (destination cell
        coverage), and the sizes ``n_a`` (source cells) and ``n_b`` (destination cells).
    """
    with netCDF4.Dataset(path) as m:
        return {"row": np.asarray(m["row"][:], dtype=np.int64) - 1, "col": np.asarray(m["col"][:], dtype=np.int64) - 1,
                "S": np.asarray(m["S"][:], dtype=np.float64), "frac_b": np.asarray(m["frac_b"][:], dtype=np.float64),
                "n_a": len(m.dimensions["n_a"]), "n_b": len(m.dimensions["n_b"])}
