"""End-to-end tests of the buoyancy variables (``derive: buoyancy``) and of static streams (``landfrac``) in the extraction.

Synthetic input files in the four vertical layouts of the real data, each with a static land mask on a third grid:

* ``hybrid``    SCREAM-decadal: ``T_mid``, ``qv`` (time, ncol, lev) on hybrid levels (``hyam``, ``hybm``), ``ps``, ``T_2m``, ``qv_2m``, 6-hourly;
* ``level_var`` SCREAM Cess2: (time, ncol, lev) on pressure levels ``p_levs`` (Pa), fill values below the ground, 6-hourly;
* ``template``  E3SM: named 2-D level fields ``T1000`` ... ``T500``, ``Q1000`` ..., extrapolated (finite) below the ground, 6-hourly;
* ``era5``      ERA5: one stream per variable (T and Q on pressure levels, SP, 2-m temperature and dewpoint), hourly, inputs named across streams.

Every output row is compared with a brute force that evaluates the analytic fields (rounded to float32 as stored), computes the buoyancy of every
cell with ``mcsenv.buoyancy`` and averages over the haversine circle. Also: an existing variable is bit-identical with and without the new streams,
serial equals parallel, and the configuration errors are caught.

Run from the scream folder:  python -m pytest tests/test_mcs_env_buoyancy_pipeline.py
"""

import copy
import sys
from pathlib import Path

import netCDF4
import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1] / "mcs_environment"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcsenv import extract  # noqa: E402
from mcsenv.buoyancy import lower_tropospheric_buoyancy, q_from_dewpoint, qsat_liquid  # noqa: E402
from mcsenv.config import BUILTIN_DEFAULTS, ConfigError, validate_source  # noqa: E402
from mcsenv.outputs import read_mcs_env  # noqa: E402
from test_mcs_env_pipeline import D0, H, circle_stats, nearest_env, random_grid  # noqa: E402

DIAMETERS = [1500, 3000, 6000]
NDAYS = 3
FILL = np.float32(3.4e33)
HYB_A = np.linspace(0.03, 0.0, 24)                     # hybrid coefficients (top to bottom): p = a * 1e5 + b * ps
HYB_B = np.linspace(0.0, 0.993, 24)
P_LEVS = np.array([20000, 30000, 40000, 50000, 60000, 70000, 75000, 80000, 85000, 90000, 92500, 95000, 97500, 100000], dtype=float)
E3SM_LEVELS = [1000, 950, 900, 850, 800, 750, 700, 650, 600, 550, 500]
ERA5_FILE_LEVELS = [400, 500, 600, 700, 800, 850, 900, 925, 950, 975, 1000]          # ascending, as in ERA5
ERA5_LEVELS = [1000, 975, 950, 925, 900, 850, 800, 700, 600, 500]                    # the levels the config asks for


# ---------------------------------------------------------------------------------------------------------------------------------
# Analytic fields (t = epoch seconds); the profiles take the pressure p (Pa) with a trailing level axis
# ---------------------------------------------------------------------------------------------------------------------------------
def f32(x):
    """Round to float32 (what a file stores) and back to float64."""
    return np.asarray(x, dtype=np.float64).astype(np.float32).astype(np.float64)


def f_ps(lat, lon, t):
    """Surface pressure (Pa): 82-102 kPa, and 55 kPa near the north pole (columns that must be NaN: the BL top above 500 hPa)."""
    ps = 92000.0 + 10000.0 * np.sin(np.radians(3 * lat)) * np.cos(np.radians(lon)) + 30.0 * (t - D0) / 3600.0
    return np.where(lat > 75.0, 55000.0, ps)


def f_t(p, lat, lon, t, ps):
    """Temperature (K) at the pressures p of columns with surface pressure ps (extrapolated below the ground: finite)."""
    z = np.log(ps[..., None] / p)
    return 301.0 - 47.0 * z + 3.0 * np.cos(np.radians(lat))[..., None] + 0.5 * np.sin(np.radians(lon))[..., None] + 0.2 * (t - D0) / 86400.0


