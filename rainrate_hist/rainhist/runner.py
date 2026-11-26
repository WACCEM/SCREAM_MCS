"""Running tasks with a process pool, progress lines, the CSV report and the failure limit (shared by the coarsening and histogram steps).

A task is a top-level function ``func(item) -> TaskResult``; ``item`` must be picklable. The pool uses the ``forkserver`` start method (cheap
workers with numpy and netCDF4 preloaded), single-threaded native libraries and no HDF5 file locks.
"""

from __future__ import annotations

import concurrent.futures as cf
import csv
import datetime as dt
import logging
import multiprocessing as mp
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from .ncotools import THREAD_ENV

log = logging.getLogger("rainhist")
# Largest share of failed files before the run reports an error (the data-gap sanity limit)
MAX_FAILED_FRACTION = 0.05


@dataclass
class TaskResult:
    """What one task reports.

    ``key`` name of the task (first file or month); ``n_files`` files the task was responsible for; ``written``, ``skipped`` (output existed),
    ``failed`` counts of those files; ``seconds`` total and ``steps`` seconds per step (dictionary); ``message`` reasons of failures;
    ``warnings`` non-fatal findings; ``extra`` anything else to put in the report (dictionary of numbers or text); ``payload`` data for the
    ``callback`` of :func:`run_tasks` (not written to the report and dropped after the callback).
    """

    key: str
    n_files: int = 0
    written: int = 0
    skipped: int = 0
    failed: int = 0
    seconds: float = 0.0
    steps: dict = field(default_factory=dict)
    message: str = ""
    warnings: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)
    payload: object = None


def _init_worker():
    """Pool initializer: single-threaded native libraries, no HDF5 file locks."""
    os.environ.update(THREAD_ENV)


def run_tasks(func, items, workers, label="tasks", unit="task", callback=None):
    """Run ``func(item)`` for every item with ``workers`` processes.

    Args:
        func: top-level function (picklable) returning a ``TaskResult``.
        items: list of picklable arguments.
        workers: number of processes (1 = serial in this process).
        label: name for the progress lines (default "tasks").
        unit: what one item is called in the progress lines (default "task").
        callback: optional function ``callback(index, result)`` called in this process for every finished item (as soon as it is done, in
            completion order); ``result.payload`` is set to None afterwards so that large payloads are not kept (default None).

    Returns:
        list of ``TaskResult`` in the order of ``items``. A worker that dies gives a failed result for its item. A progress line is logged every
        10 items and at least every 60 s.
    """
    n, results, done = len(items), [None] * len(items), 0
    t_start = t_last = time.time()

    def finish(i, result):
        """Store a result, hand it to the callback, drop its payload."""
        if callback is not None:
            callback(i, result)
        result.payload = None
        results[i] = result

    def progress(force=False):
        """Log count, rate and ETA."""
        nonlocal t_last
        now = time.time()
        if force or done % 10 == 0 or now - t_last >= 60:
            rate = done / max(now - t_start, 1e-9)
            log.info("%s: %d/%d %ss done (%.1f %ss/min, ETA %.1f min)", label, done, n, unit, rate * 60, unit,
                     (n - done) / rate / 60 if rate > 0 else float("inf"))
            t_last = now

    os.environ.update(THREAD_ENV)
    # Serial run
    if workers <= 1 or n <= 1:
        for i, item in enumerate(items):
            finish(i, func(item))
            done += 1
            progress()
        progress(True)
        return results
    # Process pool
    ctx = mp.get_context("forkserver")
    ctx.set_forkserver_preload(["numpy", "netCDF4"])
    with cf.ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=_init_worker) as pool:
        futures = {pool.submit(func, item): i for i, item in enumerate(items)}
        for fut in cf.as_completed(futures):
            i = futures[fut]
            try:
                finish(i, fut.result())
            except Exception as exc:  # noqa: BLE001 - the worker died (out of memory) or the task raised
                finish(i, TaskResult(key=str(items[i])[:80], n_files=1, failed=1, message=f"worker died: {type(exc).__name__}: {exc}"))
            done += 1
            progress()
    progress(True)
    return results


def write_report(folder, step, results):
    """Write one row per task to ``<folder>/_reports/<step>_<UTC time>.csv`` and return the path (str)."""
    out = Path(folder) / "_reports"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{step}_{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}.csv"
    step_names = sorted({k for r in results for k in r.steps})
    extra_names = sorted({k for r in results for k in r.extra})
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["key", "n_files", "written", "skipped", "failed", "seconds"] + [f"s_{k}" for k in step_names] + extra_names + ["message", "warnings"])
        for r in results:
            w.writerow([r.key, r.n_files, r.written, r.skipped, r.failed, f"{r.seconds:.1f}"] + [f"{r.steps.get(k, 0.0):.2f}" for k in step_names]
                       + [r.extra.get(k, "") for k in extra_names] + [r.message, " | ".join(r.warnings)])
    return str(path)


def summarize(results, seconds, unit="file"):
    """Text summary of a run: counts, failures with their reasons, warnings.

    Args:
        results: list of ``TaskResult``.
        seconds: wall time of the run.
        unit: name of what is counted (default "file").

    Returns:
        (text, exit_code): exit code 1 when more than ``MAX_FAILED_FRACTION`` of the files failed, else 0.
    """
    total = sum(r.n_files for r in results)
    written, skipped, failed = (sum(getattr(r, k) for r in results) for k in ("written", "skipped", "failed"))
    lines = [f"{written} {unit}s written, {skipped} skipped (exist), {failed} failed of {total}, {seconds:.0f} s"]
    for r in [r for r in results if r.failed][:20]:
        lines.append(f"  FAILED {r.key}: {r.message[:300]}")
    for r in [r for r in results if r.warnings][:10]:
        lines.append(f"  warning {r.key}: {'; '.join(r.warnings)[:300]}")
    too_many = failed > MAX_FAILED_FRACTION * max(total, 1)
    if too_many:
        lines.append(f"  more than {100 * MAX_FAILED_FRACTION:.0f} % of the {unit}s failed: check the inputs")
    return "\n".join(lines), int(too_many)
