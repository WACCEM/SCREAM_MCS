"""Tests of ``regrid/mcs_global/gsmap`` (combined MergIR Tb + GSMaP files) on small synthetic inputs.

* the GSMaP rows that are copied are the Tb cell centres, the fill value and other negative values become NaN;
* the output keeps Tb, the coordinates and the times bit for bit, and holds the GSMaP rain at both times;
* an all-zero hour is written as missing and flagged (or copied when mask_all_zero is false);
* wrong grid, wrong time stamp, no or two GSMaP files and wrong Tb times give a failed hour, the other hours are made;
* restart (existing files skipped, no leftovers), check-outputs, verify (also catches a changed value) and the job generator;
* the process pool gives the same files as the serial run.

Run from the scream folder:  python -m pytest tests/test_regrid_gsmap.py
"""

import datetime as dt
import sys
from pathlib import Path

import netCDF4
import numpy as np
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1] / "regrid" / "mcs_global" / "gsmap"
sys.path.insert(0, str(ROOT))

import combine_ir_gsmap as C  # noqa: E402
import gen_combine_jobs as G  # noqa: E402

# Toy grids: GSMaP covers 90S-90N at 1 degree, Tb 60S-60N; both with the same cell centres (and a float32 rounding in GSMaP)
GS_LAT = np.arange(-89.5, 90.0, 1.0)
LON = np.arange(-179.5, 180.0, 1.0)
TB_LAT = np.arange(-59.5, 60.0, 1.0)
T0 = dt.datetime(2010, 1, 1)
FILL = np.float32(-9999.9)


def write_tb(root, t, minute_offset=0):
    """A Tb + IMERG file of the hour t (random Tb with a few NaN); returns the Tb array."""
    folder = Path(root) / f"{t:%Y}"
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(int(t.timestamp()) % 100000)
    tb = rng.uniform(180, 320, (2, TB_LAT.size, LON.size)).astype("f4")
    tb[:, 0, :5] = np.nan
    days = (t - dt.datetime(1970, 1, 1)).total_seconds() / 86400.0
    with netCDF4.Dataset(folder / f"merg_{t:%Y%m%d%H}_10km-pixel.nc", "w") as ds:
        ds.createDimension("time", None)
        ds.createDimension("lat", TB_LAT.size)
        ds.createDimension("lon", LON.size)
        v = ds.createVariable("time", "f8", ("time",))
        v.units = "days since 1970-01-01 00:00:00"
        v[:] = [days + minute_offset / 1440.0, days + (30 + minute_offset) / 1440.0]
        v = ds.createVariable("lat", "f8", ("lat",))
        v.units = "degrees_north"
        v[:] = TB_LAT
        v = ds.createVariable("lon", "f8", ("lon",))
        v.units = "degrees_east"
        v[:] = LON
        for name in ("Tb", "precipitation"):
            v = ds.createVariable(name, "f4", ("time", "lat", "lon"), zlib=True, complevel=4, shuffle=True, chunksizes=(1, 60, 180),
                                  fill_value=np.float32(np.nan))
            v.units = "K" if name == "Tb" else "mm/hr"
            v[:] = tb if name == "Tb" else tb * 0 + 99.0
    return tb


def write_gsmap(root, t, field=None, suffix=0, time_in_file=None, lat=GS_LAT):
    """A GSMaP file of the hour t; returns the full-globe field (fill values included)."""
    folder = Path(root) / f"{t:%Y}"
    folder.mkdir(parents=True, exist_ok=True)
    if field is None:
        rng = np.random.default_rng(7 + int(t.timestamp()) % 100000)
        field = np.where(rng.random((lat.size, LON.size)) < 0.2, rng.gamma(1.0, 3.0, (lat.size, LON.size)), 0.0).astype("f4")
        field[:20, :] = FILL                     # outside 60S-60N
        field[40, 10:30] = FILL                  # missing inside 60S-60N
        field[50, 3] = -5.0                      # a negative value that is not the fill value
        field[60, 7] = -3e-4                     # numerical noise just below zero
        field[61, 8] = -0.069
    tf = time_in_file or t
    with netCDF4.Dataset(folder / f"gsmap_mvk.{t:%Y%m%d}.{t:%H}00.v8.0000.{suffix}.nc", "w") as ds:
        ds.createDimension("Time", 1)
        ds.createDimension("Latitude", lat.size)
        ds.createDimension("Longitude", LON.size)
        v = ds.createVariable("Time", "i4", ("Time",))
        v.units = f"1hour since {tf:%Y-%m-%d %H}:00:0.0"
        v[:] = [0]
        v = ds.createVariable("Latitude", "f4", ("Latitude",))
        v[:] = lat + 2e-6
        v = ds.createVariable("Longitude", "f4", ("Longitude",))
        v[:] = LON - 3e-6
        for name, factor in (("hourlyPrecipRate", 1.0), ("hourlyPrecipRateGC", 2.0)):
            v = ds.createVariable(name, "f4", ("Time", "Latitude", "Longitude"), fill_value=FILL)
            v.set_auto_maskandscale(False)
            v[:] = np.where(field == FILL, FILL, field * factor)[None].astype("f4")
    return field


