#!/usr/bin/env python
"""End-to-end check of the 1 degree files against a published figure: the daily-mean rain-rate PDF of SCREAM 3 km in the tropics.

Hillman et al. (2026, Fig. 4a/b) show the frequency distribution of DAILY precipitation at 1 degree in the tropics (30S-30N) for the same SCREAM
3-km simulations, df/dlog(P) against P in mm/day, with a peak of about 0.42 near 2 mm/day (all tropics) and about 0.32 near 7 mm/day (tropical
land). This script makes the daily means from the hourly 1 degree files of this workflow (days with 24 hours), histograms them in log bins from
0.01 to 1000 mm/day, normalizes df/dlog10(P) over ALL days (also those below 0.01 mm/day) and plots it from 0.1 mm/day with the two published
peaks. The normalization of the published figure is not stated; this is the one that reproduces its curve (normalizing over the days with
P >= 0.1 mm/day made the peaks 1.4 times too high). It is a check by eye, not an exact reproduction (other years, possibly another land mask).

Example:
    python checks/daily_pdf_vs_hillman.py --config config/3km_CTL.yaml --years 1996 1997 --workers 64 --out pdf_vs_hillman.png
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime as dt
import sys
from collections import defaultdict
from pathlib import Path

import netCDF4
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rainhist.config import load_config  # noqa: E402
from rainhist.histrun import month_files  # noqa: E402
from rainhist.hist import hist_input_path  # noqa: E402

PER_DECADE = 50
EDGES = 10.0 ** (np.arange(-2 * PER_DECADE, 3 * PER_DECADE + 1) / PER_DECADE)        # 0.01 .. 1000 mm/day


def daily_counts(args):
    """Histogram of the daily-mean rain of one day (the task of the process pool).

    Args:
        args: ``(paths, rows, water_rows, land_max)``: the 24 coarse files of the day, the row slice of 30S-30N, the percent water of those rows
            and the land threshold.

    Returns:
        ``(counts_all, counts_land, below_all, below_land)``: histograms of the cell daily means (mm/day) in ``EDGES`` and the number of cell-days
        below the first edge (0.01 mm/day) for all cells and for land.
    """
    paths, rows, water, land_max = args
    total = None
    for p in paths:
        with netCDF4.Dataset(p) as ds:
            ds.set_auto_maskandscale(False)
            x = np.asarray(ds["precipitation"][0, rows, :], dtype="f8")
        total = x if total is None else total + x
    daily = total / len(paths) * 24.0                                          # mean rate (mm/h) -> mm/day
    ok = np.isfinite(daily)
    land = ok & (water <= land_max)
    return (np.histogram(daily[ok], bins=EDGES)[0], np.histogram(daily[land], bins=EDGES)[0], int((daily[ok] < EDGES[0]).sum()), int((daily[land] < EDGES[0]).sum()))


def main(argv=None):
    """Compute and plot the daily PDF."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--years", type=int, nargs="+", required=True)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--out", default="pdf_vs_hillman.png")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    g = cfg.dst_grid
    lat = g.lat()
    rows = slice(int(np.argmax(lat >= -30.0)), int(lat.size - np.argmax(lat[::-1] <= 30.0)))
    with netCDF4.Dataset(cfg.landmask_coarse_path()) as ds:
        water = np.asarray(ds[cfg.landmask["variable"]][rows, :], dtype="f8")
    # Days with all 24 hourly files: the day of a time stamp is that of (time - 1 minute), which puts 00:00 into the day before (SCREAM
    # stamps are the end of the hour) and keeps the half-past stamps of IMERG in their day
    days = defaultdict(list)
    for month, files in month_files(cfg, "coarse").items():
        if month[0] in args.years:
            for f in files:
                days[(f.time - dt.timedelta(minutes=1)).date()].append(hist_input_path(cfg, f.path, "coarse"))
    full = [(sorted(p), rows, water, float(cfg.hist["land_max_water"])) for d, p in sorted(days.items()) if len(p) == 24 and d.year in args.years]
    print(f"{len(full)} complete days of {len(days)} in years {args.years}")
    with cf.ProcessPoolExecutor(args.workers) as pool:
        parts = list(pool.map(daily_counts, full, chunksize=4))
    counts = [np.sum([p[i] for p in parts], axis=0).astype(float) for i in (0, 1)]
    below = [float(sum(p[i] for p in parts)) for i in (2, 3)]

    # df/dlog10(P) normalized over all days of the histogram range (>= 0.01 mm/day), and the peak of each curve
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": "STIXGeneral", "mathtext.fontset": "stix", "font.size": 13})
    centres, width = np.sqrt(EDGES[1:] * EDGES[:-1]), np.log10(EDGES[1:] / EDGES[:-1])
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    for ax, c, b, title, hill in zip(axes, counts, below, ("All tropics (30S-30N)", "Tropical land"), ((2.0, 0.42), (7.0, 0.32))):
        keep = centres >= 0.1
        n_all = c.sum() + b
        f = c[keep] / (n_all * width[keep])
        print(f"{title}: {100 * (c[~keep].sum() + b) / n_all:.1f} % of the {int(n_all)} cell-days are below 0.1 mm/day, {100 * b / n_all:.1f} % below 0.01")
        ax.plot(centres[keep], f, color="tab:blue", lw=2, label=f"this workflow ({cfg.label}, {min(args.years)}-{max(args.years)})")
        ax.plot(*hill, marker="*", ms=16, color="k", ls="none", label="Hillman et al. peak (approx., from the figure)")
        ax.set_xscale("log")
        ax.set_xlim(0.1, 500)
        ax.set_ylim(0, 0.5)
        ax.set_xlabel("P (mm/day)")
        ax.set_title(title)
        ax.grid(ls=":")
        i = int(np.argmax(f))
        print(f"{title}: peak {f[i]:.3f} at {centres[keep][i]:.2f} mm/day (published: {hill[1]} at about {hill[0]})")
    axes[0].set_ylabel("df/dlog10(P)")
    axes[0].legend(fontsize=9, loc="upper right")
    fig.tight_layout()
    fig.savefig(args.out, dpi=150)
    print(f"figure: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
