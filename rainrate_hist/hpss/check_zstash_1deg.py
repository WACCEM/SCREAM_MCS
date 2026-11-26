#!/usr/bin/env python3
"""Checks around the zstash backup of the 1 degree pixel files (slurm_zstash_1deg.sbatch). Standard library only; it reads, and writes only the files named.

zstash ``update`` adds whatever differs from its index below the current folder (filtered by ``--include``) and exits with status 0 even when files
could not be archived, so the job checks the work itself. The index is the SQLite file ``index.db`` of a zstash cache folder.

Commands:
  files    list the 1 degree files on disk (one relative path per line) and compare their number with --expect
  pending  the files of that list that are not in the index with the same size and time: what ``zstash update`` has to add
  dryrun   compare the list printed by ``zstash update --dry-run`` with the ``pending`` list (nothing may be missing or extra)
  index    require every file of the list to be in the index with the size and time it has on disk
  tars     print the tar archives that hold the files of the list (comma separated, for ``zstash check --tars``)
  sizes    compare the sizes of these tars (index) and of index.db (local copy) with the ``hsi ls -l`` listing of the HPSS folder
"""

from __future__ import annotations

import argparse
import datetime as dt
import glob
import os
import re
import sqlite3
import sys
from pathlib import Path

TIME_TOL = 1.0                                  # seconds, the tolerance zstash uses for modification times
DRYRUN_HEADER = "List of files to be updated"   # printed by zstash update --dry-run before the file names
# one line of `hsi ls -l`: mode, links, owner, group, size, date (3 fields), name
_LS = re.compile(r"^-[-rwxsStT]{9}\s+\d+\s+\S+\s+\S+\s+(\d+)\s+\w{3}\s+\d+\s+(?:\d{1,2}:\d{2}|\d{4})\s+(\S+)\s*$")


def disk_files(root: str | Path, patterns: list[str]) -> list[str]:
    """The files below ``root`` that match the glob ``patterns`` (``*`` does not cross ``/``). Output: sorted paths relative to ``root``."""
    found = set()
    # one glob per pattern; a set removes files that two patterns match
    for pattern in patterns:
        found.update(os.path.relpath(p, root) for p in glob.glob(os.path.join(str(root), pattern)) if os.path.isfile(p))
    return sorted(found)


def read_list(path: str | Path) -> list[str]:
    """The non-empty lines of a list file."""
    return [line for line in Path(path).read_text().splitlines() if line]


