"""Readers of the input files: one function per layout, all returning plain numpy arrays of one month.

* ``ncol``    files with a ``ncol`` dimension (SCREAM, E3SM): one file per month with one time record (the monthly mean), variables
              ``(time, ncol)``, ``(time, ncol, lev)`` (SCREAM) or ``(time, lev, ncol)`` (E3SM). 3-D fields are read as (level, cell) and
              returned at one level, on a list of levels (profile) or as a layer mean.
* ``latlon``  regular lat-lon files (ERA5): one or many files of the month, any number of time records; the result is the MEAN over all records
              (a monthly file has one record, an hourly file 744). Pressure-level variables ``(time, level, lat, lon)`` give one level.
              Latitude is returned ascending (ERA5 stores it descending). A profile or a layer mean returns a stack of levels (the layer mean
              is formed in ``native`` with the surface pressure). Dewpoint humidity is computed record by record from two sets of files.

Values come back as float64 with NaN for fill values. The netCDF library is used directly (no xarray / dask): every worker process opens
its own files. A new layout is one more function and one more word in ``config.LAYOUTS``.
"""

from __future__ import annotations

import glob
import os

import netCDF4
import numpy as np

from . import vertical
from .config import StreamSpec
from .timeaxis import check_file_month, days_in_month

# Values with a larger magnitude are fill values that are not flagged in the file
FILL_LIMIT = 1.0e30
# Records are averaged in blocks of this many time steps (memory: one block of a 0.25 degree field is about 8 MB per record)
RECORD_BLOCK = 12

# Default names per layout; a stream can override them with the keys lat_name, lon_name, level_dim, ncol_dim, lev_dim
DEFAULT_NAMES = {
    "ncol": {"lat_name": "lat", "lon_name": "lon", "ncol_dim": "ncol", "lev_dim": "lev"},
    "latlon": {"lat_name": "latitude", "lon_name": "longitude", "level_dim": "level"},
}


class MissingInput(Exception):
    """An input file of the month does not exist, or it does not cover the month (the month is reported as failed)."""


def _name(stream, key):
    """Name of a coordinate / dimension of a stream: its own option, else the default of the layout."""
    return stream.options.get(key, DEFAULT_NAMES[stream.layout].get(key))


def _filled(values):
    """Masked or plain array as float64 with NaN for masked cells and for fill values (|x| > 1e30)."""
    out = np.ma.filled(np.ma.asarray(values).astype(np.float64), np.nan)
    out[np.abs(out) > FILL_LIMIT] = np.nan
    return out


def find_files(stream, year, month, calendar):
    """Files of a stream for one month, verified to cover that month.

    Args:
        stream: ``StreamSpec``.
        year, month: the month.
        calendar: calendar of the dataset.

    Returns:
        sorted list of file paths. Raises ``MissingInput`` when there is none (or, for layout ncol, not exactly one) or when a file covers
        another month (``timeaxis.check_file_month``).
    """
    # Files by the pattern of the stream (a pattern may contain *)
    pattern = os.path.join(stream.root, stream.pattern.format(yyyy=f"{year:04d}", mm=f"{month:02d}"))
    files = sorted(glob.glob(pattern))
    if not files:
        raise MissingInput(f"stream {stream.name}: no file matches {pattern}")
    if stream.layout == "ncol" and len(files) != 1:
        raise MissingInput(f"stream {stream.name}: {len(files)} files match {pattern}, expected one")
    # Every file must cover the month (a wrong month is a data problem, reported like a missing file)
    for path in files:
        with netCDF4.Dataset(path) as ds:
            try:
                check_file_month(ds, year, month, calendar)
            except ValueError as exc:
                raise MissingInput(str(exc)) from None
    return files


def read_grid(stream, path):
    """Coordinates of the grid of a file.

    Args:
        stream: ``StreamSpec`` (supplies the coordinate names).
        path: a file of the stream.

    Returns:
        dict with ``kind`` (``"ncol"`` or ``"latlon"``), ``lat`` and ``lon`` (degrees; 1-D over cells for ncol, 1-D axes for latlon with
        ascending latitude).
    """
    with netCDF4.Dataset(path) as ds:
        lat = _filled(ds[_name(stream, "lat_name")][:])
        lon = _filled(ds[_name(stream, "lon_name")][:])
    # Latitude ascending for a regular grid (the data are flipped in the same way when they are read)
    if stream.layout == "latlon":
        if lat[0] > lat[-1]:
            lat = lat[::-1].copy()
        if not np.all(np.diff(lon) > 0):
            raise ValueError(f"{path}: longitude must increase")
    if np.nanmax(np.abs(lat)) > 90.0 + 1e-6:
        raise ValueError(f"{path}: latitude outside +-90 (is it in degrees?)")
    return {"kind": stream.layout, "lat": lat, "lon": lon}


