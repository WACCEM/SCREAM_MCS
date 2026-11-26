"""Tests of ``rainrate_hist`` that need no NCO: bin sets, configuration, file lists, the streaming histogram, the analysis helpers, grid helpers.

Every number is compared with an independent computation (plain ``numpy`` on full arrays) or with an analytic answer.
Run from the scream folder:  python -m pytest tests/test_rainhist_core.py
"""

import datetime as dt
import sys
from pathlib import Path

import netCDF4
import numpy as np
import pytest
import xarray as xr
import yaml

ROOT = Path(__file__).resolve().parents[1] / "rainrate_hist"
sys.path.insert(0, str(ROOT))

from rainhist import analysis as A  # noqa: E402
from rainhist import files as F  # noqa: E402
from rainhist.config import BinSet, ConfigError, GridSpec, load_config, make_bin_set  # noqa: E402
from rainhist.coarsen import FILL, check_hour, float_fields, read_pixel_file  # noqa: E402
from rainhist.grids import axes_offset, block_factors, block_reference, compare_scrip, write_scrip  # noqa: E402
from rainhist.hist import HistAccumulator, build_grid_info, surface_groups  # noqa: E402
from rainhist.histrun import check_months, combine_months, month_files  # noqa: E402

# ------------------------------------------------------------------------------------------------------------------------------------
# A toy configuration: source 0.5 degree, target 2 degree (blocks of 4 x 4), 16S..16N x 32W..32E would be large, so a small box is used
# ------------------------------------------------------------------------------------------------------------------------------------
COMMON = {
    "work_root": "WORK", "maps_dir": "MAPS", "nco_bin": "", "python": "python",      # empty nco_bin = the default folder
    "source_grid": {"name": "src", "lat_min": -8.0, "lat_max": 8.0, "lon_min": -16.0, "lon_max": 16.0, "dlat": 0.5, "dlon": 0.5},
    "target_grid": {"name": "dst", "lat_min": -8.0, "lat_max": 8.0, "lon_min": -16.0, "lon_max": 16.0, "dlat": 2.0, "dlon": 2.0},
    "landmask": {"file": "LM", "variable": "landseamask"},
    "coarsen": {"conserve_alg": "ncoaave", "weight_options": "--no_log --src_regional --dst_regional --ignore_unmapped --netcdf4", "rnr_thr": 0.5,
                "deflate": 4, "chunk_hours": 6, "tb_var": "tb", "precip_var": "precipitation", "mcs_var": "cloudtracknumber",
                "conservative_vars": ["tb", "precipitation"], "nn_vars": ["cloudtracknumber", "pcptracknumber", "cloudnumber"]},
    "hist": {"bin_sets": {"log100": {"kind": "log", "per_decade": 100, "min_exp": -3, "max_exp": 3},
                          "lin0p1": {"kind": "linear", "step": 0.1, "min": 0.0, "max": 300.0}},
             "regions": {"tropics": {"lonmin": -32.0, "lonmax": 32.0, "latmin": -4.0, "latmax": 4.0},
                         "box": {"lonmin": -8.0, "lonmax": 8.0, "latmin": -8.0, "latmax": 8.0}},
             "ocean_min_water": 99.0, "land_max_water": 20.0, "mcs_frac_min": 0.5, "min_hours_fraction": 0.95},
}
DATASET = {"name": "toy", "label": "Toy", "calendar": "standard", "period": {"start": "2010-07-01", "end": "2010-07-02"},
           "input": {"glob": "IN/*/mcstrack_*.nc"}, "output": {"replace": ["/IN/", "/OUT/"]}, "slurm": {"account": "m1867"}}


def make_config(tmp, common=None, dataset=None):
    """Write the toy YAML files into ``tmp`` and return the loaded ``Config``."""
    c = yaml.safe_load(yaml.safe_dump(common or COMMON, sort_keys=False))
    d = yaml.safe_load(yaml.safe_dump(dataset or DATASET, sort_keys=False))
    c["work_root"], c["maps_dir"] = str(tmp / "work"), str(tmp / "maps")
    if "landmask" in c:
        c["landmask"]["file"] = str(tmp / "landmask.nc")
    if "input" in d:
        d["input"]["glob"] = str(tmp / "IN" / "*" / "mcstrack_*.nc")
    if len(d.get("output", {}).get("replace", [])) == 2:
        d["output"]["replace"] = [str(tmp / "IN"), str(tmp / "OUT")]
    (tmp / "common.yaml").write_text(yaml.safe_dump(c, sort_keys=False))
    (tmp / "toy.yaml").write_text(yaml.safe_dump(d, sort_keys=False))
    return load_config(tmp / "toy.yaml")


# ------------------------------------------------------------------------------------------------------------------------------------
# Bin sets and grid specs
# ------------------------------------------------------------------------------------------------------------------------------------
def test_log_bin_edges_are_exact_at_decades():
    """100 bins per decade: 600 bins, decade edges are the exact doubles 0.001, 0.01, ..., 1, 10, ..., 1000."""
    b = make_bin_set("log100", COMMON["hist"]["bin_sets"]["log100"])
    e = b.edges()
    assert b.nbins == 600 and e.size == 601
    for k, v in zip(range(0, 601, 100), (1e-3, 1e-2, 1e-1, 1.0, 10.0, 100.0, 1000.0)):
        assert e[k] == v
    assert np.all(np.diff(e) > 0)
    # constant width in log10: every bin spans 0.01 decade
    assert np.allclose(np.diff(np.log10(e)), 0.01, rtol=0, atol=1e-12)
    assert np.allclose(b.centers(), np.sqrt(e[:-1] * e[1:]))


def test_linear_bin_edges_are_exact_multiples():
    """Linear bins of 0.1 mm/h: 3000 bins, the edge 0.3 is the double of the literal 0.3 (not 0.30000000000000004)."""
    b = make_bin_set("lin0p1", COMMON["hist"]["bin_sets"]["lin0p1"])
    e = b.edges()
    assert b.nbins == 3000 and e[0] == 0.0 and e[-1] == 300.0
    assert e[3] == 0.3 and e[7] == 0.7 and e[10] == 1.0
    assert np.allclose(b.centers(), 0.5 * (e[:-1] + e[1:]))


