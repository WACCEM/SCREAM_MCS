# Coarsening MCS pixel-level files to 1° and hourly rain-rate histograms

> **Status (2026-11-25).** All 7 datasets are coarsened and histogrammed (13-km TUNE rerun on 2026-11-25 with its complete 1995-2005 files). Tests: `tests/test_rainhist_core.py`, `tests/test_rainhist_pipeline.py`.
> A copy of the histograms for the notebooks is on CFS (`/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/mcs_rainhist`). `OBS_2010_2020` and `GSMaP` (both observations, 2010-2020) were added on 2026-11-28.
> The bin-width study is in `Notebooks/mcs_resolution/explore_rainrate_hist_bins.ipynb` (figures in `/pscratch/sd/f/feng045/mcs_rainhist/bintest/figures/`).

The hourly MCS tracking pixel files (`mcstrack_YYYYMMDD_HHMMSS.nc`, 0.1° IMERG grid, 3600 x 1200) of OBS, SCREAM and E3SM are

1. **coarsened to a 1° grid** (360 x 120 cells, 60S-60N) with NCO `ncremap`: conservative means for `tb` and `precipitation` (and two MCS fields), nearest neighbour for the integer
   track-number masks, compressed;
2. **histogrammed**: hourly rain-rate histograms for total and MCS rain, ocean and land separately, one file per month, computed in a streaming, parallel way
   that scales with the number of hourly files and also runs on the 0.1° files.

## Quick start

```bash
cd /global/homes/f/feng045/program/scream/rainrate_hist
PY=/global/common/software/m1867/python/pyflex26.3/bin/python
salloc --nodes=1 --qos interactive --time 04:00:00 --constraint cpu --account=m1867      # compute node for the steps below

$PY coarsen_1deg.py build-maps  --config config/OBS.yaml       # once: SCRIP files, 2 weight files (2 min), checks   (already in maps/)
$PY coarsen_1deg.py make-landmask --config config/OBS.yaml     # once: land mask at 1°                                  (already in maps/)
$PY gen_rainrate_jobs.py --config config/OBS.yaml              # checks the input, writes jobs/OBS/{plan.txt,coarsen.sbatch,hist.sbatch,submit.sh}
cat jobs/OBS/plan.txt                                          # what will run
bash jobs/OBS/submit.sh                                        # coarsen array job, then the histogram job (afterok)

# or by hand on a compute node
$PY coarsen_1deg.py run --config config/OBS.yaml --workers 128
$PY coarsen_1deg.py check-outputs --config config/OBS.yaml
$PY coarsen_1deg.py verify --config config/OBS.yaml --n 20 --start 2010-01-01 --end 2010-12-31     # numpy check of 20 files
$PY calc_rainrate_hist.py run --config config/OBS.yaml --workers 128
$PY calc_rainrate_hist.py combine --config config/OBS.yaml
$PY calc_rainrate_hist.py check --config config/OBS.yaml
$PY calc_rainrate_hist.py verify --config config/OBS.yaml --month 2010-07        # numpy.histogram check of one month
```

The generator only writes files, it never submits. The weights and the land mask are shared by all datasets (`/pscratch/sd/f/feng045/mcs_rainhist/maps/`).

## How it works in a nutshell

Three layers: **`ncremap`** (NCO) regrids; **Python** reads and writes the files and checks them; a **process pool** (`concurrent.futures`, one worker per core) runs many chunks at once.
Across nodes a SLURM job array deals the chunks round-robin (`--task-id/--n-tasks`).

```mermaid
flowchart TD
    A["pixel files<br/>(0.1°, hourly)"] --> B["chunk of 6 files"]
    B --> C["Python: read,<br/>derive MCS fields"]
    C --> D["ncremap -m conserve<br/>tb, precip, MCS fields"]
    C --> E["ncremap -m neareststod<br/>track numbers"]
    D --> F["Python: check,<br/>1 file per hour"]
    E --> F
    F --> G["1° files<br/>mcstracking_1deg/"]
    G --> H["histogram step<br/>1 task = 1 day"]
    H --> I["1 file per month<br/>→ combined file"]
```

For one chunk (`coarsen.process_chunk`) the commands are (an example, the temporary folder is removed afterwards):

