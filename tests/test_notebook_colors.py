"""Tests that the evaluation notebooks take their source colors from one color dictionary and that the dictionaries agree.

Every notebook with the SCREAM / E3SM / OBS sources has a dictionary ``COLORS`` in its configuration cell, its ``SOURCES`` take their colors from it, and the colors of
the same source are the same in all notebooks (so a figure of one notebook can be read next to a figure of another). The two observations are grays: the reference
(IMERGv7, key ``obs``) black and GSMaPv8 (``gsmap``) dimgray in the line plots; in the box-whisker plots of the track-statistics notebook they are ``#696969`` and
``#b3b3b3`` (``BOX_COLORS``).

Run from the scream folder:  python -m pytest tests/test_notebook_colors.py
"""

import json
from pathlib import Path

import matplotlib.colors as mcolors
import pytest

NOTEBOOKS = Path(__file__).resolve().parents[1] / "Notebooks" / "mcs_resolution"
# notebook -> {key of its COLORS: the standard name of the source}
STANDARD = {
    "plot_tropical_mcs_trackstats_all_sources": {"obs": "obs", "gsmap": "gsmap", "scream3_ctl": "3km_ctl", "scream3_tune": "3km_tune", "scream13_ctl": "13km_ctl", "scream13_tune": "13km_tune",
                                                 "e3sm25": "25km", "e3sm100": "100km"},
    "plot_global_mcs_climo_rainmap_scream_e3sm_obs": {"obs": "obs", "gsmap": "gsmap", "scream3_ctl": "3km_ctl", "scream3_tune": "3km_tune", "scream13_ctl": "13km_ctl", "scream13_tune": "13km_tune",
                                                      "e3sm25": "25km", "e3sm100": "100km"},
    "plot_global_env_climo_scream_e3sm_obs": {"obs": "obs", "scream3_ctl": "3km_ctl", "scream3_tune": "3km_tune", "scream13_ctl": "13km_ctl", "scream13_tune": "13km_tune",
                                              "e3sm25": "25km", "e3sm100": "100km"},
    "plot_env_climo_profiles_scream_e3sm_obs": {"obs": "obs", "scream3_ctl": "3km_ctl", "scream3_tune": "3km_tune", "scream13_ctl": "13km_ctl", "scream13_tune": "13km_tune",
                                                "e3sm25": "25km", "e3sm100": "100km"},
    "analyze_mcs_env_composites_land_ocean": {"obs": "obs", "gsmap": "gsmap", "3km_CTL": "3km_ctl", "3km_TUNE": "3km_tune", "13km_CTL": "13km_ctl", "13km_TUNE": "13km_tune", "25km": "25km", "100km": "100km"},
    "plot_mcs_env_bivariate_rain_land_ocean": {"obs": "obs", "gsmap": "gsmap", "3km_CTL": "3km_ctl", "3km_TUNE": "3km_tune", "13km_CTL": "13km_ctl", "13km_TUNE": "13km_tune", "25km": "25km", "100km": "100km"},
    "plot_mcs_env_conditional_rain_land_ocean": {"obs": "obs", "gsmap": "gsmap", "3km_CTL": "3km_ctl", "3km_TUNE": "3km_tune", "13km_CTL": "13km_ctl", "13km_TUNE": "13km_tune", "25km": "25km", "100km": "100km"},
    "plot_mcs_heavyrain_sensitivity_e3sm": {"obs": "obs", "ne120": "25km", "ne30": "100km"},
}


def config_namespace(name):
    """The namespace after running the configuration cell of a notebook (the cell that says 'CONFIGURATION (the only cell to edit)')."""
    data = json.loads((NOTEBOOKS / f"{name}.ipynb").read_text())
    cells = [c for c in data["cells"] if c["cell_type"] == "code" and "CONFIGURATION (the only cell to edit)" in "".join(c["source"])]
    assert len(cells) == 1, name
    ns = {"__name__": "config"}
    exec(compile("".join(cells[0]["source"]), name, "exec"), ns)
    return ns


@pytest.fixture(scope="module")
def configs():
    """name -> configuration namespace of every notebook."""
    return {name: config_namespace(name) for name in STANDARD}


def test_every_notebook_has_a_dictionary_of_valid_colors_for_its_sources(configs):
    """COLORS has a valid matplotlib color for every key listed for the notebook, and the sources of the notebook take theirs from it."""
    for name, ns in configs.items():
        colors = ns["COLORS"]
        assert set(STANDARD[name]) <= set(colors) and all(mcolors.is_color_like(c) for c in colors.values()), name
        sources = ns.get("SOURCES") or {"obs": ns["OBS"], **ns["MODELS"]}
        for key, cfg in sources.items():
            assert cfg["color"] == colors[key], (name, key)


def test_the_same_source_has_the_same_color_in_every_notebook(configs):
    """Compared by the standard name of the source: the reference observation black, GSMaPv8 dimgray, and every simulation the same color in all notebooks."""
    by_standard = {}
    for name, ns in configs.items():
        for key, standard in STANDARD[name].items():
            by_standard.setdefault(standard, {})[name] = ns["COLORS"][key]
    for standard, per_notebook in by_standard.items():
        assert len(set(per_notebook.values())) == 1, (standard, per_notebook)
    assert set(by_standard["obs"].values()) == {"black"} and set(by_standard["gsmap"].values()) == {"dimgray"}
    # The colors of a pair of simulations are different, the pairs are different from each other
    palette = {s: next(iter(v.values())) for s, v in by_standard.items()}
    assert len(set(palette.values())) == len(palette)


def test_only_the_observations_have_other_grays_in_the_boxes_of_the_track_statistics_notebook(configs):
    """BOX_COLORS differs from COLORS only for the two observations (lighter grays, so that the median line shows); the label-keyed color dictionaries follow."""
    ns = configs["plot_tropical_mcs_trackstats_all_sources"]
    assert (ns["COLORS"]["obs"], ns["COLORS"]["gsmap"]) == ("black", "dimgray")
    assert (ns["BOX_COLORS"]["obs"], ns["BOX_COLORS"]["gsmap"]) == ("#696969", "#b3b3b3")
    assert {k for k in ns["COLORS"] if ns["COLORS"][k] != ns["BOX_COLORS"][k]} == {"obs", "gsmap"}
    assert (ns["SOURCE_COLORS"]["IMERGv7"], ns["SOURCE_COLORS"]["GSMaPv8"]) == ("black", "dimgray")
    assert (ns["SOURCE_COLORS_BOX"]["IMERGv7"], ns["SOURCE_COLORS_BOX"]["GSMaPv8"]) == ("#696969", "#b3b3b3")
    assert all(ns["SOURCE_COLORS"][label] == ns["SOURCE_COLORS_BOX"][label] for label in ns["SOURCE_ORDER"] if label not in ("IMERGv7", "GSMaPv8"))
