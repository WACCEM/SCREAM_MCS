# regrid

Scripts that put model output and observations on the grids of the cell and MCS tracking. Reorganized into sub-folders on
2026-12-05; the absolute script paths inside the batch scripts, task lists and generated job scripts were updated to the new
locations (run logs were left as they were). Dates below are the last edit of the files (file modification time).

## Sub-folders

| Folder | What is in it | Last update |
|---|---|---|
| [cell_analysis/](cell_analysis) | Inputs of the CONUS convective cell tracking on the HRRR 3-km grid. Workflow README: [cell_analysis/README.md](cell_analysis/README.md) | 2026-05-14 |
| [cell_analysis/scream/](cell_analysis/scream) | SCREAMv1 Cess2 CONUS output to HRRR: SCRIP files and ESMF weights, 3D reflectivity + `z_mid` and 2D variables remapped and split into 5-min files, TaskFarmer / Slurm batches, task lists of 2020-04 to 2020-09, missing-output checks and the reprocessing lists | 2026-03-02 |
| [cell_analysis/mrms/](cell_analysis/mrms) | MRMS to HRRR (3D reflectivity, QPE) and MRMS 3D reflectivity to the 4-km MergedIR grid (used by the CONUS MCS tracking), combine of the MRMS 3D levels, hourly batch generators. Batch README: [cell_analysis/mrms/README_MRMS_BATCH.md](cell_analysis/mrms/README_MRMS_BATCH.md) | 2026-05-14 |
| [cell_analysis/gridrad/](cell_analysis/gridrad) | GridRad v4.2 3D reflectivity to HRRR with xESMF, and the GridRad reader | 2026-02-10 |
| [mcs_global/](mcs_global) | Inputs of the global MCS tracking | 2026-11-28 |
| [mcs_global/gsmap/](mcs_global/gsmap) | Combined MergIR Tb + GSMaPv8 hourly files, 2010-2020 (input of the GSMaPv8 MCS tracking of the resolution study). README: [mcs_global/gsmap/README.md](mcs_global/gsmap/README.md); tests: `../tests/test_regrid_gsmap.py` | 2026-11-28 |
| [mcs_global/imerg/](mcs_global/imerg) | SCRIP file of the IMERG 0.1 degree grid, 60S-60N | 2026-08-31 |
| [tests/](tests) | First trials of the SCREAM to HRRR remapping (ncremap, ESMF example, SCREAM CONUS SCRIP) | 2026-01-27 |

Files kept at the top level, shared by the sub-folders:

| File | Content | Last update |
|---|---|---|
| `NCLtomakeSCRIP.ncl` | Generic NCL template that writes a SCRIP grid file (K. Sakaguchi); the `make_*_SCRIP.ncl` scripts are made from it | 2024-11-12 |
| `varlist_3hourlyAVG_ne120.txt`, `varlist_3hourlyINST_ne1024.txt` | `ncdump -h` of SCREAM Cess 3-hourly output (ne120 averages, ne1024 instantaneous) | 2025-01-17 |

## Timeline

| When | What |
|---|---|
| 2024-11 to 2025-01 | SCRIP template and SCREAM Cess variable lists |
| 2026-01-27 to 2026-02-03 | SCREAM 3D reflectivity + `z_mid` to HRRR: SCRIP files, ESMF weights, 5-min split, TaskFarmer task lists for 2020-04 to 2020-09 (`cell_analysis/scream/`); ncremap trials (`tests/`) |
| 2026-02-06 to 2026-02-10 | MRMS and GridRad to HRRR, MRMS 3D reflectivity combine (`cell_analysis/mrms/`, `cell_analysis/gridrad/`) |
| 2026-02-23 to 2026-03-02 | MRMS to the 4-km MergedIR grid, hourly batches (`cell_analysis/mrms/`); SCREAM 2D variables to HRRR and their reprocessing list (`cell_analysis/scream/`) |
| 2026-03-27 to 2026-05-14 | MRMS QPE to HRRR, MergedIR SCRIP, generalized hourly Slurm batch generator (`cell_analysis/mrms/`) |
| 2026-08-31 | IMERG SCRIP (`mcs_global/imerg/`) |
| 2026-11-27 to 2026-11-28 | Combined MergIR Tb + GSMaPv8 files (`mcs_global/gsmap/`) |
| 2026-12-05 | Top-level scripts moved into `cell_analysis/scream/` and `cell_analysis/mrms/`; `mrms/`, `gridrad/` into `cell_analysis/`; `gsmap/`, `imerg/` into `mcs_global/`; the former top-level README is now `cell_analysis/README.md` |