```bash
# 1. Python writes two temporary files (6 time steps): floats (tb, precipitation, mcs_cloud_fraction, mcs_precipitation) and integers (3 track-number masks)
# 2. conservative means, missing if less than half of the cell (by area) is valid
ncremap --no_stdin --no_cll_msr -t 1 --fl_fmt=netcdf4 -L 1 -m map_imerg0p1_to_g1deg_conserve.nc --rnr_thr=0.5 \
        -v tb,precipitation,mcs_cloud_fraction,mcs_precipitation  cons_in.nc  cons_out.nc
# 3. nearest neighbour for the integers
ncremap --no_stdin --no_cll_msr -t 1 --fl_fmt=netcdf4 -L 1 -m map_imerg0p1_to_g1deg_neareststod.nc \
        -v cloudtracknumber,pcptracknumber,cloudnumber  nn_in.nc  nn_out.nc
# 4. Python checks every hour and writes one compressed file per input file (hidden .part file, renamed when complete)
```

## Data sets

| name | what | input (`mcstracking`) | period | calendar | files | 1° output |
|---|---|---|---|---|---|---|
| `OBS` | IMERG V7, MCSMIP tracking | `/global/cfs/cdirs/wcm_shr/gsharing/MCS_Global/V3/MCSMIP/mcstracking_mcsmip/<period>/` | 2007-2017 | standard | 96,394 | `/pscratch/sd/w/wcmca1/MCSMIP/mcstracking_1deg/<period>/` (the CFS folder is not writable by feng045) |
| `OBS_2010_2020` | the input of `OBS`, over the period of `GSMaP` (2026-11-28) | as `OBS` | 2010-2020 | standard | 96,410 | as `OBS` (its 70,112 files of 2010-2017 are used as they are; 26,298 files of 2018-2020 were added); histograms on CFS: `mcs_rainhist/OBS_2010_2020/` |
| `GSMaP` | GSMaPv8 `hourlyPrecipRate` + MergIR, MCSMIP tracking ([../mcs_resolution/tracking/gsmap](../mcs_resolution/tracking/gsmap/README.md), 2026-11-28) | `/pscratch/sd/w/wcmca1/GSMaP/mcs_tbpf/<year>/mcstracking/<period>/` | 2010-2020 | standard | 96,410 | `.../GSMaP/mcs_tbpf/<year>/mcstracking_1deg/<period>/`; histograms on CFS: `mcs_rainhist/GSMaP/` |
| `3km_CTL` | SCREAM ne1024 (3 km) | `/pscratch/sd/w/wcmca1/SCREAM-decadal/mcs_tbpf/ne1024/<year>/mcstracking/<period>/` | 1995-2005 | noleap | 96,335 | `.../ne1024/<year>/mcstracking_1deg/<period>/` |
| `3km_TUNE` | SCREAMv1 Cess2, tracking re-run of 2026-12 (lat-lon pixel area; 1° files and histograms made again on 2026-12-03) | `/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs/mcstracking/<period>/` | 2019-08-03 .. 2021-03-05 | noleap | 13,920 | `.../mcs/mcstracking_1deg/<period>/`; those of the first tracking: `.../SCREAMv1-cess2/mcs_archive_20261202_fixed_area/mcstracking_1deg/`, its histograms: `mcs_rainhist/archive_20261202_fixed_area/3km_TUNE/` (pscratch and CFS) |
| `13km_CTL` | SCREAM ne256 control (13 km) | `.../mcs_tbpf/ne256/ctl/<year>/mcstracking/<period>/` | 1995-2005 | noleap | 96,352 | `.../ne256/ctl/<year>/mcstracking_1deg/<period>/` |
| `13km_TUNE` | SCREAM ne256 tuned (13 km) | `.../mcs_tbpf/ne256/tune/<year>/mcstracking/<period>/` | 1995-2005 | noleap | 96,360 | `.../ne256/tune/<year>/mcstracking_1deg/<period>/` |
| `25km` | E3SM ne120 | `/pscratch/sd/f/feng045/E3SM_polun/ne120_remap_0.1deg/mcs_tbpf_hr2p0/<year>/mcstracking/<period>/` | 2009-2011 | noleap | 26,281 | `.../<year>/mcstracking_1deg/<period>/` |
| `100km` | E3SM ne30 | `.../ne30_remap_0.1deg/mcs_tbpf_hr2p0/<year>/mcstracking/<period>/` | 2009-2020 | noleap | 105,131 | `.../<year>/mcstracking_1deg/<period>/` |

