#!/usr/bin/env python
"""How much does the period of the ERA5 reference climatology matter for the model biases?

The ERA5 monthly climatology is the reference of every bias map (``plot_global_env_climo_scream_e3sm_obs.ipynb``). The models cover different periods
(3-km CTL and both 13-km runs 1995-2005, 3-km TUNE 2019-08 .. 2021-02, 25-km 2009-2011, 100-km 2009-2020), the observations of the MCS tracking 2010-2020.
For every model this script compares the ERA5 climatology of the model's own period with the common reference 2010-2020:

* ``D = ERA5(model period) - ERA5(2010-2020)`` per variable and season: area-weighted mean and rms over 60S-60N (the map domain) and 30S-30N;
* the model bias against both references, ``B_own = model - ERA5(own period)`` and ``B_ref = model - ERA5(2010-2020)``: rms and mean, and the pattern
  correlation of the two bias maps;
* ``ratio = rms(D) / rms(B_own)``: the share of the bias pattern that changes when the reference period changes. The rule of the analysis: if the ratio is
  at most ``--max-ratio`` (0.2) for every model, variable and season of the map domain, ERA5 2010-2020 is used as the reference for all models;
* the same for the tropical-mean humidity profiles ``hus`` and ``hur`` (30S-30N, 1000-100 hPa): the largest difference over the levels;
* ERA5 2007-2017 (the previous reference) against 2010-2020;
* the annual tropical-mean relative humidity at 150 hPa of every ERA5 year (1995 ..), to see a step at 2000 or 2007 (ERA5 has a known upper-
  tropospheric temperature problem in 2000-2006 that ERA5.1 corrects).

Outputs: ``era5_climo_period_comparison.csv`` (one row per model / variable / season / domain), ``era5_climo_period_profiles.csv``,
``era5_hur150_annual.csv`` and the figure ``era5_climo_period_zonal.png`` (zonal means of D and of the bias, annual) in ``--out-dir``.

Example (from scream/mcs_environment/monthly):  python compare_era5_climo_periods.py --out-dir /pscratch/sd/f/feng045/mcs_env/monthly/ERA5/_reports
"""

import argparse
import glob
import os
import sys

import numpy as np
import pandas as pd
import xarray as xr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ----------------------------------------------------------------------------------------------------------------------------------
# What is compared
# ----------------------------------------------------------------------------------------------------------------------------------
DATA_ROOT = "/pscratch/sd/f/feng045/mcs_env/monthly"
REFERENCE = "201001_202012"                                   # the common ERA5 reference period
PREVIOUS = "200701_201712"                                    # the reference used until 2026-12-02
# Model -> period of its climatology (YYYYMM_YYYYMM, the file name of its climatology and of the ERA5 one of the same period)
MODELS = {"3km_CTL": "199501_200512", "3km_TUNE": "201908_202102", "13km_CTL": "199501_200512", "13km_TUNE": "199501_200512",
          "25km": "200901_201112", "100km": "200901_202012"}
VARIABLES = ["prw", "hus850", "hur500", "wap500", "huss", "hus_sfc850", "hus_850_700", "hus_700_500"]
# Specific humidity is compared in g/kg (factor and unit of every variable in the tables)
SCALE = {"hus850": 1000.0, "huss": 1000.0, "hus_sfc850": 1000.0, "hus_850_700": 1000.0, "hus_700_500": 1000.0, "hus": 1000.0}
UNITS = {"prw": "kg m-2", "hur500": "%", "hur": "%", "wap500": "Pa s-1"}
SEASON_MONTHS = {"ANN": list(range(1, 13)), "DJF": [12, 1, 2], "MAM": [3, 4, 5], "JJA": [6, 7, 8], "SON": [9, 10, 11]}
DOMAINS = {"60S-60N": 60.0, "30S-30N": 30.0}