@pytest.mark.parametrize("name,raw", [("x y", {"kind": "log", "per_decade": 10, "min_exp": 0, "max_exp": 1}),
                                      ("a", {"kind": "cubic"}),
                                      ("a", {"kind": "log", "per_decade": 0, "min_exp": 0, "max_exp": 1}),
                                      ("a", {"kind": "log", "per_decade": 10, "min_exp": 1, "max_exp": 1}),
                                      ("a", {"kind": "linear", "step": 0.3, "min": 0, "max": 3}),
                                      ("a", {"kind": "linear", "step": 0.1, "min": 5, "max": 3})])
def test_bin_set_errors(name, raw):
    """Invalid bin sets are refused."""
    with pytest.raises(ConfigError):
        make_bin_set(name, raw)


def test_grid_spec_axes_and_errors():
    """Centres are edge + (i + 0.5) d; an extent that is not a whole number of cells is an error."""
    g = GridSpec("g", -8.0, 8.0, -16.0, 16.0, 0.5, 0.5)
    assert (g.nlat, g.nlon) == (32, 64)
    assert g.lat()[0] == -7.75 and g.lon()[-1] == 15.75
    with pytest.raises(ConfigError):
        GridSpec("bad", -8.0, 8.1, -16.0, 16.0, 0.5, 0.5).nlat


# ------------------------------------------------------------------------------------------------------------------------------------
# Configuration
# ------------------------------------------------------------------------------------------------------------------------------------
def test_config_loads_and_maps_paths(tmp_path):
    """The merged configuration has the grids, bin sets, regions, and maps a pixel path to its coarse path."""
    cfg = make_config(tmp_path)
    assert cfg.src_grid.nlat == 32 and cfg.dst_grid.nlat == 8
    assert set(cfg.bin_sets) == {"log100", "lin0p1"} and list(cfg.regions) == ["tropics", "box"]
    p = tmp_path / "IN" / "2010" / "mcstrack_20100701_003000.nc"
    assert cfg.coarse_path(p) == tmp_path / "OUT" / "2010" / "mcstrack_20100701_003000.nc"
    assert cfg.map_path("conserve").name == "map_src_to_dst_conserve.nc"
    assert cfg.partial_path(2010, 7).name == "rainhist_toy_201007.nc"
    assert cfg.combined_path().name == "rainrate_hist_toy_201007_201007.nc"


def test_dataset_hist_section_replaces_common_keys(tmp_path):
    """A ``hist:`` section of the dataset file replaces keys of the common file (here a different region list)."""
    ds = dict(DATASET, hist={"regions": {"only": {"lonmin": 0, "lonmax": 10, "latmin": 0, "latmax": 5}}})
    cfg = make_config(tmp_path, dataset=ds)
    assert list(cfg.regions) == ["only"] and "log100" in cfg.bin_sets


def test_coarse_path_needs_the_text_exactly_once(tmp_path):
    """The output replace text must occur once in the path: zero or two occurrences are errors."""
    cfg = make_config(tmp_path)
    with pytest.raises(ConfigError):
        cfg.coarse_path("/somewhere/else/mcstrack_20100701_003000.nc")
    with pytest.raises(ConfigError):
        cfg.coarse_path(f"{tmp_path}/IN/{tmp_path}/IN/x.nc")


@pytest.mark.parametrize("edit", [
    lambda c, d: d.update(calendar="julian"),
    lambda c, d: d["period"].update(end="2010-06-01"),
    lambda c, d: d["output"].update(replace=["only one"]),
    lambda c, d: c["hist"].update(land_max_water=99.0),
    lambda c, d: c["coarsen"].update(conserve_alg="esmfbilin"),
    lambda c, d: c["coarsen"].update(rnr_thr=1.5),
    lambda c, d: c["coarsen"].pop("nn_vars"),
    lambda c, d: c["hist"]["regions"]["tropics"].update(latmax=-10.0),
    lambda c, d: d.pop("input"),
    lambda c, d: c.pop("landmask"),
    lambda c, d: c["target_grid"].update(dlat=3.0),
])
def test_config_errors(tmp_path, edit):
    """Inconsistent or incomplete configurations are refused with a ConfigError."""
    c, d = yaml.safe_load(yaml.safe_dump(COMMON, sort_keys=False)), yaml.safe_load(yaml.safe_dump(DATASET, sort_keys=False))
    edit(c, d)
    with pytest.raises(ConfigError):
        make_config(tmp_path, c, d)


# ------------------------------------------------------------------------------------------------------------------------------------
# File lists
# ------------------------------------------------------------------------------------------------------------------------------------
def test_timestamps_and_folder_periods():
    """Time stamps come from the file name, folder periods from the folder name."""
    p = "/x/mcstracking/20100101.0000_20110101.0000/mcstrack_20100701_123000.nc"
    assert F.parse_timestamp(p) == dt.datetime(2010, 7, 1, 12, 30)
    assert F.parse_folder_period(p) == (dt.datetime(2010, 1, 1), dt.datetime(2011, 1, 1))
    assert F.parse_timestamp("/x/other.nc") is None and F.parse_folder_period("/x/y/z.nc") == (None, None)


def _paths(folder, times):
    """File paths in a period folder for datetimes."""
    return [f"/r/{folder}/mcstrack_{t:%Y%m%d_%H%M%S}.nc" for t in times]


def test_select_files_period_is_half_open_and_sorted():
    """The period runs from the start day 00:00 up to, not including, the day after the end day."""
    times = [dt.datetime(2010, 6, 30, 23), dt.datetime(2010, 7, 1, 0), dt.datetime(2010, 7, 2, 23), dt.datetime(2010, 7, 3, 0)]
    got = F.select_files(_paths("20100101.0000_20110101.0000", times[::-1]), dt.date(2010, 7, 1), dt.date(2010, 7, 2))
    assert [f.time for f in got] == times[1:3]


