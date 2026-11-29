#!/usr/bin/env python
"""
check_gsmap_tracking.py: checks of the GSMaP MCS tracking outputs, by their contents (not by the Slurm job state).

Subcommands:
    v3    Compare the fields that depend only on Tb with the published IMERG V3 pixel files of the same times: tb, cloudtype and the
          cloud labels before precipitation-feature linking (cloudnumber_orig, convcold_cloudnumber_orig). The GSMaP and the IMERGv7
          tracking use the same Tb and the same Tb settings, so tb and cloudtype must be identical and the labels must group the same
          pixels into the same clouds. The label NUMBERS differ (V3 was made with older code, which numbered the clouds in another
          order), so the labels are compared up to a one-to-one renumbering.
    year  Outputs of one tracked year: pixel files against the hours of the year (hours that IMERG V3 also lacks, because the MergIR Tb
          has too much missing data, are listed but are not a problem), 12 monthly rain maps, the final row tables and the dense netCDF
          file, every step "ok" in the step ledgers, and a table of track statistics beside IMERG V3 of the same year.

Examples (pyflex26.3 python):
    python check_gsmap_tracking.py v3 --files <root>/tracking/2010-01/cloudid_201001*_003000.nc
    python check_gsmap_tracking.py year --years 2010 2011
"""

from __future__ import annotations

import argparse
import calendar
import datetime as dt
import glob
import json
import os
import re
import sys

import netCDF4
import numpy as np

V3_ROOT = "/global/cfs/cdirs/wcm_shr/gsharing/MCS_Global/V3/MCSMIP"
GSMAP_ROOT = "/pscratch/sd/w/wcmca1/GSMaP/mcs_tbpf"
# Fields that depend only on Tb: compared value by value
TB_ONLY_FIELDS = ["tb", "cloudtype"]
# Cloud labels before precipitation-feature linking: compared as a grouping of the pixels (label numbers may differ)
LABEL_FIELDS = ["cloudnumber_orig", "convcold_cloudnumber_orig"]


def v3_pixel_file(stamp, v3_root=V3_ROOT):
    """The IMERG V3 pixel file of a time stamp.

    Args:
        stamp: 'YYYYMMDD_HHMMSS' of a GSMaP cloudid or pixel file.
        v3_root: folder of the V3 dataset.

    Returns:
        path of mcstrack_<stamp>.nc in the yearly V3 pixel folder.
    """
    year = int(stamp[:4])
    return os.path.join(v3_root, "mcstracking_mcsmip", f"{year}0101.0000_{year + 1}0101.0000", f"mcstrack_{stamp}.nc")


def partition_difference(x, y):
    """Number of pixels where two label fields do not group the pixels the same way (0 = the same clouds, whatever their numbers).

    The labels are matched one to one by largest overlap; 0 (no cloud) is matched to 0 only. Pixels whose pair of labels is not a
    matched pair are counted.

    Args:
        x, y: integer label arrays of the same shape (0 = no cloud).

    Returns:
        int number of pixels that differ.
    """
    x = np.asarray(x, dtype=np.int64).ravel()
    y = np.asarray(y, dtype=np.int64).ravel()
    base = int(y.max()) + 1
    pairs, counts = np.unique(x * base + y, return_counts=True)
    matched_x, matched_y, same = set(), set(), 0
    # largest overlaps first, every label used once; the background only with the background
    for k in np.argsort(-counts, kind="stable"):
        i, j = divmod(int(pairs[k]), base)
        if (i == 0) != (j == 0) or i in matched_x or j in matched_y:
            continue
        matched_x.add(i)
        matched_y.add(j)
        same += int(counts[k])
    return int(x.size - same)


def compare_tb_fields(gsmap_file, v3_file, fields=TB_ONLY_FIELDS, label_fields=LABEL_FIELDS):
    """Compare the Tb-only fields of a GSMaP cloudid / pixel file with an IMERG V3 pixel file.

    Args:
        gsmap_file, v3_file: netCDF files of the same time.
        fields: variable names compared value by value.
        label_fields: label variables compared with :func:`partition_difference`.

    Returns:
        dict field -> number of different pixels (NaN equals NaN); a field missing in one file gives -1.
    """
    out = {}
    with netCDF4.Dataset(gsmap_file) as a, netCDF4.Dataset(v3_file) as b:
        a.set_auto_maskandscale(False)
        b.set_auto_maskandscale(False)
        for name in list(fields) + list(label_fields):
            if name not in a.variables or name not in b.variables:
                out[name] = -1
                continue
            x = np.squeeze(np.asarray(a[name][:]))
            y = np.squeeze(np.asarray(b[name][:]))
            if x.shape != y.shape:
                out[name] = -1
                continue
            if name in label_fields:
                out[name] = partition_difference(x, y)
                continue
            same = (x == y)
            if x.dtype.kind == "f" or y.dtype.kind == "f":
                same |= np.isnan(x.astype("f8")) & np.isnan(y.astype("f8"))
            out[name] = int((~same).sum())
    return out


