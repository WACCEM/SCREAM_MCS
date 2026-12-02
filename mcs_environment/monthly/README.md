# Monthly-mean environment fields on a 1 degree grid

Monthly-mean fields of the large-scale environment of ERA5 and the SCREAM / E3SM runs (2-D fields, and since 2026-11-30 humidity profiles),
regridded to one global 1 x 1 degree grid, with 12-month climatologies. They are the map companion of the along-track environment of `../` (circle means along MCS tracks).

| CMIP name | variable | units | ERA5 | SCREAM 3 km and 13 km | E3SM 25 km | E3SM 100 km |
|---|---|---|---|---|---|---|
| `prw` | total column water vapor | kg m-2 | `TCWV`, hourly, monthly mean | `VapWaterPath` | `TMQ` | `TMQ` |
| `hus850` | specific humidity at 850 hPa | 1 (kg/kg) | `Q`, level picked | `qv`, **interpolated** | `Q`, **interpolated** | `Q`, **interpolated** |
| `hur500` | relative humidity at 500 hPa | % | `R`, level picked | `RelativeHumidity` x 100, **interpolated** | `RELHUM`, **interpolated** | `RELHUM`, **interpolated** |
| `wap500` | omega at 500 hPa | Pa s-1 | `W`, hourly, level picked, monthly mean | `omega_at_500hPa` | `OMEGA`, **interpolated** | `OMEGA500` |
| `ps` | surface pressure | Pa | `SP`, hourly, monthly mean | `ps` | `PS` | `PS` |

`ps` is not a target variable: ERA5 stores extrapolated values below the ground, so its pressure-level fields are masked with the monthly-mean `ps`;
it is written for all sources.

**Humidity profiles, 2 m humidity and layer means** (added 2026-11-30):

| name | variable | units | ERA5 | SCREAM | E3SM |
|---|---|---|---|---|---|
| `hus`, `hur` | specific and relative humidity on 27 levels, 1000 .. 100 hPa (`plev` in Pa; the ERA5 levels) | 1, % | `Q`, `R`, levels picked | `qv`, `RelativeHumidity` x 100, interpolated | `Q`, `RELHUM`, interpolated |
| `huss` | 2 m specific humidity | 1 | from the **hourly** 2 m dewpoint and surface pressure, then averaged | `qv_2m` | `QREFHT` |
| `hus_sfc850`, `hus_850_700`, `hus_700_500` | pressure-weighted mean specific humidity of the layer (surface to 850, 850 to 700, 700 to 500 hPa) | 1 | trapezoid on its pressure levels | from the model layers | from the model layers |

`hus` at 850 hPa equals `hus850` and `hur` at 500 hPa equals `hur500` bit for bit (checked in all files). **Below the ground:** every level is missing
where it lies below the surface, month by month, before any averaging: ERA5 where the monthly-mean `SP` is below the level, the models below their lowest
model mid-level (about 1.5 hPa above the surface; the rule of `hus850`). A layer mean uses only the part of the layer above the ground (missing if there
is none): the models weight each model layer by its overlap with the layer, between the interface pressures `a * p0 + b * ps` (SCREAM `p0` = 1e5 Pa, which
reproduces the stored `p_mid` to 0.01 Pa); ERA5 integrates linearly in pressure between its levels above the ground and holds the lowest one down to the
surface. The two methods differ little: applied to the same model month (July 1995 and 2009, August 2019), the ERA5 method on the 27 levels gives area
means (60S-60N, surface pressure at least 950 hPa) within 0.031 g/kg of the model-layer method (rms at most 0.04, 99th percentile of the difference at
most 0.12 g/kg), against layer values of 2-10 g/kg. The ERA5 `huss` uses the saturation formula over water of the ECMWF model
(`es = 611.21 exp(17.502 (Td - 273.16) / (Td - 32.19))`, `q = eps es / (p - (1 - eps) es)`).

## The four steps