# --------------------------------------------------------------------------------------------------------------------------------
# Layout ncol
# --------------------------------------------------------------------------------------------------------------------------------
def _ncol_read(ds, stream, raw):
    """One variable of an ncol file as a float64 array: (cell,) for 2-D variables, (level, cell) for 3-D variables.

    Args:
        ds: open dataset.
        stream: ``StreamSpec`` (dimension names).
        raw: variable name.

    Returns:
        (array, units).
    """
    var = ds[raw]
    dims = var.dimensions
    ncol_dim, lev_dim = _name(stream, "ncol_dim"), _name(stream, "lev_dim")
    # One monthly record: the file must not hold several times
    if dims[0] != "time" or len(ds.dimensions["time"]) != 1:
        raise ValueError(f"{ds.filepath()}: {raw}{dims} is not a single monthly record")
    values = _filled(var[0])
    # Remaining dimensions: (ncol), (ncol, lev) or (lev, ncol)
    rest = dims[1:]
    if rest == (ncol_dim,):
        return values, getattr(var, "units", "")
    if rest == (ncol_dim, lev_dim):
        return values.T.copy(), getattr(var, "units", "")
    if rest == (lev_dim, ncol_dim):
        return values, getattr(var, "units", "")
    raise ValueError(f"{ds.filepath()}: {raw}{dims}: unsupported dimension order")


def ncol_pressure(ds, stream):
    """Pressure of the model levels of an ncol file, from the stream's ``pressure`` description.

    ``{field: p_mid}`` reads the stored (monthly-mean) level pressure; ``{hybrid: {ps, a, b, p0}}`` forms ``a * p0 + b * ps`` (``p0`` is a
    variable name or a number).

    Returns:
        pressure in Pa, float64 array (level, cell), increasing with the level index (checked).
    """
    spec = stream.pressure
    if "field" in spec:
        pres, _ = _ncol_read(ds, stream, spec["field"])
    else:
        h = spec["hybrid"]
        p0 = float(ds[h["p0"]][...]) if isinstance(h["p0"], str) else float(h["p0"])
        ps, _ = _ncol_read(ds, stream, h["ps"])
        pres = vertical.hybrid_pressure(ds[h["a"]][:], ds[h["b"]][:], p0, ps)
    vertical.check_pressure_order(pres)
    return pres


def ncol_interfaces(ds, stream):
    """Interface pressures of the model layers of an ncol file, ``a * p0 + b * ps`` with the stream's ``pressure.interfaces``.

    Args:
        ds: open dataset.
        stream: ``StreamSpec`` (``pressure["interfaces"]``: ``ps``, ``a``, ``b`` variable names; ``p0`` a variable name or a number in Pa).

    Returns:
        pressure in Pa, float64 array (level + 1, cell), increasing with the index (checked); the last row is the surface pressure.
    """
    h = stream.pressure["interfaces"]
    p0 = float(ds[h["p0"]][...]) if isinstance(h["p0"], str) else float(h["p0"])
    ps, _ = _ncol_read(ds, stream, h["ps"])
    pint = vertical.hybrid_pressure(ds[h["a"]][:], ds[h["b"]][:], p0, ps)
    vertical.check_pressure_order(pint)
    # The lowest interface must be the surface (otherwise the layer means would stop above or below the ground)
    if not np.nanmax(np.abs(pint[-1] - ps)) < 1.0:
        raise ValueError(f"{ds.filepath()}: the lowest interface differs from the surface pressure by more than 1 Pa")
    return pint