Output file names and period folders are those of the input (`output.replace` of the dataset config). **Where everything is written:** the 1° pixel files go to the `mcstracking_1deg` folder beside `mcstracking` (column "1° output"; the IMERG ones to the wcmca1 folder because the CFS source is read-only for the user);
the histograms (month files, combined file), the CSV reports and the temporary files go to `/pscratch/sd/f/feng045/mcs_rainhist/<dataset>/` (`work_root` of `config/common.yaml`); the maps are in `/pscratch/sd/f/feng045/mcs_rainhist/maps/`.

* **Known gaps of the SCREAM extraction (2026-11-24).** 3 km: 24 hours missing in 2003 (June). 13 km CTL: 8 hours in 2003. 13 km TUNE: complete since 2026-11-25 (the files of 1997, 2000, 2003 and 2004 that a zstash extraction had left in its cache folder were moved into place and the dataset was rerun: 132 months, none flagged).

* **Grids.** All pixel files are on the 0.1° IMERG grid, 180W-180E, cell centres at x.x5. SCREAM ne1024 files hold 65S-65N (1300 rows) and their axes were rounded through float32 (up to 6e-6° off): the rows beyond 60° are cut
  and the axes are accepted within 1e-4°. The 1° cells are exact 10 x 10 blocks of source cells (centres ±59.5, ±179.5).
* **Missing hours.** IMERG has 0-11 missing hours per year (`plan.txt` lists them; 2008, 2012, 2016 are leap years); the model data are complete except the hour 00:00 of 1 January of the first SCREAM year.
  The histogram files record `hours_found` and `hours_expected` of every month; a month with fewer than 95 % of its hours is flagged (and kept).
* **Duplicate hours.** The E3SM year folders hold 00:00 of 1 January of the next year in both folders. Both copies are coarsened (the output keeps the folder structure); the histogram step uses the copy of the folder whose period contains the time.
* **Time stamps** are those of the pixel files (IMERG: half past the hour; SCREAM and E3SM: the end of the hour), month = month of the time stamp.

## Coarse files (1°)

`<root>/mcstracking_1deg/<period>/mcstrack_YYYYMMDD_HHMMSS.nc`: one time step, dimensions `time`, `lat` 120, `lon` 360, NetCDF4 with deflate level 4 and shuffle, chunks `(1, 120, 360)`; **0.3 MB per file (2.6 GB per year, 45 times smaller than the 0.1° files)**.

| variable | type | how it is made |
|---|---|---|
| `tb`, `precipitation` | float32, NaN = missing | conservative (area-weighted) mean of the valid 0.1° pixels; missing if less than 50 % of the cell is valid (`--rnr_thr=0.5`) |
| `mcs_cloud_fraction` | float32 0..1 | share of the cell under MCS cloud shields: mean of the 0/1 mask `cloudtracknumber > 0` |
| `mcs_precipitation` | float32, NaN = missing | cell mean of the rain of the MCS pixels only (the rain where the mask is 1, 0 elsewhere), over the same valid pixels as `precipitation`: `precipitation - mcs_precipitation` is the non-MCS rain, and the area integral of `mcs_precipitation` is the MCS rain of the 0.1° rain maps |
| `cloudtracknumber`, `pcptracknumber`, `cloudnumber` | int32, 0 = none | nearest neighbour: the source pixel nearest to the cell centre (one of the 4 central pixels of the block, ESMF breaks the tie); track numbers stay integers, so PyFLEXTRKR readers work |
| `time`, `base_time`, `lat`, `lon`, `latitude`, `longitude` | | time as in the pixel file; 1-D axes and the 2-D arrays that the PyFLEXTRKR readers look for |

Global attributes: the source file's, plus `source_file`, `source_grid`, `coarsen_conservative`, `coarsen_nearest_neighbour`, `mcs_definition`, `nco_version`, `history`.

**Why two MCS fields besides the nearest-neighbour masks.** A nearest-neighbour mask samples one pixel of 100: it is right on average but noisy at the edges of cloud shields, and the rain of "boxes with an MCS pixel at the centre" is not the MCS rain.
In two days of OBS (tropics) the nearest-neighbour mask holds 60.4 % of the rain, the cell fraction >= 0.5 holds 60.3 %, and the exact MCS rain is 66.0 % (the 0.1° value; `mcs_precipitation` reproduces it to 1e-5).
Use `mcs_precipitation` (histogram category `mcs_rain`) for **MCS rain amounts and their contribution by rain rate**, and `mcs_frac` or `mcs_nn` for **the PDF of the rain rate in cells that are MCS**.

### Weights: why `ncoaave`