def test_duplicates_are_removed_only_when_asked_and_the_owner_folder_wins():
    """E3SM keeps 00:00 of 1 January in two year folders: dedup keeps the file of the folder that contains the time. A SCREAM boundary file that
    exists only once (in the older folder, which does not contain the time) is kept."""
    t = dt.datetime(2010, 1, 1, 0)
    both = _paths("20090101.0000_20100101.0000", [t]) + _paths("20100101.0000_20110101.0000", [t])
    scream = _paths("19950101.0000_19960101.0000", [dt.datetime(1996, 1, 1, 0)])
    everything = F.select_files(both + scream, dt.date(1995, 1, 1), dt.date(2010, 12, 31))
    assert len(everything) == 3
    assert list(F.duplicates(everything)) == [t]
    unique = F.select_files(both + scream, dt.date(1995, 1, 1), dt.date(2010, 12, 31), dedup=True)
    assert len(unique) == 2
    owner = [f for f in unique if f.time == t][0]
    assert "20100101.0000_20110101.0000" in owner.path
    assert any(f.time == dt.datetime(1996, 1, 1) for f in unique)


def test_expected_hours_calendars_and_period_edges():
    """24 hours a day; noleap has no 29 February; the first and last month count only the days inside the period."""
    assert F.expected_hours(2008, 2, "standard") == 29 * 24 and F.expected_hours(2008, 2, "noleap") == 28 * 24
    assert F.expected_hours(2010, 7, "standard", dt.date(2010, 7, 3), dt.date(2010, 7, 5)) == 3 * 24
    assert F.expected_hours(2010, 7, "standard", dt.date(2010, 6, 10), dt.date(2010, 9, 5)) == 31 * 24
    assert F.expected_hours(2010, 9, "standard", dt.date(2010, 6, 10), dt.date(2010, 9, 5)) == 5 * 24
    assert F.months_of_period(dt.date(2009, 11, 15), dt.date(2010, 2, 1)) == [(2009, 11), (2009, 12), (2010, 1), (2010, 2)]


def test_chunks_and_strides():
    """Chunks hold at most ``size`` consecutive files and never cross a month when asked; strides deal items round-robin."""
    times = [dt.datetime(2010, 1, 31, 22) + dt.timedelta(hours=i) for i in range(6)]
    files = F.select_files(_paths("20100101.0000_20110101.0000", times), dt.date(2010, 1, 1), dt.date(2010, 12, 31))
    assert [len(c) for c in F.chunk_files(files, 4)] == [4, 2]
    by_month = F.chunk_files(files, 4, by_month=True)
    assert [len(c) for c in by_month] == [2, 4] and all(len({f.month() for f in c}) == 1 for c in by_month)
    assert F.stride(list(range(10)), 1, 3) == [1, 4, 7]
    with pytest.raises(ValueError):
        F.stride([1], 3, 3)


# ------------------------------------------------------------------------------------------------------------------------------------
# The streaming histogram against plain numpy
# ------------------------------------------------------------------------------------------------------------------------------------
def _toy_info(cfg, rng):
    """GridInfo of the toy target grid with a random water mask."""
    water = rng.choice([0.0, 5.0, 20.0, 20.5, 60.0, 98.9, 99.0, 100.0], size=(cfg.dst_grid.nlat, cfg.dst_grid.nlon))
    return build_grid_info(cfg.dst_grid, water, cfg.regions, 99.0, 20.0), water


def _random_hour(rng, shape):
    """Random fields with NaN, zeros, values exactly on bin edges, tiny and huge values, track numbers and fractions."""
    p = rng.lognormal(mean=-1.0, sigma=2.0, size=shape)
    p[rng.random(shape) < 0.3] = 0.0
    p[rng.random(shape) < 0.05] = np.nan
    special = np.array([1e-4, 0.001, 0.0010000001, 0.1, 0.3, 1.0, 10.0, 299.95, 300.0, 1000.0, 1500.0])
    flat = p.ravel()
    flat[rng.choice(flat.size, special.size, replace=False)] = special
    track = np.where(rng.random(shape) < 0.3, rng.integers(1, 50, shape), 0).astype("i4")
    frac = rng.random(shape).astype("f4")
    frac[rng.random(shape) < 0.1] = 0.5                     # exactly on the MCS-fraction threshold (the boundary belongs to the MCS category)
    mrain = np.where(np.isnan(p), np.nan, np.where(frac >= 0.3, p * frac, 0.0))
    return p.astype("f4"), track, frac, mrain.astype("f4")


def _reference(cfg, water, hours):
    """numpy.histogram reference for every (region, surface, category, bin set): ``{key: {valid, zero, below, above, bins}}`` (arrays over 4 stats)."""
    g = cfg.dst_grid
    lat2, lon2 = np.meshgrid(g.lat(), g.lon(), indexing="ij")
    wt = np.cos(np.deg2rad(lat2))
    surf = {"ocean": water >= 99.0, "land": water <= 20.0}
    surf["coast"] = ~(surf["ocean"] | surf["land"])
    surf["all"] = np.ones(water.shape, bool)
    out = {}
    for p, track, frac, mrain in hours:
        cats = {"total": (p, np.ones(p.shape, bool)), "mcs_nn": (p, track > 0), "mcs_frac": (p, frac >= 0.5), "mcs_rain": (mrain, np.ones(p.shape, bool))}
        for rn, b in cfg.regions.items():
            reg = (lat2 >= b["latmin"]) & (lat2 <= b["latmax"]) & (lon2 >= b["lonmin"]) & (lon2 <= b["lonmax"])
            for sn, sm in surf.items():
                for cn, (v, sel) in cats.items():
                    m = reg & sm & sel & np.isfinite(v)
                    x, w = v[m].astype("f8"), wt[m]
                    r = out.setdefault((rn, sn, cn), {"valid": np.zeros(4), "zero": np.zeros(4), "bins": {}, "below": {}, "above": {}})
                    r["valid"] += [x.size, w.sum(), x.sum(), (x * w).sum()]
                    z = x <= 0
                    r["zero"] += [z.sum(), w[z].sum(), 0, 0]
                    xp, wp = x[~z], w[~z]
                    for bn, bs in cfg.bin_sets.items():
                        e = bs.edges()
                        bel, abv = xp < e[0], xp >= e[-1]
                        ins = ~bel & ~abv
                        for key, sel2 in (("below", bel), ("above", abv)):
                            r[key].setdefault(bn, np.zeros(4))
                            r[key][bn] += [sel2.sum(), wp[sel2].sum(), xp[sel2].sum(), (xp[sel2] * wp[sel2]).sum()]
                        h = r["bins"].setdefault(bn, np.zeros((4, e.size - 1)))
                        h[0] += np.histogram(xp[ins], bins=e)[0]
                        h[1] += np.histogram(xp[ins], bins=e, weights=wp[ins])[0]
                        h[2] += np.histogram(xp[ins], bins=e, weights=xp[ins])[0]
                        h[3] += np.histogram(xp[ins], bins=e, weights=xp[ins] * wp[ins])[0]
    return out