```bash
PY=/global/common/software/m1867/python/pyflex26.3/bin/python
cd /global/homes/f/feng045/program/scream/mcs_environment/monthly        # run on an interactive compute node, not on a login node

# 0. the 1 degree grid and one bilinear weight file per source grid (ncremap + ESMF); ne30pg2 is shared by the 3-km and 13-km SCREAM sets and 100km
$PY make_weights.py --configs config/ERA5.yaml config/3km_CTL.yaml config/3km_TUNE.yaml config/13km_CTL.yaml config/13km_TUNE.yaml config/25km.yaml config/100km.yaml

# 1-3. per dataset: monthly files on the native grid, regridded to 1 degree, 12-month climatology
$PY make_monthly_native.py --config config/3km_CTL.yaml          # [--start YYYY-MM --end YYYY-MM --nproc N --overwrite]
$PY regrid_monthly.py      --config config/3km_CTL.yaml
$PY calc_env_climo.py      --config config/3km_CTL.yaml

# 4. check the outputs (compression, units, ranges, month coverage, missing cells); exit code 1 on a problem
$PY check_env_monthly.py   --config config/3km_CTL.yaml
```

Data go to `<data_root>/<dataset>/{native,latlon_1deg,climo}/` (`data_root` and `maps_dir` are set in `config/grids.yaml`; now
`/pscratch/sd/f/feng045/mcs_env/monthly`). Existing months are skipped (`--overwrite` redoes them); files are written under a temporary name and
renamed when complete. A month whose inputs are missing is reported as failed in `<dataset>/_reports/*.csv` and the run goes on; the exit code is 1
when more than 5 % of the months failed. `--nproc` defaults to what cores and memory allow.

Validation scripts (kept because they document how far the numbers can be trusted):

* `validate_regrid.py --config config/X.yaml --month YYYY-MM`: the numpy application of the weights against `ncremap`, an analytic field through
  the weights, area means and pattern correlation native vs 1 degree.
* `validate_interpolation.py`: the interpolation against the models' own 500 / 850 hPa diagnostics, and the ERA5 monthly files against the mean of
  the 6-hourly hourly-file snapshots.

Tests: `python -m pytest tests/test_env_monthly_*.py` from `scream/` (69 tests; the pipeline tests need NCO and run a real `ncremap`).

## Data on CFS (inventory, updated 2026-11-30)

The monthly maps are archived on CFS in `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/monthly_env/` (group m1867; 1,509 files, 15.0 GB), a copy of the pscratch
working copy `/pscratch/sd/f/feng045/mcs_env/monthly` with the same layout, **except `ERA5/native/`**. On 2026-11-30 every dataset was reprocessed with the
humidity profiles, 2 m humidity and layer means, and the files on CFS were replaced after the checks (`rsync -rt`, nothing deleted; a full-checksum dry run
`rsync -rcn` with the same excludes reports no difference). Before the copy, `prw`, `hus850`, `hur500`, `wap500` and `ps` of every new native, 1 degree and
climatology file were compared with the files of 2026-11-23 / 11-30 they replace: bit-for-bit identical in all seven datasets. **`ERA5/native/` on CFS is
still the 2-D version of 2026-11-23** (0.25 degree, 1.68 GB); the version with the 3-D fields (19.6 GB) is on pscratch only and can be remade from the ERA5
archive (`make_monthly_native.py --config config/ERA5.yaml`, about 40 minutes with 64 workers on one node).

