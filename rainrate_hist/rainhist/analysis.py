"""Helpers for the notebooks: select months, re-bin the stored fine bins, PDFs, the contribution to the rain amount, percentiles.

The histogram files store, per month, region, surface and category, the number of cells (``count``) and the sum of the rain rate (``rain``) in
every fine bin (and their cos(lat)-weighted versions ``count_area`` and ``rain_area``). Everything below works on those sums, so the contribution
of a bin to the rain amount is the real rain of its cells, not "count x bin value". Rain rates are in mm/h; ``to_mm_day`` multiplies by 24.

A typical use::

    ds = xr.open_dataset("rainrate_hist_OBS_200701_201712.nc")
    s = sum_months(ds, years=range(2007, 2018))                       # one sum over the selected months
    x = s["hist_log100"].sel(region="tropics", surface="ocean", category="total")
    counts = x.sel(stat="count").values
    edges = ds["bin_edges_log100"].values
    new_edges = log_edges(20)                                          # 20 bins per decade (every 5th fine edge)
    c20 = rebin(counts, edges, new_edges)
    p = pdf(c20, new_edges, kind="dlog10", min_rain=1.0)               # df/dlog10(R) of the cells with R >= 1 mm/h
"""

from __future__ import annotations

import numpy as np
import xarray as xr

# Variables that are sums over time and can be added over months
SUM_PREFIXES = ("hist_", "below_", "above_")
SUM_NAMES = ("zero", "valid", "hours_found", "hours_expected", "files_failed")


