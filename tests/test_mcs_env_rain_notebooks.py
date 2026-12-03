"""Tests of the functions of the two notebooks that port Figs. 6-8 of Paccini et al. to this study:

* ``Notebooks/mcs_resolution/plot_mcs_env_bivariate_rain_land_ocean.ipynb`` (quintile cells of a moisture / buoyancy variable and omega, median lifetime rain);
* ``Notebooks/mcs_resolution/plot_mcs_env_conditional_rain_land_ocean.ipynb`` (median lifetime rain in fixed bins of an environment variable, IQR).

The cells tagged ``config`` / ``functions`` are run (no data are read) and the functions are called on synthetic initiation tables with known answers.
Besides the statistics, the tests check the layout choices of the 2026-12-02 review: square bivariate panels lettered in source order, sample sizes
"(n=33,986)" not bold, empty panels that name the missing variables (no omega500 instead of omega850), the sample-size figure, a figsize override,
sources commented out of SOURCES; for the conditional figures the omega850-only ascent selection, bold titles with the condition on a second line,
the shaded-observation option and the x limits that follow the data; since 2026-12-03 all conditional figures shade the observations and one
example keeps error bars for every source.

Run from the scream folder:  python -m pytest tests/test_mcs_env_rain_notebooks.py
"""

import json
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
import pytest

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

NOTEBOOKS = Path(__file__).resolve().parents[1] / "Notebooks" / "mcs_resolution"


def namespace(name):
    """The namespace after running the cells tagged 'config' and 'functions' of a notebook, in notebook order."""
    data = json.loads((NOTEBOOKS / f"{name}.ipynb").read_text())
    ns = {"__name__": name}
    for cell in data["cells"]:
        if cell["cell_type"] == "code" and {"config", "functions"} & set(cell.get("metadata", {}).get("tags", [])):
            exec(compile("".join(cell["source"]), name, "exec"), ns)
    return ns


@pytest.fixture(scope="module")
def bv():
    """Namespace of the bivariate notebook."""
    return namespace("plot_mcs_env_bivariate_rain_land_ocean")


@pytest.fixture(scope="module")
def cr():
    """Namespace of the conditional-rain notebook."""
    return namespace("plot_mcs_env_conditional_rain_land_ocean")


@pytest.fixture(autouse=True)
def restore_rcparams():
    """Every test leaves the matplotlib settings as it found them."""
    with matplotlib.rc_context():
        yield
    plt.close("all")


def initiation_table(n=2000, seed=0, variables=("q850", "omega850", "omega500", "BL_SUBSAT", "BL_CAPE", "prw")):
    """A synthetic initiation table: rain grows with q850 and with ascent (more negative omega), two surfaces."""
    rng = np.random.default_rng(seed)
    q = rng.uniform(8, 16, n)
    w = rng.uniform(-0.6, 0.2, n)
    table = pd.DataFrame({"period": "2010", "local_track": np.arange(n), "surface": np.where(np.arange(n) % 2 == 0, "Ocean", "Land"),
                          "q850": q, "omega850": w, "omega500": w * 1.2, "BL_SUBSAT": 14 - q * 0.6 + rng.normal(0, 0.3, n),
                          "BL_CAPE": q * 0.3 - 3, "prw": 30 + 2.5 * q})
    table["total_total_rain"] = 1e4 * (1 + 0.3 * (q - 8) - 3 * w) * rng.uniform(0.9, 1.1, n)
    table["total_total_volrain"] = 1e6 * (1 + 0.3 * (q - 8) - 3 * w) * rng.uniform(0.9, 1.1, n)
    return table[["period", "local_track", "surface", "total_total_rain", "total_total_volrain"] + list(variables)]