def index_entries(db: str | Path, names: set[str]) -> dict[str, tuple[int, dt.datetime, str]]:
    """The newest index entry of each of ``names``: ``{name: (size, mtime, tar)}`` (names without an entry are missing).

    A file that was archived twice has two rows; the one in the last tar (then at the largest offset) is the one that zstash extracts."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    out: dict[str, tuple[int, dt.datetime, str]] = {}
    # rows in the order of the tars, so that a later row replaces an earlier one
    for name, size, mtime, tar in con.execute("SELECT name, size, mtime, tar FROM files ORDER BY tar, offset"):
        if name in names:
            out[name] = (size, dt.datetime.fromisoformat(str(mtime)), tar)
    con.close()
    return out


def not_archived(root: str | Path, names: list[str], db: str | Path) -> list[str]:
    """The files of ``names`` that the index does not hold with their size and modification time (within :data:`TIME_TOL`)."""
    have = index_entries(db, set(names))
    out = []
    # compare every file with its index entry
    for name in names:
        st = os.stat(os.path.join(str(root), name))
        # zstash stores the time as naive UTC
        mtime = dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc).replace(tzinfo=None)
        entry = have.get(name)
        if entry is None or entry[0] != st.st_size or abs((mtime - entry[1]).total_seconds()) > TIME_TOL:
            out.append(name)
    return out


def dryrun_list(text: str) -> list[str]:
    """The file names that ``zstash update --dry-run`` printed (its standard output); an empty list if it printed none ("Nothing to update")."""
    lines = text.splitlines()
    if DRYRUN_HEADER not in lines:
        return []
    return [line for line in lines[lines.index(DRYRUN_HEADER) + 1:] if line]


def tars_of(db: str | Path, names: list[str]) -> list[str]:
    """The tars (names without ``.tar``) that hold the newest entry of the files ``names``, sorted."""
    return sorted({entry[2].removesuffix(".tar") for entry in index_entries(db, set(names)).values()})


def hpss_size_errors(db: str | Path, tars: list[str], listing: str) -> list[str]:
    """Compare the HPSS listing with the local index.

    Inputs: ``db`` the local index.db; ``tars`` tar names without ``.tar``; ``listing`` the output of ``hsi ls -l`` of the HPSS folder.
    Output: one message per tar (size of the ``tars`` table of the index) or index.db (size of the local file) that HPSS holds differently."""
    hpss = {m.group(2): int(m.group(1)) for m in (_LS.match(line) for line in listing.splitlines()) if m}
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    want = {"index.db": os.path.getsize(db)}
    # the size of every tar as zstash wrote it
    for tar in tars:
        row = con.execute("SELECT size FROM tars WHERE name = ? ORDER BY id DESC LIMIT 1", (f"{tar}.tar",)).fetchone()
        want[f"{tar}.tar"] = row[0] if row else -1
    con.close()
    return [f"{name}: HPSS has {hpss.get(name, 'no such file')}, expected {size}" for name, size in want.items() if hpss.get(name) != size]


def main(argv: list[str] | None = None) -> int:
    """Run one check; returns 0 if it holds, else 1."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["files", "pending", "dryrun", "index", "tars", "sizes"])
    ap.add_argument("--root", help="the folder zstash runs in (the member paths are relative to it)")
    ap.add_argument("--glob", nargs="+", help="files: glob patterns below --root")
    ap.add_argument("--expect", type=int, help="files: the number of files that must be there")
    ap.add_argument("--list", help="the list file (written by 'files', read by the other commands)")
    ap.add_argument("--out", help="pending: where to write the files that are not archived yet")
    ap.add_argument("--db", help="index.db of the zstash cache")
    ap.add_argument("--dryrun-output", help="dryrun: the saved standard output of zstash update --dry-run")
    ap.add_argument("--tars", help="sizes: comma separated tar names without .tar")
    ap.add_argument("--listing", help="sizes: the saved output of hsi ls -l of the HPSS folder")
    args = ap.parse_args(argv)

    # list the files on disk and compare their number
    if args.command == "files":
        names = disk_files(args.root, args.glob)
        Path(args.list).write_text("".join(f"{n}\n" for n in names))
        print(f"{len(names)} files below {args.root} (expected {args.expect})")
        return 0 if len(names) == args.expect else 1
    # what is left to archive
    if args.command == "pending":
        names = read_list(args.list)
        todo = not_archived(args.root, names, args.db)
        Path(args.out).write_text("".join(f"{n}\n" for n in todo))
        print(f"{len(todo)} of {len(names)} files are not in the index yet")
        return 0
    # the dry run must name exactly the files that are left to archive
    if args.command == "dryrun":
        want, got = set(read_list(args.list)), set(dryrun_list(Path(args.dryrun_output).read_text()))
        extra, missing = sorted(got - want), sorted(want - got)
        print(f"dry run lists {len(got)} files, expected {len(want)}: {len(extra)} extra, {len(missing)} missing")
        for label, some in (("extra", extra), ("missing", missing)):
            for name in some[:5]:
                print(f"  {label}: {name}")
        return 1 if extra or missing else 0
    # every file is in the index
    if args.command == "index":
        names = read_list(args.list)
        todo = not_archived(args.root, names, args.db)
        print(f"{len(names) - len(todo)} of {len(names)} files are in the index with their size and time")
        for name in todo[:5]:
            print(f"  not archived: {name}")
        return 1 if todo else 0
    if args.command == "tars":
        print(",".join(tars_of(args.db, read_list(args.list))))
        return 0
    errors = hpss_size_errors(args.db, args.tars.split(","), Path(args.listing).read_text())
    print("\n".join(errors) if errors else f"HPSS sizes of index.db and {len(args.tars.split(','))} tar(s) agree with the index")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
