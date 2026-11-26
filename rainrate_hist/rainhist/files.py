"""Listing the hourly pixel files of a dataset: time stamps, the period filter, duplicates, months, and chunks of consecutive files.

A pixel file is named ``mcstrack_YYYYMMDD_HHMMSS.nc`` and sits in a folder named by its period ``YYYYMMDD.HHMM_YYYYMMDD.HHMM`` (start inclusive,
end exclusive). The same hour can exist in two folders (the E3SM runs keep 00:00 of 1 January of the next year in both year folders):
``select_files(..., dedup=True)`` keeps one, the one whose folder period contains the time stamp.
"""

from __future__ import annotations

import calendar as pycal
import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path

from .config import list_input_paths

NAME_RE = re.compile(r"mcstrack_(\d{8})_(\d{6})\.nc$")
FOLDER_RE = re.compile(r"(\d{8})\.(\d{4})_(\d{8})\.(\d{4})$")


@dataclass(frozen=True)
class PixelFile:
    """One hourly file: its ``path``, its time stamp ``time`` and the period ``(folder_start, folder_end)`` of its folder (None if unnamed)."""

    path: str
    time: dt.datetime
    folder_start: object = None
    folder_end: object = None

    def month(self):
        """``(year, month)`` of the time stamp."""
        return (self.time.year, self.time.month)


def parse_timestamp(path):
    """Time stamp of a pixel file from its name, or ``None`` when the name does not match ``mcstrack_YYYYMMDD_HHMMSS.nc``."""
    m = NAME_RE.search(Path(path).name)
    return dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S") if m else None


def parse_folder_period(path):
    """``(start, end)`` datetimes from the name of the folder of a file (``YYYYMMDD.HHMM_YYYYMMDD.HHMM``), or ``(None, None)``."""
    m = FOLDER_RE.search(Path(path).parent.name)
    if not m:
        return None, None
    return (dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M"), dt.datetime.strptime(m.group(3) + m.group(4), "%Y%m%d%H%M"))


def period_bounds(start, end):
    """``(first, last)`` datetimes of a period of days: ``first`` = start 00:00 (included), ``last`` = the day after ``end`` 00:00 (excluded)."""
    return (dt.datetime.combine(start, dt.time()), dt.datetime.combine(end, dt.time()) + dt.timedelta(days=1))


def select_files(paths, start, end, dedup=False):
    """The pixel files of a period, sorted by time.

    Args:
        paths: iterable of file paths (names that are not pixel files are ignored).
        start, end: first and last day of the period (``datetime.date``); times from ``start`` 00:00 up to (not including) ``end`` + 1 day 00:00.
        dedup: False (default) keeps every file (the coarsening step needs each file, whatever folder it is in); True keeps one file per time
            stamp: the one whose folder period contains the time stamp (start <= t < end), else the first path in sorted order.

    Returns:
        list of ``PixelFile`` sorted by (time, path).
    """
    first, last = period_bounds(start, end)
    out = []
    for p in paths:
        t = parse_timestamp(p)
        if t is None or not (first <= t < last):
            continue
        fs, fe = parse_folder_period(p)
        out.append(PixelFile(str(p), t, fs, fe))
    out.sort(key=lambda f: (f.time, f.path))
    if not dedup:
        return out
    # One file per time stamp
    kept, i = [], 0
    while i < len(out):
        j = i
        while j < len(out) and out[j].time == out[i].time:
            j += 1
        group = out[i:j]
        owner = [f for f in group if f.folder_start is not None and f.folder_start <= f.time < f.folder_end]
        kept.append(owner[0] if owner else group[0])
        i = j
    return kept


def find_files(cfg, dedup=False):
    """The pixel files of a dataset's period (``select_files`` applied to the configured glob), without the ``exclude_years`` of the config.

    The year of a file is that of its time stamp (the same rule that assigns a file to a month).
    """
    files = select_files(list_input_paths(cfg), cfg.start, cfg.end, dedup)
    if cfg.exclude_years:
        files = [f for f in files if f.time.year not in cfg.exclude_years]
    return files


def duplicates(files):
    """Time stamps that occur more than once in a list of ``PixelFile`` (sorted by time): ``{time: [paths]}``."""
    seen = {}
    for f in files:
        seen.setdefault(f.time, []).append(f.path)
    return {t: p for t, p in seen.items() if len(p) > 1}


def months_of_period(start, end):
    """List of ``(year, month)`` from the month of ``start`` to the month of ``end``."""
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def days_in_month(year, month, calendar):
    """Days of a month in ``calendar`` (``"standard"`` or ``"noleap"``)."""
    return 28 if (calendar == "noleap" and month == 2) else pycal.monthrange(year, month)[1]


def expected_hours(year, month, calendar, start=None, end=None):
    """Hours a month should have: ``24 * days``, counting only the days inside ``start`` .. ``end`` (dates, optional) at the period edges."""
    n = days_in_month(year, month, calendar)
    first = max(1, (start.day if start and (start.year, start.month) == (year, month) else 1))
    last = min(n, (end.day if end and (end.year, end.month) == (year, month) else n))
    return 24 * max(0, last - first + 1)


def chunk_files(files, size, by_month=False):
    """Split a list of files into chunks of consecutive files, at most ``size`` each.

    Args:
        files: list of ``PixelFile`` in time order.
        size: largest number of files in a chunk.
        by_month: True never lets a chunk cross a month boundary (a chunk then belongs to one month); default False.

    Returns:
        list of lists of ``PixelFile``.
    """
    chunks, cur = [], []
    for f in files:
        if cur and (len(cur) >= size or (by_month and f.month() != cur[0].month())):
            chunks.append(cur)
            cur = []
        cur.append(f)
    if cur:
        chunks.append(cur)
    return chunks


def stride(items, task_id, n_tasks):
    """The items of one task of a job array: ``items[task_id::n_tasks]``."""
    if not 0 <= task_id < n_tasks:
        raise ValueError(f"task id {task_id} is outside 0..{n_tasks - 1}")
    return list(items)[task_id::n_tasks]
