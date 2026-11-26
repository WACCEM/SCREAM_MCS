"""End-to-end tests of ``rainrate_hist`` with real ``ncremap`` on a toy grid (source 0.5 degree, target 2 degree, blocks of 4 x 4).

* the weights (NCO area average and ESMF nearest neighbour) pass the block checks;
* synthetic pixel-level files (two period folders, a duplicate hour, extra rows like SCREAM, missing values) are coarsened through the process
  pool; every coarse file agrees with an independent numpy computation, the area-integrated rain and MCS rain are conserved;
* restart, a corrupt input file, leftovers of a killed run;
* the histogram step (serial and pool) equals ``numpy.histogram`` on full arrays; unreadable files are counted; native 0.5 degree files give the
  same totals as the coarse files;
* the command-line programs and the job generator (which only writes files).

The tests are skipped when the NCO / ESMF programs are not found.
Run from the scream folder:  python -m pytest tests/test_rainhist_pipeline.py
"""

import dataclasses
import datetime as dt
import os
import shutil
import sys
import time
from pathlib import Path

import netCDF4
import numpy as np
import pytest
import xarray as xr

ROOT = Path(__file__).resolve().parents[1] / "rainrate_hist"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import calc_rainrate_hist  # noqa: E402
import coarsen_1deg  # noqa: E402
import gen_rainrate_jobs  # noqa: E402
from rainhist.coarsen import cleanup_stale, coarsen_tasks, process_chunk, verify_file  # noqa: E402
from rainhist.files import find_files  # noqa: E402
from rainhist.grids import build_maps, check_weights, coarsen_landmask, grid_edges  # noqa: E402
from rainhist.histrun import check_months, combine_months, month_files, month_is_current, run_hist, verify_month  # noqa: E402
from rainhist.ncotools import DEFAULT_NCO_BIN  # noqa: E402
from rainhist.runner import run_tasks, write_report  # noqa: E402
from test_rainhist_core import make_config, write_pixel  # noqa: E402

HAS_NCO = (Path(DEFAULT_NCO_BIN) / "ncremap").exists() or shutil.which("ncremap") is not None
pytestmark = pytest.mark.skipif(not HAS_NCO, reason="NCO / ESMF programs not found")

T0 = dt.datetime(2010, 7, 1, 0, 30)          # time stamp of the first file (the IMERG convention: half past the hour)


def epoch(t):
    """Seconds since 1970 of a naive UTC datetime."""
    return (t - dt.datetime(1970, 1, 1)).total_seconds()