The conservative map is made with ncremap's own area-average algorithm `ncoaave`. ESMF (`esmfaave`) and TempestRemap (`traave`) treat cell edges as great circles; between 0.1° and 1° cells that
leaves **sliver weights into the neighbouring blocks** (424,800 of 4.74 M weights, weights per cell 100..110, row sums down to 0.9994; `--line_type cartesian` changes nothing), so the 1° value is not the mean of its 100 pixels.

| map | built in | weights | check (`check-weights`) |
|---|---|---|---|
| `conserve` (`ncoaave`) | 18 s | 4,320,000 = 100 per 1° cell | row sums 1 to 1e-9, weights = exact block area fractions (sin of the latitude edges) to 1e-14 |
| `neareststod` (ESMF) | 110 s | 43,200, one per cell | all weights 1, all pointing to one of the 4 central source cells of their own block |

## Histograms

`calc_rainrate_hist.py run` reads the coarse files (or, with `--source native`, the original 0.1° files with the same code: the MCS fields are then derived from the mask) and writes
`<work_root>/<dataset>/partial/rainhist_<dataset>_<YYYYMM>.nc`, one per month (atomically); `combine` stacks them in `rainrate_hist_<dataset>_<start>_<end>.nc` (dimension `month`).
Work folder `/pscratch/sd/f/feng045/mcs_rainhist/<dataset>/`; reports (one CSV row per chunk with the seconds of each step) in `_reports/`.

**What is counted** (dimension order of every variable: `month, region, surface, category, stat, bin`):

| dimension | values |
|---|---|
| `region` | lon/lat corner boxes of `common.yaml`, cells selected by their centre. **`tropics` = 20S-20N, 180W-180E**, the box of the tropical MCS subsets (`REGIONS` in `scripts/combine_filter_mcs_trackstats.py`). 30S-30N (composites notebook, Hillman et al., Gettelman et al.) and 30-60° are commented in the config: uncomment and rerun the histogram step (minutes) |
| `surface` | **`ocean` (water >= 99 %), `land` (water <= 20 %)**, `coast` (in between) and `all`; the water fraction is the IMERG 0.1° land mask coarsened conservatively (thresholds of the DYAMOND rain-rate PDFs, config keys) |
| `category` | `total` (every cell); `mcs_nn` (nearest-neighbour `cloudtracknumber` > 0); `mcs_frac` (`mcs_cloud_fraction` >= 0.5); `mcs_rain` (the value of `mcs_precipitation`: the rain of the MCS pixels only) |
| `stat` | `count` (cells), `count_area` (cells x cos latitude), `rain` (sum of the rain rate, mm/h), `rain_area` (sum of rain rate x cos latitude) |
| `bin` | the bin set: `hist_log100` (600 bins) and `hist_lin0p1` (3000 bins); edges in `bin_edges_*`, centres in `bin_center_*` |

Rain rate R > 0 is in `hist_<set>`, `below_<set>` (R under the first edge) or `above_<set>`; `zero` counts the cells with R <= 0 and `valid` all cells with a value, so `valid = zero + below + bins + above`
and the `rain` of `valid` is the total rain; missing cells are counted nowhere. `hours_found`, `hours_expected`, `files_failed` and `month_flag` describe every month. At 1° the **coast** cells are in neither ocean nor land (see below).

### The bins

**Stored: 100 log-spaced bins per decade (2.3 % wide) from 0.001 to 1000 mm/h, plus 3000 linear bins of 0.1 mm/h to 300 mm/h**, with counts and rain sums; **plotted: neighbouring bins added up** (`analysis.rebin`) to 50, 25, 20 or 10 per decade, or with `analysis.adaptive_edges`
(merge from the top until every bin has at least 100 cells). The study on 2010 (OBS and E3SM 100 km, tropics, 1°; `Notebooks/mcs_resolution/explore_rainrate_hist_bins.ipynb`):

| option | highest rain rate whose bin has >= 100 cells (mm/h): OBS ocean / OBS land / E3SM ocean | median relative error 1-20 mm/h (OBS ocean / E3SM ocean) | empty bins below 50 mm/h (OBS ocean / E3SM ocean) |
|---|---|---|---|
| log 100 per decade | 30.9 / 15.5 / 10.5 | 0.7 % / 2.2 % | 0 / 36 |
| log 20 per decade | 39.8 / 20.0 / 15.8 | 0.3 % / 1.0 % | 0 / 6 |
| log 10 per decade | 50.1 / 25.1 / 15.8 | 0.2 % / 0.7 % | 0 / 2 |
| linear 0.01 mm/h (10,000 bins) | 12.8 / 7.6 / 5.4 | 7.6 % / 50 % | 1439 / 3474 |
| linear 0.1 mm/h | 21.1 / 12.1 / 8.9 | 2.4 % / 16 % | 36 / 296 |
| linear 1 mm/h | 33.0 / 18.0 / 14.0 | 0.8 % / 4.9 % | 0 / 28 |

