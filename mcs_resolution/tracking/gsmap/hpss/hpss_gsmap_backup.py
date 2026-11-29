#!/usr/bin/env python
"""HPSS backup (htar) of the GSMaPv8 MCS data and of the 2010-2020 analysis data of both observations.

The archives are written and read back with the tools of the E3SM backup (``tracking_e3sm/hpss_e3sm_lib.py`` and ``write_archive`` of
``hpss_e3sm_backup.py``, see ``docs/hpss_e3sm.md``): ``htar -c -Hcrc``, ``htar -K -Hverify=crc``; symbolic links and empty folders are not put into
the tar but into ``<tar>.links.tsv`` next to it. Added here: the member list that HPSS reports must be the list that was written, and sample files are
restored and compared byte for byte.

Sets (``--sets``):
  stats     <HPSS>/GSMaP/analysis_stats_2010_2020.tar and <HPSS>/SCREAM-decadal/IMERGv7_stats/analysis_stats_2010_2020.tar: the CFS files of
            ``publish_obs_data.py`` (members relative to its CFS_ROOT)
  tracking  <HPSS>/GSMaP/mcs_tbpf/<year>.tar: <year>/ and campaign_<year>/ of the GSMaPv8 tracking outputs
  inputs    <HPSS>/GSMaP/IR_GSMaP_Combined_V8/<year>.tar and _reports.tar: the combined MergIR Tb + GSMaP input files

Usage (HPSS needs a login node or the xfer QOS: slurm_hpss_gsmap.sbatch):
  python hpss_gsmap_backup.py --sets tracking inputs                                  # the plan: scans only, nothing is written
  python hpss_gsmap_backup.py --sets stats --work-dir DIR --run                       # write, verify, restore samples
  python hpss_gsmap_backup.py --restore-links <HPSS tar> --dest FOLDER                # after htar -x in FOLDER: recreate the links
"""

from __future__ import annotations

import argparse
import csv
import filecmp
import json
import os
import random
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))                          # publish_obs_data
sys.path.insert(0, str(HERE.parents[3] / "tracking_e3sm"))    # the E3SM HPSS tools

import hpss_e3sm_backup as E  # noqa: E402
import hpss_e3sm_lib as H  # noqa: E402
import publish_obs_data as P  # noqa: E402

HPSS_HOME = "/home/f/feng045"                                 # parent of the HPSS folders of the archives
TRACKING_ROOT = P.GSMAP                                       # <year>/ and campaign_<year>/
INPUT_ROOT = "/pscratch/sd/w/wcmca1/GSMaP/IR_GSMaP_Combined_V8"
GROUP = "m1867"                                               # group of the new HPSS files and folders
YEARS = list(range(2010, 2021))
SETS = ("stats", "tracking", "inputs")
N_SAMPLES = 5                                                 # files restored and compared per archive


def stats_plans(hpss_home: str = HPSS_HOME) -> list[H.ArchivePlan]:
    """The two archives of the analysis data on CFS (one per observation).

    Args:
        hpss_home: HPSS parent folder (default HPSS_HOME).

    Returns:
        list of two ArchivePlan with the members relative to P.CFS_ROOT."""
    targets = {"gsmapv8": f"{hpss_home}/GSMaP/analysis_stats_2010_2020.tar",
               "imergv7": f"{hpss_home}/SCREAM-decadal/IMERGv7_stats/analysis_stats_2010_2020.tar"}
    plans = []
    # one archive per data set, made from the CFS copies (checked against the sources by publish_obs_data.py verify)
    for dataset, tar in targets.items():
        members = [relative for _, relative in P.files_of(dataset)]
        stats = [os.stat(os.path.join(P.CFS_ROOT, m)) for m in members]
        plan = H.ArchivePlan("stats", dataset, Path(P.CFS_ROOT), tar, members=members, bytes=sum(s.st_size for s in stats))
        plans.append(H.judge_plan(plan, max(s.st_mtime for s in stats), 30.0, time.time()))
    return plans


def tree_plan(kind: str, name: str, base: str, trees: list[str], hpss_path: str) -> H.ArchivePlan:
    """One archive of one or more folders below ``base``.

    Args:
        kind: label of the set (part of the names of the list and log files).
        name: name of the archive within its set (with kind, unique).
        base: folder that the member paths are relative to.
        trees: folders below base that go into the archive; links are listed, never followed.
        hpss_path: path of the tar in HPSS.

    Returns:
        ArchivePlan; a missing folder is a problem of the plan."""
    plan = H.ArchivePlan(kind, name, Path(base), hpss_path)
    newest = 0.0
    # scan every folder with the rules of the E3SM backup and add up
    for tree in trees:
        if not (Path(base) / tree).is_dir():
            plan.problems.append(f"{base}/{tree} is not a folder")
            continue
        scan = H.scan_directory(base, tree)
        plan.members += scan.members
        plan.links += scan.links
        plan.empty_dirs += scan.empty_dirs
        plan.bytes += scan.bytes
        plan.problems += scan.problems
        plan.warnings += scan.warnings
        newest = max(newest, scan.newest)
    return H.judge_plan(plan, newest, 30.0, time.time())


