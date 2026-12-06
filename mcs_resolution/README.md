# MCS resolution-sensitivity study: SCREAM 3 km and 13 km, E3SM 25 km and 100 km, and the IMERGv7 and GSMaPv8 observations

This folder holds the **setup of the MCS tracking** of all data sets of the study ([tracking/](tracking)) and the **Sahel MCS animations**
([animation/](animation)). This page also lists where everything else of the study is. State of the files described here: 2026-12-03 (the 3-km TUNE tracking was re-run on 2026-12-02/03 with the lat-lon pixel area: section 3).

Contents: [Data sets](#1-data-sets) · [Which files made and describe each data set](#2-config-code-and-statistics-of-each-data-set) ·
[Differences between the data sets](#3-differences-between-the-data-sets) · [Inventory of scripts and folders](#4-inventory-of-scripts-and-folders) ·
[Running the tracking again](#5-running-the-tracking-again) · [Sahel animations](#6-sahel-mcs-animations) · [Data at risk and open items](#7-data-at-risk-and-open-items) · [Observations on CFS and HPSS](#8-observations-2010-2020-data-on-cfs-and-hpss)

## 1. Data sets

The key is the one used in `Notebooks/mcs_resolution/plot_tropical_mcs_trackstats_all_sources.ipynb` and in the animation tools.

| key | label | model / data | tracked period | years in the analysis files |
|---|---|---|---|---|
| `obs` | IMERGv7 | GPM MergedIR Tb + IMERG V07B (global MCS V3, MCSMIP) | 1998-2025 (yearly) | 2010-2020 (2007-2017 until 2026-11-28) |
| `gsmap` | GSMaPv8 | the same MergedIR Tb + GSMaP V8 `hourlyPrecipRate` (MCSMIP, tracked for this study) | 2010-2020 (yearly) | 2010-2020 |
| `scream3_ctl` | 3-km CTL | SCREAM decadal ne1024 | 1995-2005 (yearly) | 1995-2005 |
| `scream3_tune` | 3-km TUNE | SCREAMv1 Cess2 | 2019-08-03 to 2021-03-05 (one run) | 2019-2021 |
| `scream13_ctl` | 13-km CTL | SCREAM decadal ne256, run `01` | 1995-2005 (yearly) | 1995-2005 |
| `scream13_tune` | 13-km TUNE | SCREAM decadal ne256, run `03` | 1995-2005 (yearly) | 1995-2005 |
| `e3sm25` | 25-km | E3SM ne120 | 2009-2011 (yearly) | 2009-2011 |
| `e3sm100` | 100-km | E3SM ne30 | 2009-2020 (yearly) | 2009-2020 |

All data sets are tracked on a 0.1 x 0.1 degree lat-lon grid with hourly Tb and precipitation.

## 2. Config, code and statistics of each data set

### Tracking inputs, configs and code

| key | input data | tracking config (the record of the run) | PyFLEXTRKR code that ran |
|---|---|---|---|
| `obs` | `/pscratch/sd/w/wcmca1/GPM/IR_IMERG_Combined_V07B/<year>/` | `/global/cfs/cdirs/wcm_shr/gsharing/MCS_Global/V3/MCSMIP/config_mcs_tbpf_imergv7_mcsmip.yml` (published with the data; saved with the 2024 dates) | old workflow; the commit is not recorded in this repository |
| `gsmap` | `/pscratch/sd/w/wcmca1/GSMaP/IR_GSMaP_Combined_V8/<year>/` ([../regrid/mcs_global/gsmap](../regrid/mcs_global/gsmap/README.md); HPSS: section 8) | `tracking/gsmap/as_run/campaign_<year>/` (template: `tracking/gsmap/config_mcs_tbpf_gsmapv8_mcsmip_template.yml`; the science settings of V3) | `run_mcs_tbpf_unified.py` of the pinned worktree `tbpf_code_a73fd65` ([tracking/gsmap](tracking/gsmap/README.md)) |
| `scream3_ctl` | `/global/cfs/cdirs/e3smdata/simulations/scream-decadal/MCS/input4tracking/ne1024/` | `tracking/obs_scream_decadal/as_run/config_mcs_tbpf_SCREAM_decadal_<year>.yml` | `runscripts/run_mcs_tbpf_mcsmip.py` of the working copy of PyFLEXTRKR-dev (no pinned commit); logs of 2026-06-07 and 06-08 |
| `scream3_tune` | `/pscratch/sd/w/wcmca1/SCREAMv1-cess2/healpix/SCREAMv1_1H_zoom9_20190801_20210306.zarr` (HEALPix catalog `scream_cess2` of `hackathon/catalog/NERSC/main.yaml`, zoom 9, 1H). **A complete copy of the store is on CFS:** `/global/cfs/cdirs/wcm_shr/SCREAMv1-cess2/SCREAMv1_1H_zoom9_20190801_20210306.zarr` (section 7) | `tracking/scream_cess2/as_run/campaign_201908_202103/` (template `tracking/scream_cess2/config_mcs_tbpf_SCREAMv1-Cess2_latlon_template.yml`; the re-run of 2026-12-02/03 with `area_method: latlon`) | `run_mcs_tbpf_unified.py` of the pinned worktree `tbpf_code_a73fd65`, campaign made by `tracking/scream_cess2/gen_cess2_tracking_campaign.py`. The first tracking (`config_mcs_tbpf_SCREAMv1-Cess2.yml`, `..._rows.yml`; fixed pixel area) is archived (section 3) |
| `scream13_ctl` | `.../input4tracking/ne256/01/` | `.../as_run/config_mcs_tbpf_SCREAM_ne256_ctl_<year>.yml` | as `scream3_ctl`; logs of 2026-06-09 to 06-11 |
| `scream13_tune` | `.../input4tracking/ne256/03/` | `.../as_run/config_mcs_tbpf_SCREAM_ne256_tune_<year>.yml` | as `scream3_ctl`; logs of 2026-06-11 to 06-13 |
| `e3sm25` | `/pscratch/sd/f/feng045/E3SM_polun/ne120_remap_0.1deg/olr_pcp/` | `tracking/e3sm/as_run/ne120_hr10/` (idfeature to identifymcs) and `.../ne120_hr2p0/campaign_<year>/` (matchpf onward) | 10 mm/h campaigns: `tbpf_perf_code` (2009; commit 1e7d2c4), `tbpf_code_a4b8ad8` (2010, 2011). 2 mm/h: `tbpf_code_38ae5d1` |
| `e3sm100` | `/pscratch/sd/f/feng045/E3SM_polun/ne30_remap_0.1deg/olr_pcp/` | `.../ne30_hr10/` and `.../ne30_hr2p0/campaign_<year>/` | 10 mm/h: `tbpf_code_a4b8ad8`; `tbpf_code_ece05b2` for the February tracking job and the statistics job of 2012, 2016, 2020 (`calendar: noleap`). 2 mm/h: `tbpf_code_38ae5d1` |

The pinned worktrees are in `/pscratch/sd/f/feng045/`.

* **OBS: the IMERG template of this repository did not make the V3 data.** `config_mcs_tbpf_IMERGv7_mcsmip_template.yml` (and the 1998-2024 configs
  made from it) has `idclouds_minute: 00`, `duration_range: [2, 100]`, `pbc_extended_fraction: 0.2`. The published V3 config has `30`, `[2, 400]`, `0.5`,
  and the V3 pixel files are stamped hh:30. The combined OBS Parquet of the notebooks is the V3 run too: its times are hh:30, its 2010 global file has
  exactly the 41,967 tracks that pass the region filter out of the 42,237 of the V3 yearly file (the other 270 have a mean longitude beyond 180 degrees),
  and all 258 tracks that start over the Sahel in August 2010 are identical. **Use the V3 config.**
* **E3SM was not set up from `e3sm_polun/tracking`.** That folder belongs to the earlier study of the native 1 degree `E3SM_CTL` run and 1 degree IMERG.
  The 0.1 degree runs were made by `PyFLEXTRKR-dev/config/generate_tbpf_mcstracking_scripts.py` (10 mm/h) and then
  `tracking/e3sm/gen_heavyrain_sensitivity.py --production` (2 mm/h). From `e3sm_polun`, only the input remapping (`regrid/`) belongs to this study.

### Pixel files and track statistics

In a pixel-level file `mcstrack_*.nc` the mask `cloudtracknumber` has the value N over the MCS of **row N-1 of the yearly final statistics file of the same
run**. The combined Parquet files renumber the tracks, so they cannot be used with the pixel files. The pairs below passed the pairing check of the
animation tools (`animation/sahel_common.py`) for one week each.

| key | pixel-level files | yearly final statistics | combined Parquet of the notebooks (tropics and global) |
|---|---|---|---|
| `obs` | `.../MCS_Global/V3/MCSMIP/mcstracking_mcsmip/<dates>/` (CFS) | `.../MCSMIP/stats_mcsmip/mcsmip_mcs_tracks_final_<dates>.nc` (dense netCDF) | `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/mcs_global_v3/MCSMIP/stats/` (2010-2020; the 2007-2017 files are there too) |
| `gsmap` | `/pscratch/sd/w/wcmca1/GSMaP/mcs_tbpf/<year>/mcstracking/<dates>/` | `.../GSMaP/mcs_tbpf/<year>/stats/mcs_tracks_final_<dates>.nc` (dense netCDF; also row tables) | `.../SCREAM-decadal/mcs_global_gsmapv8/MCSMIP/stats/` |
| `scream3_ctl` | `/pscratch/sd/w/wcmca1/SCREAM-decadal/mcs_tbpf/ne1024/<year>/mcstracking/<dates>/` | `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/ne1024/stats/` (dense netCDF) | same folder |
| `scream3_tune` | `/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs/mcstracking/20190803.0000_20210306.0000/` | `/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs/stats/mcs_tracks_final_20190803.0000_20210306.0000.rows` (row tables; dense netCDF `.nc` beside it). CFS: `/global/cfs/cdirs/m1867/zfeng/E3SM/SCREAMv1/cess2/global/mcs/stats/` (monthly rain maps: `.../mcs/monthly/`; in place since 2026-12-03, identical to scratch by checksum) | `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/cess2/stats/` (the same files are in the CFS folder of the statistics) |
| `scream13_ctl` | `.../mcs_tbpf/ne256/ctl/<year>/mcstracking/<dates>/` | `.../SCREAM-decadal/ne256/ctl/stats/` (dense netCDF) | same folder |
| `scream13_tune` | `.../mcs_tbpf/ne256/tune/<year>/mcstracking/<dates>/` | `.../SCREAM-decadal/ne256/tune/stats/` (dense netCDF) | same folder |
| `e3sm25` | `.../E3SM_polun/ne120_remap_0.1deg/mcs_tbpf_hr2p0/<year>/mcstracking/<dates>/` | `.../mcs_tbpf_hr2p0/<year>/stats/` (row tables and dense netCDF; CFS copy in `m1867/zfeng/E3SM_polun/.../mcs_tbpf_hr2p0/stats/`) | CFS folder of the copy |
| `e3sm100` | `.../ne30_remap_0.1deg/mcs_tbpf_hr2p0/<year>/mcstracking/<dates>/` | as `e3sm25` | as `e3sm25` |

`<dates>` is `YYYY0101.0000_<YYYY+1>0101.0000`. SCREAM and OBS statistics are the dense netCDF files of the old workflow; E3SM uses row tables
(`stats_format: rows`, [PyFLEXTRKR docs](https://github.com/WACCEM/PyFLEXTRKR-dev/blob/perf-workflow/docs/rowstats.md)). `scripts/combine_filter_mcs_trackstats.py`
reads both and writes the combined Parquet files with the same 69 columns (Step 2c of the [main README](../README.md)).

The SCREAM pixel folders are not the `root_path` of the decadal configs (`/pscratch/sd/f/feng045/SCREAM-decadal/...`): give plotting tools the pixel
folder and the statistics file explicitly, as `animation/sahel_sources.yaml` does.

## 3. Differences between the data sets

Compared with one config per data set. The same in all: `cloudtb_core/cold/warm` 225 / 241 / 261 K, `area_thresh` 800 km2, `mincoldcorepix` 4,
`othresh` 0.5, `timegap` 3.1 h, `mcs_tb_area_thresh` 40,000 km2, `mcs_tb_duration_thresh` 4 h, `mcs_pf_durationthresh` 4 h, `mcs_pf_gap` 1,
`mcs_pf_majoraxis_for_lifetime` 20 km, `pf_rr_thres` 2 mm/h, `pixel_radius` 10 km.

| setting | OBS (V3) | 3-km CTL | 3-km TUNE | 13-km CTL / TUNE | 25 / 100-km |
|---|---|---|---|---|---|
| **`heavy_rainrate_thresh` [mm/h]** | 10 | 10 | 10 | 10 | **2.0** |
| `geolimits` (latitude) | 60 | 65 | 60 | 65 | 60 |
| `area_method` | `latlon` | `latlon` | `latlon` (re-run of 2026-12; the first tracking: not set = `fixed`) | `latlon` | `latlon` |
| `pbc_extended_fraction` | 0.5 | 0.2 | 0.25 | 0.2 | 0.1 |
| `duration_range` [time steps] | 2-400 | 2-100, `duration_range_auto_update` | 2-650, auto update | 2-100, auto update | 2-400, auto update |
| Tb | `Tb` | from OLR `LW_flux_up_at_model_top` | from OLR `rlut` | from OLR `LW_flux_up_at_model_top` | from OLR `FLUT` |
| precipitation | `precipitation` | `precip_total_surf_mass_flux` | `pr` | `precip_total_surf_mass_flux` | `PRECT` |
| other keys only here | `idclouds_hourly: 1`, `idclouds_minute: 30` | | `calendar: standard` (see below) | | `core_operator: lt`, `growth_method: edt`, `calendar` (see below) |

* **GSMaPv8** (`gsmap`) has the settings of the column OBS (V3); only the precipitation input differs ([tracking/gsmap](tracking/gsmap/README.md)).
* **E3SM threshold.** `heavy_rainrate_thresh` is 2.0 mm/h for E3SM and 10 mm/h for OBS and SCREAM: at 10 mm/h the coarse E3SM runs have very few MCSs
  (sensitivity tests: Step 2e of the [main README](../README.md), `Notebooks/mcs_resolution/plot_mcs_heavyrain_sensitivity_e3sm.ipynb`). The 10 mm/h E3SM outputs
  (`mcs_tbpf/`) still exist next to the 2 mm/h ones (`mcs_tbpf_hr2p0/`). The notebooks use 2 mm/h.
* **Calendar.** The model runs have no 29 February. E3SM 2012, 2016 and 2020 were tracked with `calendar: noleap`, without which tracks are cut at 1 March.
  The SCREAM decadal runs used the old workflow, which has no such key; whether their tracks are cut at 1 March of 1996, 2000 and 2004 has not been checked.
  The 3-km TUNE re-run kept `calendar: standard`, the behavior of its first tracking: its tracks are cut at 1 March 2020.
* **3-km TUNE: tracking re-run of 2026-12 with the lat-lon pixel area.** The first Cess2 tracking had no `area_method`, so PyFLEXTRKR used `fixed`: every
  0.1 degree pixel counted as 100 km2 (`pixel_radius` squared), while the other data sets use its true area, 123.6 cos(lat) km2. It was found on 2026-12-02
  from `total_volrain` = 100 x `total_rain` exactly. The pixel area enters the minimum cloud area, the cold-cloud-shield area (the 40,000 km2 MCS threshold),
  the PF areas and the rain-volume threshold of the robust MCSs. The whole tracking was run again (2019-08-03 to 2021-03-06: 20 monthly track jobs and one
  4-node statistics job, `tracking/scream_cess2/gen_cess2_tracking_campaign.py`) with the same input, thresholds and calendar. First tracking -> re-run:
  robust MCSs 79,370 -> 90,752; median lifetime 14 -> 13 h; median largest cold-cloud area 153,000 -> 158,800 km2; median of
  `total_volrain / total_rain / (123.64 cos(meanlat))` 0.827 -> 1.000. The tropics Parquet has 65,037 tracks, the global one 90,114.
  Checks: `tracking/scream_cess2/check_cess2_latlon_rerun.py` (subcommands `tb`, `tracks`, `run`).
  **The first tracking is archived, nothing was deleted:** its whole tree (pixel files, statistics, monthly and HEALPix maps, mask zarr, 1 degree files) is
  `/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs_archive_20261202_fixed_area/`. The HPSS zstash archive `/home/f/feng045/SCREAMv1-cess2` holds all its pixel files
  (with the zarr), tracking folders and 1 degree files; its statistics folder (65 files, 19 of them made after the update of 2026-11-25) is added under its new
  name `mcs_archive_20261202_fixed_area/stats/` by the update of 2026-12-03 (below); its CFS copies are in `archive_20261202_fixed_area/` folders next to the new
  ones (`SCREAM-decadal/cess2/`, `mcs_rainhist/`, `mcs_env/`, `figures_resolution/`).
  **HPSS copies of the re-run (2026-12-03):** (1) `/home/f/feng045/SCREAMv1-cess2_mcs_latlon`, a separate zstash archive of `mcs/` alone as it was at 09:31
  (59,449 files, 27,840 links; job 62515607, index read back, zstash check of all members, samples identical); (2) the long-lived archive
  `/home/f/feng045/SCREAMv1-cess2` (zstash root `/pscratch/sd/w/wcmca1/SCREAMv1-cess2`) updated with the whole `mcs/` tree, including
  `mcs/derived_products/` (environment `mcs_env_3km_TUNE/`, rain-rate histograms `mcs_rainhist_3km_TUNE/`, the Sahel movie and contact sheet) and the rain-map
  climatology in `mcs/stats/monthly/` (job 62537405, `tracking/scream_cess2/hpss/slurm_zstash_cess2_update.sbatch`; done 2026-12-03 21:32: 59,548 files and 27,840 links in tars 0000af .. 0000b1, all read back by zstash check). In archive (2) the first
  tracking keeps tars 000000 .. 0000ae under the same names `mcs/...`; zstash extract takes the newest tar for a name stored twice, but 41,831 names exist only in
  the first run: after an extract of `"mcs/*"` delete the names of `mcs/hpss_first_run_only_names_20261203.txt` (`mcs/README_hpss_restore.txt`).

## 4. Inventory of scripts and folders

Paths are relative to the `scream` repository unless they start with `/`.

### Tracking setup (this folder)

| folder / file | content |
|---|---|
| `tracking/obs_scream_decadal/` | `config_mcs_tbpf_{IMERGv7_mcsmip,SCREAM_decadal,SCREAM_ne256_ctl,SCREAM_ne256_tune}_template.yml`, the 4 `slurm_mcs_*_template.sh`, `gen_scream_tracking_scripts.py`, `gen_imerg_tracking_scripts.py` |
| | `gen_{scream,imerg}_mcs_monthly_stats_taskfarmer.py` (monthly MCS rain maps), `slurm_zstash_to_hpss.sh`, `config_mcs_SCREAM_decadal_HsiYen.yml` (config of Hsi-Yen Ma) |
| `tracking/obs_scream_decadal/as_run/` | frozen record: per-year configs and job scripts (git-ignored), TaskFarmer task lists and job scripts, `logs/` (git-ignored). Contents are unchanged, so they still name the old folder `tracking_decadal/`. No per-year IMERG job scripts were kept |
| `tracking/obs_scream_decadal/jobs/` | where the generators write from now on (git-ignored) |
| `tracking/scream_cess2/` | the re-run of 2026-12: `config_mcs_tbpf_SCREAMv1-Cess2_latlon_template.yml`, `gen_cess2_tracking_campaign.py`, `check_cess2_latlon_rerun.py`, `as_run/campaign_201908_202103/` (configs, job scripts, `jobs.json`, `submissions.jsonl`), `hpss/slurm_zstash_cess2_latlon.sbatch` (HPSS: the new tree as a separate archive), `hpss/slurm_zstash_cess2_update.sbatch` (HPSS: zstash update of the long-lived archive `/home/f/feng045/SCREAMv1-cess2` with the new tree, its `derived_products/` and the first run's statistics). The first tracking: `config_mcs_tbpf_SCREAMv1-Cess2.yml` and `..._rows.yml`, `slurm_SCREAM-Cess2_global.sh`, `..._global_dask.sh`, `..._stats_rerun.sh`. `rebuild_zarr_metadata.py` (input store, section 7) |
| `tracking/e3sm/` | `gen_heavyrain_sensitivity.py` (2 mm/h production and sensitivity runs), `finalize_production_tree.py` (cross-year links) |
| `tracking/e3sm/templates/` | **copies**: `config_mcs_tbpf_e3sm_0p1deg_template.yml`, `slurm_tbpf_mcstracking_{track,stats_multinode}.sh` (from `PyFLEXTRKR-dev/config/` at 38ae5d1; the campaigns ran with the version of their pinned code) and `config_mcs_tbpf_e3sm_ne30_0p1deg_template.yml` (it existed only on pscratch) |
| `tracking/e3sm/as_run/` | **copies** from pscratch. `*_hr10/campaign_<year>/`: `jobs.json`, `submissions.jsonl`, statistics config and job script (one monthly tracking job as example in 2010). `*_hr2p0/campaign_<year>/`: config and job script |

Until 2026-11-25 these files were in `tracking_decadal/`, `tracking/` (Cess2) and `tracking_e3sm/` (the two E3SM scripts). Older documents
(`docs/PLAN_*.md`, `HANDOFF_*.md`) use the old paths.

### Related tracking code that stayed where it was

| location | content |
|---|---|
| `/global/homes/f/feng045/program/PyFLEXTRKR-dev` | tracking package: `runscripts/run_mcs_tbpf_unified.py` (new workflow), `runscripts/run_mcs_tbpf_mcsmip.py` (old), `config/generate_tbpf_mcstracking_scripts.py` (campaign generator), [docs/tbpf_mcs_workflow.md](https://github.com/WACCEM/PyFLEXTRKR-dev/blob/perf-workflow/docs/tbpf_mcs_workflow.md) |
| `/global/homes/f/feng045/program/e3sm_polun/regrid` | E3SM input: remapping of ne120 / ne30 OLR and precipitation to 0.1 degree (`docs/regrid_e3sm.md` of that repository) |
| `/global/homes/f/feng045/program/e3sm_polun/tracking` | **not part of this study** (native 1 degree `E3SM_CTL` and 1 degree IMERG) |
| `tracking/` | cell tracking, CONUS radar MCS tracking and the 1-year SCREAM Cess (DYAMOND-era) configs: other projects |
| `tracking_e3sm/hpss_e3sm_*` | HPSS backup and restore of the E3SM outputs (`docs/hpss_e3sm.md`) |

The SCREAM decadal input files (remapped to 0.1 degree) were made by Hsi-Yen Ma (see the main README).

### Post-processing and analysis

| location | content |
|---|---|
| `scripts/combine_filter_mcs_trackstats.py` | yearly statistics (dense netCDF or row tables) -> one Parquet file per region |
| `tracking/gsmap/publish_obs_data.py` | copies the 2010-2020 data of the two observations to CFS and checks the copy (section 8) |
| `tracking/gsmap/hpss/` | HPSS backup of the GSMaPv8 data and of the analysis data of both observations (section 8) |
| `tracking/obs_scream_decadal/gen_*_taskfarmer.py` + `scripts/run_mcs_monthly_rainmap_latlon.sh` | monthly MCS rain maps (old workflow; the E3SM runs write them as a tracking step) |
| `scripts/calc_mcs_rainmap_climo_from_monthly.py` | monthly climatology of the rain maps |
| `scripts/gen_mergir_missing_data_taskfarmer.py`, `calc_mergir_missing_data.py` | MergedIR valid-data counts (OBS mask of the maps) |
| `rainrate_hist/` | rain-rate histograms on a 1 degree grid from the pixel files ([README](../rainrate_hist/README.md)) |
| `mcs_environment/` | environment along MCS tracks, and `monthly/` 1 degree monthly environment fields ([README](../mcs_environment/README.md)) |
| `scripts/cess2_cfs_swap_wcmca1.sh`, `scripts/cess2_cfs_swap_latlon_wcmca1.sh`, `scripts/strip_scream_extra_variables.py` | CFS file handling (the two swap scripts are run as wcmca1, which owns the Cess2 CFS folder) |

### Key notebooks (`Notebooks/mcs_resolution/`)

The notebooks of this study were moved from `Notebooks/` into this sub-folder on 2026-11-29. They read their data by absolute paths. Older documents
(`docs/PLAN_*.md`, `HANDOFF_*.md`) give the old notebook paths.

| notebook | shows | main input |
|---|---|---|
| `plot_tropical_mcs_trackstats_all_sources.ipynb` | tropical MCS track statistics, box plots, composite life cycles | combined `tropics` Parquet files (section 2) |
| `plot_global_mcs_climo_rainmap_scream_e3sm_obs.ipynb` | total precipitation, MCS cloud frequency, precipitation and precipitation fraction maps | monthly rain-map climatologies |
| `plot_mcs_heavyrain_sensitivity_e3sm.ipynb` | E3SM `heavy_rainrate_thresh` sensitivity | `mcs_tbpf_sens` runs (made by `gen_heavyrain_sensitivity.py`) |
| `plot_tropical_rainrate_pdf_all_sources.ipynb` | rain-rate distributions | output of `rainrate_hist/` (`SCREAM-decadal/mcs_rainhist`) |
| `explore_rainrate_hist_bins.ipynb` | record of the choice of the rain-rate bin widths at 1 degree (written by `rainrate_hist/checks/build_bin_notebook.py`) | one year of IMERG and 100-km E3SM files on pscratch ([rainrate_hist](../rainrate_hist/README.md)) |
| `plot_global_env_climo_scream_e3sm_obs.ipynb` | environment climatology maps | output of `mcs_environment/monthly` (`SCREAM-decadal/monthly_env`) |
| `analyze_mcs_env_composites_land_ocean.ipynb` | environment along the MCS life cycle, ocean and land | output of `mcs_environment/` (`SCREAM-decadal/mcs_env`) |
| `compare_mcs_env_gsmap_imerg_2010_2017.ipynb` | record (not re-run) of why GSMaPv8 is in the environment composites | environment files of both observations, 2010-2017 |

The CFS paths that each notebook reads are in its configuration cell.

## 5. Running the tracking again

**SCREAM decadal and OBS** (old workflow): in `tracking/obs_scream_decadal/`. The SCREAM generator and both TaskFarmer generators choose the data set by
commented / uncommented constants at the top of the file (as committed: 13-km TUNE). Outputs go to `jobs/`; with `--submit` the job is submitted from
`jobs/`, so the Slurm logs are in `jobs/logs/`. Check the `root_path` of the template first: it points to the old output location.

```bash
cd mcs_resolution/tracking/obs_scream_decadal
python gen_scream_tracking_scripts.py --start-year 2000 --end-year 2000     # writes jobs/config_*.yml and jobs/slurm_*.sh
```

**3-km TUNE** (new workflow, the re-run of 2026-12). The wrapper uses the campaign generator of the pinned worktree `tbpf_code_a73fd65` (catalog input,
so no `--input-dir`) and stops if the output root already holds a tracking. The default root, `/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs`, holds the
current run: give a new `--root-path` for another run, or `--jobs` to repeat single jobs of the run. The track configs get `verify_step_outputs: False` (the step check of that
code lists input files, which a catalog input does not have); `check_cess2_latlon_rerun.py tracks` checks the track steps instead.

```bash
cd mcs_resolution/tracking/scream_cess2
python gen_cess2_tracking_campaign.py --root-path <new folder>             # writes <root>/campaign: 20 monthly track jobs + one 4-node stats job (m1867, regular)
python gen_cess2_tracking_campaign.py --root-path <new folder> --submit    # ... and submits them (stats afterok)
PYTHONPATH=/pscratch/sd/f/feng045/tbpf_code_a73fd65 python check_cess2_latlon_rerun.py run     # after the stats job (compute node; --new-root for another root)
```

The configs and job scripts of the first tracking are still in `tracking/scream_cess2/` as its record. They are marked as superseded and the job
scripts stop at the start, because the folder they used (`.../SCREAMv1-cess2/mcs`) now holds the re-run.

**E3SM, 10 mm/h** (new workflow). This command is **reconstructed** from the campaign configs and job scripts (ne30, 2010); the exact command line was not saved.
Run it from the pinned worktree so that queued jobs import that code:

```bash
E=/pscratch/sd/f/feng045/E3SM_polun/ne30_remap_0.1deg
cd /pscratch/sd/f/feng045/tbpf_code_a4b8ad8
python config/generate_tbpf_mcstracking_scripts.py -s 2010-01 -e 2010-12 \
    -c <config_mcs_tbpf_e3sm_ne30_0p1deg_template.yml> -o $E/mcs_tbpf/campaign_2010 \
    --input-dir $E/olr_pcp --root-path $E/mcs_tbpf/2010 --account m1657 --track-time 01:00:00 \
    --stats-nodes 4 --stats-time 02:00:00 --trackpcp on --profile-dir $E/mcs_tbpf/2010/profile --pin-code   # add --submit to submit
```

A template **without `calendar: noleap`** splits tracks at 1 March of leap years.

**E3SM, 2 mm/h:** Step 2e of the [main README](../README.md) (`tracking/e3sm/gen_heavyrain_sensitivity.py --production`, then `finalize_production_tree.py`).
The default `--code-dir` is `tbpf_code_a4b8ad8`; the production used `--code-dir /pscratch/sd/f/feng045/tbpf_code_38ae5d1`.

## 6. Sahel MCS animations

One 7-day animation per data set on the same map (0-30 N, 20 W - 40 E): Tb, precipitation, MCS outlines (dark red), tracks and track numbers;
hourly frames at 4 frames per second (42 s). Environment: `/global/common/software/m1867/python/pyflex26.3`; run on a compute node.
There are two observations: `obs` (IMERGv7) and `gsmap` (GSMaPv8: the same MergedIR Tb and MCSMIP tracking, rain from GSMaP V8 `hourlyPrecipRate`,
2010-2020, [tracking/gsmap](tracking/gsmap)). Both show the same week.

| file in `animation/` | content |
|---|---|
| `sahel_sources.yaml` | per data set: config, yearly statistics, pixel folder, Parquet for the period selection, **start day**; shared map box, output folder and **look** (rain levels and colors, outlines, pixels without Tb) |
| `select_sahel_periods.py` | ranks 7-day periods by the large, long-lived MCSs over the Sahel |
| `make_mcs_animation_sahel.py` | checks the inputs and makes the frames and the mp4 (plotting by `pyflextrkr.visualization.mcs_animation`) |
| `sahel_common.py` | shared helpers, including the pairing check of pixel files and statistics |

```bash
cd mcs_resolution/animation
python make_mcs_animation_sahel.py --source all --check-only                  # checks only
python make_mcs_animation_sahel.py --source all --workers 64                  # all 8 animations
python make_mcs_animation_sahel.py --source obs gsmap --workers 64            # the two observations
python make_mcs_animation_sahel.py --source obs --start 2010-08-07            # another week of one data set
python select_sahel_periods.py --sources obs gsmap --top 10                   # candidate periods of the observations
```

The look needs the options `--var2_levels`, `--oob_color_l/h` and `--tb_nan_color` of `plot_mcs_tracks.py`, added to PyFLEXTRKR on 2026-11-25
([docs/visualization/options.md](https://github.com/WACCEM/PyFLEXTRKR-dev/blob/perf-workflow/docs/visualization/options.md); commit `a73fd65`, branch `perf-workflow`).

Tests: `tests/test_mcs_resolution.py`.

**Output:** `/pscratch/sd/f/feng045/SCREAM-decadal/mcs_animations_sahel/v2/mcs_sahel_<key>_<first day>_<last day>.mp4`, frames in `<key>/frames/`.
One folder up: the first set of movies (rain from 2 mm/h, one outline color per track), the ranking tables (`period_selection/`) and the test images
behind the choice of the look (`review_round2/`, `review_round3/`). pscratch is purged: copy what you want to keep.

### How the periods were chosen

Same rules for all data sets: MCSs with a lifetime of 12 h or more and a largest cold cloud area (over the whole life) of 100,000 km2 or more;
their hourly time steps with the center in 5-20 N, 18 W - 35 E, May to September; score of a 7-day window = sum of the cold cloud area over those time steps
(area-time integral). The best non-overlapping windows were checked for complete pixel files and missing Tb. The models are free-running, so the dates differ
between data sets and are not comparable day by day. The two observations show the same week: in the years 2010-2020, 2016-07-18 ranks first for
IMERGv7 and for GSMaPv8 (the next two weeks of IMERGv7 are 2010-08-07 and 2018-09-01). Until 2026-11-28 the IMERG movie showed 2007-08-26 to 09-01.

Rank 1 was taken for seven data sets. For 13-km CTL rank 2 was taken: in rank 1 (1999-06-07) only 3 of the 57 MCSs moved clearly westward
(5 degrees or more in the core box), most were nearly stationary clusters. This second step was a judgment from the track maps, not part of the score.

Columns: score in 10^6 km2 h; MCSs = qualifying MCSs in the core box; >=18 h = those with 18 h or more in the box; longest = most hours in the box;
area = largest cold cloud area in 10^5 km2.

| key | period | rank | score | MCSs | >=18 h | longest [h] | area | moved west / east |
|---|---|---|---|---|---|---|---|---|
| `obs` | 2016-07-18 to 07-24 | 1 | 157 | 62 | 25 | 43 | 11.2 | 21 / 0 |
| `gsmap` | 2016-07-18 to 07-24 | 1 | 153 | 61 | 27 | 43 | 11.2 | 20 / 0 |
| `scream3_ctl` | 2003-07-22 to 07-28 | 1 | 266 | 48 | 18 | 100 | 14.8 | 16 / 0 |
| `scream3_tune` | 2020-08-15 to 08-21 | 1 | 243 | 41 | 16 | 53 | 14.6 | 13 / 0 |
| `scream13_ctl` | 1999-07-17 to 07-23 | 2 | 219 | 35 | 14 | 102 | 15.4 | 8 / 0 |
| `scream13_tune` | 2001-08-18 to 08-24 | 1 | 278 | 31 | 15 | 63 | 20.3 | 12 / 1 |
| `e3sm25` | 2009-08-30 to 09-05 | 1 | 183 | 64 | 35 | 74 | 9.8 | 25 / 0 |
| `e3sm100` | 2017-06-05 to 06-11 | 1 | 245 | 10 | 6 | 109 | 15.8 | 4 / 0 |

The 3-km TUNE row is that of the tracking re-run of 2026-12 (lat-lon pixel area): the week is still rank 1 (first tracking: score 200, 39 MCSs, area 12.1; the
larger areas are the true pixel areas). Its movie was made again on 2026-12-03; the first one is in `v2/archive_20261202_fixed_area/`.

These numbers describe **one week picked from each record for its large MCSs**, and the records have different lengths (1.6 to 12 years), so they must not
be read as a comparison of the data sets.

### Before comparing the movies

**Rain is drawn from 0.5 mm/h**; violet is 30 mm/h and more. Weaker rain is not drawn, which hides more of the E3SM rain than of the others. Share of the
rain amount that is drawn, all 168 frames of each animated week (2 and 1 mm/h for comparison; the first movies started at 2):

| key | whole map, from 2 / 1 / **0.5** mm/h [%] | inside MCS outlines, from 2 / 1 / **0.5** mm/h [%] |
|---|---|---|
| `obs` | 71 / 86 / **93** | 82 / 93 / **97** |
| `gsmap` | 74 / 85 / **93** | 81 / 92 / **98** |
| `scream3_ctl` | 85 / 91 / **95** | 89 / 95 / **98** |
| `scream3_tune` | 86 / 93 / **96** | 91 / 96 / **98** |
| `scream13_ctl` | 85 / 92 / **95** | 91 / 96 / **98** |
| `scream13_tune` | 83 / 90 / **94** | 90 / 95 / **98** |
| `e3sm25` | 17 / 38 / **73** | 33 / 61 / **90** |
| `e3sm100` | 17 / 44 / **75** | 35 / 71 / **92** |

The 3-km TUNE row was computed again for the re-run of 2026-12: unchanged (the rain is the same; inside the outlines 90.68 / 95.58 / 97.96 %, first tracking
90.66 / 95.57 / 97.96 %).

Rain of 30 mm/h and more (violet) is 2-4 % of the drawn rain pixels in the four SCREAM weeks, 0.4 % in the GSMaPv8 week, 0.02 % in the IMERGv7 week and
nearly absent in the two E3SM weeks. (All of these are numbers of one week each, not a comparison of the data sets.)

**Pixels without Tb.** The pixel files have NaN for two different things and do not record which:

| | data gap | removed by the Tb range |
|---|---|---|
| cause | the input value is missing (MergedIR stores NaN) | the input is valid; Tb is outside `absolutetb_threshs` = 160-330 K (in these weeks: above 330 K, hot clear sky; Tb converted from OLR above about 373 W/m2) |
| in `idclouds` (`idclouds_tbpf.py`) | a 5 x 5 median filter first fills small gaps (all of a 1 x 1 or 2 x 2 gap, only the rim of large ones) | set to NaN **after** that filter, so never filled |
| both | NaN in the pixel file; both count toward `miss_thresh` (0.4), above which a frame is skipped | |

Which one a pixel is can only be told from the raw input. Checked for all 168 frames of each animated week, map box: in the six model data sets every pixel
without Tb is above 330 K in the raw input. The week of the two observations has no pixel without Tb in the box. In the IMERG week shown before (2007)
every such pixel was missing in the raw MergedIR file. So the model movies draw them like the warmest Tb (`tb_nan_color: warm`), and the two observation
movies are set to draw them in a very light color of its own (`papayawhip`). **The plot does not know the reason:** for another period, check it
first. The tracking is not affected by the hot pixels as cloud (clouds are below 261 K).

The outlines are 2 pixels wide (`perim_thick: 20` km; the plotting code converts with the `pixel_radius` of the config, 10 km in all of them, on the
0.1 degree grid). They are drawn above the rain, so they hide a little more of it than 1-pixel lines. With one color, touching outlines do not show which
side belongs to which MCS. The legend covers the lower right corner of the map.

## 7. Data at risk and open items

### The Cess2 (3-km TUNE) input store: a copy is on CFS

| | path | state (2026-11-25) |
|---|---|---|
| **copy on CFS** (keep this one) | `/global/cfs/cdirs/wcm_shr/SCREAMv1-cess2/SCREAMv1_1H_zoom9_20190801_20210306.zarr` | complete; readable by the group `m1867` and the owner |
| scratch store (the catalog entry `scream_cess2` points here) | `/pscratch/sd/w/wcmca1/SCREAMv1-cess2/healpix/SCREAMv1_1H_zoom9_20190801_20210306.zarr` | repaired; **can be purged again** |

Both have 21,028 inodes (21,006 data files, 15 metadata files, 7 folders), 364.0 GB.

**What happened.** The NERSC scratch purge removed the **15 metadata files** of the scratch store (`.zgroup`, `.zattrs`, `.zmetadata`, and `.zarray` +
`.zattrs` of its 6 arrays) on 2026-09-01 and 09-02 (purge logs in `/pscratch/sd/w/wcmca1/.purge/`; no data chunk is in a purge log of 2026), so it could not
be opened. The data files were complete (all 21,006 decode to the expected size; the time axis has 13,982 hours from 2019-08-01 00 to 2021-03-06 13 without
29 February 2020), but all of them were on the purge candidate list of 2026-11-23 (the sibling stores of that folder are damaged too; the long zoom 11
store is empty). The 15 files were made again by `tracking/scream_cess2/rebuild_zarr_metadata.py` (its docstring says where every item comes from;
attributes that are not in those sources cannot be recovered, so the text of the originals may differ).

**The CFS copy** was made from the scratch data files and the rebuilt metadata. All 21,006 data files are byte-identical to the scratch ones, and the
metadata files are the rebuilt ones.

**The scratch store** got the 15 rebuilt files back on 2026-11-25 (no existing file was changed). It opens through the catalog entry `scream_cess2` of
`hackathon/catalog/NERSC/main.yaml` as it is.

**Checks.** The CFS copy and the repaired scratch store both give the same Tb and rain rate as the Cess2 MCS pixel files at all 4,320,000 pixels (largest
difference 0) at 7 times from August 2019 to March 2021 (one hour off, the Tb pixels do not agree).

The catalog entry reads the scratch store. If that is purged again, read the CFS copy (point the `urlpath` of the entry to it, or open it directly):

```bash
python -c "import xarray as xr; print(xr.open_zarr('/global/cfs/cdirs/wcm_shr/SCREAMv1-cess2/SCREAMv1_1H_zoom9_20190801_20210306.zarr', consolidated=True))"
python mcs_resolution/tracking/scream_cess2/rebuild_zarr_metadata.py --verify --store /global/cfs/cdirs/wcm_shr/SCREAMv1-cess2/SCREAMv1_1H_zoom9_20190801_20210306.zarr        # compute node
```

### Other data on scratch

**On purgeable scratch only, or mainly:**
* the SCREAM decadal pixel files (`/pscratch/sd/w/wcmca1/...`); their backup state was not checked (none was on the candidate list of 2026-11-23);
* the Cess2 tracking tree of the re-run of 2026-12 (`/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs`, 59,483 files and 27,840 links, 627 GB with
  `derived_products/`): in two HPSS zstash archives, `/home/f/feng045/SCREAMv1-cess2_mcs_latlon` (verified 2026-12-03) and the update of
  `/home/f/feng045/SCREAMv1-cess2` (section 3; verified 2026-12-03). The tree of the first tracking, `.../SCREAMv1-cess2/mcs_archive_20261202_fixed_area`, is in
  `/home/f/feng045/SCREAMv1-cess2` (its statistics folder with the update of 2026-12-03);
* the E3SM pixel files and yearly trees (`/pscratch/sd/f/feng045/E3SM_polun/`); HPSS backup: `docs/hpss_e3sm.md`;
* the GSMaPv8 pixel files, tracking folders and combined input files (`/pscratch/sd/w/wcmca1/GSMaP/`) and the IMERGv7 1 degree files; HPSS: section 8;
* the pinned code worktrees (`/pscratch/sd/f/feng045/tbpf_code_*`; the commits are in the PyFLEXTRKR-dev repository).

**Open items:**
* 3-km CTL, global Parquet, 2000: 56,957 tracks; the yearly file has 57,891, of which 57,445 pass the global filter. The other 488 are not explained.
  The `tropics` file of the same year, which the notebooks use, matches exactly (38,019), as does the OBS tropics file of 2010 (31,067). Other years were not compared.
* SCREAM decadal leap years (section 3, calendar) are not checked.
* 3-km TUNE: the HEALPix monthly rain maps `mcs_monthly_rainmap_hp8_*` of the first tracking were not made again for the re-run (only the older
  Cess1-vs-Cess2 notebook `plot_mcs_seasonal_rainmap_cess2vs1_obs.ipynb` reads them). The re-run's HEALPix mask zarr was made.
* The PyFLEXTRKR commit of the SCREAM decadal and OBS runs is not recorded here.
* `tests/test_rainmap_notebook.py::test_configuration_of_the_zonal_panels` fails because the legend columns of the rain-map notebook (commit f62fa14)
  differ from the values in the test. This is independent of this folder.

## 8. Observations 2010-2020: data on CFS and HPSS

IMERGv7 and GSMaPv8 over the same years, 2010-2020. `B` = `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal`.

### CFS: what the evaluation notebooks read

| data (2010-2020) | IMERGv7 | GSMaPv8 |
|---|---|---|
| combined track statistics: `mcs_tracks_final_combined_{tropics,global}_2010_2020.parquet` | `B/mcs_global_v3/MCSMIP/stats/` | `B/mcs_global_gsmapv8/MCSMIP/stats/` |
| rain-map climatology `mcs_rainmap_monthly_climo_201001_202012.nc` | `B/mcs_global_v3/MCSMIP/monthly/` | `B/mcs_global_gsmapv8/MCSMIP/monthly/` |
| monthly rain maps (interannual band) | `/global/cfs/cdirs/wcm_shr/gsharing/MCS_Global/V3/MCSMIP/stats_mcsmip/monthly/` | `B/mcs_global_gsmapv8/MCSMIP/monthly/` |
| cache of the zonal-mean band `obs_zonal_annual_2010_2020_ANN.nc` | `B/mcs_global_v3/` | `B/mcs_global_gsmapv8/` |
| 1 degree rain-rate histograms | `B/mcs_rainhist/OBS_2010_2020/` | `B/mcs_rainhist/GSMaP/` |
| environment along the MCS tracks | `B/mcs_env/OBS_2010_2020/` | `B/mcs_env/GSMaP/` |

Copied on 2026-11-28 with [tracking/gsmap/publish_obs_data.py](tracking/gsmap/publish_obs_data.py) (436 files, 13.4 GB; the sha256 of every copy equals that of
its source). The IMERGv7 products of 2007-2017 stay beside them (`..._2007_2017`, `mcs_rainhist/OBS/`, `mcs_env/OBS/`). The notebooks write their figures to
`B/figures_resolution/{mcs,mcs_env,mcs_rainhist}/`; the figures made with IMERGv7 2007-2017 (before 2026-11-28) are in
`B/figures_resolution/archive_obs2007_2017/`. Not on CFS: pixel files, 1 degree files, tracking folders and combined input files.

### HPSS

| content | HPSS (under `/home/f/feng045/`) | tool | member paths relative to | state |
|---|---|---|---|---|
| GSMaPv8 tracking outputs, one archive per year: `<year>/` (pixel files, 1 degree files, statistics, tracking, profile) and `campaign_<year>/` | `GSMaP/mcs_tbpf/<year>.tar` + `.idx` + `.links.tsv`, 2010-2020 | htar | `/pscratch/sd/w/wcmca1/GSMaP/mcs_tbpf` | verified 2026-11-29 |
| combined MergedIR Tb + GSMaP V8 input files | `GSMaP/IR_GSMaP_Combined_V8/<year>.tar`, `_reports.tar` | htar | `.../GSMaP/IR_GSMaP_Combined_V8` | verified 2026-11-29 |
| the GSMaPv8 CFS data of the table above (8.1 GB) | `GSMaP/analysis_stats_2010_2020.tar` | htar | `B` | verified 2026-11-28 |
| the IMERGv7 CFS data of the table above (5.3 GB) | `SCREAM-decadal/IMERGv7_stats/analysis_stats_2010_2020.tar` | htar | `B` | verified 2026-11-28 |
| IMERGv7 1 degree pixel files, 2007-2020 (122,692; 2018-2020 added 2026-11-28) | `SCREAM-decadal/IMERGv7` | zstash (update) | `/pscratch/sd/w/wcmca1/MCSMIP` | verified 2026-11-28 (job 62186422: all 122,692 read back, md5) |
| raw GSMaP V8 hourly files (archived before this study) | `GSMaP/orig/<year>.tar` | htar | | not checked here |

The pixel files and yearly statistics of IMERGv7 are the published global MCS V3 data set on CFS (`wcm_shr`); they are not part of this backup.

**Verified** means: `htar -K -Hverify=crc` read the archive back, the member list that HPSS reports equals the list that was written, and 5 files per archive
were restored and are byte-identical to their sources (zstash: `rainrate_hist/hpss/slurm_zstash_1deg.sbatch`, which reads the tars back and compares the md5
of every file). Written by [tracking/gsmap/hpss/hpss_gsmap_backup.py](tracking/gsmap/hpss/hpss_gsmap_backup.py) with the tools of the E3SM backup
([../docs/hpss_e3sm.md](../docs/hpss_e3sm.md)). **Symbolic links are not in the tar** (the stitched months of the tracking folders): they are listed in
`<tar>.links.tsv` next to it.

### Restore

`htar` and `hsi` need a login node or the xfer queue.

```bash
REPO=/global/u1/f/feng045/program/scream
mkdir -p $SCRATCH/restore/gsmap_mcs && cd $SCRATCH/restore/gsmap_mcs
htar -tf /home/f/feng045/GSMaP/mcs_tbpf/2016.tar | less                 # the members (reads only the index)
htar -xvf /home/f/feng045/GSMaP/mcs_tbpf/2016.tar                       # everything; or name files or folders: ... 2016/stats
# recreate the symbolic links of that archive in the same folder (links into the original tree are rewritten to point here)
python $REPO/mcs_resolution/tracking/gsmap/hpss/hpss_gsmap_backup.py --restore-links /home/f/feng045/GSMaP/mcs_tbpf/2016.tar --dest $PWD --work-dir $PWD/_hpss_logs
# the analysis data: the members are relative to B
htar -xvf /home/f/feng045/GSMaP/analysis_stats_2010_2020.tar
# IMERGv7 1 degree files
source /global/common/software/e3sm/anaconda_envs/load_latest_e3sm_unified_pm-cpu.sh
zstash extract --hpss=/home/f/feng045/SCREAM-decadal/IMERGv7 "mcstracking_1deg/20180101.0000_20190101.0000/*"
```
