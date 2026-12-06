#!/usr/bin/env python
"""
gen_cess2_tracking_campaign.py: write (and, with --submit, submit) the MCS tracking campaigns of SCREAMv1 Cess2 (3-km TUNE) with the
latitude-dependent pixel area. Three runs (--run), whose names say how the model output reached the 0.1 degree grid:

    p0k           (default) the control run from its raw output, remapped conservatively by the remap step of the track jobs, as P4K
                  (config_mcs_tbpf_SCREAMv1-Cess2-P0K_conserve_template.yml; the re-track of 2026-12-04)
    p4k           sea surface temperature +4 K, the same way (config_mcs_tbpf_SCREAMv1-Cess2-P4K_conserve_template.yml)
    p0k_healpix   the record of the P0K tracking of 2026-12-03 from the HEALPix zoom-9 store of the catalog (Delaunay interpolation to zoom 9, then
                  the nearest HEALPix cell; config_mcs_tbpf_SCREAMv1-Cess2-P0K_healpix_template.yml; its configs and job scripts:
                  as_run/campaign_201908_202103/). It has no default root: give a new --root-path to repeat it

p0k and p4k: the track jobs first remap the raw output (ne1024pg2, 1hi.INSTANT files restored from HPSS) of their month to the 0.1 degree grid
(step remap of PyFLEXTRKR) and write it to <run folder>/remap_0.1deg; the tracking goes to <run folder>/mcs. A job of its own makes the
weights if they do not exist (both runs share the grid; the map is in both maps/ folders, so there is none). Before --submit every hour of the period
must be in the raw files (check_input): a file that has not arrived from HPSS would fail its month.

Where the data are:
    raw input       /pscratch/sd/w/wcmca1/SCREAMv1-cess2/run/1hi.INSTANT (P0K), /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/1hi.INSTANT (P4K)
    remapped input  /pscratch/sd/w/wcmca1/SCREAMv1-cess2/remap_0.1deg, /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/remap_0.1deg
    output          /pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs, /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs (pixel files, tracking, statistics, monthly
                    rain maps, HEALPix mask)
    statistics, CFS /global/cfs/cdirs/m1867/zfeng/E3SM/SCREAMv1/cess2/global/mcs/{stats,monthly} (combined Parquet and rain maps also in
                    /global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/cess2/{stats,monthly})
    HEALPix P0K     (superseded 2026-12-04) mcs_archive_20261204_healpix_delaunay beside the output; its input: the HEALPix zoom-9 store
                    /pscratch/sd/w/wcmca1/SCREAMv1-cess2/healpix/SCREAMv1_1H_zoom9_20190801_20210306.zarr (copy in /global/cfs/cdirs/wcm_shr/SCREAMv1-cess2/)
    first tracking  (fixed pixel area, superseded) mcs_archive_20261202_fixed_area beside the output, archive_20261202_fixed_area/ on CFS

The Tb+PF workflow of PyFLEXTRKR (config/generate_tbpf_mcstracking_scripts.py of a pinned checkout, whose month_range, build_campaign and
submit are used here): one track job per month (idfeature, tracksingle, gettracks; one node each, all at once) and ONE stats job for the
whole run (afterok on all track jobs) that links and stitches the months and runs trackstats, identifymcs, matchpf, robustmcs, mapfeature,
speed, the dense netCDF file, the monthly rain maps and the HEALPix mask over 2019-08-03 .. 2021-03-06 on --stats-nodes nodes.

The differences from running the PyFLEXTRKR generator directly: the first period starts at --first-start and the last ends at --last-end,
not at the month boundaries (the run starts on 3 August 2019, two days after the first output, as the first Cess2 tracking, and the output
ends on 6 March 2021); the root folder must not hold a tracking (the default root holds the current run: give a new --root-path for another
run, or --jobs to write and submit single jobs of the run again); the track jobs of p0k_healpix run without the output checks of the pinned
code (its idfeature check lists input files, which catalog input has none of): check them with check_cess2_latlon_rerun.py tracks. The seam
offset is 0: the model times are instantaneous, on the hour, so the cloudid time of the seam file is the period boundary.

Outputs (default folders):
    <root-path>/                     tracking/<YYYY-MM>/, tracking/campaign_<first>_<last>/ (links), stats/, mcstracking/, profile/
    <root-path>/campaign/            configs, Slurm scripts, jobs.json, submissions.jsonl, logs/

Examples:
    python gen_cess2_tracking_campaign.py                                      # write the files of the P0K run, submit nothing
    python gen_cess2_tracking_campaign.py --submit                             # check the raw files, write and submit
    python gen_cess2_tracking_campaign.py --run p4k --submit                   # the same for P4K
    python gen_cess2_tracking_campaign.py --run p4k --submit --jobs track202002 # write the files again and submit one job of the run
    python gen_cess2_tracking_campaign.py --run p0k_healpix --root-path <new folder>   # the HEALPix run again, in a new folder
    # the pilot of 2026-12-02: three days across the August/September seam on one node (run by hand on an interactive node)
    python gen_cess2_tracking_campaign.py --months 2019-08 2019-09 --first-start 20190830.0000 --last-end 20190902.0000 \\
        --run p0k_healpix --root-path /pscratch/sd/f/feng045/SCREAM-decadal/cess2/latlon_pilot --stats-nodes 1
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
# The runs: the pinned git worktree of PyFLEXTRKR-dev (branch perf-workflow), the config template, the root of the outputs (None: must be given) and the
# folder of the remapped input (None: catalog input, nothing is remapped)
RUNS = {
    # p0k and p4k: 19a3373 = 365b311 (the P4K code 0f0c386 + the input check and a radar-only fix) + the noleap file selection of the remap step
    # (two days before a period: the first hour of 1 March 2020 is in the file of 28 February). The first submissions (2026-12-04) ran with 365b311 (p0k)
    # and 0f0c386 (p4k); their March 2020 track jobs stopped on that bug and were run again, with the stats jobs, with 19a3373 (scripts as submitted:
    # <root>/campaign/as_submitted_20261204/). The Tb+PF code is the same in all three commits.
    "p0k": {"code_dir": "/pscratch/sd/f/feng045/tbpf_code_19a3373",
            "template": HERE / "config_mcs_tbpf_SCREAMv1-Cess2-P0K_conserve_template.yml",
            "root_path": "/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs",                               # earlier runs: mcs_archive_20261204_healpix_delaunay, ..._20261202_fixed_area
            "input_dir": "/pscratch/sd/w/wcmca1/SCREAMv1-cess2/remap_0.1deg", "track_time": "02:00:00"},
    "p4k": {"code_dir": "/pscratch/sd/f/feng045/tbpf_code_19a3373",
            "template": HERE / "config_mcs_tbpf_SCREAMv1-Cess2-P4K_conserve_template.yml",
            "root_path": "/pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs",
            "input_dir": "/pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/remap_0.1deg", "track_time": "02:00:00"},
    "p0k_healpix": {"code_dir": "/pscratch/sd/f/feng045/tbpf_code_a73fd65",                          # the code of GSMaP and of the HEALPix P0K run
                    "template": HERE / "config_mcs_tbpf_SCREAMv1-Cess2-P0K_healpix_template.yml",
                    "root_path": None,                                                             # its outputs: .../SCREAMv1-cess2/mcs_archive_20261204_healpix_delaunay
                    "input_dir": None, "track_time": "01:00:00"},
}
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


def check_input(code_dir, config_path, first_start, last_end):
    """Check that the raw files of the remap step have every hour of the run, each once, and that none is truncated or has holes.

    Args:
        code_dir: pinned PyFLEXTRKR checkout (its remap_driver is used).
        config_path: config of one of the track jobs (its remap block).
        first_start, last_end: period of the run, YYYYMMDD.HHMM.

    Raises:
        SystemExit: with the list of the missing hours (the copy of the raw files has not finished).
    """
    sys.path.insert(0, code_dir)
    from pyflextrkr import remap_driver
    from pyflextrkr.ft_utilities import get_basetime_from_string, load_config
    config = load_config(config_path, make_dirs=False)
    settings = remap_driver.remap_settings(config)
    start, end = get_basetime_from_string(first_start), get_basetime_from_string(last_end)
    files = remap_driver.input_files(settings, start, end)
    # A file that is being written by parallel streams can have its final size and holes: the blocks on disk must hold most of it
    holes = [f for f in files if os.stat(f).st_blocks * 512 < 0.95 * os.path.getsize(f)]
    if holes:
        raise SystemExit(f"ERROR: {len(holes)} raw files are not completely written, the first {holes[0]}")
    # Read the time coordinate of every file (a process pool) and look for every hour of the period
    with remap_driver.make_pool(8) as pool:
        infos = list(pool.map(remap_driver.scan_file, files, [settings["time_name"]] * len(files)))
    try:
        index = remap_driver.find_times(infos, start, end, 3600)
    except ValueError as err:
        raise SystemExit(f"ERROR: {err}")
    print(f"raw files: {len(index)} hours in {len(files)} files, complete")


def parse_args(argv=None):
    """Command-line arguments (see the module docstring)."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", choices=sorted(RUNS), default="p0k", help="which run: the defaults of the options below (default: %(default)s)")
    p.add_argument("--months", nargs=2, default=DEFAULT_MONTHS, metavar=("FIRST", "LAST"), help="first and last month, YYYY-MM (default: %(default)s)")
    p.add_argument("--first-start", default=DEFAULT_FIRST_START, help="start of the first period, YYYYMMDD.HHMM (default: %(default)s)")
    p.add_argument("--last-end", default=DEFAULT_LAST_END, help="end of the last period, YYYYMMDD.HHMM (default: %(default)s)")
    p.add_argument("--code-dir", default=None, help="pinned PyFLEXTRKR checkout (default: that of the run, see RUNS)")
    p.add_argument("--template", default=None, help="config template (default: that of the run)")
    p.add_argument("--root-path", default=None, help="tracking outputs (default: that of the run)")
    p.add_argument("--input-dir", default=None, help="folder of the remapped input, INPUT_DIR of the template (default: that of the run; p0k_healpix has none)")
    p.add_argument("--campaign-dir", default=None, help="configs, scripts and logs (default: <root-path>/campaign)")
    p.add_argument("--account", default="m1867", help="Slurm account (default: %(default)s)")
    p.add_argument("--qos", default="regular", help="Slurm QOS (default: %(default)s)")
    p.add_argument("--track-time", default=None, help="wall time of a track job (default: that of the run)")
    p.add_argument("--stats-time", default="04:00:00", help="wall time of the stats job (default: %(default)s)")
    p.add_argument("--stats-nodes", type=int, default=4, help="nodes of the stats job (default: %(default)s; 1: one-node script, run_parallel 1)")
    p.add_argument("--submit", action="store_true", help="submit the jobs (default: only write the files)")
    p.add_argument("--jobs", nargs="+", default=None, help="only these jobs are submitted (with --submit); needed when the root already holds this run")
    args = p.parse_args(argv)
    # The options that were not given are those of the run
    for key, value in RUNS[args.run].items():
        if getattr(args, key) is None:
            setattr(args, key, value)
    # A run without a default root (the record of an earlier run) is written to a new folder only
    if args.root_path is None:
        p.error(f"--run {args.run} has no default root: give --root-path (a new folder)")
    return args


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
    jobs = gen.build_campaign(periods, str(args.template), campaign_dir, input_dir=args.input_dir, root_path=root, chunk_size=None, account=args.account, qos=args.qos,
                              track_time=args.track_time, stats_time=args.stats_time, stats_nodes=args.stats_nodes,
                              profile_dir=os.path.join(root, "profile"), pin_code=True)
    # Catalog input (P0K): track jobs without the output checks: the idfeature check of the pinned code counts the input FILES (clouddata_path), which catalog
    # input does not have (it stops with FileNotFoundError after a complete idfeature). The track outputs are checked afterwards by
    # check_cess2_latlon_rerun.py tracks (the pinned tracksingle / gettracks checks and the cloudid files against the catalog times)
    for job in jobs:
        if job["kind"] == "track" and args.input_dir is None:
            with open(job["config"]) as f:
                text = gen.set_key(f.read(), "verify_step_outputs", False)
            with open(job["config"], "w") as f:
                f.write(text)
    print(f"{periods[0]['start']} .. {periods[-1]['end']}: {len(periods)} periods, {len(jobs)} jobs, files in {campaign_dir}")
    # Submit (the stats job waits for all track jobs) or only report
    if args.submit:
        if args.input_dir is not None:
            check_input(args.code_dir, next(j["config"] for j in jobs if j["kind"] == "track"), periods[0]["start"], periods[-1]["end"])
        gen.submit(jobs, campaign_dir, args.jobs)
    else:
        print("  nothing submitted (add --submit)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