def test_streaming_histogram_equals_numpy_histogram(tmp_path):
    """Accumulating hour by hour gives exactly the counts of numpy.histogram on the full arrays, for every region, surface, category and bin set;
    values on bin edges, below the first edge, at or above the last edge, zeros and NaN are all accounted for."""
    cfg = make_config(tmp_path)
    rng = np.random.default_rng(1)
    info, water = _toy_info(cfg, rng)
    hours = [_random_hour(rng, (cfg.dst_grid.nlat, cfg.dst_grid.nlon)) for _ in range(6)]
    acc = HistAccumulator(cfg.bin_sets, len(cfg.regions))
    for p, t, f, m in hours:
        acc.add_hour(info, p[info.rows], t[info.rows], f[info.rows], m[info.rows], 0.5)
    assert acc.hours == 6
    ref = _reference(cfg, water, hours)
    names = list(cfg.regions)
    surf_names = ("all", "ocean", "land", "coast")
    for (rn, sn, cn), r in ref.items():
        ri, si, ci = names.index(rn), surf_names.index(sn), ("total", "mcs_nn", "mcs_frac", "mcs_rain").index(cn)
        assert np.allclose(acc.by_surface(acc.valid)[ri, si, ci], r["valid"], rtol=1e-12), (rn, sn, cn)
        assert np.allclose(acc.by_surface(acc.zero)[ri, si, ci], r["zero"], rtol=1e-12)
        for bn in cfg.bin_sets:
            got = acc.by_surface(acc.hist[bn])[ri, si, ci]
            assert np.array_equal(got[0], r["bins"][bn][0]), (rn, sn, cn, bn)
            assert np.allclose(got[1:], r["bins"][bn][1:], rtol=1e-11, atol=1e-12)
            assert np.allclose(acc.by_surface(acc.below[bn])[ri, si, ci], r["below"][bn], rtol=1e-12)
            assert np.allclose(acc.by_surface(acc.above[bn])[ri, si, ci], r["above"][bn], rtol=1e-12)
            # Closure: every valid cell is zero, below, in a bin or above
            tot = (acc.by_surface(acc.zero)[ri, si, ci, 0] + acc.by_surface(acc.below[bn])[ri, si, ci, 0] + got[0].sum()
                   + acc.by_surface(acc.above[bn])[ri, si, ci, 0])
            assert tot == acc.by_surface(acc.valid)[ri, si, ci, 0]
    # The surfaces add up: all = ocean + land + coast
    assert np.allclose(acc.by_surface(acc.valid)[:, 0], acc.by_surface(acc.valid)[:, 1:].sum(axis=1))


def test_merge_of_partial_sums_equals_one_pass(tmp_path):
    """Adding two accumulators (what the parent does with the chunks of a month) equals accumulating everything in one."""
    cfg = make_config(tmp_path)
    rng = np.random.default_rng(2)
    info, _ = _toy_info(cfg, rng)
    hours = [_random_hour(rng, (cfg.dst_grid.nlat, cfg.dst_grid.nlon)) for _ in range(5)]
    one, a, b = (HistAccumulator(cfg.bin_sets, 2) for _ in range(3))
    for i, (p, t, f, m) in enumerate(hours):
        args = (info, p[info.rows], t[info.rows], f[info.rows], m[info.rows], 0.5)
        one.add_hour(*args)
        (a if i < 2 else b).add_hour(*args)
    a.merge(b)
    assert a.hours == 5
    # Counts (statistic 0) are integers in floats and must agree exactly; the other statistics are sums of floats added in another order
    for n in cfg.bin_sets:
        assert np.array_equal(a.hist[n][..., 0, :], one.hist[n][..., 0, :])
        assert np.array_equal(a.below[n][..., 0], one.below[n][..., 0]) and np.array_equal(a.above[n][..., 0], one.above[n][..., 0])
        for x, y in ((a.hist[n], one.hist[n]), (a.below[n], one.below[n]), (a.above[n], one.above[n])):
            assert np.allclose(x, y, rtol=1e-12, atol=0)
    assert np.array_equal(a.valid[..., 0], one.valid[..., 0]) and np.array_equal(a.zero[..., 0], one.zero[..., 0])
    assert np.allclose(a.valid, one.valid, rtol=1e-12) and np.allclose(a.zero, one.zero, rtol=1e-12)


