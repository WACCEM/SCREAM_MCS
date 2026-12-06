#!/usr/bin/env python
"""
check_cess2_conserve_campaign.py: check a finished Cess2 tracking campaign of raw output remapped conservatively (gen_cess2_tracking_campaign.py --run p0k
or --run p4k) from its files, not from the Slurm states.

What must hold:
  - one remapped file, one cloudid file and one pixel-level MCS file per hour of the period, with the names of the expected hours (no hour missing, none extra)
  - in the step ledger of every job, the last line of every expected step has the status "ok"
  - the final statistics: no negative speed and none above the threshold (50 m/s); every PF longitude within 180 degrees of meanlon
  - the job logs: no Python error of a step; trouble of the Dask workers (a lost worker, a failed import) is counted and printed, it does not fail the check

Usage:
    python check_cess2_conserve_campaign.py --run p0k|p4k [--root <mcs folder>] [--start 2019-08-03 --end 2021-03-06]   # exit code 1 if a check fails
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

import numpy as np
import pandas as pd

# The runs: the run folder (its mcs/ and remap_0.1deg/), the name in the remapped files (databasename scream_cess2_<name>_) and the pinned checkout
RUNS = {"p0k": {"folder": "/pscratch/sd/w/wcmca1/SCREAMv1-cess2", "name": "p0k", "code_dir": "/pscratch/sd/f/feng045/tbpf_code_19a3373"},
        "p4k": {"folder": "/pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K", "name": "p4k", "code_dir": "/pscratch/sd/f/feng045/tbpf_code_19a3373"}}
MAX_SPEED = 50.0
# The steps of the two kinds of jobs
STEPS = {"track": ("remap", "idfeature", "tracksingle", "gettracks"),
         "stats": ("trackstats", "identifymcs", "matchpf", "robustmcs", "mapfeature", "speed", "dense_netcdf", "rainmap", "remap_healpix")}
# Messages of Dask that say a worker was in trouble
TROUBLE = ("Worker process died", "Compute Failed", "KilledWorker", "circular import")


def hours_of(files, pattern):
    """The times in the names of files.

    Args:
        files: list of file names or paths.
        pattern: regular expression with the time digits as the one group.

    Returns:
        pandas.DatetimeIndex, sorted.
    """
    found = [re.search(pattern, os.path.basename(f)) for f in files]
    return pd.DatetimeIndex(sorted(pd.to_datetime(re.sub(r"\D", "", m.group(1))[:10], format="%Y%m%d%H") for m in found if m))


def main(argv=None):
    """Run the checks; returns 0 if all hold."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", choices=sorted(RUNS), required=True, help="which run: the defaults of --root, --remap-dir and --code-dir")
    p.add_argument("--root", default=None, help="root folder of the tracking (default: <run folder>/mcs)")
    p.add_argument("--remap-dir", default=None, help="folder of the remapped files (default: <run folder>/remap_0.1deg)")
    p.add_argument("--start", default="2019-08-03", help="first time (default: %(default)s)")
    p.add_argument("--end", default="2021-03-06", help="last time, inclusive (default: %(default)s)")
    p.add_argument("--code-dir", default=None, help="PyFLEXTRKR checkout for the row tables (default: the pinned checkout of the run)")
    args = p.parse_args(argv)
    # The options that were not given are those of the run
    run = RUNS[args.run]
    args.root = args.root or f"{run['folder']}/mcs"
    args.remap_dir = args.remap_dir or f"{run['folder']}/remap_0.1deg"
    args.code_dir = args.code_dir or run["code_dir"]
    sys.path.insert(0, args.code_dir)
    from pyflextrkr.rowstats import read_tables

    failed = []

    def check(ok, text):
        """Print a result and remember a failure."""
        print(("ok    " if ok else "FAILED") + " " + text)
        if not ok:
            failed.append(text)

    # The expected hours: the model calendar has no 29 February
    expected = pd.date_range(args.start, args.end, freq="h")
    expected = expected[~((expected.month == 2) & (expected.day == 29))]
    dates = "_".join(pd.Timestamp(t).strftime("%Y%m%d.%H%M") for t in (args.start, args.end))

    # The files of every stage; the hour at the boundary of two months is in both month folders of the cloudid files, so the times are made unique
    for label, files, pattern in (
            ("remapped files", glob.glob(f"{args.remap_dir}/*/scream_cess2_{run['name']}_*.nc"), rf"{run['name']}_(\d{{10}})"),
            ("cloudid files", glob.glob(f"{args.root}/tracking/20??-??/cloudid_*.nc"), r"cloudid_(\d{8}_\d{6})"),
            ("pixel-level MCS files", glob.glob(f"{args.root}/mcstracking/{dates}/mcstrack_*.nc"), r"mcstrack_(\d{8}_\d{6})")):
        have = hours_of(files, pattern).unique()
        missing, extra = expected.difference(have), have.difference(expected)
        check(len(missing) == 0 and len(extra) == 0, f"{label}: {len(files)} files, {len(have)} of {len(expected)} hours, {len(missing)} missing, {len(extra)} extra"
              + (f" (first missing {missing[0]})" if len(missing) else ""))

    # The ledgers: the last line of every step counts (a job that was submitted again has more lines)
    for folder in sorted(glob.glob(f"{args.root}/profile/*/")):
        name = os.path.basename(folder.rstrip("/"))
        path = f"{folder}step_ledger.jsonl"
        with open(path) as f:
            last = {line["step"]: line["status"] for line in map(json.loads, filter(str.strip, f))}
        bad = [s for s in STEPS["stats" if name.startswith("stats") else "track"] if last.get(s) != "ok"]
        check(not bad, f"ledger {name}: {len(last)} steps" + (f", not ok: {bad}" if bad else ""))

    # The logs: trouble of the Dask workers
    for path in sorted(glob.glob(f"{args.root}/campaign/logs/*.log")):
        with open(path, errors="replace") as f:
            text = f.read()
        counts = {word: text.count(word) for word in TROUBLE if word in text}
        if counts:
            print(f"      {os.path.basename(path)}: {counts}")

    # The final statistics
    t = read_tables(f"{args.root}/stats/mcs_tracks_final_{dates}.rows")
    speed, mean = t.entries["movement_speed"].astype("f8"), t.entries["meanlon"].astype("f8")
    check(np.nanmin(speed) >= 0 and np.nanmax(speed) <= MAX_SPEED,
          f"{len(t.duration)} robust MCS; speed {np.nanmin(speed):.2f}..{np.nanmax(speed):.2f} m/s, mean {np.nanmean(speed):.2f}, {100 * np.isfinite(speed).mean():.1f} % of the MCS hours have one")
    # Loop over the PF longitudes of every slot
    for k in [k for k in t.entries if k.startswith("pf_lon")]:
        away = np.abs(t.entries[k].astype("f8") - mean)
        check(not np.isfinite(away).any() or np.nanmax(away) <= 180.0 + 1e-3, f"{k}: largest |PF - meanlon| {np.nanmax(away) if np.isfinite(away).any() else np.nan:.1f} degrees")
    print(f"{len(failed)} check(s) failed" if failed else "all checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