| dataset | months | native grid | 1 degree | climatology | period of the climatology |
|---|---|---|---|---|---|
| `ERA5` | 132 (2007-01 .. 2017-12) | 132 files, 1.68 GB (0.25 degree, 2-D only) | 132 files, 1.44 GB | 124 MB | 2007-2017, 11 files per calendar month |
| `3km_CTL` | 127 of 132 (1995-01 .. 2005-12; 5 empty inputs) | 127 files, 529 MB (ne30pg2) | 127 files, 1.34 GB | 120 MB | 1995-2005, 10-11 per calendar month |
| `3km_TUNE` | 19 (2019-08 .. 2021-02) | 19 files, 79 MB (ne30pg2) | 19 files, 200 MB | 124 MB | March-July once, August-February twice |
| `13km_CTL` | 132 (1995-01 .. 2005-12) | 132 files, 551 MB (ne30pg2) | 132 files, 1.39 GB | 120 MB | 1995-2005, 11 per calendar month |
| `13km_TUNE` | 132 (1995-01 .. 2005-12) | 132 files, 550 MB (ne30pg2) | 132 files, 1.39 GB | 120 MB | 1995-2005, 11 per calendar month |
| `25km` | 36 (2009-01 .. 2011-12) | 36 files, 2.22 GB (ne120pg2) | 36 files, 388 MB | 126 MB | 2009-2011, 3 per calendar month |
| `100km` | 144 (2009-01 .. 2020-12) | 144 files, 608 MB (ne30pg2) | 144 files, 1.49 GB | 118 MB | 2009-2020, 12 per calendar month |

Every file holds `prw`, `hus850`, `hur500`, `wap500`, `ps`, `huss`, `hus_sfc850`, `hus_850_700`, `hus_700_500` and the 3-D `hus`, `hur`
(dimension `plev`, Pa) (CMIP names, "What the numbers are" below); `<dataset>/{native,latlon_1deg,climo,_reports}`, file names
`env_<dataset>_native_<YYYYMM>.nc`, `env_<dataset>_1deg_<YYYYMM>.nc`, `env_<dataset>_1deg_monthly_climo_<YYYYMM>_<YYYYMM>.nc`; `_reports` are the run reports of the steps (CSV). `monthly_env/maps/` holds the
SCRIP grids and the bilinear weight files (`grid_g1deg.nc`, `grid_era5_025.nc` 96 MB, `map_era5_025_to_g1deg_bilinear.nc` 114 MB, `map_ne120pg2_to_g1deg_bilinear.nc` 45 MB, `map_ne30pg2_to_g1deg_bilinear.nc` 13 MB;
they are made in seconds by `make_weights.py`). Not copied: the run logs and `ERA5/native/`. The notebooks `../../Notebooks/mcs_resolution/plot_global_env_climo_scream_e3sm_obs.ipynb`
(maps) and `plot_env_climo_profiles_scream_e3sm_obs.ipynb` (box profiles) read this copy and write their figures to
`/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/figures_resolution/{env_map,env_profiles}/`. The processing root `data_root` of `config/grids.yaml` stays on pscratch (the working copy); after reprocessing copy again with
`rsync -rt --no-owner --no-group --no-perms --chmod=D2770,F660 --exclude=/logs --exclude=/ERA5/native /pscratch/sd/f/feng045/mcs_env/monthly/ /global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/monthly_env/`.
The near-storm environment is in `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/mcs_env/` (see `../README.md`).

## Configuration

* `config/grids.yaml`: folders, the target grid (`ncremap -G` string; `lon_typ=180_wst` gives -179.5 .. 179.5, `Grn_wst` gives 0.5 .. 359.5),
  the source grids (an existing SCRIP file or a generated one), the ESMF method, `valid_weight_fraction`, the deflate level.
* `config/variables.yaml`: the dictionary of the output names: CMIP name -> long name, standard name, units, level, plausible range. A dataset
  config can only use these names; add a line here to add a variable.