* **Log bins are the right choice**: a bin of constant width in log10(R) has the same relative width at every rain rate, so the noise grows smoothly toward the tail and the density per decade, `p = n / (N Δlog10 R)`,
  keeps the simple "count / total" form of equal bins; a linear-axis PDF is `p = n / (N ΔR)` from the same stored bins (`analysis.pdf(kind="dR")`).
* **Linear 0.01 mm/h bins are not recommended**: 10,000 bins, 10 % noise already above 13 mm/h (OBS ocean) and 5 mm/h (E3SM 100 km), thousands of empty bins; the fine resolution they give at weak rain
  (a 0.01 mm/h bin at 0.1 mm/h is 10 % wide) is what 20 bins per decade give (12 % wide) with 80 bins instead of 10,000.
* The tail is noisy for every width because it is short of samples: E3SM at 100 km has no cell above about 20 mm/h at 1° and hourly resolution. A decade of data has about 10 times more cells per bin; use `adaptive_edges` or draw bins with fewer than 100 cells as markers.
* The old analysis threshold (rain below 1 mm/h is not reliable in IMERG at 0.1°) is the argument `min_rain` of `analysis.pdf`, `contribution`, `percentile`: bins below it are left out and the density is normalized to the cells above it.
  `analysis.share_below` gives the share of the rain amount that a threshold leaves out.

```python
import xarray as xr
from rainhist import analysis as A
ds = xr.open_dataset("rainrate_hist_OBS_200701_201712.nc")
s = A.sum_months(ds, season="JJA", years=range(2007, 2018))               # one sum over the selected months
x = s["hist_log100"].sel(region="tropics", surface="ocean", category="mcs_frac")
edges = ds["bin_edges_log100"].values
e20 = A.log_edges(20)                                                     # 20 per decade: every 5th stored edge
cnt, rain = A.rebin(x.sel(stat="count").values, edges, e20), A.rebin(x.sel(stat="rain").values, edges, e20)
centre, p = A.pdf(cnt, e20, kind="dlog10", min_rain=1.0)                  # df/dlog10(R) of the cells with R >= 1 mm/h
share = A.contribution(rain, e20, min_rain=1.0)                           # share of the rain amount of each bin (exact sums)
p999 = A.percentile(cnt, e20, [99.9], min_rain=1.0)
```

### The earlier approach (DYAMOND notebook): what stays valid

* Count / sum of counts with equal bins is a correct probability per bin. It is conditional on the cells in the binned range (1 to 300 mm/h there): keeping the 1 mm/h threshold is a choice, and the new files still count the cells below it.
* The contribution to the rain amount `count x bin value / sum` is biased: `bins_pcp[:-1]` (the left edge) was stored as the bin value, so the first 1 mm/h bin [1, 2) is weighted as 1 although its cells average about 1.5 mm/h
  (16 % low for OBS tropical ocean; the bin centre is 4 % high there; below 1 % for 20 log bins per decade). The new files hold the sum of the rain of the cells of each bin, so the share is exact for any bin width.
* The denominator "sum of all bins" leaves out the rain below the lowest bin: `share_below` reports it.
* `np.histogram` on a lazily loaded xarray array reads everything: a month at 0.1° is about 12 GB per field. The streaming accumulation gives the same counts with a memory that does not depend on the length of the record (one day per task).
* Pixels at 60° have half the area of equatorial ones: the `*_area` statistics weight by cos(latitude) (it makes little difference in 20S-20N).

## What changes at 1°

* **Coastal cells.** A 1° cell with 20-99 % water is neither ocean nor land (the thresholds of the 0.1° analysis): in two OBS days 8 % of the tropical cells are coast, and the ocean and land rain of the 1° histograms is 6 % and 5 % below the
  per-pixel 0.1° totals; the sum `ocean + land + coast` equals the total. Change `hist.ocean_min_water` / `hist.land_max_water` to use other thresholds (for example a majority rule) and rerun the histogram step.
* **MCS masks** see above: use `mcs_rain` for amounts, `mcs_frac` for rain rates in MCS cells.
* Weak rain is averaged over 100 pixels (IMERG 0.005 mm/h, E3SM 0.0072 mm/h steps at 0.1°), so the 1° PDF has no spikes at the quantization steps of the pixel files; at 0.1° bins narrower than about 0.3 mm/h would show them.