def make_fields(rng, grid, hour):
    """Random precipitation, tb and track numbers on the source grid; hours 3 and 10 carry missing-value patches, all others none."""
    shape = (grid.nlat, grid.nlon)
    p = rng.lognormal(-0.7, 1.6, shape)
    p[rng.random(shape) < 0.35] = 0.0
    tb = 190 + 110 * rng.random(shape)
    tr = np.zeros(shape, dtype="i8")
    for k in range(1, 4):                                   # three blobs of MCS cloud shield
        i, j = rng.integers(0, shape[0] - 6), rng.integers(0, shape[1] - 10)
        tr[i:i + rng.integers(3, 7), j:j + rng.integers(4, 10)] = 100 * hour + k
    if hour in (3, 10):
        p[2:9, 5:15] = np.nan                               # covers some blocks completely and some partly
        p[20:23, 40:42] = np.nan
        tb[1:6, 1:7] = np.nan
    return p, tb, tr


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Toy data set: maps, land mask, 49 pixel files in two period folders (one duplicated hour), the configuration."""
    tmp = tmp_path_factory.mktemp("rainhist_world")
    cfg = make_config(tmp)
    # Native land mask (percent water): ocean in the west, land in the east, a coast column in between
    g = cfg.src_grid
    water = np.zeros((g.nlat, g.nlon))
    water[:, : g.nlon // 2 - 4] = 100.0
    water[:, g.nlon // 2 - 4: g.nlon // 2 + 2] = 55.0
    with netCDF4.Dataset(tmp / "landmask.nc", "w") as ds:
        ds.createDimension("lat", g.nlat)
        ds.createDimension("lon", g.nlon)
        ds.createVariable("lat", "f8", ("lat",))[:] = g.lat()
        ds.createVariable("lon", "f8", ("lon",))[:] = g.lon()
        ds.createVariable("landseamask", "f4", ("lat", "lon"))[:] = water
    maps = build_maps(cfg)
    coarsen_landmask(cfg)
    # Pixel files: folder A holds 1 July 00:30 .. 2 July 00:30 (extra rows like SCREAM ne1024), folder B 2 July 00:30 .. 23:30
    rng = np.random.default_rng(11)
    native = {}                                             # time -> (p, tb, tr)
    for h in range(48):
        t = T0 + dt.timedelta(hours=h)
        native[t] = make_fields(rng, g, h)
        folder = "20100601.0000_20100702.0000" if t <= dt.datetime(2010, 7, 2, 0, 30) else "20100702.0000_20100703.0000"
        extra = 2 if folder.startswith("20100601") else 0
        write_pixel(tmp / "IN" / folder / f"mcstrack_{t:%Y%m%d_%H%M%S}.nc", g, epoch(t), *(native[t][i] for i in (0, 1, 2)), extra_rows=extra)
    t_dup = dt.datetime(2010, 7, 2, 0, 30)                  # the duplicate: the same hour in folder B (without extra rows)
    write_pixel(tmp / "IN" / "20100702.0000_20100703.0000" / f"mcstrack_{t_dup:%Y%m%d_%H%M%S}.nc", g, epoch(t_dup), *(native[t_dup][i] for i in (0, 1, 2)))
    return {"tmp": tmp, "cfg": cfg, "native": native, "maps": maps}


def fresh_copy(world, name):
    """A configuration like the world's with its own output and work folders (so tests do not see each other's files)."""
    cfg = world["cfg"]
    return dataclasses.replace(cfg, work_root=world["tmp"] / name, out_to=str(world["tmp"] / f"OUT_{name}"))


# ------------------------------------------------------------------------------------------------------------------------------------
# Weights and land mask
# ------------------------------------------------------------------------------------------------------------------------------------
def test_weights_have_the_block_structure(world):
    """Conservative: 16 weights per target cell that sum to 1 and equal the exact area fractions; nearest neighbour: one weight of 1 on one of
    the four central source cells of the block."""
    cfg = world["cfg"]
    for kind in ("conserve", "neareststod"):
        problems, info = check_weights(cfg, kind)
        assert problems == [], (kind, info)


def test_coarse_land_mask_is_the_block_mean(world):
    """The coarse mask is the area-weighted mean of the percent water of the 4 x 4 blocks (the coast column makes fractional values)."""
    cfg = world["cfg"]
    with netCDF4.Dataset(cfg.landmask_coarse_path()) as ds:
        w = np.asarray(ds["landseamask"][:], dtype="f8")
        assert ds["lat"].shape == (8,) and ds["lon"].shape == (16,)
    assert w.shape == (8, 16)
    # Native columns 0-27 are ocean, 28-33 are 55 % water, 34-63 are land; the target cells are blocks of 4 columns
    assert np.allclose(w[:, :7], 100.0) and np.allclose(w[:, 7], 55.0) and np.allclose(w[:, 8], 27.5) and np.allclose(w[:, 9:], 0.0)


# ------------------------------------------------------------------------------------------------------------------------------------
# Coarsening
# ------------------------------------------------------------------------------------------------------------------------------------
def test_coarsening_in_a_pool_matches_the_numpy_reference(world):
    """All 49 files (every file of both folders, also the duplicate) are coarsened by a 2-worker pool, with the right names and folders; every
    file agrees with the numpy computation (conservative to float32 rounding, track numbers = a central pixel)."""
    cfg = fresh_copy(world, "pool")
    files = find_files(cfg)
    assert len(files) == 49 and len(find_files(cfg, dedup=True)) == 48
    tasks = coarsen_tasks(cfg, files)
    assert len(tasks) == 9 and all(len(t[1]) <= 6 for t in tasks)
    results = run_tasks(process_chunk, tasks, 2, label="toy", unit="chunk")
    assert sum(r.written for r in results) == 49 and sum(r.failed for r in results) == 0
    for f in files:
        out = cfg.coarse_path(f.path)
        assert out.exists()
        assert verify_file(cfg, f.path, out) == [], f.path
    # The CSV report has one row per chunk and the timing columns
    report = write_report(cfg.hist_root(), "coarsen_test", results)
    text = Path(report).read_text().splitlines()
    assert len(text) == 10 and "s_read" in text[0] and "s_remap" in text[0]
    # Coarse files: compressed, one time step, the PyFLEXTRKR-style coordinates, int32 track numbers with fill 0, NaN float fill
    out = cfg.coarse_path(files[0].path)
    with netCDF4.Dataset(out) as ds:
        assert ds["precipitation"].filters()["zlib"] and ds["precipitation"].chunking() == [1, 8, 16]
        assert ds["cloudtracknumber"].dtype == np.int32 and ds["cloudtracknumber"].getncattr("_FillValue") == 0
        assert ds["lat"].shape == (8,) and ds["latitude"].shape == (8, 16) and ds["time"][0] == epoch(T0)
        assert set(ds.variables) >= {"tb", "precipitation", "mcs_cloud_fraction", "mcs_precipitation", "cloudtracknumber", "pcptracknumber",
                                     "cloudnumber", "base_time", "latitude", "longitude"}
        assert "source_file" in ds.ncattrs() and ds.mcs_definition.endswith("> 0 in the source file")


def test_rain_and_mcs_rain_are_conserved(world):
    """For a file without missing values the area integrals of precipitation and of the MCS precipitation are the same at both resolutions."""
    cfg = fresh_copy(world, "cons")
    t = T0 + dt.timedelta(hours=20)
    f = [x for x in find_files(cfg) if x.time == t][0]
    process_chunk((cfg, [(f.path, str(cfg.coarse_path(f.path)))], False))
    p, _, tr = world["native"][t]
    le, _ = grid_edges(cfg.src_grid)
    w_src = (np.sin(np.deg2rad(le[1:])) - np.sin(np.deg2rad(le[:-1])))[:, None] * np.ones((1, cfg.src_grid.nlon))
    w_dst = w_src.reshape(8, 4, 16, 4).sum(axis=(1, 3))
    with netCDF4.Dataset(cfg.coarse_path(f.path)) as ds:
        pc, mc = ds["precipitation"][0].astype("f8"), ds["mcs_precipitation"][0].astype("f8")
        fc = ds["mcs_cloud_fraction"][0].astype("f8")
    assert abs((pc * w_dst).sum() - (p * w_src).sum()) < 1e-6 * (p * w_src).sum()
    assert abs((mc * w_dst).sum() - (np.where(tr > 0, p, 0.0) * w_src).sum()) < 1e-6 * (p * w_src).sum()
    assert abs((fc * w_dst).sum() - ((tr > 0) * w_src).sum()) < 1e-6 * w_src.sum()


def test_missing_values_follow_the_valid_area_threshold(world):
    """Hour 3 has missing-rain blocks: cells with less than half valid area are missing, partly valid ones are the mean of the valid pixels, and
    the MCS rain is missing in the same cells as the rain."""
    cfg = fresh_copy(world, "nan")
    t = T0 + dt.timedelta(hours=3)
    f = [x for x in find_files(cfg) if x.time == t][0]
    process_chunk((cfg, [(f.path, str(cfg.coarse_path(f.path)))], False))
    with netCDF4.Dataset(cfg.coarse_path(f.path)) as ds:
        p = np.ma.filled(ds["precipitation"][0].astype("f8"), np.nan)
        m = np.ma.filled(ds["mcs_precipitation"][0].astype("f8"), np.nan)
        tb = np.ma.filled(ds["tb"][0].astype("f8"), np.nan)
    assert np.isnan(p).sum() > 0 and np.array_equal(np.isnan(p), np.isnan(m))
    assert np.isnan(tb).sum() > 0 and np.isnan(tb).sum() != np.isnan(p).sum()
    assert verify_file(cfg, f.path, cfg.coarse_path(f.path)) == []


def test_restart_failures_and_leftovers(world):
    """A second run skips everything; a deleted file is refilled alone; a corrupt pixel file fails alone and is named; old leftovers of a killed
    run are removed but fresh ones are not."""
    cfg = fresh_copy(world, "restart")
    files = find_files(cfg, dedup=True)[:12]
    tasks = coarsen_tasks(cfg, files)
    assert sum(r.written for r in run_tasks(process_chunk, tasks, 1)) == 12
    again = run_tasks(process_chunk, tasks, 1)
    assert sum(r.skipped for r in again) == 12 and sum(r.written for r in again) == 0
    # One output deleted: only that one is written
    victim = cfg.coarse_path(files[4].path)
    victim.unlink()
    res = run_tasks(process_chunk, tasks, 1)
    assert sum(r.written for r in res) == 1 and victim.exists()
    # One pixel file corrupt: its coarse file is removed first, the other files of the chunk are written, the failure names the file
    bad_src = Path(files[8].path)
    backup = bad_src.read_bytes()
    bad_src.write_bytes(backup[:200])
    cfg.coarse_path(files[8].path).unlink()
    res = run_tasks(process_chunk, tasks, 1)
    failed = [r for r in res if r.failed]
    assert len(failed) == 1 and failed[0].failed == 1 and bad_src.name in failed[0].message and not cfg.coarse_path(files[8].path).exists()
    bad_src.write_bytes(backup)
    assert sum(r.written for r in run_tasks(process_chunk, tasks, 1)) == 1
    # Leftovers: an old hidden .part file and an old chunk folder are removed, fresh ones stay
    out_dir = victim.parent
    old_part, new_part = out_dir / ".mcstrack_x.1.part", out_dir / ".mcstrack_y.2.part"
    old_part.write_bytes(b"x")
    new_part.write_bytes(b"x")
    tmp_root = cfg.hist_root() / "_tmp"
    (tmp_root / "chunk_old").mkdir(parents=True, exist_ok=True)
    (tmp_root / "chunk_new").mkdir(parents=True, exist_ok=True)
    past = time.time() - 5 * 3600
    for p in (old_part, tmp_root / "chunk_old"):
        os.utime(p, (past, past))
    assert cleanup_stale(cfg, [out_dir]) == (1, 1)
    assert not old_part.exists() and new_part.exists() and not (tmp_root / "chunk_old").exists() and (tmp_root / "chunk_new").exists()
    # Temporary folders of finished chunks are gone
    assert [p.name for p in tmp_root.iterdir()] == ["chunk_new"]


# ------------------------------------------------------------------------------------------------------------------------------------
# Histograms
# ------------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def coarse_world(world):
    """The world with all of its files coarsened into a work folder of its own, and a month file from the histogram step."""
    cfg = fresh_copy(world, "hist")
    run_tasks(process_chunk, coarsen_tasks(cfg, find_files(cfg)), 2)
    results, months = run_hist(cfg, "coarse", workers=1)
    assert months == {(2010, 7): "written"}
    return cfg


def test_histogram_month_equals_numpy_histogram(coarse_world):
    """The month file equals numpy.histogram on the full arrays (counts exactly, rain sums to rounding) for every region, surface, category and bin
    set; 48 hours are found (the duplicate hour is read once)."""
    cfg = coarse_world
    assert verify_month(cfg, "coarse", (2010, 7)) == []
    with xr.open_dataset(cfg.partial_path(2010, 7)) as ds:
        assert int(ds["hours_found"][0]) == 48 and int(ds["hours_expected"][0]) == 48 and int(ds["files_failed"][0]) == 0
        assert list(ds["surface"].values) == ["all", "ocean", "land", "coast"] and list(ds["region"].values) == ["tropics", "box"]
        assert ds["hist_log100"].dims == ("month", "region", "surface", "category", "stat", "bin_log100")
        v = ds["valid"].isel(month=0)
        # 48 hours x 4 x 16 cells in the tropics (+-4 degrees, centres -3, -1, 1, 3), all valid except where hours 3 and 10 are missing
        assert v.sel(region="tropics", surface="all", category="total", stat="count").item() <= 48 * 4 * 16
        # The surfaces add up and the coast column is only in `all`
        for r in ("tropics", "box"):
            assert np.allclose(v.sel(region=r, category="total", surface="all"), v.sel(region=r, category="total", surface=["ocean", "land", "coast"]).sum("surface"))
        assert v.sel(region="box", surface="coast", category="total", stat="count").item() > 0
        # MCS rain cannot exceed the rain, and mcs_nn / mcs_frac are subsets of total
        for stat in ("count", "rain"):
            tot = v.sel(region="box", surface="all", stat=stat)
            assert tot.sel(category="mcs_rain").item() <= tot.sel(category="total").item() * (1 + 1e-12) or stat == "count"
            assert tot.sel(category="mcs_nn").item() <= tot.sel(category="total").item()
        assert ds.attrs["input_files"] == "coarse" and "ocean: water >= 99.0 %" in ds.attrs["surfaces"]


def test_histogram_pool_equals_serial_and_reruns_are_skipped(coarse_world):
    """A 2-worker pool gives the same month file as the serial run (counts exactly, sums to rounding); an existing month is skipped unless
    ``overwrite`` is set."""
    cfg = coarse_world
    with xr.open_dataset(cfg.partial_path(2010, 7)) as ds:
        serial = ds.load()
    _, months = run_hist(cfg, "coarse", workers=2)
    assert months == {(2010, 7): "skipped"}
    _, months = run_hist(cfg, "coarse", workers=2, overwrite=True)
    assert months == {(2010, 7): "written"}
    with xr.open_dataset(cfg.partial_path(2010, 7)) as ds:
        for name in ("hist_log100", "hist_lin0p1", "valid", "zero", "below_log100", "above_log100"):
            assert np.allclose(ds[name].values, serial[name].values, rtol=1e-12, atol=0), name
            assert np.array_equal(ds[name].values[..., 0, :] if name.startswith("hist") else ds[name].values[..., 0],
                                  serial[name].values[..., 0, :] if name.startswith("hist") else serial[name].values[..., 0]), name
    # Leftover hidden files do not remain
    assert not [p for p in cfg.partial_path(2010, 7).parent.iterdir() if p.name.startswith(".")]


def test_unreadable_files_are_counted_and_flagged(coarse_world):
    """A missing coarse file is counted as unreadable (hours found 47 of 48); the check names it; with too many missing the month is flagged in the
    combined file, and is still kept."""
    cfg = dataclasses.replace(coarse_world, work_root=coarse_world.work_root.parent / "hist2")      # the same coarse files, another work folder
    files = month_files(cfg, "coarse")[(2010, 7)]
    gone = []
    for f in files[:1]:
        p = cfg.coarse_path(f.path)
        gone.append((p, p.read_bytes()))
        p.unlink()
    try:
        _, months = run_hist(cfg, "coarse", workers=1)
        with xr.open_dataset(cfg.partial_path(2010, 7)) as ds:
            assert int(ds["hours_found"][0]) == 47 and int(ds["files_failed"][0]) == 1 and "mcstrack_" in ds.attrs["failed_files"]
        problems, lines = check_months(cfg)
        assert any("1 files could not be read" in p for p in problems) and not any("hours (" in p for p in problems)
        assert verify_month(cfg, "coarse", (2010, 7)) == []
        # Remove four more files: 43 of 48 hours is below 95 %
        for f in files[1:5]:
            p = cfg.coarse_path(f.path)
            gone.append((p, p.read_bytes()))
            p.unlink()
        run_hist(cfg, "coarse", workers=1, overwrite=True)
        problems, _ = check_months(cfg)
        assert any("43 of 48" in p for p in problems)
        path, missing, flagged = combine_months(cfg, "coarse")
        assert flagged == [201007] and missing == []
        with xr.open_dataset(path) as ds:
            assert ds["month_flag"].values.tolist() == [1] and ds.attrs["flagged_months"] == "201007"
            assert ds["hist_log100"].sizes["month"] == 1
    finally:
        for p, data in gone:
            p.write_bytes(data)


def test_combine_stacks_months_and_reports_missing_ones(coarse_world, tmp_path):
    """The combined file has one entry per month with a month file; months of the period without a file are listed."""
    cfg = dataclasses.replace(coarse_world, start=dt.date(2010, 6, 15), end=dt.date(2010, 7, 2))
    path, missing, flagged = combine_months(cfg, "coarse", out_path=tmp_path / "all.nc")
    assert missing == [(2010, 6)] and flagged == []
    with xr.open_dataset(path) as ds:
        assert ds["month"].values.tolist() == [201007] and ds.attrs["months_without_file"] == "201006"
        assert float(ds["hist_log100"].sum()) > 0
    empty = dataclasses.replace(coarse_world, work_root=tmp_path / "nothing")
    assert combine_months(empty, "coarse")[0] is None


def test_native_files_give_the_same_totals_as_the_coarse_files(world):
    """Histograms of the native 0.5 degree files (read with the same code, derived MCS fields) match numpy.histogram, and the rain totals of one
    day without missing values agree with the coarse files' totals to the cos(latitude) weighting of the coarse cells (< 1 %)."""
    day2 = dt.date(2010, 7, 2)
    coarse = dataclasses.replace(fresh_copy(world, "cmp_coarse"), start=day2, end=day2)
    native = dataclasses.replace(fresh_copy(world, "cmp_native"), start=day2, end=day2)
    run_tasks(process_chunk, coarsen_tasks(coarse, find_files(coarse)), 2)
    run_hist(coarse, "coarse", workers=1)
    run_hist(native, "native", workers=1)
    assert verify_month(native, "native", (2010, 7)) == []
    with xr.open_dataset(coarse.partial_path(2010, 7)) as c, xr.open_dataset(native.partial_path(2010, 7)) as n:
        assert int(c["hours_found"][0]) == int(n["hours_found"][0]) == 24
        for cat in ("total", "mcs_rain"):
            rc = c["valid"].isel(month=0).sel(region="box", surface="all", category=cat, stat="rain").item()
            rn = n["valid"].isel(month=0).sel(region="box", surface="all", category=cat, stat="rain").item()
            # coarse cells are area means of 4 x 4 source cells: the sum over cells times 16 is the sum over source cells
            assert abs(16 * rc - rn) < 0.01 * rn, cat
        # the native mask categories exist (the derived fields); the nearest-neighbour category of the coarse files samples one pixel per cell
        # and is not expected to equal the exact MCS rain
        assert n["valid"].isel(month=0).sel(region="box", surface="all", category="mcs_frac", stat="count").item() > 0


