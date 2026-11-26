#!/usr/bin/env python3
"""Back up the 1 degree MCS pixel files of the E3SM runs to NERSC HPSS with htar, one tar archive per model (docs/hpss_e3sm.md).

The 1 degree files (``mcs_tbpf_hr2p0/<year>/mcstracking_1deg/<period>/mcstrack_*.nc``, made by rainrate_hist) were written after ``mcs_tbpf_hr2p0`` had
been archived, and htar cannot append. All years of a model go into ``<hpss-dir>/<model>_remap_0.1deg/mcs_tbpf_hr2p0_mcstracking_1deg.tar`` (with its
``.idx``); the members are the paths relative to the model folder, so a restore puts them back where they were. The archive is written by
``write_archive`` of hpss_e3sm_backup.py: skipped if it exists, ``htar -c -V -Hcrc``, read back with ``htar -K -Hverify=crc``, recorded in a CSV.

**Without --run nothing is written**: the script prints the plan and exits. htar works on login and xfer nodes only: run it in the xfer QOS
(slurm_hpss_e3sm_backup_1deg.sbatch). Restore with hpss_e3sm_restore.py (``--dirs mcs_tbpf_hr2p0_mcstracking_1deg``).

Examples::

    # what would be archived (nothing is written)
    python hpss_e3sm_backup_1deg.py

    # one model, for real (inside an xfer job)
    python hpss_e3sm_backup_1deg.py --models ne120 --run
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hpss_e3sm_backup as B  # noqa: E402
import hpss_e3sm_lib as H  # noqa: E402

log = logging.getLogger("hpss_e3sm_backup_1deg")

PARENT_DIR = "mcs_tbpf_hr2p0"                       # the production tree that holds the 1 degree files
SUB_DIR = "mcstracking_1deg"                        # their folder below <PARENT_DIR>/<year>/
ARCHIVE_NAME = f"{PARENT_DIR}_{SUB_DIR}"            # <ARCHIVE_NAME>.tar in HPSS


def build_parser() -> argparse.ArgumentParser:
    """Command line of the script. Returns the argument parser."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=H.DEFAULT_ROOT, help="data root with <model>_remap_0.1deg (default %(default)s)")
    ap.add_argument("--models", nargs="+", choices=H.MODELS, default=list(H.MODELS), help="models (default both)")
    ap.add_argument("--hpss-dir", default=H.DEFAULT_HPSS_DIR, help="HPSS parent folder, must exist (default %(default)s)")
    ap.add_argument("--min-age-min", type=float, default=30.0,
                    help="leave a model for later (SKIP) if its newest file is younger than this many minutes (default 30; 0 switches the check off)")
    ap.add_argument("--no-crc", action="store_true", help="no CRCs in the index and no verification afterwards (not recommended)")
    ap.add_argument("--verify-existing", action="store_true", help="also read an archive that is in HPSS already back against its CRCs")
    ap.add_argument("--work-dir", metavar="DIR", help="list files, htar logs and the CSV report (default <root>/_hpss_logs); only written with --run")
    ap.add_argument("--run", action="store_true", help="write the archives; without it the script prints the plan and writes nothing")
    return ap


def plan_1deg(root: str | Path, model: str, hpss_dir: str, min_age_min: float = 30.0) -> H.ArchivePlan:
    """The archive of the 1 degree pixel files of one model.

    Inputs: ``root`` the data root; ``model``; ``hpss_dir`` the HPSS parent; ``min_age_min`` (default 30, see ``--min-age-min``). Output: an
    :class:`H.ArchivePlan` with the files of every ``<PARENT_DIR>/<year>/<SUB_DIR>``; no file is opened. Raises :class:`H.HpssError` if there is none."""
    base = Path(root) / H.model_folder(model)
    # the 1 degree folder of every year
    folders = sorted(base.glob(f"{PARENT_DIR}/[0-9][0-9][0-9][0-9]/{SUB_DIR}"))
    if not folders:
        raise H.HpssError(f"no {PARENT_DIR}/<year>/{SUB_DIR} below {base}")
    plan = H.ArchivePlan(model, ARCHIVE_NAME, base, H.hpss_tar_path(hpss_dir, model, ARCHIVE_NAME))
    newest = 0.0
    # one scan per year (the same checks as for a whole directory), added up into one plan
    for folder in folders:
        scan = H.scan_directory(base, str(folder.relative_to(base)))
        plan.members += scan.members
        plan.links += scan.links
        plan.empty_dirs += scan.empty_dirs
        plan.bytes += scan.bytes
        plan.problems += scan.problems
        plan.warnings += scan.warnings
        newest = max(newest, scan.newest)
    return H.judge_plan(plan, newest, min_age_min, time.time())


def main(argv: list[str] | None = None) -> int:
    """Plan (and with --run write) one archive per model; returns the exit status (1 if an archive was refused or failed)."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    root = Path(args.root).expanduser()
    work = Path(args.work_dir) if args.work_dir else root / "_hpss_logs"
    try:
        plans = [plan_1deg(root, model, args.hpss_dir, args.min_age_min) for model in args.models]
    except H.HpssError as exc:
        raise SystemExit(f"error: {exc}") from None
    # The plan table
    print(f"{'archive':64s} {'files':>9s} {'links':>8s} {'GB':>8s}  notes")
    for p in plans:
        notes = p.problems + ([f"SKIP: {p.skip}"] if p.skip else []) + p.warnings
        print(f"{p.hpss_path[len(args.hpss_dir.rstrip('/')) + 1:]:64s} {len(p.members):9,d} {len(p.links):8,d} {p.bytes / 1e9:8.1f}  " + ("; ".join(notes) or "ok"))
    if not args.run:
        print("(plan only: add --run to write the archives)")
        return 1 if any(p.problems for p in plans) else 0

    # Real run: a transfer host, the HPSS parent must exist, the model folders below it are made
    try:
        H.ensure_transfer_host()
        if H.hsi_ls(args.hpss_dir) is None:
            raise H.HpssError(f"the HPSS folder {args.hpss_dir} does not exist")
        for folder in sorted({p.hpss_path.rsplit("/", 1)[0] for p in plans}):
            H.hsi_mkdir_p(folder)
    except H.HpssError as exc:
        raise SystemExit(f"error: {exc}") from None
    t0 = time.time()
    results = []
    # one archive after the other: one line per finished archive
    for plan in plans:
        r = B.write_archive(plan, work, not args.no_crc, args.verify_existing)
        results.append(r)
        print(f"{r.status:10s} {r.plan.model + '/' + r.plan.tar_name:56s} {r.seconds:7.0f} s  {r.message}", flush=True)
    # The CSV report of the run (the model is in the name: two jobs of one second must not share a report)
    report = B.write_report(results, work, prefix=f"backup_1deg_{'_'.join(args.models)}")
    bad = [r for r in results if r.status in ("failed", "refused", "incomplete")]
    print(f"done in {time.time() - t0:.0f} s: {len(results) - len(bad)} ok, {len(bad)} failed / refused / incomplete; report {report}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