def read_ncol_variable(stream, path, spec, pres=None, cache=None):
    """One output variable of an ncol file, before scale and offset.

    Args:
        stream: ``StreamSpec``.
        path: the file of the month.
        spec: ``VarSpec`` (method direct, interpolate, profile or layer_mean).
        pres: level pressure (level, cell) for interpolate and profile; None reads it from the file.
        cache: dict that keeps the 3-D raw fields and the interface pressures of this file, so that several variables made from the same
            field read it once (default None: no cache).

    Returns:
        (values, info): (cell,), or (levels of ``spec.plev_list``, cell) for a profile; ``info`` has ``units`` (of the raw variable) and
        ``n_records`` (1).
    """
    cache = {} if cache is None else cache
    with netCDF4.Dataset(path) as ds:
        # The raw field, from the cache when another variable has read it
        if spec.raw in cache:
            values, units = cache[spec.raw]
        else:
            values, units = _ncol_read(ds, stream, spec.raw)
            if values.ndim == 2:
                cache[spec.raw] = (values, units)
        info = {"units": units, "n_records": 1}
        if spec.method == "direct":
            return values, info
        # Layer mean: model layers weighted by their overlap with the layer, with the interface pressures
        if spec.method == "layer_mean":
            if "__interfaces__" not in cache:
                cache["__interfaces__"] = ncol_interfaces(ds, stream)
            bottom, top = spec.layer
            return vertical.layer_mean_model(values, cache["__interfaces__"], None if bottom is None else bottom * 100.0, top * 100.0), info
        # One level or a list of levels: interpolate with the pressure of the model levels
        pressure = pres if pres is not None else ncol_pressure(ds, stream)
        if spec.method == "profile":
            return vertical.interp_to_levels(values, pressure, [100.0 * p for p in spec.plev_list]), info
        return vertical.interp_to_plev(values, pressure, spec.plev_hpa * 100.0), info


# --------------------------------------------------------------------------------------------------------------------------------
# Layout latlon
# --------------------------------------------------------------------------------------------------------------------------------
def _level_indices(ds, stream, path, wanted_hpa):
    """Indices of pressure levels in a pressure-level file; every level must exist with its exact value.

    Args:
        ds: open dataset.
        stream: ``StreamSpec`` (name of the level dimension).
        path: the file (for the error message).
        wanted_hpa: the levels in hPa.

    Returns:
        int array of the indices, in the order of ``wanted_hpa``.
    """
    lev_dim = _name(stream, "level_dim")
    levels = np.asarray(ds[lev_dim][:], dtype=np.float64)
    index = []
    for p in wanted_hpa:
        hit = np.where(np.abs(levels - p) < 1e-6)[0]
        if hit.size != 1:
            raise ValueError(f"{path}: level {p} hPa is not in {lev_dim} = {levels.tolist()}")
        index.append(int(hit[0]))
    return np.array(index)


def _expected_records(stream, year, month, calendar):
    """Number of records a month should have (None when the stream has no ``expected_records_per_day``)."""
    per_day = stream.options.get("expected_records_per_day")
    return int(per_day * days_in_month(year, month, calendar)) if per_day else None


def read_latlon_variable(stream, files, spec, year, month, calendar):
    """Mean over all records of the month of one variable of regular lat-lon files: 2-D, one pressure level, or a stack of levels.

    Args:
        stream: ``StreamSpec`` (names, ``expected_records_per_day``).
        files: the files of the month.
        spec: ``VarSpec``: direct (2-D), plev_select (``plev_hpa``), profile (the levels ``plev_list``) or layer_mean (every level of the
            file from the ground up to the first one at or above the layer top; the layer mean is formed later with the surface pressure).
        year, month, calendar: the month, for the expected number of records.

    Returns:
        (mean, info): the mean (lat, lon), or (levels, lat, lon) for profile and layer_mean, with ascending latitude; ``info`` has ``units``,
        ``n_records``, ``n_records_expected`` (None when the stream has no ``expected_records_per_day``) and, for a stack, ``levels_pa``.
    """
    total, count, n_records, units, flip, levels_hpa = None, None, 0, "", False, None
    for path in files:
        with netCDF4.Dataset(path) as ds:
            var = ds[spec.raw]
            units = getattr(var, "units", units)
            # The levels to read: one (plev_select), the list of the profile, or all from the layer top down (layer mean)
            index = None
            if spec.method == "plev_select":
                index = _level_indices(ds, stream, path, [spec.plev_hpa])
            elif spec.method in ("profile", "layer_mean"):
                if spec.method == "profile":
                    wanted = list(spec.plev_list)
                else:
                    # From the ground up to the first level at or above the layer top (that level is needed to reach the top)
                    available = np.asarray(ds[_name(stream, "level_dim")][:], dtype=np.float64)
                    above = available[available <= spec.layer[1] + 1e-6]
                    if above.size == 0:
                        raise ValueError(f"{path}: no pressure level reaches the layer top {spec.layer[1]:g} hPa")
                    wanted = sorted((float(p) for p in available if p >= above.max() - 1e-6), reverse=True)
                if levels_hpa is not None and wanted != levels_hpa:
                    raise ValueError(f"{path}: the pressure levels differ between the files of the month")
                levels_hpa = wanted
                index = _level_indices(ds, stream, path, wanted)
            lat = np.asarray(ds[_name(stream, "lat_name")][:], dtype=np.float64)
            flip = bool(lat[0] > lat[-1])
            # Sum and count of the valid values over the records, block by block
            nt = len(ds.dimensions["time"])
            for t0 in range(0, nt, RECORD_BLOCK):
                if index is None:
                    block = var[t0:t0 + RECORD_BLOCK]
                elif spec.method == "plev_select":
                    block = var[t0:t0 + RECORD_BLOCK, int(index[0])]
                else:
                    # One read of the range of levels, then the wanted ones in the wanted order
                    block = var[t0:t0 + RECORD_BLOCK, int(index.min()):int(index.max()) + 1][:, index - index.min()]
                block = _filled(block)
                if total is None:
                    total, count = np.zeros(block.shape[1:]), np.zeros(block.shape[1:], dtype=np.int64)
                total += np.nansum(block, axis=0)
                count += np.isfinite(block).sum(axis=0)
            n_records += nt
    # Mean of the valid records; cells without any valid record are NaN
    with np.errstate(all="ignore"):
        mean = np.where(count > 0, total / np.maximum(count, 1), np.nan)
    if flip:
        mean = mean[..., ::-1, :].copy()
    info = {"units": units, "n_records": n_records, "n_records_expected": _expected_records(stream, year, month, calendar)}
    if levels_hpa is not None:
        info["levels_pa"] = [100.0 * p for p in levels_hpa]
    return mean, info


