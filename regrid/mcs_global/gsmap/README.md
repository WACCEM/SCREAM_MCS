# Combined MergIR Tb + GSMaP V8 hourly files (input of the GSMaPv8 MCS tracking)

One file per hour, 2010-2020, in the layout of the combined MergIR Tb + IMERG V07B files that the global MCS tracking reads, with the IMERG
field replaced by GSMaP. Tracking: [../../../mcs_resolution/tracking/gsmap](../../../mcs_resolution/tracking/gsmap/README.md).

| | |
|---|---|
| Tb input | `/global/cfs/cdirs/wcm_shr/gsharing/MCS_Global/IR_IMERG_Combined_V07B/<year>/merg_<YYYYMMDDHH>_10km-pixel.nc` (only `Tb` and the coordinates) |
| GSMaP input | `/pscratch/sd/w/wcmca1/GSMaP/orig/<year>/gsmap_mvk.<YYYYMMDD>.<HH>00.v8.0000.<0 or 1>.nc` (`GSMaP_RNL_V8`, extracted from HPSS `/home/f/feng045/GSMaP/orig/<year>.tar`) |
| output | `/pscratch/sd/w/wcmca1/GSMaP/IR_GSMaP_Combined_V8/<year>/merg_<YYYYMMDDHH>_10km-pixel.nc` (about 24 MB each, 2.3 TB in all) |
| variable | **`hourlyPrecipRate`** (satellite-only), not the gauge-adjusted `hourlyPrecipRateGC` |
| HPSS backup of the output | `/home/f/feng045/GSMaP/IR_GSMaP_Combined_V8/<year>.tar` and `_reports.tar` (htar, members `<year>/...`; state and restore commands: [../../../mcs_resolution/README.md](../../../mcs_resolution/README.md), section 8) |

## What is in a file

* `Tb(time=2, lat=1200, lon=3600)`: the two half-hourly MergIR times (hh:00, hh:30), copied bit for bit, with the compression and chunks of the source.
* `precipitation(time=2, lat, lon)` [mm/hr]: the GSMaP hour that **starts** at hh:00, repeated at both times, as the IMERG files hold their hourly mean. So the tracking
  reads it with `clouddatasource: gpmirimerg` unchanged. (GSMaP and IMERG label the hour the same way: in four samples the spatial correlation of GSMaP and IMERG rain is
  largest at a lag of 0 h, r = 0.63-0.72, against 0.57-0.63 at a lag of 1 h.)
* `lat`, `lon`, `time`: copied from the Tb file.
* Global attributes record the two source files, the GSMaP variable, quality flags (`data_flags`) and the number of small negative values set to 0.

## No remapping

The GSMaP cell centres are the Tb cell centres (largest difference 6e-6 degree, float rounding); GSMaP covers 90S-90N and Tb 60S-60N. A conservative remap between
identical cells returns the input, so the 60S-60N rows are copied (decision of 2026-11-27). **Every file is checked:** a grid that differs by more than 1e-4 degree, a
GSMaP time stamp that is not the hour of the file name, or Tb times that are not hh:00 and hh:30 make that hour fail with an error.

## Rules for GSMaP values (all hours of 2010-2020)

| case | rule | found |
|---|---|---|
| fill value -9999.9 (missing) | NaN | median 0.18 % of the cells of an hour, 99th percentile 0.63 %, largest 0.89 % |
| small negative values (-0.069 to -0.00002 mm/h, numerical noise of the product; GSMaP missing codes are -4 and below) | 0, counted in the file (`negative_zero_tolerance: 0.1`) | 287,453 cells in 3,526 hours; lowest -0.069 |
| lower negative values other than the fill value | NaN, flagged | none |
| an hour whose valid values are all exactly 0 (a defective file) | all NaN, flagged `all_zero_masked` (`mask_all_zero: true`) | **2018-03-11 22:00** only |

**Not changed, but suspicious:** two hours have a 60S-60N mean rain of about twice their neighbours: **2015-03-25 20:00** (0.21 mm/h; 1,473 cells at the GSMaP upper
value of 200 mm/h against 2 in the hour before, mostly 0-20N, 80-60W) and **2017-10-09 21:00** (0.21 mm/h; 4,659 cells of 30 mm/h or more against 817 before). They look
like defects of the delivered product and are copied as they are.

## Tools

```bash
PY=/global/common/software/m1867/python/pyflex26.3/bin/python
cd /global/homes/f/feng045/program/scream/regrid/mcs_global/gsmap
$PY gen_combine_jobs.py --config config/gsmap_v8.yaml --nodes 2      # checks every input hour, writes jobs/ (submits nothing)
bash jobs/submit.sh
$PY combine_ir_gsmap.py check-outputs --config config/gsmap_v8.yaml   # files per year, leftovers, flagged hours of all run reports
$PY combine_ir_gsmap.py verify --config config/gsmap_v8.yaml --n 100  # random hours compared with the inputs, bit for bit (xarray, independent of the writer)
```

`combine_ir_gsmap.py run` processes the hours with a `forkserver` process pool (one task per hour); existing files are skipped, a file gets its final name only when it is complete,
and one report CSV per run goes to `<output>/_reports/`. A failed hour does not stop the run; the exit code is 1 if any hour failed. Tests: `tests/test_regrid_gsmap.py`.

## Production run (2026-11-27)

Slurm job 62111606 (2 array tasks, 1 node each, m1867, regular): 96,432 hours, 0 failed, about 11.5 min per node (about 4,600 files/min per node at 128 workers; 0.4 node-hours).
Afterwards, on an interactive node, the 77 hours with negative values between -0.069 and -0.01 mm/h, which a first tolerance of 0.01 had masked, were made again with the final
tolerance of 0.1. `check-outputs`: all 96,432 files; `verify`: 148 random hours without a difference.
