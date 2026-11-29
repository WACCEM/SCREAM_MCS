#!/usr/bin/env python
"""
gen_gsmap_tracking_campaigns.py: write (and, with --submit, submit) the yearly MCS tracking campaigns of the MergIR Tb + GSMaP V8 files.

One campaign per year with the Tb+PF workflow of PyFLEXTRKR (config/generate_tbpf_mcstracking_scripts.py of a pinned checkout, whose
month_range, build_campaign and submit are used here): 12 monthly track jobs (idfeature, tracksingle, gettracks; one node each) and one
stats job that links and stitches the months and runs the other steps over the whole year, with the monthly rain maps.

The only difference from running the PyFLEXTRKR generator directly: the 30-min seam offset (the cloudid files are 30 min after the file
names, idclouds_minute: 30) is used at the 11 month boundaries INSIDE a year but not at the END of the year. The year therefore ends at
(year+1)0101.0000, as in the published IMERG V3 runs: with the offset at the year end every year would also take the 00:30 frame of
1 January of the next year and write a one-hour rain map for that month.

Outputs (default folders):
    <output-root>/<year>/            tracking/, stats/, mcstracking/, profile/   (root_path of the year)
    <output-root>/campaign_<year>/   configs, Slurm scripts, jobs.json, submissions.jsonl, logs/

Examples:
    python gen_gsmap_tracking_campaigns.py --years 2010                       # write the files of 2010, submit nothing
    python gen_gsmap_tracking_campaigns.py --years 2010 --submit             # write and submit
    python gen_gsmap_tracking_campaigns.py --years 2011 2012 --submit
    python gen_gsmap_tracking_campaigns.py --years 2010 --submit --jobs track201003 stats201001_201012     # resubmit some jobs
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_CODE_DIR = "/pscratch/sd/f/feng045/tbpf_code_a73fd65"          # pinned git worktree of PyFLEXTRKR-dev (branch perf-workflow)
DEFAULT_TEMPLATE = HERE / "config_mcs_tbpf_gsmapv8_mcsmip_template.yml"
DEFAULT_INPUT = "/pscratch/sd/w/wcmca1/GSMaP/IR_GSMaP_Combined_V8"
DEFAULT_OUTPUT_ROOT = "/pscratch/sd/w/wcmca1/GSMaP/mcs_tbpf"
SEAM_OFFSET_MINUTES = 30                                               # idclouds_minute of the template


def load_generator(code_dir):
    """Import the campaign generator of a PyFLEXTRKR checkout.

    Args:
        code_dir: folder of the checkout (must hold config/generate_tbpf_mcstracking_scripts.py).

    Returns:
        the imported module (its REPO and RUNSCRIPT_DIR point into ``code_dir``, which --pin-code uses).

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


def year_periods(gen, year, seam_offset_minutes=SEAM_OFFSET_MINUTES):
    """The 12 monthly periods of one year, with the seam offset inside the year only.

    Args:
        gen: generator module (:func:`load_generator`).
        year: calendar year.
        seam_offset_minutes: offset of the cloudid times from the file-name times (default 30).

    Returns:
        list of period dicts (tag, name, start, end) of ``month_range``; the end of December is (year+1)0101.0000.
    """
    periods = gen.month_range(f"{year}-01", f"{year}-12", seam_offset_minutes)
    # no offset at the end of the year: the next year is a campaign of its own, its first frame is not part of this one
    periods[-1] = dict(periods[-1], end=datetime(year + 1, 1, 1).strftime("%Y%m%d.%H%M"))
    return periods


def build_year(gen, year, args):
    """Write the configs and Slurm scripts of one year.

    Args:
        gen: generator module.
        year: calendar year.
        args: parsed command line (see :func:`parse_args`).

    Returns:
        (jobs, campaign_dir): the job list of ``build_campaign`` and the campaign folder.
    """
    root = os.path.join(args.output_root, str(year))
    campaign_dir = os.path.join(args.output_root, f"campaign_{year}")
    jobs = gen.build_campaign(year_periods(gen, year), str(args.template), campaign_dir, input_dir=args.input_dir, root_path=root,
                              chunk_size=12, account=args.account, qos=args.qos, track_time=args.track_time, stats_time=args.stats_time,
                              stats_nodes=args.stats_nodes, profile_dir=os.path.join(root, "profile"), pin_code=True)
    return jobs, campaign_dir


def parse_args(argv=None):
    """Command-line arguments (see the module docstring)."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--years", type=int, nargs="+", required=True, help="calendar years (one campaign each)")
    p.add_argument("--code-dir", default=DEFAULT_CODE_DIR, help="pinned PyFLEXTRKR checkout (default: %(default)s)")
    p.add_argument("--template", default=DEFAULT_TEMPLATE, help="config template (default: %(default)s)")
    p.add_argument("--input-dir", default=DEFAULT_INPUT, help="combined Tb + GSMaP files (default: %(default)s)")
    p.add_argument("--output-root", default=DEFAULT_OUTPUT_ROOT, help="tracking outputs (default: %(default)s)")
    p.add_argument("--account", default="m1867", help="Slurm account (default: %(default)s)")
    p.add_argument("--qos", default="regular", help="Slurm QOS (default: %(default)s)")
    p.add_argument("--track-time", default="01:00:00", help="wall time of a track job (default: %(default)s)")
    p.add_argument("--stats-time", default="02:00:00", help="wall time of a stats job (default: %(default)s)")
    p.add_argument("--stats-nodes", type=int, default=4, help="nodes of a stats job (default: %(default)s, as the E3SM campaigns)")
    p.add_argument("--submit", action="store_true", help="submit the jobs (default: only write the files)")
    p.add_argument("--jobs", nargs="+", default=None, help="with --submit: only these jobs (one year at a time)")
    return p.parse_args(argv)


def main(argv=None):
    """Write the campaigns of the years and submit them if asked; returns the exit code."""
    args = parse_args(argv)
    if args.jobs and len(args.years) != 1:
        raise SystemExit("ERROR: --jobs needs exactly one year")
    gen = load_generator(args.code_dir)
    # one campaign per year: write the files, then submit them (the stats job waits for the 12 track jobs of its year)
    for year in args.years:
        jobs, campaign_dir = build_year(gen, year, args)
        print(f"{year}: {len(jobs)} jobs, files in {campaign_dir}")
        if args.submit:
            gen.submit(jobs, campaign_dir, args.jobs)
        else:
            print("  nothing submitted (add --submit)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
