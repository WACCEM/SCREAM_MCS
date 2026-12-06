#!/usr/bin/env python
"""
combine_ir_gsmap.py: hourly combined files of 30-min MergIR Tb and GSMaP V8 hourly precipitation for PyFLEXTRKR.

For every hour one output file is made, with the same layout and name as the combined MergIR Tb + IMERG files that the global MCS
tracking reads:

  * ``Tb(time=2, lat, lon)``            copied from the Tb + IMERG file (the IMERG field is left out);
  * ``precipitation(time=2, lat, lon)`` the 60S-60N rows of GSMaP ``hourlyPrecipRate`` of that hour, REPEATED at both times
    (the IMERG files repeat the hourly mean the same way; PyFLEXTRKR with ``clouddatasource: gpmirimerg`` reads the first one);
  * ``lat``, ``lon``, ``time``          copied from the Tb file.

No remapping: the GSMaP cell centres are the Tb cell centres. That is checked in every file (``grid_tolerance``), together with the
time stamps of both inputs. GSMaP fill values become NaN. An hour whose valid values are all exactly zero is a defective file and is
written as missing (``mask_all_zero``), flagged in the file and in the report. GSMaP also holds small negative values (down to
-0.07 mm/h, numerical noise of the product): down to -``negative_zero_tolerance`` (0.1 mm/h) they are set to 0 and counted; a lower
value that is not the fill value is not a rain rate and becomes NaN (flagged).

Subcommands:
    run            combine the hours of a period with a process pool (existing files are skipped, files appear only when complete)
    check-outputs  outputs of the period against the expected hours, leftovers, and the flagged hours of all run reports
    verify         compare a random sample of output files with the inputs, read independently (bit for bit)

Examples:
    python combine_ir_gsmap.py run --config config/gsmap_v8.yaml --start 2010-01-01 --end 2010-01-02 --workers 32
    python combine_ir_gsmap.py check-outputs --config config/gsmap_v8.yaml
    python combine_ir_gsmap.py verify --config config/gsmap_v8.yaml --n 50
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import datetime as dt
import glob
import multiprocessing as mp
import os
import random
import re
import sys
import time
from pathlib import Path

import netCDF4
import numpy as np
import yaml

# Keys that must exist in the configuration, as (section, key); section None = top level
REQUIRED_KEYS = [(None, "name"), (None, "period"), (None, "grid_tolerance"), (None, "mask_all_zero"), (None, "negative_zero_tolerance"),
                 ("tb", "root"), ("tb", "pattern"), ("tb", "var"),
                 ("gsmap", "root"), ("gsmap", "pattern"), ("gsmap", "var"), ("gsmap", "lat_name"), ("gsmap", "lon_name"), ("gsmap", "product"),
                 ("output", "root"), ("output", "pattern"), ("output", "precip_var"), ("output", "deflate")]
# Largest share of failed hours before the exit code reports the run as broken beyond single bad files (any failure gives exit code 1)
MAX_FAILED_FRACTION = 0.05
# Allowed difference [s] between a time of a Tb file and the expected time (the times are stored as float days since 1970)
TIME_TOLERANCE_S = 60.0
# Columns of the report CSV
REPORT_COLUMNS = ["time", "status", "seconds", "missing_frac", "mean_valid", "max", "negative_zeroed", "negative_masked", "min_negative", "flags",
                  "message"]


# ======================================================================================================================================
# Configuration and file names
# ======================================================================================================================================
def load_config(path):
    """Read and check the YAML configuration.

    Args:
        path: configuration file.

    Returns:
        dict of the configuration; ``period`` holds ``start`` and ``end`` as ``datetime.date``.

    Raises:
        ValueError: a required key is missing or the period is reversed.
    """
    with open(path) as fh:
        cfg = yaml.safe_load(fh)
    # every required key must be there (no silent defaults for paths or the variable name)
    for section, key in REQUIRED_KEYS:
        holder = cfg if section is None else cfg.get(section, {})
        if key not in holder:
            raise ValueError(f"{path}: key '{key}' is missing" + (f" in section '{section}'" if section else ""))
    # YAML reads YYYY-MM-DD as a date; a quoted string is converted too
    for k in ("start", "end"):
        v = cfg["period"][k]
        cfg["period"][k] = v if isinstance(v, dt.date) else dt.date.fromisoformat(str(v))
    if cfg["period"]["end"] < cfg["period"]["start"]:
        raise ValueError(f"{path}: period end {cfg['period']['end']} is before start {cfg['period']['start']}")
    return cfg


def hours_of_period(start, end):
    """All hours from 00:00 of ``start`` to 23:00 of ``end`` (both days included, Gregorian calendar).

    Args:
        start, end: ``datetime.date``.

    Returns:
        list of ``datetime.datetime`` (naive, UTC).
    """
    t = dt.datetime(start.year, start.month, start.day)
    last = dt.datetime(end.year, end.month, end.day, 23)
    hours = []
    # step hour by hour over the period
    while t <= last:
        hours.append(t)
        t += dt.timedelta(hours=1)
    return hours


def _fields(t):
    """The placeholders of a file pattern for the hour ``t`` (datetime): year, ymd, ymdh, hour."""
    return {"year": f"{t:%Y}", "ymd": f"{t:%Y%m%d}", "ymdh": f"{t:%Y%m%d%H}", "hour": f"{t:%H}"}


def tb_path(cfg, t):
    """Path of the Tb input file of the hour ``t``."""
    return os.path.join(cfg["tb"]["root"], cfg["tb"]["pattern"].format(**_fields(t)))


def out_path(cfg, t):
    """Path of the output file of the hour ``t``."""
    return os.path.join(cfg["output"]["root"], cfg["output"]["pattern"].format(**_fields(t)))


def gsmap_path(cfg, t):
    """Path of the GSMaP file of the hour ``t``.

    Args:
        cfg: configuration.
        t: ``datetime.datetime`` of the hour.

    Returns:
        the only file that matches the pattern.

    Raises:
        FileNotFoundError: no file matches.
        ValueError: more than one file matches (two versions of one hour: it is not clear which one is right).
    """
    pattern = os.path.join(cfg["gsmap"]["root"], cfg["gsmap"]["pattern"].format(**_fields(t)))
    found = sorted(glob.glob(pattern))
    if not found:
        raise FileNotFoundError(f"no GSMaP file matches {pattern}")
    if len(found) > 1:
        raise ValueError(f"{len(found)} GSMaP files match {pattern}: {[os.path.basename(f) for f in found]}")
    return found[0]


# ======================================================================================================================================
# Reading the inputs
# ======================================================================================================================================
def gsmap_time(units, value):
    """The time of a GSMaP file from its ``Time`` variable.

    Args:
        units: units attribute, ``'1hour since YYYY-MM-DD HH:MM:S.S'``.
        value: value of the variable (hours after the reference time).

    Returns:
        ``datetime.datetime`` (UTC, naive).

    Raises:
        ValueError: the units do not have that form.
    """
    m = re.fullmatch(r"\s*1\s*hour since (\d{4})-(\d{2})-(\d{2}) (\d{1,2}):(\d{1,2}):[\d.]+\s*", str(units))
    if not m:
        raise ValueError(f"unknown GSMaP time units: {units!r}")
    y, mo, d, h, mi = (int(g) for g in m.groups())
    return dt.datetime(y, mo, d, h, mi) + dt.timedelta(hours=float(value))


def row_slice(src, dst, tol, name):
    """The slice of ``src`` cell centres that equals ``dst``.

    Args:
        src: 1-D ascending cell centres of the input grid.
        dst: 1-D ascending cell centres that are wanted (a contiguous part of ``src``).
        tol: largest allowed difference in degrees.
        name: axis name for the error message.

    Returns:
        ``slice`` such that ``src[slice]`` equals ``dst`` within ``tol``.

    Raises:
        ValueError: no contiguous part of ``src`` equals ``dst`` within ``tol`` (the grids differ: the data would need remapping).
    """
    src, dst = np.asarray(src, dtype="f8"), np.asarray(dst, dtype="f8")
    i0 = int(np.argmin(np.abs(src - dst[0])))
    part = src[i0:i0 + dst.size]
    if part.size != dst.size or np.max(np.abs(part - dst)) > tol:
        worst = np.max(np.abs(part - dst)) if part.size == dst.size else np.nan
        raise ValueError(f"{name}: the GSMaP cell centres are not the Tb cell centres (size {part.size} of {dst.size}, largest difference {worst}); "
                         "the grids differ, GSMaP would have to be remapped")
    return slice(i0, i0 + dst.size)


def read_tb(cfg, path, t):
    """Read Tb, the coordinates and their attributes from a Tb + IMERG file, and check its two times.

    Args:
        cfg: configuration.
        path: input file.
        t: expected hour (``datetime.datetime``); the file must hold ``t`` and ``t`` + 30 min.

    Returns:
        dict with ``tb`` (float32 [2, lat, lon], NaN = missing), ``lat``, ``lon``, ``time`` (raw values), ``attrs`` (variable name ->
        attribute dict, without _FillValue), ``chunks`` (chunk sizes of Tb).

    Raises:
        ValueError: the file does not have two times, or they are not the hour and the half hour.
    """
    with netCDF4.Dataset(path) as ds:
        ds.set_auto_maskandscale(False)                       # raw values: NaN stays NaN, nothing is rescaled
        times = np.array(ds["time"][:], dtype="f8")
        if times.size != 2:
            raise ValueError(f"{path}: {times.size} times, expected 2 (hh:00 and hh:30)")
        # compare both times with the hour and the half hour of the file name
        decoded = netCDF4.num2date(times, ds["time"].units, getattr(ds["time"], "calendar", "standard"),
                                   only_use_cftime_datetimes=False, only_use_python_datetimes=True)
        expected = [t, t + dt.timedelta(minutes=30)]
        if any(abs((a - b).total_seconds()) > TIME_TOLERANCE_S for a, b in zip(decoded, expected)):
            raise ValueError(f"{path}: times {list(decoded)} are not {expected}")
        tbv = ds[cfg["tb"]["var"]]
        chunks = tbv.chunking()
        out = {"tb": np.array(tbv[:], dtype="f4"), "lat": np.array(ds["lat"][:]), "lon": np.array(ds["lon"][:]), "time": times,
               "chunks": None if chunks == "contiguous" else list(chunks)}
        # attributes of the variables that are copied (the fill value is set when the variable is made)
        out["attrs"] = {name: {k: ds[name].getncattr(k) for k in ds[name].ncattrs() if k != "_FillValue"}
                        for name in (cfg["tb"]["var"], "lat", "lon", "time")}
    return out


def read_gsmap(cfg, path, t, lat, lon):
    """Read the rows of one GSMaP hour that match the Tb grid.

    Args:
        cfg: configuration.
        path: GSMaP file.
        t: expected hour (``datetime.datetime``).
        lat, lon: cell centres of the Tb grid (the output grid).

    Returns:
        (precip, negatives): float32 array [lat, lon] with NaN where GSMaP has its fill value; ``negatives`` is a dict with ``zeroed``
        (tiny negative values >= -negative_zero_tolerance set to 0), ``masked`` (lower values, set to NaN) and ``minimum`` (the lowest
        negative value that is not the fill value, NaN if there is none).

    Raises:
        ValueError: wrong time stamp, or the grids differ.
    """
    gs = cfg["gsmap"]
    with netCDF4.Dataset(path) as ds:
        ds.set_auto_maskandscale(False)                       # raw values: the fill value is replaced below
        # the time stamp inside the file must be the hour of its name
        tfile = gsmap_time(ds["Time"].units, ds["Time"][0])
        if abs((tfile - t).total_seconds()) > TIME_TOLERANCE_S:
            raise ValueError(f"{path}: the file holds {tfile}, expected {t}")
        # the rows and columns with the same cell centres as the Tb grid
        ylat = row_slice(ds[gs["lat_name"]][:], lat, float(cfg["grid_tolerance"]), "latitude")
        xlon = row_slice(ds[gs["lon_name"]][:], lon, float(cfg["grid_tolerance"]), "longitude")
        v = ds[gs["var"]]
        precip = np.array(v[0, ylat, xlon], dtype="f4")
        fill = np.float32(v.getncattr("_FillValue")) if "_FillValue" in v.ncattrs() else np.float32(-9999.9)
    return clean_rain(precip, fill, float(cfg["negative_zero_tolerance"]))


def clean_rain(precip, fill, tolerance):
    """Replace the fill value and negative values of a raw rain field (in place).

    Args:
        precip: float32 array with the raw values.
        fill: fill value of the variable (becomes NaN).
        tolerance: negative values down to -tolerance are noise of the product and become 0; lower ones become NaN.

    Returns:
        (precip, negatives) as :func:`read_gsmap`.
    """
    is_fill = np.isclose(precip, fill, rtol=1e-6, atol=0.0)
    negative = (precip < 0) & ~is_fill
    tiny = negative & (precip >= -tolerance)
    bad = negative & ~tiny
    negatives = {"zeroed": int(tiny.sum()), "masked": int(bad.sum()), "minimum": float(precip[negative].min()) if negative.any() else float("nan")}
    precip[tiny] = 0.0
    precip[is_fill | bad] = np.nan
    return precip, negatives


def quality_control(precip, mask_all_zero):
    """Statistics of one precipitation field and the all-zero test.

    Args:
        precip: float32 [lat, lon], NaN = missing. Changed in place when the all-zero field is masked.
        mask_all_zero: if True, a field whose valid values are all exactly 0 is set to NaN everywhere.

    Returns:
        (stats, flags): ``stats`` has missing_frac (before masking), mean_valid, max (NaN without valid values); ``flags`` is a list of
        text flags ('all_zero_masked' or 'all_zero').
    """
    valid = ~np.isnan(precip)
    stats = {"missing_frac": float(1.0 - valid.mean()),
             "mean_valid": float(precip[valid].mean()) if valid.any() else float("nan"),
             "max": float(precip[valid].max()) if valid.any() else float("nan")}
    flags = []
    # global (60S-60N) rain cannot be exactly zero: an all-zero hour is a defective file, not a dry hour
    if valid.any() and stats["max"] == 0.0:
        if mask_all_zero:
            precip[:] = np.nan
            flags.append("all_zero_masked")
        else:
            flags.append("all_zero")
    return stats, flags


# ======================================================================================================================================
# Writing one hour
# ======================================================================================================================================
def write_combined(path, cfg, tbd, precip, gsmap_file, tb_file, flags, n_zeroed=0):
    """Write one combined file (the caller passes a temporary name and renames it afterwards).

    Args:
        path: output file name.
        cfg: configuration.
        tbd: dict of :func:`read_tb`.
        precip: float32 [lat, lon] precipitation of the hour (NaN = missing).
        gsmap_file, tb_file: input files (recorded in the attributes).
        flags: list of quality flags (recorded in the attribute ``data_flags``).
        n_zeroed: number of tiny negative values that were set to 0 (recorded in an attribute; default 0).
    """
    deflate = int(cfg["output"]["deflate"])
    pname = cfg["output"]["precip_var"]
    tbname = cfg["tb"]["var"]
    nlat, nlon = precip.shape
    chunks = tbd["chunks"] or [1, nlat, nlon]
    with netCDF4.Dataset(path, "w", format="NETCDF4") as ds:
        ds.createDimension("time", None)
        ds.createDimension("lat", nlat)
        ds.createDimension("lon", nlon)
        # coordinates: same values, types and attributes as the Tb file
        for name, dims, values in (("time", ("time",), tbd["time"]), ("lat", ("lat",), tbd["lat"]), ("lon", ("lon",), tbd["lon"])):
            v = ds.createVariable(name, values.dtype, dims)
            v.setncatts(tbd["attrs"][name])
            v.set_auto_maskandscale(False)
            v[:] = values
        # Tb, copied bit for bit, with the compression and chunks of the source
        v = ds.createVariable(tbname, "f4", ("time", "lat", "lon"), zlib=deflate > 0, complevel=deflate, shuffle=True, chunksizes=chunks,
                              fill_value=np.float32(np.nan))
        v.setncatts(tbd["attrs"][tbname])
        v.set_auto_maskandscale(False)
        v[:] = tbd["tb"]
        # precipitation: the hourly rain of GSMaP at both Tb times, as the IMERG combined files hold it
        v = ds.createVariable(pname, "f4", ("time", "lat", "lon"), zlib=deflate > 0, complevel=deflate, shuffle=True, chunksizes=chunks,
                              fill_value=np.float32(np.nan))
        v.setncatts({"long_name": "precipitation", "units": "mm/hr",
                     "description": f"{cfg['gsmap']['product']} {cfg['gsmap']['var']}: mean rain rate of the hour that starts at the first time of "
                                    "the file, repeated at both times", "source_variable": cfg["gsmap"]["var"]})
        v.set_auto_maskandscale(False)
        v[:] = np.broadcast_to(precip, (2, nlat, nlon))
        # global attributes: what the file is made of
        ds.setncatts({"title": f"MergIR 30-min brightness temperature and {cfg['gsmap']['product']} hourly precipitation, 0.1 degree, 60S-60N",
                      "Tb_source_file": os.path.abspath(tb_file), "precipitation_source_file": os.path.abspath(gsmap_file),
                      "precipitation_product": cfg["gsmap"]["product"], "precipitation_source_variable": cfg["gsmap"]["var"],
                      "regridding": "none: the GSMaP cell centres are the Tb cell centres; the 60S-60N rows are copied",
                      "data_flags": " ".join(flags) if flags else "none",
                      "tiny_negative_values_set_to_zero": np.int32(n_zeroed),
                      "history": f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ} combine_ir_gsmap.py"})


def combine_hour(cfg, t, overwrite=False):
    """Make the combined file of one hour.

    Args:
        cfg: configuration.
        t: hour (``datetime.datetime``).
        overwrite: make the file again when it exists (default False).

    Returns:
        dict with the report columns: time, status ('written', 'skipped' or 'failed'), seconds, missing_frac, mean_valid, max,
        negative_zeroed, negative_masked, min_negative, flags (text), message. Errors are caught and reported, so one bad hour does not stop a run.
    """
    row = dict.fromkeys(REPORT_COLUMNS, "")
    row.update(time=f"{t:%Y-%m-%dT%H:%M}", status="failed", seconds=0.0)
    t0 = time.time()
    out = out_path(cfg, t)
    part = os.path.join(os.path.dirname(out), f".{os.path.basename(out)}.{os.getpid()}.part")
    try:
        if os.path.exists(out) and not overwrite:
            row["status"] = "skipped"
            return row
        # the two inputs of the hour
        tfile = tb_path(cfg, t)
        gfile = gsmap_path(cfg, t)
        tbd = read_tb(cfg, tfile, t)
        precip, negatives = read_gsmap(cfg, gfile, t, tbd["lat"], tbd["lon"])
        stats, flags = quality_control(precip, bool(cfg["mask_all_zero"]))
        if negatives["masked"]:
            flags.append("negative_values_masked")
        # write under a hidden temporary name and rename, so a file with the final name is always complete
        os.makedirs(os.path.dirname(out), exist_ok=True)
        write_combined(part, cfg, tbd, precip, gfile, tfile, flags, negatives["zeroed"])
        os.replace(part, out)
        row.update(status="written", negative_zeroed=negatives["zeroed"], negative_masked=negatives["masked"],
                   min_negative=f"{negatives['minimum']:.6g}", flags=" ".join(flags), **{k: f"{v:.6g}" for k, v in stats.items()})
    except Exception as exc:  # noqa: BLE001 - recorded in the report, the other hours go on
        row["message"] = f"{type(exc).__name__}: {exc}"
        if os.path.exists(part):
            os.remove(part)
    finally:
        row["seconds"] = round(time.time() - t0, 2)
    return row


# ======================================================================================================================================
# Process pool, report
# ======================================================================================================================================
def _init_worker():
    """Pool initializer: single-threaded native libraries and no HDF5 file locks (they hang on the parallel file systems)."""
    os.environ.update({"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "HDF5_USE_FILE_LOCKING": "FALSE"})


def run_hours(cfg, hours, workers, overwrite=False, progress_every=500):
    """Combine a list of hours with ``workers`` processes.

    Args:
        cfg: configuration.
        hours: list of ``datetime.datetime``.
        workers: number of processes (1 = serial in this process).
        overwrite: make existing files again (default False).
        progress_every: print a progress line every this many finished hours (default 500).

    Returns:
        list of report rows (one per hour, in the order of ``hours``).
    """
    n = len(hours)
    rows = [None] * n
    t0 = time.time()

    def note(done):
        """Print one progress line."""
        rate = done / max(time.time() - t0, 1e-6)
        n_failed = sum(1 for r in rows if r is not None and r["status"] == "failed")
        print(f"{done}/{n} hours, {n_failed} failed, {rate * 60:.0f} files/min", flush=True)

    # serial run (tests and debugging)
    if workers <= 1:
        for i, t in enumerate(hours):
            rows[i] = combine_hour(cfg, t, overwrite)
            if (i + 1) % progress_every == 0 or i + 1 == n:
                note(i + 1)
        return rows
    # process pool: forkserver workers with numpy and netCDF4 preloaded
    ctx = mp.get_context("forkserver")
    ctx.set_forkserver_preload(["numpy", "netCDF4"])
    with cf.ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=_init_worker) as pool:
        futures = {pool.submit(combine_hour, cfg, t, overwrite): i for i, t in enumerate(hours)}
        # collect the results as they finish
        for done, fut in enumerate(cf.as_completed(futures), start=1):
            i = futures[fut]
            try:
                rows[i] = fut.result()
            except Exception as exc:  # noqa: BLE001 - a killed worker (e.g. memory) gives a failed row
                rows[i] = dict.fromkeys(REPORT_COLUMNS, "")
                rows[i].update(time=f"{hours[i]:%Y-%m-%dT%H:%M}", status="failed", message=f"worker died: {exc}")
            if done % progress_every == 0 or done == n:
                note(done)
    return rows


def write_report(cfg, rows, label):
    """Write the report CSV into ``<output root>/_reports/``.

    Args:
        cfg: configuration.
        rows: report rows.
        label: text in the file name.

    Returns:
        path of the CSV file.
    """
    folder = Path(cfg["output"]["root"]) / "_reports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"combine_{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%S%fZ}_{label}.csv"
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=REPORT_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return str(path)


def flagged_hours(cfg):
    """The quality flags of every hour from all run reports (the latest 'written' row of an hour counts).

    Args:
        cfg: configuration.

    Returns:
        dict hour text -> report row, only for hours with a flag.
    """
    folder = Path(cfg["output"]["root"]) / "_reports"
    latest = {}
    # reports in time order (the file name starts with the UTC time), so a later run replaces an earlier one
    for path in sorted(folder.glob("combine_*.csv")):
        with open(path, newline="") as fh:
            for row in csv.DictReader(fh):
                if row["status"] == "written":
                    latest[row["time"]] = row
    return {k: v for k, v in latest.items() if v["flags"]}


# ======================================================================================================================================
# check-outputs and verify
# ======================================================================================================================================
def check_outputs(cfg, start, end):
    """Compare the output files of a period with its hours.

    Args:
        cfg: configuration.
        start, end: ``datetime.date``.

    Returns:
        (per_year, missing, leftovers): per_year maps year -> (found, expected); missing is the list of hours without a file; leftovers are
        the ``.part`` files of interrupted runs.
    """
    per_year, missing = {}, []
    # one directory listing per year is much faster than one test per file
    listings = {}
    for t in hours_of_period(start, end):
        out = out_path(cfg, t)
        folder = os.path.dirname(out)
        if folder not in listings:
            listings[folder] = set(os.listdir(folder)) if os.path.isdir(folder) else set()
        found, expected = per_year.get(t.year, (0, 0))
        ok = os.path.basename(out) in listings[folder]
        per_year[t.year] = (found + ok, expected + 1)
        if not ok:
            missing.append(t)
    leftovers = sorted(os.path.join(f, n) for f, names in listings.items() for n in names if n.endswith(".part"))
    return per_year, missing, leftovers


def verify_hour(cfg, t):
    """Compare the output file of one hour with its inputs, read with xarray (a path independent of the writer).

    Args:
        cfg: configuration.
        t: hour (``datetime.datetime``).

    Returns:
        list of problem texts (empty: Tb, coordinates and times are bit-identical to the Tb file, and both precipitation times equal the
        GSMaP rows bit for bit, apart from the rule for negative values, with the same missing cells; an all-zero-masked hour is all
        missing).
    """
    import xarray as xr

    problems = []
    tbname, pname, gvar = cfg["tb"]["var"], cfg["output"]["precip_var"], cfg["gsmap"]["var"]
    gs = cfg["gsmap"]
    with xr.open_dataset(out_path(cfg, t)) as out, xr.open_dataset(tb_path(cfg, t)) as src:
        # Tb and the coordinates against the Tb input
        if not np.array_equal(out[tbname].values, src[tbname].values, equal_nan=True) or out[tbname].dtype != src[tbname].dtype:
            problems.append("Tb differs from the Tb input")
        for c in ("lat", "lon", "time"):
            if not np.array_equal(out[c].values, src[c].values):
                problems.append(f"{c} differs from the Tb input")
        precip = out[pname].values
        flags = out.attrs.get("data_flags", "none")
        lat, lon = out["lat"].values, out["lon"].values
    with xr.open_dataset(gsmap_path(cfg, t), decode_times=False) as g:
        tol = float(cfg["grid_tolerance"])
        # the GSMaP cells whose centre is the output cell centre (selection by coordinate value, not by index)
        sub = g[gvar].isel(Time=0).sel({gs["lat_name"]: slice(lat[0] - tol, lat[-1] + tol), gs["lon_name"]: slice(lon[0] - tol, lon[-1] + tol)})
        ref = sub.values.astype("f4")
    # the same rules, written out again: noise just below 0 is 0, any other negative value is missing (the fill value is NaN already)
    tol_neg = float(cfg["negative_zero_tolerance"])
    ref = np.where((ref < 0) & (ref >= -tol_neg), np.float32(0.0), ref)
    ref = np.where(ref < 0, np.float32(np.nan), ref)
    if "all_zero_masked" in flags:
        # the whole hour is written as missing; the input must really be all zero where it is valid
        if not (np.isnan(precip).all() and np.nanmax(ref) == 0.0):
            problems.append("flagged all_zero_masked, but the output is not all missing or the input is not all zero")
    else:
        for k in range(2):
            if not np.array_equal(precip[k], ref, equal_nan=True):
                problems.append(f"{pname}[{k}] differs from GSMaP {gvar}")
    return problems


# ======================================================================================================================================
# Command line
# ======================================================================================================================================
def parse_args(argv=None):
    """Command-line arguments (see the module docstring)."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("run", "check-outputs", "verify"):
        s = sub.add_parser(name)
        s.add_argument("--config", required=True, help="YAML configuration")
        s.add_argument("--start", type=dt.date.fromisoformat, help="first day (default: period start of the config)")
        s.add_argument("--end", type=dt.date.fromisoformat, help="last day (default: period end of the config)")
        if name == "run":
            s.add_argument("--workers", type=int, default=0, help="processes (default 0: all physical cores of the node, at most 128)")
            s.add_argument("--task-id", type=int, default=0, help="this array task (default 0)")
            s.add_argument("--n-tasks", type=int, default=1, help="number of array tasks; task i takes every n-th hour (default 1)")
            s.add_argument("--overwrite", action="store_true", help="make existing files again")
            s.add_argument("--label", default="run", help="text in the report file name (default 'run')")
        if name == "verify":
            s.add_argument("--n", type=int, default=20, help="number of random hours (default 20)")
            s.add_argument("--seed", type=int, default=0, help="seed of the random sample (default 0)")
    return p.parse_args(argv)


