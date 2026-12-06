"""
Tests of mcs_resolution/tracking/scream_cess2/gen_cess2_tracking_campaign.py: the guard that keeps a finished run from being written over, the runs
(p0k, p4k, p0k_healpix) and their templates (no job is submitted, no data of the study is needed).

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


def load(path):
    """A YAML file as a dictionary."""
    return yaml.safe_load(Path(path).read_text())


def test_template_differs_from_the_stats_config_as_run_only_where_documented():
    """The HEALPix template has the science settings of its run: only the keys that the generator sets and the path of the land mask (same file on CFS) differ."""
    template = load(gen.RUNS["p0k_healpix"]["template"])
    as_run = load(FOLDER / "as_run" / "campaign_201908_202103" / "config_mcs_tbpf_SCREAMv1-Cess2_latlon_template_stats201908_202103.yml")
    changed = {k for k in set(template) | set(as_run) if template.get(k) != as_run.get(k)}
    by_generator = {"startdate", "enddate", "root_path", "tracking_path_name", "run_idfeature", "run_tracksingle", "run_gettracks", "run_parallel",
                    "step_profile_dir"}
    assert changed - by_generator == {"landmask_filename"}
    assert template["area_method"] == "latlon" and template["landmask_filename"].startswith("/global/cfs/")


def test_the_conservative_p0k_template_is_the_p4k_template_with_the_p0k_paths():
    """P0K and P4K are remapped and tracked the same way: only the names of the files and the raw and map folders differ."""
    p0k, p4k = (load(gen.RUNS[run]["template"]) for run in ("p0k", "p4k"))
    assert {k for k in set(p0k) | set(p4k) if p0k.get(k) != p4k.get(k)} == {"databasename", "remap", "zarr_output_presets"}
    assert {k for k in p0k["remap"] if p0k["remap"][k] != p4k["remap"][k]} == {"input_path", "map_dir"}
    assert p0k["remap"]["input_path"] == "/pscratch/sd/w/wcmca1/SCREAMv1-cess2/run/1hi.INSTANT/" and p0k["databasename"] == "scream_cess2_p0k_"
    # the HEALPix mask keeps the file name of the HEALPix run, so the users of the mask find it under the same name
    assert p0k["zarr_output_presets"]["healpix"]["out_filebase"] == load(gen.RUNS["p0k_healpix"]["template"])["zarr_output_presets"]["healpix"]["out_filebase"]


def test_the_conservative_p0k_template_differs_from_the_healpix_one_only_in_the_input():
    """The science settings of the HEALPix run are kept: only the keys of the input (catalog or remapped files) differ."""
    conserve, healpix = (load(gen.RUNS[run]["template"]) for run in ("p0k", "p0k_healpix"))
    assert {k for k in set(conserve) | set(healpix) if conserve.get(k) != healpix.get(k)} == {
        "catalog_file", "catalog_params", "catalog_source", "clouddata_path", "clouddata_subdir_format", "databasename", "input_format",
        "olr_varname", "pcp_varname", "remap", "run_remap"}
    assert conserve["remap"]["default_method"] == "conserve" and conserve["run_remap"] is True


def test_the_runs_and_their_defaults():
    """p0k and p4k remap (an input folder), p0k_healpix reads the catalog and has no default root: it must be written to a new folder."""
    assert gen.RUNS["p0k"]["root_path"] == "/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs" and gen.RUNS["p0k"]["input_dir"].endswith("SCREAMv1-cess2/remap_0.1deg")
    assert gen.RUNS["p4k"]["input_dir"].endswith("SCREAMv1-cess2-P4K/remap_0.1deg") and gen.RUNS["p0k_healpix"]["input_dir"] is None
    assert gen.parse_args([]).run == "p0k"
    with pytest.raises(SystemExit):
        gen.parse_args(["--run", "p0k_healpix"])
    assert gen.parse_args(["--run", "p0k_healpix", "--root-path", "/new"]).template == gen.RUNS["p0k_healpix"]["template"]