def read_latlon_dewpoint(stream, files, spec, year, month, calendar):
    """Month mean of the specific humidity computed record by record from the dewpoint and the surface pressure of two sets of lat-lon files.

    Args:
        stream: ``StreamSpec`` of the dewpoint files.
        files: the dewpoint files of the month.
        spec: ``VarSpec`` of method dewpoint (``raw`` = dewpoint variable; ``surface_pressure`` = root, pattern, raw of the companion files).
        year, month, calendar: the month.

    Returns:
        (mean specific humidity in kg/kg (lat, lon) with ascending latitude, info) with ``units`` (of the two inputs), ``n_records`` and
        ``n_records_expected``. Raises ``ValueError`` when the two sets of files do not have the same records on the same grid.
    """
    companion = StreamSpec(f"{stream.name}_surface_pressure", spec.surface_pressure["root"], spec.surface_pressure["pattern"], "latlon", None,
                           stream.options, ())
    others = find_files(companion, year, month, calendar)
    if len(others) != len(files):
        raise ValueError(f"{spec.name}: {len(files)} dewpoint files but {len(others)} surface-pressure files for {year}-{month:02d}")
    total, count, n_records, units, flip = None, None, 0, "", False
    # Loop over the pairs of files: the records of the two files must be the same times on the same grid
    for path, other in zip(files, others):
        with netCDF4.Dataset(path) as ds, netCDF4.Dataset(other) as ps_ds:
            times, ps_times = np.asarray(ds["time"][:], dtype=np.float64), np.asarray(ps_ds["time"][:], dtype=np.float64)
            if ds["time"].units != ps_ds["time"].units or times.shape != ps_times.shape or not np.array_equal(times, ps_times):
                raise ValueError(f"{spec.name}: the times of {os.path.basename(path)} and {os.path.basename(other)} differ")
            lat = np.asarray(ds[_name(stream, "lat_name")][:], dtype=np.float64)
            if not np.array_equal(lat, np.asarray(ps_ds[_name(stream, "lat_name")][:], dtype=np.float64)):
                raise ValueError(f"{spec.name}: the latitudes of {os.path.basename(path)} and {os.path.basename(other)} differ")
            flip = bool(lat[0] > lat[-1])
            var, ps_var = ds[spec.raw], ps_ds[spec.surface_pressure["raw"]]
            units = f"{getattr(var, 'units', '')}, {getattr(ps_var, 'units', '')}"
            # Block by block: the humidity of every record, then its sum and count
            nt = times.size
            for t0 in range(0, nt, RECORD_BLOCK):
                q = vertical.q_from_dewpoint(_filled(var[t0:t0 + RECORD_BLOCK]), _filled(ps_var[t0:t0 + RECORD_BLOCK]))
                if total is None:
                    total, count = np.zeros(q.shape[1:]), np.zeros(q.shape[1:], dtype=np.int64)
                total += np.nansum(q, axis=0)
                count += np.isfinite(q).sum(axis=0)
            n_records += nt
    with np.errstate(all="ignore"):
        mean = np.where(count > 0, total / np.maximum(count, 1), np.nan)
    if flip:
        mean = mean[::-1].copy()
    return mean, {"units": units, "n_records": n_records, "n_records_expected": _expected_records(stream, year, month, calendar)}
