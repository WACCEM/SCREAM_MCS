"""Test of the joint-KDE grid of ``Notebooks/mcs_resolution/plot_tropical_mcs_trackstats_all_sources.ipynb``: with ``cell_aspect=1`` every joint panel is square, and the rows do
not run into each other.

The plotting function is taken from the notebook source (no cell that reads data is run) and called on synthetic data.

Run from the scream folder:  python -m pytest tests/test_trackstats_notebook.py
"""

import ast
import json
import os
from pathlib import Path

import matplotlib
import numpy as np
import pytest

matplotlib.use("Agg")

import matplotlib as mpl  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import seaborn as sns  # noqa: E402
from matplotlib import gridspec, patheffects  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from scipy.stats import linregress  # noqa: E402

# The notebook under test (the environment variable lets another copy be tested)
NOTEBOOK = Path(os.environ.get("TRACKSTATS_NOTEBOOK", Path(__file__).resolve().parents[1] / "Notebooks" / "mcs_resolution" / "plot_tropical_mcs_trackstats_all_sources.ipynb"))
FUNCTIONS = ("truncate_colormap", "jointKDE_MxN")


@pytest.fixture(scope="module")
def nb():
    """A namespace with the two functions of the notebook and the few names that they use."""
    ns = {"np": np, "mpl": mpl, "plt": plt, "sns": sns, "gridspec": gridspec, "pe": patheffects, "Line2D": Line2D, "Patch": Patch, "linregress": linregress,
          "SOURCES": {"obs": {"label": "IMERGv7"}}, "REF_SOURCE": "obs", "SOURCE_COLORS": {"IMERGv7": "black", "model": "tomato"}}
    # Every function definition of the code cells with one of the names in FUNCTIONS
    for cell in json.loads(NOTEBOOK.read_text())["cells"]:
        if cell["cell_type"] != "code":
            continue
        source = "".join(cell["source"])
        if not any(f"def {name}(" in source for name in FUNCTIONS):
            continue
        for node in ast.parse(source).body:
            if isinstance(node, ast.FunctionDef) and node.name in FUNCTIONS:
                exec(compile(ast.Module(body=[node], type_ignores=[]), str(NOTEBOOK), "exec"), ns)
    assert set(FUNCTIONS) <= set(ns)
    return ns


@pytest.fixture(autouse=True)
def restore_matplotlib_settings():
    """jointKDE_MxN sets the global font size; restore the settings of matplotlib after every test."""
    with matplotlib.rc_context():
        yield


def grid_figure(nb, nrow, cell_aspect):
    """A grid like the grouped figures of the notebook (nrow x 4, x labels in every row, y labels in the first column) filled with synthetic data."""
    rng = np.random.default_rng(1)
    x, y = rng.normal(size=300), rng.normal(size=300)
    cell = {"obs": (x, y), "models": [("model", (x + 0.3, y))]}
    return nb["jointKDE_MxN"](nrow=nrow, ncol=4, data=[[cell] * 4 for _ in range(nrow)], cell_aspect=cell_aspect, hspace=0.18, gridsize=30,
                              suptitle="title", col_titles=list("abcd"), fontsize=11, figsize=(4.9 * 4, 4.4 * nrow), dpi=60,
                              xlabels=[["x label"] * 4 for _ in range(nrow)], ylabels=[["y label", "", "", ""] for _ in range(nrow)])


def joint_axes(fig):
    """The joint axes of the figure, row by row: of the three axes of a cell it is the one with grid lines in both directions and an x label."""
    return [ax for ax in fig.axes if ax.get_xlabel() == "x label"]


@pytest.mark.parametrize("nrow", [2, 4])
def test_cell_aspect_one_makes_square_joint_panels_that_do_not_collide(nb, nrow):
    """Width / height of every joint panel is 1 (in inches); the x label of a row ends above the marginal axes of the row below."""
    fig = grid_figure(nb, nrow, 1.0)
    width, height = fig.get_size_inches()
    axes = joint_axes(fig)
    assert len(axes) == 4 * nrow
    for ax in axes:
        box = ax.get_position()
        assert box.width * width / (box.height * height) == pytest.approx(1.0, abs=0.01)
    assert width == pytest.approx(19.6)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    # The axes are made cell by cell as (joint, top marginal, right marginal): compare the first column of neighboring rows
    for row in range(nrow - 1):
        upper = fig.axes[3 * 4 * row]
        marginal_below = fig.axes[3 * 4 * (row + 1) + 1]
        assert upper.get_tightbbox(renderer).y0 > marginal_below.get_window_extent(renderer).y1
    plt.close(fig)


def test_without_cell_aspect_the_figure_keeps_its_size(nb):
    """cell_aspect None: figsize is used as given (the panels are then wider than high)."""
    fig = grid_figure(nb, 2, None)
    assert np.allclose(fig.get_size_inches(), (19.6, 8.8))
    box = joint_axes(fig)[0].get_position()
    assert box.width * 19.6 / (box.height * 8.8) > 1.1
    plt.close(fig)