## Configuration (YAML)

`config/common.yaml` (shared) and `config/<dataset>.yaml`; a dataset file may hold `coarsen:` or `hist:` sections that replace keys of the common file. Every key is commented in the files.

| key | meaning |
|---|---|
| `work_root`, `maps_dir`, `tmp_dir` | histogram / report / log folder, maps folder, temporary files of the coarsening (null = `<work_root>/<dataset>/_tmp`; not `/tmp`, a RAM disk on compute nodes) |
| `nco_bin`, `python` | E3SM-unified NCO / ESMF programs, Python environment (pyflex26.3) |
| `source_grid`, `target_grid` | edges and cell sizes; the target cells must be whole blocks of source cells. The SCRIP files are written from them (the existing `SCRIP_IMERG.nc` matches to 1e-6°) |
| `landmask` | percent-water file on the source grid |
| `coarsen.conserve_alg`, `weight_options`, `rnr_thr`, `deflate`, `chunk_hours`, `*_var`, `*_vars` | algorithm of the conservative map; ESMF options for the nearest-neighbour map; valid-area threshold; compression; hourly files per task; variable names |
| `hist.bin_sets` | `kind: log` (`per_decade`, `min_exp`, `max_exp`) or `kind: linear` (`step` = 1/integer, `min`, `max`); the name is part of the variable names |
| `hist.regions`, `ocean_min_water`, `land_max_water`, `mcs_frac_min`, `min_hours_fraction` | corner boxes; surface thresholds; MCS cell fraction; month flag threshold |
| dataset: `calendar`, `period`, `input.glob`, `output.replace` | `standard` / `noleap`; first and last day (inclusive); pixel files; text replaced once in the path to give the 1° path |
| dataset: `slurm` | account, qos, time, nodes, `est_files_per_min_node` (for `plan.txt`) |

## Commands

| command | purpose |
|---|---|
| `coarsen_1deg.py build-maps` / `check-weights` / `make-landmask` | SCRIP files, weights, checks, land mask (once) |
| `coarsen_1deg.py run [--start --end --workers --task-id --n-tasks --overwrite --dry-run --chunk-hours --tmp-dir --label]` | coarsen the period; existing files are skipped; CSV report in `<work_root>/<dataset>/_reports/` |
| `coarsen_1deg.py verify [--n --start --end]` | numpy block means vs the files (conservative to float32 rounding, track numbers = a central pixel) |
| `coarsen_1deg.py check-outputs [--start --end]` | files per folder against the pixel files, leftovers (`.part`) |
| `calc_rainrate_hist.py run [--source coarse\|native --start --end --workers --task-id --n-tasks --overwrite]` | month files |
| `calc_rainrate_hist.py combine` / `check` / `verify --month` | combined file, completeness, `numpy.histogram` check of a month |
| `gen_rainrate_jobs.py --config C [--nodes --time --hist-time --qos --account --workers --out-dir]` | plan and SLURM scripts |
| `checks/build_bin_notebook.py` | writes the bin-width notebook |
| `checks/daily_pdf_vs_hillman.py --config config/3km_CTL.yaml --years 1996 1997` | daily-mean PDF of the 1° files against Hillman et al. Fig. 4a/b (check by eye; normalized over all days) |

## Performance (one Perlmutter CPU node, 128 workers)

Measured on the 2010 runs (production folders, 2026-11-24):

| step | files | wall | files/min | notes |
|---|---|---|---|---|
| coarsen OBS 2010 (CFS, 13 MB per file) | 8,760 | 228 s | 2,301 | 0 failed |
| coarsen E3SM 100 km 2010 (pscratch, 4.8 MB per file) | 8,761 | 215 s | 2,447 | 0 failed |
| coarsen SCREAM 3 km CTL 1996-1997 (pscratch, 27 MB per file) | 17,520 | 486 s | 2,162 | 0 failed |
| histograms OBS / 100 km 2010, with the extra test bin sets | 8,760 each | 17 s / 16 s | about 31,000 | 12 months each |
| histograms of the native 0.1° files (2 OBS days) | 48 | 19 s with 48 workers | about 150 | |

