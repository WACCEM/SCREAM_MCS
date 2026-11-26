#!/usr/bin/env python
"""Rain-rate histograms of the hourly pixel files of a dataset (streaming, parallel, one file per month).

Commands (all take ``--config config/<dataset>.yaml``):

    run      histogram the months of the period (process pool; --task-id/--n-tasks for a job array; existing months are skipped)
    combine  stack the month files in one file with a month dimension
    check    month files present, hours found vs expected, unreadable files
    verify   recompute one month with numpy.histogram on full arrays and compare

By default the 1 degree files made by coarsen_1deg.py are read (--source coarse); --source native reads the original 0.1 degree pixel files
with the same code (the land mask and the grid then come from the source grid).

Example:
    python calc_rainrate_hist.py run --config config/OBS.yaml --workers 128
    python calc_rainrate_hist.py combine --config config/OBS.yaml
    python calc_rainrate_hist.py check --config config/OBS.yaml
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rainhist.config import ConfigError, load_config  # noqa: E402
from rainhist.histrun import check_months, combine_months, run_hist, verify_month  # noqa: E402
from rainhist.ncotools import default_workers, node_kind  # noqa: E402
from rainhist.runner import summarize, write_report  # noqa: E402


def _day(text):
    """A ``datetime.date`` from ``YYYY-MM-DD`` or ``YYYY-MM`` (None stays None; a month means its first day)."""
    if not text:
        return None
    return dt.date.fromisoformat(text if len(text) > 7 else text + "-01")


def _limits(cfg, args):
    """The configured period narrowed by ``--start`` / ``--end``.

    A month (``YYYY-MM``) means its first day for ``--start`` and its last day for ``--end``, and is clipped to the configured period; a day
    (``YYYY-MM-DD``) must lie inside the period.
    """
    start, end = _day(args.start) or cfg.start, _day(args.end) or cfg.end
    if args.start and len(args.start) <= 7:
        start = max(start, cfg.start)
    if args.end and len(args.end) <= 7:
        end = min(dt.date(end.year + (end.month == 12), end.month % 12 + 1, 1) - dt.timedelta(days=1), cfg.end)
    if start < cfg.start or end > cfg.end or end < start:
        raise ConfigError(f"--start/--end must lie inside the configured period {cfg.start} .. {cfg.end}")
    return start, end


def cmd_run(cfg, args):
    """Histogram the months of the period."""
    start, end = _limits(cfg, args)
    workers = args.workers or default_workers(float(cfg.hist.get("gb_per_worker", 1.0)))
    if node_kind() == "login" and workers > 4 and not args.force:
        print("refusing to start more than 4 workers on a login node (use a compute node or --force)")
        return 1
    print(f"{cfg.name}: {start} .. {end}, source {args.source}, {workers} workers on a {node_kind()} node")
    t0 = time.time()
    results, months = run_hist(cfg, args.source, workers, start, end, args.task_id, args.n_tasks, args.overwrite)
    seconds = time.time() - t0
    report = write_report(cfg.hist_root(), f"hist_{args.label or 'run'}", results)
    text, status = summarize(results, seconds, unit="file")
    print(text)
    counts = {}
    for m in months.values():
        counts[m] = counts.get(m, 0) + 1
    print("months: " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items())))
    print(f"report: {report}")
    return status or int(any(v.startswith("incomplete") for v in months.values()))


def cmd_combine(cfg, args):
    """Stack the month files."""
    start, end = _limits(cfg, args)
    path, missing, flagged = combine_months(cfg, args.source, start, end)
    if path is None:
        print("no month file found")
        return 1
    print(f"written {path}")
    print(f"months without a file: {len(missing)} {[f'{y}{m:02d}' for y, m in missing][:12]}")
    print(f"flagged months (too few hours): {len(flagged)} {flagged[:12]}")
    return 0


def cmd_check(cfg, args):
    """Completeness of the month files."""
    start, end = _limits(cfg, args)
    problems, lines = check_months(cfg, start, end)
    print("\n".join(lines))
    for p in problems[:40]:
        print(f"  {p}")
    print(f"{len(problems)} problems" if problems else "all months present and complete")
    return int(bool(problems))


def cmd_verify(cfg, args):
    """Recompute a month with numpy.histogram and compare."""
    y, m = (int(x) for x in args.month.split("-"))
    problems = verify_month(cfg, args.source, (y, m), args.max_files)
    for p in problems[:20]:
        print(f"  PROBLEM {p}")
    print(f"{y}-{m:02d}: " + ("identical to numpy.histogram" if not problems else f"{len(problems)} differences"))
    return int(bool(problems))


def main(argv=None):
    """Command-line entry point."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    def add(name, helptext, func):
        """Add a sub-command with the shared options."""
        p = sub.add_parser(name, help=helptext)
        p.add_argument("--config", required=True, help="dataset YAML file")
        p.add_argument("--source", choices=("coarse", "native"), default="coarse", help="which files to read (default coarse)")
        p.add_argument("--force", action="store_true", help="allow heavy work on a login node")
        p.set_defaults(func=func)
        return p

    p = add("run", "histogram the months of the period", cmd_run)
    p.add_argument("--start", help="first day or month (YYYY-MM-DD or YYYY-MM)")
    p.add_argument("--end", help="last day or month (YYYY-MM-DD or YYYY-MM; a month means its last day)")
    p.add_argument("--workers", type=int, default=0, help="processes (default: one per physical core, limited by memory)")
    p.add_argument("--task-id", type=int, default=None, help="job-array task number (0-based)")
    p.add_argument("--n-tasks", type=int, default=None, help="job-array size")
    p.add_argument("--overwrite", action="store_true", help="redo existing month files")
    p.add_argument("--label", default="", help="label in the name of the CSV report")
    p = add("combine", "stack the month files in one file", cmd_combine)
    p.add_argument("--start")
    p.add_argument("--end")
    p = add("check", "completeness of the month files", cmd_check)
    p.add_argument("--start")
    p.add_argument("--end")
    p = add("verify", "numpy.histogram check of one month", cmd_verify)
    p.add_argument("--month", required=True, help="YYYY-MM")
    p.add_argument("--max-files", type=int, default=None, help="use only the first files of the month")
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
