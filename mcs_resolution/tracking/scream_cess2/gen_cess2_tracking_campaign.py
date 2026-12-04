#!/usr/bin/env python
"""
gen_cess2_tracking_campaign.py: write (and, with --submit, submit) the MCS tracking campaign of SCREAMv1 Cess2 (3-km TUNE) with the
latitude-dependent pixel area (config_mcs_tbpf_SCREAMv1-Cess2_latlon_template.yml).

This is the campaign of the current Cess2 tracking (run 2026-12-03, promoted the same day; its configs and job scripts: as_run/campaign_201908_202103/).
Where the data are:
    input           the HEALPix zoom-9 hourly store of the catalog source scream_cess2 (hackathon/catalog/NERSC/main.yaml):
                    /pscratch/sd/w/wcmca1/SCREAMv1-cess2/healpix/SCREAMv1_1H_zoom9_20190801_20210306.zarr; a complete copy is in
                    /global/cfs/cdirs/wcm_shr/SCREAMv1-cess2/ (if scratch is purged: point the urlpath of the catalog entry to it)
    output          /pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs (pixel files, tracking, statistics, monthly rain maps, HEALPix mask)
    statistics, CFS /global/cfs/cdirs/m1867/zfeng/E3SM/SCREAMv1/cess2/global/mcs/{stats,monthly} (combined Parquet and rain maps also in
                    /global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/cess2/{stats,monthly})
    first tracking  (fixed pixel area, superseded) mcs_archive_20261202_fixed_area beside the output, archive_20261202_fixed_area/ on CFS

The Tb+PF workflow of PyFLEXTRKR (config/generate_tbpf_mcstracking_scripts.py of a pinned checkout, whose month_range, build_campaign and
submit are used here): one track job per month (idfeature, tracksingle, gettracks; one node each, all at once) and ONE stats job for the
whole run (afterok on all track jobs) that links and stitches the months and runs trackstats, identifymcs, matchpf, robustmcs, mapfeature,
speed, the dense netCDF file, the monthly rain maps and the HEALPix mask over 2019-08-03 .. 2021-03-06 on --stats-nodes nodes.

The differences from running the PyFLEXTRKR generator directly: the first period starts at --first-start and the last ends at --last-end,
not at the month boundaries (the run starts on 3 August 2019, two days after the first output, as the first Cess2 tracking, and the output
ends on 6 March 2021); the root folder must not hold a tracking (the default root holds the current run: give a new --root-path for another
run, or --jobs to write and submit single jobs of the run again); the track jobs run without the output checks of the pinned
code (its idfeature check lists input files, which catalog input has none of): check them with check_cess2_latlon_rerun.py tracks. The seam
offset is 0: the catalog times are instantaneous, on the hour, so the cloudid time of the seam file is the period boundary.

Outputs (default folders):
    <root-path>/                     tracking/<YYYY-MM>/, tracking/campaign_<first>_<last>/ (links), stats/, mcstracking/, profile/
    <root-path>/campaign/            configs, Slurm scripts, jobs.json, submissions.jsonl, logs/

Examples:
    python gen_cess2_tracking_campaign.py --root-path <new folder>             # write the files of the full run, submit nothing
    python gen_cess2_tracking_campaign.py --root-path <new folder> --submit --jobs track201908 ... stats201908_202103   # submit jobs of it
    python gen_cess2_tracking_campaign.py --root-path <new folder> --submit    # write and submit at once
    # the pilot of 2026-12-02: three days across the August/September seam on one node (run by hand on an interactive node)
    python gen_cess2_tracking_campaign.py --months 2019-08 2019-09 --first-start 20190830.0000 --last-end 20190902.0000 \\
        --root-path /pscratch/sd/f/feng045/SCREAM-decadal/cess2/latlon_pilot --stats-nodes 1
"""

from __future__ import annotations

