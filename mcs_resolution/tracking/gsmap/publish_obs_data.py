#!/usr/bin/env python
"""Copy the data of the two observations (IMERGv7 and GSMaPv8, 2010-2020) that the evaluation notebooks read from pscratch to CFS, and check the copy.

The lists of ``files_of`` are also the content of the two ``analysis_stats_2010_2020.tar`` HPSS archives (``hpss/hpss_gsmap_backup.py``).

Usage:
  python publish_obs_data.py list                      # the files of both data sets, their number and size
  python publish_obs_data.py copy                      # copy to CFS; a file that is there with another size stops the run (nothing is overwritten)
  python publish_obs_data.py verify --workers 32       # sha256 of every source and its copy (use a compute node)
"""

from __future__ import annotations

import argparse
import grp
import hashlib
import os
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

CFS_ROOT = "/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal"                      # every destination is below this folder
IMERG_PRODUCTS = "/pscratch/sd/f/feng045/gsmap_review/imergv7_2010_2020"       # combined Parquet and climatology of IMERGv7 2010-2020
CACHE = "/pscratch/sd/f/feng045/gsmap_review/cache"                            # zonal-mean band caches of the rain-map notebook
GSMAP = "/pscratch/sd/w/wcmca1/GSMaP/mcs_tbpf"                                 # GSMaPv8 tracking outputs
RAINHIST = "/pscratch/sd/f/feng045/mcs_rainhist"                               # 1 degree rain-rate histograms
ENV = "/pscratch/sd/f/feng045/mcs_env"                                         # environment along the MCS tracks
GROUP = "m1867"                                                                # group of the new folders and files, as their neighbors
YEARS = range(2010, 2021)
DATASETS = ("imergv7", "gsmapv8")
# number of files of every data set: a different number means that a source is incomplete
EXPECTED_FILES = {"imergv7": 151, "gsmapv8": 285}


def _rainhist_files(name: str) -> list[tuple[str, str]]:
    """The histogram files of one rainrate_hist data set: the combined file, the monthly files and the run reports (not the temporary folder).

    Args:
        name: data set name of rainrate_hist (OBS_2010_2020 or GSMaP).

    Returns:
        list of (source path, destination relative to CFS_ROOT)."""
    source = Path(RAINHIST) / name
    paths = sorted(source.glob("rainrate_hist_*.nc")) + sorted(source.glob("partial/*")) + sorted(source.glob("_reports/*"))
    return [(str(p), f"mcs_rainhist/{name}/{p.relative_to(source)}") for p in paths if p.is_file()]


def _env_files(name: str) -> list[tuple[str, str]]:
    """The yearly environment files of one source of mcs_environment and its combined file of 2010-2020.

    Args:
        name: source name (OBS_2010_2020 or GSMaP).

    Returns:
        list of (source path, destination relative to CFS_ROOT)."""
    names = [f"mcs_env_{name}_{year}.parquet" for year in YEARS] + [f"mcs_env_{name}_tropics_2010_2020.parquet"]
    return [(f"{ENV}/{name}/{n}", f"mcs_env/{name}/{n}") for n in names]


def files_of(dataset: str) -> list[tuple[str, str]]:
    """The files of one observation data set.

    Args:
        dataset: "imergv7" or "gsmapv8".

    Returns:
        list of (source path, destination relative to CFS_ROOT), in a fixed order."""
    combined = [f"mcs_tracks_final_combined_{region}_2010_2020.parquet" for region in ("tropics", "global")]
    climo = "mcs_rainmap_monthly_climo_201001_202012.nc"
    cache = "obs_zonal_annual_2010_2020_ANN.nc"
    if dataset == "imergv7":
        # IMERGv7: beside the 2007-2017 files of the same kinds (new names); its monthly rain maps are on CFS already (wcm_shr)
        files = [(f"{IMERG_PRODUCTS}/stats/{n}", f"mcs_global_v3/MCSMIP/stats/{n}") for n in combined]
        files += [(f"{IMERG_PRODUCTS}/monthly/{climo}", f"mcs_global_v3/MCSMIP/monthly/{climo}"),
                  (f"{CACHE}/imergv7_zonal_annual_2010_2020_ANN.nc", f"mcs_global_v3/{cache}")]
        return files + _rainhist_files("OBS_2010_2020") + _env_files("OBS_2010_2020")
    if dataset == "gsmapv8":
        # GSMaPv8: a folder of its own; the monthly rain maps are needed for the interannual band of the rain-map notebook
        files = [(f"{GSMAP}/stats/{n}", f"mcs_global_gsmapv8/MCSMIP/stats/{n}") for n in combined]
        maps = [climo] + [f"mcs_rainmap_{year}{month:02d}.nc" for year in YEARS for month in range(1, 13)]
        files += [(f"{GSMAP}/monthly/{n}", f"mcs_global_gsmapv8/MCSMIP/monthly/{n}") for n in maps]
        files += [(f"{CACHE}/gsmap_zonal_annual_2010_2020_ANN.nc", f"mcs_global_gsmapv8/{cache}")]
        return files + _rainhist_files("GSMaP") + _env_files("GSMaP")
    raise ValueError(f"unknown data set {dataset!r} (one of {DATASETS})")