def f_q(p, lat, lon, t, ps):
    """Specific humidity (kg/kg): relative humidity falling with height times the saturation value."""
    z = np.log(ps[..., None] / p)
    rh = np.clip(0.85 - 0.7 * z + 0.1 * np.sin(np.radians(lon + lat))[..., None], 0.05, 1.0)
    return rh * qsat_liquid(f_t(p, lat, lon, t, ps), p)


def f_t2(lat, lon, t, ps):
    """2-m air temperature (K)."""
    return f_t(ps[..., None], lat, lon, t, ps)[..., 0] + 0.6


def f_q2(lat, lon, t, ps):
    """2-m specific humidity (kg/kg)."""
    return 0.85 * qsat_liquid(f_t2(lat, lon, t, ps), ps)


def f_td2(lat, lon, t):
    """2-m dewpoint (K) of the ERA5-style files."""
    return 293.0 + 4.0 * np.cos(np.radians(lat)) + 0.3 * np.sin(np.radians(lon))


def f_prw(lat, lon, t):
    """Column water vapour (kg/m2), an ordinary 2-D variable."""
    return 30.0 + 20.0 * np.cos(np.radians(lat)) + (t - D0) / H * 0.1


def mask_values(lat, lon):
    """Land-sea mask in percent of water (100 = ocean), as the IMERG mask."""
    return np.clip(50.0 + 60.0 * np.sin(np.radians(lon)) * np.cos(np.radians(lat)), 0.0, 100.0)


# ---------------------------------------------------------------------------------------------------------------------------------
# File writers
# ---------------------------------------------------------------------------------------------------------------------------------
def write_ncol(path, times, grid, fields2d, fields3d=None, statics=None, nlev=0):
    """One (time, ncol) / (time, ncol, lev) file in the SCREAM layout (noleap, days since 2000-01-01).

    fields2d: name -> fn(lat, lon, t); fields3d: name -> fn(lat, lon, t) returning (ncol, nlev) with NaN as fill; statics: name -> (lev,) array.
    """
    lat, lon, area = grid
    with netCDF4.Dataset(path, "w", format="NETCDF4") as ds:
        ds.createDimension("time", None)
        ds.createDimension("ncol", lat.size)
        if nlev:
            ds.createDimension("lev", nlev)
        tv = ds.createVariable("time", "f8", ("time",))
        tv.units, tv.calendar = "days since 2000-01-01 00:00:00", "noleap"
        for name, values in (("lat", lat), ("lon", lon), ("area", area)):
            ds.createVariable(name, "f4", ("ncol",))[:] = values
        for name, values in (statics or {}).items():
            ds.createVariable(name, "f4", ("lev",))[:] = values
        v2 = {n: ds.createVariable(n, "f4", ("time", "ncol"), fill_value=FILL) for n in fields2d}
        v3 = {n: ds.createVariable(n, "f4", ("time", "ncol", "lev"), fill_value=FILL) for n in (fields3d or {})}
        for i, t in enumerate(times):
            tv[i] = (t - D0) / 86400.0
            for n, fn in fields2d.items():
                v2[n][i, :] = fn(lat, lon, t).astype(np.float32)
            for n, fn in (fields3d or {}).items():
                values = fn(lat, lon, t)
                v3[n][i, :, :] = np.where(np.isfinite(values), values, FILL).astype(np.float32)