# ---------------------------------------------------------------------------------------------------------------------------------
# Bivariate notebook
# ---------------------------------------------------------------------------------------------------------------------------------
def test_quantile_grid_medians_counts_and_mask(bv):
    """Quintile cells hold the median rain of their tracks; counts add up; cells under MIN_COUNT are NaN; rain rises with q and with ascent."""
    df = initiation_table()
    median, count, n = bv["quantile_grid"](df, "q850", "omega850")
    assert median.shape == (5, 5) and count.sum() == n == len(df)
    # Independent check of one cell: the tracks of the top q quintile and the bottom omega quintile
    yq, xq = pd.qcut(df["q850"], 5, labels=False), pd.qcut(df["omega850"], 5, labels=False)
    assert bv["RAIN_VAR"] == "total_total_volrain"
    expected = df.loc[(yq == 4) & (xq == 0), bv["RAIN_VAR"]].median()
    assert median[4, 0] == pytest.approx(expected)
    assert median[4, 0] > median[0, 0] and median[4, 0] > median[4, 4]           # moistest + strongest ascent rains most
    small, count_small, _ = bv["quantile_grid"](df.iloc[:300], "q850", "omega850", min_count=20)
    assert np.isnan(small[count_small < 20]).all() and np.isfinite(small[count_small >= 20]).all()


def test_normalize_grid_uses_the_quantiles_of_the_source(bv):
    """Values are scaled between the 5th and 95th percentile of the finite cells and clipped to 0-1; NaN stays NaN; a flat grid gives 0.5."""
    grid = np.array([[1.0, 2.0, np.nan], [3.0, 4.0, 100.0]])
    out = bv["normalize_grid"](grid)
    lo, hi = np.quantile([1, 2, 3, 4, 100], [0.05, 0.95])
    assert out[0, 1] == pytest.approx((2 - lo) / (hi - lo)) and np.isnan(out[0, 2]) and out[1, 2] == 1.0 and out[0, 0] == 0.0
    assert np.all(bv["normalize_grid"](np.full((2, 2), 3.0)) == 0.5)


def bivariate_inputs(keys):
    """Synthetic initiation tables of the bivariate tests: 25 km without omega850, 100 km without q850 / omega850 / buoyancy, no GSMaP file."""
    init = {key: initiation_table(seed=i) for i, key in enumerate(keys)}
    init["25km"] = init["25km"].drop(columns=["omega850"])
    init["100km"] = init["100km"].drop(columns=["q850", "omega850", "BL_SUBSAT", "BL_CAPE"])
    init["gsmap"] = None
    return init


def visible_panels(fig):
    """The visible panel axes of a bivariate figure (not the colorbar), keyed by their bold left title."""
    return {ax.get_title(loc="left"): ax for ax in fig.axes if ax.get_visible() and ax.get_title(loc="left")}


def test_bivariate_panels_are_lettered_in_source_order_and_name_missing_variables(bv):
    """Letters follow SOURCES, column by column in two rows; titles bold, sample sizes '(n=1,000)' not bold; a source without a variable gets an
    empty panel naming it (25 km: no omega850, never omega500 instead; 100 km: both); the table has 25 cells per drawn source, all for omega850."""
    init = bivariate_inputs(bv["SOURCES"])
    fig, table = bv["plot_bivariate"](init, "qv850_omega850", "Ocean")
    panels = visible_panels(fig)
    expected = ["(a) IMERGv7", "(b) GSMaPv8", "(c) 3-km CTL", "(d) 3-km TUNE", "(e) 13-km CTL", "(f) 13-km TUNE", "(g) 25-km", "(h) 100-km"]
    assert sorted(panels) == expected
    # Column by column: (b) below (a) in the same column, (c) on top of the next column
    a, b, c = (panels[t].get_position() for t in expected[:3])
    assert a.x0 == pytest.approx(b.x0) and b.y0 < a.y0 and c.x0 > a.x0 and c.y0 == pytest.approx(a.y0)
    # Bold source titles; the sample size on the right, not bold, with a thousands separator
    obs = panels["(a) IMERGv7"]
    assert all(ax._left_title.get_fontweight() == "bold" for ax in panels.values())
    assert obs.get_title(loc="right") == "(n=1,000)" and obs._right_title.get_fontweight() == "normal"
    # Empty panels: the note names the missing variables; no sample size
    notes = {title: [t.get_text() for t in ax.texts] for title, ax in panels.items()}
    assert notes["(g) 25-km"] == ["no ω$_{850hPa}$"] and panels["(g) 25-km"].get_title(loc="right") == ""
    assert notes["(h) 100-km"] == ["no Qv$_{850hPa}$, no ω$_{850hPa}$"]
    assert notes["(b) GSMaPv8"] == ["no file"]
    # The table: 25 cells per drawn source, omega850 only
    drawn = {bv["SOURCES"][k]["label"] for k in ("obs", "3km_CTL", "3km_TUNE", "13km_CTL", "13km_TUNE")}
    assert table.groupby("source").size().eq(25).all() and set(table["source"]) == drawn and set(table["xvar"]) == {"omega850"}
    # Bold suptitle, larger than the panel titles
    assert fig._suptitle.get_fontweight() == "bold" and fig._suptitle.get_fontsize() == bv["FONTSIZE"] + 3