def test_surface_thresholds_and_regions(tmp_path):
    """Ocean >= 99 %, land <= 20 %, coast in between (boundaries included on the ocean and land side); a region takes cells by their centre."""
    w = np.array([0.0, 20.0, 20.0001, 98.999, 99.0, 100.0])
    assert surface_groups(w, 99.0, 20.0).tolist() == [0, 0, 2, 2, 1, 1]
    cfg = make_config(tmp_path)
    info = build_grid_info(cfg.dst_grid, np.zeros((8, 16)), cfg.regions, 99.0, 20.0)
    # tropics = +-4 degrees: centres -3, -1, 1, 3 -> 4 rows x 16 columns; box = +-8 x +-8 degrees: all 8 rows x 8 columns
    assert info.idx[0].size == 4 * 16 and info.idx[1].size == 8 * 8
    assert info.rows == slice(0, 8)
    with pytest.raises(ValueError):
        build_grid_info(cfg.dst_grid, np.zeros((8, 16)), {"far": {"lonmin": 100, "lonmax": 110, "latmin": 0, "latmax": 1}}, 99.0, 20.0)


# ------------------------------------------------------------------------------------------------------------------------------------
# Analysis helpers
# ------------------------------------------------------------------------------------------------------------------------------------
def _fine_hist(sample, weights=None):
    """Counts and rain sums of a sample in the stored log100 bins."""
    e = A.log_edges(100)
    return e, np.histogram(sample, bins=e)[0].astype(float), np.histogram(sample, bins=e, weights=sample)[0]


def test_rebin_equals_a_direct_histogram_with_coarser_edges():
    """Summing 100-per-decade bins to 20, 10 or 25 per decade gives the histogram with those edges; linear bins to 1 mm/h and 1-2-5 edges too."""
    rng = np.random.default_rng(3)
    x = rng.lognormal(-0.5, 1.5, 200000)
    e, c, r = _fine_hist(x)
    for per in (50, 25, 20, 10, 5):
        ne = A.log_edges(per)
        assert np.array_equal(A.rebin(c, e, ne), np.histogram(x, bins=ne)[0])
        assert np.allclose(A.rebin(r, e, ne), np.histogram(x, bins=ne, weights=x)[0], rtol=1e-12)
    el = A.linear_edges(0.1)
    cl = np.histogram(x, bins=el)[0].astype(float)
    for step in (0.5, 1.0):
        ne = A.linear_edges(step)
        assert np.array_equal(A.rebin(cl, el, ne), np.histogram(x, bins=ne)[0])
    edges_125 = np.array([0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100])
    assert np.array_equal(A.rebin(cl, el, edges_125), np.histogram(x, bins=edges_125)[0])
    with pytest.raises(ValueError):
        A.rebin(c, e, np.array([0.001, 0.3, 1.0]))      # 0.3 is not one of the log edges


def test_pdf_integrates_to_one_and_recovers_a_lognormal():
    """df/dlog10(R) integrates to 1 over log10 R; df/dR integrates to 1 over R; a lognormal sample gives its analytic density."""
    rng = np.random.default_rng(4)
    mu, sig = 0.2, 0.6
    x = np.exp(rng.normal(mu, sig, 2_000_000))
    e, c, _ = _fine_hist(x)
    xc, p = A.pdf(c, e, kind="dlog10")
    assert abs(np.sum(p * np.log10(e[1:] / e[:-1])) - 1.0) < 1e-12
    xr_, pr = A.pdf(c, e, kind="dR")
    assert abs(np.sum(pr * np.diff(e)) - 1.0) < 1e-12
    # analytic density per decade of a lognormal: ln(10) * N(ln R; mu, sig) in ln space
    ana = np.log(10.0) * np.exp(-0.5 * ((np.log(xc) - mu) / sig) ** 2) / (sig * np.sqrt(2 * np.pi))
    ok = (xc > 0.3) & (xc < 5)
    assert np.allclose(p[ok], ana[ok], rtol=0.06)
    # a minimum rain rate leaves out the low bins and renormalizes
    x1, p1 = A.pdf(c, e, kind="dlog10", min_rain=1.0)
    assert x1[0] > 1.0 and abs(np.sum(p1 * np.log10(e[1:][e[:-1] >= 1.0 - 1e-12] / e[:-1][e[:-1] >= 1.0 - 1e-12])) - 1.0) < 1e-12
    # the density of a given sample count per sample: total = all valid cells (including dry ones) makes it a frequency of occurrence
    _, pf = A.pdf(c, e, kind="dlog10", total=2 * c.sum())
    assert np.allclose(pf, 0.5 * p)


def test_contribution_is_the_real_rain_not_count_times_bin_value():
    """The share of the rain of each bin sums to 1; count x left edge is biased low, count x bin centre is biased for wide bins; the stored rain
    sums are exact. min_rain drops the rain below the threshold and ``share_below`` reports how much that is."""
    rng = np.random.default_rng(5)
    x = rng.lognormal(0.0, 1.2, 300000)
    e, c, r = _fine_hist(x)
    ne = A.log_edges(5)
    c5, r5 = A.rebin(c, e, ne), A.rebin(r, e, ne)
    share = A.contribution(r5, ne)
    assert abs(share.sum() - 1.0) < 1e-12
    exact = np.histogram(x, bins=ne, weights=x)[0] / x.sum()
    assert np.allclose(share, exact, rtol=1e-12)
    left = c5 * ne[:-1] / (c5 * ne[:-1]).sum()
    big = exact > 1e-3
    assert (np.abs(left - exact)[big] / exact[big]).max() > 0.05          # the old way is visibly wrong for wide bins
    s1 = A.contribution(r5, ne, min_rain=1.0)
    assert abs(s1.sum() - 1.0) < 1e-12
    below = A.share_below(x.sum(), r5, ne, 1.0)
    assert abs(below - x[x < 1.0].sum() / x.sum()) < 1e-3


def test_percentiles_match_numpy_within_a_bin():
    """Percentiles from the fine histogram are within the bin width (1.2 % at 100 per decade) of numpy.percentile of the sample."""
    rng = np.random.default_rng(6)
    x = np.exp(rng.normal(0.0, 1.0, 1_000_000))
    e, c, _ = _fine_hist(x)
    q = [50, 90, 99, 99.9]
    got = A.percentile(c, e, q)
    assert np.allclose(got, np.percentile(x, q), rtol=0.012)
    # a leading dimension is kept, and an empty histogram gives NaN
    both = A.percentile(np.stack([c, np.zeros_like(c)]), e, q)
    assert both.shape == (2, 4) and np.isnan(both[1]).all() and np.allclose(both[0], got)
    # with min_rain the distribution is that of the cells at or above it
    y = x[x >= 1.0]
    assert np.allclose(A.percentile(c, e, [50, 99], min_rain=1.0), np.percentile(y, [50, 99]), rtol=0.012)
    assert np.isnan(A.percentile(c, e, [100.0], extra_above=5.0)[0])


