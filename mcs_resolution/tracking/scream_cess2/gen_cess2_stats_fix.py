#!/usr/bin/env python
"""
gen_cess2_stats_fix.py: write (and, with --submit, submit) the job that repeats the MCS statistics of the P0K run with the two bug fixes of December 2026
(PyFLEXTRKR branch perf-workflow: speed filter 7ff4d53, periodic boundary 53152db), into a folder of its own.

The steps matchpf, robustmcs, speed and dense_netcdf are run again from the existing files of the run (/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs): the new root has links to its cloudid
files, its pixel-level files and its Tb statistics (mcs_tracks_*.rows), which these steps only read, and a real stats/ folder for the new statistics. The run itself, its copies on CFS and HPSS
and the combined Parquet files are not touched; check_cess2_stats_fix.py compares old and new, and a swap is a separate decision.

Outputs:
    <root>/stats/mcs_tracks_{pf,robust,final}_<dates>.rows, mcs_tracks_final_<dates>.nc
    <root>/campaign/     config, Slurm script, logs/

Example:
    python gen_cess2_stats_fix.py --code-dir /pscratch/sd/f/feng045/tbpf_code_<commit> --submit
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import subprocess
import sys

import yaml

OLD = "/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs"
NEW = "/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs_stats_fix_202612"
DATES = "20190803.0000_20210306.0000"
STEPS = ("matchpf", "robustmcs", "speed", "dense_netcdf")


def link(source, target):
    """Make a link, keep one that is already right, stop if something else has the name.

    Args:
        source: existing file or folder.
        target: name of the link.

    Raises:
        SystemExit: the source does not exist or the name is taken.
    """
    if not os.path.exists(source):
        raise SystemExit(f"ERROR: {source} does not exist")
    if os.path.islink(target) and os.readlink(target) == source:
        return
    if os.path.lexists(target):
        raise SystemExit(f"ERROR: {target} exists already")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    os.symlink(source, target)


def main(argv=None):
    """Write the folder, the config and the script, and submit if asked; returns the exit code."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--code-dir", required=True, help="pinned PyFLEXTRKR checkout with the fixes")
    p.add_argument("--root", default=NEW, help="new root (default: %(default)s)")
    p.add_argument("--nodes", type=int, default=4, help="nodes of the job (default: %(default)s)")
    p.add_argument("--time", default="02:00:00", help="wall time (default: %(default)s)")
    p.add_argument("--submit", action="store_true", help="submit the job (default: only write the files)")
    args = p.parse_args(argv)
    campaign = os.path.join(args.root, "campaign")
    os.makedirs(os.path.join(campaign, "logs"), exist_ok=True)
    # The inputs of the steps, as links
    link(f"{OLD}/tracking/campaign_201908_202103", f"{args.root}/tracking/campaign_201908_202103")
    link(f"{OLD}/mcstracking/{DATES}", f"{args.root}/mcstracking/{DATES}")
    for name in (f"mcs_tracks_{DATES}.rows", "grid_area_from_latlon.nc"):
        link(f"{OLD}/stats/{name}", f"{args.root}/stats/{name}")
    # The config of the run with the other root and only the steps of the repair
    with open(glob.glob(f"{OLD}/campaign/config_*_stats201908_202103.yml")[0]) as f:
        text = f.read()
    sys.path.insert(0, os.path.join(args.code_dir, "config"))
    import generate_tbpf_mcstracking_scripts as gen

    for key in [k for k in yaml.safe_load(text) if k.startswith("run_") and k != "run_parallel"]:
        text = gen.set_key(text, key, key[4:] in STEPS)
    for key, value in (("root_path", args.root + "/"), ("step_profile_dir", f"{args.root}/profile/stats_fix")):
        text = gen.set_key(text, key, value)
    config = os.path.join(campaign, "config_stats_fix.yml")
    with open(config, "w") as f:
        f.write(text)
    # The multi-node Slurm template of the pinned code, without the links and the stitching of a campaign
    with open(gen.SLURM_STATS_TEMPLATE) as f:
        script = gen.slurm_script(f.read(), {
            "ACCOUNT": "m1867", "QOS": "regular", "JOB_NAME": "cess2_stats_fix", "WALLCLOCK": args.time, "MAIL_LINES": "",
            "PYTHON_ENV": gen.DEFAULT_PYTHON_ENV, "ENV_LINES": gen.pin_code_lines(True), "PRELUDE": "", "NODES": args.nodes, "WORKERS_PER_NODE": 64,
            "WORKER_MEMORY": "7GB", "CPUS_PER_WORKER": gen.CPUS_PER_WORKER, "CONFIG": config,
            "RUN_SCRIPT": os.path.join(gen.RUNSCRIPT_DIR, gen.DEFAULT_RUN_SCRIPT)})
    path = os.path.join(campaign, "slurm_stats_fix.sh")
    with open(path, "w") as f:
        f.write(script)
    # The code that the job imports must be the checkout that was asked for
    if not re.search(rf"PYTHONPATH={re.escape(os.path.abspath(args.code_dir))}\$", script):
        raise SystemExit("ERROR: the script does not pin the code folder")
    print(f"files in {campaign}")
    if args.submit:
        print(subprocess.run(["sbatch", path], cwd=campaign, check=True, capture_output=True, text=True).stdout.strip())
    else:
        print(f"nothing submitted (add --submit, or: cd {campaign} && sbatch {os.path.basename(path)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
