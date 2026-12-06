#!/usr/bin/env python
"""
remap_p4k_p0k_method.py: remap raw P4K output to the 0.1 degree grid the way the P0K input was made, for the comparison of the two regridding methods.

The P0K fields went from ne1024pg2 to HEALPix zoom 9 (Delaunay interpolation: the weighted mean of the 3 nearest model cells, so about 3 of the ~16 model
cells inside a 12.7-km HEALPix cell are used) and, inside idfeature, to the HEALPix cell nearest to every 0.1 degree pixel (hp.ang2pix). This script does the same two steps with the
raw P4K files and the same weights file, and writes files of the format and the names of the remap step of PyFLEXTRKR (pyflextrkr/remap_driver.py), so that a tracking with them
differs from the tracking of the conservative files in the regridding only.

Inputs:
    the config of a track job of the P4K campaign (its remap block, period, names), and the zoom-9 weights of the P0K store
Outputs:
    <out-dir>/YYYYMM/scream_cess2_p4k_YYYYMMDDHH.nc (variables, packing and grid as the remap step)

Example (one CPU node, about 24 processes):
    python remap_p4k_p0k_method.py <campaign>/..._track201909.yml --out-dir /pscratch/sd/f/feng045/remap_dev/p0k_method --workers 24
"""

from __future__ import annotations

import argparse
import os
import sys

import numpy as np
from netCDF4 import Dataset

DEFAULT_WEIGHTS = "/pscratch/sd/w/wcmca1/SCREAMv1-cess2/healpix/weights/scream_ne1024pg2_to_healpix_z9_weights.nc"
DEFAULT_CODE_DIR = "/global/homes/f/feng045/program/PyFLEXTRKR-dev"


def read_method(weights_file, lat, lon):
    """The two steps of the P0K method as one set of source cells and weights per 0.1 degree pixel.

    Args:
        weights_file: Delaunay weights ne1024pg2 -> HEALPix (src_idx, weights, valid [cell, 3]).
        lat, lon: cell centres of the 0.1 degree grid [degrees].

    Returns:
        index, weight, valid: source cells and weights [nlat, nlon, 3], and where the HEALPix cell has a value [nlat, nlon].
    """
    import healpix as hp

    with Dataset(weights_file) as ds:
        ds.set_auto_mask(False)
        nside, src, w, ok = int(ds.healpix_nside), ds["src_idx"][:], ds["weights"][:], ds["valid"][:].astype(bool)
    # The HEALPix cell that contains the centre of every pixel, as idclouds_tbpf does it
    pix = hp.ang2pix(nside, *np.meshgrid(lon, lat), nest=True, lonlat=True)
    return src[pix], w[pix], ok[pix]


def process_block(args):
    """Remap the hours of one task and write the files (runs in a process of the pool).

    Args:
        args: (task, config keys of the names, settings of the remap step, weights file).

    Returns:
        int: number of files written.
    """
    task, config, settings, weights_file = args
    from pyflextrkr import remap_driver as R

    lat, lon, _ = R.read_destination(settings["dst_grid_file"])
    index, weight, valid = read_method(weights_file, lat, lon)
    n = 0
    # Loop over the output files (one hour each)
    for block in task:
        _, path, k = block["entries"][0]
        fields, attributes = {}, {}
        with Dataset(path) as ds:
            ds.set_auto_mask(False)
            tv = ds[settings["time_name"]]
            reference = (getattr(tv, "calendar", "standard").lower(), tv.units.split(" since ")[1])
            # Loop over the variables: the weighted mean of the 3 model cells of every pixel
            for v in settings["variables"]:
                source = ds[v["sources"][0]][k]
                out = (source[index].astype(np.float32) * weight).sum(-1, dtype=np.float64)
                out[~valid] = np.nan
                fields[v["out"]] = R.pack_field(out, v, settings["pack"])[None]
                attributes[v["out"]] = {"units": ds[v["sources"][0]].units, "source_variable": v["expr"],
                                        "remap_method": "P0K method: Delaunay to HEALPix zoom 9, then the nearest HEALPix cell"}
        R.write_output(block["path"], config, settings, block, fields, attributes, lat, lon, reference)
        n += 1
    return n


def main(argv=None):
    """Remap the period of the config; returns the exit code."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("config", help="config of a track job (remap block, startdate, enddate)")
    p.add_argument("--out-dir", required=True, help="folder of the output files (never that of the conservative files)")
    p.add_argument("--weights", default=DEFAULT_WEIGHTS, help="Delaunay weights of the P0K store (default: %(default)s)")
    p.add_argument("--code-dir", default=DEFAULT_CODE_DIR, help="PyFLEXTRKR checkout with the remap step (default: %(default)s)")
    p.add_argument("--workers", type=int, default=24, help="processes (default: %(default)s)")
    args = p.parse_args(argv)
    sys.path.insert(0, args.code_dir)
    os.environ["PYTHONPATH"] = args.code_dir + os.pathsep + os.environ.get("PYTHONPATH", "")
    from pyflextrkr import remap_driver as R
    from pyflextrkr.ft_utilities import load_config

    # The same times, names and packing as the remap step, another folder
    config = load_config(args.config, make_dirs=False)
    settings = R.remap_settings(config)
    if os.path.abspath(args.out_dir) == os.path.abspath(config["clouddata_path"]):
        raise SystemExit("ERROR: --out-dir is the folder of the conservative files")
    config["clouddata_path"] = args.out_dir.rstrip("/") + "/"
    files = R.input_files(settings, config["start_basetime"], config["end_basetime"])
    with R.make_pool(min(16, args.workers)) as pool:
        infos = list(pool.map(R.scan_file, files, [settings["time_name"]] * len(files)))
    index = R.find_times(infos, config["start_basetime"], config["end_basetime"], 3600)
    blocks = [b for b in R.output_blocks(config, index, 1) if not os.path.exists(b["path"])]
    keys = {k: config[k] for k in ("clouddata_path", "time_coordname", "x_coordname", "y_coordname")}
    tasks = R.make_tasks(blocks, 12)
    with R.make_pool(args.workers) as pool:
        n = sum(pool.map(process_block, [(t, keys, settings, args.weights) for t in tasks]))
    print(f"{n} files written to {args.out_dir} ({len(index)} hours)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
