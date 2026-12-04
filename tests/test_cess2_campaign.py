"""
Tests of mcs_resolution/tracking/scream_cess2/gen_cess2_tracking_campaign.py: the guard that keeps a finished run from being written over, and the
template (no job is submitted, no data of the study is needed).

Run from the scream folder:  python -m pytest tests/test_cess2_campaign.py
"""
import importlib.util
from pathlib import Path

import pytest
import yaml

FOLDER = Path(__file__).resolve().parents[1] / "mcs_resolution" / "tracking" / "scream_cess2"
spec = importlib.util.spec_from_file_location("gen_cess2", FOLDER / "gen_cess2_tracking_campaign.py")
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)


def test_empty_and_new_roots_are_accepted(tmp_path):
    """No tracking folder, or a tracking folder without cloudid files: no objection."""
    gen.check_root(str(tmp_path / "new"))
    (tmp_path / "tracking" / "2019-08").mkdir(parents=True)
    gen.check_root(str(tmp_path))


def test_a_run_in_month_folders_is_refused_unless_single_jobs_are_asked_for(tmp_path):
    """The layout of the current run: refused, except with --jobs (repeat a job of that run)."""
    (tmp_path / "tracking" / "2019-08").mkdir(parents=True)
    (tmp_path / "tracking" / "2019-08" / "cloudid_20190803_000000.nc").touch()
    with pytest.raises(SystemExit, match="2019-08 holds the cloudid files"):
        gen.check_root(str(tmp_path))
    gen.check_root(str(tmp_path), jobs=["stats201908_202103"])


def test_the_layout_of_the_first_run_is_always_refused(tmp_path):
    """cloudid files directly in tracking/: the jobs of this script never belong to such a root."""
    (tmp_path / "tracking").mkdir()
    (tmp_path / "tracking" / "cloudid_20190803_000000.nc").touch()
    for jobs in (None, ["track201908"]):
        with pytest.raises(SystemExit, match="cloudid"):
            gen.check_root(str(tmp_path), jobs=jobs)


def test_template_differs_from_the_stats_config_as_run_only_where_documented():
    """The template has the science settings of the run: only the keys that the generator sets and the path of the land mask (same file on CFS) differ."""
    load = lambda path: yaml.safe_load(path.read_text())  # noqa: E731
    template = load(gen.DEFAULT_TEMPLATE)
    as_run = load(FOLDER / "as_run" / "campaign_201908_202103" / "config_mcs_tbpf_SCREAMv1-Cess2_latlon_template_stats201908_202103.yml")
    changed = {k for k in set(template) | set(as_run) if template.get(k) != as_run.get(k)}
    by_generator = {"startdate", "enddate", "root_path", "tracking_path_name", "run_idfeature", "run_tracksingle", "run_gettracks", "run_parallel",
                    "step_profile_dir"}
    assert changed - by_generator == {"landmask_filename"}
    assert template["area_method"] == "latlon" and template["landmask_filename"].startswith("/global/cfs/")