import argparse
import glob
import importlib.util
import os
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_CODE_DIR = "/pscratch/sd/f/feng045/tbpf_code_a73fd65"          # pinned git worktree of PyFLEXTRKR-dev (branch perf-workflow), as GSMaP
DEFAULT_TEMPLATE = HERE / "config_mcs_tbpf_SCREAMv1-Cess2_latlon_template.yml"
DEFAULT_ROOT = "/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs"               # the current run (the first run: mcs_archive_20261202_fixed_area beside it)
DEFAULT_MONTHS = ("2019-08", "2021-03")
DEFAULT_FIRST_START = "20190803.0000"                                  # startdate of the first Cess2 tracking
DEFAULT_LAST_END = "20210306.0000"                                     # enddate of the first Cess2 tracking (end of the output)
SEAM_OFFSET_MINUTES = 0                                                # cloudid time = catalog time = period boundary


def load_generator(code_dir):
    """Import the campaign generator of a PyFLEXTRKR checkout.

    Args:
        code_dir: folder of the checkout (must hold config/generate_tbpf_mcstracking_scripts.py).

    Returns:
        the imported module (its REPO and RUNSCRIPT_DIR point into ``code_dir``, which pin_code uses).

    Raises:
        SystemExit: the generator is not in the folder.
    """
    path = os.path.join(code_dir, "config", "generate_tbpf_mcstracking_scripts.py")
    if not os.path.isfile(path):
        raise SystemExit(f"ERROR: no campaign generator in {code_dir} (make it with: git worktree add --detach {code_dir} <commit>)")
    spec = importlib.util.spec_from_file_location("tbpf_campaign_generator", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_periods(gen, first_month, last_month, first_start, last_end):
    """The monthly periods of the run, the first and the last cut to the run's start and end.

    Args:
        gen: generator module (:func:`load_generator`).
        first_month, last_month: first and last month, YYYY-MM.
        first_start: start of the first period, YYYYMMDD.HHMM (inside the first month).
        last_end: end of the last period, YYYYMMDD.HHMM (inside the last month, or 00:00 of the next month).

    Returns:
        list of period dicts (tag, name, start, end) of ``month_range``.

    Raises:
        SystemExit: first_start or last_end is outside its period.
    """
    periods = gen.month_range(first_month, last_month, SEAM_OFFSET_MINUTES)
    # Check that the cut dates lie inside their periods (a first start after the month's end would make an empty period)
    as_time = lambda text: datetime.strptime(text, "%Y%m%d.%H%M")
    if not as_time(periods[0]["start"]) <= as_time(first_start) < as_time(periods[0]["end"]):
        raise SystemExit(f"ERROR: --first-start {first_start} is not inside {periods[0]['start']} .. {periods[0]['end']}")
    if not as_time(periods[-1]["start"]) < as_time(last_end) <= as_time(periods[-1]["end"]):
        raise SystemExit(f"ERROR: --last-end {last_end} is not inside {periods[-1]['start']} .. {periods[-1]['end']}")
    # Cut the first and the last period (one period: both cuts apply to it)
    periods[0] = dict(periods[0], start=first_start)
    periods[-1] = dict(periods[-1], end=last_end)
    return periods


def check_root(root, jobs=None):
    """Stop if the root folder already holds a tracking, so that a finished run is not written over.

    Two layouts are recognised: cloudid files directly in tracking/ (the first, fixed-area run) and in the month folders
    tracking/YYYY-MM/ (the runs of this script).

    Args:
        root: root folder of the run.
        jobs: job names given with --jobs (default None): single jobs of a run of this script may be written and submitted again.

    Raises:
        SystemExit: tracking/ of the root has cloudid files (with ``jobs``: only for the layout of the first run).
    """
    tracking = os.path.join(root, "tracking")
    if not os.path.isdir(tracking):
        return

    def first_cloudid(folder):
        """Name of the first cloudid file of a folder, None if it has none (the scan stops at the first one)."""
        with os.scandir(folder) as entries:
            return next((entry.name for entry in entries if entry.name.startswith("cloudid_")), None)

    # The folders to look at: tracking/ itself and, unless single jobs are asked for, its month folders
    folders = [tracking]
    if not jobs:
        folders += sorted(glob.glob(os.path.join(tracking, "[0-9][0-9][0-9][0-9]-[0-9][0-9]")))
    # Loop over the folders until the first cloudid file
    for folder in folders:
        name = first_cloudid(folder)
        if name:
            raise SystemExit(f"ERROR: {folder} holds the cloudid files of a tracking (e.g. {name}): give another --root-path, or --jobs to "
                             "write and submit single jobs of that run again")


def parse_args(argv=None):
    """Command-line arguments (see the module docstring)."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--months", nargs=2, default=DEFAULT_MONTHS, metavar=("FIRST", "LAST"), help="first and last month, YYYY-MM (default: %(default)s)")
    p.add_argument("--first-start", default=DEFAULT_FIRST_START, help="start of the first period, YYYYMMDD.HHMM (default: %(default)s)")
    p.add_argument("--last-end", default=DEFAULT_LAST_END, help="end of the last period, YYYYMMDD.HHMM (default: %(default)s)")
    p.add_argument("--code-dir", default=DEFAULT_CODE_DIR, help="pinned PyFLEXTRKR checkout (default: %(default)s)")
    p.add_argument("--template", default=DEFAULT_TEMPLATE, help="config template (default: %(default)s)")
    p.add_argument("--root-path", default=DEFAULT_ROOT, help="tracking outputs (default: %(default)s)")
    p.add_argument("--campaign-dir", default=None, help="configs, scripts and logs (default: <root-path>/campaign)")
    p.add_argument("--account", default="m1867", help="Slurm account (default: %(default)s)")
    p.add_argument("--qos", default="regular", help="Slurm QOS (default: %(default)s)")
    p.add_argument("--track-time", default="01:00:00", help="wall time of a track job (default: %(default)s)")
    p.add_argument("--stats-time", default="04:00:00", help="wall time of the stats job (default: %(default)s)")
    p.add_argument("--stats-nodes", type=int, default=4, help="nodes of the stats job (default: %(default)s; 1: one-node script, run_parallel 1)")
    p.add_argument("--submit", action="store_true", help="submit the jobs (default: only write the files)")
    p.add_argument("--jobs", nargs="+", default=None, help="only these jobs are submitted (with --submit); needed when the root already holds this run")
    return p.parse_args(argv)


def main(argv=None):
    """Write the campaign and submit it if asked; returns the exit code."""
    args = parse_args(argv)
    root = os.path.abspath(args.root_path)
    campaign_dir = args.campaign_dir or os.path.join(root, "campaign")
    # Refuse a root that already holds a tracking (single jobs of it may be repeated), then load the pinned generator
    check_root(root, args.jobs)
    gen = load_generator(args.code_dir)
    # The periods of the run, then the configs and Slurm scripts: one chunk of all months (one stats job), step ledgers in <root>/profile
    periods = run_periods(gen, args.months[0], args.months[1], args.first_start, args.last_end)
    jobs = gen.build_campaign(periods, str(args.template), campaign_dir, root_path=root, chunk_size=None, account=args.account, qos=args.qos,
                              track_time=args.track_time, stats_time=args.stats_time, stats_nodes=args.stats_nodes,
                              profile_dir=os.path.join(root, "profile"), pin_code=True)
    # Track jobs without the output checks: the idfeature check of the pinned code counts the input FILES (clouddata_path), which catalog
    # input does not have (it stops with FileNotFoundError after a complete idfeature). The track outputs are checked afterwards by
    # check_cess2_latlon_rerun.py tracks (the pinned tracksingle / gettracks checks and the cloudid files against the catalog times)
    for job in jobs:
        if job["kind"] == "track":
            with open(job["config"]) as f:
                text = gen.set_key(f.read(), "verify_step_outputs", False)
            with open(job["config"], "w") as f:
                f.write(text)
    print(f"{periods[0]['start']} .. {periods[-1]['end']}: {len(periods)} periods, {len(jobs)} jobs, files in {campaign_dir}")
    # Submit (the stats job waits for all track jobs) or only report
    if args.submit:
        gen.submit(jobs, campaign_dir, args.jobs)
    else:
        print("  nothing submitted (add --submit)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