def test_percentile_of_all_cells_counts_the_dry_cells_below_the_bins():
    """With ``extra_below`` the percentiles are those of all cells, dry cells included (as np.percentile of the full sample); a percentile that falls
    among the cells below the first bin is NaN, and without the dry cells the result is that of the wet cells only."""
    rng = np.random.default_rng(12)
    wet = np.exp(rng.normal(0.5, 1.0, 400_000))
    sample = np.concatenate([wet, np.zeros(600_000)])                      # 60 % dry
    e, c, _ = _fine_hist(wet)
    q = [90, 99, 99.9, 99.99]
    got = A.percentile(c, e, q, extra_below=600_000)
    assert np.allclose(got, np.percentile(sample, q), rtol=0.012)
    assert np.isnan(A.percentile(c, e, [50], extra_below=600_000)[0])       # the median is a dry cell
    assert np.allclose(A.percentile(c, e, q), np.percentile(wet, q), rtol=0.012)
    assert not np.allclose(A.percentile(c, e, q), got)                       # the dry cells matter


def test_sum_months_selection():
    """Months, years, seasons and flagged months are selected from the YYYYMM coordinate and summed."""
    months = [200712, 200801, 200802, 200806, 200807, 200901]
    ds = xr.Dataset({"valid": (("month", "stat"), np.arange(12.0).reshape(6, 2)), "hours_found": (("month",), np.ones(6, dtype="i4")),
                     "month_flag": (("month",), np.array([0, 0, 1, 0, 0, 0], dtype="i1")), "bin_edges_x": (("e",), np.array([1.0, 2.0]))},
                    coords={"month": months})
    assert A.sum_months(ds)["valid"].values.tolist() == [30.0, 36.0]
    assert A.sum_months(ds, years=[2008])["hours_found"].item() == 4
    assert A.sum_months(ds, season="DJF")["hours_found"].item() == 4          # 200712, 200801, 200802, 200901
    assert A.sum_months(ds, season="JJA")["hours_found"].item() == 2
    assert A.sum_months(ds, years=[2008], season="DJF", drop_flagged=True)["hours_found"].item() == 1
    assert A.sum_months(ds, months=[6, 7]).attrs["n_months"] == 2
    assert "bin_edges_x" in A.sum_months(ds)
    with pytest.raises(ValueError):
        A.sum_months(ds, season="XYZ")


def test_unit_conversion():
    """mm/h to mm/day multiplies by 24."""
    assert A.to_mm_day(0.5) == 12.0 and np.allclose(A.to_mm_day([1.0, 2.0]), [24.0, 48.0])


# ------------------------------------------------------------------------------------------------------------------------------------
# Grid helpers
# ------------------------------------------------------------------------------------------------------------------------------------
def test_block_reference_matches_a_loop_and_handles_missing_values():
    """The area-weighted block mean equals an explicit double loop; the valid-area threshold turns cells missing."""
    src, dst = GridSpec("s", -8, 8, -16, 16, 0.5, 0.5), GridSpec("d", -8, 8, -16, 16, 2.0, 2.0)
    assert block_factors(src, dst) == (4, 4)
    rng = np.random.default_rng(7)
    f = rng.random((32, 64))
    f[rng.random(f.shape) < 0.2] = np.nan
    f[0:4, 0:4] = np.nan                                   # a completely missing block
    f[4:8, 0:4][:, :2] = np.nan                            # a block with half of its columns missing
    lat_edges = -8 + 0.5 * np.arange(33)
    w = np.sin(np.deg2rad(lat_edges[1:])) - np.sin(np.deg2rad(lat_edges[:-1]))
    for thr in (0.0, 0.5, 0.9):
        got = block_reference(f, src, dst, thr)
        for i in range(8):
            for j in range(16):
                blk, ww = f[4 * i:4 * i + 4, 4 * j:4 * j + 4], np.repeat(w[4 * i:4 * i + 4, None], 4, axis=1)
                ok = np.isfinite(blk)
                share = ww[ok].sum() / ww.sum()
                want = np.nan if (not ok.any() or share < thr - 1e-12) else (blk[ok] * ww[ok]).sum() / ww[ok].sum()
                assert (np.isnan(want) and np.isnan(got[i, j])) or np.isclose(got[i, j], want, rtol=1e-12), (thr, i, j)
    with pytest.raises(ValueError):
        block_factors(src, GridSpec("d", -8, 8, -16, 16, 1.3, 2.0))
    with pytest.raises(ValueError):
        block_factors(src, GridSpec("d", -4, 8, -16, 16, 2.0, 2.0))


def test_scrip_file_matches_its_spec_and_detects_differences(tmp_path):
    """The written SCRIP file has the grid_dims, centres and corners of the spec; another spec is reported as different."""
    g = GridSpec("g", -8.0, 8.0, -16.0, 16.0, 2.0, 2.0)
    path = write_scrip(g, tmp_path / "g.nc")
    assert compare_scrip(path, g) == []
    assert compare_scrip(path, GridSpec("g", -8.0, 8.0, -16.0, 16.0, 1.0, 2.0))            # dims differ
    assert compare_scrip(path, GridSpec("g", -8.0, 8.0, -15.0, 17.0, 2.0, 2.0))            # same size, shifted centres
    # an existing file is kept, not rewritten
    t = (tmp_path / "g.nc").stat().st_mtime_ns
    write_scrip(g, tmp_path / "g.nc")
    assert (tmp_path / "g.nc").stat().st_mtime_ns == t