Per chunk of 6 files one worker needs about 4 s to read (cold CFS), 1.5 s for the two `ncremap` calls (a map file is 0.5 GB but ncremap reads only the weights) and 0.4 s to write. Node memory is about 0.5 to 1 GB per worker (`gb_per_worker` 2.0 is the default for the worker count).
Production totals (`plan.txt` of the 7 datasets): 504,164 files, of which 35,089 exist (OBS and E3SM 100 km 2010, SCREAM 3 km 1996-1997, one day of each 13-km run); 469,075 to do: about 3.4 node-hours (one job per dataset, 30-45 min each) and 141 GB of output (0.3 MB per file), as many new inodes on the file-system quota of the owner of the files (feng045: 3.7 M of 10 M used).

## Checks that were run

| check | result |
|---|---|
| weights (`check-weights`) | conservative: 100 weights per cell, sums 1, equal to the exact block area fractions to 1e-14; nearest neighbour: one weight of 1 on a central pixel; the SCRIP files equal the existing `SCRIP_IMERG.nc` |
| coarse files vs an independent numpy block mean (5 datasets, real files; `verify_file`) | conservative fields to float32 rounding (6e-8 relative), track numbers = a central pixel, 1 cell at the exact 0.5 valid-area tie decided by rounding |
| area-integrated rain and MCS rain at 1° vs 0.1° | equal to 1e-6 (tests) and 1.0000 on two real days |
| `verify` on the real 2010 output | OBS and E3SM 100 km sample files agree |
| histogram month vs `numpy.histogram` on full arrays (`verify`), real OBS and 100 km July 2010 | identical for every region, surface, category and bin set: counts exact, rain sums to 1e-9 |
| end to end against a published figure: daily-mean rain of SCREAM 3 km CTL 1996-1997 made from the hourly 1° files, tropics 30S-30N (`checks/daily_pdf_vs_hillman.py`; figure in `/pscratch/sd/f/feng045/mcs_rainhist/3km_CTL/checks/`) | df/dlog10(P) peaks at 0.41 near 1.95 mm/day (all tropics) and 0.29 near 6.5 mm/day (land); Hillman et al. (2026) Fig. 4a/b show about 0.42 near 2 and 0.32 near 7 (different years and land mask, peak read from the figure) |
| restart, corrupt pixel file, leftovers of a killed run | a rerun skips existing files; a bad file fails alone and is named; old `.part` files and `chunk_*` folders are removed (2 h) |
| 68 tests; mutation check: 47 deliberate code changes made in a copy of the code, one at a time | all 47 make a test fail |
| 13-km data sets (one day each of ne256 CTL and TUNE, real files) | 24 files coarsened with 0 failures, 6 files verified against numpy each, the month histogram identical to `numpy.histogram` |

## Operations

* **Restart / fill gaps.** `run` skips coarse files that exist (files appear under their final name only when complete); resubmit `coarsen.sbatch`, then `check-outputs`. The histogram step skips a month only if its file is current: the hours it found equal the input files that exist now and, with the files it could not read, the pixel files of the month now in the input (`histrun.month_is_current`); a month made while files were missing is therefore redone automatically when they appear (`--overwrite` redoes every month). A failed file is listed in the CSV and the log and never stops the run.
* **New years of SCREAM.** Change `period.end` in the config (and regenerate the jobs): only new files are coarsened and only new or changed months are histogrammed; `combine` again.
* **`exclude_years`** (dataset config, a list of years, null / absent = none) leaves years out of everything while their extraction is incomplete (no dataset uses it now); `plan.txt` prints them. Remove the key when the data are complete and rerun the jobs.
* **New region or bins.** Edit `hist.regions` / `hist.bin_sets` (and the surface thresholds), `run --overwrite`: the 1° files are not touched.
* **0.1° histograms.** `calc_rainrate_hist.py run --source native` reads the original files with the same code; the grid is the source grid and the land mask the original one. One day per task at 0.1° is about 24 x 0.4 s of work per worker; give the node 1.5 GB per worker (`hist.gb_per_worker`).
* **A new data set.** Copy a dataset config (input glob, period, calendar, `output.replace`); the maps are shared as long as the pixel files are on the IMERG 0.1° grid.
* **Quota.** 294k files are new inodes of the user that writes them (the IMERG files go to the wcmca1 tree but are owned by feng045); the group has write access (`umask 002`).

## HPSS backup of the 1° files

