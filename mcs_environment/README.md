# MCS environment extraction (SCREAM, E3SM, ERA5)

Environmental variables averaged inside circles that follow MCS tracks, for the 7 sources of the SCREAM / E3SM MCS evaluation
(OBS = ERA5, 3-km CTL, 3-km TUNE, 13-km CTL, 13-km TUNE, 25-km, 100-km). For every track and every circle diameter (default 200, 400, 600 km) the output is a time
series with **the same relative-time grid for every track** (offsets `k * step` from the MCS start), so tracks can be composited directly by time since initiation.
All variables of a source come from the same job. Plan, decisions and progress log: `docs/PLAN_mcs_environment.md`.
**Version 1.2 (2026-12-02)** adds the **lower-tropospheric buoyancy** `BL_CAPE`, `BL_SUBSAT`, `BL_TOT` (ERA5, the four SCREAM runs, the 25-km E3SM run; section
"Lower-tropospheric buoyancy") and the **circle land fraction** `landfrac` from the 0.1 degree IMERG land mask (every source; section "Circle land fraction").

```bash
PY=/global/common/software/m1867/python/pyflex26.3/bin/python
cd /global/homes/f/feng045/program/scream/mcs_environment

# one source, one or more years (one Parquet file per year); use a compute node (salloc ... --qos interactive) for more than a test
$PY extract_mcs_env.py --source 3km_CTL --years 1995 2005 --nproc 128 --out-dir $SCRATCH/mcs_env
$PY check_mcs_env_output.py $SCRATCH/mcs_env/3km_CTL/mcs_env_3km_CTL_1996.parquet --brute-force 40      # checks by the contents of the file
$PY combine_mcs_env.py --source 3km_CTL --years 1995 2005 --dir $SCRATCH/mcs_env                       # one multi-year file
$PY gen_mcs_env_jobs.py --source 3km_CTL --years 1995 2005 --account m1867                              # writes slurm/slurm_mcsenv_3km_CTL.sh (no submit)
```

Useful options: `--diameters-km 200 400 600 800`, `--step-hours 3` (thin an hourly source such as ERA5 to 3 h), `--start-date/--end-date` (only tracks that start in that
range, for tests), `--max-missing-fraction`. Sources, paths, raw variable names and units are in `config/sources.yaml`.

## The rules (what a row means)

**Rows on a nominal relative-time grid.** For a track that starts at `t0` and ends at `tn`, with the step `Δ` of the source (3 h for SCREAM, 1 h for ERA5 and E3SM):

| rows | `time_offset_hours` | circle centre |
|---|---|---|
| before the start | `-24, -24+Δ, ..., -Δ` (24 h / Δ rows) | the start position (the first valid track point) |
| during the track | `0, Δ, 2Δ, ..., floor((tn-t0)/Δ) * Δ` | the valid track point nearest to `t0 + k·Δ` (ties: earlier); exact when the track has a point at that time |

`time_offset_hours` is the same grid for every track (a row at 0 and at -24 h exists for every track), so `df.groupby('time_offset_hours')` gives the composite by time
since initiation, with the number of live tracks in every bin. (A grid on the environment times would shift each track by its start hour modulo Δ.)

**Environment snapshot.** For every row the environment is the snapshot of each input stream that is nearest in time to the nominal time `data_time`, accepted only within
half a step of that stream (ties: the earlier snapshot; a shift of exactly +step/2 is rejected); otherwise the values are NaN, never the nearest other frame. The shift
`env_dt_hours = snapshot - data_time` is stored. It is constant for a track on a regular stream (a 3-hourly track starting at 14:00 sees 15:00, 18:00, ... with +1 h; one
starting at 15:00 sees 0 h; at 16:00 -1 h), at most 1.5 h for 3-hourly data and 3 h for 6-hourly data (3-km CTL and 13-km `prw`), and -0.5 h for ERA5 against the :30 OBS tracks.
Example, 3-h data, track 14:00-20:00: rows at offsets -24 ... -3, 0, +3, +6 with centres at the 14:00 position (pre-start) and at the track position of 14:00, 17:00, 20:00.

**Circles.** A cell belongs to a circle when its centre is within `diameter / 2` (great circle, R = 6371 km) of the centre. The mean is weighted by cell area (`cos(lat)` for
ERA5) over the valid cells; `<var>_validfrac` is the valid weight divided by the total weight of the circle. A circle without any cell centre takes the nearest cell
(`empty_circle: nearest_cell`, `n_cells` = 1). **On the ne30pg2 grid (cells of about 154 km) a 200-km circle holds 1.3 cells on average and 68-70 % of the circles are one
cell; 400 and 600 km hold 5 and 12 cells. On ne120pg2 and ERA5 the 200-km circles hold 21 and 42 cells.** Use `n_cells` to filter.

**Calendars (29 February).** SCREAM and E3SM use a noleap calendar, and so do the MCS tracks made from them (no rows on 29 February: the hour after 28 February 23:00 is 1 March 00:00).
For a noleap source all time arithmetic (nominal times, durations, nearest snapshot) runs on the *model axis*, epoch seconds with every completed 29 February removed (`mcsenv/modelcal.py`), so that
"24 h before 1 March 03:00" is 28 February 03:00 and a track that crosses the leap day is not stretched by 24 h; the output carries the calendar labels of the model (never 29 February). ERA5 and the OBS
tracks use the standard calendar and are unchanged. A track file with times on 29 February for a noleap environment is refused. (Without this, in a leap year the 100-km E3SM run would have had 12 tracks
stretched by 24 h and 12 tracks starting on 1 March with their pre-start rows on a day that does not exist; the 3-km CTL 163 tracks starting on 1 March.) The file metadata records `calendar`.

