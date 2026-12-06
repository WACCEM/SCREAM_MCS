#!/usr/bin/env python
"""
compare_regridding_effect.py: the effect of the regridding method on the MCS statistics: one month of P4K tracked twice with identical settings, once with conservative 0.1 degree fields
(the P4K campaign) and once with the method of the P0K run (remap_p4k_p0k_method.py).

Printed (and written as a table): the fields (mean, percentiles and maximum of the rain rate, heavy rain area, cold cloud area), the MCS statistics (number, duration, areas, rain rates, rain volume,
speed; robust MCS only, means over the MCS hours) and the MCS share of the precipitation, for 60S-60N and for 20S-20N, each with the relative difference (P0K method minus conservative).

Example:
    python compare_regridding_effect.py /pscratch/sd/f/feng045/remap_dev/effect --out effect_201909.csv
"""

from __future__ import annotations

import argparse
import glob
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
import xarray as xr

RUNS = ("cons", "p0k")
BANDS = {"60S-60N": 60.0, "20S-20N": 20.0}
OLR, PCP = "LW_flux_up_at_model_top", "precip_total_surf_mass_flux"
# Bins of the rain rate histogram [mm/h]: fine enough for percentiles of wet pixels
BINS = np.concatenate([[0.0, 0.1], np.geomspace(0.1, 1000.0, 801)[1:]])


def field_sums(path):
    """Area-weighted sums of one hourly file for both bands.

    Args:
        path: remapped file (OLR W/m2, precipitation m/s).

    Returns:
        dict {band: (sums array, histogram of the rain rate weighted with the area)}.
    """
    with xr.open_dataset(path) as ds:
        lat, olr, rain = ds.lat.values, ds[OLR].values[0], ds[PCP].values[0] * 3.6e6
    weight = np.broadcast_to(np.cos(np.radians(lat))[:, None], rain.shape)
    out = {}
    # Loop over the latitude bands
    for band, limit in BANDS.items():
        rows = np.abs(lat) < limit
        w, r, o = weight[rows], rain[rows], olr[rows]
        # OLR of the Tb threshold of cold clouds, 241 K, by the empirical relation of PyFLEXTRKR's olr_to_tb: about 180 W/m2; here only a common measure of cold cloud area
        sums = np.array([w.sum(), (w * r).sum(), (w * o).sum(), w[r > 2].sum(), w[r > 10].sum(), (w * r)[r > 10].sum(), w[o < 180].sum(), r.max()])
        out[band] = (sums, np.histogram(r, bins=BINS, weights=w)[0])
    return out


def fields(folder, workers):
    """Statistics of the fields of a month, per band.

    Args:
        folder: folder of the remapped files.
        workers: processes.

    Returns:
        dict {(band, name): value}.
    """
    files = sorted(glob.glob(f"{folder}/*/scream_cess2_p4k_*.nc"))
    with ProcessPoolExecutor(workers) as pool:
        parts = list(pool.map(field_sums, files, chunksize=4))
    res = {}
    for band in BANDS:
        s = np.array([p[band][0] for p in parts])
        hist = sum(p[band][1] for p in parts)
        total, area = s[:, :7].sum(0), s[:, 0].sum()
        wet = np.cumsum(hist[1:]) / hist[1:].sum()
        centre = np.sqrt(BINS[1:-1] * BINS[2:])
        res.update({(band, "fields: hours"): len(files), (band, "fields: mean rain [mm/day]"): 24 * total[1] / area, (band, "fields: mean OLR [W/m2]"): total[2] / area,
                    (band, "fields: area with rain > 2 mm/h [%]"): 100 * total[3] / area, (band, "fields: area with rain > 10 mm/h [%]"): 100 * total[4] / area,
                    (band, "fields: share of the rain from > 10 mm/h [%]"): 100 * total[5] / total[1], (band, "fields: area with OLR < 180 W/m2 [%]"): 100 * total[6] / area,
                    (band, "fields: P99 of the wet pixels (> 0.1 mm/h) [mm/h]"): centre[np.searchsorted(wet, 0.99)],
                    (band, "fields: P99.9 of the wet pixels [mm/h]"): centre[np.searchsorted(wet, 0.999)], (band, "fields: mean of the hourly maxima [mm/h]"): s[:, 7].mean()})
    return res