def climo_path(dataset, period, root=DATA_ROOT):
    """Path of the 1 degree monthly climatology of a dataset and period (YYYYMM_YYYYMM)."""
    return f"{root}/{dataset}/climo/env_{dataset}_1deg_monthly_climo_{period}.nc"


def season_mean(da, season):
    """Mean over the calendar months of a season of a 12-month climatology, every month with the same weight (as the map notebook)."""
    months = da["month"].values if "month" in da.coords else da["time.month"].values
    return da.isel(time=np.isin(months, SEASON_MONTHS[season])).mean("time")


def weighted_stats(field, lat_max):
    """Area-weighted (cos latitude) mean and rms of a 2-D field between -lat_max and lat_max, over its finite cells."""
    f = field.where(np.abs(field["lat"]) <= lat_max)
    w = np.cos(np.radians(f["lat"])) * xr.ones_like(f)
    w = w.where(np.isfinite(f))
    total = float(w.sum())
    if total == 0:
        return np.nan, np.nan
    mean = float((f * w).sum() / total)
    rms = float(np.sqrt(((f ** 2) * w).sum() / total))
    return mean, rms


def pattern_corr(a, b, lat_max):
    """Area-weighted pattern correlation (centred) of two 2-D fields between -lat_max and lat_max."""
    sel = (np.abs(a["lat"]) <= lat_max) & np.isfinite(a) & np.isfinite(b)
    w = (np.cos(np.radians(a["lat"])) * xr.ones_like(a)).where(sel)
    total = float(w.sum())
    am, bm = float((a * w).sum() / total), float((b * w).sum() / total)
    cov = float(((a - am) * (b - bm) * w).sum() / total)
    return cov / np.sqrt(float((((a - am) ** 2) * w).sum() / total) * float((((b - bm) ** 2) * w).sum() / total))


def compare_maps(root):
    """The table of the 2-D variables: one row per comparison (model or 'ERA5 2007-2017'), variable, season and domain."""
    reference = xr.open_dataset(climo_path("ERA5", REFERENCE, root))
    rows = []
    comparisons = [("ERA5 2007-2017", None, PREVIOUS)] + [(model, model, period) for model, period in MODELS.items()]
    # Loop over the comparisons (each model with the ERA5 climatology of its own period, and the previous ERA5 reference)
    for name, model, period in comparisons:
        own = xr.open_dataset(climo_path("ERA5", period, root))
        sim = xr.open_dataset(climo_path(model, period, root)) if model else None
        for var in VARIABLES:
            if var not in own or (sim is not None and var not in sim):
                continue
            for season in SEASON_MONTHS:
                scale = SCALE.get(var, 1.0)
                e_ref, e_own = scale * season_mean(reference[var], season), scale * season_mean(own[var], season)
                diff = e_own - e_ref
                for domain, lat_max in DOMAINS.items():
                    d_mean, d_rms = weighted_stats(diff, lat_max)
                    row = dict(comparison=name, period=period, variable=var, units=UNITS.get(var, "g kg-1"), season=season, domain=domain, d_mean=d_mean, d_rms=d_rms)
                    if sim is not None:
                        m = scale * season_mean(sim[var], season)
                        b_own, b_ref = m - e_own, m - e_ref
                        row["bias_mean_own"], row["bias_rms_own"] = weighted_stats(b_own, lat_max)
                        row["bias_mean_ref"], row["bias_rms_ref"] = weighted_stats(b_ref, lat_max)
                        row["bias_pattern_corr"] = pattern_corr(b_own, b_ref, lat_max)
                        row["ratio"] = d_rms / row["bias_rms_own"]
                    rows.append(row)
    return pd.DataFrame(rows)