def write_latlon(path, times, lat1, lon1, name, fn, levels=None):
    """An ERA5-style file: (time, [level,] latitude, longitude), hours since 1900-01-01, standard calendar; fn(lat2, lon2, t[, p]) -> field."""
    lat2, lon2 = np.meshgrid(lat1, lon1, indexing="ij")
    with netCDF4.Dataset(path, "w", format="NETCDF4") as ds:
        ds.createDimension("time", None)
        dims = ["time"]
        if levels is not None:
            ds.createDimension("level", len(levels))
            ds.createVariable("level", "f8", ("level",))[:] = levels
            dims.append("level")
        ds.createDimension("latitude", lat1.size)
        ds.createDimension("longitude", lon1.size)
        ds.createVariable("latitude", "f8", ("latitude",))[:] = lat1
        ds.createVariable("longitude", "f8", ("longitude",))[:] = lon1
        tv = ds.createVariable("time", "f8", ("time",))
        tv.units, tv.calendar = "hours since 1900-01-01 00:00:00", "standard"
        var = ds.createVariable(name, "f4", tuple(dims + ["latitude", "longitude"]))
        base = int(pd.Timestamp("1900-01-01", tz="UTC").timestamp())
        for i, t in enumerate(times):
            tv[i] = (t - base) / 3600.0
            var[i] = fn(lat2, lon2, t).astype(np.float32)


def write_mask(path, lat1, lon1):
    """The static land mask: landseamask(lat, lon) in percent of water, no time axis."""
    lat2, lon2 = np.meshgrid(lat1, lon1, indexing="ij")
    with netCDF4.Dataset(path, "w", format="NETCDF4") as ds:
        ds.createDimension("lat", lat1.size)
        ds.createDimension("lon", lon1.size)
        ds.createVariable("lat", "f8", ("lat",))[:] = lat1
        ds.createVariable("lon", "f8", ("lon",))[:] = lon1
        ds.createVariable("landseamask", "f4", ("lat", "lon"))[:] = mask_values(lat2, lon2).astype(np.float32)


# ---------------------------------------------------------------------------------------------------------------------------------
# The worlds of the four layouts
# ---------------------------------------------------------------------------------------------------------------------------------
def profiles_hybrid(lat, lon, t):
    """(T, q, p) of the hybrid layout, from the stored (float32) hybrid coefficients and surface pressure."""
    ps = f32(f_ps(lat, lon, t))
    p = f32(HYB_A)[None, :] * 100000.0 + f32(HYB_B)[None, :] * ps[:, None]
    return f32(f_t(p, lat, lon, t, ps)), f32(f_q(p, lat, lon, t, ps)), p, ps


def profiles_levels(lat, lon, t, levels_pa, fill_below):
    """(T, q, p, ps) on fixed pressure levels; below the ground NaN (fill values) or extrapolated values."""
    ps = f32(f_ps(lat, lon, t))
    p = np.broadcast_to(np.asarray(levels_pa, float), (lat.size, len(levels_pa)))
    t3, q3 = f32(f_t(p, lat, lon, t, ps)), f32(f_q(p, lat, lon, t, ps))
    if fill_below:
        t3, q3 = np.where(p > ps[:, None], np.nan, t3), np.where(p > ps[:, None], np.nan, q3)
    return t3, q3, np.asarray(levels_pa, float), ps