def run_v3(args):
    """Subcommand v3: print one line per file; returns 1 if any pixel differs."""
    files = sorted(f for pattern in args.files for f in glob.glob(pattern))
    if not files:
        print("no input file matches")
        return 1
    n_bad = 0
    for f in files:
        stamp = re.search(r"_(\d{8}_\d{6})\.nc$", f).group(1)
        ref = v3_pixel_file(stamp, args.v3_root)
        if not os.path.exists(ref):
            print(f"{stamp}: no V3 file {ref}")
            n_bad += 1
            continue
        diff = compare_tb_fields(f, ref)
        bad = {k: v for k, v in diff.items() if v != 0}
        n_bad += bool(bad)
        print(f"{stamp}: " + ("same (" + ", ".join(diff) + "; labels up to their numbers)" if not bad else f"DIFFERENT {bad}"))
    print(f"{len(files)} files compared, {n_bad} with differences")
    return 1 if n_bad else 0


def final_stats_summary(path):
    """A few statistics of a dense final MCS statistics file (mcs_tracks_final_*.nc).

    Args:
        path: dense netCDF file, [tracks, times] arrays.

    Returns:
        dict: number of tracks, median lifetime of the tracks [h], median MCS duration [h] (mcs_duration), median of the per-track mean
        rain rate of the largest precipitation feature [mm/h], share of the MCS time steps with a precipitation feature [%].
    """
    with netCDF4.Dataset(path) as ds:
        duration = np.ma.filled(ds["track_duration"][:].astype("f8"), np.nan)
        mcs_dur = np.ma.filled(ds["mcs_duration"][:].astype("f8"), np.nan)
        base = np.ma.filled(ds["base_time"][:].astype("f8"), np.nan)
        rate = np.ma.filled(ds["pf_rainrate"][:].astype("f8"), np.nan)[:, :, 0]
        npf = np.ma.filled(ds["pf_npf"][:].astype("f8"), np.nan)
        status = np.ma.filled(ds["mcs_status"][:].astype("f8"), np.nan)
    valid = np.isfinite(base) & (base > 0)
    mcs_steps = valid & (status == 1)
    rate = np.where((rate > 0) & valid, rate, np.nan)
    with np.errstate(invalid="ignore"):
        per_track = np.array([np.nanmean(r) if np.isfinite(r).any() else np.nan for r in rate])
    return {"tracks": int(duration.size), "median_lifetime_h": float(np.nanmedian(duration)),
            "median_mcs_duration_h": float(np.nanmedian(mcs_dur)), "median_pf_rainrate": float(np.nanmedian(per_track)),
            "mcs_steps_with_pf_pct": float(100.0 * (npf[mcs_steps] > 0).mean()) if mcs_steps.any() else float("nan")}


def ledger_status(root):
    """The status of every step in the step ledgers of a year (<root>/profile/<job>/step_ledger.jsonl); the latest record counts.

    Args:
        root: root_path of the year.

    Returns:
        dict 'job/step' -> status text.
    """
    out = {}
    for path in sorted(glob.glob(os.path.join(root, "profile", "*", "step_ledger.jsonl"))):
        job = os.path.basename(os.path.dirname(path))
        with open(path) as fh:
            for line in fh:
                rec = json.loads(line)
                out[f"{job}/{rec['step']}"] = rec.get("status", "?")
    return out


def hours_of_year(year):
    """The pixel file names of every hour of a year (mcstrack_YYYYMMDD_HH3000.nc, 00:30 of 1 January to 23:30 of 31 December)."""
    nhours = (366 if calendar.isleap(year) else 365) * 24
    t0 = dt.datetime(year, 1, 1, 0, 30)
    return [f"mcstrack_{t0 + dt.timedelta(hours=h):%Y%m%d_%H%M%S}.nc" for h in range(nhours)]


def check_pixel_files(year, pixel_names, v3_names):
    """Compare the pixel files of a year with its hours and with the IMERG V3 pixel files.

    Args:
        year: calendar year.
        pixel_names: file names of the GSMaP pixel files.
        v3_names: file names of the V3 pixel files of the year, or None when there is no V3 folder.

    Returns:
        (problems, skipped): problem texts, and the missing hours that V3 lacks too (the same MergIR Tb gaps: expected).
    """
    expected = set(hours_of_year(year))
    have = set(pixel_names)
    problems = []
    extra = sorted(have - expected)
    if extra:
        problems.append(f"{len(extra)} pixel files outside the hours of {year}: {extra[:3]}")
    missing = sorted(expected - have)
    if v3_names is None:
        if missing:
            problems.append(f"{len(missing)} hours without a pixel file: {missing[:3]}")
        return problems, []
    v3_missing = expected - set(v3_names)
    only_here = sorted(set(missing) - v3_missing)
    only_v3 = sorted(v3_missing - set(missing))
    if only_here:
        problems.append(f"{len(only_here)} hours missing here but not in IMERG V3: {only_here[:3]}")
    if only_v3:
        problems.append(f"{len(only_v3)} hours present here but missing in IMERG V3: {only_v3[:3]}")
    return problems, sorted(set(missing) & v3_missing)