def tracking_plans(years: list[int], hpss_home: str = HPSS_HOME, root: str = TRACKING_ROOT) -> list[H.ArchivePlan]:
    """One archive per year of the tracking outputs: <year>/ and campaign_<year>/ (arguments as in tree_plan)."""
    return [tree_plan("mcs_tbpf", str(y), root, [str(y), f"campaign_{y}"], f"{hpss_home}/GSMaP/mcs_tbpf/{y}.tar") for y in years]


def input_plans(years: list[int], hpss_home: str = HPSS_HOME, root: str = INPUT_ROOT) -> list[H.ArchivePlan]:
    """One archive per year of the combined input files, and one of the run reports (arguments as in tree_plan)."""
    names = [str(y) for y in years] + (["_reports"] if years == YEARS else [])
    return [tree_plan("inputs", n, root, [n], f"{hpss_home}/GSMaP/IR_GSMaP_Combined_V8/{n}.tar") for n in names]


def listing_differences(listing: str, members: list[str]) -> tuple[list[str], list[str]]:
    """Compare the output of ``htar -t`` with the member list that was written.

    Args:
        listing: text printed by htar -t.
        members: the relative paths given to htar -c.

    Returns:
        (paths of the list that the archive does not report, paths that it reports beyond the list); both sorted."""
    reported = set(H.parse_htar_list(listing))
    return sorted(set(members) - reported), sorted(reported - set(members))


def check_listing(plan: H.ArchivePlan, work: Path) -> str:
    """The member list of the archive in HPSS must be the list that was written.

    Returns:
        "" if equal, else a message."""
    log = work / "logs" / f"{plan.model}_{plan.tar_name}.list.log"
    rc, _ = H.run_tool(H.htar_list_cmd(plan.hpss_path), log_path=log)
    if rc != 0:
        return f"htar -t exited {rc}, see {log}"
    # the whole log file: run_tool returns only the end of a long output
    missing, extra = listing_differences(log.read_text(errors="replace"), plan.members)
    if missing or extra:
        return f"listing differs: {len(missing)} missing (first {missing[:2]}), {len(extra)} extra (first {extra[:2]})"
    return ""


def check_samples(plan: H.ArchivePlan, work: Path, n: int = N_SAMPLES) -> str:
    """Restore ``n`` files of the archive into the work folder and compare them byte for byte with their sources; the restored copies are removed.

    Returns:
        "" if all are identical, else a message."""
    sample = sorted(random.Random(plan.tar_name + plan.model).sample(plan.members, min(n, len(plan.members))))
    folder = work / "restore" / f"{plan.model}_{plan.tar_name[:-4]}"
    folder.mkdir(parents=True, exist_ok=True)
    log = work / "logs" / f"{plan.model}_{plan.tar_name}.sample.log"
    rc, _ = H.run_tool(H.htar_extract_cmd(plan.hpss_path, sample, nostage=True), cwd=folder, log_path=log)
    bad = [m for m in sample if not ((folder / m).is_file() and filecmp.cmp(folder / m, plan.base / m, shallow=False))]
    if rc != 0 or bad:
        return f"restore of {len(sample)} samples: htar exited {rc}, {len(bad)} differ or are missing ({bad[:2]}), see {log}"
    shutil.rmtree(folder)                                    # only the folder made above, with the restored copies
    return ""


def set_group(plan: H.ArchivePlan) -> str:
    """Give the tar, its index, its manifest and their folder the group GROUP. Returns "" or a message (not a failure of the backup)."""
    folder = plan.hpss_path.rsplit("/", 1)[0]
    names = [plan.hpss_path, plan.hpss_path + ".idx"] + ([plan.manifest_path] if plan.has_manifest else []) + [folder]
    failed = [n for n in names if H.run_tool(["hsi", "-q", f"chgrp {GROUP} {n}"])[0] != 0]
    return f"chgrp {GROUP} failed for {len(failed)} entries" if failed else ""


