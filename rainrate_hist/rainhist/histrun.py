"""Running the histogram step: month files, combining them, completeness checks and an independent brute-force verification.

``run_hist`` splits the months of the period into chunks of up to 24 hourly files, runs them with a process pool, adds the sums of the chunks of a
month in the parent and writes the month file as soon as its last chunk is done (``hist.write_month_file``). ``combine_months`` stacks the month
files in one file with a ``month`` dimension. ``check_months`` reports missing and incomplete months. ``verify_month`` recomputes a month with
plain ``numpy.histogram`` on full arrays and compares it with the month file.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import netCDF4
import numpy as np
import xarray as xr

from .files import chunk_files, expected_hours, find_files, stride
from .hist import HistAccumulator, get_grid_info, hist_input_path, process_hist_chunk, read_hour, write_month_file
from .runner import run_tasks

log = logging.getLogger("rainhist")


def month_files(cfg, source, start=None, end=None):
    """The files of every month of the period (one file per time stamp: duplicates removed).

    Args:
        cfg: ``Config``.
        source: ``"coarse"`` or ``"native"`` (only used for the message of the caller; the list is of native paths).
        start, end: ``datetime.date`` limits inside the configured period (default: the period).

    Returns:
        dict ``(year, month) -> [PixelFile]`` for the months of ``start`` .. ``end``; months without any file have an empty list.
    """
    s, e = start or cfg.start, end or cfg.end
    out = {m: [] for m in cfg.months(s, e)}
    for f in find_files(cfg, dedup=True):
        if s <= f.time.date() <= e and f.month() in out:
            out[f.month()].append(f)
    return out


def month_is_current(cfg, source, path, files):
    """Whether an existing month file was made from the input files that exist now.

    A month file written while some pixel files (or their 1 degree files) were missing must be redone when they appear; otherwise a growing data
    set would keep stale months for ever. The file is current when the hours it found equal the input files of the month that exist now, and the
    files it found plus those it could not read equal the pixel files of the month now in the input. (A file that exists but cannot be read makes
    the month be redone at every run: it stays reported until the file is repaired.)

    Args:
        cfg: ``Config``.
        source: ``"coarse"`` or ``"native"``.
        path: the month file.
        files: list of ``PixelFile`` of the month now (``month_files``).

    Returns:
        bool.
    """
    with netCDF4.Dataset(path) as d:
        found, failed = int(d["hours_found"][0]), int(d["files_failed"][0])
    existing = sum(os.path.exists(hist_input_path(cfg, f.path, source)) for f in files)
    return found == existing and found + failed == len(files)


def run_hist(cfg, source="coarse", workers=1, start=None, end=None, task_id=None, n_tasks=None, overwrite=False):
    """Histogram the hourly files of the months of the period and write one month file each.

    Args:
        cfg: ``Config``.
        source: ``"coarse"`` (default, the 1 degree files) or ``"native"`` (the original pixel files).
        workers: number of processes (default 1).
        start, end: ``datetime.date`` limits inside the configured period (default: the whole period).
        task_id, n_tasks: job-array slicing: this task takes every ``n_tasks``-th month (default: all months).
        overwrite: True redoes every month (default False: a month whose file exists is skipped if it is current, see ``month_is_current``;
            a month made from fewer files than exist now is redone).

    Returns:
        list of ``TaskResult`` of the chunks, plus one entry per month in ``months_done`` (dict ``(year, month) -> status`` where status is
        ``"written"``, ``"skipped"`` or ``"no files"``), as the tuple ``(results, months_done)``.
    """
    by_month = month_files(cfg, source, start, end)
    months = sorted(by_month)
    if task_id is not None:
        months = stride(months, task_id, n_tasks)
    months_done, items, state = {}, [], {}
    for m in months:
        path = cfg.partial_path(*m)
        if path.exists() and not overwrite and (not by_month[m] or month_is_current(cfg, source, path, by_month[m])):
            months_done[m] = "skipped"
        elif not by_month[m]:
            months_done[m] = "no files"
            log.warning("%04d-%02d: no pixel file in the period", *m)
        else:
            chunks = chunk_files(by_month[m], 24, by_month=True)
            items += [(cfg, source, [f.path for f in c], m) for c in chunks]
            state[m] = {"acc": HistAccumulator(cfg.bin_sets, len(cfg.regions)), "bad": [], "left": len(chunks)}

    def on_result(i, result):
        """Add a finished chunk to its month; write the month file when its last chunk is in."""
        if result.payload is None:
            return
        month, acc, bad = result.payload
        st = state[month]
        st["acc"].merge(acc)
        st["bad"] += bad
        st["left"] -= 1
        if st["left"] == 0:
            hours = expected_hours(month[0], month[1], cfg.calendar, cfg.start, cfg.end)
            write_month_file(cfg, cfg.partial_path(*month), st["acc"], month, hours, st["bad"], source)
            months_done[month] = "written"
            log.info("month %04d-%02d written: %d of %d hours, %d unreadable", *month, st["acc"].hours, hours, len(st["bad"]))
            del state[month]

    results = run_tasks(process_hist_chunk, items, workers, label="histogram", unit="chunk", callback=on_result)
    for m in state:
        months_done[m] = "incomplete (a chunk died)"
    return results, months_done


def combine_months(cfg, source="coarse", start=None, end=None, out_path=None):
    """Stack the month files of the period in one file ``rainrate_hist_<name>_<start>_<end>.nc`` (a ``month`` dimension).

    Args:
        cfg: ``Config``.
        source: recorded in the file (default "coarse").
        start, end: ``datetime.date`` limits inside the period (default: the period).
        out_path: output file (default ``cfg.combined_path()``).

    Returns:
        ``(path, missing, flagged)``: the file written (None when no month file exists), the months without a file, and the months with fewer
        than ``hist.min_hours_fraction`` of the expected hours (these are kept and marked in the variable ``month_flag``).
    """
    s, e = start or cfg.start, end or cfg.end
    months = cfg.months(s, e)
    have = [m for m in months if cfg.partial_path(*m).exists()]
    missing = [m for m in months if m not in have]
    if not have:
        return None, missing, []
    parts = []
    for m in have:
        with xr.open_dataset(cfg.partial_path(*m)) as d:
            parts.append(d.load())
    ds = xr.concat(parts, dim="month", data_vars="minimal", coords="minimal", compat="override")
    frac = ds["hours_found"] / ds["hours_expected"].where(ds["hours_expected"] > 0)
    flag = (frac < float(cfg.hist["min_hours_fraction"])).astype("i1")
    ds["month_flag"] = flag
    ds["month_flag"].attrs["long_name"] = f"1 if fewer than {cfg.hist['min_hours_fraction']} of the expected hours were read"
    flagged = [int(v) for v in ds["month"].values[flag.values == 1]]
    ds.attrs.update(title=f"Rain-rate histograms of {cfg.label}", period=f"{s} .. {e}", input_files=source,
                    months_without_file=" ".join(f"{y}{mo:02d}" for y, mo in missing), flagged_months=" ".join(str(v) for v in flagged),
                    excluded_years=" ".join(str(y) for y in sorted(cfg.exclude_years)))
    enc = {n: dict(zlib=True, complevel=4, shuffle=True) for n, v in ds.data_vars.items() if v.dtype.kind == "f" and v.size > 1000}
    out = Path(out_path) if out_path else cfg.combined_path()
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name("." + out.name + ".part")
    ds.to_netcdf(part, encoding=enc)
    part.replace(out)
    return str(out), missing, flagged


def check_months(cfg, start=None, end=None):
    """Completeness of the month files of the period.

    Returns:
        ``(problems, lines)``: problems (missing month files, months below ``min_hours_fraction``, unreadable files) and a per-year table.
    """
    s, e = start or cfg.start, end or cfg.end
    problems, rows = [], {}
    for m in cfg.months(s, e):
        path = cfg.partial_path(*m)
        if not path.exists():
            problems.append(f"{m[0]:04d}-{m[1]:02d}: no month file")
            rows.setdefault(m[0], []).append((0, 0, 0))
            continue
        with netCDF4.Dataset(path) as d:
            found, exp, failed = int(d["hours_found"][0]), int(d["hours_expected"][0]), int(d["files_failed"][0])
        rows.setdefault(m[0], []).append((found, exp, failed))
        if exp and found < float(cfg.hist["min_hours_fraction"]) * exp:
            problems.append(f"{m[0]:04d}-{m[1]:02d}: {found} of {exp} hours ({100.0 * found / exp:.1f} %)")
        if failed:
            problems.append(f"{m[0]:04d}-{m[1]:02d}: {failed} files could not be read")
    lines = ["year  months  hours_found  hours_expected  share"]
    for y, v in sorted(rows.items()):
        f, x = sum(a for a, _, _ in v), sum(b for _, b, _ in v)
        lines.append(f"{y}  {len(v):6d}  {f:11d}  {x:14d}  {100.0 * f / x if x else 0.0:5.1f} %")
    return problems, lines


def verify_month(cfg, source, month, max_files=None):
    """Recompute a month with plain ``numpy.histogram`` on full arrays and compare with its month file.

    The reference does not use the accumulator or the grid-info code: regions and surfaces come straight from the latitude / longitude / water
    arrays, and every combination of region, surface and category is histogrammed with ``numpy.histogram`` (counts and, with weights, the rain).

    Args:
        cfg: ``Config``.
        source: ``"coarse"`` or ``"native"``.
        month: ``(year, month)``.
        max_files: use only the first files of the month (default: all; the month file must then be made from the same files).

    Returns:
        list of problem strings (empty = identical: counts exactly, rain sums to 1e-9 relative).
    """
    files = month_files(cfg, source)[month]
    if max_files:
        files = files[:max_files]
    info = get_grid_info(cfg, source)
    h = cfg.hist
    grid = info.grid
    lat2, lon2 = np.meshgrid(grid.lat(), grid.lon(), indexing="ij")
    with netCDF4.Dataset(cfg.landmask_coarse_path() if source == "coarse" else cfg.landmask["file"]) as d:
        water = np.ma.filled(d[cfg.landmask["variable"]][:].astype("f8"), np.nan)
    surf = {"ocean": water >= float(h["ocean_min_water"]), "land": water <= float(h["land_max_water"])}
    surf["coast"] = ~(surf["ocean"] | surf["land"])
    surf["all"] = np.ones_like(surf["ocean"])
    # Sums over the files, one array per (region, surface, category, bin set) computed with numpy.histogram
    ref = {}
    nread = 0
    for f in files:
        try:
            p, track, frac, mrain = read_hour(hist_input_path(cfg, f.path, source), info)
        except Exception:  # noqa: BLE001 - unreadable files are not in the month file either
            continue
        nread += 1
        # Put the sliced rows back into a full-grid array (NaN elsewhere)
        full = {k: np.full(lat2.shape, np.nan) for k in ("p", "m", "f", "t")}
        full["p"][info.rows], full["m"][info.rows] = p, mrain
        full["f"][info.rows], full["t"][info.rows] = frac, track.astype("f8")
        for rname, box in cfg.regions.items():
            region = (lat2 >= box["latmin"] - 1e-9) & (lat2 <= box["latmax"] + 1e-9) & (lon2 >= box["lonmin"] - 1e-9) & (lon2 <= box["lonmax"] + 1e-9)
            cats = {"total": (full["p"], np.ones_like(region)), "mcs_nn": (full["p"], full["t"] > 0),
                    "mcs_frac": (full["p"], full["f"] >= float(h["mcs_frac_min"])), "mcs_rain": (full["m"], np.ones_like(region))}
            for sname, smask in surf.items():
                for cname, (vals, sel) in cats.items():
                    m = region & smask & sel & np.isfinite(vals)
                    v, w = vals[m], np.cos(np.deg2rad(lat2[m]))
                    key = (rname, sname, cname)
                    r = ref.setdefault(key, {"valid": np.zeros(4), "zero": np.zeros(4), "bins": {}})
                    r["valid"] += [v.size, w.sum(), v.sum(), (v * w).sum()]
                    z = v <= 0
                    r["zero"] += [z.sum(), w[z].sum(), 0.0, 0.0]
                    vp, wp = v[~z], w[~z]
                    for bname, bset in cfg.bin_sets.items():
                        e = bset.edges()
                        inside = (vp >= e[0]) & (vp < e[-1])
                        acc = r["bins"].setdefault(bname, np.zeros((4, e.size - 1)))
                        acc[0] += np.histogram(vp[inside], bins=e)[0]
                        acc[1] += np.histogram(vp[inside], bins=e, weights=wp[inside])[0]
                        acc[2] += np.histogram(vp[inside], bins=e, weights=vp[inside])[0]
                        acc[3] += np.histogram(vp[inside], bins=e, weights=vp[inside] * wp[inside])[0]
    problems = []
    with xr.open_dataset(cfg.partial_path(*month)) as ds:
        if int(ds["hours_found"][0]) != nread:
            problems.append(f"hours_found {int(ds['hours_found'][0])} but {nread} files were read by the reference")
        for (rname, sname, cname), r in ref.items():
            sel = dict(region=rname, surface=sname, category=cname)
            for label, arr, got in (("valid", r["valid"], ds["valid"].isel(month=0).sel(**sel).values),
                                    ("zero", r["zero"], ds["zero"].isel(month=0).sel(**sel).values)):
                if not np.allclose(arr, got, rtol=1e-9, atol=1e-9 * max(1.0, abs(arr).max())):
                    problems.append(f"{label} {sel}: reference {arr} month file {got}")
            for bname, acc in r["bins"].items():
                got = ds[f"hist_{bname}"].isel(month=0).sel(**sel).values
                if not np.array_equal(acc[0], got[0]):
                    problems.append(f"hist_{bname} counts {sel} differ in {int((acc[0] != got[0]).sum())} bins")
                if not np.allclose(acc[1:], got[1:], rtol=1e-9, atol=1e-9 * max(1.0, abs(acc).max())):
                    problems.append(f"hist_{bname} sums {sel} differ")
                # Closure: every cell with a value is in zero, below, the bins or above
                tot = (ds["zero"].isel(month=0).sel(**sel).values[0] + ds[f"below_{bname}"].isel(month=0).sel(**sel).values[0]
                       + got[0].sum() + ds[f"above_{bname}"].isel(month=0).sel(**sel).values[0])
                if tot != ds["valid"].isel(month=0).sel(**sel).values[0]:
                    problems.append(f"{bname} {sel}: zero + below + bins + above = {tot} but valid = {ds['valid'].isel(month=0).sel(**sel).values[0]}")
    return problems