**Pressure-level variables below the ground** (`level_hpa` in the configuration) are masked in every source: SCREAM stores fill values there, E3SM and ERA5 store
extrapolated numbers, so E3SM (`PS`) and ERA5 (`SP`, `128_134_sp`) are masked where the surface pressure is below the level.

## Output file

`<out-dir>/<source>/mcs_env_<source>_<year>.parquet` (zstd), long format: one row per (track, nominal time, diameter), sorted by period, local_track, time_offset_hours, diameter.

| column | meaning |
|---|---|
| `period` (str), `local_track` | track key, as in the MCS track Parquet files |
| `time_offset_hours` | nominal offset from the track start (h): the composite axis |
| `data_time` | nominal time = start + offset (UTC) |
| `track_time` | time of the track point used for the centre (join key to `base_time` of the track file); `track_dt_hours` = nominal time clamped to the track minus `track_time` (0 unless the track has no valid point at that time) |
| `center_lat`, `center_lon` | circle centre (track `meanlat`, `meanlon`; the longitude is unwrapped as in the track file) |
| `diameter_km` | circle diameter |
| `env_dt_hours` | snapshot time minus `data_time` of the primary (finest) stream group; one more column `env_dt_hours_<group>` for every other group (3-km CTL and both 13-km sources: `env_dt_hours_inst6h`; 3-km TUNE: `env_dt_hours_inst3h_ne120`); NaN = snapshot missing |
| `n_cells` | cells in the circle on the primary grid (>= 1; 0 where no group on that grid has a snapshot); `n_cells_<grid>` for another grid (3-km TUNE: `n_cells_ne120pg2`) |
| `prw`, `q850`, `rh850`, `rh500`, `omega850`, `omega500`, `pr` (per source) | the mean (units below); each with `<var>_validfrac` |
| `BL_CAPE`, `BL_SUBSAT`, `BL_TOT` (v1.2; not 100-km) | circle mean of the lower-tropospheric buoyancy components of every cell (K); each with `<var>_validfrac` |
| `landfrac`, `n_cells_imerg_0p1` (v1.2) | circle mean of the land fraction of the 0.1 degree IMERG mask (0-1) and the number of mask cells in the circle; static field, so no `env_dt_hours_landmask` |