* `config/<dataset>.yaml`: one file per dataset. Each stream (family of files) lists its variables in **groups that say how they are obtained**:

  | group | meaning |
  |---|---|
  | `direct` | a 2-D variable that exists in the files (for hourly files: averaged over all records of the month) |
  | `plev_select` | a 3-D variable already on pressure levels (ERA5): the level is picked, nothing is interpolated |
  | `interpolate` | a 3-D variable on model levels: linear in ln(p) to `plev_hpa`, with the level pressure of the stream's `pressure:` |
  | `profile` | all levels `plev_list_hpa` of the dictionary: picked (latlon) or interpolated like `interpolate` (ncol) |
  | `layer_mean` | the layer `layer_hpa` of the dictionary: model layers (needs `pressure.interfaces`) or pressure levels with `mask_below_ground: ps` |
  | `dewpoint` | specific humidity from the dewpoint and the surface pressure of the companion files `surface_pressure`, record by record (latlon) |

  `pressure:` is `{field: p_mid}` (stored level pressure, SCREAM) or `{hybrid: {ps: PS, a: hyam, b: hybm, p0: P0}}` (E3SM). `scale` / `offset`
  convert raw values to the units of `variables.yaml` (SCREAM RH is a fraction: `scale: 100`). `mask_below_ground: ps` sets a level variable to NaN
  where the monthly-mean surface pressure is below the level.

**The 13-km sets** (`config/13km_CTL.yaml`, `config/13km_TUNE.yaml`, added 2026-11-30): SCREAM-decadal ne256, monthly means already on ne30pg2, in the folders
`/pscratch/sd/w/wcmca1/SCREAM-decadal/ne256/{ctl,tune}/` that also hold the 3-hourly and 6-hourly files (the pattern selects the monthly files). All 132 months of both runs are
there and pass `check_env_monthly.py`; `validate_regrid.py` (1995-01) passes (numpy equals `ncremap` to about 4e-8 of the largest value; 60S-60N means change by at most
0.02 % from the native grid to 1 degree). The interpolation check against the models' own diagnostics (`validate_interpolation.py`) was not repeated for ne256.

**Adding a dataset**: copy `config/3km_CTL.yaml`, set `name`, `label`, `period`,
`grid` (add the grid to `config/grids.yaml` if it is not ne30pg2 / ne120pg2: a SCRIP file of the grid, or `generate`), `root` and `pattern`, and
the raw variable names; run `make_weights.py` with the new config and steps 1-4. `readers.py` has two layouts, `ncol` (unstructured, one monthly
file) and `latlon` (regular, any number of files per month); a new layout is one more function there and one word in `config.LAYOUTS`.

## What the numbers are (read before comparing sources)

* **Months.** The month of a file is taken from the averaging window `time_bnds[0]` (model files) or the time stamps (ERA5) and checked against the
  month asked for: a file of another month is refused. Model calendars are noleap, ERA5 standard; every file carries its calendar.
* **ERA5 monthly files** (`e5.oper.an.pl.monthly`) are monthly means (checked: Q850 and R500 against the mean of 6-hourly snapshots of January 2007,
  correlation 0.99998 / 0.9997), but contain only T, U, V, Q, R: **omega is the monthly mean of the hourly W files** (pscratch copy,
  2006-12 .. 2018-01), `prw` and `ps` the mean of the hourly files. A month needs at least 95 % of the expected hourly records, else it fails.
* **Interpolation of monthly means.** The interpolated fields (`hus850`, `hur500`; `wap500` for 25 km) are the interpolation of the monthly-mean
  field on the monthly-mean level pressure, not the monthly mean of the interpolated hourly or daily fields. Against the models' own diagnostics
  (`validate_interpolation.py`, ocean and lowland cells): E3SM 100 km `OMEGA` -> 500 hPa vs `OMEGA500` correlation 0.99998; SCREAM `T_mid` -> 850 hPa
  vs `T_mid_at_850hPa` rms 0.07-0.08 K; SCREAM `omega` -> 500 hPa correlation 0.9985-0.9991. **Over high terrain the SCREAM interpolation is less
  accurate** (omega at 500 hPa over land with ps < 800 hPa: rms difference 0.04 Pa/s against an rms of 0.11 Pa/s of the field, correlation 0.93, measured on January 1995): the SCREAM monthly
  files exist only on ne30pg2, coarsened from 3 km (13 km for the ne256 sets, to which the same caveat applies), and interpolating coarsened fields is not the coarsened online interpolation where the
  surface is steep. This affects the margins of Tibet, the Andes and the Rockies in `hus850` and `hur500`.