def statistics(root, read_tables):
    """MCS statistics of a run, per band (the band of the mean position of a track).

    Args:
        root: root folder of the tracking.
        read_tables: pyflextrkr.rowstats.read_tables.

    Returns:
        dict {(band, name): value}.
    """
    res = {}
    for base, label in (("mcs_tracks_2", "Tb MCS"), ("mcs_tracks_final_2", "robust MCS")):
        t = read_tables(sorted(glob.glob(f"{root}/stats/{base}*.rows"))[0])
        e, number = t.entries, np.repeat(np.arange(len(t.duration)), t.duration)
        lat = np.bincount(number, np.nan_to_num(e["meanlat"]), len(t.duration)) / np.maximum(t.duration, 1)
        for band, limit in BANDS.items():
            keep = np.abs(lat) < limit
            hours = keep[number]
            res[band, f"{label}: number"] = int(keep.sum())
            res[band, f"{label}: mean duration of the track [h]"] = t.duration[keep].mean()
            if label == "Tb MCS":
                continue
            mean = lambda name: np.nanmean(np.where(e[name][hours] == -9999, np.nan, e[name][hours].astype("f8")))
            heavy = np.nan_to_num(e["total_heavyvolrain"][hours].astype("f8")).sum() / np.nansum(e["total_volrain"][hours].astype("f8"))
            for name, text in (("ccs_area", "cold cloud area [km2]"), ("pf_area__0", "area of the largest PF [km2]"), ("pf_rainrate__0", "mean rain rate of the largest PF [mm/h]"),
                               ("pf_maxrainrate__0", "maximum rain rate of the largest PF [mm/h]"), ("total_volrain", "rain volume [km2 mm/h]"), ("movement_speed", "speed [m/s]")):
                res[band, f"{label}: {text}"] = mean(name)
            res[band, f"{label}: share of the rain volume from > 10 mm/h [%]"] = 100 * heavy
    # The MCS share of the precipitation, from the monthly rain map (amounts [mm] on the 0.1 degree grid)
    with xr.open_dataset(sorted(glob.glob(f"{root}/stats/monthly/mcs_rainmap_201909.nc"))[0]) as ds:
        total, mcs = ds["precipitation"].squeeze(), ds["mcs_precipitation"].squeeze()
        w = np.cos(np.radians(ds["lat"]))
        for band, limit in BANDS.items():
            keep = np.abs(ds["lat"]) < limit
            res[band, "MCS share of the precipitation [%]"] = float(100 * (mcs * w).where(keep).sum() / (total * w).where(keep).sum())
    return res


def main(argv=None):
    """Print and write the table; returns the exit code."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("root", help="folder with cons/ and p0k/ (each remap_0.1deg/ and mcs/)")
    p.add_argument("--out", default=None, help="csv file of the table")
    p.add_argument("--code-dir", default="/global/homes/f/feng045/program/PyFLEXTRKR-dev")
    p.add_argument("--workers", type=int, default=32)
    args = p.parse_args(argv)
    sys.path.insert(0, args.code_dir)
    from pyflextrkr.rowstats import read_tables

    columns = {run: {**fields(f"{args.root}/{run}/remap_0.1deg", args.workers), **statistics(f"{args.root}/{run}/mcs", read_tables)} for run in RUNS}
    table = pd.DataFrame(columns)
    table.index.names = ["band", "quantity"]
    table["difference [%]"] = 100 * (table["p0k"] / table["cons"] - 1)
    table = table.rename(columns={"cons": "conservative", "p0k": "P0K method"}).sort_index(level=0, sort_remaining=False)
    pd.set_option("display.width", 220, "display.max_rows", 200, "display.max_colwidth", 80)
    print(table.round(3).to_string())
    if args.out:
        table.to_csv(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
