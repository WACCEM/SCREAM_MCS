"""Coarsening of hourly MCS pixel-level files to the target grid (1 degree) with NCO ``ncremap``.

The unit of work is a chunk of consecutive hourly files (``coarsen.chunk_hours``, default 6). For a chunk:

1. Python reads the needed variables of every file (rows beyond the source grid, e.g. the 60-65 degree rows of SCREAM ne1024, are cut off) and
   writes two temporary files with one time step per file: a float file (tb, precipitation, and the two derived MCS fields) and an integer file
   (the track number masks). Missing floats are written as -9999 with a ``_FillValue`` so that NCO treats them as missing.
2. ``ncremap -m <conservative map> --rnr_thr=<thr>`` regrids the float file: an area-weighted mean over the valid pixels of a cell, missing if
   fewer than ``thr`` of the cell (by area) is valid.
3. ``ncremap -m <nearest-neighbour map>`` regrids the integer file (the track numbers stay integers).
4. Python checks the result and writes one compressed coarse file per input file (atomically: hidden ``.part`` file, renamed when complete).

Derived fields (so that the 1 degree MCS rain agrees with the 0.1 degree rain maps): ``mcs_cloud_fraction`` = area share of the cell under MCS cloud
shields (mean of the 0/1 mask ``cloudtracknumber > 0``), ``mcs_precipitation`` = cell mean of the rain of the MCS pixels only (rain where the mask
is 1, 0 elsewhere; missing where rain is missing). Both use the same valid pixels as ``precipitation``.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import tempfile
import time
from pathlib import Path

import netCDF4
import numpy as np

from .files import chunk_files
from .grids import apply_map, axes_offset
from .ncotools import nco_version
from .runner import TaskResult

# Missing-value marker of the temporary float file (far outside every physical value of tb and precipitation)
FILL = np.float32(-9999.0)
FRACTION = "mcs_cloud_fraction"
MCS_PRECIP = "mcs_precipitation"


def float_names(cfg):
    """Names of the four conservative variables in the order they are stored: tb, precipitation, MCS cloud fraction, MCS precipitation."""
    return [cfg.coarsen["tb_var"], cfg.coarsen["precip_var"], FRACTION, MCS_PRECIP]


def read_pixel_file(path, cfg):
    """Read the variables a coarse file needs from one hourly pixel file.

    Args:
        path: pixel file (one time step).
        cfg: ``Config`` (variable names in ``cfg.coarsen``).

    Returns:
        dict with float32 arrays ``tb``, ``precip`` (NaN = missing), int32 arrays ``mcs``, ``pcp``, ``cloud`` (``cloudtracknumber``,
        ``pcptracknumber``, ``cloudnumber``; 0 = none), the values ``time`` and ``base_time``, their attribute dictionaries, and the global
        attributes. Raises ``ValueError`` for a file with more than one time step, another grid, or a track number that does not fit an int32.
    """
    c, g = cfg.coarsen, cfg.src_grid
    with netCDF4.Dataset(path) as ds:
        # Raw values: NaN stays NaN and a track number of 0 stays 0 (no masking)
        ds.set_auto_maskandscale(False)
        if ds.dimensions["time"].size != 1:
            raise ValueError(f"{ds.dimensions['time'].size} time steps (one is expected)")
        first = axes_offset(g, np.asarray(ds["lat"][:], dtype="f8"), np.asarray(ds["lon"][:], dtype="f8"))
        rows = slice(first, first + g.nlat)
        out = {"tb": np.asarray(ds[c["tb_var"]][0, rows, :], dtype="f4"), "precip": np.asarray(ds[c["precip_var"]][0, rows, :], dtype="f4")}
        for key, name in (("mcs", c["mcs_var"]), ("pcp", "pcptracknumber"), ("cloud", "cloudnumber")):
            raw = np.asarray(ds[name][0, rows, :])
            if raw.size and (raw.max() >= 2**31 or raw.min() < 0):
                raise ValueError(f"{name} has values outside 0..2**31-1 (min {raw.min()}, max {raw.max()})")
            out[key] = raw.astype("i4")
        out["time"] = float(ds["time"][0])
        out["base_time"] = float(ds["base_time"][0]) if "base_time" in ds.variables else float(ds["time"][0])
        out["time_attrs"] = {k: ds["time"].getncattr(k) for k in ds["time"].ncattrs() if k != "_FillValue"}
        out["base_time_attrs"] = ({k: ds["base_time"].getncattr(k) for k in ds["base_time"].ncattrs() if k != "_FillValue"}
                                  if "base_time" in ds.variables else dict(out["time_attrs"]))
        out["attrs"] = {k: ds.getncattr(k) for k in ds.ncattrs()}
        out["var_attrs"] = {n: {k: ds[n].getncattr(k) for k in ds[n].ncattrs() if k != "_FillValue"}
                            for n in (c["tb_var"], c["precip_var"], c["mcs_var"], "pcptracknumber", "cloudnumber") if n in ds.variables}
    return out


def float_fields(px):
    """The four conservative input fields of a hour as float32 arrays with ``FILL`` for missing values.

    Args:
        px: dict from :func:`read_pixel_file`.

    Returns:
        list ``[tb, precipitation, mcs_cloud_fraction, mcs_precipitation]``. The MCS precipitation is the rain where the cloud-shield mask is
        set and 0 elsewhere; it is missing exactly where the rain is missing, so both are averaged over the same valid pixels.
    """
    is_mcs = px["mcs"] > 0
    rain_missing = np.isnan(px["precip"])
    tb = np.where(np.isnan(px["tb"]), FILL, px["tb"]).astype("f4")
    rain = np.where(rain_missing, FILL, px["precip"]).astype("f4")
    frac = is_mcs.astype("f4")
    mcs_rain = np.where(rain_missing, FILL, np.where(is_mcs, px["precip"], np.float32(0.0))).astype("f4")
    return [tb, rain, frac, mcs_rain]


def _new_temp_file(path, grid, names, dtype, fill=None):
    """Create a temporary input file (netCDF4, no compression, one record per hour) with the given variables; returns the open dataset."""
    ds = netCDF4.Dataset(path, "w", format="NETCDF4")
    ds.createDimension("time", None)
    ds.createDimension("lat", grid.nlat)
    ds.createDimension("lon", grid.nlon)
    v = ds.createVariable("lat", "f8", ("lat",))
    v[:] = grid.lat()
    v.units, v.standard_name = "degrees_north", "latitude"
    v = ds.createVariable("lon", "f8", ("lon",))
    v[:] = grid.lon()
    v.units, v.standard_name = "degrees_east", "longitude"
    ds.createVariable("time", "f8", ("time",)).units = "seconds since 1970-01-01"
    for name in names:
        kw = {"fill_value": fill} if fill is not None else {}
        ds.createVariable(name, dtype, ("time", "lat", "lon"), chunksizes=(1, grid.nlat, grid.nlon), **kw)
    return ds


def write_chunk_inputs(cfg, paths, tmp):
    """Write the two temporary input files of a chunk, one time step per readable pixel file.

    Args:
        cfg: ``Config``.
        paths: list of pixel file paths.
        tmp: temporary folder.

    Returns:
        (cons_path, nn_path, pixels, errors): the two files, a list (one entry per file written, in order) of dicts with the metadata of
        that file (time, attributes), and a dict ``{path: message}`` of the files that could not be read.
    """
    c = cfg.coarsen
    cons, nn = Path(tmp) / "cons_in.nc", Path(tmp) / "nn_in.nc"
    meta, errors = [], {}
    fnames = float_names(cfg)
    ds_c = _new_temp_file(cons, cfg.src_grid, fnames, "f4", fill=FILL)
    ds_n = _new_temp_file(nn, cfg.src_grid, list(c["nn_vars"]), "i4")
    try:
        j = 0
        for path in paths:
            # One hourly file: read, derive the MCS fields, append as time step j
            try:
                px = read_pixel_file(path, cfg)
            except Exception as exc:  # noqa: BLE001 - one bad file must not stop the chunk
                errors[path] = f"read failed: {type(exc).__name__}: {exc}"
                continue
            for name, arr in zip(fnames, float_fields(px)):
                ds_c[name][j] = arr
            for name, key in zip(c["nn_vars"], ("mcs", "pcp", "cloud")):
                ds_n[name][j] = px[key]
            ds_c["time"][j] = ds_n["time"][j] = px["time"]
            meta.append({"path": path, **{k: px[k] for k in ("time", "base_time", "time_attrs", "base_time_attrs", "attrs", "var_attrs")}})
            j += 1
    finally:
        ds_c.close()
        ds_n.close()
    return str(cons), str(nn), meta, errors


def check_hour(cfg, frac, rain, mcs_rain, tb):
    """Checks of one coarse hour; returns a list of warning strings and raises ``ValueError`` for an impossible result.

    Impossible (the file is not written): a cell fraction outside [0, 1] by more than 1e-4; MCS rain larger than total rain by more than
    0.01 % + 1e-5 mm/h in a cell; MCS rain missing where rain is not, or the other way round.
    """
    if np.nanmin(frac) < -1e-4 or np.nanmax(frac) > 1 + 1e-4:
        raise ValueError(f"MCS cloud fraction outside [0, 1]: {np.nanmin(frac):.6f} .. {np.nanmax(frac):.6f}")
    if not np.array_equal(np.isnan(rain), np.isnan(mcs_rain)):
        raise ValueError("precipitation and MCS precipitation are missing in different cells")
    # Both are weighted means over the same valid pixels, so the MCS part cannot exceed the total beyond rounding
    ok = ~np.isnan(rain)
    over = mcs_rain[ok] - rain[ok] - (1e-4 * np.abs(rain[ok]) + 1e-5)
    if over.size and float(over.max()) > 0:
        raise ValueError(f"MCS precipitation exceeds the precipitation in {int((over > 0).sum())} cells")
    return []


def write_coarse_file(cfg, path, fields, ints, meta, source_path):
    """Write one coarse file (netCDF4, zlib + shuffle, one time step) atomically.

    Args:
        cfg: ``Config``.
        path: final file (its folder is created).
        fields: dict name -> float32 array (nlat, nlon) with NaN for missing: tb, precipitation, mcs_cloud_fraction, mcs_precipitation.
        ints: dict name -> int32 array (nlat, nlon): the track number masks (0 = none).
        meta: dict of the source file (``time``, ``base_time``, attributes) from :func:`read_pixel_file`.
        source_path: path of the pixel file (recorded in the global attributes).

    Returns:
        ``path`` (str).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    g, c = cfg.dst_grid, cfg.coarsen
    part = path.with_name(f".{path.name}.{os.getpid()}.part")
    zl = dict(zlib=True, complevel=int(c["deflate"]), shuffle=True, chunksizes=(1, g.nlat, g.nlon))
    notes = {cfg.coarsen["tb_var"]: "mean over the valid source pixels of the cell (area-weighted)",
             cfg.coarsen["precip_var"]: "mean over the valid source pixels of the cell (area-weighted)",
             FRACTION: "share of the cell area under MCS cloud shields (source mask cloudtracknumber > 0)",
             MCS_PRECIP: "cell mean of the rain of the MCS pixels only (0 where a pixel is not MCS); precipitation minus this is the non-MCS rain"}
    try:
        with netCDF4.Dataset(part, "w", format="NETCDF4") as ds:
            # Dimensions and coordinates (1-D axes and the 2-D arrays that the PyFLEXTRKR readers look for)
            ds.createDimension("time", None)
            ds.createDimension("lat", g.nlat)
            ds.createDimension("lon", g.nlon)
            v = ds.createVariable("base_time", "f8", ("time",))
            v[0] = meta["base_time"]
            v.setncatts(meta["base_time_attrs"])
            v = ds.createVariable("time", "f8", ("time",))
            v[0] = meta["time"]
            v.setncatts(meta["time_attrs"])
            v = ds.createVariable("lat", "f8", ("lat",))
            v[:] = g.lat()
            v.setncatts({"long_name": "Latitudes, y-coordinate in Cartesian system", "standard_name": "latitude", "units": "degrees_north"})
            v = ds.createVariable("lon", "f8", ("lon",))
            v[:] = g.lon()
            v.setncatts({"long_name": "Longitudes, x-coordinate in Cartesian system", "standard_name": "longitude", "units": "degrees_east"})
            lon2, lat2 = np.meshgrid(g.lon(), g.lat())
            for name, arr, unit in (("latitude", lat2, "degrees_north"), ("longitude", lon2, "degrees_east")):
                v = ds.createVariable(name, "f8", ("lat", "lon"), zlib=True, complevel=int(c["deflate"]), shuffle=True)
                v[:] = arr
                v.setncatts({"long_name": f"cartesian grid of {name}", "units": unit})
            # Float fields: NaN marks missing, like the pixel files
            for name, arr in fields.items():
                v = ds.createVariable(name, "f4", ("time", "lat", "lon"), fill_value=np.float32(np.nan), **zl)
                v[0] = arr
                attrs = dict(meta["var_attrs"].get(name, {}))
                if name == FRACTION:
                    attrs = {"long_name": "fraction of the cell under MCS cloud shields", "units": "1"}
                elif name == MCS_PRECIP:
                    attrs = {"long_name": "precipitation of the MCS pixels only, cell mean", "units": meta["var_attrs"].get(c["precip_var"], {}).get("units", "mm/h")}
                attrs["coarsening"] = notes[name]
                v.setncatts(attrs)
            # Track numbers: nearest-neighbour pixel of the cell, integers, 0 = none
            for name, arr in ints.items():
                v = ds.createVariable(name, "i4", ("time", "lat", "lon"), fill_value=np.int32(0), **zl)
                v[0] = arr
                attrs = dict(meta["var_attrs"].get(name, {}))
                attrs["coarsening"] = "nearest-neighbour: the source pixel nearest to the cell centre (one of the 4 central pixels of the 10 x 10 block)"
                v.setncatts(attrs)
            # Global attributes: those of the source file, then what this step did
            skip = {"Title", "Created_on"}
            ds.setncatts({k: v for k, v in meta["attrs"].items() if k not in skip})
            ds.Title = f"Pixel-level feature tracking data coarsened to {g.name} ({g.dlat} x {g.dlon} degree)"
            ds.Created_on = time.ctime(time.time())
            ds.source_file = str(source_path)
            ds.source_grid = f"{cfg.src_grid.name} ({cfg.src_grid.dlat} degree)"
            ds.coarsen_conservative = (f"ncremap -a {c['conserve_alg']} weights {cfg.map_path('conserve').name}; valid-area threshold "
                                       f"--rnr_thr={c['rnr_thr']}; variables {', '.join(float_names(cfg))}")
            ds.coarsen_nearest_neighbour = f"ncremap -a neareststod weights {cfg.map_path('neareststod').name}; variables {', '.join(c['nn_vars'])}"
            ds.mcs_definition = f"MCS cloud shield = {c['mcs_var']} > 0 in the source file"
            ds.nco_version = nco_version(cfg.nco_bin)
            ds.history = f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M:%S} UTC: coarsened by rainhist.coarsen (ncremap)"
        os.replace(part, path)
    finally:
        if part.exists():
            part.unlink()
    return str(path)


