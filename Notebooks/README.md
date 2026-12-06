# Notebooks

Jupyter notebooks of the SCREAM convective cell and MCS analyses. The notebooks read their data and write their figures by
absolute paths, so they run the same from any folder. Reorganized into sub-folders on 2026-12-05; dates below are the last
edit of each notebook (file modification time).

## Sub-folders

| Folder | What is in it | Notebooks | Last update |
|---|---|---|---|
| [cell_analysis/](cell_analysis) | Convective cell tracking over CONUS: SCREAMv1 Cess2 against MRMS and GridRad on the HRRR 3-km grid (cell and cell-track statistics, cell masks, grids), and GPM DPR for SCREAM evaluation | 8 | 2026-09-02 |
| [mcs_legacy/](mcs_legacy) | Earlier MCS analyses, before the resolution study: SCREAM-cess (v1) CONUS and global / HEALPix rain maps (2024-2025), Cess2 vs Cess1, SCREAM-decadal (ne1024, ne256) against IMERG / MergedIR (2026), CONUS404 Tb | 16 | 2026-11-02 |
| [mcs_resolution/](mcs_resolution) | MCS resolution-sensitivity study: SCREAM 3 and 13 km, E3SM 25 and 100 km, IMERGv7 and GSMaPv8 (track statistics, rain maps, rain-rate PDFs, near-MCS environment). Study README: [../mcs_resolution/README.md](../mcs_resolution/README.md) | 12 | 2026-12-05 |
| [Cess2_P4K/](Cess2_P4K) | SCREAM Cess2 P0K (control) and P4K versions of the `mcs_resolution` notebooks | 8 | 2026-12-05 |
| [regrid_method_comparison/](regrid_method_comparison) | SCREAM 3-km Cess2 P0K tracked twice: conservative remapping vs Delaunay + nearest (track statistics, rain-rate PDF) | 2 | 2026-12-05 |
| [tests/](tests) | Test and scratch notebooks: map projections, fonts, reading HEALPix data and MCS masks, cold pool snapshots | 6 | 2026-10-13 |
| `deleteme/` | One file, an identical copy of `mcs_legacy/plot_mcs_rain_hovmoller.ipynb` | 1 | 2024-08-27 |

## Timeline

| When | What |
|---|---|
| 2024-07 to 2024-08 | First MCS notebooks for SCREAM-cess (v1) over CONUS: seasonal rain and track maps, Hovmoller diagrams, robust-MCS track statistics (`mcs_legacy/`) |
| 2025-03 to 2025-04 | SCREAM-cess global and HEALPix (hp9, hp10) seasonal MCS rain maps against IMERG V06 / V07 (`mcs_legacy/`) |
| 2026-01 to 2026-02 | CONUS cell tracking: SCREAM and HRRR grids, cell masks, cell statistics of SCREAM vs MRMS and GridRad (`cell_analysis/`); Cess2 vs Cess1 MCS rain maps (`mcs_legacy/`) |
| 2026-03 | GPM DPR visualization for SCREAM evaluation (`cell_analysis/`) |
| 2026-06 | SCREAM-decadal MCS: land mask, MergedIR valid fraction, tropical track statistics, global track-density map (`mcs_legacy/`); cell-track statistics over CONUS (`cell_analysis/`) |
| 2026-09 | Cell-track statistics over the Southwest (`cell_analysis/`); decadal IMERG MCS rain climatology and interannual variability (`mcs_legacy/`) |
| 2026-10 to 2026-11-02 | Cold pool snapshot test (`tests/`); CONUS404 Tb snapshots (`mcs_legacy/`) |
| 2026-11-17 to 2026-12-05 | MCS resolution study (`mcs_resolution/`, moved into its sub-folder on 2026-11-29) |
| 2026-12-04 to 2026-12-05 | Regridding-method comparison (`regrid_method_comparison/`) and Cess2 P4K notebooks (`Cess2_P4K/`) |
| 2026-12-05 | Cell and old MCS notebooks moved from the top level into `cell_analysis/`, `mcs_legacy/` and `tests/` |

## cell_analysis/