def build_world(tmp_path, layout):
    """Write the files of one layout and return (config, brute-force description)."""
    lat_a, lon_a, area_a = random_grid(500, 21)
    grid_a = (lat_a, lon_a, area_a)
    mlat, mlon = np.arange(-87.5, 90.0, 5.0), np.arange(0.0, 360.0, 5.0)
    (tmp_path / "mask").mkdir()
    write_mask(tmp_path / "mask" / "landmask.nc", mlat, mlon)
    mlat2, mlon2 = np.meshgrid(mlat, mlon, indexing="ij")
    mask_grid = (mlat2.ravel(), mlon2.ravel(), np.cos(np.radians(mlat2.ravel())))
    landfrac = 1.0 - f32(mask_values(mlat2, mlon2)).ravel() * 0.01
    cfg = copy.deepcopy(BUILTIN_DEFAULTS)
    cfg.update({"name": f"synth_{layout}", "label": layout, "tracks": "unused", "diameters_km": DIAMETERS, "max_missing_fraction": 0.5, "ps": None})
    static_stream = {"root": str(tmp_path / "mask"), "pattern": "landmask.nc", "reader": "latlon", "grid": "mask01", "static": True,
                     "variables": {"landfrac": {"from": "landseamask", "scale": -0.01, "offset": 1.0, "units": "1"}}}
    components = {"BL_CAPE": "cape", "BL_SUBSAT": "subsat", "BL_TOT": "total"}

    if layout in ("hybrid", "level_var", "template"):
        root = tmp_path / "inst6h"
        root.mkdir()
        stamps = []
        for d in range(NDAYS):
            times = [D0 + d * 86400 + h * H for h in range(0, 24, 6)]
            stamps += times
            fields2d = {"prw": f_prw, "ps": lambda la, lo, t: f_ps(la, lo, t),
                        "T_2m": lambda la, lo, t: f_t2(la, lo, t, f32(f_ps(la, lo, t))), "qv_2m": lambda la, lo, t: f_q2(la, lo, t, f32(f_ps(la, lo, t)))}
            if layout == "hybrid":
                write_ncol(root / f"x6.{d:02d}.nc", times, grid_a, fields2d,
                           {"T_mid": lambda la, lo, t: profiles_hybrid(la, lo, t)[0], "qv": lambda la, lo, t: profiles_hybrid(la, lo, t)[1]},
                           {"hyam": HYB_A, "hybm": HYB_B}, nlev=HYB_A.size)
            elif layout == "level_var":
                write_ncol(root / f"x6.{d:02d}.nc", times, grid_a, fields2d,
                           {"T_mid": lambda la, lo, t: profiles_levels(la, lo, t, P_LEVS, True)[0], "qv": lambda la, lo, t: profiles_levels(la, lo, t, P_LEVS, True)[1]},
                           {"p_levs": P_LEVS}, nlev=P_LEVS.size)
            else:
                for lev in E3SM_LEVELS:
                    fields2d[f"T{lev}"] = (lambda lev_: lambda la, lo, t: profiles_levels(la, lo, t, [lev_ * 100.0], False)[0][:, 0])(lev)
                    fields2d[f"Q{lev}"] = (lambda lev_: lambda la, lo, t: profiles_levels(la, lo, t, [lev_ * 100.0], False)[1][:, 0])(lev)
                write_ncol(root / f"x6.{d:02d}.nc", times, grid_a, fields2d)
        inputs = {"t": "T_mid", "q": "qv", "ps": "ps", "t_2m": "T_2m", "q_2m": "qv_2m"}
        vertical = {"hybrid": {"hyam": "hyam", "hybm": "hybm", "p0": 100000.0}} if layout == "hybrid" else {"level_var": "p_levs", "level_units": "Pa"}
        if layout == "template":
            inputs.update(t="T{level}", q="Q{level}")
            vertical = {"levels_hpa": E3SM_LEVELS}
        variables = {"prw": {"from": "prw", "units": "kg m-2"}}
        variables.update({n: {"derive": "buoyancy", "component": c, "inputs": inputs, "vertical": vertical, "units": "K"} for n, c in components.items()})
        cfg["grids"] = {"gridA": {"stream": "inst6h", "lat": "lat", "lon": "lon", "area": "area"},
                        "mask01": {"stream": "landmask", "lat": "lat", "lon": "lon", "area": "cos_lat"}}
        cfg["streams"] = {"inst6h": {"root": str(root), "pattern": "x6.*.nc", "reader": "ncol", "grid": "gridA", "variables": variables},
                          "landmask": static_stream}

        def fields(t):
            """Expected per-cell fields of the snapshot t (all cells of grid A)."""
            if layout == "hybrid":
                t3, q3, p, ps = profiles_hybrid(lat_a, lon_a, t)
            elif layout == "level_var":
                t3, q3, p, ps = profiles_levels(lat_a, lon_a, t, P_LEVS, True)
            else:
                t3, q3, p, ps = profiles_levels(lat_a, lon_a, t, np.array(E3SM_LEVELS, float) * 100.0, False)
            out = lower_tropospheric_buoyancy(t3, q3, p, ps, f32(f_t2(lat_a, lon_a, t, ps)), f32(f_q2(lat_a, lon_a, t, ps)))
            out["prw"] = f32(f_prw(lat_a, lon_a, t))
            return out
        return cfg, dict(step=6, stamps=np.array(stamps), grid=grid_a, fields=fields, mask_grid=mask_grid, landfrac=landfrac,
                         variables=["prw"] + list(components))

    # ERA5: one stream per variable on a 10-degree grid, hourly, the buoyancy defined in the T stream with inputs of the other streams
    lat1, lon1 = np.arange(-90.0, 91.0, 10.0), np.arange(0.0, 360.0, 10.0)
    lat2, lon2 = np.meshgrid(lat1, lon1, indexing="ij")
    names = {"era5_t": "T", "era5_q": "Q", "era5_sp": "SP", "era5_2t": "VAR_2T", "era5_2d": "VAR_2D"}
    stamps = []
    for sname in names:
        (tmp_path / sname).mkdir()
    for d in range(NDAYS):
        times = [D0 + d * 86400 + h * H for h in range(24)]
        stamps += times
        lv = np.array(ERA5_FILE_LEVELS, float) * 100.0
        ps_of = lambda la, lo, t: f32(f_ps(la.ravel(), lo.ravel(), t))  # noqa: E731
        prof = lambda la, lo, t, k: np.moveaxis(profiles_levels(la.ravel(), lo.ravel(), t, lv, False)[k].reshape(la.shape + (lv.size,)), -1, 0)  # noqa: E731
        write_latlon(tmp_path / "era5_t" / f"t.{d:02d}.nc", times, lat1, lon1, "T", lambda la, lo, t: prof(la, lo, t, 0), ERA5_FILE_LEVELS)
        write_latlon(tmp_path / "era5_q" / f"q.{d:02d}.nc", times, lat1, lon1, "Q", lambda la, lo, t: prof(la, lo, t, 1), ERA5_FILE_LEVELS)
        write_latlon(tmp_path / "era5_sp" / f"sp.{d:02d}.nc", times, lat1, lon1, "SP", lambda la, lo, t: f_ps(la, lo, t))
        write_latlon(tmp_path / "era5_2t" / f"2t.{d:02d}.nc", times, lat1, lon1, "VAR_2T", lambda la, lo, t: f_t2(la.ravel(), lo.ravel(), t, ps_of(la, lo, t)).reshape(la.shape))
        write_latlon(tmp_path / "era5_2d" / f"2d.{d:02d}.nc", times, lat1, lon1, "VAR_2D", lambda la, lo, t: f_td2(la, lo, t))
    inputs = {"t": "T", "q": "era5_q.Q", "ps": "era5_sp.SP", "t_2m": "era5_2t.VAR_2T", "td_2m": "era5_2d.VAR_2D"}
    stream = lambda s, pat, reader, variables: {"root": str(tmp_path / s), "pattern": pat, "reader": reader, "grid": "era5", "variables": variables}  # noqa: E731
    cfg["grids"] = {"era5": {"stream": "era5_q", "lat": "latitude", "lon": "longitude", "area": "cos_lat"},
                    "mask01": {"stream": "landmask", "lat": "lat", "lon": "lon", "area": "cos_lat"}}
    cfg["ps"] = {"stream": "era5_sp", "var": "SP"}
    cfg["streams"] = {
        "era5_q": dict(stream("era5_q", "q.*.nc", "latlon_level", {"q850": {"from": "Q", "level_hpa": 850, "units": "kg kg-1"}}), level_dim="level"),
        "era5_t": dict(stream("era5_t", "t.*.nc", "latlon_level", {n: {"derive": "buoyancy", "component": c, "inputs": inputs,
                                                                       "vertical": {"level_var": "level", "level_units": "hPa", "levels_hpa": ERA5_LEVELS},
                                                                       "units": "K"} for n, c in components.items()}), level_dim="level"),
        "era5_sp": stream("era5_sp", "sp.*.nc", "latlon", {}),
        "era5_2t": stream("era5_2t", "2t.*.nc", "latlon", {}),
        "era5_2d": stream("era5_2d", "2d.*.nc", "latlon", {}),
        "landmask": static_stream,
    }
    glat, glon = lat2.ravel(), lon2.ravel()

    def fields(t):
        """Expected per-cell fields of the snapshot t (all cells of the ERA5 grid); the 2-m humidity from the dewpoint."""
        t3, q3, p, ps = profiles_levels(glat, glon, t, np.array(ERA5_LEVELS, float) * 100.0, False)
        out = lower_tropospheric_buoyancy(t3, q3, p, ps, f32(f_t2(glat, glon, t, ps)), q_from_dewpoint(f32(f_td2(glat, glon, t)), ps))
        q850 = f32(f_q(np.array([85000.0]), glat, glon, t, ps))[:, 0]
        out["q850"] = np.where(ps >= 85000.0, q850, np.nan)
        return out
    return cfg, dict(step=1, stamps=np.array(stamps), grid=(glat, glon, np.cos(np.radians(glat))), fields=fields, mask_grid=mask_grid,
                     landfrac=landfrac, variables=["q850"] + list(components))