def test_bivariate_figures_use_one_omega_level_each(bv):
    """No figure mixes omega levels: x is one variable per figure, and the omega500 figure draws the 25-km run (it has omega500)."""
    assert all(isinstance(spec["x"], str) for spec in bv["FIGURES"].values())
    fig, table = bv["plot_bivariate"](bivariate_inputs(bv["SOURCES"]), "qv850_omega500", "Land")
    assert set(table["xvar"]) == {"omega500"} and "25-km" in set(table["source"])
    panels = visible_panels(fig)
    assert len(panels["(g) 25-km"].texts) == 0 and [t.get_text() for t in panels["(h) 100-km"].texts] == [r"no Qv$_{850hPa}$"]


def test_bivariate_panels_are_square_with_the_default_and_an_overridden_figsize(bv):
    """Default: the figure size follows PANEL_SIZE and the margins (panels PANEL_SIZE inches wide and high); figsize=... sets the size, panels stay square."""
    init = bivariate_inputs(bv["SOURCES"])
    m, side = bv["MARGINS_IN"], bv["PANEL_SIZE"]
    for figsize in (None, (16.0, 7.0), (10.0, 9.0)):
        fig, _ = bv["plot_bivariate"](init, "blsubsat_omega850", "Ocean", figsize=figsize)
        width, height = fig.get_size_inches()
        if figsize is None:
            assert (width, height) == pytest.approx((m["left"] + 4 * side + 3 * m["wgap"] + m["right"], m["bottom"] + 2 * side + m["hgap"] + m["top"]))
        else:
            assert (width, height) == pytest.approx(figsize)
        # Loop over the panels: width and height in inches are equal (and equal PANEL_SIZE for the default size)
        for ax in visible_panels(fig).values():
            box = ax.get_position()
            assert box.width * width == pytest.approx(box.height * height, rel=1e-3)
            if figsize is None:
                assert box.width * width == pytest.approx(side, rel=1e-3)
        plt.close(fig)
    with pytest.raises(ValueError):
        bv["figure_geometry"](4, figsize=(3.0, 2.0))


def test_bivariate_sample_size_figure_writes_counts_with_commas(bv):
    """kind='count': every cell of a drawn panel shows its count ('1,234'), the counts add up to n, quintile numbers 1-5 on the outer axes, no colorbar."""
    init = bivariate_inputs(bv["SOURCES"])
    init["obs"] = initiation_table(n=60000, seed=11)                      # about 1,200 ocean tracks per cell
    fig, table = bv["plot_bivariate"](init, "qv850_omega850", "Ocean", kind="count")
    panels = visible_panels(fig)
    obs = panels["(a) IMERGv7"]
    counts = table[table["source"] == "IMERGv7"].sort_values(["ybin", "xbin"])["count"].to_numpy()
    assert counts.sum() == 30000 and obs.get_title(loc="right") == "(n=30,000)"
    assert sorted(t.get_text() for t in obs.texts) == sorted(f"{c:,}" for c in counts) and any("," in t.get_text() for t in obs.texts)
    assert [t.get_text() for t in obs.get_yticklabels()] == ["1", "2", "3", "4", "5"]
    assert len(fig.axes) == 2 * 4                                         # the panels only: no colorbar axis
    assert "number of MCSs" in fig._suptitle.get_text()


