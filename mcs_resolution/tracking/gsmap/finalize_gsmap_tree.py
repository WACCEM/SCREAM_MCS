#!/usr/bin/env python
"""
finalize_gsmap_tree.py: make the cross-year folders of the GSMaP tracking tree, after the yearly campaigns have finished.

The campaigns write one folder per year, <base>/<year>/. The post-processing and the notebooks read two folders across the years,
made here as relative symbolic links (nothing is copied, nothing is deleted):

    <base>/stats/mcs_tracks_final_<dates>.rows   -> ../<year>/stats/mcs_tracks_final_<dates>.rows     (row tables)
    <base>/stats/mcs_tracks_final_<dates>.nc     -> ../<year>/stats/mcs_tracks_final_<dates>.nc       (dense netCDF)
    <base>/monthly/mcs_rainmap_<YYYYMM>.nc       -> ../<year>/stats/monthly/mcs_rainmap_<YYYYMM>.nc   (12 per year)

It stops if a year is not complete (check_gsmap_tracking.check_year). A link that exists and points elsewhere is an error. At the end it
prints the commands that make the combined Parquet files and the rain-map climatology (they need a compute node and are run by hand).

Usage:
    python finalize_gsmap_tree.py --years 2010 2011 2012 2013 2014 2015 2016 2017 2018 2019 2020
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "e3sm"))

from check_gsmap_tracking import GSMAP_ROOT, check_year  # noqa: E402
from finalize_production_tree import link_once  # noqa: E402

SCRIPTS = HERE.parents[2] / "scripts"


def link_year(base, year):
    """Link the final statistics and the 12 monthly rain maps of one year into <base>/stats and <base>/monthly.

    Args:
        base: folder with the yearly root folders.
        year: calendar year (its outputs must be complete).

    Returns:
        number of new links.
    """
    dates = f"{year}0101.0000_{year + 1}0101.0000"
    created = 0
    # final statistics: the row tables and the dense netCDF file
    for ext in ("rows", "nc"):
        name = f"mcs_tracks_final_{dates}.{ext}"
        created += link_once(f"../{year}/stats/{name}", os.path.join(base, "stats", name))
    # the 12 rain maps of the year
    for month in range(1, 13):
        name = f"mcs_rainmap_{year}{month:02d}.nc"
        created += link_once(f"../{year}/stats/monthly/{name}", os.path.join(base, "monthly", name))
    return created


def main(argv=None):
    """Check every year, link its outputs and print the next commands; returns the exit code."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--years", type=int, nargs="+", required=True)
    p.add_argument("--base", default=GSMAP_ROOT, help="folder with the yearly root folders (default: %(default)s)")
    args = p.parse_args(argv)
    # every year must be complete before anything is linked
    bad = {}
    for year in args.years:
        problems, _ = check_year(year, args.base)
        if problems:
            bad[year] = problems
    if bad:
        for year, problems in bad.items():
            print(f"{year} is not complete: {problems[:5]}")
        return 1
    os.makedirs(os.path.join(args.base, "stats"), exist_ok=True)
    os.makedirs(os.path.join(args.base, "monthly"), exist_ok=True)
    created = sum(link_year(args.base, year) for year in args.years)
    first, last = min(args.years), max(args.years)
    print(f"years {first}-{last}: {created} new links in {args.base}/stats and {args.base}/monthly")
    # the next steps, for a compute node
    stats, monthly = os.path.join(args.base, "stats"), os.path.join(args.base, "monthly")
    print(f"  climatology: python {SCRIPTS / 'calc_mcs_rainmap_climo_from_monthly.py'} --indir {monthly} --outdir {monthly} "
          f"--start-date {first}-01 --end-date {last}-12")
    for region in ("tropics", "global"):
        print(f"  parquet:     python {SCRIPTS / 'combine_filter_mcs_trackstats.py'} --indir {stats} --pattern 'mcs_tracks_final_*.rows' "
              f"--region {region} --outdir {stats} --start-year {first} --end-year {last}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
