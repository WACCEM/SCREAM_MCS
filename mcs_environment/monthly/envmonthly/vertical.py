"""Vertical interpolation of model-level fields to a pressure level, and the below-ground mask.

``interp_to_plev`` is the algorithm of ``e3sm_polun/scripts/interp_to_plev.py`` (``interp_column_logp``): linear in ln(p), NaN where the target
pressure lies above the highest or below the lowest model level, written for one record shaped (level, cell) instead of (time, level, cell).
The tests compare the two on random columns.
"""

from __future__ import annotations

import numpy as np


def hybrid_pressure(a, b, p0, ps):
    """Pressure of hybrid sigma-pressure levels, ``p = a * p0 + b * ps``.

    Args:
        a, b: hybrid coefficients (hyam, hybm) as 1-D arrays of the levels.
        p0: reference pressure in Pa (scalar).
        ps: surface pressure in Pa, 1-D over the cells.

    Returns:
        pressure in Pa, float64 array (level, cell). With the monthly-mean ``ps`` this is exactly the monthly mean of the pressure of the level.
    """
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    return a[:, None] * float(p0) + b[:, None] * np.asarray(ps, dtype=np.float64)[None, :]


def check_pressure_order(pres):
    """Raise ``ValueError`` unless the pressure increases from the first level (top) to the last (bottom).

    Args:
        pres: pressure (level, cell).
    """
    # The mean over the cells of the first and last level decides (NaN cells are ignored)
    top, bottom = np.nanmean(pres[0]), np.nanmean(pres[-1])
    if not top < bottom:
        raise ValueError(f"pressure must increase with the level index (mean of the first level {top:.1f} Pa, of the last {bottom:.1f} Pa)")


def interp_to_plev(var, pres, plev_pa):
    """Interpolate a field to one pressure level, linearly in ln(p).

    Args:
        var: field (level, cell) on model levels; NaN where missing.
        pres: pressure of the levels in Pa (level, cell), increasing with the level index.
        plev_pa: target pressure in Pa.

    Returns:
        1-D float64 array over the cells: the field at ``plev_pa``; NaN where the target is above the first level or below the last level
        (below the ground), or where one of the two bracketing values is NaN.
    """
    var = np.asarray(var, dtype=np.float64)
    pres = np.asarray(pres, dtype=np.float64)
    nk, nc = var.shape
    # Index of the level just above the target (lower pressure): k = (number of levels with p < target) - 1
    k = np.sum(pres < plev_pa, axis=0) - 1
    valid = (k >= 0) & (k < nk - 1)
    kc = np.clip(k, 0, nk - 2)
    cells = np.arange(nc)
    # The two bracketing levels of every cell
    p1, p2 = pres[kc, cells], pres[kc + 1, cells]
    v1, v2 = var[kc, cells], var[kc + 1, cells]
    # Linear in ln(p): weight of the lower level
    with np.errstate(all="ignore"):
        w = (np.log(plev_pa) - np.log(p1)) / (np.log(p2) - np.log(p1))
        res = v1 + w * (v2 - v1)
    return np.where(valid, res, np.nan)


def mask_below_ground(value, ps_pa, plev_hpa):
    """Set a pressure-level field to NaN where the surface pressure is below the level (the level lies under the ground).

    Same rule as ``mcsenv.derive.mask_below_ground``.

    Args:
        value: field of any shape.
        ps_pa: surface pressure in Pa on the same shape (NaN = unknown, which also masks).
        plev_hpa: pressure level in hPa.

    Returns:
        float64 copy of ``value`` with NaN where ``ps < level`` or ``ps`` is not finite.
    """
    out = np.array(value, dtype=np.float64, copy=True)
    out[~(np.asarray(ps_pa, dtype=np.float64) >= float(plev_hpa) * 100.0)] = np.nan
    return out


def interp_to_levels(var, pres, plevs_pa):
    """Interpolate a field to several pressure levels: ``interp_to_plev`` level by level.

    Args:
        var: field (level, cell) on model levels.
        pres: pressure of the levels in Pa (level, cell), increasing with the level index.
        plevs_pa: sequence of target pressures in Pa.

    Returns:
        float64 array (len(plevs_pa), cell) in the order of ``plevs_pa``; NaN above the first and below the last model level.
    """
    return np.stack([interp_to_plev(var, pres, p) for p in plevs_pa])