def test_month_file_is_redone_when_its_inputs_change(world):
    """A month file made while a 1 degree file was missing is redone (without ``overwrite``) once the file exists; an unchanged month is skipped; a
    new pixel file in the input also triggers a redo. Growing data sets therefore never keep stale months."""
    day2 = dt.date(2010, 7, 2)
    cfg = dataclasses.replace(fresh_copy(world, "refresh"), start=day2, end=day2)
    files = find_files(cfg)
    run_tasks(process_chunk, coarsen_tasks(cfg, files), 1)
    unique = find_files(cfg, dedup=True)
    victim = cfg.coarse_path(unique[5].path)
    backup = victim.read_bytes()
    victim.unlink()
    path = cfg.partial_path(2010, 7)
    # 1. made with 23 of 24 hours
    assert run_hist(cfg, "coarse", workers=1)[1] == {(2010, 7): "written"}
    with xr.open_dataset(path) as ds:
        assert int(ds["hours_found"][0]) == 23 and int(ds["files_failed"][0]) == 1
    assert month_is_current(cfg, "coarse", path, month_files(cfg, "coarse")[(2010, 7)])
    # 2. nothing changed: skipped (the missing file does not make it redo the month at every run)
    assert run_hist(cfg, "coarse", workers=1)[1] == {(2010, 7): "skipped"}
    # 3. the missing 1 degree file appears: the month is redone without overwrite
    victim.write_bytes(backup)
    assert not month_is_current(cfg, "coarse", path, month_files(cfg, "coarse")[(2010, 7)])
    assert run_hist(cfg, "coarse", workers=1)[1] == {(2010, 7): "written"}
    with xr.open_dataset(path) as ds:
        assert int(ds["hours_found"][0]) == 24 and int(ds["files_failed"][0]) == 0
    assert run_hist(cfg, "coarse", workers=1)[1] == {(2010, 7): "skipped"}
    # 4. a new pixel file arrives (its 1 degree file does not exist yet): redone, the new file is counted as unreadable; then skipped again
    t_new = dt.datetime(2010, 7, 2, 12, 45)
    new = world["tmp"] / "IN" / "20100702.0000_20100703.0000" / f"mcstrack_{t_new:%Y%m%d_%H%M%S}.nc"
    write_pixel(new, cfg.src_grid, epoch(t_new), *(world["native"][T0 + dt.timedelta(hours=30)][i] for i in (0, 1, 2)))
    try:
        assert run_hist(cfg, "coarse", workers=1)[1] == {(2010, 7): "written"}
        with xr.open_dataset(path) as ds:
            assert int(ds["hours_found"][0]) == 24 and int(ds["files_failed"][0]) == 1
        assert run_hist(cfg, "coarse", workers=1)[1] == {(2010, 7): "skipped"}
    finally:
        new.unlink()