Units: `prw` kg m-2, `q850` kg kg-1 (the notebook's "g/g"), `rh*` %, `omega*` Pa s-1 (positive downward), `pr` mm h-1 (instantaneous), `BL_*` K, `landfrac` 1. The Parquet field metadata holds `units`,
`long_name`, the raw source variables and the conversion of every column; the file metadata (key `mcs_env`, JSON) holds the source, rules, diameters, counts of samples, counts and
first times of missing snapshots per group, the index of the input files (empty and unreadable files, duplicate times), the full configuration, the git hash and library versions.

```python
import sys; sys.path.insert(0, '/global/homes/f/feng045/program/scream/mcs_environment')
from mcsenv.outputs import read_mcs_env, to_variable_frame
df = read_mcs_env('/pscratch/sd/f/feng045/mcs_env/3km_CTL/mcs_env_3km_CTL_1996.parquet')      # df.attrs['units'], df.attrs['mcs_env']
comp = df[df.diameter_km == 400].groupby('time_offset_hours')[['prw', 'rh850', 'omega500']].agg(['mean', 'count'])    # composite by time since initiation
frame = to_variable_frame(df, 'prw')       # track_id, radius (= diameter_km), time_offset_hours, data_time, mean: the layout of tools_mcs_stats.py
tracks = ...                                # join with the track statistics on (period, local_track, track_time == base_time)
```

## Sources and variables

| standard name | OBS (ERA5, 1 h) | 3-km CTL (3 h + 6 h) | 3-km TUNE (3 h) | 13-km CTL / TUNE (3 h + 6 h) | 25-km (1 h) | 100-km (1 h) |
|---|---|---|---|---|---|---|
| `prw` | TCWV | VapWaterPath (6-h stream) | VapWaterPath of `3hi_ne120pg2` (to 2020-04-10) | VapWaterPath (6-h stream) | TMQ | TMQ |
| `q850` | Q @850 | from T_mid_at_850hPa + RH850 | same | same | Q850 | - |
| `rh850` | R @850 | RelativeHumidity_at_850hPa x 100 | same | same | RH850 | RH850 |
| `rh500` | R @500 | RelativeHumidity_at_500hPa x 100 | same | same | from T500 + Q500 | - |
| `omega850` | W @850 | omega_at_850hPa | same | same | - | - |
| `omega500` | W @500 | omega_at_500hPa | same | same | OMEGA500 | OMEGA500 |
| `pr` | - | (precip_liq + precip_ice) x 3.6e6 | same | same | PRECT x 3.6e6 | (PRECC + PRECL) x 3.6e6 |
| below-ground mask | SP | native fill values | native fill values | native fill values | PS | PS |
| `BL_CAPE`, `BL_SUBSAT`, `BL_TOT` (v1.2) | T, Q 1000-500 hPa (16 levels; T from the CFS archive), SP, 2-m T and dewpoint | `T_mid`, `qv` on the 128 hybrid levels, `ps`, `T_2m`, `qv_2m` (6-h stream) | `T_mid`, `qv` on the 37 pressure levels of `3hi_ne120pg2` (to 2020-04-10), `ps`, `T_2m`, `qv_2m` | as 3-km CTL | `T1000` ... `T500`, `Q1000` ... `Q500` (11 levels), `PS`, `TREFHT`, `QREFHT` | - (no profiles) |
| `landfrac` (v1.2) | 0.1 degree IMERG land mask | the same | the same | the same | the same | the same |

**`13km_CTL` and `13km_TUNE`** (added 2026-11-30): SCREAM-decadal ne256 (runs 01 and 03), 1995-2005, in `/pscratch/sd/w/wcmca1/SCREAM-decadal/ne256/{ctl,tune}/`.
The grid (ne30pg2), the streams and the variable names are those of the 3-km CTL run, with shorter file names (`3hi_ne30pg2...`, `6hi_ne30pg2...`, `1ma_ne30pg2...`).
The 3-hourly, 6-hourly and monthly files of a run share one folder, so each stream is selected by its file pattern. Adding them needed configuration only, no code change.

**`GSMaP` and `OBS_2010_2020`** (2026-11-28): the OBS streams (ERA5) along the MCS tracks of the two observations over the same years, 2010-2020. `GSMaP` is the
GSMaPv8 tracking ([../mcs_resolution/tracking/gsmap](../mcs_resolution/tracking/gsmap/README.md)); `OBS_2010_2020` is the IMERGv7 (V3) tracking of `OBS`, with
a combined track file of 2010-2020. That file numbers the tracks (`local_track`) from 2010, so its environment files cannot be mixed with those of `OBS`
(2007-2017), and all 11 years were extracted again.

| source | combined environment file in `/pscratch/sd/f/feng045/mcs_env/` (copied to CFS, see "Data on CFS") | rows | size |
|---|---|---|---|
| `OBS_2010_2020` | `OBS_2010_2020/mcs_env_OBS_2010_2020_tropics_2010_2020.parquet` | 42,200,688 | 1,492 MB (v1.2; 977 MB in v1.1) |
| `GSMaP` | `GSMaP/mcs_env_GSMaP_tropics_2010_2020.parquet` | 36,182,040 | 1,285 MB (v1.2; 841 MB in v1.1) |

One job per year, 7-13 min each. Every year of both sources passes `check_mcs_env_output.py --brute-force 20`; the years extracted for this round
(`OBS_2010_2020` 2010-2020, `GSMaP` 2018-2020) have no sample without an ERA5 snapshot. The track files of both sources are the combined Parquet files
on CFS (`config/sources.yaml`). The files extracted on 2026-11-28 name the pscratch copies of these track files in their metadata (the same bytes), so the
composite notebook sets `tracks_file` for these two sources.

`../Notebooks/mcs_resolution/compare_mcs_env_gsmap_imerg_2010_2017.ipynb` is the record of why GSMaPv8 was added to the composites: over 2010-2017, with the same selection,
it is visibly apart from IMERGv7 over ocean (largest gap in omega850, where GSMaPv8 ascends more strongly after initiation) and nearly the same over land.
Since 2026-11-28 both observations over 2010-2020 are in `../Notebooks/mcs_resolution/analyze_mcs_env_composites_land_ocean.ipynb` (only IMERGv7 is shaded). Checked:
the simulation composites and robust-track lists are identical to those with ERA5 (OBS) 2007-2017 before, and restricted to 2010-2017 the new files give
exactly the IMERGv7 and GSMaPv8 composites of the comparison notebook.

## Lower-tropospheric buoyancy (v1.2)

`mcsenv/buoyancy.py` computes the buoyancy measure of Ahmed & Neelin (2018, 2021), Ahmed et al. (2020) and Adames et al. (2021) in the form of Tsai et al.
(2026, Geophys. Res. Lett., doi:10.1029/2025GL121408, Sect. 2.2), following the reference code of Wei-Ming Tsai (UCLA, `scream/scripts/buoyancy_calc_E3SMv2_writeout.py`):
`BL_CAPE = wB (theta_eB - theta*_eL) / theta*_eL * theta_e0`, `BL_SUBSAT = wL (theta*_eL - theta_eL) / theta*_eL * theta_e0`, `BL_TOT = BL_CAPE - BL_SUBSAT` in K
(theta_e0 = 340 K; multiplying by g / (K theta_e0) = 9.81 / 1020 gives m s-2, so the m s-2 fields of the hackathon are converted to K with 103.98). theta_eB is theta_e
averaged over the boundary layer (the lowest 100 hPa), theta_eL and theta*_eL over the lower free troposphere (BL top to 500 hPa), mass-weighted (trapezoids in pressure
on the levels plus the layer bounds, T and q interpolated linearly in pressure); theta_e of Bolton (1980, eq. 43), saturation over water (Flatau et al. 1992; as the
reference). **Weights** (deep inflow: equal mass entrained per unit pressure): `wB = (dpB / dpL) ln((dpL + dpB) / dpB)`, `wL = 1 - wB`, dpB = 100 hPa, dpL = ps - 600 hPa,
so they depend on the surface pressure (wB = 0.40 at 1000 hPa, 0.46 at 900, 0.55 at 800, 0.69 at 700). The profile starts with a surface node at `ps` with the **2-m
air temperature and humidity**; levels at or below the ground are not used; columns with `ps <= 600 hPa` or without levels up to 500 hPa are NaN.

```python
from mcsenv.buoyancy import lower_tropospheric_buoyancy, hybrid_pressure
out = lower_tropospheric_buoyancy(T, q, p, ps, t_2m, q_2m, lev_axis=-1)        # any shape with one vertical axis; p 1-D (pressure levels) or full (hybrid)
out['BL_CAPE'], out['BL_SUBSAT'], out['BL_TOT']                                 # K; return_layers=True also gives the theta_e layer means and the weights
```

Vectorised over all columns and levels (no Python loop): the whole ne30pg2 grid (21,600 columns, 128 levels) takes 0.6 s, 100,000 ERA5 columns 0.4 s. The
extraction computes it only on the cells that some circle of the snapshot contains, then averages the components over the circle like any other variable.

**Differences from the reference code** (they matter over land only): it starts the profile at the pressure level nearest to `ps`, which can lie below the ground
(ps in 887-925, 825-850, 750-800 or 600-700 hPa; the profile is then not monotonic and the interpolation to the BL top goes wrong); it uses the E3SM skin temperature
`TS` as the 2-m temperature (line 309) and extrapolates q from 925 and 850 hPa to a fixed 1000 hPa. Over the ocean (ps above every level) this module reproduces the
reference to 1e-12 (`tests/test_mcs_env_buoyancy.py`).

**Validation on real data** (`validate_buoyancy.py`, 2026-12-02): ERA5 2019-01-15 (4 hours) against Tsai's hackathon fields (ERA5 on HEALPix zoom 8), 2-degree box
means over 30S-30N (5,400 boxes): correlation 0.9991-0.9995, mean difference at most 0.02 K, rms 0.14-0.28 K (the HEALPix regridding). Vertical resolution (SCREAM
3-km CTL, 1995-04-17, 4 records, tropics): the profiles interpolated to the 37 ERA5 levels give mean differences at most 0.03 K and rms at most 0.12 K against the 128
native levels; on the 11 E3SM levels (every 50 hPa) at most 0.06 K and 0.28 K (correlation >= 0.997), against a spread of 3-9 K. SCREAM facts: `qv` is specific
humidity (`VapWaterPath` = sum(qv dp) / g to 1e-6), `p_mid = hyam * 1e5 + hybm * ps` (no `P0` in the files). The 3-km TUNE (Cess2) 3-D fields of `3hi_ne120pg2` are
already on the 37 ERA5 pressure levels (`p_levs`, fill values below the ground) and end on 2020-04-10.

## Circle land fraction (v1.2)

`landfrac` is the circle mean of `1 - landseamask / 100` of `/global/cfs/cdirs/m1867/zfeng/gpm/map_data/IMERG_landmask_180W-180E_60S-60N.nc` (0.1 degree, percent of
water, 100 = ocean; the mask that the IMERG, GSMaP, Cess2 and E3SM tracking used for `pf_landfrac`), the same mask for every source, at every row (before initiation
at the start position) and every diameter. It is a **static** stream (`static: true`: one file, no time axis). It allows a test of the circle land filter of the GSRM
repository code (the lifetime sum of the land fraction in a 2-degree circle <= 0.1, on top of `sum(pf_landfrac) < 0.1`) against the `pf_landfrac` definition of the
notebooks. **Caveat:** that sum runs over the hourly track steps; the SCREAM rows are 3-hourly, so use the lifetime mean (or maximum) over the rows with
`time_offset_hours >= 0`, or the mean times the hourly duration, to compare sources. The SCREAM-decadal tracking used its own 0.1 degree mask
(`SCREAM-decadal/maps/SCREAM_landmask_180W-180E_65S-65N.nc`); switching is one line in `config/sources.yaml`.

## Configuration (`config/sources.yaml`)

Raw names live only there. A source has `tracks`, `ps` (null or `{stream, var}`), `grids` (name -> `{stream, lat, lon, area}`) and `streams` (name -> `{root, pattern, reader, grid,
variables}`); a variable is `{from: <raw>}` or `{derive: sum | q_from_rh | rh_from_q, inputs: ...}` with `scale`, `offset`, `level_hpa`, `units`. Readers: `ncol` (cubed-sphere
`(time, ncol)`), `latlon`, `latlon_level` (level chosen by value). Defaults: `diameters_km`, `pre_start_hours`, `step_hours` (null = finest stream), `weighting`, `empty_circle`,
`max_missing_fraction`. v1.2: `derive: buoyancy` (keys `component`, `inputs` with `t`, `q`, `ps`, `t_2m` and `q_2m` or `td_2m`, `vertical` with `hybrid` /
`level_var` / `levels_hpa`; an input `stream.var` names a variable of another stream of the same group; `T{level}` is a template of named level fields), static
streams (`static: true`), and the YAML anchors of the top-level `templates` block (ignored by the loader). **Layout independence:** `FileIndex` reads only the `time` variable of every file once (cached in `<out-dir>/<source>/_index`), so daily or monthly files, 1 to 24
records per file, files that start at 00:00 or 03:00, empty or partly written files, `.nc~` backups (the pattern ends in `.nc`) and `noleap` or `standard` calendars need no
code. Streams with the same grid and time axis share one circle search (a *group*); the first group (finest step) is the *primary* one.

## Method in one paragraph

Cell centres become unit vectors; one `cKDTree` per grid; for all samples that use the same snapshot one `sparse_distance_matrix` gives every (circle, cell) pair (no special case at
poles, the dateline or cube edges); weights and NaN cells are two sparse matrix products. Work is cut into tasks (stream group, one day of snapshots), run in a `fork` pool;
the circles of a snapshot are found first and profile variables (buoyancy) are computed only on their cells; a static field forms its own group (tasks by
calendar day); every task writes one part file (Parquet allows one writer per file), finished parts are skipped when a job is run again (`<out-dir>/<source>/_parts/<year>`, removed after
success), and the parent assembles the year into one file. Rows without a snapshot are NaN and recorded; the job stops before any work when more than
`max_missing_fraction` (5 %) of the rows have no snapshot in the primary group.

## Validation

* v1.2: `tests/test_mcs_env_buoyancy.py` (9: the reference code copied verbatim, a per-column loop of the paper definition, properties, input layouts) and
  `tests/test_mcs_env_buoyancy_pipeline.py` (7: synthetic files of the four vertical layouts plus the static mask against a brute force, row by row; old columns
  bit-identical with and without the new streams; serial = parallel; configuration errors). One test month of every source passes the checker with 100-220
  independently recomputed values (buoyancy from the input files, the land fraction by haversine on the 0.1 degree mask), 0 mismatches.
* `python -m pytest tests/test_mcs_env_*.py` (63 tests in v1.1; core, pipeline, CLI, ERA5 scripts, composite notebook): circles vs brute-force haversine (poles, unwrapped longitude, centre on a cell),
  alignment of tracks that start at every hour, tie and gap rules, file layouts, cache, duplicates, an end-to-end run on synthetic files with the quirks of the real data
  compared row by row with an independent brute force (masks, fallback, empty days, record start/end, a second grid, ERA5-style pressure levels and chunked files), serial = parallel,
  restart, guard, and the leap day (a noleap model around 29 February 2000 compared with a brute force that counts model hours).
* Real data, one month each (`check_mcs_env_output.py --brute-force`): 100-km, 25-km, 3-km CTL and 3-km TUNE pass every structural check and 240, 360, 420 and 420 independently recomputed
  values (60 random rows) agree to float32 precision.
* Alignment on real data (3-km CTL, 1996, 38,253 tracks): the snapshot shift `env_dt_hours` of the 3-hourly stream is -1, 0 or +1 h for one third of the tracks each and constant within every track; that of the 6-hourly
  `prw` stream is spread evenly over -3 ... +2 h. Composite of the 100-km source (30,998 tracks, 400-km circles): every track has a row in each bin from -24 h to +3 h; prw 51.8 -> 53.8 kg m-2 and rh850 83.9 -> 86.8 %
  between -24 h and the start, omega500 -0.12 -> -0.26 Pa s-1 (peak -0.28 at +3 h), pr 0.60 -> 1.06 mm h-1 (peak 1.15 at +3 h).
* **Full records** (production folder `$SCRATCH/mcs_env`, copied to CFS on 2026-11-23 (see "Data on CFS" below), promoted from the staging folder on 2026-11-21: 56 files, 3.4 GB, names and sizes checked; final code v1.1.0, 128 workers, `check_mcs_env_output.py --brute-force`): 100-km 2009-2020, 25-km 2009-2011, 3-km CTL 1995-2005 and 3-km TUNE 2019-2021 (the whole Cess2 record) pass for
  every year (29 of 29 files, 3,244 independently recomputed values agree). **OBS (ERA5) 2007-2017** (2026-11-21, from the user's pscratch copy): 11 yearly files with 29,155 to 31,704 tracks and 3.68 to 3.98 M rows each,
  42,341,919 rows in the combined file (980 MB), 0 samples without an ERA5 snapshot in every year, every year passes all checks with 120 (2007: 240) independently recomputed values and 0 mismatches. A year takes 11-12 min with
  128 workers on one node (14 min per year when two nodes read ERA5 at the same time; the work is I/O-bound).
* **13-km CTL and TUNE** (2026-11-30): one month each of CTL 1995-11 (overlapping restart files), CTL 2003-01 (partly written day) and TUNE 1995-04 pass every structural check
  (838 independently recomputed values, 0 mismatches); the missing snapshots of 2003-01 start at 2003-01-09 16:00-17:00, as the file contents require. Full records 1995-2005: all 22 yearly
  files pass with 140 recomputed values each (3,080 in total, 0 mismatches); the number of tracks equals that of the track file in both runs (425,747 and 430,223); the only samples without a
  snapshot are in CTL 2003 (3-h stream 464 samples = 0.08 %, 6-h stream 644 = 0.12 %). A year takes about 8 s with 128 workers.
* Scaling on real data (25-km, January 2010, 83,957 samples = 31 day-tasks): 220 s with 1 worker, 36 s with 16, 16 s with 64, 17 s with 128; **the output is identical bit for bit for 1, 16, 64 and 128 workers**.
  The unit of parallel work is one day of snapshots, so a month cannot use more than about 31-37 workers; a year (365 tasks) keeps 128 workers busy. One day of ERA5 snapshots costs about 45 s of one core
  (decompression of the 150 MB chunks of Q, R, W, TCWV and SP for 24 hours), the other sources a few seconds per day.
* `validate_humidity_formulas.py` (E3SM ne120, 7 times): `q850` from (T850, RH850) is +1.6 % (0.9 to 2.5 %) above the stored `Q850` with 5.0 % rms (2.9 to 6.9 %, p99 26 %); `RH700` from
  (T700, Q700) is 1.8 %-points (1.2 to 2.5) below the stored value with 5.0 rms. The model interpolates T, Q and RH to the level independently, so the SCREAM `q850` (derived from T and RH)
  carries about +1.6 % bias and a few % noise per cell, which averages down inside a circle; the 25-km `rh500` is derived in the consistent direction (from T and Q). The three saturation
  formulas (Bolton, Goff-Gratch, Murphy-Koop) differ by less than 0.2 %.

## Known facts about the input data

* SCREAM-decadal: 4 empty daily files in the 3-hourly stream (2002-12-10, 2003-06-28, 2004-05-14, 2006-01-21), 5 in the 6-hourly stream (+ 2001-07-18): the snapshots of those days are missing (NaN, recorded).
  On 1994-10-31 the files `-00000` and `-10800` overlap (7 and 3 duplicate times, the file modified last is used), two months before the first track. `lat`/`lon` are labelled `rad` but are degrees,
  `area` is off by a constant factor (only ratios are used), RH is a fraction.
* 3-km TUNE (Cess2): `VapWaterPath` only in `output.3hi_ne120pg2`, which ends 2020-04-10 so far: `prw` is NaN for later tracks (coverage recorded in the file); the newest file may be partly written.
* SCREAM-decadal ne256 (13-km): no empty daily file in 1994-10 .. 2006-07 (CTL) / 2007-09 (TUNE). CTL: the `-00000` and `-10800` (6-h: `-21600`) series overlap on 1995-10-01 ..
  12-16 (613 and 306 duplicate times; RH850, omega500 and liquid precipitation of the 3-h files are identical at the shared times on the three days compared). CTL 2003-01-09 is partly written (5 of 8 and 2 of 4 records), so 3 + 2 snapshots are
  missing. TUNE has no duplicate time: its extra file of 1995-04-01 `-00000` holds only the 00:00 record. All monthly files are complete (no empty month, unlike the 3-km CTL).
* E3SM: no `RH500` (derived from T500 + Q500 for the 25-km), no `Q500` for the 100-km (so no `rh500` there). Track longitudes are unwrapped (-207 ... 212), which only matters for code that assumes -180 ... 180.
* Relative humidity (corrected 2026-11-30; an earlier version of this line said the models use liquid water only, which is wrong): ERA5 `R`, SCREAM
  `RelativeHumidity` and E3SM `RELHUM` all use saturation over water above 0 C and over ice at cold temperatures. Checked by recomputing RH from each source's
  own temperature and humidity (monthly means, 145-155E 0-10N, one July): at -30 C and colder the stored value is within about 1 %-point of the value over
  ice (at -53 C 66.8 against 66.5 over ice and 40.6 over water for the 13-km run). They differ in how they pass from water to ice between 0 and about -20 C
  (about 600-400 hPa). One exception in this product: the **25-km along-track `rh500` is derived from `Q500` and `T500` over liquid water**
  (`mcsenv.derive.rh_from_q`), unlike the model's own `RELHUM` (in that check 73.9 over water against 74.5 stored at 500 hPa, -5 C).

## Composites by land / ocean with the robust-MCS selection (notebook)

`../Notebooks/mcs_resolution/analyze_mcs_env_composites_land_ocean.ipynb` joins the track statistics (`mcs_tracks_final_combined_*.parquet`) with these environment files, selects the **robust MCS tracks**
of Paccini et al. (2026) **inside the notebook**, splits them into ocean and land tracks with `pf_landfrac` (the convention of `plot_tropical_mcs_trackstats_all_sources.ipynb`: ocean = lifetime maximum
< 0.1, land = lifetime minimum > 0.9) and makes the distributions at initiation (her Fig. 4) and the median evolution -24 ... +24 h with the ERA5 interquartile range (her Fig. 5), plus the mean evolution of
`analyze_envvars_evolution.ipynb`. Only the *Configuration* cell is edited (files of the sources, circle diameter = 400 km = 200-km radius, filter parameters); the track file is taken from the metadata of the environment file, or from `tracks_file` of the configuration (set for the two observations of 2010-2020). Since 2026-11-23 the notebook reads the CFS copy `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/mcs_env/<source>/` and writes figures, composite tables and the robust track lists to `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/figures_resolution/mcs_env/` (the earlier outputs are in `$SCRATCH/mcs_env/figures/`); the plots have a dotted grid above the shaded band. Run it on a compute node (`jupyter nbconvert --execute`, kernel `pyflex26_3`; 2 min and 9.2 GB peak memory with the eight sources, 2026-11-30).

The criteria (tropics; first two steps non-MCS; MCS steps in one unbroken block; `isnan(start_split_cloudnumber) & isnan(end_merge_cloudnumber)`; `mcs_status` = 1 at the maximum of `total_rain`; duration <= 90th percentile (95th until 2026-12-02)
of the tracks that pass the others, per source and surface) are in `select_robust_tracks` / `apply_criteria`; the notebook prints the funnel and a **variants table** with the counts that the choices of the GSRM
repository code would give (3 initial steps, `sum(mcs_status) == mcs_duration`, status codes, land-fraction sum, no duration cut). With those options (`n_nonmcs=3, continuity='mcs_duration',
split_merge='status', ocean_rule='sum', duration_pct=None`) the functions reproduce Laura's pickles exactly (SCREAM 1,936 and ERA5 2,825 tracks, checked 2026-11-21 against her `MCS_filter` on her dense track files).
**Result of the first run (2026-11-21)**: the ocean composites of the 3-km CTL run agree with Laura's SCREAM Cess1 composites (TCWV within 3 %, RH850 within 1 %, Qv850 within 2 %) and those of ERA5 2007-2017 with her ERA5 2020 (TCWV within 0.5 %); omega500 after initiation is 10-40 % weaker here (circle size and track sets, see the notes at the end of the notebook).
**13-km CTL and TUNE** (added 2026-11-30, between 3-km TUNE and 25-km in `SOURCES`): every environment track is in its track file (100 %), and the robust ocean / land tracks are
31,267 / 24,410 (CTL) and 33,352 / 21,430 (TUNE). The composites of the other sources did not change (the values shown in both versions of the key-number tables are identical).
`../tests/test_mcs_env_notebook.py` runs the function cells of the notebook on synthetic tracks (every criterion removes a known track; ten deliberate mutations of the notebook code are caught).

**Since 2026-12-02 (v1.2, Laura's update of 2026-11-28):** the figures have 2 x 4 panels, TCWV, omega850, RH850, B<sub>L,CAPE</sub> / Qv850, omega500, RH500,
B<sub>L,SUBSAT</sub> (`PANEL_COLUMNS`); the duration cut is the 90th percentile of the GSRM code (`DURATION_PCT = 90`); the variants table compares with the
repository code of 2026-11-28 (two initial non-MCS steps; its circle land-fraction filter is not applied, `landfrac` allows a later test). The notebook also writes
`env_initiation_<source>.parquet` (the environment at initiation of every robust track with its lifetime total rain `total_total_rain`) to `figdir`, the input of two
new notebooks: `plot_mcs_env_bivariate_rain_land_ocean.ipynb` (Figs. 6-7 of the paper: median lifetime rain in the quintile cells of Qv850 / B<sub>L,SUBSAT</sub> /
B<sub>L,CAPE</sub> against omega850 (omega500 for the E3SM runs) and Qv850 against omega500, normalised per source, 2 x 4 pairs of sources, ocean and land) and
`plot_mcs_env_conditional_rain_land_ocean.ipynb` (Fig. 8: median lifetime rain with the interquartile range in fixed bins of B<sub>L,SUBSAT</sub>, B<sub>L,CAPE</sub>,
Qv850 and TCWV, all omega and ascending columns, 25 % taller, round bin-centre ticks). Run the composite notebook first. Tests: `../tests/test_mcs_env_rain_notebooks.py`.

## ERA5 copy and files

`era5_copy/README.md` (step-by-step Globus guide), `era5_copy/make_era5_globus_script.sh`, `verify_era5_copy.sh`. Code: `mcsenv/` (`config`, `derive`, `grid`, `tracks`, `fileindex`, `readers`, `extract`,
`outputs`), `extract_mcs_env.py`, `combine_mcs_env.py`, `gen_mcs_env_jobs.py` + `slurm_template.sh`, `check_mcs_env_output.py`, `validate_humidity_formulas.py`; tests in `../tests/test_mcs_env_*.py`.

## Data on CFS (inventory, copy of 2026-11-23; the two sources of 2010-2020 added on 2026-11-28, the two 13-km sources on 2026-11-30)

The processed near-storm environment is archived on CFS in `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/mcs_env/<source>/` (45 Parquet files, 3.62 GB, on 2026-11-23, plus 24 files, 3.64 GB, of the two sources of 2010-2020 on 2026-11-28, plus 24 files, 1.91 GB, of the two 13-km sources on 2026-11-30, plus the 603 MB GSMaP combined file of 2010-2017 on 2026-11-30, which the record notebook
`compare_mcs_env_gsmap_imerg_2010_2017.ipynb` reads from pscratch; group m1867). It is a plain copy of the pscratch production folder
`$SCRATCH/mcs_env` (`rsync -rt`, nothing deleted); a full-checksum dry run (`rsync -rcn`) reports no difference and the byte count agrees. Same file names as on pscratch; per source one file per year,
`mcs_env_<source>_<year>.parquet`, and one combined file `mcs_env_<source>_tropics_<first>_<last>.parquet` (what the composite notebook reads). Version 1.1.0 of the code, circle diameters 200 / 400 / 600 km,
nominal relative-time grid from -24 h (columns and units: "Output file" above).

| source | years | files (yearly + combined) | size (yearly files; the combined file is as large) | rows of the combined file | tracks | time step | variables | track statistics (CFS) |
|---|---|---|---|---|---|---|---|---|
| `OBS` (ERA5 + MCSMIP tracks) | 2007-2017 | 11 + 1 | 980 MB | 42,341,919 | 337,321 | 1 h | prw q850 rh850 rh500 omega850 omega500 | `mcs_global_v3/MCSMIP/stats/` |
| `OBS_2010_2020` (ERA5 + IMERGv7 tracks; added 2026-11-28) | 2010-2020 | 11 + 1 | 1,492 MB (v1.2) | 42,200,688 | 335,525 | 1 h | prw q850 rh850 rh500 omega850 omega500 BL_CAPE BL_SUBSAT BL_TOT landfrac | `mcs_global_v3/MCSMIP/stats/` |
| `GSMaP` (ERA5 + GSMaPv8 tracks; added 2026-11-28) | 2010-2020 | 11 + 1 (+ the v1.1 file 2010-2017) | 1,286 MB (v1.2) | 36,182,040 | 279,854 | 1 h | the same | `mcs_global_gsmapv8/MCSMIP/stats/` |
| `3km_CTL` | 1995-2005 | 11 + 1 | 616 MB (v1.2) | 17,695,566 | 413,609 | 3 h | prw q850 rh850 rh500 omega850 omega500 pr BL_CAPE BL_SUBSAT BL_TOT landfrac | `ne1024/stats/` |
| `3km_TUNE` (Cess2; tracking re-run of 2026-12) | 2019-2021 | 3 + 1 | 82 MB (v1.2) | 2,639,241 | 65,037 | 3 h | the same (`prw` and BL_* only until 2020-04-10) | `cess2/stats/` |
| `13km_CTL` (added 2026-11-30) | 1995-2005 | 11 + 1 | 640 MB (v1.2) | 18,277,812 | 425,747 | 3 h | prw q850 rh850 rh500 omega850 omega500 pr BL_CAPE BL_SUBSAT BL_TOT landfrac | `ne256/ctl/stats/` |
| `13km_TUNE` (added 2026-11-30) | 1995-2005 | 11 + 1 | 658 MB (v1.2) | 18,726,498 | 430,223 | 3 h | the same | `ne256/tune/stats/` |
| `25km` | 2009-2011 | 3 + 1 | 347 MB (v1.2) | 9,633,204 | 66,786 | 1 h | prw q850 rh850 rh500 omega500 pr BL_CAPE BL_SUBSAT BL_TOT landfrac | `E3SM_polun/ne120_remap_0.1deg/mcs_tbpf_hr2p0/stats/` |
| `100km` | 2009-2020 | 12 + 1 | 111 MB (v1.2) | 6,028,419 | 30,998 | 1 h | prw rh850 omega500 pr landfrac | `E3SM_polun/ne30_remap_0.1deg/mcs_tbpf_hr2p0/stats/` |

**v1.2 (2026-12-02):** the six model sources, `OBS_2010_2020` and `GSMaP` were extracted again with the buoyancy and the circle land fraction (`mcs_env_dev/v1.2`, every year
of the eight sources checked: 13,976 independently recomputed values, 0 mismatches; every v1.1 column of the yearly and combined files bit for bit identical), promoted to `$SCRATCH/mcs_env` (the v1.1 files are kept in
`/pscratch/sd/f/feng045/mcs_env_dev/v1.1_replaced/<source>/`) and copied to CFS (`rsync -rt` as below, one folder at a time; checksum dry run without difference, byte counts equal).
`OBS` (2007-2017) keeps v1.1 (no longer used by the notebooks).

**3-km TUNE re-extracted (2026-12-03)** against the Cess2 tracking re-run with the lat-lon pixel area (the first Cess2 tracking counted every pixel as 100 km2:
`../mcs_resolution/README.md`, section 3). `config/sources.yaml` reads the tropics Parquet of the re-run from `SCREAM-decadal/cess2/stats/`. 65,037 tracks
(54,010 before), 2,639,241 rows; checker `--brute-force`: all years pass, 516 recomputed values, 0 mismatches. The replaced v1.2 files are in
`/pscratch/sd/f/feng045/mcs_env_dev/v1.2_fixed_area_replaced/3km_TUNE/`, their CFS copy in `mcs_env/archive_20261202_fixed_area/3km_TUNE/`; the new files were
copied to CFS with the `rsync` below (checksum dry run without difference).

(the track statistics paths that start with `E3SM` are relative to `/global/cfs/cdirs/m1867/zfeng/`, the others to `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/`; the environment files name their track file in their metadata, so the join always uses the matching one). Not copied: the extraction caches
`_index` / `_parts`, the old figures and tables in `$SCRATCH/mcs_env/figures/` (the composite notebook regenerates them) and `mcs_env_dev`. The composite notebook reads this copy and writes its
figures, composite tables and robust-track lists to `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/figures_resolution/mcs_env/` (running it on the CFS copy reproduces the earlier tables and robust-track lists exactly). The processing folder stays on pscratch;
after a new extraction copy it again with
`rsync -rt --no-owner --no-group --no-perms --chmod=D2770,F660 --exclude=/figures --exclude=/monthly --exclude=_index --exclude=_parts $SCRATCH/mcs_env/ /global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/mcs_env/`.
The two 13-km sources were copied on 2026-11-30 with the same `rsync` options, one folder at a time (`$SCRATCH/mcs_env/13km_CTL/` to `mcs_env/13km_CTL/`, and so on);
the checksum dry run reported no difference and the byte counts agreed.
The two sources of 2010-2020 were copied with `../mcs_resolution/tracking/gsmap/publish_obs_data.py` (sha256 checked) and are in HPSS in the two
`analysis_stats_2010_2020.tar` archives ([../mcs_resolution/README.md](../mcs_resolution/README.md), section 8).
The monthly maps (`monthly/`) are in `/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/monthly_env/` (see `monthly/README.md`).

## Monthly-mean environment maps (1 degree)

`monthly/` makes the map companion of this product: monthly-mean `prw`, `hus850`, `hur500`, `wap500`, the humidity profiles `hus` / `hur` (1000-100 hPa),
2 m humidity and humidity layer means (CMIP names) of ERA5 and the SCREAM / E3SM runs on a global 1 degree grid, 12-month climatologies, and the notebooks
`../Notebooks/mcs_resolution/plot_global_env_climo_scream_e3sm_obs.ipynb` (ERA5 and model-minus-ERA5 maps, 60S-60N, all seasons) and
`plot_env_climo_profiles_scream_e3sm_obs.ipynb` (Qv and RH profiles of tropical boxes). One config file per dataset, shared code in `monthly/envmonthly/`;
see `monthly/README.md`.
