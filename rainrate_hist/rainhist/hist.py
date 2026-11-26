"""Streaming rain-rate histograms of the hourly pixel files (coarse 1 degree files, or the native 0.1 degree files).

The histograms are accumulated file by file, so the memory does not depend on the length of the record. The unit of work is a chunk of up to 24
hourly files of one month; a worker returns the sums of its chunk, the parent adds them up and writes one file per month (atomically). Months
are independent, so a run can be restarted, split over job-array tasks, and extended with new months.

What is counted, for every region, surface, category and bin set (dimension order ``CATEGORIES``, ``SURFACES``, ``STATS`` of ``config``):

* regions: lon/lat boxes, cells selected by their centre;
* surfaces: ``ocean``, ``land`` and ``coast`` (cells between the water thresholds) from the percent-water mask of the grid, and ``all`` (the sum);
* categories: ``total`` (every cell), ``mcs_nn`` (cells whose nearest-neighbour ``cloudtracknumber`` > 0), ``mcs_frac`` (cells with at least
  ``mcs_frac_min`` of their area under MCS cloud shields), ``mcs_rain`` (the ``mcs_precipitation`` value, the rain of the MCS pixels only);
* statistics: ``count``, ``count_area`` (each cell weighted by cos(latitude), proportional to its area), ``rain`` (sum of the rain rate) and
  ``rain_area`` (sum of rain rate x cos(latitude)).

For each bin set the rain rate R > 0 goes into ``hist`` (bins), ``below`` (R under the first edge) or ``above`` (R at or over the last edge);
``zero`` counts cells with R <= 0 (no rain) and ``valid`` all cells with a value (so valid = zero + below + bins + above, and the rain of
``valid`` is the total rain). Missing cells (NaN) are not counted anywhere.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path

import netCDF4
import numpy as np

from .config import CATEGORIES, STATS, SURFACES
from .grids import axes_offset
from .runner import TaskResult

# Surface groups used while accumulating: index 0 land, 1 ocean, 2 coast. ``SURFACES`` (all, ocean, land, coast) is built from them at the end.
GROUPS = ("land", "ocean", "coast")
_GROUP_OF_SURFACE = {"ocean": 1, "land": 0, "coast": 2}


@dataclass
class GridInfo:
    """Everything a worker needs to know about the grid of the files and the regions (built once per process).

    ``rows`` slice of the grid rows that cover all regions (a file with extra rows is shifted by its own offset, see ``read_hour``); ``lat``,
    ``lon`` axes of those rows; ``idx`` per region the flat indices of its cells inside the sliced 2-D arrays; ``surf`` per region the surface
    group (0 land, 1 ocean, 2 coast) of those cells; ``wts`` per region the area weights (cos latitude) of those cells; ``grid`` the ``GridSpec``
    of the files.
    """

    grid: object
    rows: slice
    lat: np.ndarray
    lon: np.ndarray
    idx: list
    surf: list
    wts: list
    region_names: list


def surface_groups(water, ocean_min, land_max):
    """Surface group of every cell from the percent-water array: 1 ocean (>= ``ocean_min``), 0 land (<= ``land_max``), 2 coast (between).

    Args:
        water: array of percent water (0..100), any shape.
        ocean_min, land_max: thresholds in percent (``land_max`` < ``ocean_min``).

    Returns:
        int8 array of the same shape.
    """
    out = np.full(np.shape(water), 2, dtype="i1")
    out[np.asarray(water) >= ocean_min] = 1
    out[np.asarray(water) <= land_max] = 0
    return out


def build_grid_info(grid, water, regions, ocean_min, land_max):
    """Region cells, surface groups and area weights for a grid and a list of regions.

    Args:
        grid: ``GridSpec`` of the files (cell centres = ``grid.lat()``, ``grid.lon()``).
        water: percent-water array ``(grid.nlat, grid.nlon)`` on the same grid.
        regions: dict name -> dict(lonmin, lonmax, latmin, latmax) in degrees; cells are selected by their centre (edges included).
        ocean_min, land_max: water thresholds in percent.

    Returns:
        ``GridInfo``. Raises ``ValueError`` when a region contains no cell.
    """
    lat, lon = grid.lat(), grid.lon()
    eps = 1e-9
    # Rows needed by any region, so that only those are read from the files
    need = np.zeros(lat.size, bool)
    for b in regions.values():
        need |= (lat >= b["latmin"] - eps) & (lat <= b["latmax"] + eps)
    if not need.any():
        raise ValueError("no latitude row of the grid lies inside any region")
    r0, r1 = int(np.argmax(need)), int(lat.size - np.argmax(need[::-1]))
    lat_s = lat[r0:r1]
    lat2, lon2 = np.meshgrid(lat_s, lon, indexing="ij")
    surf2 = surface_groups(np.asarray(water)[r0:r1], ocean_min, land_max)
    w2 = np.cos(np.deg2rad(lat2))
    idx, surf, wts = [], [], []
    for name, b in regions.items():
        sel = ((lat2 >= b["latmin"] - eps) & (lat2 <= b["latmax"] + eps) & (lon2 >= b["lonmin"] - eps) & (lon2 <= b["lonmax"] + eps)).ravel()
        if not sel.any():
            raise ValueError(f"region '{name}' contains no cell of the grid")
        k = np.flatnonzero(sel)
        idx.append(k)
        surf.append(surf2.ravel()[k].astype("i8"))
        wts.append(w2.ravel()[k])
    return GridInfo(grid, slice(r0, r1), lat_s, lon, idx, surf, wts, list(regions))


class HistAccumulator:
    """Running sums of the histograms of one or more hours (see the module description for what is counted).

    Args:
        bin_sets: dict name -> ``BinSet``.
        n_regions: number of regions.

    Attributes:
        hist: dict bin set -> array ``(region, group, category, stat, bin)``; ``below``, ``above``: dict bin set -> ``(region, group, category,
        stat)``; ``zero``, ``valid``: ``(region, group, category, stat)``; ``hours``: number of hourly fields added.
    """

    def __init__(self, bin_sets, n_regions):
        self.bin_sets = bin_sets
        self.edges = {n: b.edges() for n, b in bin_sets.items()}
        shape = (n_regions, len(GROUPS), len(CATEGORIES), len(STATS))
        self.hist = {n: np.zeros(shape + (b.nbins,)) for n, b in bin_sets.items()}
        self.below = {n: np.zeros(shape) for n in bin_sets}
        self.above = {n: np.zeros(shape) for n in bin_sets}
        self.zero = np.zeros(shape)
        self.valid = np.zeros(shape)
        self.hours = 0

    def add_hour(self, info, precip, track, fraction, mcs_rain, mcs_frac_min):
        """Add one hourly field.

        Args:
            info: ``GridInfo``.
            precip: rain rate (mm/h) array on the sliced rows ``(len(info.lat), len(info.lon))``, NaN = missing.
            track: array of the nearest-neighbour ``cloudtracknumber`` (0 = none), same shape.
            fraction: array of the share of the cell under MCS cloud shields (0..1), same shape.
            mcs_rain: array of the rain of the MCS pixels only (mm/h, NaN where ``precip`` is NaN), same shape.
            mcs_frac_min: a cell is in category ``mcs_frac`` when ``fraction`` >= this.
        """
        p, c, f, m = (np.asarray(a).ravel() for a in (precip, track, fraction, mcs_rain))
        for r in range(len(info.idx)):
            k, grp, area = info.idx[r], info.surf[r], info.wts[r]
            pr, cr, fr, mr = p[k].astype("f8"), c[k], f[k], m[k].astype("f8")
            # The four categories: the values and which cells are in the category
            cats = ((pr, None), (pr, cr > 0), (pr, fr >= mcs_frac_min), (mr, None))
            for ci, (v, sel) in enumerate(cats):
                ok = np.isfinite(v) if sel is None else (sel & np.isfinite(v))
                self._add(r, ci, v[ok], grp[ok], area[ok])
        self.hours += 1

    def _add(self, r, ci, v, grp, area):
        """Add the cells of one category of one region: values ``v`` (mm/h), surface groups ``grp``, area weights ``area``."""
        # The four statistics of one set of cells: plain count, area-weighted count, rain, area-weighted rain
        weights = (None, area, v, v * area)
        for t, w in enumerate(weights):
            self.valid[r, :, ci, t] += np.bincount(grp, weights=w, minlength=3)
        # Cells without rain: only the two count statistics are non-zero
        z = v <= 0.0
        if z.any():
            self.zero[r, :, ci, 0] += np.bincount(grp[z], minlength=3)
            self.zero[r, :, ci, 1] += np.bincount(grp[z], weights=area[z], minlength=3)
        # Cells with rain, per bin set: bin index 0 = below the first edge, 1..nbins = bins, nbins + 1 = at or above the last edge
        pos = ~z
        if not pos.any():
            return
        vp, gp, ap = v[pos], grp[pos], area[pos]
        wp = (None, ap, vp, vp * ap)
        for name, edges in self.edges.items():
            nb = edges.size - 1
            key = gp * (nb + 2) + np.searchsorted(edges, vp, side="right")
            for t, w in enumerate(wp):
                tot = np.bincount(key, weights=w, minlength=len(GROUPS) * (nb + 2)).reshape(len(GROUPS), nb + 2)
                self.below[name][r, :, ci, t] += tot[:, 0]
                self.above[name][r, :, ci, t] += tot[:, nb + 1]
                self.hist[name][r, :, ci, t, :] += tot[:, 1:nb + 1]

    def merge(self, other):
        """Add the sums of another accumulator (same bin sets and regions) to this one."""
        for n in self.hist:
            self.hist[n] += other.hist[n]
            self.below[n] += other.below[n]
            self.above[n] += other.above[n]
        self.zero += other.zero
        self.valid += other.valid
        self.hours += other.hours

    @staticmethod
    def by_surface(arr):
        """Convert an array with the group axis at position 1 (land, ocean, coast) to the surface axis ``SURFACES`` (all, ocean, land, coast).

        Works for any trailing dimensions (statistics, bins)."""
        return np.stack([arr.sum(axis=1), arr[:, 1], arr[:, 0], arr[:, 2]], axis=1)


# ------------------------------------------------------------------------------------------------------------------------------------
# Reading the fields of one file
# ------------------------------------------------------------------------------------------------------------------------------------
_INFO_CACHE = {}


def get_grid_info(cfg, source):
    """``GridInfo`` of a dataset configuration, built once per process.

    Args:
        cfg: ``Config``.
        source: ``"coarse"`` (the 1 degree files, grid = target grid, land mask coarsened) or ``"native"`` (the original pixel files, grid =
            source grid, original land mask).

    Returns:
        ``GridInfo`` (cached by config file, source and the region / threshold settings).
    """
    h = cfg.hist
    key = (cfg.path, source, repr(sorted(cfg.regions.items())), h["ocean_min_water"], h["land_max_water"])
    if key not in _INFO_CACHE:
        grid = cfg.dst_grid if source == "coarse" else cfg.src_grid
        mask_file = cfg.landmask_coarse_path() if source == "coarse" else Path(cfg.landmask["file"])
        with netCDF4.Dataset(mask_file) as ds:
            axes_offset(grid, np.asarray(ds["lat"][:], dtype="f8"), np.asarray(ds["lon"][:], dtype="f8"))
            water = np.ma.filled(ds[cfg.landmask["variable"]][:].astype("f8"), np.nan)
        if np.isnan(water).any():
            raise ValueError(f"{mask_file} has missing values")
        _INFO_CACHE[key] = build_grid_info(grid, water, cfg.regions, float(h["ocean_min_water"]), float(h["land_max_water"]))
    return _INFO_CACHE[key]


def read_hour(path, info):
    """Read the four fields of one file for the rows the regions need.

    Args:
        path: pixel file (coarse or native, one time step).
        info: ``GridInfo``.

    Returns:
        ``(precip, track, fraction, mcs_rain)`` arrays on the sliced rows. A coarse file holds ``mcs_cloud_fraction`` and ``mcs_precipitation``;
        a native file does not, so they are derived: the fraction is the 0/1 mask ``cloudtracknumber > 0`` and the MCS rain is the rain where
        the mask is set (0 elsewhere, NaN where the rain is NaN). Raises ``ValueError`` when the file is not on the grid.
    """
    with netCDF4.Dataset(path) as ds:
        ds.set_auto_maskandscale(False)
        if ds.dimensions["time"].size != 1:
            raise ValueError(f"{ds.dimensions['time'].size} time steps (one is expected)")
        offset = axes_offset(info.grid, np.asarray(ds["lat"][:], dtype="f8"), np.asarray(ds["lon"][:], dtype="f8"))
        rows = slice(offset + info.rows.start, offset + info.rows.stop)
        precip = np.asarray(ds["precipitation"][0, rows, :], dtype="f4")
        track = np.asarray(ds["cloudtracknumber"][0, rows, :])
        if "mcs_cloud_fraction" in ds.variables:
            fraction = np.asarray(ds["mcs_cloud_fraction"][0, rows, :], dtype="f4")
            mcs_rain = np.asarray(ds["mcs_precipitation"][0, rows, :], dtype="f4")
        else:
            is_mcs = track > 0
            fraction = is_mcs.astype("f4")
            mcs_rain = np.where(is_mcs, precip, np.where(np.isnan(precip), np.nan, 0.0)).astype("f4")
    return precip, track, fraction, mcs_rain


def hist_input_path(cfg, native_path, source):
    """Path of the file to read for a pixel file: its coarse file for ``source="coarse"``, itself for ``"native"``."""
    return str(cfg.coarse_path(native_path)) if source == "coarse" else str(native_path)


def process_hist_chunk(args):
    """Histogram of one chunk of hourly files of one month (the task of the process pool).

    Args:
        args: tuple ``(cfg, source, paths, month)``: the ``Config``, ``"coarse"`` or ``"native"``, the pixel file paths (native paths; the coarse
            path is derived) and ``(year, month)``.

    Returns:
        ``TaskResult`` whose ``payload`` is ``(month, HistAccumulator, [(path, message), ...])``: the sums of the files that were read and the
        files that could not be read. A file that fails does not stop the chunk.
    """
    cfg, source, paths, month = args
    t0 = time.time()
    res = TaskResult(key=f"{month[0]:04d}-{month[1]:02d} {Path(paths[0]).name}", n_files=len(paths))
    info = get_grid_info(cfg, source)
    acc = HistAccumulator(cfg.bin_sets, len(cfg.regions))
    bad = []
    t_read = t_add = 0.0
    for p in paths:
        src = hist_input_path(cfg, p, source)
        try:
            t = time.time()
            fields = read_hour(src, info)
            t_read += time.time() - t
        except Exception as exc:  # noqa: BLE001 - a missing or unreadable file is recorded, the chunk goes on
            bad.append((src, f"{type(exc).__name__}: {exc}"))
            continue
        t = time.time()
        acc.add_hour(info, *fields, float(cfg.hist["mcs_frac_min"]))
        t_add += time.time() - t
    res.written, res.failed = acc.hours, len(bad)
    res.message = " | ".join(f"{Path(s).name}: {m}" for s, m in bad[:3])
    res.steps = {"read": t_read, "count": t_add}
    res.seconds = time.time() - t0
    res.payload = (month, acc, bad)
    return res


# ------------------------------------------------------------------------------------------------------------------------------------
# Month files
# ------------------------------------------------------------------------------------------------------------------------------------
def write_month_file(cfg, path, acc, month, hours_expected, bad, source):
    """Write the histograms of one month (netCDF4, zlib, leading ``month`` dimension of size 1) atomically.

    Args:
        cfg: ``Config``.
        path: file to write.
        acc: ``HistAccumulator`` with the sums of the month.
        month: ``(year, month)``.
        hours_expected: calendar hours of the month inside the period.
        bad: list of ``(path, message)`` of files that could not be read.
        source: ``"coarse"`` or ``"native"`` (recorded).

    Returns:
        ``path`` (str).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.{os.getpid()}.part")
    zl = dict(zlib=True, complevel=4, shuffle=True)
    regions = list(cfg.regions)
    try:
        with netCDF4.Dataset(part, "w", format="NETCDF4") as ds:
            # Dimensions and their coordinate variables
            ds.createDimension("month", 1)
            for dim, names in (("region", regions), ("surface", SURFACES), ("category", CATEGORIES), ("stat", STATS)):
                ds.createDimension(dim, len(names))
                v = ds.createVariable(dim, str, (dim,))
                for i, n in enumerate(names):
                    v[i] = n
            ds.createVariable("month", "i4", ("month",))[0] = month[0] * 100 + month[1]
            ds["month"].long_name = "calendar month of the file time stamps (YYYYMM)"
            for k, name in enumerate(("lonmin", "lonmax", "latmin", "latmax")):
                v = ds.createVariable(f"region_{name}", "f8", ("region",))
                v[:] = [cfg.regions[r][name] for r in regions]
                v.units = "degrees"
            # Counts of the month
            for name, val, text in (("hours_found", acc.hours, "hourly files read"), ("hours_expected", hours_expected, "calendar hours of the month in the period"),
                                    ("files_failed", len(bad), "hourly files that could not be read")):
                v = ds.createVariable(name, "i4", ("month",))
                v[0] = val
                v.long_name = text
            # The histograms
            full = ("month", "region", "surface", "category", "stat")
            for name, bset in cfg.bin_sets.items():
                ds.createDimension(f"bin_{name}", bset.nbins)
                ds.createDimension(f"edge_{name}", bset.nbins + 1)
                v = ds.createVariable(f"bin_edges_{name}", "f8", (f"edge_{name}",))
                v[:] = bset.edges()
                v.units = "mm h-1"
                v = ds.createVariable(f"bin_center_{name}", "f8", (f"bin_{name}",))
                v[:] = bset.centers()
                v.units = "mm h-1"
                v.long_name = "geometric centre of the bin" if bset.kind == "log" else "centre of the bin"
                v = ds.createVariable(f"hist_{name}", "f8", full + (f"bin_{name}",), **zl)
                v[0] = acc.by_surface(acc.hist[name])
                v.long_name = "sum over the hourly fields of the statistic of the cells with rain in each bin"
                for kind, arr in (("below", acc.below[name]), ("above", acc.above[name])):
                    v = ds.createVariable(f"{kind}_{name}", "f8", full, **zl)
                    v[0] = acc.by_surface(arr)
                    v.long_name = f"statistics of the cells with rain {kind} the bins of {name}"
            for name, arr, text in (("zero", acc.zero, "cells without rain (R <= 0)"), ("valid", acc.valid, "all cells with a value; its rain is the total rain")):
                v = ds.createVariable(name, "f8", full, **zl)
                v[0] = acc.by_surface(arr)
                v.long_name = text
            # Global attributes: what the numbers mean
            ds.title = f"Rain-rate histograms of {cfg.label}, month {month[0]:04d}-{month[1]:02d}"
            ds.dataset = cfg.name
            ds.input_files = source
            ds.grid = cfg.dst_grid.name if source == "coarse" else cfg.src_grid.name
            ds.units_rain = "mm h-1"
            ds.stat_meaning = "count: cells; count_area: cells x cos(lat); rain: sum of rain rates (mm/h); rain_area: sum of rain rates x cos(lat)"
            ds.categories = ("total: every cell; mcs_nn: nearest-neighbour cloudtracknumber > 0; mcs_frac: share of the cell under MCS cloud shields >= "
                             f"{cfg.hist['mcs_frac_min']}; mcs_rain: mcs_precipitation (rain of the MCS pixels only)")
            ds.surfaces = (f"ocean: water >= {cfg.hist['ocean_min_water']} %; land: water <= {cfg.hist['land_max_water']} %; coast: in between; "
                           "all: the sum of the three")
            ds.created_on = time.ctime(time.time())
            if bad:
                ds.failed_files = "\n".join(f"{p}: {m}" for p, m in bad[:50])
        os.replace(part, path)
    finally:
        if part.exists():
            part.unlink()
    return str(path)