def compare_profiles(root):
    """Tropical-mean (30S-30N) hus and hur profiles: the largest difference ERA5(own) - ERA5(2010-2020) over the levels against the model bias."""
    reference = xr.open_dataset(climo_path("ERA5", REFERENCE, root))
    rows = []

    def tropical_profile(da):
        """Area-weighted 30S-30N mean of every level (valid cells only)."""
        t = da.where(np.abs(da["lat"]) <= 30.0)
        w = (np.cos(np.radians(t["lat"])) * xr.ones_like(t)).where(np.isfinite(t))
        return (t * w).sum(("lat", "lon")) / w.sum(("lat", "lon"))

    # Loop over the models and the two profile variables
    for model, period in MODELS.items():
        own = xr.open_dataset(climo_path("ERA5", period, root))
        sim = xr.open_dataset(climo_path(model, period, root))
        for var in ("hus", "hur"):
            if var not in sim:
                continue
            for season in ("ANN", "DJF", "JJA"):
                p_ref = tropical_profile(season_mean(reference[var], season))
                p_own = tropical_profile(season_mean(own[var], season))
                p_sim = tropical_profile(season_mean(sim[var], season))
                diff, bias = SCALE.get(var, 1.0) * (p_own - p_ref).values, SCALE.get(var, 1.0) * (p_sim - p_own).values
                k = int(np.nanargmax(np.abs(diff)))
                rows.append(dict(model=model, variable=var, units=UNITS.get(var, "g kg-1"), season=season, max_abs_d=float(np.abs(diff[k])), level_of_max_d_hpa=float(p_ref["plev"][k]) / 100.0,
                                 max_abs_bias=float(np.nanmax(np.abs(bias))), ratio=float(np.nanmax(np.abs(diff)) / np.nanmax(np.abs(bias)))))
    return pd.DataFrame(rows)


def hur150_series(root):
    """Annual tropical-mean (30S-30N) relative humidity at 150 hPa of every ERA5 year with 12 monthly 1-degree files."""
    rows = []
    files = sorted(glob.glob(f"{root}/ERA5/latlon_1deg/env_ERA5_1deg_??????.nc"))
    years = sorted({os.path.basename(f)[-9:-5] for f in files})
    # Loop over the years: mean of the monthly tropical means
    for year in years:
        monthly = [f for f in files if os.path.basename(f)[-9:-5] == year]
        if len(monthly) != 12:
            continue
        values = []
        for f in monthly:
            with xr.open_dataset(f) as ds:
                h = ds["hur"].sel(plev=15000.0).squeeze()
                h = h.where(np.abs(h["lat"]) <= 30.0)
                w = (np.cos(np.radians(h["lat"])) * xr.ones_like(h)).where(np.isfinite(h))
                values.append(float((h * w).sum() / w.sum()))
        rows.append(dict(year=int(year), hur150_tropics=float(np.mean(values))))
    return pd.DataFrame(rows)