def test_bivariate_without_some_sources(bv, monkeypatch):
    """A source commented out of SOURCES removes its panel; the letters close up and the figure shrinks to the columns needed."""
    sources = {k: v for k, v in bv["SOURCES"].items() if k not in ("25km", "100km")}
    monkeypatch.setitem(bv, "SOURCES", sources)
    init = {key: initiation_table(seed=i) for i, key in enumerate(sources)}
    fig, table = bv["plot_bivariate"](init, "blcape_omega850", "Land")
    assert sorted(visible_panels(fig)) == ["(a) IMERGv7", "(b) GSMaPv8", "(c) 3-km CTL", "(d) 3-km TUNE", "(e) 13-km CTL", "(f) 13-km TUNE"]
    m = bv["MARGINS_IN"]
    assert fig.get_size_inches()[0] == pytest.approx(m["left"] + 3 * bv["PANEL_SIZE"] + 2 * m["wgap"] + m["right"])
    assert set(table["source"]) == {v["label"] for v in sources.values()}
    # An odd number of sources: the empty slot of the last column stays hidden
    monkeypatch.setitem(bv, "SOURCES", {k: v for k, v in sources.items() if k != "13km_TUNE"})
    fig, _ = bv["plot_bivariate"](init, "blcape_omega850", "Land")
    assert len(visible_panels(fig)) == 5 and sum(ax.get_visible() for ax in fig.axes) == 5 + 1      # 5 panels + the colorbar


# ---------------------------------------------------------------------------------------------------------------------------------
# Conditional-rain notebook
# ---------------------------------------------------------------------------------------------------------------------------------
def test_binned_rain_statistics_and_minimum_count(cr):
    """Median and quartiles per fixed bin equal pandas on the tracks of the bin; bins under the minimum count are dropped; centres are the bin middles."""
    df = initiation_table()
    d = df.rename(columns={"q850": "x", cr["RAIN_VAR"]: "rain"})[["x", "rain"]]
    edges = np.arange(7.25, 16.26, 0.5)
    table = cr["binned_rain"](d, edges, min_count=25)
    inside = d[(d["x"] > 10.75) & (d["x"] <= 11.25)]
    row = table[np.isclose(table["center"], 11.0)].iloc[0]
    assert row["count"] == len(inside) and row["median"] == pytest.approx(inside["rain"].median())
    assert row["q25"] == pytest.approx(inside["rain"].quantile(0.25)) and row["q75"] == pytest.approx(inside["rain"].quantile(0.75))
    assert (table["count"] >= 25).all() and np.allclose(np.mod(table["center"] - 7.5, 0.5), 0)


def test_selection_by_omega850_only(cr):
    """The ascent constraint keeps the tracks with omega850 in the range; without omega850 the constrained selection is empty (no omega500 instead),
    the unconstrained one is not; a source without the variable is empty."""
    df = initiation_table()
    d = cr["select_tracks"](df, "q850", (-0.25, -0.02))
    assert list(d.columns) == ["x", "rain"] and len(d) == int(df["omega850"].between(-0.25, -0.02).sum())
    assert len(cr["select_tracks"](df.drop(columns=["omega850"]), "q850", (-0.25, -0.02))) == 0
    assert len(cr["select_tracks"](df.drop(columns=["omega850"]), "q850", None)) == len(df)
    assert len(cr["select_tracks"](df.drop(columns=["q850"]), "q850", None)) == 0
    assert cr["OMEGA_VAR"] == "omega850" and "OMEGA_VARS" not in cr


def test_tick_labels_are_thinned_bin_centres_at_a_round_spacing(cr):
    """At most MAX_TICK_LABELS labels, all of them bin centres at a round spacing, written without trailing zeros (also for 5 x 0.2 = 0.999...)."""
    expected = {"blsubsat": ["2", "4", "6", "8", "10", "12"], "blcape": ["-1", "0", "1", "2", "3", "4"],
                "qv850": ["8", "9", "10", "11", "12", "13", "14", "15", "16"], "tcwv": ["40", "44", "48", "52", "56", "60", "64", "68"]}
    for name, spec in cr["FIGURES"].items():
        positions, labels = cr["thinned_ticks"](spec["edges"])
        centres = 0.5 * (spec["edges"][1:] + spec["edges"][:-1])
        assert len(labels) <= cr["MAX_TICK_LABELS"] and all(np.isclose(centres, p).any() for p in positions)
        assert labels == expected[name], (name, labels)


def conditional_inputs(keys):
    """Synthetic initiation tables of the conditional tests: 25 km without omega850, 100 km without B_L,SUBSAT."""
    init = {key: initiation_table(seed=i) for i, key in enumerate(keys)}
    init["25km"] = init["25km"].drop(columns=["omega850"])
    init["100km"] = init["100km"].drop(columns=["BL_SUBSAT"])
    return init


