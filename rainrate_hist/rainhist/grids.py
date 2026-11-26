"""Grids, SCRIP files, ESMF weights and the coarsened land mask.

The source grid (the 0.1 degree pixel grid) and the target grid (1 degree) are regular lat-lon grids given in ``common.yaml`` as
``GridSpec``. Both SCRIP files are written from the specs by :func:`write_scrip` (the existing ``SCRIP_IMERG.nc`` is compared with the spec by
:func:`compare_scrip`, it is not needed). Weights are made once with ``ncremap``/ESMF: ``conserve`` (first-order conservative, for tb,
precipitation and the MCS fields; ncremap's ``ncoaave`` algorithm, exact for lat-lon blocks) and ``neareststod`` (ESMF nearest source to destination,
for the integer track numbers).
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import netCDF4
import numpy as np

from .ncotools import find_tool, make_weights, read_map, run_tool


def grid_edges(grid):
    """Cell edges of a ``GridSpec``: ``(lat_edges, lon_edges)`` float64 arrays with ``nlat + 1`` and ``nlon + 1`` values."""
    return (grid.lat_min + np.arange(grid.nlat + 1) * grid.dlat, grid.lon_min + np.arange(grid.nlon + 1) * grid.dlon)


def scrip_arrays(grid):
    """Expected SCRIP arrays of a regular grid: centres ``(nlat, nlon)`` and corners ``(nlat, nlon, 4)``.

    The corners run counter-clockwise from the lower left (the order of the existing SCRIP_IMERG.nc); the cell index is ``ilat * nlon + ilon``.
    """
    le, oe = grid_edges(grid)
    lat, lon = grid.lat(), grid.lon()
    clat = np.broadcast_to(lat[:, None], (lat.size, lon.size))
    clon = np.broadcast_to(lon[None, :], (lat.size, lon.size))
    kla = np.stack([le[:-1], le[:-1], le[1:], le[1:]], -1)[:, None, :]
    klo = np.stack([oe[:-1], oe[1:], oe[1:], oe[:-1]], -1)[None, :, :]
    return clat, clon, np.broadcast_to(kla, (lat.size, lon.size, 4)), np.broadcast_to(klo, (lat.size, lon.size, 4))


def write_scrip(grid, out, overwrite=False):
    """Write the SCRIP grid file of a ``GridSpec`` (classic netCDF, all cells unmasked), atomically.

    Args:
        grid: ``GridSpec``.
        out: output file.
        overwrite: False (default) keeps an existing file.

    Returns:
        path (str).
    """
    out = Path(out)
    if out.exists() and not overwrite:
        return str(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    clat, clon, klat, klon = scrip_arrays(grid)
    n = grid.nlat * grid.nlon
    part = out.with_name("." + out.name + ".part")
    try:
        with netCDF4.Dataset(part, "w", format="NETCDF3_64BIT_OFFSET") as ds:
            ds.createDimension("grid_size", n)
            ds.createDimension("grid_corners", 4)
            ds.createDimension("grid_rank", 2)
            ds.createVariable("grid_dims", "i4", ("grid_rank",))[:] = [grid.nlon, grid.nlat]
            for name, arr in (("grid_center_lat", clat), ("grid_center_lon", clon)):
                v = ds.createVariable(name, "f8", ("grid_size",))
                v.units = "degrees"
                v[:] = arr.reshape(n)
            ds.createVariable("grid_imask", "i4", ("grid_size",))[:] = np.ones(n, dtype="i4")
            for name, arr in (("grid_corner_lat", klat), ("grid_corner_lon", klon)):
                v = ds.createVariable(name, "f8", ("grid_size", "grid_corners"))
                v.units = "degrees"
                v[:] = arr.reshape(n, 4)
            ds.title = f"SCRIP file of the regular grid {grid.name} ({grid.nlat} x {grid.nlon}), written by rainhist.grids"
        os.replace(part, out)
    finally:
        if part.exists():
            part.unlink()
    return str(out)


def compare_scrip(path, grid, tol=1e-6):
    """Problems found by comparing an existing SCRIP file with a ``GridSpec`` (empty list = it matches).

    Compares ``grid_dims`` ([nlon, nlat]), the cell centres and the four corners of every cell (largest difference must be <= ``tol`` degrees).
    """
    problems = []
    with netCDF4.Dataset(path) as s:
        dims = [int(x) for x in s["grid_dims"][:]]
        if dims != [grid.nlon, grid.nlat]:
            return [f"grid_dims {dims} but the spec has [nlon, nlat] = [{grid.nlon}, {grid.nlat}]"]
        clat, clon, klat, klon = scrip_arrays(grid)
        for name, ref, shape in (("grid_center_lat", clat, (grid.nlat, grid.nlon)), ("grid_center_lon", clon, (grid.nlat, grid.nlon)),
                                 ("grid_corner_lat", klat, (grid.nlat, grid.nlon, 4)), ("grid_corner_lon", klon, (grid.nlat, grid.nlon, 4))):
            diff = float(np.abs(np.ma.getdata(s[name][:]).reshape(shape) - ref).max())
            if not diff <= tol:
                problems.append(f"{name} differs from the spec by up to {diff:.3g} degrees")
    return problems


# Largest difference (degrees) between a file's axes and a grid spec: SCREAM files hold axes rounded through float32 (up to 6e-6 degrees off),
# 1e-4 is a thousandth of a 0.1 degree cell
AXIS_TOL = 1e-4


def axes_offset(grid, lat, lon, tol=AXIS_TOL):
    """First row of a grid inside a file's latitude axis, after checking latitude and longitude against the grid spec.

    Args:
        grid: ``GridSpec`` the file should contain.
        lat, lon: 1-D axes of the file (degrees).
        tol: largest allowed difference in degrees (default ``AXIS_TOL``).

    Returns:
        index of the first row (int): the file's rows ``first .. first + grid.nlat`` are the grid (a file with extra rows, such as SCREAM
        ne1024 with 65S-65N, has ``first > 0``). Raises ``ValueError`` when the axes do not contain the grid.
    """
    want_lat, want_lon = grid.lat(), grid.lon()
    if lon.size != want_lon.size or not np.allclose(lon, want_lon, rtol=0, atol=tol):
        raise ValueError(f"longitude axis ({lon.size} values {lon[0]:.4f}..{lon[-1]:.4f}) is not the grid {grid.name}")
    first = int(np.argmin(np.abs(lat - want_lat[0])))
    if first + want_lat.size > lat.size or not np.allclose(lat[first:first + want_lat.size], want_lat, rtol=0, atol=tol):
        raise ValueError(f"latitude axis ({lat.size} values {lat[0]:.4f}..{lat[-1]:.4f}) does not contain the grid {grid.name}")
    return first


def block_factors(src, dst):
    """Number of source cells per destination cell in latitude and longitude, ``(f_lat, f_lon)``.

    Raises ``ValueError`` unless the two grids have the same extent and the destination cells are whole blocks of source cells.
    """
    same = (abs(src.lat_min - dst.lat_min) < 1e-9 and abs(src.lat_max - dst.lat_max) < 1e-9 and abs(src.lon_min - dst.lon_min) < 1e-9
            and abs(src.lon_max - dst.lon_max) < 1e-9)
    f_lat, f_lon = dst.dlat / src.dlat, dst.dlon / src.dlon
    if not same or abs(f_lat - round(f_lat)) > 1e-6 or abs(f_lon - round(f_lon)) > 1e-6:
        raise ValueError("the target grid must cover the same extent as the source grid with whole blocks of source cells")
    return int(round(f_lat)), int(round(f_lon))


def build_maps(cfg, overwrite=False, kinds=("conserve", "neareststod")):
    """Write both SCRIP files and make the conservative and nearest-neighbour weight files in ``cfg.maps_dir``.

    Args:
        cfg: ``Config``.
        overwrite: False (default) keeps existing files.
        kinds: which weight files to make (default both; ``("conserve",)`` rebuilds only the conservative map).

    Returns:
        dict with the paths ``src_scrip``, ``dst_scrip``, ``conserve``, ``neareststod``.
    """
    block_factors(cfg.src_grid, cfg.dst_grid)
    src = write_scrip(cfg.src_grid, cfg.scrip_path(cfg.src_grid), overwrite)
    dst = write_scrip(cfg.dst_grid, cfg.scrip_path(cfg.dst_grid), overwrite)
    out = {"src_scrip": src, "dst_scrip": dst}
    # Both source and destination cover only part of the sphere, so ESMF (nearest neighbour) must be told that they are regional
    options = str(cfg.coarsen["weight_options"])
    for kind, method in (("conserve", cfg.coarsen["conserve_alg"]), ("neareststod", "neareststod")):
        if kind not in kinds:
            continue
        out[kind] = make_weights(src, dst, cfg.map_path(kind), method, options, cfg.nco_bin, overwrite)
    return out


def check_weights(cfg, kind):
    """Quality checks of a weight file against the block structure of the two grids.

    Checks: map sizes equal the grids; every destination cell has weights; for ``conserve`` every destination cell has ``f_lat * f_lon`` weights
    that add up to 1 and equal the exact area fractions of its block (area is proportional to ``sin(lat_north) - sin(lat_south)``); for
    ``neareststod`` every destination cell has one weight of 1 that points into its own block, at one of the central source cells.

    Args:
        cfg: ``Config``.
        kind: ``"conserve"`` or ``"neareststod"``.

    Returns:
        (problems, info): list of problem strings (empty = all good) and a list of information lines.
    """
    f_lat, f_lon = block_factors(cfg.src_grid, cfg.dst_grid)
    m = read_map(cfg.map_path(kind))
    ny, nx = cfg.dst_grid.nlat, cfg.dst_grid.nlon
    problems, info = [], []
    # Sizes
    if m["n_a"] != cfg.src_grid.nlat * cfg.src_grid.nlon:
        problems.append(f"map source has {m['n_a']} cells, the source grid {cfg.src_grid.nlat * cfg.src_grid.nlon}")
    if m["n_b"] != ny * nx:
        problems.append(f"map destination has {m['n_b']} cells, the target grid {ny * nx}")
        return problems, info
    # Weights per destination cell, and the source block each weight should belong to
    nper = np.bincount(m["row"], minlength=m["n_b"])
    rowsum = np.bincount(m["row"], weights=m["S"], minlength=m["n_b"])
    drow, dcol = m["row"] // nx, m["row"] % nx
    srow, scol = m["col"] // cfg.src_grid.nlon, m["col"] % cfg.src_grid.nlon
    outside = (srow // f_lat != drow) | (scol // f_lon != dcol)
    info.append(f"{m['S'].size} weights, {int((nper == 0).sum())} destination cells without weights, weights per cell {nper.min()}..{nper.max()}")
    if (nper == 0).any():
        problems.append(f"{int((nper == 0).sum())} destination cells have no weights")
    if kind == "conserve":
        if not (nper == f_lat * f_lon).all():
            problems.append(f"destination cells must have {f_lat * f_lon} weights each")
        info.append(f"row sums {rowsum.min():.9f} .. {rowsum.max():.9f}, frac_b {m['frac_b'].min():.9f} .. {m['frac_b'].max():.9f}")
        if float(np.abs(rowsum - 1.0).max()) > 1e-6:
            problems.append("the weights of some destination cells do not add up to 1")
        # Exact area fractions of the block: proportional to the difference of the sine of the cell edges
        le, _ = grid_edges(cfg.src_grid)
        w_row = np.sin(np.deg2rad(le[1:])) - np.sin(np.deg2rad(le[:-1]))
        block_area = w_row.reshape(-1, f_lat).sum(axis=1)
        exact = (w_row[srow] / block_area[drow]) / f_lon
        err = float(np.abs(m["S"] - exact).max())
        info.append(f"largest difference to the exact block area fractions {err:.3g}")
        if err > 1e-6:
            problems.append(f"weights differ from the exact area fractions by up to {err:.3g}")
    else:
        if not (nper == 1).all():
            problems.append("every destination cell must have exactly one weight")
        if float(np.abs(m["S"] - 1.0).max()) > 1e-12:
            problems.append("nearest-neighbour weights must all be 1")
        central_lat = {f_lat // 2 - 1, f_lat // 2} if f_lat % 2 == 0 else {f_lat // 2}
        central_lon = {f_lon // 2 - 1, f_lon // 2} if f_lon % 2 == 0 else {f_lon // 2}
        bad = ~np.isin(srow % f_lat, list(central_lat)) | ~np.isin(scol % f_lon, list(central_lon))
        picks = sorted({(int(a), int(b)) for a, b in zip(srow[:2000] % f_lat, scol[:2000] % f_lon)})
        info.append(f"source cell chosen inside the block (row, col offsets, first 2000 cells): {picks}")
        if bad.any():
            problems.append(f"{int(bad.sum())} destination cells pick a source cell that is not one of the central ones")
    if outside.any():
        problems.append(f"{int(outside.sum())} weights connect a destination cell with a source cell outside its block")
    return problems, info


def apply_map(cfg, kind, infile, outfile, variables, extra_options=()):
    """Regrid variables of a native-grid file with a weight file using ``ncremap -m`` (netCDF4, deflate 1: these are temporary files).

    Args:
        cfg: ``Config``.
        kind: ``"conserve"`` or ``"neareststod"``.
        infile: file on the source grid holding ``variables`` (dimensions ``(time, lat, lon)`` or ``(lat, lon)``).
        outfile: file written (under a temporary name, renamed when complete).
        variables: list of variable names to regrid.
        extra_options: more ``ncremap`` words (default none).

    Returns:
        ``outfile`` (str).
    """
    outfile = Path(outfile)
    part = outfile.with_name("." + outfile.name + ".part")
    try:
        with tempfile.TemporaryDirectory(dir=outfile.parent, prefix=".ncremap_") as tmp:
            cmd = [find_tool("ncremap", cfg.nco_bin), "--no_stdin", "--no_cll_msr", "-t", "1", "--fl_fmt=netcdf4", "-L", "1",
                   "-m", str(cfg.map_path(kind)), "-v", ",".join(variables), *extra_options, str(infile), str(part)]
            run_tool(cmd, env_extra={"TMPDIR": tmp}, cwd=tmp)
        os.replace(part, outfile)
    finally:
        if part.exists():
            part.unlink()
    return str(outfile)


def coarsen_landmask(cfg, overwrite=False):
    """Coarsen the land mask (percent water on the source grid) to the target grid with the conservative weights.

    Args:
        cfg: ``Config`` (``landmask.file`` and ``landmask.variable``).
        overwrite: False (default) keeps an existing file.

    Returns:
        path of ``landmask_<target>.nc`` (str); it holds ``landseamask(lat, lon)`` in percent water and the 1-D ``lat`` and ``lon``.
    """
    out = cfg.landmask_coarse_path()
    if out.exists() and not overwrite:
        return str(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    name = cfg.landmask["variable"]
    # The source mask must be on the source grid (the same cell centres)
    with netCDF4.Dataset(cfg.landmask["file"]) as ds:
        lat, lon = np.asarray(ds["lat"][:], dtype="f8"), np.asarray(ds["lon"][:], dtype="f8")
        if lat.size != cfg.src_grid.nlat or lon.size != cfg.src_grid.nlon or not (
                np.allclose(lat, cfg.src_grid.lat(), atol=1e-6) and np.allclose(lon, cfg.src_grid.lon(), atol=1e-6)):
            raise ValueError(f"{cfg.landmask['file']} is not on the source grid {cfg.src_grid.name}")
        mask = np.ma.filled(ds[name][:].astype("f4"), np.nan)
    if np.isnan(mask).any():
        raise ValueError(f"{cfg.landmask['file']} has {int(np.isnan(mask).sum())} missing values: the surface of those cells is unknown")
    # A temporary file with only the mask, regridded with ncremap, then written as the final small file
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".landmask_") as tmp:
        tin, tout = Path(tmp) / "in.nc", Path(tmp) / "out.nc"
        with netCDF4.Dataset(tin, "w") as ds:
            ds.createDimension("lat", lat.size)
            ds.createDimension("lon", lon.size)
            ds.createVariable("lat", "f8", ("lat",))[:] = lat
            ds.createVariable("lon", "f8", ("lon",))[:] = lon
            ds["lat"].units, ds["lon"].units = "degrees_north", "degrees_east"
            ds.createVariable(name, "f4", ("lat", "lon"))[:] = mask
        apply_map(cfg, "conserve", tin, tout, [name])
        with netCDF4.Dataset(tout) as ds:
            water = np.ma.filled(ds[name][:].astype("f4"), np.nan)
    part = out.with_name("." + out.name + ".part")
    try:
        with netCDF4.Dataset(part, "w") as ds:
            ds.createDimension("lat", cfg.dst_grid.nlat)
            ds.createDimension("lon", cfg.dst_grid.nlon)
            v = ds.createVariable("lat", "f8", ("lat",))
            v[:] = cfg.dst_grid.lat()
            v.units = "degrees_north"
            v = ds.createVariable("lon", "f8", ("lon",))
            v[:] = cfg.dst_grid.lon()
            v.units = "degrees_east"
            v = ds.createVariable(name, "f4", ("lat", "lon"), zlib=True, complevel=4, shuffle=True)
            v[:] = water
            v.long_name = "percent of the cell that is water (area-weighted mean of the source mask)"
            v.units = "percent"
            ds.source = f"{cfg.landmask['file']} regridded with the conservative weights {cfg.map_path('conserve').name}"
        os.replace(part, out)
    finally:
        if part.exists():
            part.unlink()
    return str(out)


def block_reference(field, src, dst, min_valid=0.0):
    """Area-weighted block mean of a source-grid field on the target grid, in numpy (the independent reference for ``ncremap``).

    Args:
        field: array ``(src.nlat, src.nlon)`` with NaN for missing values.
        src, dst: ``GridSpec`` (the destination cells are whole blocks of source cells).
        min_valid: a destination cell is NaN unless the weight of its valid source cells is at least this fraction of the block (default 0).

    Returns:
        array ``(dst.nlat, dst.nlon)`` float64: weighted mean of the valid source cells, NaN where there are none or fewer than ``min_valid``.
    """
    f_lat, f_lon = block_factors(src, dst)
    le, _ = grid_edges(src)
    w = np.sin(np.deg2rad(le[1:])) - np.sin(np.deg2rad(le[:-1]))
    # (ny, f_lat, nx, f_lon) blocks, weights depend on the latitude row only
    x = np.asarray(field, dtype="f8").reshape(dst.nlat, f_lat, dst.nlon, f_lon)
    ww = np.broadcast_to(w.reshape(dst.nlat, f_lat, 1, 1), x.shape)
    valid = np.isfinite(x)
    num = np.where(valid, x, 0.0) * ww
    wv, wt = (ww * valid).sum(axis=(1, 3)), ww.sum(axis=(1, 3))
    with np.errstate(invalid="ignore", divide="ignore"):
        out = num.sum(axis=(1, 3)) / wv
    out[(wv <= 0) | (wv < min_valid * wt - 1e-12)] = np.nan
    return out
