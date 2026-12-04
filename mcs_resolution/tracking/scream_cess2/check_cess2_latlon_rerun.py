#!/usr/bin/env python
"""
check_cess2_latlon_rerun.py: checks of the SCREAMv1 Cess2 (3-km TUNE) MCS tracking re-run with the latitude-dependent pixel area
(gen_cess2_tracking_campaign.py), by the contents of its outputs (not by the Slurm job state), against the first (fixed-area) run.

Subcommands:
    tb    Compare the fields that do not depend on the pixel area with the files of the first run at the same times: tb (the Tb from the
          catalog OLR) must be identical. The cloud labels (cloudnumber, before and after PF linking) may differ, because the minimum
          cloud area (area_thresh) and the PF link area are now in latitude-dependent km^2: the pixels whose cloud grouping differs are
          counted (0 = the same clouds, whatever their numbers).
    tracks  Outputs of the track jobs, which run without the output checks of the pinned code (its idfeature check lists input files, the
          catalog input has none): one cloudid file for every catalog time of each month, and the pinned tracksingle and gettracks checks.
    run   Outputs of the run: one pixel file for every pixel file of the first run (same times), the monthly rain maps, the final row
          tables, the dense netCDF file and the HEALPix mask, every step "ok" in the step ledgers; then the pixel area that the statistics
          used (total_volrain / total_rain against 123.64 cos(lat) km^2; the first run has 100 km^2) and a table of track statistics
          beside the first run.

Examples (pyflex26.3 python, on a compute node for run):
    python check_cess2_latlon_rerun.py tracks --campaign-dir /pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs/campaign
    python check_cess2_latlon_rerun.py tb --new-root <root> --old-root <old root> --stamps 20190901_000000 20190901_120000
    python check_cess2_latlon_rerun.py run --new-root /pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs \\
        --old-root /pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs_archive_20261202_fixed_area
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys

import netCDF4
import numpy as np

NEW_ROOT = "/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs"
OLD_ROOT = "/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs_archive_20261202_fixed_area"
# Dense statistics of the first run: in the CFS archive since the swap of 2026-12-03 14:00 (E3SM/SCREAMv1/cess2/global/mcs/stats now holds the re-run)
OLD_FINAL = "/global/cfs/cdirs/m1867/zfeng/E3SM/SCREAMv1/cess2/global/mcs/archive_20261202_fixed_area/stats/mcs_tracks_final_20190803.0000_20210306.0000.nc"
CODE_DIR = "/pscratch/sd/f/feng045/tbpf_code_a73fd65"                 # pinned PyFLEXTRKR checkout of the campaign
DATES = "20190803.0000_20210306.0000"
MONTHS = [f"{y}{m:02d}" for y, m in [(2019, m) for m in range(8, 13)] + [(2020, m) for m in range(1, 13)] + [(2021, m) for m in range(1, 4)]]
PIXEL_KM2_EQUATOR = (np.pi * 6371.0 / 180.0 * 0.1) ** 2      # area of a 0.1 x 0.1 degree pixel at the equator, 123.64 km^2
TB_ONLY_FIELDS = ["tb"]
LABEL_FIELDS = ["cloudnumber", "feature_number"]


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
    # Loop over the label pairs, largest overlaps first: every label is used once, the background only with the background
    for k in np.argsort(-counts, kind="stable"):
        i, j = divmod(int(pairs[k]), base)
        if (i == 0) != (j == 0) or i in matched_x or j in matched_y:
            continue
        matched_x.add(i)
        matched_y.add(j)
        same += int(counts[k])
    return int(x.size - same)


def cloudid_file(root, stamp):
    """The cloudid file of a time stamp in a tracking tree: in a month folder (re-run) or directly in tracking/ (first run).

    Args:
        root: root folder of a run.
        stamp: 'YYYYMMDD_HHMMSS'.

    Returns:
        path of the file (the first match), or None.
    """
    hits = sorted(glob.glob(os.path.join(root, "tracking", "[0-9][0-9][0-9][0-9]-[0-9][0-9]", f"cloudid_{stamp}.nc")))
    hits += [p for p in [os.path.join(root, "tracking", f"cloudid_{stamp}.nc")] if os.path.isfile(p)]
    return hits[0] if hits else None


def run_tb(args):
    """Subcommand tb: compare tb (identical) and the cloud grouping (counted) of the cloudid files of both runs; returns 1 if tb differs."""
    bad = 0
    # Loop over the time stamps: tb value by value, the labels as a grouping of the pixels
    for stamp in args.stamps:
        new, old = cloudid_file(args.new_root, stamp), cloudid_file(args.old_root, stamp)
        if new is None or old is None:
            print(f"{stamp}: missing file (new {new}, old {old})")
            bad += 1
            continue
        with netCDF4.Dataset(new) as dn, netCDF4.Dataset(old) as do:
            parts = []
            for v in TB_ONLY_FIELDS:
                a, b = np.ma.filled(dn[v][:].astype("f8"), np.nan), np.ma.filled(do[v][:].astype("f8"), np.nan)
                same = np.array_equal(a, b, equal_nan=True)
                bad += not same
                parts.append(f"{v} {'identical' if same else 'DIFFERS'}")
            for v in LABEL_FIELDS:
                if v in dn.variables and v in do.variables:
                    n = partition_difference(np.ma.filled(dn[v][:], 0), np.ma.filled(do[v][:], 0))
                    parts.append(f"{v} grouping differs in {n} pixels ({100.0 * n / dn[v][:].size:.3f} %)")
        print(f"{stamp}: " + "; ".join(parts))
    return 1 if bad else 0


def catalog_times(catalog_file, source, params):
    """The times of a catalog source [epoch seconds] (the hourly times of the Cess2 output; the model has no 29 February).

    Args:
        catalog_file: intake catalog (yaml).
        source: name of the source in the catalog.
        params: dict of the source parameters (zoom, time).

    Returns:
        numpy array of int64 epoch seconds.
    """
    import intake
    ds = intake.open_catalog(catalog_file)[source](**params).to_dask()
    return ds["time"].values.astype("datetime64[s]").astype(np.int64)


def run_tracks(args):
    """Subcommand tracks: the outputs of every track job (run without the output checks of the pinned code); returns 1 on a problem.

    For every track job of the campaign (jobs.json): one cloudid file for every catalog time of its period (start and end included), and the
    tracksingle and gettracks checks of the pinned code (a track file for every pair of consecutive cloudid files closer than timegap, a
    tracknumbers file of the period).
    """
    # The pinned code first on the path, then its config reader and step checks
    sys.path.insert(0, args.code_dir)
    from pyflextrkr.ft_utilities import load_config
    from pyflextrkr.step_outputs import _cloudid_files, check_step_outputs
    with open(os.path.join(args.campaign_dir, "jobs.json")) as f:
        jobs = [j for j in json.load(f) if j["kind"] == "track"]
    times = None
    bad = 0
    # Loop over the track jobs: cloudid files against the catalog times, then the pinned checks of tracksingle and gettracks
    for job in jobs:
        config = load_config(job["config"], make_dirs=False)
        if times is None:
            times = catalog_times(config["catalog_file"], config["catalog_source"], config.get("catalog_params", {}))
        files, _ = _cloudid_files(config)
        expected = int(((times >= config["start_basetime"]) & (times <= config["end_basetime"])).sum())
        problems = [] if len(files) == expected else [f"{len(files)} cloudid files for {expected} catalog times"]
        for step in ("tracksingle", "gettracks"):
            ok, message = check_step_outputs(step, config, strict=True)
            if not ok:
                problems.append(f"{step}: {message}")
        print(f"{job['name']}: " + ("ok" if not problems else "; ".join(problems)) + f" ({len(files)} cloudid files, {config['startdate']} .. {config['enddate']})")
        bad += bool(problems)
    return 1 if bad else 0


def ledger_status(root):
    """The status of every step in the step ledgers of a run (<root>/profile/<job>/step_ledger.jsonl); the latest record counts.

    Args:
        root: root folder of the run.

    Returns:
        dict 'job/step' -> status text.
    """
    out = {}
    # Loop over the ledgers of the jobs, then over their records in time order
    for path in sorted(glob.glob(os.path.join(root, "profile", "*", "step_ledger.jsonl"))):
        job = os.path.basename(os.path.dirname(path))
        with open(path) as fh:
            for line in fh:
                rec = json.loads(line)
                out[f"{job}/{rec['step']}"] = rec.get("status", "?")
    return out


def final_stats_summary(path):
    """Track statistics of a dense final MCS statistics file (mcs_tracks_final_*.nc), including the pixel area that it used.

    Args:
        path: dense netCDF file, [tracks, times] arrays.

    Returns:
        dict: tracks, median lifetime [h], median MCS duration [h], median lifetime-max cloud-shield area [km^2], total rain of all rows
        [mm/h x pixels], the pixel area of the rain volume (total_volrain / total_rain, median [km^2]) and its ratio to 123.64 cos(meanlat)
        (median, 1st and 99th percentile; 1 = latitude-dependent area, 100 / (123.64 cos(lat)) = fixed 100 km^2).
    """
    with netCDF4.Dataset(path) as ds:
        duration = np.ma.filled(ds["track_duration"][:].astype("f8"), np.nan)
        mcs_dur = np.ma.filled(ds["mcs_duration"][:].astype("f8"), np.nan)
        ccs = np.ma.filled(ds["ccs_area"][:].astype("f8"), np.nan)
        lat = np.ma.filled(ds["meanlat"][:].astype("f8"), np.nan)
        rain = np.ma.filled(ds["total_rain"][:].astype("f8"), np.nan)
        vol = np.ma.filled(ds["total_volrain"][:].astype("f8"), np.nan)
    # The pixel area of the rain volume, per row with rain: the rain-weighted pixel area of the cloud
    ok = np.isfinite(rain) & np.isfinite(vol) & np.isfinite(lat) & (rain > 0)
    pixel = vol[ok] / rain[ok]
    ratio = pixel / (PIXEL_KM2_EQUATOR * np.cos(np.deg2rad(lat[ok])))
    with np.errstate(invalid="ignore"):
        ccs_max = np.nanmax(np.where(np.isfinite(ccs), ccs, -np.inf), axis=1)
    return {"tracks": int(duration.size), "median_lifetime_h": float(np.nanmedian(duration)), "median_mcs_duration_h": float(np.nanmedian(mcs_dur)),
            "median_max_ccs_area_km2": float(np.median(ccs_max[np.isfinite(ccs_max)])), "sum_total_rain": float(np.nansum(rain)),
            "median_pixel_km2": float(np.median(pixel)) if pixel.size else float("nan"),
            "ratio_to_latlon_p50": float(np.median(ratio)) if ratio.size else float("nan"),
            "ratio_to_latlon_p01": float(np.percentile(ratio, 1)) if ratio.size else float("nan"),
            "ratio_to_latlon_p99": float(np.percentile(ratio, 99)) if ratio.size else float("nan")}


def check_run(new_root, old_root, old_final, dates=DATES, months=MONTHS, njobs=None):
    """All output checks of the re-run.

    Args:
        new_root: root folder of the re-run.
        old_root: root folder of the first run (its pixel files are the reference times).
        old_final: dense final statistics of the first run (None: no comparison).
        dates: '<start>_<end>' of the run.
        months: YYYYMM of the expected monthly rain maps.
        njobs: expected number of jobs with a step ledger (default: one track job per month + the stats job).

    Returns:
        (problems, summary): list of problem texts (empty = complete) and {run label: final_stats_summary}.
    """
    problems = []
    # Pixel files: the same times as the first run
    new_pix = {os.path.basename(f) for f in glob.glob(os.path.join(new_root, "mcstracking", dates, "mcstrack_*.nc"))}
    old_pix = {os.path.basename(f) for f in glob.glob(os.path.join(old_root, "mcstracking", dates, "mcstrack_*.nc"))}
    if not old_pix:
        problems.append(f"no pixel files of the first run in {old_root}")
    if new_pix != old_pix:
        problems.append(f"pixel files: {len(new_pix)} here, {len(old_pix)} in the first run; only here {sorted(new_pix - old_pix)[:3]}, "
                        f"only in the first run {sorted(old_pix - new_pix)[:3]}")
    # Monthly rain maps, exactly the months of the run
    maps = sorted(os.path.basename(f) for f in glob.glob(os.path.join(new_root, "stats", "monthly", "mcs_rainmap_*.nc")))
    expected = [f"mcs_rainmap_{m}.nc" for m in months]
    if maps != expected:
        problems.append(f"rain maps {maps[:2]}... ({len(maps)}), expected {len(expected)}: {expected[0]} .. {expected[-1]}")
    # Final statistics (row tables, dense file) and the HEALPix mask
    dense = os.path.join(new_root, "stats", f"mcs_tracks_final_{dates}.nc")
    for path in [os.path.join(new_root, "stats", f"{b}{dates}.rows") for b in ("mcs_tracks_", "mcs_tracks_pf_", "mcs_tracks_robust_", "mcs_tracks_final_")] + [dense]:
        if not os.path.exists(path):
            problems.append(f"missing {path}")
    if not glob.glob(os.path.join(new_root, "mcstracking", f"*_hp8_*{dates}.zarr")):
        problems.append(f"no HEALPix mask zarr in {os.path.join(new_root, 'mcstracking')}")
    # Every step of every job "ok"
    status = ledger_status(new_root)
    jobs = {k.split("/")[0] for k in status}
    njobs = len(months) + 1 if njobs is None else njobs
    if len(jobs) != njobs:
        problems.append(f"step ledgers of {len(jobs)} jobs, expected {njobs}")
    problems += [f"step {k}: {v}" for k, v in status.items() if v != "ok"]
    # Track statistics of both runs
    summary = {}
    if os.path.exists(dense):
        summary["re-run (latlon)"] = final_stats_summary(dense)
    if old_final and os.path.exists(old_final):
        summary["first run (fixed)"] = final_stats_summary(old_final)
    return problems, summary


def run_run(args):
    """Subcommand run: print the checks and the statistics; returns 1 if there is a problem."""
    months = args.months if args.months else MONTHS
    problems, summary = check_run(args.new_root, args.old_root, args.old_final, args.dates, months, args.njobs)
    print("all outputs complete" if not problems else f"{len(problems)} problems")
    for p in problems[:30]:
        print(f"   {p}")
    # One line per statistic, the runs side by side
    names = list(summary)
    if names:
        print(f"   {'statistic':26s} " + " ".join(f"{n:>20s}" for n in names))
        for key in summary[names[0]]:
            print(f"   {key:26s} " + " ".join(f"{summary[n][key]:20.4g}" for n in names))
    return 1 if problems else 0


def main(argv=None):
    """Command-line entry point."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("tb", help="compare tb and the cloud grouping with the first run")
    s.add_argument("--stamps", nargs="+", required=True, help="time stamps YYYYMMDD_HHMMSS")
    s.add_argument("--new-root", default=NEW_ROOT, help="root of the re-run (default: %(default)s)")
    s.add_argument("--old-root", default=OLD_ROOT, help="root of the first run (default: %(default)s)")
    s = sub.add_parser("tracks", help="outputs of the track jobs (cloudid files, track files, tracknumbers)")
    s.add_argument("--campaign-dir", default=os.path.join(NEW_ROOT, "campaign"), help="campaign folder with jobs.json (default: %(default)s)")
    s.add_argument("--code-dir", default=CODE_DIR, help="pinned PyFLEXTRKR checkout (default: %(default)s)")
    s = sub.add_parser("run", help="output checks of the re-run")
    s.add_argument("--new-root", default=NEW_ROOT, help="root of the re-run (default: %(default)s)")
    s.add_argument("--old-root", default=OLD_ROOT, help="root of the first run (default: %(default)s)")
    s.add_argument("--old-final", default=OLD_FINAL, help="dense final statistics of the first run (default: %(default)s)")
    s.add_argument("--dates", default=DATES, help="<start>_<end> of the run (default: %(default)s)")
    s.add_argument("--months", nargs="+", default=None, help="YYYYMM of the expected rain maps (default: 201908 .. 202103)")
    s.add_argument("--njobs", type=int, default=None, help="expected jobs with a step ledger (default: months + 1)")
    args = p.parse_args(argv)
    return {"tb": run_tb, "tracks": run_tracks, "run": run_run}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
