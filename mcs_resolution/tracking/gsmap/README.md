# GSMaPv8 MCS tracking (MergIR Tb + GSMaP V8 `hourlyPrecipRate`), 2010-2020

A second observational MCS data set of the resolution study: the 30-minute MergIR Tb of the IMERGv7 global MCS data set (V3) with GSMaP V8 satellite-only
precipitation, tracked with the **MCSMIP** MCS definition and, as far as possible, exactly the settings of the published V3 tracking. Input files:
[../../../regrid/mcs_global/gsmap](../../../regrid/mcs_global/gsmap/README.md).

| | |
|---|---|
| input | `/pscratch/sd/w/wcmca1/GSMaP/IR_GSMaP_Combined_V8/<year>/` |
| outputs | `/pscratch/sd/w/wcmca1/GSMaP/mcs_tbpf/<year>/` (`tracking/`, `stats/`, `stats/monthly/`, `mcstracking/<dates>/`, `profile/`); campaigns in `mcs_tbpf/campaign_<year>/` |
| across years | `mcs_tbpf/stats/` (links to the yearly final statistics + the combined Parquet files) and `mcs_tbpf/monthly/` (links to the monthly rain maps + the climatology) |
| code | PyFLEXTRKR-dev `perf-workflow` a73fd65, pinned worktree `/pscratch/sd/f/feng045/tbpf_code_a73fd65`; `runscripts/run_mcs_tbpf_unified.py` |

## Settings (config_mcs_tbpf_gsmapv8_mcsmip_template.yml)

The template is the unified-workflow IMERG global template of PyFLEXTRKR with the three science settings in which it differs from the published V3 config
(`/global/cfs/cdirs/wcm_shr/gsharing/MCS_Global/V3/MCSMIP/config_mcs_tbpf_imergv7_mcsmip.yml`) set back to V3:
`idclouds_minute: 30` (template 00), `pbc_extended_fraction: 0.5` (0.1) and `growth_method: bfs` (edt; V3 uses the code default bfs). So every threshold is that
of IMERGv7 (`heavy_rainrate_thresh` 10 mm/h, MCSMIP, 2010-2020 standard calendar). Monthly rain maps on, `trackpcp` off, statistics as row tables plus the dense netCDF.
The only other differences from V3 are paths, the workflow keys and `duration_range_auto_update: True` (as in the E3SM runs).

## Campaigns

`gen_gsmap_tracking_campaigns.py --years <y ...> [--submit]` writes one campaign per year with the PyFLEXTRKR generator of the pinned code: 12 monthly track
jobs (idfeature, tracksingle, gettracks; 1 node) and one stats job (4 nodes, `afterok`) that links and stitches the months and runs trackstats ... speed,
the dense netCDF and the rain maps over the year. The cloudid files are 30 minutes after the times in the input file names, so the months share the file at
00:30 of the first of the month (30-minute seam offset); **the year ends at (year+1)0101.0000, without the offset**, as in V3. With the stock offset the year
would include the 00:30 frame of the next year and write a one-hour rain map for that January.

```bash
cd /global/homes/f/feng045/program/scream/mcs_resolution/tracking/gsmap
PY=/global/common/software/m1867/python/pyflex26.3/bin/python
$PY gen_gsmap_tracking_campaigns.py --years 2011 2012 --submit
$PY gen_gsmap_tracking_campaigns.py --years 2010 --submit --jobs track201003 stats201001_201012      # resubmit (do not use skip_completed_steps)
$PY check_gsmap_tracking.py year --years 2010                      # outputs complete? statistics beside IMERG V3
$PY check_gsmap_tracking.py v3 --files '<root>/tracking/2010-01/cloudid_2010010*_003000.nc'     # Tb-only fields against V3
$PY finalize_gsmap_tree.py --years 2010 2011 ... 2020                # after all years: links + the next commands (Parquet, climatology)
```

## Tests before the production (2026-11-27)

* **Seams and year end** (30-31 December 2010 in two periods): the periods stitch (`--require-seams`; 77 robust MCS and 257 cloud tracks cross the inner seam), 48 pixel
  files from 00:30 of 30 December to 23:30 of 31 December, one rain map (December), no file of 2011 in the outputs.
* **Same cloud identification as V3:** at 10 times of January 2010, `tb` and `cloudtype` are identical to the V3 pixel files, and the clouds before
  precipitation-feature linking (`cloudnumber_orig`, `convcold_cloudnumber_orig`) are the same sets of pixels; only their numbers differ.
* **January 2010 (one node):** all step checks passed, 100 % of the entries have precipitation-feature statistics (the NaN rain of GSMaP is no problem for the speed step).
  idfeature 21 min (bfs with 0.5 padding; the edt template took about 6 min), the whole track job about 25 min, the other steps 9 min. 2,715 robust MCS (IMERG V3
  January 2010: 3,414); medians: lifetime 16 h (V3 15 h), precipitation-feature rain rate 5.0 mm/h (V3 4.75).

## Production (2026-11-27/28, m1867, regular)

143 jobs, all COMPLETED: 132 track jobs (21-32 min each, 1 node; 52.7 node-hours) and 11 stats jobs (40-48 min on 4 nodes; 31.2 node-hours): **84.0 node-hours**.
Outputs about 230 GB per year (2.5 TB in all). The 2010 pilot was checked before 2011-2020 were submitted.

