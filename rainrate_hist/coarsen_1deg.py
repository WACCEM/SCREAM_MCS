#!/usr/bin/env python
"""Coarsen the hourly MCS pixel-level files of a dataset to 1 degree with NCO ncremap.

Commands (all take ``--config config/<dataset>.yaml``):

    build-maps     SCRIP grid files and the two weight files (conservative ncoaave, nearest-neighbour), then check them (once per grid pair)
    check-weights  checks of the two weight files
    make-landmask  the land mask coarsened to the target grid with the conservative weights
    run            coarsen the files of the period (process pool; --task-id/--n-tasks for a job array; existing files are skipped)
    verify         independent numpy check of coarse files against their pixel files
    check-outputs  coarse files vs pixel files, leftovers

Example (on a compute node):
    python coarsen_1deg.py build-maps --config config/OBS.yaml
    python coarsen_1deg.py run --config config/OBS.yaml --workers 128
    python coarsen_1deg.py check-outputs --config config/OBS.yaml
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rainhist.coarsen import cleanup_stale, coarsen_tasks, process_chunk, verify_file  # noqa: E402
from rainhist.config import ConfigError, load_config  # noqa: E402
from rainhist.files import find_files, select_files, stride  # noqa: E402
from rainhist.grids import build_maps, check_weights, coarsen_landmask  # noqa: E402
from rainhist.ncotools import default_workers, node_kind  # noqa: E402
from rainhist.runner import run_tasks, summarize, write_report  # noqa: E402

log = logging.getLogger("rainhist")


def _day(text):
    """A ``datetime.date`` from ``YYYY-MM-DD`` (None stays None)."""
    return dt.date.fromisoformat(text) if text else None


def _limits(cfg, args):
    """The configured period narrowed by ``--start`` / ``--end``: ``(start, end)`` dates."""
    start, end = _day(args.start) or cfg.start, _day(args.end) or cfg.end
    if start < cfg.start or end > cfg.end:
        raise ConfigError(f"--start/--end must lie inside the configured period {cfg.start} .. {cfg.end}")
    return start, end


def cmd_build_maps(cfg, args):
    """Build SCRIP files and weights, then check them."""
    if node_kind() == "login" and not args.force:
        print("this builds weights (about 2 minutes, 4 GB): run it on a compute node (or pass --force)")
        return 1
    paths = build_maps(cfg, overwrite=args.overwrite)
    for k, v in paths.items():
        print(f"{k}: {v}")
    return cmd_check_weights(cfg, args)


def cmd_check_weights(cfg, args):
    """Quality checks of both weight files."""
    status = 0
    for kind in ("conserve", "neareststod"):
        problems, info = check_weights(cfg, kind)
        print(f"{kind}: {cfg.map_path(kind)}")
        for line in info:
            print(f"  {line}")
        for p in problems:
            print(f"  PROBLEM: {p}")
        status |= int(bool(problems))
    print("weights OK" if not status else "weights have problems")
    return status


def cmd_make_landmask(cfg, args):
    """Coarsen the land mask."""
    print(coarsen_landmask(cfg, overwrite=args.overwrite))
    return 0


def cmd_run(cfg, args):
    """Coarsen the files of the period."""
    start, end = _limits(cfg, args)
    if args.chunk_hours:
        cfg.coarsen["chunk_hours"] = args.chunk_hours
    if args.tmp_dir:
        cfg.tmp_dir = Path(args.tmp_dir)
    for kind in ("conserve", "neareststod"):
        if not cfg.map_path(kind).exists():
            print(f"weight file {cfg.map_path(kind)} is missing: run build-maps first")
            return 1
    # The files of the period (every file, also the duplicates in two folders) and their chunks
    files = select_files([f.path for f in find_files(cfg)], start, end)
    tasks = coarsen_tasks(cfg, files, overwrite=args.overwrite)
    if args.task_id is not None:
        tasks = stride(tasks, args.task_id, args.n_tasks)
    n_files = sum(len(t[1]) for t in tasks)
    workers = args.workers or default_workers(float(cfg.coarsen.get("gb_per_worker", 2.0)))
    print(f"{cfg.name}: {len(files)} pixel files in {start} .. {end}; this run: {n_files} files in {len(tasks)} chunks of {cfg.coarsen['chunk_hours']}, "
          f"{workers} workers on a {node_kind()} node")
    if args.dry_run:
        for t in tasks[:2]:
            print(f"  chunk of {len(t[1])}: {t[1][0][0]} -> {t[1][0][1]}")
        return 0
    if node_kind() == "login" and workers > 4 and not args.force:
        print("refusing to start more than 4 workers on a login node (use a compute node or --force)")
        return 1
    n_part, n_tmp = cleanup_stale(cfg, {str(Path(p[1]).parent) for t in tasks for p in t[1]})
    if n_part or n_tmp:
        print(f"removed {n_part} stale .part files and {n_tmp} stale temporary folders")
    t0 = time.time()
    results = run_tasks(process_chunk, tasks, workers, label=cfg.name, unit="chunk")
    seconds = time.time() - t0
    report = write_report(cfg.hist_root(), f"coarsen_{args.label or 'run'}", results)
    text, status = summarize(results, seconds)
    print(text)
    print(f"report: {report}")
    if seconds > 0 and results:
        print(f"{sum(r.written for r in results) / seconds * 60:.0f} files/min with {workers} workers")
    return status


def cmd_verify(cfg, args):
    """Independent numpy check of a sample of coarse files."""
    start, end = _limits(cfg, args)
    files = select_files([f.path for f in find_files(cfg)], start, end)
    if not files:
        print("no pixel files")
        return 1
    step = max(1, len(files) // args.n)
    sample = files[::step][:args.n]
    status = 0
    for f in sample:
        out = cfg.coarse_path(f.path)
        if not out.exists():
            print(f"{f.time}: no coarse file {out}")
            status = 1
            continue
        problems = verify_file(cfg, f.path, out)
        print(f"{f.time}: {'OK' if not problems else 'PROBLEMS: ' + '; '.join(problems)}")
        status |= int(bool(problems))
    return status


def cmd_check_outputs(cfg, args):
    """Coarse files vs pixel files per output folder: missing files, files without a pixel file, leftovers."""
    start, end = _limits(cfg, args)
    files = select_files([f.path for f in find_files(cfg)], start, end)
    expected = {str(cfg.coarse_path(f.path)) for f in files}
    folders = {str(Path(p).parent) for p in expected}
    present, leftovers, stray = set(), [], []
    for d in sorted(folders):
        if not Path(d).is_dir():
            continue
        for e in Path(d).iterdir():
            if e.name.startswith(".") and e.name.endswith(".part"):
                leftovers.append(str(e))
            elif str(e) in expected:
                present.add(str(e))
            elif e.name.startswith("mcstrack_") and e.name.endswith(".nc"):
                stray.append(str(e))
    missing = sorted(expected - present)
    by_folder = {}
    for p in expected:
        by_folder.setdefault(str(Path(p).parent), [0, 0])[0] += 1
    for p in present:
        by_folder[str(Path(p).parent)][1] += 1
    print(f"{cfg.name}: {len(expected)} expected coarse files in {len(folders)} folders, {len(present)} present, {len(missing)} missing")
    for d, (n_exp, n_have) in sorted(by_folder.items()):
        print(f"  {n_have:6d} of {n_exp:6d}  {d}")
    for p in missing[:10]:
        print(f"  missing {p}")
    for p in leftovers[:10]:
        print(f"  leftover {p}")
    for p in stray[:10]:
        print(f"  not from a pixel file of the period {p}")
    return int(bool(missing or leftovers))


def main(argv=None):
    """Command-line entry point."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    def add(name, helptext, func):
        """Add a sub-command with the shared --config option."""
        p = sub.add_parser(name, help=helptext)
        p.add_argument("--config", required=True, help="dataset YAML file")
        p.add_argument("--force", action="store_true", help="allow heavy work on a login node")
        p.set_defaults(func=func)
        return p

    p = add("build-maps", "SCRIP files, weights, checks", cmd_build_maps)
    p.add_argument("--overwrite", action="store_true", help="rebuild existing files")
    add("check-weights", "checks of the weight files", cmd_check_weights)
    p = add("make-landmask", "coarsen the land mask", cmd_make_landmask)
    p.add_argument("--overwrite", action="store_true")
    p = add("run", "coarsen the files of the period", cmd_run)
    p.add_argument("--start", help="first day (YYYY-MM-DD), default: the period start")
    p.add_argument("--end", help="last day (YYYY-MM-DD), default: the period end")
    p.add_argument("--workers", type=int, default=0, help="processes (default: one per physical core, limited by memory)")
    p.add_argument("--task-id", type=int, default=None, help="job-array task number (0-based)")
    p.add_argument("--n-tasks", type=int, default=None, help="job-array size")
    p.add_argument("--overwrite", action="store_true", help="redo existing coarse files")
    p.add_argument("--dry-run", action="store_true", help="print the plan only")
    p.add_argument("--chunk-hours", type=int, default=0, help="hourly files per task (default: coarsen.chunk_hours of the config)")
    p.add_argument("--tmp-dir", help="folder of the temporary files (default: tmp_dir of the config)")
    p.add_argument("--label", default="", help="label in the name of the CSV report")
    p = add("verify", "numpy check of a sample of coarse files", cmd_verify)
    p.add_argument("--n", type=int, default=10, help="number of files (spread over the period)")
    p.add_argument("--start", help="first day (YYYY-MM-DD), default: the period start")
    p.add_argument("--end", help="last day (YYYY-MM-DD), default: the period end")
    p = add("check-outputs", "coarse files vs pixel files", cmd_check_outputs)
    p.add_argument("--start")
    p.add_argument("--end")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    try:
        cfg = load_config(args.config)
        if getattr(args, "task_id", None) is not None and not args.n_tasks:
            raise ConfigError("--task-id needs --n-tasks")
        return args.func(cfg, args)
    except ConfigError as exc:
        print(f"configuration error: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