* **Relative humidity** is the monthly mean of each source's own RH (ERA5 `R`, SCREAM `RelativeHumidity`, E3SM `RELHUM`). All of them use saturation
  over water above 0 C and over ice at cold temperatures (checked 2026-11-30 by recomputing RH from each source's monthly-mean temperature and humidity; an
  earlier version of this text said the models use liquid water only, which is wrong). They differ in the transition between 0 and about -20 C
  (about 600-400 hPa), by a few %-points of RH, so `hur500` and `hur` there still differ somewhat by definition.
* **Below ground.** ERA5 values below the ground are extrapolated: `hus850`, `hur500`, `wap500`, `hus` and `hur` are masked where the monthly-mean `SP`
  is below the level, and the ERA5 layer means never use a level below the ground. Model fields are NaN where the level lies below the lowest model level of
  the monthly-mean pressure. `check_env_monthly.py` tests this rule on the native grid of every month (no value where the level is below `ps`, no gap
  where it is more than 5 hPa above `ps`).
* **Regridding.** ESMF bilinear weights from `ncremap`, applied with numpy (identical to `ncremap -m` where there is no missing value, checked to
  1e-8; `ncremap` fills destination cells without weights with zero and treats missing values in its own way). Source cells that are NaN are left
  out and a destination cell is the weighted mean of the valid cells if they hold at least `valid_weight_fraction` (0.5) of its weight, else it is
  missing; this keeps the masked area close to the true below-ground area (a stricter rule adds a one-cell ring). The two polar rows (|lat| = 89.5)
  of the ne30pg2 maps have no weights (the outermost source cell centre is at 88.9 degrees) and are missing; the maps are shown between 60S and
  60N. Bilinear interpolation from 0.25 degree samples only the nearest points; a conservative map would average. `method` in `grids.yaml`.
* **Climatology.** Unweighted mean of the monthly means of each calendar month over the period; `nmonths` gives the files per calendar month
  (Cess2: March to July once, August to February twice). The climatologies cover different periods (OBS 2007-2017, 3 km CTL and both 13 km sets 1995-2005, 3 km TUNE
  2019-08 .. 2021-02, 25 km 2009-2011, 100 km 2009-2020, the periods of the MCS rain-map climatologies), so compare them as climatologies.
* **Compression.** Every file is netCDF4 with deflate level 4 and shuffle, chunked by time step (3-D variables also by level); `check_compression` runs after every written file
  and `check_env_monthly.py` on all of them.

## Code

`envmonthly/`: `config` (loader / validation), `timeaxis` (months, time axes, month check of files), `readers` (layouts `ncol`, `latlon`),
`vertical` (`interp_to_plev` adapted from `e3sm_polun/scripts/interp_to_plev.py`, the multi-level version, the two layer means, the humidity from the
dewpoint, the pressure of hybrid levels, below-ground mask), `writer`
(compressed output, `check_compression`), `native` (step 1), `regrid` (step 2, `Remapper`), `climo` (step 3), `runner` (process pool, report),
`ncotools` (NCO helpers, grids, weights and their checks; `find_tool` / `run_tool` are copied from `e3sm_polun/regrid/remap_e3sm.py`).
Environment: `/global/common/software/m1867/python/pyflex26.3` (the NCO programs are found in the E3SM-unified folder, `ncotools.DEFAULT_NCO_BIN`).

Maps and bias figures: `../../Notebooks/mcs_resolution/plot_global_env_climo_scream_e3sm_obs.ipynb` (reads the CFS copy, figures in `figures_resolution/env_map/`; shading with filled contours, `fill_style = 'pcolormesh'` for blocks;
11 variables x the seasons of `SEASONS`, all saved, those of `inline_seasons` shown; the filled contours are made on the projected grid since 2026-11-30: transformed by Cartopy, large filled polygons could be dropped, leaving white areas that hid data). Box-mean humidity profiles: `plot_env_climo_profiles_scream_e3sm_obs.ipynb`
(tropical boxes in `BOXES`, one config entry each; figures in `figures_resolution/env_profiles/`).
