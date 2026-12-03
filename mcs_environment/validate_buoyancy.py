#!/usr/bin/env python
"""Validate the lower-tropospheric buoyancy (``mcsenv.buoyancy``) on real data.

Two checks (run on a compute node; each prints a table and writes a CSV):

``era5-tsai``  ERA5 0.25 degree, compared with the pre-computed hackathon fields of Wei-Ming Tsai
               (``/global/cfs/cdirs/wcm_shr/hk25/output_buoyancy/era5/era5_2layers_BLcomponents_hp8_1H.YYYYMM.nc``: ERA5 on HEALPix zoom 8,
               hourly, in m s-2). Both are averaged into 2 x 2 degree boxes over 30S-30N (the HEALPix and lat-lon grids differ), Tsai's values
               are converted to K with K theta_e0 / g = 103.98, and the box means are compared (mean difference, rms, correlation).

``levels``     SCREAM-decadal ne30pg2 6-hourly output: B_L from the 128 native hybrid levels against B_L from the same profiles interpolated
               (linearly in pressure) to the 37 ERA5 pressure levels and to the 11 E3SM levels (1000-500 hPa every 50 hPa), as the other
               sources provide them. This is the size of the vertical-discretisation effect between the sources.

Examples:
    python validate_buoyancy.py era5-tsai --day 2019-01-15 --hours 0 6 12 18 --out era5_tsai.csv
    python validate_buoyancy.py levels --file .../output.scream.decadal.6hourlyINST_ne30pg2.INSTANT.nhours_x6.1995-04-17-21600.nc --out levels.csv
"""

import argparse
import glob
import os
import sys

os.environ.setdefault("HDF5_USE_FILE_LOCKING", "FALSE")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import netCDF4  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from mcsenv.buoyancy import COMPONENTS, hybrid_pressure, lower_tropospheric_buoyancy, q_from_dewpoint  # noqa: E402

ERA5_PL = "/global/cfs/cdirs/m3522/cmip6/ERA5/e5.oper.an.pl"
ERA5_SFC = "/global/cfs/cdirs/m3522/cmip6/ERA5/e5.oper.an.sfc"
TSAI_DIR = "/global/cfs/cdirs/wcm_shr/hk25/output_buoyancy/era5"
ERA5_LEVELS = [1000, 975, 950, 925, 900, 875, 850, 825, 800, 775, 750, 700, 650, 600, 550, 500]
E3SM_LEVELS = [1000, 950, 900, 850, 800, 750, 700, 650, 600, 550, 500]
K_THETA_E0_OVER_G = 3.0 * 340.0 / 9.81                    # m s-2 -> K


# ----------------------------------------------------------------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------------------------------------------------------------
def box_means(lat, lon, values, box=2.0, lat_max=30.0):
    """Means of point values in lat-lon boxes.

    Args:
        lat, lon: point coordinates in degrees (1-D; longitude in any convention).
        values: 1-D values (NaN ignored).
        box: box size in degrees (default 2.0).
        lat_max: only points with |lat| < lat_max (default 30.0).

    Returns:
        pandas Series indexed by (ilat, ilon) box numbers.
    """
    ok = (np.abs(lat) < lat_max) & np.isfinite(values)
    ilat = np.floor((lat[ok] + 90.0) / box).astype(int)
    ilon = np.floor(np.mod(lon[ok], 360.0) / box).astype(int)
    return pd.Series(values[ok]).groupby([ilat, ilon]).mean()


def compare(a, b, label):
    """Mean difference, rms difference and correlation of two box-mean Series on their common boxes (a - b)."""
    joined = pd.concat({"a": a, "b": b}, axis=1).dropna()
    d = joined["a"] - joined["b"]
    return dict(quantity=label, n_boxes=len(joined), mean_a=joined["a"].mean(), mean_b=joined["b"].mean(), mean_diff=d.mean(),
                rms_diff=float(np.sqrt((d ** 2).mean())), corr=joined["a"].corr(joined["b"]))


def era5_file(root, code, when, daily):
    """The ERA5 file of a parameter code (for example ``128_130_t``) that holds the time ``when``; daily files for pressure levels."""
    month = when.strftime("%Y%m")
    pattern = f"{root}/{month}/*.{code}.ll025*.{when.strftime('%Y%m%d')}00_*.nc" if daily else f"{root}/{month}/*.{code}.ll025*.nc"
    files = sorted(glob.glob(pattern))
    if len(files) != 1:
        raise FileNotFoundError(f"{len(files)} files match {pattern}")
    return files[0]


