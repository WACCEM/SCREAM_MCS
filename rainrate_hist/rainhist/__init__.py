"""Coarsening of the hourly MCS pixel-level files to a coarse lat-lon grid (NCO ncremap) and streaming rain-rate histograms of them.

Modules: ``config`` (YAML files), ``ncotools`` (NCO / ESMF helpers), ``grids`` (grid specs, SCRIP files, weights, land mask), ``files``
(listing the pixel files, time stamps, duplicates), ``coarsen`` (one chunk of hourly files -> coarse files), ``hist`` (streaming histograms),
``runner`` (process pool, CSV reports), ``analysis`` (helpers for notebooks: re-binning, PDF, contribution, percentiles).
"""
