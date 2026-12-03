"""Tests of the functions of ``Notebooks/mcs_resolution/plot_env_climo_profiles_scream_e3sm_obs.ipynb``: box selection, box means with the
below-ground rule, season means, the ERA5 band over single months, the figure with its map inset, and the bias of every run against ERA5 of its own period.

The cells tagged 'config' and 'functions' of the notebook are run; the data are synthetic.
Run from the scream folder:  python -m pytest tests/test_env_profile_notebook.py
"""

import json
import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.colors as mcolors  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
import xarray as xr  # noqa: E402
from cartopy.mpl.geoaxes import GeoAxes  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

# The notebook under test (the environment variable lets a mutated copy be tested to check that the tests can fail)
NOTEBOOK = Path(os.environ.get("PROFILE_NOTEBOOK",
                               Path(__file__).resolve().parents[1] / "Notebooks" / "mcs_resolution" / "plot_env_climo_profiles_scream_e3sm_obs.ipynb"))
LAT = np.arange(-89.5, 90.0, 1.0)
LON = np.arange(-179.5, 180.0, 1.0)
PLEV = np.array([1000, 975, 950, 925, 900, 875, 850, 825, 800, 775, 750, 700, 650, 600, 550, 500, 450, 400, 350, 300, 250, 225, 200, 175, 150, 125, 100],
                dtype=float)


@pytest.fixture(scope="module")
def nb():
    """The namespace after running the cells tagged 'config' and 'functions' of the notebook, in notebook order."""
    data = json.loads(NOTEBOOK.read_text())
    ns = {"__name__": "nb"}
    for cell in data["cells"]:
        tags = set(cell.get("metadata", {}).get("tags", []))
        if cell["cell_type"] == "code" and tags & {"config", "functions"}:
            exec(compile("".join(cell["source"]), str(NOTEBOOK), "exec"), ns)
    return ns


@pytest.fixture(autouse=True)
def restore_matplotlib_settings():
    """Restore the settings of matplotlib and close the figures after every test."""
    with matplotlib.rc_context():
        yield
    plt.close("all")


def test_the_configured_boxes(nb):
    """The three boxes of the request: 10 x 10 degrees, Bay of Bengal in June-August only, the others annual and every season."""
    boxes = nb["BOXES"]
    assert (boxes["wpac"]["lon"], boxes["wpac"]["lat"]) == (150.0, 5.0) and (boxes["atl"]["lon"], boxes["atl"]["lat"]) == (-40.0, 5.0)
    assert (boxes["bob"]["lon"], boxes["bob"]["lat"]) == (90.0, 15.0) and boxes["bob"]["seasons"] == ["JJA"]
    assert boxes["wpac"]["seasons"] == boxes["atl"]["seasons"] == ["ANN", "DJF", "MAM", "JJA", "SON"]
    assert all(b["width"] == 10.0 and b["height"] == 10.0 for b in boxes.values())
    assert nb["PLEV_RANGE"] == (1000.0, 100.0) and nb["iqr_alpha"] == 0.5 and nb["iqr_color"] == "lightgray"


def test_box_cells_in_either_longitude_convention_and_across_the_edges(nb):
    """40W equals 320E; a 10 x 10 degree box has 10 x 10 cells; boxes across 180 and 0 degrees are ordered west to east."""
    box = dict(lon=-40.0, lat=5.0, width=10.0, height=10.0)
    ilat, ilon = nb["box_indices"](LAT, LON, box)
    ilat2, ilon2 = nb["box_indices"](LAT, LON, {**box, "lon": 320.0})
    assert ilat.size == 10 and ilon.size == 10 and np.array_equal(ilon, ilon2) and np.array_equal(ilat, ilat2)
    assert LAT[ilat].min() == 0.5 and LAT[ilat].max() == 9.5 and LON[ilon].min() == -44.5 and LON[ilon].max() == -35.5
    _, ilon = nb["box_indices"](LAT, LON, {**box, "lon": 180.0})
    assert LON[ilon].tolist() == [175.5, 176.5, 177.5, 178.5, 179.5, -179.5, -178.5, -177.5, -176.5, -175.5]
    lon360 = np.arange(0.5, 360.0, 1.0)
    _, ilon = nb["box_indices"](LAT, lon360, {**box, "lon": 0.0})
    assert lon360[ilon].tolist() == [355.5, 356.5, 357.5, 358.5, 359.5, 0.5, 1.5, 2.5, 3.5, 4.5]
    with pytest.raises(ValueError):
        nb["box_indices"](LAT, LON, dict(lon=0.0, lat=95.0, width=1.0, height=1.0))