def era5_record(path, var, when, levels=None):
    """One hourly record of an ERA5 variable (levels picked by value) as (cells, levels) or (cells,), with the lat-lon of the cells."""
    with netCDF4.Dataset(path) as ds:
        times = netCDF4.num2date(ds["time"][:], ds["time"].units, only_use_cftime_datetimes=False)
        rec = int(np.flatnonzero(pd.DatetimeIndex(times) == pd.Timestamp(when))[0])
        lat, lon = np.asarray(ds["latitude"][:], float), np.asarray(ds["longitude"][:], float)
        if levels is None:
            values = np.asarray(ds[var][rec], float).ravel()
        else:
            file_levels = np.asarray(ds["level"][:], float)
            index = [int(np.flatnonzero(np.isclose(file_levels, lev))[0]) for lev in levels]
            values = np.asarray(ds[var][rec], float)[index].reshape(len(levels), -1).T
    lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")
    return values, lat2.ravel(), lon2.ravel()


# ----------------------------------------------------------------------------------------------------------------------------------
# Check 1: ERA5 against Tsai's hackathon fields
# ----------------------------------------------------------------------------------------------------------------------------------
def check_era5_tsai(day, hours, box):
    """B_L of ERA5 computed here against Tsai's pre-computed HEALPix fields, as box means over the tropics.

    Args:
        day: date string ``YYYY-MM-DD`` (2019-2021, the years of the hackathon files).
        hours: list of UTC hours.
        box: box size in degrees.

    Returns:
        DataFrame with one row per hour and component (comparison statistics).
    """
    rows = []
    # Loop over the hours: read ERA5, compute B_L on the tropical band, average both products in boxes, compare
    for hour in hours:
        when = pd.Timestamp(day) + pd.Timedelta(hours=hour)
        t, lat, lon = era5_record(era5_file(ERA5_PL, "128_130_t", when, True), "T", when, ERA5_LEVELS)
        q, _, _ = era5_record(era5_file(ERA5_PL, "128_133_q", when, True), "Q", when, ERA5_LEVELS)
        ps, _, _ = era5_record(era5_file(ERA5_SFC, "128_134_sp", when, False), "SP", when)
        t2, _, _ = era5_record(era5_file(ERA5_SFC, "128_167_2t", when, False), "VAR_2T", when)
        td2, _, _ = era5_record(era5_file(ERA5_SFC, "128_168_2d", when, False), "VAR_2D", when)
        band = np.abs(lat) < 31.0
        mine = lower_tropospheric_buoyancy(t[band], q[band], np.array(ERA5_LEVELS, float) * 100.0, ps[band], t2[band], q_from_dewpoint(td2[band], ps[band]))
        # Tsai's file of the month: hourly records, HEALPix cells with lat / lon
        path = f"{TSAI_DIR}/era5_2layers_BLcomponents_hp8_1H.{when.strftime('%Y%m')}.nc"
        with netCDF4.Dataset(path) as ds:
            rec = int((when - pd.Timestamp(when.strftime("%Y-%m-01"))) / pd.Timedelta(hours=1))
            hlat, hlon = np.asarray(ds["lat"][:], float), np.asarray(ds["lon"][:], float)
            tsai = {c: np.asarray(ds[c][rec, :], float) * K_THETA_E0_OVER_G for c in COMPONENTS}
        # Box means of both products and the statistics
        for c in COMPONENTS:
            stats = compare(box_means(lat[band], lon[band], mine[c], box), box_means(hlat, hlon, tsai[c], box), c)
            rows.append(dict(time=str(when), **stats))
            print(f"{when} {c:9s} boxes {stats['n_boxes']:5d}  this code {stats['mean_a']:7.3f} K  Tsai {stats['mean_b']:7.3f} K  "
                  f"mean diff {stats['mean_diff']:+.3f}  rms {stats['rms_diff']:.3f}  corr {stats['corr']:.4f}", flush=True)
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------------------------------------------------
# Check 2: vertical resolution (SCREAM native levels against pressure levels)
# ----------------------------------------------------------------------------------------------------------------------------------
def to_pressure_levels(t, q, p_mid, levels_pa):
    """Interpolate profiles linearly in pressure from model levels to pressure levels; levels below the lowest model level become NaN.

    Args:
        t, q: (ncol, nlev) on model levels ordered top to bottom (pressure increasing with the index).
        p_mid: (ncol, nlev) pressure of the model levels in Pa.
        levels_pa: target pressures in Pa (1-D).

    Returns:
        (t_p, q_p) of shape (ncol, len(levels_pa)).
    """
    ncol, nlev = p_mid.shape
    rows = np.arange(ncol)[:, None]
    target = np.asarray(levels_pa, float)[None, :]
    # Index of the model level just below (higher pressure than) every target pressure, for all columns and targets at once
    k = (p_mid[:, :, None] < target[:, None, :]).sum(axis=1)
    inside = (k > 0) & (k < nlev)
    k = np.clip(k, 1, nlev - 1)
    p0, p1 = p_mid[rows, k - 1], p_mid[rows, k]
    a = (target - p0) / (p1 - p0)
    t_p = t[rows, k - 1] + a * (t[rows, k] - t[rows, k - 1])
    q_p = q[rows, k - 1] + a * (q[rows, k] - q[rows, k - 1])
    return np.where(inside, t_p, np.nan), np.where(inside, q_p, np.nan)


