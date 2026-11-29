"""Tests of the GSMaP HPSS backup (mcs_resolution/tracking/gsmap/hpss) and of the CFS file lists (publish_obs_data.py): nothing is sent to HPSS.

Run from the scream folder:  python -m pytest tests/test_hpss_gsmap.py
"""
import os
import sys
import time

GSMAP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'mcs_resolution', 'tracking', 'gsmap')
sys.path.insert(0, os.path.join(GSMAP, 'hpss'))
sys.path.insert(0, GSMAP)

import hpss_gsmap_backup as backup  # noqa: E402
import publish_obs_data as publish  # noqa: E402


def make_tracking_tree(root):
    """A small tracking tree: one real file per folder, a link to a file, a link to a folder, an empty folder; everything one hour old."""
    month = root / '2010' / 'tracking' / '2010-01'
    month.mkdir(parents=True)
    (month / 'cloudid_a.nc').write_bytes(b'abc')
    stitched = root / '2010' / 'tracking' / 'campaign_201001_201012'
    stitched.mkdir()
    (stitched / 'cloudid_a.nc').symlink_to(month / 'cloudid_a.nc')
    (root / '2010' / 'month_link').symlink_to(month)
    (root / 'campaign_2010' / 'logs').mkdir(parents=True)
    (root / 'campaign_2010' / 'jobs.json').write_text('{}')
    old = time.time() - 3600
    for path in [month / 'cloudid_a.nc', root / 'campaign_2010' / 'jobs.json']:
        os.utime(path, (old, old))


def test_tracking_plan_lists_files_once_and_keeps_links_for_the_manifest(tmp_path):
    """The real files of the year and its campaign folder are members; links (to a file, to a folder) are not followed; the empty folder is recorded."""
    make_tracking_tree(tmp_path)
    [plan] = backup.tracking_plans([2010], hpss_home='/hpss', root=str(tmp_path))
    assert plan.hpss_path == '/hpss/GSMaP/mcs_tbpf/2010.tar'
    assert sorted(plan.members) == ['2010/tracking/2010-01/cloudid_a.nc', 'campaign_2010/jobs.json']
    assert sorted(link for link, _ in plan.links) == ['2010/month_link', '2010/tracking/campaign_201001_201012/cloudid_a.nc']
    assert plan.empty_dirs == ['campaign_2010/logs']
    assert not plan.problems and not plan.skip and plan.bytes == 5 and plan.has_manifest


def test_missing_folder_is_a_problem_and_young_files_wait(tmp_path):
    """A year without its campaign folder is refused; a file written just now means the folder may still be written."""
    (tmp_path / '2011').mkdir()
    (tmp_path / '2011' / 'new.nc').write_bytes(b'x')
    [plan] = backup.tracking_plans([2011], hpss_home='/hpss', root=str(tmp_path))
    assert any('campaign_2011' in p for p in plan.problems)
    assert 'still being written' in plan.skip


def test_input_reports_go_with_the_full_period_only(tmp_path):
    """The archive of the run reports is made when all years are selected."""
    assert [p.hpss_path.rsplit('/', 1)[1] for p in backup.input_plans([2010], root=str(tmp_path))] == ['2010.tar']
    assert backup.input_plans(backup.YEARS, root=str(tmp_path))[-1].hpss_path.endswith('IR_GSMaP_Combined_V8/_reports.tar')


def test_listing_differences_reads_the_htar_format():
    """Members missing from the htar -t listing and extra ones are found; htar's own check file is ignored."""
    listing = ('HTAR: -rw-r-----  feng045/feng045          3 2026-11-27 14:00  2010/a.nc\n'
               'HTAR: -rw-r-----  feng045/feng045          4 2026-11-27 14:00  2010/c.nc\n'
               'HTAR: -rw-------  feng045/feng045        256 2026-11-28 18:00  /tmp/HTAR_CF_CHK_123_456\n'
               'HTAR: HTAR SUCCESSFUL\n')
    assert backup.listing_differences(listing, ['2010/a.nc', '2010/b.nc']) == (['2010/b.nc'], ['2010/c.nc'])


def test_cfs_lists_are_complete_and_share_no_destination(tmp_path, monkeypatch):
    """Both data sets: all destinations differ, none is a file of the 2007-2017 products, 132 monthly maps for GSMaPv8, 12 environment files each; the
    histogram files are taken from their folder without the temporary one."""
    # A made-up histogram folder, so that the test does not depend on files on pscratch
    for name in ('OBS_2010_2020', 'GSMaP'):
        for relative in (f'rainrate_hist_{name}_201001_202012.nc', 'partial/rainrate_hist_201001.nc', '_reports/run.csv', '_tmp/leftover.nc'):
            path = tmp_path / name / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'x')
    monkeypatch.setattr(publish, 'RAINHIST', str(tmp_path))
    lists = {name: [d for _, d in publish.files_of(name)] for name in publish.DATASETS}
    everything = lists['imergv7'] + lists['gsmapv8']
    assert len(set(everything)) == len(everything)
    assert not any('2007_2017' in d or '200701_201712' in d or '_tmp' in d for d in everything)
    assert sum(d.startswith('mcs_global_gsmapv8/MCSMIP/monthly/mcs_rainmap_20') for d in lists['gsmapv8']) == 132
    for name, destinations in lists.items():
        assert sum(d.startswith('mcs_env/') for d in destinations) == 12, name
        assert sum(d.startswith('mcs_rainhist/') for d in destinations) == 3, name