def zonal_figure(root, path):
    """Annual zonal means (60S-60N) of ERA5(own period) - ERA5(2010-2020) (dashed) and of the bias against 2010-2020 (solid), four variables."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colors = {"3km_CTL": "tomato", "3km_TUNE": "firebrick", "13km_CTL": "deepskyblue", "13km_TUNE": "royalblue", "25km": "forestgreen", "100km": "limegreen"}
    reference = xr.open_dataset(climo_path("ERA5", REFERENCE, root))
    fig, axes = plt.subplots(1, 4, figsize=(17, 4.2))
    # One panel per variable: one solid (bias) and one dashed (period difference) line per model
    for ax, var, scale, unit in zip(axes, ["prw", "hus850", "hur500", "wap500"], [1, 1000, 1, 1], ["kg m$^{-2}$", "g kg$^{-1}$", "%", "Pa s$^{-1}$"]):
        e_ref = season_mean(reference[var], "ANN")
        for model, period in MODELS.items():
            own = season_mean(xr.open_dataset(climo_path("ERA5", period, root))[var], "ANN")
            sim = season_mean(xr.open_dataset(climo_path(model, period, root))[var], "ANN")
            band = slice(-60, 60)
            ax.plot(((sim - e_ref) * scale).sel(lat=band).mean("lon").lat, ((sim - e_ref) * scale).sel(lat=band).mean("lon"), color=colors[model], lw=1.4, label=f"{model}: model - ERA5 2010-2020")
            ax.plot(((own - e_ref) * scale).sel(lat=band).mean("lon").lat, ((own - e_ref) * scale).sel(lat=band).mean("lon"), color=colors[model], lw=1.4, ls="--",
                    label=f"{model}: ERA5 {period[:4]}-{period[7:11]} - ERA5 2010-2020")
        ax.axhline(0, color="0.5", lw=0.8)
        ax.set_title(var, loc="left")
        ax.set_xlabel("Latitude")
        ax.set_ylabel(unit)
        ax.grid(True, color="0.85", lw=0.5)
    axes[0].legend(fontsize=6.5, ncol=1, frameon=False, loc="lower left")
    fig.suptitle("Annual zonal means: model bias against ERA5 2010-2020 (solid) and ERA5 of the model period minus ERA5 2010-2020 (dashed)", fontsize=11)
    fig.tight_layout()
    fig.savefig(path, dpi=150)


def main():
    """Command line: write the tables and the figure, print the summary and the decision of the rule."""
    ap = argparse.ArgumentParser(description="ERA5 climatology of every model period against the common reference 2010-2020.")
    ap.add_argument("--root", default=DATA_ROOT, help=f"data root of the monthly product (default {DATA_ROOT})")
    ap.add_argument("--out-dir", required=True, help="folder of the tables and the figure")
    ap.add_argument("--max-ratio", type=float, default=0.2, help="largest rms(D) / rms(bias) that counts as small (default 0.2)")
    args = ap.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    maps = compare_maps(args.root)
    maps.to_csv(os.path.join(args.out_dir, "era5_climo_period_comparison.csv"), index=False)
    profiles = compare_profiles(args.root)
    profiles.to_csv(os.path.join(args.out_dir, "era5_climo_period_profiles.csv"), index=False)
    hur = hur150_series(args.root)
    hur.to_csv(os.path.join(args.out_dir, "era5_hur150_annual.csv"), index=False)
    zonal_figure(args.root, os.path.join(args.out_dir, "era5_climo_period_zonal.png"))
    # Summary: the largest ratio per model and variable over the seasons (map domain), and the decision
    pd.set_option("display.width", 250)
    models = maps[maps["comparison"] != "ERA5 2007-2017"]
    dom = models[models["domain"] == "60S-60N"]
    print("rms(ERA5 own period - ERA5 2010-2020) / rms(model - ERA5 own period), 60S-60N, largest over the seasons:")
    print(dom.pivot_table(index="variable", columns="comparison", values="ratio", aggfunc="max").round(3).to_string())
    print("\nERA5 2007-2017 - ERA5 2010-2020, ANN: area mean and rms")
    print(maps[(maps["comparison"] == "ERA5 2007-2017") & (maps["season"] == "ANN")][["variable", "domain", "d_mean", "d_rms"]].round(4).to_string(index=False))
    print("\nTropical-mean profiles: largest |difference| over the levels against the largest |bias|")
    print(profiles.round(4).to_string(index=False))
    print("\nERA5 annual tropical-mean RH at 150 hPa:")
    print(hur.round(2).to_string(index=False))
    failing = dom[dom["ratio"] > args.max_ratio]
    print(f"\nDECISION: {'the reference period matters little (all ratios <= ' + str(args.max_ratio) + '): use ERA5 2010-2020 for all models' if failing.empty else str(len(failing)) + ' model / variable / season cases above ' + str(args.max_ratio) + ' (listed in the CSV): look before switching'}")
    if not failing.empty:
        print(failing[["comparison", "variable", "season", "d_rms", "bias_rms_own", "ratio"]].sort_values("ratio", ascending=False).round(3).head(30).to_string(index=False))


if __name__ == "__main__":
    main()