def test_axes_offset_finds_the_grid_inside_a_larger_file():
    """A file with extra rows (SCREAM 65S-65N) gives the offset of the grid; float32-rounded axes pass, a shifted axis does not."""
    g = GridSpec("g", -60.0, 60.0, -180.0, 180.0, 0.1, 0.1)
    lat = np.float32(-65 + (np.arange(1300) + 0.5) * 0.1).astype("f8")
    lon = np.float32(g.lon()).astype("f8")
    assert axes_offset(g, lat, lon) == 50
    assert axes_offset(g, g.lat(), g.lon()) == 0
    with pytest.raises(ValueError):
        axes_offset(g, lat + 0.01, lon)
    with pytest.raises(ValueError):
        axes_offset(g, lat, lon[::-1])
    with pytest.raises(ValueError):
        axes_offset(g, g.lat()[:-5], g.lon())


# ------------------------------------------------------------------------------------------------------------------------------------
# Pixel-file reading and the derived MCS fields (no ncremap)
# ------------------------------------------------------------------------------------------------------------------------------------
def write_pixel(path, grid, time_s, precip, tb, tracks, pcp_tracks=None, cloud=None, extra_rows=0, dtype_int="i8"):
    """Write a synthetic pixel-level file (one time step) like the tracking output, with ``extra_rows`` rows beyond the grid on each side."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    nlat = grid.nlat + 2 * extra_rows
    lat = grid.lat_min - extra_rows * grid.dlat + (np.arange(nlat) + 0.5) * grid.dlat
    pad = lambda a, v: np.pad(a, ((extra_rows, extra_rows), (0, 0)), constant_values=v)  # noqa: E731
    with netCDF4.Dataset(path, "w") as ds:
        ds.createDimension("time", None)
        ds.createDimension("lat", nlat)
        ds.createDimension("lon", grid.nlon)
        ds.createVariable("time", "f8", ("time",))[0] = time_s
        ds["time"].units = "Seconds since 1970-1-1"
        ds.createVariable("base_time", "f8", ("time",))[0] = time_s
        ds.createVariable("lat", "f8", ("lat",))[:] = lat
        ds.createVariable("lon", "f8", ("lon",))[:] = grid.lon()
        for name, arr in (("tb", tb), ("precipitation", precip)):
            v = ds.createVariable(name, "f4", ("time", "lat", "lon"), fill_value=np.float32(np.nan))
            v[0] = pad(arr.astype("f4"), np.nan)
            v.units = "K" if name == "tb" else "mm/h"
        for name, arr in (("cloudtracknumber", tracks), ("pcptracknumber", tracks if pcp_tracks is None else pcp_tracks),
                          ("cloudnumber", tracks if cloud is None else cloud)):
            v = ds.createVariable(name, dtype_int, ("time", "lat", "lon"), fill_value=0)
            v[0] = pad(arr.astype(dtype_int), 0)
        ds.Title = "synthetic"
    return str(path)


def test_read_pixel_file_cuts_extra_rows_and_derives_the_mcs_fields(tmp_path):
    """Extra rows beyond the source grid are cut; missing floats become the fill value; the MCS fraction is the 0/1 mask and the MCS rain is the
    rain where the mask is set (0 elsewhere, missing where the rain is missing)."""
    cfg = make_config(tmp_path)
    g = cfg.src_grid
    rng = np.random.default_rng(8)
    p = rng.random((g.nlat, g.nlon)) * 5
    p[3, 4] = np.nan
    tb = 200 + rng.random(p.shape) * 100
    tb[5, 5] = np.nan
    tr = np.where(rng.random(p.shape) < 0.3, 7, 0)
    f = write_pixel(tmp_path / "IN" / "x" / "mcstrack_20100701_003000.nc", g, 1.0e9, p, tb, tr, extra_rows=3)
    px = read_pixel_file(f, cfg)
    assert px["precip"].shape == (g.nlat, g.nlon) and np.array_equal(px["precip"], p.astype("f4"), equal_nan=True)
    assert px["mcs"].dtype == np.int32 and np.array_equal(px["mcs"], tr)
    tb_f, rain_f, frac_f, mcs_f = float_fields(px)
    assert tb_f[5, 5] == FILL and rain_f[3, 4] == FILL and mcs_f[3, 4] == FILL and not (tb_f == FILL).sum() > 1
    assert np.array_equal(frac_f, (tr > 0).astype("f4"))
    ok = rain_f != FILL
    assert np.array_equal(mcs_f[ok], np.where(tr[ok] > 0, rain_f[ok], 0.0))
    assert np.all(mcs_f[ok] <= rain_f[ok])
    assert px["time"] == 1.0e9 and px["attrs"]["Title"] == "synthetic"


def test_read_pixel_file_rejects_bad_files(tmp_path):
    """Several time steps, another grid, and track numbers beyond int32 are refused (the file is then reported as failed)."""
    cfg = make_config(tmp_path)
    g = cfg.src_grid
    z = np.zeros((g.nlat, g.nlon))
    f = write_pixel(tmp_path / "a.nc", g, 1.0, z, z, z)
    with netCDF4.Dataset(f, "a") as ds:
        ds["time"][1] = 2.0
        ds["precipitation"][1] = z
    with pytest.raises(ValueError, match="time steps"):
        read_pixel_file(f, cfg)
    other = GridSpec("o", -8.0, 8.0, -15.0, 17.0, 0.5, 0.5)
    with pytest.raises(ValueError, match="longitude"):
        read_pixel_file(write_pixel(tmp_path / "b.nc", other, 1.0, z, z, z), cfg)
    big = np.zeros((g.nlat, g.nlon))
    big[0, 0] = 2 ** 31
    with pytest.raises(ValueError, match="outside"):
        read_pixel_file(write_pixel(tmp_path / "c.nc", g, 1.0, z, z, big), cfg)


def test_check_hour_rejects_impossible_coarse_fields(tmp_path):
    """A fraction outside [0, 1], MCS rain missing where the rain is not, and MCS rain above the rain are refused."""
    cfg = make_config(tmp_path)
    ok = np.full((4, 4), 1.0, dtype="f4")
    assert check_hour(cfg, ok * 0.5, ok, ok * 0.5, ok) == []
    with pytest.raises(ValueError, match="fraction"):
        check_hour(cfg, ok * 1.5, ok, ok, ok)
    bad = ok.copy()
    bad[0, 0] = np.nan
    with pytest.raises(ValueError, match="missing in different"):
        check_hour(cfg, ok, ok, bad, ok)
    with pytest.raises(ValueError, match="exceeds"):
        check_hour(cfg, ok, ok, ok * 1.01, ok)


def test_left_edge_weighting_bias_of_the_old_method():
    """The old notebook stored the left edge of 1 mm/h bins as the bin value: the real mean rain rate in the bin [1, 2) is about 1.47 times that
    and in [10, 11) about 1.05 times (exponential rain rates, scale 3 mm/h), so count x left edge underweights the light bins."""
    rng = np.random.default_rng(9)
    x = rng.exponential(3.0, 3_000_000)
    edges = np.arange(1, 301, 1.0)
    count = np.histogram(x, bins=edges)[0]
    rain = np.histogram(x, bins=edges, weights=x)[0]
    ratio = rain / count / edges[:-1]
    assert 1.40 < ratio[0] < 1.52 and 1.03 < ratio[9] < 1.07


def test_adaptive_edges_merge_the_noisy_tail():
    """Merged bins from the top have at least ``min_count`` cells (the lowest group may have fewer), the edges are stored edges, empty bins above the
    highest non-empty bin are dropped, the total count is kept, and the PDF of the merged bins integrates to 1."""
    rng = np.random.default_rng(10)
    x = np.exp(rng.normal(0.0, 1.0, 60_000))
    x[:3] = [900.0, 905.0, 910.0]                          # three isolated extreme values far in the tail
    e, c, _ = _fine_hist(x)
    ne = A.adaptive_edges(c, e, min_count=100)
    assert ne[0] == e[0] and ne[-1] <= 910 * 1.03 and ne[-1] >= 910                  # the top edge is that of the highest non-empty bin
    assert np.all(np.isin(np.round(ne, 12), np.round(e, 12)))
    merged = A.rebin(c, e, ne)
    assert merged.sum() == c.sum() and np.all(merged[1:] >= 100)
    assert np.all(np.diff(ne) > 0) and ne.size < e.size // 2                  # far fewer bins than stored
    x1, p1 = A.pdf(merged, ne, kind="dlog10")
    assert abs(np.sum(p1 * np.log10(ne[1:] / ne[:-1])) - 1.0) < 1e-12
    # With min_rain the edges start there; a sample without cells gives a single bin; plenty of cells keep the stored bins
    assert A.adaptive_edges(c, e, 100, min_rain=1.0)[0] == 1.0
    assert A.adaptive_edges(np.zeros_like(c), e).size == 2
    assert A.adaptive_edges(np.full_like(c, 1000.0), e).size == e.size


# ------------------------------------------------------------------------------------------------------------------------------------
# exclude_years: a temporary key for data sets whose extraction is not complete
# ------------------------------------------------------------------------------------------------------------------------------------
def _touch_pixel_files(tmp, times):
    """Create empty pixel files (named by time) in one period folder under ``tmp / IN`` (only the names matter for the file lists)."""
    for t in times:
        f = tmp / "IN" / "20090101.0000_20120101.0000" / f"mcstrack_{t:%Y%m%d_%H%M%S}.nc"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.touch()


def test_exclude_years_months_and_file_lists(tmp_path):
    """Excluded years are left out of the months of the period, of the pixel-file list (also the de-duplicated one) and of the files per month;
    the year is that of the time stamp. Without the key nothing is excluded, ``null`` and an empty list mean the same."""
    times = [dt.datetime(2009, 12, 31, 12, 30), dt.datetime(2010, 6, 1, 12, 30), dt.datetime(2011, 1, 1, 12, 30)]
    _touch_pixel_files(tmp_path, times)
    ds = dict(DATASET, period={"start": "2009-11-15", "end": "2011-02-10"})
    cfg = make_config(tmp_path, dataset=dict(ds, exclude_years=[2010]))
    assert cfg.exclude_years == frozenset({2010})
    assert cfg.months() == [(2009, 11), (2009, 12), (2011, 1), (2011, 2)]
    assert cfg.months(dt.date(2009, 12, 1), dt.date(2011, 1, 31)) == [(2009, 12), (2011, 1)]
    assert [f.time for f in F.find_files(cfg)] == [times[0], times[2]]
    assert [f.time for f in F.find_files(cfg, dedup=True)] == [times[0], times[2]]
    assert sorted(month_files(cfg, "coarse")) == cfg.months()
    plain = make_config(tmp_path, dataset=ds)
    assert plain.exclude_years == frozenset() and len(F.find_files(plain)) == 3 and (2010, 6) in plain.months()
    for empty in (None, []):
        assert make_config(tmp_path, dataset=dict(ds, exclude_years=empty)).exclude_years == frozenset()
    # The completeness check and the combined file do not ask for the months of an excluded year
    later = make_config(tmp_path, dataset=dict(ds, period={"start": "2010-07-01", "end": "2011-02-10"}, exclude_years=[2011]))
    problems, _ = check_months(later)
    assert [p[:7] for p in problems] == [f"2010-{m:02d}" for m in range(7, 13)]
    path, missing, flagged = combine_months(later)
    assert path is None and missing == [(2010, m) for m in range(7, 13)]


@pytest.mark.parametrize("bad", [[2012], [2008], ["2010"], 2010, [True], [2010.5]])
def test_exclude_years_errors(tmp_path, bad):
    """Excluded years must be a list of integers inside the period."""
    ds = dict(DATASET, period={"start": "2009-11-15", "end": "2011-02-10"}, exclude_years=bad)
    with pytest.raises(ConfigError):
        make_config(tmp_path, dataset=ds)