def test_conditional_figure_sizes_titles_and_legend(cr):
    """12 x 6.25 inches (or figsize=...), all fonts FONT_SCALE x the paper's, bold titles (a)-(c) with the ascent condition on the second line of (b),
    the legend says interquartile range and gives the sample sizes with commas; x tick labels not rotated."""
    init = conditional_inputs(cr["SOURCES"])
    init["obs"] = initiation_table(n=10000, seed=12)                     # more than 1,000 ocean tracks in the ascent range
    fig, table = cr["plot_conditional"](init, "blsubsat", "Ocean", "ascent")
    assert tuple(fig.get_size_inches()) == pytest.approx((12, 6.25))
    ax_main, ax_top, ax_right = fig.axes[:3]
    titles = [ax.get_title(loc="left") for ax in (ax_top, ax_main, ax_right)]
    assert [t[:3] for t in titles] == ["(a)", "(b)", "(c)"]
    assert titles[1].count("\n") == 1 and titles[1].split("\n")[1].startswith("ascent: ") and "850hPa" in titles[1].split("\n")[1]
    assert all(ax._left_title.get_fontweight() == "bold" and ax._left_title.get_fontsize() == pytest.approx(11 * cr["FONT_SCALE"])
               for ax in (ax_top, ax_main, ax_right))
    assert ax_main.xaxis.label.get_fontsize() == pytest.approx(12 * cr["FONT_SCALE"])
    assert cr["RAIN_VAR"] == "total_total_volrain" and cr["RAIN_SCALE"] == 1e6 and ax_main.get_ylabel().endswith("(km$^3$)")
    legend = ax_main.get_legend()
    texts = [t.get_text() for t in legend.get_texts()]
    ocean = init["obs"][init["obs"]["surface"] == "Ocean"]
    expected = int(ocean["omega850"].between(-0.25, -0.02).sum())
    assert "interquartile" in legend.get_title().get_text() and texts[0] == f"IMERGv7 (n={expected:,})" and "," in texts[0] and expected >= 1000
    assert all(t.get_rotation() == 0 for t in ax_main.get_xticklabels())
    fig, _ = cr["plot_conditional"](init, "blsubsat", "Ocean", "allomega", figsize=(10, 5))
    assert tuple(fig.get_size_inches()) == pytest.approx((10, 5)) and "no ω constraint" in fig.axes[0].get_title(loc="left").split("\n")[1]


def test_conditional_ascent_figures_leave_out_sources_without_omega850(cr):
    """Ascent: the 25-km run (no omega850) is not drawn and the legend title names it; all MCSs: it is drawn. A source without the variable is never drawn."""
    init = conditional_inputs(cr["SOURCES"])
    fig, table = cr["plot_conditional"](init, "blsubsat", "Ocean", "ascent")
    assert "25-km" not in set(table["source"]) and "100-km" not in set(table["source"])
    assert "not shown" in fig.axes[0].get_legend().get_title().get_text() and "25-km" in fig.axes[0].get_legend().get_title().get_text()
    fig, table = cr["plot_conditional"](init, "blsubsat", "Ocean", "allomega")
    assert "25-km" in set(table["source"]) and "not shown" not in fig.axes[0].get_legend().get_title().get_text()
    assert "omega" not in table.columns


def test_conditional_obs_fill_style_puts_the_observations_under_the_model_bars(cr):
    """obs_style='fill': one shaded band per observation (IMERGv7 gray, GSMaPv8 silver, alpha 0.5) at the bottom, no error bars for them; the
    models keep error bars above the bands; the default style has error bars for every source; other styles are refused."""
    init = conditional_inputs(cr["SOURCES"])
    fig, table = cr["plot_conditional"](init, "blsubsat", "Land", "allomega", obs_style="fill")
    ax_main = fig.axes[0]
    bands = [c for c in ax_main.collections if type(c).__name__ in ("PolyCollection", "FillBetweenPolyCollection")]
    assert len(bands) == 2
    assert [matplotlib.colors.to_hex(b.get_facecolor()[0], keep_alpha=False) for b in bands] == [matplotlib.colors.to_hex(cr["OBS_FILL"][k]) for k in ("obs", "gsmap")]
    assert all(b.get_alpha() == cr["OBS_FILL_ALPHA"] == 0.5 and b.get_zorder() == 1 for b in bands)
    models = set(table["source"]) - {"IMERGv7", "GSMaPv8"}
    errorbars = ax_main.containers
    assert len(errorbars) == len(models) and all(eb.lines[0].get_zorder() > 1 for eb in errorbars)
    assert ax_main.get_axisbelow() is True
    fig, table = cr["plot_conditional"](init, "blsubsat", "Land", "allomega")
    assert len(fig.axes[0].containers) == table["source"].nunique() and not any(
        type(c).__name__ in ("PolyCollection", "FillBetweenPolyCollection") for c in fig.axes[0].collections)
    with pytest.raises(ValueError):
        cr["plot_conditional"](init, "blsubsat", "Land", "allomega", obs_style="shade")