# ------------------------------------------------------------------------------------------------------------------------------------
# Command-line programs and the job generator
# ------------------------------------------------------------------------------------------------------------------------------------
def test_coarsen_cli(world, capsys):
    """dry-run prints the plan, run writes the files, check-outputs reports missing files and leftovers, verify passes; task slicing splits the
    chunks without overlap; --task-id without --n-tasks is a configuration error."""
    cfg_path = world["tmp"] / "cli.yaml"
    cfg_path.write_text((world["tmp"] / "toy.yaml").read_text().replace(str(world["tmp"] / "OUT"), str(world["tmp"] / "OUT_cli")))
    a = ["--config", str(cfg_path)]
    assert coarsen_1deg.main(["run", *a, "--dry-run", "--workers", "2"]) == 0
    assert "49 files in 9 chunks of 6" in capsys.readouterr().out
    assert coarsen_1deg.main(["run", *a, "--task-id", "0", "--n-tasks", "2", "--workers", "2", "--label", "t0"]) == 0
    first = capsys.readouterr().out
    assert coarsen_1deg.main(["check-outputs", *a]) == 1                                    # half of the files are still missing
    assert "missing" in capsys.readouterr().out
    assert coarsen_1deg.main(["run", *a, "--task-id", "1", "--n-tasks", "2", "--workers", "2", "--label", "t1"]) == 0
    assert "written" in first and "failed" in capsys.readouterr().out
    assert coarsen_1deg.main(["check-outputs", *a]) == 0
    assert "49 expected coarse files" in capsys.readouterr().out
    leftover = Path(next(iter(world["tmp"].glob("OUT_cli/*")))) / ".mcstrack_20100701_003000.nc.999.part"
    leftover.write_bytes(b"")
    assert coarsen_1deg.main(["check-outputs", *a]) == 1 and "leftover" in capsys.readouterr().out
    leftover.unlink()
    assert coarsen_1deg.main(["verify", *a, "--n", "4"]) == 0
    assert "OK" in capsys.readouterr().out
    assert coarsen_1deg.main(["run", *a, "--task-id", "1"]) == 2
    assert coarsen_1deg.main(["run", *a, "--start", "2010-06-01"]) == 2