@pytest.fixture
def setup(tmp_path):
    """Three hours of inputs and a configuration file; returns (config dict, config path, fields by hour)."""
    cfg = yaml.safe_load((ROOT / "config" / "gsmap_v8.yaml").read_text())
    cfg["tb"]["root"] = str(tmp_path / "tb")
    cfg["gsmap"]["root"] = str(tmp_path / "gsmap")
    cfg["output"]["root"] = str(tmp_path / "out")
    cfg["period"] = {"start": dt.date(2010, 1, 1), "end": dt.date(2010, 1, 1)}
    fields = {}
    for h in range(3):
        t = T0 + dt.timedelta(hours=h)
        fields[t] = (write_tb(cfg["tb"]["root"], t), write_gsmap(cfg["gsmap"]["root"], t, suffix=h % 2))
    path = tmp_path / "cfg.yaml"
    path.write_text(yaml.safe_dump(cfg))
    return C.load_config(path), path, fields


def expected_precip(field):
    """The rows 60S-60N of a GSMaP field: noise down to -0.1 mm/h is 0, the fill value and other negative values are NaN."""
    sub = field[30:150, :].copy()
    sub[(sub < 0) & (sub >= -0.1)] = 0.0
    sub[sub < 0] = np.nan
    return sub


def test_output_is_bit_identical(setup):
    cfg, _, fields = setup
    rows = C.run_hours(cfg, sorted(fields), workers=1)
    assert [r["status"] for r in rows] == ["written"] * 3
    for t, (tb, field) in fields.items():
        with netCDF4.Dataset(C.out_path(cfg, t)) as ds, netCDF4.Dataset(C.tb_path(cfg, t)) as src:
            ds.set_auto_maskandscale(False)
            src.set_auto_maskandscale(False)
            assert np.array_equal(ds["Tb"][:], tb, equal_nan=True)
            for c in ("lat", "lon", "time"):
                assert np.array_equal(ds[c][:], src[c][:])
            p = ds["precipitation"][:]
            assert p.shape == (2, TB_LAT.size, LON.size)
            assert np.array_equal(p[0], expected_precip(field), equal_nan=True)
            assert np.array_equal(p[1], p[0], equal_nan=True)
            assert ds["Tb"].chunking() == [1, 60, 180] and ds["precipitation"].filters()["zlib"]
            assert ds.data_flags == "negative_values_masked"
            assert ds.precipitation_source_variable == "hourlyPrecipRate"
            assert ds.tiny_negative_values_set_to_zero == 2
            assert np.nanmin(p) == 0.0
    # per hour: one invalid negative value masked, two tiny ones set to zero
    assert [(r["negative_masked"], r["negative_zeroed"]) for r in rows] == [(1, 2)] * 3
    assert all(float(r["min_negative"]) == -5.0 for r in rows)
    assert C.verify_hour(cfg, sorted(fields)[0]) == []


def test_row_slice_rejects_other_grid():
    with pytest.raises(ValueError, match="grids differ"):
        C.row_slice(GS_LAT + 0.05, TB_LAT, 1e-4, "latitude")
    assert C.row_slice(GS_LAT + 5e-5, TB_LAT, 1e-4, "latitude") == slice(30, 150)


@pytest.mark.parametrize("mask", [True, False])
def test_all_zero_hour(setup, mask):
    cfg, _, fields = setup
    t = T0
    zero = np.zeros((GS_LAT.size, LON.size), dtype="f4")
    write_gsmap(cfg["gsmap"]["root"], t, field=zero, suffix=0)
    cfg["mask_all_zero"] = mask
    row = C.combine_hour(cfg, t)
    assert row["status"] == "written"
    assert row["flags"] == ("all_zero_masked" if mask else "all_zero")
    with netCDF4.Dataset(C.out_path(cfg, t)) as ds:
        ds.set_auto_maskandscale(False)
        p = ds["precipitation"][:]
        assert np.isnan(p).all() if mask else np.all(p == 0)
    assert C.verify_hour(cfg, t) == []