def layer_mean_model(var, pint, bottom_pa, top_pa):
    """Pressure-weighted (mass-weighted) mean of the above-ground part of a layer, from model layers.

    Every model layer is the slab between two interface pressures and carries its value; its weight is the thickness (in pressure) of its
    overlap with the layer [``top_pa``, min(``bottom_pa``, surface pressure)]. The surface pressure is the lowest interface.

    Args:
        var: field (level, cell) on model levels; a NaN level gets no weight.
        pint: interface pressures in Pa (level + 1, cell), increasing with the index; the last one is the surface pressure.
        bottom_pa: bottom of the layer in Pa, or None for the surface.
        top_pa: top of the layer in Pa.

    Returns:
        1-D float64 array over the cells; NaN where no part of the layer is above the ground.
    """
    var = np.asarray(var, dtype=np.float64)
    pint = np.asarray(pint, dtype=np.float64)
    if pint.shape != (var.shape[0] + 1, var.shape[1]):
        raise ValueError(f"interface pressures {pint.shape} do not fit the field {var.shape}")
    # The lower bound of the layer in every column: the bottom of the layer, but never below the ground
    surface = pint[-1]
    low = surface if bottom_pa is None else np.minimum(float(bottom_pa), surface)
    # Overlap of every model layer with [top, low], in pressure
    weight = np.clip(np.minimum(pint[1:], low[None, :]) - np.maximum(pint[:-1], float(top_pa)), 0.0, None)
    weight = np.where(np.isfinite(var) & np.isfinite(weight), weight, 0.0)
    total = weight.sum(axis=0)
    with np.errstate(all="ignore"):
        mean = (weight * np.where(np.isfinite(var), var, 0.0)).sum(axis=0) / total
    return np.where(total > 0, mean, np.nan)


def layer_mean_plev(var, plevs_pa, ps_pa, bottom_pa, top_pa):
    """Pressure-weighted mean of the above-ground part of a layer, from values on pressure levels and the surface pressure.

    The profile is linear in pressure between two levels that are above the ground; between the lowest level above the ground and the
    surface it keeps the value of that level (as the lowest model layer does in ``layer_mean_model``). Values on levels below the ground
    are never used. The integral over [``top_pa``, min(``bottom_pa``, surface pressure)] is divided by that thickness.

    Args:
        var: values (level, ...) on the pressure levels.
        plevs_pa: the pressures of the levels in Pa (any order); the highest one (lowest pressure) must not be below the layer top.
        ps_pa: surface pressure in Pa, the shape of one level.
        bottom_pa: bottom of the layer in Pa, or None for the surface.
        top_pa: top of the layer in Pa.

    Returns:
        float64 array of the shape of one level; NaN where no part of the layer is above the ground (or a used value is NaN).
    """
    plevs = np.asarray(plevs_pa, dtype=np.float64)
    order = np.argsort(plevs)                       # from the lowest to the highest pressure (top to bottom)
    plevs = plevs[order]
    values = np.asarray(var, dtype=np.float64)[order]
    ps = np.asarray(ps_pa, dtype=np.float64)
    if plevs[0] > top_pa:
        raise ValueError(f"the levels start at {plevs[0]:g} Pa, below the layer top {top_pa:g} Pa")
    low = ps if bottom_pa is None else np.minimum(float(bottom_pa), ps)
    total, depth = np.zeros(ps.shape), np.zeros(ps.shape)

    def add(use, upper, lower, value):
        """Add the segment [upper, lower] (Pa) with its mean ``value`` in the columns ``use`` to the integral and the thickness."""
        np.add(total, np.where(use, value * (lower - upper), 0.0), out=total)
        np.add(depth, np.where(use, lower - upper, 0.0), out=depth)

    # Loop over the pairs of neighbouring levels
    for j in range(plevs.size - 1):
        p1, p2 = plevs[j], plevs[j + 1]
        # Both levels above the ground: linear segment, clipped to the layer; its mean is the value at the middle of the clipped part
        upper, lower = np.maximum(p1, top_pa) * np.ones(ps.shape), np.minimum(p2, low)
        middle = 0.5 * (upper + lower)
        add((p2 <= ps) & (lower > upper), upper, lower, values[j] + (middle - p1) / (p2 - p1) * (values[j + 1] - values[j]))
        # The ground lies between the two levels: the value of the upper level is held down to the surface
        lower = np.minimum(ps, low)
        add((p1 <= ps) & (p2 > ps) & (lower > upper), upper, lower, values[j])
    # The ground lies below the lowest level: its value is held down to the surface
    upper = np.maximum(plevs[-1], top_pa) * np.ones(ps.shape)
    add((ps > plevs[-1]) & (low > upper), upper, low, values[-1])
    with np.errstate(all="ignore"):
        mean = total / depth
    return np.where((depth > 0) & np.isfinite(ps), mean, np.nan)


# Ratio of the gas constants of dry air and water vapour, Rd / Rv, with the values of the ECMWF model (IFS)
EPS_IFS = 287.0597 / 461.5250


def q_from_dewpoint(dewpoint_k, pressure_pa):
    """Specific humidity from the dewpoint temperature and the pressure, with the saturation formula over water of the ECMWF model.

    ``es = 611.21 * exp(17.502 * (Td - 273.16) / (Td - 32.19))`` (Teten's formula as in IFS, which defines the 2 m dewpoint of ERA5);
    ``q = eps * es / (p - (1 - eps) * es)``.

    Args:
        dewpoint_k: dewpoint temperature in K.
        pressure_pa: pressure in Pa (broadcastable).

    Returns:
        specific humidity in kg/kg (float64), NaN where an input is NaN.
    """
    td = np.asarray(dewpoint_k, dtype=np.float64)
    with np.errstate(all="ignore"):
        es = 611.21 * np.exp(17.502 * (td - 273.16) / (td - 32.19))
        return EPS_IFS * es / (np.asarray(pressure_pa, dtype=np.float64) - (1.0 - EPS_IFS) * es)