def test_box_average_weights_by_latitude_and_drops_levels_mostly_below_ground(nb):
    """cos(latitude) weights over the cells with a value; a level with less than the minimum valid area is NaN."""
    lat = np.array([0.0, 60.0])
    values = np.full((3, 2, 2), np.nan)
    values[0] = [[1.0, 3.0], [5.0, 7.0]]
    values[1, 1] = [5.0, 7.0]                       # only the row at 60 degrees: a third of the area
    mean, frac = nb["box_average"](values, lat, 0.5)
    assert mean[0] == pytest.approx((1 + 3 + 0.5 * 5 + 0.5 * 7) / 3.0) and frac[0] == pytest.approx(1.0)
    assert np.isnan(mean[1]) and frac[1] == pytest.approx(1.0 / 3.0)
    assert np.isnan(mean[2]) and frac[2] == 0.0
    assert nb["box_average"](values, lat, 0.3)[0][1] == pytest.approx(6.0)


def _climo_file(path, fields):
    """A 12-month climatology with a 3-D variable 'hus' (time, plev [Pa], lat, lon); ``fields`` is (12, 2, nlat, nlon)."""
    ds = xr.Dataset({"hus": (("time", "plev", "lat", "lon"), fields)},
                    coords={"time": pd.date_range("2000-01-01", periods=12, freq="MS") + pd.Timedelta(days=14),
                            "plev": [100000.0, 50000.0], "lat": np.arange(-9.5, 20.0, 1.0), "lon": np.arange(-49.5, -30.0, 1.0)})
    ds.to_netcdf(path)


def test_climatology_profile_of_a_season(nb, tmp_path):
    """Equal weight of the calendar months of the season, cell by cell, then the box mean; the scale and the levels in hPa."""
    nlat, nlon = 30, 20
    fields = np.zeros((12, 2, nlat, nlon))
    for month in range(12):
        fields[month, 0], fields[month, 1] = (month + 1) * 1e-3, (month + 1) * 2e-3
    fields[0, 0] = np.nan                           # January: level 1000 hPa below the ground everywhere
    _climo_file(tmp_path / "c.nc", fields)
    box = dict(lon=-40.0, lat=5.0, width=10.0, height=10.0)
    spec = dict(var="hus", scale=1000.0)
    plev, mean, frac = nb["climo_profile"](str(tmp_path / "c.nc"), box, spec, "DJF", 0.5)
    assert plev.tolist() == [1000.0, 500.0]
    assert mean[0] == pytest.approx((12 + 2) / 2.0) and mean[1] == pytest.approx(2 * (12 + 1 + 2) / 3.0) and frac.tolist() == [1.0, 1.0]
    _, ann, _ = nb["climo_profile"](str(tmp_path / "c.nc"), box, spec, "ANN", 0.5)
    assert ann[1] == pytest.approx(2 * np.mean(np.arange(1, 13)))


def test_era5_band_uses_the_box_means_of_the_single_months(nb, tmp_path):
    """Every monthly file gives one box mean; the band of a season is the percentiles over those months only."""
    lat, lon = np.arange(-9.5, 20.0, 1.0), np.arange(-49.5, -30.0, 1.0)
    for year in (2007, 2008):
        for month in range(1, 13):
            values = np.full((1, 2, lat.size, lon.size), (year - 2006) * 100.0 + month)
            xr.Dataset({"hus": (("time", "plev", "lat", "lon"), values)}, coords={"plev": [100000.0, 50000.0], "lat": lat, "lon": lon}).to_netcdf(
                tmp_path / f"env_ERA5_1deg_{year}{month:02d}.nc")
    boxes = {"a": dict(lon=-40.0, lat=5.0, width=10.0, height=10.0)}
    profiles, months = nb["monthly_box_profiles"](str(tmp_path), (2007, 2008), boxes, {"hus": dict(var="hus", scale=1.0)}, 0.5)
    assert profiles[("a", "hus")].shape == (24, 2) and months.tolist() == list(range(1, 13)) * 2
    lower, upper, n = nb["season_band"](profiles[("a", "hus")], months, "JJA", (25.0, 75.0))
    values = [106, 107, 108, 206, 207, 208]
    assert n == 6 and lower[0] == pytest.approx(np.percentile(values, 25)) and upper[1] == pytest.approx(np.percentile(values, 75))
    assert nb["season_band"](profiles[("a", "hus")], months, "ANN", (25.0, 75.0))[2] == 24