@pytest.mark.parametrize("case, message", [("grid", "grids differ"), ("time", "expected"), ("none", "no GSMaP file"),
                                           ("two", "GSMaP files match"), ("tbtime", "are not")])
def test_bad_inputs_fail_one_hour_only(setup, case, message):
    cfg, _, fields = setup
    bad = T0 + dt.timedelta(hours=1)
    gfile = Path(C.gsmap_path(cfg, bad))
    if case == "grid":
        gfile.unlink()
        write_gsmap(cfg["gsmap"]["root"], bad, suffix=1, lat=GS_LAT + 0.5)
    elif case == "time":
        gfile.unlink()
        write_gsmap(cfg["gsmap"]["root"], bad, suffix=1, time_in_file=bad + dt.timedelta(hours=1))
    elif case == "none":
        gfile.unlink()
    elif case == "two":
        write_gsmap(cfg["gsmap"]["root"], bad, suffix=0)
    else:
        write_tb(cfg["tb"]["root"], bad, minute_offset=30)
    rows = C.run_hours(cfg, sorted(fields), workers=1)
    assert [r["status"] for r in rows] == ["written", "failed", "written"]
    assert message in rows[1]["message"]
    assert not Path(C.out_path(cfg, bad)).exists()
    assert not list(Path(cfg["output"]["root"]).rglob("*.part"))


def test_restart_check_and_verify(setup, capsys):
    cfg, path, fields = setup
    assert C.main(["run", "--config", str(path), "--workers", "1"]) == 1          # hours 3..23 have no input
    rows = C.run_hours(cfg, sorted(fields), workers=1)
    assert [r["status"] for r in rows] == ["skipped"] * 3
    per_year, missing, leftovers = C.check_outputs(cfg, dt.date(2010, 1, 1), dt.date(2010, 1, 1))
    assert per_year == {2010: (3, 24)} and len(missing) == 21 and leftovers == []
    assert C.main(["verify", "--config", str(path), "--n", "3"]) == 0
    # verify catches a changed value
    with netCDF4.Dataset(C.out_path(cfg, T0), "a") as ds:
        ds.set_auto_maskandscale(False)
        p = ds["precipitation"][:]
        p[1, 5, 5] += 1.0
        ds["precipitation"][:] = p
    assert C.main(["verify", "--config", str(path), "--n", "3"]) == 1
    assert "precipitation[1] differs" in capsys.readouterr().out
    # the flags of the run reports are listed
    assert set(C.flagged_hours(cfg)) == {f"{t:%Y-%m-%dT%H:%M}" for t in fields}


def test_pool_equals_serial(setup, tmp_path):
    cfg, _, fields = setup
    C.run_hours(cfg, sorted(fields), workers=1)
    serial = {}
    for t in fields:
        with netCDF4.Dataset(C.out_path(cfg, t)) as ds:
            ds.set_auto_maskandscale(False)
            serial[t] = (ds["Tb"][:].copy(), ds["precipitation"][:].copy())
    cfg2 = dict(cfg, output=dict(cfg["output"], root=str(tmp_path / "pool")))
    rows = C.run_hours(cfg2, sorted(fields), workers=2)
    assert [r["status"] for r in rows] == ["written"] * 3
    for t in fields:
        with netCDF4.Dataset(C.out_path(cfg2, t)) as ds:
            ds.set_auto_maskandscale(False)
            assert np.array_equal(ds["Tb"][:], serial[t][0], equal_nan=True)
            assert np.array_equal(ds["precipitation"][:], serial[t][1], equal_nan=True)


def test_generator_checks_inputs_and_writes_only(setup, tmp_path, capsys):
    cfg, path, _ = setup
    out = tmp_path / "jobs"
    # hours 3..23 have no inputs: no job without --allow-missing
    assert G.main(["--config", str(path), "--out-dir", str(out)]) == 1
    assert not (out / "combine.sbatch").exists()
    assert G.main(["--config", str(path), "--out-dir", str(out), "--allow-missing", "--nodes", "2"]) == 0
    script = (out / "combine.sbatch").read_text()
    assert "--array=0-1" in script and "--account=m1867" in script and "--n-tasks 2" in script
    assert "nothing was submitted" in capsys.readouterr().out
    per_year, problems = G.inventory(cfg)
    assert per_year[2010] == {"hours": 24, "tb": 3, "gsmap": 3, "outputs": 0}
    assert len(problems) == 42