def check_year(year, root_base=GSMAP_ROOT, v3_root=V3_ROOT):
    """All output checks of one tracked year.

    Args:
        year: calendar year.
        root_base: folder with the yearly root folders.
        v3_root: folder of the IMERG V3 dataset (for the statistics beside GSMaP).

    Returns:
        (problems, summary): list of problem texts (empty = complete) and a dict with the GSMaP and V3 statistics; summary
        'skipped_hours' lists the hours without a pixel file that IMERG V3 lacks too.
    """
    root = os.path.join(root_base, str(year))
    dates = f"{year}0101.0000_{year + 1}0101.0000"
    # pixel files: one per hour, except the hours that V3 lacks too (the Tb of both has too much missing data there)
    pixel = [os.path.basename(f) for f in glob.glob(os.path.join(root, "mcstracking", dates, "mcstrack_*.nc"))]
    v3_dir = os.path.join(v3_root, "mcstracking_mcsmip", dates)
    v3_names = [n for n in os.listdir(v3_dir) if n.startswith("mcstrack_")] if os.path.isdir(v3_dir) else None
    problems, skipped = check_pixel_files(year, pixel, v3_names)
    # 12 monthly rain maps of this year and no other
    months = sorted(os.path.basename(f) for f in glob.glob(os.path.join(root, "stats", "monthly", "mcs_rainmap_*.nc")))
    expected = [f"mcs_rainmap_{year}{m:02d}.nc" for m in range(1, 13)]
    if months != expected:
        problems.append(f"rain maps {months} (expected the 12 months of {year})")
    # final statistics: the row tables and the dense file
    rows = os.path.join(root, "stats", f"mcs_tracks_final_{dates}.rows")
    dense = os.path.join(root, "stats", f"mcs_tracks_final_{dates}.nc")
    for path in (rows, dense):
        if not os.path.exists(path):
            problems.append(f"missing {path}")
    # every step of every job "ok" (13 jobs: 12 track jobs and the stats job)
    status = ledger_status(root)
    jobs = {k.split("/")[0] for k in status}
    if len(jobs) < 13:
        problems.append(f"step ledgers of {len(jobs)} jobs, expected 13")
    problems += [f"step {k}: {v}" for k, v in status.items() if v != "ok"]
    # statistics beside IMERG V3
    summary = {"skipped_hours": skipped}
    if os.path.exists(dense):
        summary["GSMaPv8"] = final_stats_summary(dense)
    v3_file = os.path.join(v3_root, "stats_mcsmip", f"mcsmip_mcs_tracks_final_{dates}.nc")
    if os.path.exists(v3_file):
        summary["IMERGv7 V3"] = final_stats_summary(v3_file)
    return problems, summary


def run_year(args):
    """Subcommand year: print the checks of each year; returns 1 if any year has a problem."""
    bad = 0
    for year in args.years:
        problems, summary = check_year(year, args.root, args.v3_root)
        print(f"{year}: " + ("all outputs complete" if not problems else f"{len(problems)} problems"))
        for p in problems[:30]:
            print(f"   {p}")
        skipped = summary.pop("skipped_hours")
        if skipped:
            print(f"   {len(skipped)} hours skipped for missing MergIR Tb, the same hours as IMERG V3: " + ", ".join(h[9:22] for h in skipped))
        for name, s in summary.items():
            print(f"   {name:11s} " + ", ".join(f"{k} {v:.2f}" if isinstance(v, float) else f"{k} {v}" for k, v in s.items()))
        bad += bool(problems)
    return 1 if bad else 0


def main(argv=None):
    """Command-line entry point."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("v3", help="compare Tb-only fields with the IMERG V3 pixel files")
    s.add_argument("--files", nargs="+", required=True, help="GSMaP cloudid or pixel files (wildcards allowed)")
    s.add_argument("--v3-root", default=V3_ROOT, help="IMERG V3 folder (default: %(default)s)")
    s = sub.add_parser("year", help="output checks of tracked years")
    s.add_argument("--years", type=int, nargs="+", required=True)
    s.add_argument("--root", default=GSMAP_ROOT, help="folder with the yearly roots (default: %(default)s)")
    s.add_argument("--v3-root", default=V3_ROOT, help="IMERG V3 folder (default: %(default)s)")
    args = p.parse_args(argv)
    return run_v3(args) if args.command == "v3" else run_year(args)


if __name__ == "__main__":
    sys.exit(main())