| source | HPSS | tool | member paths relative to |
|---|---|---|---|
| SCREAM ne1024, ne256 CTL and TUNE (289,047 files) | `/home/f/feng045/SCREAM-decadal` (the zstash archive of the pixel files, updated) | zstash | `.../SCREAM-decadal/mcs_tbpf` |
| SCREAM Cess2 = 3-km TUNE (13,920), tracking re-run of 2026-12 | `/home/f/feng045/SCREAMv1-cess2_mcs_latlon` (zstash archive of the whole tracking tree: `../mcs_resolution/tracking/scream_cess2/hpss/slurm_zstash_cess2_latlon.sbatch`); also in `/home/f/feng045/SCREAMv1-cess2` by a zstash update (`.../hpss/slurm_zstash_cess2_update.sbatch`, job 62537405 started 2026-12-03, new tars after `0000ae`; state: the log in `../docs/PLAN_mcs_environment.md`) | zstash | `.../SCREAMv1-cess2/mcs` (new archive); `.../SCREAMv1-cess2` (old archive, members `mcs/mcstracking_1deg/...`) |
| SCREAM Cess2, first tracking (13,920; now in `.../SCREAMv1-cess2/mcs_archive_20261202_fixed_area/`) | `/home/f/feng045/SCREAMv1-cess2` (zstash, tars up to `0000ae`; members `mcs/mcstracking_1deg/...`. Once the update of the row above is complete, the same names are also stored from the re-run, and `zstash extract` returns the newest copy, i.e. the re-run's) | zstash | `.../SCREAMv1-cess2` (the old name of the folder) |
| IMERG V7, 2007-2020 (122,692; 2018-2020 added 2026-11-28) | `/home/f/feng045/SCREAM-decadal/IMERGv7` (its own zstash archive) | zstash | `.../MCSMIP` |
| GSMaPv8, 2010-2020 | in the yearly archives of the tracking outputs, `/home/f/feng045/GSMaP/mcs_tbpf/<year>.tar` ([../mcs_resolution/README.md](../mcs_resolution/README.md), section 8) | htar | `.../GSMaP/mcs_tbpf` |
| E3SM 25 km and 100 km (26,281 and 105,131) | `/home/f/feng045/E3SM_polun/<model>_remap_0.1deg/mcs_tbpf_hr2p0_mcstracking_1deg.tar` | htar | the model folder (`docs/hpss_e3sm.md`) |

`hpss/slurm_zstash_1deg.sbatch` (xfer QOS, `TARGET=scream|cess2|imerg`) runs the three zstash archives; its header lists the steps. `TARGET=cess2` now
stops at once: it archived the 1° files of the first Cess2 tracking, and the folder holds those of the re-run, which are in the new archive and (by the
update script above) in the old one. In short: the number
of files on disk must be the expected one; for an update the `--dry-run` list must be exactly the 1° files that are not in the index, and a dated copy
of `index.db` is made in HPSS first; afterwards `index.db` is read back from HPSS (every file with its size and time, tar sizes) and `zstash check`
reads the tars back and compares the md5 of every file. Submitting a job again continues from what HPSS holds (use it too when files were added).
`hpss/check_zstash_1deg.py` holds the checks.

Two things to know about zstash (v1.6.1, E3SM unified): `create`, `update` **and `check` exit 0 even when files fail** (the job reads their messages
instead); and **only `extract` and `check` have `--workers`** (`create` / `update` build one tar at a time).

```bash
# restore: load zstash, go to the folder that plays the role of the source root above, name the files
source /global/common/software/e3sm/anaconda_envs/load_latest_e3sm_unified_pm-cpu.sh
cd $SCRATCH/restore
zstash extract --hpss=/home/f/feng045/SCREAM-decadal "ne256/tune/1997/mcstracking_1deg/*"
```

After a parallel `zstash extract --workers=N`, count the files on disk: when a transfer from tape is retried, that worker can extract into the cache
folder `zstash/<path>` while the log reports no failure.

## Files

`rainhist/` (package: `config`, `ncotools`, `grids`, `files`, `coarsen`, `hist`, `histrun`, `runner`, `analysis`), `coarsen_1deg.py`, `calc_rainrate_hist.py`, `gen_rainrate_jobs.py`, `config/`, `checks/`, `hpss/` (zstash backup of the 1° files), `jobs/` (generated, git-ignored).
Tests: `tests/test_rainhist_core.py` (bins, configuration, file lists, streaming histogram against numpy, analysis, grids; no NCO), `tests/test_rainhist_pipeline.py` (real ncremap on a toy grid: weights, pool, restart,
histograms, native vs coarse, CLIs, generator). Run on a compute node: `python -m pytest tests/test_rainhist_core.py tests/test_rainhist_pipeline.py`.