def check_sources() -> dict[str, list[tuple[str, str]]]:
    """The lists of both data sets after checking that every source file exists, that the numbers are the expected ones and that no destination occurs twice.

    Returns:
        dict data set -> list of (source, destination).

    Raises:
        SystemExit: a source is missing, a number differs or two files have the same destination."""
    lists = {d: files_of(d) for d in DATASETS}
    # Loop over the data sets: every source must be there (links are followed) and the number must be the expected one
    for dataset, files in lists.items():
        missing = [s for s, _ in files if not os.path.isfile(s)]
        if missing:
            sys.exit(f"{dataset}: {len(missing)} source files are missing, first: {missing[:3]}")
        if len(files) != EXPECTED_FILES[dataset]:
            sys.exit(f"{dataset}: {len(files)} files, expected {EXPECTED_FILES[dataset]}")
    destinations = [d for files in lists.values() for _, d in files]
    if len(set(destinations)) != len(destinations):
        sys.exit("two source files have the same destination")
    return lists


def _make_dirs(folder: Path, gid: int) -> None:
    """Make ``folder`` and the missing parents below CFS_ROOT with group ``gid``, group read / write and the set-group-id bit."""
    missing = []
    while not folder.exists():
        missing.append(folder)
        folder = folder.parent
    # from the outermost missing folder inwards
    for new in reversed(missing):
        new.mkdir()
        os.chown(new, -1, gid)
        os.chmod(new, 0o2770)


def copy_files(lists: dict[str, list[tuple[str, str]]]) -> None:
    """Copy every file to CFS. A destination that exists with the size of its source is left alone; one with another size stops the run before any copy.

    Args:
        lists: the output of check_sources."""
    pairs = [(s, Path(CFS_ROOT) / d) for files in lists.values() for s, d in files]
    different = [str(d) for s, d in pairs if d.exists() and d.stat().st_size != os.path.getsize(s)]
    if different:
        sys.exit(f"{len(different)} files exist on CFS with another size, nothing was copied: {different[:3]}")
    gid = grp.getgrnam(GROUP).gr_gid
    copied = 0
    # Loop over the files: copy into a temporary name and rename, so that an interrupted run leaves no partial file under a final name
    for source, dest in pairs:
        if dest.exists():
            continue
        _make_dirs(dest.parent, gid)
        part = dest.with_name(dest.name + ".part")
        shutil.copyfile(source, part)                                  # follows the links of the GSMaP monthly folder
        info = os.stat(source)
        os.utime(part, (info.st_atime, info.st_mtime))
        os.chown(part, -1, gid)
        os.chmod(part, 0o660)
        part.rename(dest)
        copied += 1
    print(f"copied {copied} files, {len(pairs) - copied} were there already")


def sha256(path: str) -> str:
    """The sha256 checksum of a file (read in blocks of 16 MB)."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        # one block at a time, so that large files do not need memory
        for block in iter(lambda: handle.read(16 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def compare(pair: tuple[str, str]) -> tuple[str, str, bool]:
    """Checksums of one source and its copy: (destination relative to CFS_ROOT, sha256 of the source, copy equal to source)."""
    source, relative = pair
    target = os.path.join(CFS_ROOT, relative)
    ours = sha256(source)
    return relative, ours, os.path.isfile(target) and sha256(target) == ours


def verify_files(lists: dict[str, list[tuple[str, str]]], workers: int, out: str | None) -> int:
    """Compare every copy with its source by sha256.

    Args:
        lists: the output of check_sources.
        workers: parallel processes.
        out: file that gets one line "<sha256>  <path relative to CFS_ROOT>" per file (None: not written).

    Returns:
        number of files that differ or are missing."""
    pairs = [p for files in lists.values() for p in files]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(compare, pairs))
    bad = [r for r in results if not r[2]]
    if out:
        Path(out).write_text("".join(f"{digest}  {relative}\n" for relative, digest, _ in results))
    print(f"{len(results)} files compared, {len(results) - len(bad)} identical, {len(bad)} differ or are missing")
    # the first differences, if any
    for relative, _, _ in bad[:10]:
        print("  DIFFERS:", relative)
    return len(bad)


def main(argv: list[str] | None = None) -> int:
    """Command line: list, copy or verify (see the module docstring). Returns the exit status."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("list", "copy", "verify"))
    parser.add_argument("--workers", type=int, default=8, help="processes of verify (default 8)")
    parser.add_argument("--checksums", help="verify: write the sha256 of every file to this file")
    args = parser.parse_args(argv)
    lists = check_sources()
    if args.action == "list":
        # one line per data set and destination folder
        for dataset, files in lists.items():
            total = sum(os.path.getsize(s) for s, _ in files)
            print(f"{dataset}: {len(files)} files, {total / 1e9:.2f} GB")
            folders: dict[str, int] = {}
            for _, relative in files:
                folders[os.path.dirname(relative)] = folders.get(os.path.dirname(relative), 0) + 1
            for folder, number in sorted(folders.items()):
                print(f"   {number:4d}  {CFS_ROOT}/{folder}/")
        return 0
    if args.action == "copy":
        copy_files(lists)
        return 0
    return 1 if verify_files(lists, args.workers, args.checksums) else 0


if __name__ == "__main__":
    sys.exit(main())