def test_histogram_cli(world, capsys):
    """run, check, combine and verify work from the command line, with --start / --end given as months."""
    cfg_path = world["tmp"] / "cli.yaml"                    # the coarse files of test_coarsen_cli are there
    a = ["--config", str(cfg_path)]
    assert calc_rainrate_hist.main(["run", *a, "--workers", "2", "--end", "2010-07"]) == 0
    out = capsys.readouterr().out
    assert "1 written" in out and "48 files written" in out
    assert calc_rainrate_hist.main(["check", *a]) == 0 and "all months present" in capsys.readouterr().out
    assert calc_rainrate_hist.main(["combine", *a]) == 0 and "written" in capsys.readouterr().out
    assert calc_rainrate_hist.main(["verify", *a, "--month", "2010-07"]) == 0 and "identical to numpy.histogram" in capsys.readouterr().out
    assert calc_rainrate_hist.main(["run", *a, "--workers", "2"]) == 0 and "1 skipped" in capsys.readouterr().out
    assert calc_rainrate_hist.main(["run", *a, "--end", "2011-01"]) == 0 and "1 skipped" in capsys.readouterr().out      # a month is clipped
    assert calc_rainrate_hist.main(["run", *a, "--end", "2011-01-31"]) == 2


def test_job_generator_writes_files_and_submits_nothing(world, tmp_path):
    """The generator writes plan, two sbatch scripts and submit.sh with the right array size, account and dependency; it names missing maps; it
    never calls sbatch itself."""
    out = tmp_path / "jobs"
    assert gen_rainrate_jobs.main(["--config", str(world["tmp"] / "toy.yaml"), "--out-dir", str(out), "--nodes", "2", "--time", "01:30:00"]) == 0
    coarsen = (out / "coarsen.sbatch").read_text()
    assert "--array=0-1" in coarsen and "--n-tasks 2" in coarsen and "--account=m1867" in coarsen and "--time=01:30:00" in coarsen
    assert "--task-id" in coarsen and "umask 002" in coarsen and "coarsen_1deg.py" in coarsen
    hist = (out / "hist.sbatch").read_text()
    assert "calc_rainrate_hist.py\" run" in hist and "combine" in hist and "check" in hist
    submit = (out / "submit.sh").read_text()
    assert "--dependency=afterok:$jid hist.sbatch" in submit and os.access(out / "submit.sh", os.X_OK)
    plan = (out / "plan.txt").read_text()
    assert "2010: " in plan and "49" in plan and "1 time stamps are in two folders" in plan and "MISSING" not in plan
    # Without the maps the plan says what to run first
    nomaps = world["tmp"] / "nomaps"
    nomaps.mkdir(exist_ok=True)
    (nomaps / "common.yaml").write_text((world["tmp"] / "common.yaml").read_text().replace(str(world["tmp"] / "maps"), str(nomaps / "maps")))
    (nomaps / "toy.yaml").write_text((world["tmp"] / "toy.yaml").read_text())
    assert gen_rainrate_jobs.main(["--config", str(nomaps / "toy.yaml"), "--out-dir", str(nomaps / "jobs")]) == 0
    assert "MISSING" in (nomaps / "jobs" / "plan.txt").read_text() and "build-maps" in (nomaps / "jobs" / "plan.txt").read_text()
    # The generator only writes files
    src = (ROOT / "gen_rainrate_jobs.py").read_text()
    assert "subprocess" not in src and "os.system" not in src
    # A dataset without files
    empty = world["tmp"] / "empty.yaml"
    empty.write_text((world["tmp"] / "toy.yaml").read_text().replace("2010-07-01", "2015-01-01").replace("2010-07-02", "2015-01-02"))
    assert gen_rainrate_jobs.main(["--config", str(empty), "--out-dir", str(tmp_path / "j2")]) == 1