def main(argv=None):
    """Command-line entry point; returns the exit code."""
    args = parse_args(argv)
    cfg = load_config(args.config)
    start = args.start or cfg["period"]["start"]
    end = args.end or cfg["period"]["end"]

    if args.command == "run":
        # the hours of this array task
        hours = hours_of_period(start, end)[args.task_id::args.n_tasks]
        workers = args.workers or min(128, max(1, len(os.sched_getaffinity(0)) // 2))
        print(f"{cfg['name']}: {len(hours)} hours of {start} .. {end} (task {args.task_id} of {args.n_tasks}), {workers} workers", flush=True)
        t0 = time.time()
        rows = run_hours(cfg, hours, workers, args.overwrite)
        report = write_report(cfg, rows, args.label)
        counts = {s: sum(1 for r in rows if r["status"] == s) for s in ("written", "skipped", "failed")}
        print(f"done in {(time.time() - t0) / 60:.1f} min: {counts}; report {report}")
        for r in rows:
            if r["flags"]:
                print(f"  flagged {r['time']}: {r['flags']} (missing_frac {r['missing_frac']}, mean {r['mean_valid']}, max {r['max']})")
        failed = [r for r in rows if r["status"] == "failed"]
        for r in failed[:20]:
            print(f"  FAILED {r['time']}: {r['message']}")
        if failed:
            share = len(failed) / len(rows)
            print(f"{len(failed)} hours failed ({100 * share:.2f} %)" + (" - above the sanity limit" if share > MAX_FAILED_FRACTION else ""))
            return 1
        return 0

    if args.command == "check-outputs":
        per_year, missing, leftovers = check_outputs(cfg, start, end)
        for y, (found, expected) in sorted(per_year.items()):
            print(f"{y}: {found} of {expected} files")
        for t in missing[:20]:
            print(f"  missing {t:%Y-%m-%d %H:00}")
        print(f"{len(missing)} missing hours, {len(leftovers)} leftover .part files")
        flagged = flagged_hours(cfg)
        print(f"{len(flagged)} flagged hours in the run reports:")
        for key, row in sorted(flagged.items()):
            print(f"  {key}: {row['flags']} (missing_frac {row['missing_frac']}, mean {row['mean_valid']}, max {row['max']})")
        return 0 if not missing and not leftovers else 1

    # verify: a random sample of the hours that have an output file
    hours = [t for t in hours_of_period(start, end) if os.path.exists(out_path(cfg, t))]
    if not hours:
        print("no output file in the period")
        return 1
    sample = sorted(random.Random(args.seed).sample(hours, min(args.n, len(hours))))
    n_bad = 0
    for t in sample:
        problems = verify_hour(cfg, t)
        n_bad += bool(problems)
        if problems:
            print(f"{t:%Y-%m-%d %H:00}: {'; '.join(problems)}")
    print(f"verified {len(sample)} hours: {n_bad} with problems")
    return 1 if n_bad else 0


if __name__ == "__main__":
    sys.exit(main())