def check_levels(path):
    """B_L on the native SCREAM levels against B_L on ERA5 and E3SM pressure levels (tropics, every record of the file).

    Args:
        path: a SCREAM-decadal 6-hourly ne30pg2 file (T_mid, qv, ps, T_2m, qv_2m, hyam, hybm).

    Returns:
        DataFrame with one row per record, level set, surface class and component.
    """
    rows = []
    with netCDF4.Dataset(path) as ds:
        lat = np.asarray(ds["lat"][:], float)
        lat = np.degrees(lat) if np.abs(lat).max() <= np.pi / 2 + 1e-6 else lat
        land = np.asarray(ds["landfrac"][0], float) > 0.5
        hyam, hybm = np.asarray(ds["hyam"][:], float), np.asarray(ds["hybm"][:], float)
        trop = np.abs(lat) < 30.0
        # Loop over the records of the file (4 per day)
        for rec in range(ds.dimensions["time"].size):
            t, q = np.asarray(ds["T_mid"][rec], float)[trop], np.asarray(ds["qv"][rec], float)[trop]
            ps, t2, q2 = (np.asarray(ds[v][rec], float)[trop] for v in ("ps", "T_2m", "qv_2m"))
            p_mid = hybrid_pressure(hyam, hybm, ps)
            native = lower_tropospheric_buoyancy(t, q, p_mid, ps, t2, q2)
            # The same profiles on the pressure levels of ERA5 and of E3SM
            for name, levels in (("ERA5 37 levels (1000-500 every 25-50 hPa)", ERA5_LEVELS), ("E3SM 11 levels (every 50 hPa)", E3SM_LEVELS)):
                lp = np.array(levels, float) * 100.0
                tp, qp = to_pressure_levels(t, q, p_mid, lp)
                other = lower_tropospheric_buoyancy(tp, qp, lp, ps, t2, q2)
                for surface, sel in (("ocean", ~land[trop]), ("land", land[trop])):
                    for c in COMPONENTS:
                        a, b = other[c][sel], native[c][sel]
                        ok = np.isfinite(a) & np.isfinite(b)
                        d = a[ok] - b[ok]
                        rows.append(dict(record=rec, levels=name, surface=surface, component=c, n=int(ok.sum()), native_mean=b[ok].mean(),
                                         mean_diff=d.mean(), rms_diff=float(np.sqrt((d ** 2).mean())), native_std=b[ok].std(),
                                         corr=float(np.corrcoef(a[ok], b[ok])[0, 1])))
    df = pd.DataFrame(rows)
    print(df.groupby(["levels", "surface", "component"])[["n", "native_mean", "native_std", "mean_diff", "rms_diff", "corr"]].mean().round(4).to_string())
    return df


def main():
    """Command line: run one of the checks and write its table."""
    parser = argparse.ArgumentParser(description="Validate the lower-tropospheric buoyancy on real data.")
    sub = parser.add_subparsers(dest="check", required=True)
    a = sub.add_parser("era5-tsai", help="ERA5 against Tsai's hackathon fields")
    a.add_argument("--day", default="2019-01-15", help="day YYYY-MM-DD (default 2019-01-15)")
    a.add_argument("--hours", type=int, nargs="+", default=[0, 6, 12, 18], help="UTC hours (default 0 6 12 18)")
    a.add_argument("--box", type=float, default=2.0, help="box size in degrees (default 2.0)")
    a.add_argument("--out", required=True, help="CSV file for the statistics")
    b = sub.add_parser("levels", help="native SCREAM levels against pressure levels")
    b.add_argument("--file", required=True, help="SCREAM-decadal 6-hourly ne30pg2 file")
    b.add_argument("--out", required=True, help="CSV file for the statistics")
    args = parser.parse_args()
    df = check_era5_tsai(args.day, args.hours, args.box) if args.check == "era5-tsai" else check_levels(args.file)
    df.to_csv(args.out, index=False)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