def test_generator_reports_excluded_years(world, tmp_path):
    """With ``exclude_years`` the generator prints the excluded years, leaves them out of the per-year table and of the file counts; excluding the
    only year with files is the same as having no files."""
    text = (world["tmp"] / "toy.yaml").read_text().replace("2010-07-02", "2011-01-02")
    (world["tmp"] / "excl.yaml").write_text(text + "exclude_years: [2011]\n")
    out = tmp_path / "jobs_excl"
    assert gen_rainrate_jobs.main(["--config", str(world["tmp"] / "excl.yaml"), "--out-dir", str(out)]) == 0
    plan = (out / "plan.txt").read_text()
    assert "EXCLUDED YEARS" in plan and "2011" in plan.split("EXCLUDED YEARS")[1].splitlines()[0]
    assert "  2010: " in plan and "  2011: " not in plan and "files to coarsen: 49 " in plan
    (world["tmp"] / "excl2.yaml").write_text(text + "exclude_years: [2010]\n")
    assert gen_rainrate_jobs.main(["--config", str(world["tmp"] / "excl2.yaml"), "--out-dir", str(tmp_path / "j3")]) == 1
    # the coarsening CLI ignores the excluded year too
    a = ["--config", str(world["tmp"] / "excl2.yaml")]
    assert coarsen_1deg.main(["check-outputs", *a]) == 0