def tmp_root(cfg):
    """Folder of the temporary files: ``tmp_dir`` of the configuration or ``<work_root>/<name>/_tmp``."""
    return cfg.tmp_dir if cfg.tmp_dir else cfg.hist_root() / "_tmp"


def process_chunk(args):
    """Coarsen one chunk of hourly pixel files (the task of the process pool).

    Args:
        args: tuple ``(cfg, pairs, overwrite)``: the ``Config``, a list of ``(source path, coarse path)`` and whether to redo existing files.

    Returns:
        ``TaskResult`` (key = first source file name; counts of written, skipped and failed files, seconds per step). A failed file is reported
        and does not stop the others. Temporary files are removed in every case.
    """
    cfg, pairs, overwrite = args
    t0 = time.time()
    res = TaskResult(key=Path(pairs[0][0]).name, n_files=len(pairs))
    todo = [(s, d) for s, d in pairs if overwrite or not Path(d).exists()]
    res.skipped = len(pairs) - len(todo)
    if not todo:
        res.seconds = time.time() - t0
        return res
    c = cfg.coarsen
    root = tmp_root(cfg)
    root.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.mkdtemp(dir=root, prefix="chunk_")
    failures = []
    try:
        # Step 1: read the files and write the two temporary inputs
        t = time.time()
        cons_in, nn_in, meta, errors = write_chunk_inputs(cfg, [s for s, _ in todo], tmp)
        res.steps["read"] = time.time() - t
        failures += [f"{Path(p).name}: {m}" for p, m in errors.items()]
        if meta:
            # Step 2: the two ncremap calls
            t = time.time()
            cons_out, nn_out = Path(tmp) / "cons_out.nc", Path(tmp) / "nn_out.nc"
            apply_map(cfg, "conserve", cons_in, cons_out, float_names(cfg), extra_options=(f"--rnr_thr={c['rnr_thr']}",))
            apply_map(cfg, "neareststod", nn_in, nn_out, list(c["nn_vars"]))
            res.steps["remap"] = time.time() - t
            # Step 3: check every hour and write its coarse file
            t = time.time()
            dest = {s: d for s, d in todo}
            with netCDF4.Dataset(cons_out) as dc, netCDF4.Dataset(nn_out) as dn:
                for j, m in enumerate(meta):
                    try:
                        fields = {n: np.ma.filled(dc[n][j].astype("f4"), np.nan) for n in float_names(cfg)}
                        ints = {n: np.ma.filled(dn[n][j], 0).astype("i4") for n in c["nn_vars"]}
                        check_hour(cfg, fields[FRACTION], fields[c["precip_var"]], fields[MCS_PRECIP], fields[c["tb_var"]])
                        # A mean of 0/1 values can come out as 1.0000001: keep the fraction inside [0, 1]
                        fields[FRACTION] = np.clip(fields[FRACTION], 0.0, 1.0)
                        write_coarse_file(cfg, dest[m["path"]], fields, ints, m, m["path"])
                        res.written += 1
                    except Exception as exc:  # noqa: BLE001 - this hour failed, the others go on
                        failures.append(f"{Path(m['path']).name}: {type(exc).__name__}: {exc}")
            res.steps["write"] = time.time() - t
    except Exception as exc:  # noqa: BLE001 - ncremap or the temporary files failed: every file of the chunk without output failed
        failures.append(f"chunk {res.key}: {type(exc).__name__}: {exc}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    res.failed = len(todo) - res.written
    res.message = " | ".join(failures)[:2000]
    res.seconds = time.time() - t0
    return res


def coarsen_tasks(cfg, files, overwrite=False):
    """Process-pool items for a list of pixel files: chunks of ``coarsen.chunk_hours`` consecutive files with their coarse paths.

    Args:
        cfg: ``Config``.
        files: list of ``PixelFile`` in time order (from ``files.select_files`` / ``find_files``).
        overwrite: passed to the tasks (default False: existing coarse files are skipped).

    Returns:
        list of ``(cfg, [(source, coarse path), ...], overwrite)`` tuples for :func:`process_chunk`.
    """
    return [(cfg, [(f.path, str(cfg.coarse_path(f.path))) for f in chunk], overwrite) for chunk in chunk_files(files, int(cfg.coarsen["chunk_hours"]))]


def cleanup_stale(cfg, out_dirs, max_age_hours=2.0):
    """Remove leftovers of a killed run: hidden ``.part`` files in the output folders and ``chunk_*`` temporary folders older than ``max_age_hours``.

    Args:
        cfg: ``Config``.
        out_dirs: iterable of output folders to look into (folders that do not exist are ignored).
        max_age_hours: only leftovers older than this are removed (default 2), so a run in progress is never disturbed.

    Returns:
        (n_part_files, n_temp_folders) removed.
    """
    limit = time.time() - max_age_hours * 3600.0
    n_part = n_tmp = 0
    for d in out_dirs:
        if os.path.isdir(d):
            with os.scandir(d) as it:
                for e in it:
                    if e.name.startswith(".") and e.name.endswith(".part") and e.is_file() and e.stat().st_mtime < limit:
                        os.remove(e.path)
                        n_part += 1
    root = tmp_root(cfg)
    if root.is_dir():
        for e in os.scandir(root):
            if e.name.startswith("chunk_") and e.is_dir() and e.stat().st_mtime < limit:
                shutil.rmtree(e.path, ignore_errors=True)
                n_tmp += 1
    return n_part, n_tmp


def verify_file(cfg, src, out, rel_tol=1e-6):
    """Compare a coarse file with an independent numpy computation from its pixel file.

    The reference does not use ``ncremap``: the conservative fields are area-weighted block means (``grids.block_reference``, the valid-area
    threshold applied by hand) and the track numbers are compared with the four central pixels of each block.

    Args:
        cfg: ``Config``.
        src: pixel file.
        out: coarse file made from it.
        rel_tol: largest relative difference of the conservative fields (default 1e-6, float32 rounding is 6e-8).

    Returns:
        list of problem strings (empty = the file agrees). Cells whose valid area is within 1e-6 of the threshold may be missing in one result
        and valid in the other (a tie decided by rounding); they are not counted.
    """
    from .grids import block_reference, grid_edges

    c, g, d = cfg.coarsen, cfg.src_grid, cfg.dst_grid
    px = read_pixel_file(src, cfg)
    problems = []
    le, _ = grid_edges(g)
    w = np.sin(np.deg2rad(le[1:])) - np.sin(np.deg2rad(le[:-1]))
    f_lat, f_lon = int(round(d.dlat / g.dlat)), int(round(d.dlon / g.dlon))
    with netCDF4.Dataset(out) as ds:
        if not (np.allclose(ds["lat"][:], d.lat()) and np.allclose(ds["lon"][:], d.lon())):
            problems.append("lat / lon axes differ from the target grid")
        # Conservative fields
        for name, field in zip(float_names(cfg), float_fields(px)):
            f = np.where(field == FILL, np.nan, field)
            ww = np.broadcast_to(w.reshape(d.nlat, f_lat, 1, 1), (d.nlat, f_lat, d.nlon, f_lon))
            valid_share = (ww * np.isfinite(f).reshape(d.nlat, f_lat, d.nlon, f_lon)).sum(axis=(1, 3)) / ww.sum(axis=(1, 3))
            ref = block_reference(f, g, d, float(c["rnr_thr"]))
            got = np.ma.filled(ds[name][0].astype("f8"), np.nan)
            tie = np.abs(valid_share - float(c["rnr_thr"])) < 1e-6
            miss = int(((np.isnan(ref) != np.isnan(got)) & ~tie).sum())
            both = ~np.isnan(ref) & ~np.isnan(got)
            err = float((np.abs(ref[both] - got[both]) / np.maximum(np.abs(ref[both]), 1e-3)).max()) if both.any() else 0.0
            if miss:
                problems.append(f"{name}: {miss} cells are missing in one result and valid in the other")
            if err > rel_tol:
                problems.append(f"{name}: relative difference to the numpy block mean {err:.2e} (> {rel_tol:g})")
        # Nearest-neighbour fields: one of the central pixels of the block, exact integers
        for key, name in zip(("mcs", "pcp", "cloud"), c["nn_vars"]):
            blocks = px[key].reshape(d.nlat, f_lat, d.nlon, f_lon)
            got = np.ma.filled(ds[name][0], 0)
            central_i = {f_lat // 2 - 1, f_lat // 2} if f_lat % 2 == 0 else {f_lat // 2}
            central_j = {f_lon // 2 - 1, f_lon // 2} if f_lon % 2 == 0 else {f_lon // 2}
            match = np.zeros(got.shape, bool)
            for i in central_i:
                for j in central_j:
                    match |= blocks[:, i, :, j] == got
            if not match.all():
                problems.append(f"{name}: {int((~match).sum())} cells are not one of the central source pixels")
            if ds[name].dtype.kind != "i":
                problems.append(f"{name}: not an integer type")
    return problems