def sum_months(ds, months=None, years=None, season=None, drop_flagged=False):
    """Sum the histogram variables of the selected months of a combined file.

    Args:
        ds: ``xarray.Dataset`` of a combined file (dimension ``month`` with YYYYMM values).
        months: list of calendar months 1..12 to keep (default all).
        years: list or range of years to keep (default all).
        season: three-letter season such as ``"JJA"`` (sets ``months``; default None).
        drop_flagged: True drops the months flagged ``month_flag`` (too few hours; default False keeps them).

    Returns:
        ``xarray.Dataset`` without the ``month`` dimension holding the summed ``hist_*``, ``below_*``, ``above_*``, ``zero``, ``valid`` and the
        hour counts, plus the bin edges and centres. ``attrs["n_months"]`` is the number of months added.
    """
    yyyymm = ds["month"].values
    keep = np.ones(yyyymm.shape, bool)
    if season:
        names = "JFMAMJJASOND"
        start = (names * 2).find(season)
        if len(season) < 2 or start < 0:
            raise ValueError(f"unknown season '{season}'")
        months = [((start + i) % 12) + 1 for i in range(len(season))]
    if months is not None:
        keep &= np.isin(yyyymm % 100, list(months))
    if years is not None:
        keep &= np.isin(yyyymm // 100, list(years))
    if drop_flagged and "month_flag" in ds:
        keep &= ds["month_flag"].values == 0
    sub = ds.isel(month=np.flatnonzero(keep))
    out = xr.Dataset(attrs=dict(ds.attrs, n_months=int(keep.sum())))
    for name, var in sub.data_vars.items():
        if name.startswith(SUM_PREFIXES) or name in SUM_NAMES:
            out[name] = var.sum("month")
        elif "month" not in var.dims:
            out[name] = var
    for name in sub.coords:
        if name != "month" and name not in out.coords:
            out = out.assign_coords({name: sub[name]})
    return out


def log_edges(per_decade, min_exp=-3, max_exp=3):
    """Edges of log-spaced bins as the stored ones: ``10 ** (k / per_decade)`` (the stored 100 per decade are every ``100 / per_decade``-th)."""
    k = np.arange(min_exp * per_decade, max_exp * per_decade + 1)
    return np.power(10.0, k / float(per_decade))


def linear_edges(step, lo=0.0, hi=300.0):
    """Edges of linear bins of width ``step`` (a multiple of the stored 0.1 mm/h), as the stored ones: integer multiples divided by 1 / step."""
    inv = int(round(1.0 / step))
    return (np.arange(int(round(lo * inv)), int(round(hi * inv)) + 1)) / float(inv)


def rebin(values, edges, new_edges):
    """Add up neighbouring fine bins into wider bins.

    Args:
        values: array whose last axis is the fine bins (``edges.size - 1`` values): counts or rain sums.
        edges: the stored bin edges.
        new_edges: the new edges; each must be one of the stored edges (to 1e-9 relative), ascending. Bins of ``edges`` outside
            ``new_edges[0] .. new_edges[-1]`` are left out.

    Returns:
        array with the last axis of ``new_edges.size - 1`` bins.
    """
    edges, new_edges = np.asarray(edges, dtype="f8"), np.asarray(new_edges, dtype="f8")
    pos = np.searchsorted(edges, new_edges)
    pos = np.clip(pos, 0, edges.size - 1)
    near = np.isclose(edges[pos], new_edges, rtol=1e-9, atol=0.0)
    if not near.all():
        bad = new_edges[~near][:5]
        raise ValueError(f"new edges are not stored edges: {bad}")
    cum = np.concatenate([np.zeros(values.shape[:-1] + (1,)), np.cumsum(np.asarray(values, dtype="f8"), axis=-1)], axis=-1)
    return cum[..., pos[1:]] - cum[..., pos[:-1]]


def adaptive_edges(counts, edges, min_count=100, min_rain=None):
    """Edges that merge neighbouring bins until every merged bin holds at least ``min_count`` cells (for a PDF without noisy tail bins).

    The bins are merged from the highest rain rate downwards, so the tail gets wide bins and the well-sampled part keeps the stored width. Empty
    bins above the highest non-empty bin are dropped (the last edge is the upper edge of that bin). The lowest merged bin may hold fewer than
    ``min_count`` cells if the whole range does.

    Args:
        counts: counts per stored bin (1-D, ``edges.size - 1`` values).
        edges: the stored bin edges.
        min_count: smallest number of cells of a merged bin (default 100: a relative Poisson error of 10 %).
        min_rain: lowest rain rate to keep (default None: all stored bins); must be a stored edge.

    Returns:
        ascending array of edges, a subset of ``edges``; use ``rebin(counts, edges, result)`` for the merged counts.
    """
    edges = np.asarray(edges, dtype="f8")
    c = np.asarray(counts, dtype="f8")
    first = 0 if min_rain is None else int(np.searchsorted(edges, min_rain * (1 - 1e-9)))
    nonzero = np.flatnonzero(c[first:] > 0)
    if nonzero.size == 0:
        return edges[first:first + 2]
    top = first + int(nonzero[-1]) + 1                       # index of the upper edge of the highest non-empty bin
    keep, acc = [top], 0.0
    for i in range(top - 1, first - 1, -1):
        acc += c[i]
        if acc >= min_count and i > first:
            keep.append(i)
            acc = 0.0
    # The lowest group may hold fewer cells than asked for: it is joined to the group above it
    if acc < min_count and len(keep) > 1:
        keep.pop()
    keep.append(first)
    return edges[np.array(sorted(set(keep)))]


def pdf(counts, edges, kind="dlog10", min_rain=None, extra_above=0.0, total=None):
    """Probability density of the rain rate from bin counts.

    The count of a bin is divided by the number of samples and by the width of the bin, so that bins of different width can be compared and the
    integral over the rain rate is 1 (when the denominator is the number of samples in the plotted range).

    Args:
        counts: counts per bin, last axis = bins (``edges.size - 1`` values).
        edges: bin edges (mm/h).
        kind: ``"dlog10"`` (density per decade of rain rate, df/dlog10 R) or ``"dR"`` (density per mm/h).
        min_rain: bins starting below this rain rate are left out (default None keeps all bins). The edge must be one of ``edges``.
        extra_above: number of samples above the last edge (added to the denominator; default 0).
        total: denominator to use instead of the number of samples in the kept bins plus ``extra_above``, for example all valid cells to get a
            frequency of occurrence per cell (default None).

    Returns:
        ``(x, p)``: bin centres (geometric for ``dlog10``, arithmetic for ``dR``) and the density, both for the kept bins.
    """
    edges = np.asarray(edges, dtype="f8")
    counts = np.asarray(counts, dtype="f8")
    first = 0 if min_rain is None else int(np.searchsorted(edges, min_rain * (1 - 1e-9)))
    c, e = counts[..., first:], edges[first:]
    n = (c.sum(axis=-1, keepdims=True) + extra_above) if total is None else np.asarray(total, dtype="f8")[..., None]
    if kind == "dlog10":
        width, x = np.log10(e[1:] / e[:-1]), np.sqrt(e[1:] * e[:-1])
    elif kind == "dR":
        width, x = np.diff(e), 0.5 * (e[1:] + e[:-1])
    else:
        raise ValueError("kind must be 'dlog10' or 'dR'")
    with np.errstate(invalid="ignore", divide="ignore"):
        return x, c / (n * width)


def contribution(rain, edges, min_rain=None, extra_above=0.0):
    """Share of the rain amount that falls in each bin (of the rain of the cells with R >= ``min_rain``).

    Args:
        rain: sum of the rain rate of the cells in each bin (the ``rain`` statistic), last axis = bins.
        edges: bin edges (mm/h).
        min_rain: only rain at or above this rate counts (default None: from the first bin).
        extra_above: rain sum above the last edge, added to the denominator (default 0).

    Returns:
        array of the shares (sum over the kept bins = 1 - ``extra_above`` / denominator), same leading shape as ``rain``, kept bins only.
    """
    edges = np.asarray(edges, dtype="f8")
    first = 0 if min_rain is None else int(np.searchsorted(edges, min_rain * (1 - 1e-9)))
    r = np.asarray(rain, dtype="f8")[..., first:]
    with np.errstate(invalid="ignore", divide="ignore"):
        return r / (r.sum(axis=-1, keepdims=True) + extra_above)


def share_below(valid_rain, rain, edges, min_rain, above_rain=0.0):
    """Share of the total rain amount that comes from cells with a rain rate below ``min_rain`` (the part a threshold leaves out).

    Args:
        valid_rain: total rain over all cells with a value (the ``rain`` statistic of ``valid``).
        rain: rain sums per bin (last axis = bins), ``edges``: their edges (mm/h).
        min_rain: threshold (mm/h), one of the edges.
        above_rain: rain sum above the last edge (default 0).

    Returns:
        ``1 - (rain at or above min_rain) / valid_rain``.
    """
    edges = np.asarray(edges, dtype="f8")
    first = int(np.searchsorted(edges, min_rain * (1 - 1e-9)))
    kept = np.asarray(rain, dtype="f8")[..., first:].sum(axis=-1) + above_rain
    with np.errstate(invalid="ignore", divide="ignore"):
        return 1.0 - kept / np.asarray(valid_rain, dtype="f8")


def percentile(counts, edges, q, min_rain=None, extra_above=0.0, interp="log", extra_below=0.0):
    """Rain-rate percentiles from bin counts, of the cells with R >= ``min_rain`` or (with ``extra_below``) of all cells.

    Args:
        counts: counts per bin, last axis = bins.
        edges: bin edges (mm/h).
        q: percentile(s) in percent, for example ``[90, 99, 99.9, 99.99]``.
        min_rain: only cells at or above this rate are in the distribution (default None: all bins).
        extra_above: cells above the last edge (default 0); percentiles that fall there are returned as NaN.
        interp: ``"log"`` (default) interpolates in log10(R) inside the bin, ``"linear"`` in R.
        extra_below: cells below the first kept bin that are part of the distribution (for example the cells without rain and the cells under the
            first stored edge, to get the percentiles of all cells; default 0). Percentiles that fall among them are returned as NaN.

    Returns:
        array with the leading shape of ``counts`` and a last axis of ``len(q)``. The error is below the bin width (1.2 % at 100 bins per decade).
    """
    edges = np.asarray(edges, dtype="f8")
    q = np.atleast_1d(np.asarray(q, dtype="f8"))
    first = 0 if min_rain is None else int(np.searchsorted(edges, min_rain * (1 - 1e-9)))
    c, e = np.asarray(counts, dtype="f8")[..., first:], edges[first:]
    flat = c.reshape(-1, c.shape[-1])
    out = np.full((flat.shape[0], q.size), np.nan)
    for i, row in enumerate(flat):
        n = row.sum() + extra_above + extra_below
        if n <= 0:
            continue
        cum = np.concatenate([[extra_below], extra_below + np.cumsum(row)])
        for j, qq in enumerate(q):
            target = qq / 100.0 * n
            if target > cum[-1] or target < cum[0]:
                continue
            k = int(np.clip(np.searchsorted(cum, target, side="left") - 1, 0, row.size - 1))
            f = 0.0 if row[k] == 0 else (target - cum[k]) / row[k]
            out[i, j] = (e[k] * (e[k + 1] / e[k]) ** f) if interp == "log" else (e[k] + f * (e[k + 1] - e[k]))
    return out.reshape(c.shape[:-1] + (q.size,))


def to_mm_day(x):
    """mm/h to mm/day (x 24). Note: an hourly rate in mm/day is not a daily-mean rate."""
    return np.asarray(x) * 24.0


def poisson_relative_error(counts):
    """Relative standard error of a bin count, ``1 / sqrt(n)`` (NaN where the count is 0)."""
    c = np.asarray(counts, dtype="f8")
    with np.errstate(divide="ignore", invalid="ignore"):
        return 1.0 / np.sqrt(c)