def test_conditional_notebook_shades_the_observations_in_all_figures_but_one_example(cr):
    """Since 2026-12-03 every figure of the "Figures" section is drawn with OBS_STYLE = 'fill'; one figure (ERRORBAR_EXAMPLE, B_L,SUBSAT over the
    ocean without omega constraint) is drawn again at the end with error bars for every source ('bars'), saved as *_errorbars.png."""
    assert cr["OBS_STYLE"] == "fill"
    ex = cr["ERRORBAR_EXAMPLE"]
    assert ex == {"figure": "blsubsat", "constraint": "allomega", "surface": "Ocean"}
    assert ex["figure"] in cr["FIGURES"] and ex["constraint"] in cr["CONSTRAINTS"] and ex["surface"] in cr["SURFACES"]
    # The calls of the figure cells: the loop passes OBS_STYLE, the last cell 'bars'; the review cells of the fill style are gone
    cells = ["".join(c["source"]) for c in json.loads((NOTEBOOKS / "plot_mcs_env_conditional_rain_land_ocean.ipynb").read_text())["cells"] if c["cell_type"] == "code"]
    loop = [c for c in cells if "for figure in FIGURES:" in c]
    last = cells[-1]
    assert len(loop) == 1 and "obs_style=OBS_STYLE" in loop[0]
    assert "ERRORBAR_EXAMPLE" in last and "obs_style='bars'" in last and "_errorbars.png" in last
    assert not any("OBS_FILL_FIGURES" in c or "_obsfill" in c for c in cells)


def test_conditional_x_limits_follow_the_bins_with_data(cr, monkeypatch):
    """The x axis spans the bins with data in any drawn source plus half a bin on each side (not the whole range of the edges), and it shrinks
    when the sources with the widest range are commented out of SOURCES."""
    edges = cr["FIGURES"]["blsubsat"]["edges"]
    width = float(np.diff(edges).min())
    stats = {"a": pd.DataFrame({"center": [3.0, 3.5]}), "b": pd.DataFrame({"center": [5.0]}), "c": pd.DataFrame({"center": []})}
    assert cr["data_xlimits"](stats, edges) == pytest.approx((3.0 - width, 5.0 + width))
    assert cr["data_xlimits"]({"c": pd.DataFrame({"center": []})}, edges) == pytest.approx((edges[0] - width / 2, edges[-1] + width / 2))
    # A wide source (BL_SUBSAT shifted by +3 K) sets the upper limit; without it the axis ends at the others' last bin
    init = conditional_inputs(cr["SOURCES"])
    init["3km_CTL"] = init["3km_CTL"].assign(BL_SUBSAT=init["3km_CTL"]["BL_SUBSAT"] + 3.0)
    fig, table = cr["plot_conditional"](init, "blsubsat", "Ocean", "allomega")
    assert fig.axes[0].get_xlim() == pytest.approx((table["center"].min() - width, table["center"].max() + width))
    wide = fig.axes[0].get_xlim()
    # No tick label at the ends of the range (it would touch the tick labels of panel (c))
    ticks = fig.axes[0].get_xticks()
    assert len(ticks) >= 2 and all(wide[0] + width / 4 <= t <= wide[1] - width / 4 for t in ticks)
    monkeypatch.setitem(cr, "SOURCES", {k: v for k, v in cr["SOURCES"].items() if k != "3km_CTL"})
    fig, table = cr["plot_conditional"]({k: v for k, v in init.items() if k != "3km_CTL"}, "blsubsat", "Ocean", "allomega")
    assert fig.axes[0].get_xlim()[1] < wide[1] and fig.axes[0].get_xlim() == pytest.approx((table["center"].min() - width, table["center"].max() + width))