def back_up(plan: H.ArchivePlan, work: Path) -> dict:
    """Write one archive (or find it in HPSS), then check its listing and restored samples.

    An archive that passed every check before has a record ``<work>/done/<name>.json`` and is not touched again. An archive that is in HPSS without a
    record (a job that stopped between writing and checking) is read back against its CRCs.

    Args:
        plan: the archive.
        work: folder of the list files, logs, records and restored samples.

    Returns:
        dict: archive, status ("verified" is the only success), files, links, bytes, seconds, message."""
    tag = f"{plan.model}_{plan.tar_name}"
    record = work / "done" / f"{tag}.json"
    if record.is_file():
        return json.loads(record.read_text())
    start = time.time()
    if not plan.problems and not plan.skip:
        H.hsi_mkdir_p(plan.hpss_path.rsplit("/", 1)[0])
    result = E.write_archive(plan, work, crc=True, verify_existing=True)
    status, message = result.status, result.message
    # write_archive says "verified" after the CRC read-back; now the listing and the sample restore
    if status == "verified":
        problem = check_listing(plan, work) or check_samples(plan, work)
        if problem:
            status, message = "failed", f"{message}; {problem}"
        else:
            note = set_group(plan)
            message = f"{message}; {note}" if note else message
    row = dict(archive=plan.hpss_path, status=status, files=len(plan.members), links=len(plan.links), bytes=plan.bytes,
               seconds=round(time.time() - start), message=message)
    if status == "verified":
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps(row, indent=1))
    return row


def restore_links(tar: str, dest: str, work: Path) -> None:
    """Recreate the symbolic links and empty folders of an archive in ``dest`` (the folder in which htar -x was run).

    Args:
        tar: HPSS path of the tar (its manifest is <tar>.links.tsv).
        dest: folder that plays the role of the source root.
        work: folder for the copy of the manifest.

    Links whose target is inside the original source root are rewritten to point into dest."""
    local = work / (Path(tar).name + H.MANIFEST_SUFFIX)
    H.hsi_get(tar + H.MANIFEST_SUFFIX, local)
    manifest = H.parse_manifest(local.read_text())
    print(H.apply_manifest(manifest, dest, relink_to=dest))


def main(argv: list[str] | None = None) -> int:
    """Command line (see the module docstring). Returns 0 if every selected archive is verified (or, without --run, if no plan has a problem)."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sets", nargs="+", choices=SETS, help="which archives")
    parser.add_argument("--years", nargs="+", type=int, default=YEARS, help="years of the sets tracking and inputs (default 2010-2020)")
    parser.add_argument("--hpss-home", default=HPSS_HOME, help="HPSS parent folder (default %(default)s)")
    parser.add_argument("--work-dir", help="folder of list files, logs, records, samples and the report (needed with --run and --restore-links)")
    parser.add_argument("--run", action="store_true", help="write to HPSS (without it the plan is printed)")
    parser.add_argument("--restore-links", metavar="TAR", help="recreate the links of this HPSS archive in --dest")
    parser.add_argument("--dest", help="folder for --restore-links")
    args = parser.parse_args(argv)
    if args.restore_links:
        if not (args.dest and args.work_dir):
            parser.error("--restore-links needs --dest and --work-dir")
        restore_links(args.restore_links, args.dest, Path(args.work_dir))
        return 0
    if not args.sets or (args.run and not args.work_dir):
        parser.error("--sets is needed, and --work-dir with --run")
    if args.run:
        H.ensure_transfer_host()

    # Scan: the plans of the selected sets, in the order of --sets
    plans: list[H.ArchivePlan] = []
    for name in args.sets:
        if name == "stats":
            plans += stats_plans(args.hpss_home)
        elif name == "tracking":
            plans += tracking_plans(args.years, args.hpss_home)
        else:
            plans += input_plans(args.years, args.hpss_home)
    for plan in plans:
        state = "PROBLEM " + "; ".join(plan.problems[:2]) if plan.problems else (plan.skip or "ok")
        print(f"{plan.hpss_path}: {len(plan.members)} files, {len(plan.links)} links, {plan.bytes / 1e9:.1f} GB  [{state}]", flush=True)
    if not args.run:
        return 1 if any(p.problems for p in plans) else 0

    # Write and check one archive after the other; the report is rewritten after every archive
    work = Path(args.work_dir)
    work.mkdir(parents=True, exist_ok=True)
    report = work / f"report_{'-'.join(args.sets)}_{os.environ.get('SLURM_JOB_ID', 'login')}.csv"
    rows = []
    for plan in plans:
        try:
            row = back_up(plan, work)
        except H.HpssError as exc:
            row = dict(archive=plan.hpss_path, status="failed", files=len(plan.members), links=len(plan.links), bytes=plan.bytes, seconds=0, message=str(exc))
        rows.append(row)
        with open(report, "w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        print(f"{time.strftime('%F %T')} {row['status']:9s} {row['archive']}  ({row['seconds']} s) {row['message']}", flush=True)
    verified = sum(r["status"] == "verified" for r in rows)
    print(f"{verified} of {len(plans)} archives verified; report {report}")
    return 0 if verified == len(plans) else 1


if __name__ == "__main__":
    sys.exit(main())
