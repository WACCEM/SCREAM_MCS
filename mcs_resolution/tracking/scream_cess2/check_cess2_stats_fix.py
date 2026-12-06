#!/usr/bin/env python
"""
check_cess2_stats_fix.py: compare the repeated statistics of the P0K run (gen_cess2_stats_fix.py) with those of the run.

What must hold: the same tracks and the same MCS status; every variable identical except the PF positions (pf_lon*, pf_lat*) and the movement; no negative speed and none above the
threshold (50 m/s); every PF longitude within 180 degrees of meanlon and equal to the old value modulo 360 degrees. (The old code shifted by 359.9 instead of 360 degrees, once or more
per track: the difference may be up to 0.1 degrees per shift.)

Usage:
    python check_cess2_stats_fix.py [--code-dir <checkout>]      # exit code 1 if a check fails
"""

from __future__ import annotations

import argparse
import sys

import numpy as np

OLD = "/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs_archive_20261204_healpix_delaunay"   # the P0K run of 2026-12-03 (it was .../mcs until 2026-12-04)
NEW = "/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs_stats_fix_202612"
DATES = "20190803.0000_20210306.0000"
MAX_SPEED = 50.0


def same(a, b):
    """Are two columns identical (NaN equal to NaN)?"""
    return a.dtype == b.dtype and np.array_equal(a, b, equal_nan=a.dtype.kind == "f")


def main(argv=None):
    """Run the checks; returns 0 if all hold."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--code-dir", default="/global/homes/f/feng045/program/PyFLEXTRKR-dev")
    p.add_argument("--old", default=OLD)
    p.add_argument("--new", default=NEW)
    args = p.parse_args(argv)
    sys.path.insert(0, args.code_dir)
    from pyflextrkr.rowstats import read_tables

    failed = []

    def check(ok, text):
        """Print a result and remember a failure."""
        print(("ok    " if ok else "FAILED") + " " + text)
        if not ok:
            failed.append(text)

    # Loop over the three tables
    for base in ("mcs_tracks_pf_", "mcs_tracks_robust_", "mcs_tracks_final_"):
        old, new = (read_tables(f"{root}/stats/{base}{DATES}.rows") for root in (args.old, args.new))
        print(f"--- {base}: {len(old.duration)} tracks, {len(old.entries)} variables per entry")
        check(np.array_equal(old.offsets, new.offsets), "the same tracks and durations")
        check(set(old.entries) == set(new.entries) and set(old.tracks) == set(new.tracks), "the same variables")
        changed = [k for k in old.entries if not same(old.entries[k], new.entries[k])] + [k for k in old.tracks if not same(old.tracks[k], new.tracks[k])]
        print("      changed:", ", ".join(sorted(changed)) or "none")
        # mcs_status etc. are identical if only the positions of the PF and the movement differ
        check(all(k.startswith(("pf_lon", "pf_lat", "movement_")) for k in changed), "only PF positions and movement changed")
        mean = new.entries["meanlon"].astype("f8")
        # Loop over the PF longitudes of every slot
        for k in [k for k in new.entries if k.startswith("pf_lon")]:
            a, b = old.entries[k].astype("f8"), new.entries[k].astype("f8")
            have = np.isfinite(b) & np.isfinite(mean)
            turns = np.rint((a - b) / 360.0)
            rest = np.abs(a - b - 360.0 * turns)
            check(np.array_equal(np.isfinite(a), np.isfinite(b)) and (not have.any() or np.abs(b - mean)[have].max() <= 180.0 + 1e-3) and np.nanmax(rest) <= 0.1 * 4 + 1e-3,
                  f"{k}: {np.nanmin(a):.1f}..{np.nanmax(a):.1f} -> {np.nanmin(b):.1f}..{np.nanmax(b):.1f}; {int((turns != 0).sum())} entries moved by whole periods; "
                  f"largest |new - meanlon| {np.abs(b - mean)[have].max():.1f}, largest rest {np.nanmax(rest):.3f}")
    # The movement of the final table
    v, w = old.entries["movement_speed"].astype("f8"), new.entries["movement_speed"].astype("f8")
    kept = np.isfinite(v) & np.isfinite(w)
    check(np.nanmin(w) >= 0 and np.nanmax(w) <= MAX_SPEED, f"speed {np.nanmin(v):.1f}..{np.nanmax(v):.1f} -> {np.nanmin(w):.2f}..{np.nanmax(w):.2f} m/s; "
          f"negative {int((v < 0).sum())} -> {int((w < 0).sum())}, above {MAX_SPEED:.0f}: {int((v > MAX_SPEED).sum())} -> {int((w > MAX_SPEED).sum())}")
    print(f"      speeds: {int(np.isfinite(v).sum())} -> {int(np.isfinite(w).sum())}; differ by more than 0.001 m/s: {int((np.abs(v - w)[kept] > 1e-3).sum())}; "
          f"mean {np.nanmean(v):.3f} -> {np.nanmean(w):.3f}, median {np.nanmedian(v):.3f} -> {np.nanmedian(w):.3f} m/s")
    nan = np.isnan(w)
    names = [k for k in new.entries if k.startswith("movement_") and k != "movement_speed"]
    check(all(np.isnan(new.entries[k][nan]).all() for k in names), f"no speed: the other movement variables are missing too ({', '.join(names)})")
    print(f"{len(failed)} check(s) failed" if failed else "all checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