def test_box_center_text(nb):
    """East / West and North / South from either longitude convention."""
    text = nb["lonlat_text"]
    assert text(150.0, 5.0) == "150°E, 5°N" and text(-40.0, 5.0) == "40°W, 5°N" and text(320.0, -5.0) == "40°W, 5°S"


def _profiles(nb):
    """Synthetic RH-like profiles of every source: high near the ground and again near the top (the upper right corner is occupied)."""
    base = 45.0 + 40.0 * ((PLEV - 500.0) / 500.0) ** 2
    return {key: base + i for i, key in enumerate(nb["SOURCES"])}


def _inset_is_clear(ax, inset, curves):
    """True when no sampled point of any curve lies inside the inset (display coordinates)."""
    ax.figure.canvas.draw()
    bbox = inset.get_window_extent(ax.figure.canvas.get_renderer())
    for x, y in curves:
        pts = ax.transData.transform(np.column_stack([x, y]))
        for a, b in zip(pts[:-1], pts[1:]):
            seg = a + np.linspace(0, 1, 200)[:, None] * (b - a)
            if ((seg[:, 0] > bbox.x0) & (seg[:, 0] < bbox.x1) & (seg[:, 1] > bbox.y0) & (seg[:, 1] < bbox.y1)).any():
                return False
    return True


@pytest.mark.parametrize("loc", ["upper right", "upper left"])
def test_figure_has_the_two_panels_the_band_and_a_clear_map_inset(nb, loc):
    """Profiles left, model minus ERA5 right; source colors; ground at the bottom; the inset has the red box and no line enters it."""
    profiles = _profiles(nb)
    band = (profiles["obs"] - 3.0, profiles["obs"] + 2.0)
    spec = {**nb["VARIABLES"]["hur"], "inset_loc": loc}
    fig, inset = nb["plot_profile_pair"](nb["BOXES"]["atl"], "JJA", spec, PLEV, profiles, band=band, n_months=33)
    ax, bx = fig.axes[0], fig.axes[1]
    assert ax.get_ylim() == (1000.0, 100.0) and ax.get_yscale() == "linear" and "40°W" in fig._suptitle.get_text()
    lines = {line.get_label(): line for line in ax.get_lines()}
    for key, cfg in nb["SOURCES"].items():
        assert mcolors.to_rgba(lines[cfg["label"]].get_color()) == mcolors.to_rgba(cfg["color"])
    # Right panel: the zero line and one difference per model; the band is relative to the ERA5 mean (-3 .. +2)
    assert len(bx.get_lines()) == len(nb["SOURCES"])
    x = bx.collections[0].get_paths()[0].vertices[:, 0]
    assert x.min() == pytest.approx(-3.0) and x.max() == pytest.approx(2.0)
    assert bx.get_xlim()[0] == pytest.approx(-bx.get_xlim()[1])
    # The inset: a map with the red box, inside the left panel, clear of every line and of the band edges
    assert isinstance(inset, GeoAxes)
    red = [p for p in inset.patches if isinstance(p, Rectangle) and mcolors.to_rgba(p.get_edgecolor()) == mcolors.to_rgba("red")]
    assert len(red) == 1 and red[0].get_width() == 10.0 and red[0].get_height() == 10.0
    curves = [(p, PLEV) for p in profiles.values()] + [(band[0], PLEV), (band[1], PLEV)]
    assert _inset_is_clear(ax, inset, curves)
    assert any("monthly means" in t.get_text() and "n = 33" in t.get_text() for t in fig.legends[0].get_texts())