def make_tracks():
    """Three hourly tracks on day 1 (the 24-h pre-start window starts on day 0)."""
    rows = []
    for local, (start_h, hours, lat0, lon0) in enumerate([(26, 9, -20.0, 30.0), (31, 7, 10.0, 200.0), (40, 6, 70.0, 300.0)], start=1):
        rows += [dict(period="2000", local_track=local, t=D0 + (start_h + h) * H, lat=lat0 + 1.5 * h, lon=lon0 + 3.0 * h) for h in range(hours)]
    return pd.DataFrame(rows)


def brute_force(desc, tracks):
    """Expected rows: (local_track, offset_h, diameter) -> {variable: (mean, validfrac, n_cells)} plus landfrac."""
    out = {}
    step = desc["step"] * H
    cache = {}
    for local, tr in tracks.groupby("local_track"):
        t, lat, lon = tr["t"].to_numpy(), tr["lat"].to_numpy(), tr["lon"].to_numpy()
        t0, tn = t[0], t[-1]
        for k in range(-24 * H // step, (tn - t0) // step + 1):
            s = t0 + k * step
            m = int(np.argmin(np.abs(t - min(max(s, t0), tn))))
            env = nearest_env(desc["stamps"], s, step)
            if env not in cache:
                cache[env] = desc["fields"](env)
            for d in DIAMETERS:
                row = {v: circle_stats(desc["grid"], cache[env][v], lat[m], lon[m], d) for v in desc["variables"]}
                row["landfrac"] = circle_stats(desc["mask_grid"], desc["landfrac"], lat[m], lon[m], d)
                out[(int(local), float(k * desc["step"]), float(d))] = row
    return out


def run(cfg, tmp_path, nproc=1):
    """Run the extraction and return the output DataFrame."""
    validate_source(cfg)
    files = extract.run_source(cfg, [2000], str(tmp_path / "out"), nproc=nproc, tracks=make_tracks())
    return read_mcs_env(files[0])


# ---------------------------------------------------------------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("layout", ["hybrid", "level_var", "template", "era5"])
def test_rows_equal_the_brute_force(layout, tmp_path):
    """Every row: buoyancy components, the ordinary variable and the static land fraction against the brute force."""
    cfg, desc = build_world(tmp_path, layout)
    df = run(cfg, tmp_path)
    expected = brute_force(desc, make_tracks())
    assert len(df) == len(expected)
    n_finite = {v: 0 for v in desc["variables"]}
    for rec in df.itertuples(index=False):
        row = expected[(int(rec.local_track), float(rec.time_offset_hours), float(rec.diameter_km))]
        for v in desc["variables"] + ["landfrac"]:
            mean, frac, _n = row[v]
            got = getattr(rec, v)
            if np.isnan(mean):
                assert np.isnan(got), (layout, v, rec)
            else:
                assert got == pytest.approx(mean, rel=1e-5, abs=1e-5), (layout, v, rec)
                n_finite[v] = n_finite.get(v, 0) + 1
            assert getattr(rec, f"{v}_validfrac") == pytest.approx(frac, rel=1e-5, abs=1e-6), (layout, v, "validfrac")
        assert rec.n_cells_mask01 == row["landfrac"][2]
    # The tests mean something: many finite values, and the largest circles of the polar track contain NaN buoyancy cells (surface pressure
    # 550 hPa north of 75N), so their valid fraction is below one, while the land fraction is complete
    assert all(n > 20 for n in n_finite.values()), n_finite
    polar = df[(df.local_track == 3) & (df.diameter_km == DIAMETERS[-1])]
    assert (polar["BL_CAPE_validfrac"] < 0.999).all() and (polar["landfrac_validfrac"] == 1.0).all()
    assert (df.loc[df.local_track == 1, "BL_CAPE_validfrac"] == 1.0).all()
    # Static group: no snapshot-shift column, its grid gets its own cell count, metadata records the static file
    assert not [c for c in df.columns if c.startswith("env_dt_hours_landmask")]
    assert any(g.get("static") for g in df.attrs["mcs_env"]["groups"])
    assert df.attrs["units"]["BL_SUBSAT"] == "K"


def test_existing_variables_are_bit_identical_without_the_new_streams(tmp_path):
    """Adding buoyancy and the static mask changes no existing column (rows, centres, snapshot shifts, prw)."""
    cfg, _desc = build_world(tmp_path, "hybrid")
    new = run(cfg, tmp_path / "new")
    old_cfg = copy.deepcopy(cfg)
    old_cfg["streams"] = {"inst6h": dict(cfg["streams"]["inst6h"], variables={"prw": cfg["streams"]["inst6h"]["variables"]["prw"]})}
    old_cfg["grids"] = {"gridA": cfg["grids"]["gridA"]}
    old = run(old_cfg, tmp_path / "old")
    for column in old.columns:
        assert old[column].equals(new[column]), column


def test_parallel_equals_serial(tmp_path):
    """Two workers give the same bytes as one (ERA5 layout: cross-stream inputs and the static group)."""
    cfg, _desc = build_world(tmp_path, "era5")
    serial = run(cfg, tmp_path / "s", nproc=1)
    parallel = run(cfg, tmp_path / "p", nproc=2)
    pd.testing.assert_frame_equal(serial, parallel)


def test_configuration_errors(tmp_path):
    """Wrong buoyancy and static specs are refused with a message that names the problem."""
    cfg, _desc = build_world(tmp_path, "era5")

    def broken(edit):
        """A copy of the configuration with one edit applied to the BL_CAPE spec."""
        c = copy.deepcopy(cfg)
        edit(c, c["streams"]["era5_t"]["variables"]["BL_CAPE"])
        return c

    cases = [
        (lambda c, s: s.update(component="dry"), "component"),
        (lambda c, s: s["inputs"].update(q_2m="era5_q.Q"), "exactly one of q_2m, td_2m"),
        (lambda c, s: s["inputs"].update(ps="nowhere.SP"), "does not exist"),
        (lambda c, s: s["vertical"].pop("levels_hpa"), "levels_hpa"),
        (lambda c, s: s.update(scale=2.0), "not allowed"),
        (lambda c, s: c["streams"]["landmask"]["variables"]["landfrac"].update(level_hpa=850), "static stream"),
    ]
    for edit, text in cases:
        with pytest.raises(ConfigError, match=text):
            validate_source(broken(edit))
    # An input stream on another grid cannot be used (checked when the groups are built)
    c = copy.deepcopy(cfg)
    c["streams"]["era5_t"]["variables"]["BL_CAPE"]["inputs"]["ps"] = "landmask.landseamask"
    with pytest.raises(ConfigError, match="not in the group"):
        run(c, tmp_path / "bad")