| Notebook | Content | Last update |
|---|---|---|
| `visualize_scream_hrrr_grids.ipynb` | SCREAM spectral-element and HRRR grid points near Huntsville, AL | 2026-01-27 |
| `visualize_cellmasks.ipynb` | Cell masks of the SCREAM Cess2 CONUS cell tracking | 2026-02-02 |
| `plot_cellstats_scream_mrms_conus.ipynb` | Cell statistics, SCREAM vs MRMS | 2026-02-12 |
| `plot_cellstats_gridrad_conus.ipynb` | Cell statistics, GridRad without vs with filtering | 2026-02-13 |
| `plot_cellstats_scream_gridrad_conus.ipynb` | Cell statistics, SCREAM vs GridRad | 2026-02-13 |
| `dpr_for_scream_visualization.ipynb` | Regridded GPM DPR granules for SCREAM evaluation (from J. Kukulies) | 2026-03-13 |
| `plot_celltrackstats_scream_mrms_conus.ipynb` | Cell-track statistics, SCREAM vs MRMS, CONUS | 2026-06-03 |
| `plot_celltrackstats_scream_mrms_southwest.ipynb` | Cell-track statistics, SCREAM vs MRMS, a sub-region (Southwest) | 2026-09-02 |

## mcs_legacy/

| Notebook | Content | Last update |
|---|---|---|
| `plot_global_map_domain_subset.ipynb` | Map of the subset domains of the global MCS data | 2024-07-29 |
| `plot_mcs_seasonal_rainmap_usa.ipynb` | SCREAM-cess vs OBS seasonal MCS rain and track maps, USA | 2024-08-27 |
| `plot_mcs_rain_hovmoller.ipynb` | Total and MCS rain Hovmoller and domain-mean time series | 2024-08-27 |
| `plot_mcs_diurnal_hovmoller_by_season.ipynb` | Diurnal-cycle Hovmoller of MCS rain by season | 2024-08-27 |
| `plot_robust_mcs_tracks_map_usa.ipynb` | Robust-MCS number density map, USA | 2024-08-27 |
| `plot_robust_mcs_trackstats_by_season.ipynb` | Robust-MCS track statistics by season, OBS vs model | 2024-08-27 |
| `plot_mcs_seasonal_rainmap_global.ipynb` | SCREAM-cess seasonal MCS rain maps, global (lat-lon) | 2025-03-31 |
| `plot_mcs_seasonal_rainmap_healpix.ipynb` | Same, from HEALPix (hp9, hp10) | 2025-04-15 |
| `plot_mcs_seasonal_rainmap_healpix_vs_regrid.ipynb` | HEALPix vs regridded tracking | 2025-04-15 |
| `plot_mcs_seasonal_rainmap_cess2vs1_obs.ipynb` | Cess2 vs Cess1 vs OBS seasonal MCS rain maps | 2026-02-06 |
| `make_scream_landmask_65S-65N.ipynb` | SCREAM-decadal land mask, 65S-65N | 2026-06-07 |
| `plot_mergir_missingdata_map.ipynb` | MergedIR Tb valid fraction maps | 2026-06-16 |
| `plot_global_mcs_tracks_map.ipynb` | Global MCS track-density maps, SCREAM-decadal vs IMERG | 2026-06-19 |
| `plot_tropical_mcs_trackstats_land_ocean.ipynb` | Tropical MCS track statistics over land and ocean, IMERG vs SCREAM-decadal (reference of the `mcs_resolution` track-stats notebook) | 2026-06-19 |
| `plot_global_mcs_climo_rainmap_decadal_imerg.ipynb` | Annual MCS rain maps and IMERG interannual variability, SCREAM-decadal (reference of the `mcs_resolution` rain-map notebook) | 2026-09-25 |
| `plot_conus404_tb_snapshot.ipynb` | CONUS404 simulated Tb snapshot in three map projections | 2026-11-02 |

## tests/

| Notebook | Content | Last update |
|---|---|---|
| `test_fonts.ipynb` | Matplotlib fonts | 2025-04-15 |
| `test_read_cess2_healpix.ipynb` | Reading SCREAM Cess2 and NICAM HEALPix zarr stores | 2026-02-05 |
| `test_read_mcsmask_healpix.ipynb` | Reading HEALPix MCS masks from the hackathon catalog | 2026-02-05 |
| `test_Pseudocylindrical_projection_clipping.ipynb` | Clipping a pseudocylindrical projection at 60S-60N | 2026-02-05 |
| `test_robinson_projection.ipynb` | Robinson projection, central longitude 225, 60S-60N | 2026-03-10 |
| `test_plot_coldpool_snapshots_scream.ipynb` | SCREAM cold pool, reflectivity, cell tracks and 10 m winds (functions in `../../scripts/coldpool_snapshot_lib.py`) | 2026-10-13 |