def test_the_inset_makes_room_and_a_hopeless_case_is_refused(nb):
    """A line in the inset corner makes the x axis grow; with no step allowed the function raises instead of leaving the overlap."""
    fig, ax = plt.subplots(figsize=(5, 6))
    x, y = np.linspace(0.0, 100.0, 27), PLEV
    ax.plot(x[::-1], y)                              # high values at the top: the upper right corner
    ax.plot(np.full(27, 100.0), y)
    ax.set_ylim(1000.0, 100.0)
    ax.set_xlim(0.0, 100.0)
    inset = nb["add_box_inset"](ax, nb["BOXES"]["wpac"], "upper right", (0.4, 0.25), (60.0, 35.0))
    curves = [(np.full(27, 100.0), y)]
    with pytest.raises(RuntimeError):
        nb["clear_inset"](ax, inset, curves, "right", max_steps=0)
    assert nb["clear_inset"](ax, inset, curves, "right") > 0 and ax.get_xlim()[1] > 100.0 and _inset_is_clear(ax, inset, curves)


def test_saved_figures_are_24_bit_png(nb, tmp_path):
    """The PNG has the mode RGB (no alpha channel)."""
    from PIL import Image

    fig, ax = plt.subplots()
    ax.plot([0, 1], [0, 1])
    path = nb["save_figure"](fig, "x.png", str(tmp_path / "figs"), 50)
    assert Image.open(path).mode == "RGB"


def test_each_run_is_compared_with_era5_of_its_own_period(nb):
    """With ref_profiles (ERA5 of each run's period) the right panel shows every run minus its own reference, the title says so and the legend
    names the periods; the band stays relative to the ERA5 line of the left panel. Without ref_profiles every run is compared with that line."""
    profiles = _profiles(nb)
    band = (profiles["obs"] - 3.0, profiles["obs"] + 2.0)
    runs = [k for k in nb["SOURCES"] if k != "obs"]
    refs = {key: profiles["obs"] - 1.0 - 0.5 * i for i, key in enumerate(runs)}      # a different reference for every run
    spec = nb["VARIABLES"]["hur"]
    fig, _ = nb["plot_profile_pair"](nb["BOXES"]["atl"], "JJA", spec, PLEV, profiles, band=band, n_months=33, ref_profiles=refs)
    bx = fig.axes[1]
    curves = {mcolors.to_rgba(line.get_color()): line.get_xdata() for line in bx.get_lines()[: len(runs)]}
    # Loop over the runs: the line of the run's color is its profile minus its own reference
    for key in runs:
        assert np.allclose(curves[mcolors.to_rgba(nb["SOURCES"][key]["color"])], profiles[key] - refs[key]), key
    x = bx.collections[0].get_paths()[0].vertices[:, 0]
    assert x.min() == pytest.approx(-3.0) and x.max() == pytest.approx(2.0)
    assert bx.get_title(loc="left") == "(b) Model − ERA5 of the same period"
    texts = [t.get_text() for t in fig.legends[0].get_texts()]
    assert "ERA5 (2010-2020)" in texts and "3-km CTL (1995-2005)" in texts and "3-km TUNE (2019-08 to 2021-02)" in texts
    # Without ref_profiles: every run minus the ERA5 line, as before
    fig, _ = nb["plot_profile_pair"](nb["BOXES"]["atl"], "JJA", spec, PLEV, profiles, band=band, n_months=33)
    bx = fig.axes[1]
    curves = {mcolors.to_rgba(line.get_color()): line.get_xdata() for line in bx.get_lines()[: len(runs)]}
    for key in runs:
        assert np.allclose(curves[mcolors.to_rgba(nb["SOURCES"][key]["color"])], profiles[key] - profiles["obs"]), key
    assert bx.get_title(loc="left") == "(b) Model − ERA5"


def test_the_era5_reference_of_every_run_has_the_run_period(nb):
    """era5_climo of every run ends like its climatology (_<YYYYMM>_<YYYYMM>.nc); the ERA5 line and the band are 2010-2020."""
    sources = nb["SOURCES"]
    assert sources["obs"]["climo"].endswith("_201001_202012.nc") and tuple(nb["obs_years"]) == (2010, 2020)
    # Loop over the runs: same period tag
    for key, cfg in sources.items():
        if key != "obs":
            assert cfg["era5_climo"].startswith(nb["ERA5_CLIMO"]) and cfg["era5_climo"][-16:] == cfg["climo"][-16:], key