**Checks** (`check_gsmap_tracking.py year`, all years): every step of every job "ok" in the step ledgers; one pixel file for every hour except 22 hours that
**IMERG V3 lacks too** (the shared MergIR Tb has more than 40 % missing there; PyFLEXTRKR skips the frame); 12 rain maps, final row tables and dense netCDF;
`v3` comparison identical at 31 times of 2010-2020 (10 of the January test, 21 of the production, among them the all-zero GSMaP hour 2018-03-11 22:00, whose MCS cloud shields continue; it has no precipitation feature).

| year | robust MCS GSMaPv8 / IMERG V3 | median lifetime [h] | median MCS duration [h] | median PF rain rate [mm/h] | MCS hours with a PF [%] |
|---|---|---|---|---|---|
| 2010 | 34,825 / 42,237 | 16 / 15 | 11 / 9 | 5.18 / 4.81 | 95.6 / 97.8 |
| 2011 | 33,409 / 41,188 | 17 / 15 | 11 / 10 | 5.08 / 4.76 | 95.6 / 97.9 |
| 2012 | 32,226 / 41,847 | 17 / 15 | 11 / 10 | 4.97 / 4.80 | 95.5 / 97.7 |
| 2013 | 33,627 / 41,831 | 17 / 16 | 11 / 10 | 5.06 / 4.84 | 95.5 / 97.6 |
| 2014 | 35,222 / 41,866 | 17 / 15 | 11 / 10 | 5.22 / 4.89 | 95.7 / 97.4 |
| 2015 | 35,452 / 41,078 | 16 / 15 | 11 / 10 | 5.37 / 4.95 | 96.2 / 97.6 |
| 2016 | 36,720 / 42,821 | 16 / 15 | 10 / 9 | 5.35 / 4.95 | 96.3 / 97.5 |
| 2017 | 38,308 / 44,411 | 16 / 15 | 10 / 10 | 5.25 / 4.90 | 96.5 / 97.7 |
| 2018 | 36,919 / 43,637 | 16 / 15 | 10 / 10 | 5.23 / 4.92 | 96.5 / 97.4 |
| 2019 | 36,450 / 42,566 | 16 / 16 | 10 / 10 | 5.27 / 4.92 | 96.4 / 97.5 |
| 2020 | 36,274 / 42,309 | 16 / 16 | 10 / 10 | 5.21 / 4.92 | 96.6 / 97.6 |

## Products across the years

| product | path under `/pscratch/sd/w/wcmca1/GSMaP/mcs_tbpf/` |
|---|---|
| combined track statistics (69 columns of all sources of the study) | `stats/mcs_tracks_final_combined_tropics_2010_2020.parquet` (279,854 tracks), `..._global_2010_2020.parquet`; the per-year track counts equal the yearly files filtered with the same box |
| rain-map climatology 2010-2020 (12 months, the variables of the IMERG climatology) | `monthly/mcs_rainmap_monthly_climo_201001_202012.nc` |

60S-60N area means of 2010-2020 over the cells that are valid in IMERGv7 (the rain-map notebook; IMERGv7 in parentheses): total precipitation 2.42
mm/day (3.06), MCS precipitation 1.46 (1.57), MCS share of the total 60.2 % (51.4 %), MCS cloud frequency 3.33 % (3.71 %). The total of GSMaPv8 is lower
at every latitude of the zonal mean, while its rain inside MCSs is close to that of IMERGv7, so its MCS share is higher. IMERG is gauge-adjusted and
`hourlyPrecipRate` is not; how much of the difference comes from that was not tested.

For the comparison, the IMERGv7 products of the same period (combined Parquet files, rain-map climatology) were made from the published V3 files; they are
on CFS beside the 2007-2017 files (`/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/mcs_global_v3/MCSMIP/`). The 2010-2017 rows of the Parquet files are those of the 2007-2017 files in all columns
except `local_track` (renumbered over the years of a file), and the same climatology command over 2007-2017 gives the 2007-2017 climatology on CFS.

## Copies on CFS and HPSS

The data that the evaluation notebooks read are on CFS in `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/mcs_global_gsmapv8/`, `mcs_rainhist/GSMaP/` and
`mcs_env/GSMaP/` (made by `publish_obs_data.py`, which also holds the file list of the IMERGv7 copy). Everything under `mcs_tbpf/<year>/` and
`campaign_<year>/` is in HPSS, one archive per year: `/home/f/feng045/GSMaP/mcs_tbpf/<year>.tar` (made by `hpss/hpss_gsmap_backup.py`, job
`hpss/slurm_hpss_gsmap.sbatch`). Locations, state of the archives and restore commands: [../../README.md](../../README.md), section 8.

## as_run

`as_run/campaign_<year>/`: copies of the config and job script of the statistics job of every year (2010 also: the same for one monthly track job, and
`submissions.jsonl`). The Sahel animation of `gsmap` reads these configs ([../../animation/sahel_sources.yaml](../../animation/sahel_sources.yaml)).

Tests of the CFS file lists and the HPSS plans: `tests/test_hpss_gsmap.py`.
