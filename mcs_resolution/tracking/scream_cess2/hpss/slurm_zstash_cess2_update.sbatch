#!/bin/bash
# Add the Cess2 (3-km TUNE) MCS tracking RE-RUN of 2026-12 (area_method latlon) and every product made from it to the long-lived zstash archive
# of the whole SCREAMv1-cess2 folder, /home/f/feng045/SCREAMv1-cess2, with `zstash update` (xfer QOS). The archive keeps all it holds: the
# first tracking stays in tars 000000 .. 0000ae under the same names mcs/..., the re-run goes to new tars after them (zstash extract then gives
# the re-run for a name stored twice; mcs/README_hpss_restore.txt tells how to drop the names that only the first run has).
#
#   mkdir -p /pscratch/sd/f/feng045/SCREAM-decadal/cess2/hpss_update/logs      # the Slurm log folder must exist before sbatch
#   sbatch mcs_resolution/tracking/scream_cess2/hpss/slurm_zstash_cess2_update.sbatch
#
# What is added (zstash root /pscratch/sd/w/wcmca1/SCREAMv1-cess2, counted 2026-12-03 after the copies of that day):
#   mcs/                                       the re-run tree: 59,483 files (59,449 of the tracking, the rain-map climatology in
#                                              stats/monthly/, derived_products/ with 31 files, 2 restore notes) and 27,840 links, 627 GB
#   mcs_archive_20261202_fixed_area/stats/     the stats of the FIRST tracking under their new name: 65 files, 13.9 GB (19 of them were
#                                              made after the last update of this archive and are on HPSS nowhere else)
# The separate archive /home/f/feng045/SCREAMv1-cess2_mcs_latlon (slurm_zstash_cess2_latlon.sbatch, job 62515607) is not touched.
#
# Submitting the job again continues: what is archived already is not added again (the dry run then lists nothing) and the checks run again.
# Never run two jobs on this archive at the same time: both would rewrite its index.db.
#
# Steps; any failure stops the job:
#   1 the numbers of files and links on disk are the expected ones
#   2 index.db is in HPSS (an update, never a create); zstash update --dry-run names exactly the entries that are not in the index with the
#     same size and time (zstash's own rule: links with size 0), and a copy of that index is kept for step 5
#   3 a dated copy of index.db is made in HPSS (index.db.bak_<date>_job<id>_pre_latlon)
#   4 zstash update, with no error and no "could not be archived" in its output (zstash exits 0 even then)
#   5 index.db is read back from HPSS into a second, empty cache: every file is in it with its size and time, every link as a link, every
#     row of the index before the update is still there unchanged, and the sizes of index.db and of the new tars in HPSS agree with it
#   6 zstash check reads the tars that hold the added entries back from HPSS and compares the md5 of every file; the tars stay for step 7
#   7 sample files (the first and the last file of every folder two levels down) and one link are extracted from these tars and compared
#     with the originals byte for byte
#   8 the new tars and the index copy get the group of index.db; the kept tars and the extracted copies are deleted
#SBATCH --job-name=zstash_cess2_update
#SBATCH --account=m1867
#SBATCH --qos=xfer
#SBATCH --constraint=cron
#SBATCH --time=48:00:00
#SBATCH --mem=10G
#SBATCH --licenses=SCRATCH,hpss
#SBATCH --output=/pscratch/sd/f/feng045/SCREAM-decadal/cess2/hpss_update/logs/%x_%j.out

# ---- settings (each can be replaced from the environment of sbatch)
SRC="${SRC:-/pscratch/sd/w/wcmca1/SCREAMv1-cess2}"                   # the folder zstash runs in: member names are relative to it
HPSS="${HPSS:-/home/f/feng045/SCREAMv1-cess2}"                       # the archive that is updated
DIRS="${DIRS:-mcs mcs_archive_20261202_fixed_area/stats}"            # the folders below SRC that are added (space separated)
EXPECT_FILES="${EXPECT_FILES:-59548}"                                # regular files below DIRS
EXPECT_LINKS="${EXPECT_LINKS:-27840}"                                # symbolic links below DIRS
LAST_OLD_TAR="${LAST_OLD_TAR:-0000ae}"                               # the last tar before this update (the first tracking is in 000000 .. it)
REPO="${REPO:-/global/u1/f/feng045/program/scream}"
PY="${PY:-/global/common/software/m1867/python/py312/bin/python}"
WORK="${WORK:-/pscratch/sd/f/feng045/SCREAM-decadal/cess2/hpss_update}"

# the zstash filter: everything below each folder of DIRS (fnmatch, * also matches /)
INCLUDE=$(for d in $DIRS; do printf '%s/*,' "$d"; done); INCLUDE=${INCLUDE%,}
RUN="$WORK/job${SLURM_JOB_ID:-$$}"          # lists and logs of this run
CACHE="$WORK/cache_update"                  # zstash cache of the update (index.db and the tar being built)
VCACHE="$WORK/cache_verify"                 # second cache of the read-back, filled from HPSS only
mkdir -p "$RUN" "$CACHE" "$VCACHE" "$RUN/empty" "$RUN/restore"

# zstash comes with the E3SM unified environment (it must be loaded before set -u)
source /global/common/software/e3sm/anaconda_envs/load_latest_e3sm_unified_pm-cpu.sh
set -uo pipefail

# ---- helpers
# the system hsi and the py312 python must not pick up the libraries of the E3SM environment
HSI_BIN=$(type -P hsi || echo /usr/bin/hsi)
hsi() { env -u LD_LIBRARY_PATH -u LD_PRELOAD "$HSI_BIN" "$@"; }
PYI() { env -u LD_LIBRARY_PATH -u LD_PRELOAD "$PY" -I "$@"; }
# the index, tar and size checks of the 1 degree backup (they work on any list of regular files)
CHECK() { PYI "$REPO/rainrate_hist/hpss/check_zstash_1deg.py" "$@"; }
die() { echo "FAILED: $*"; echo "logs and lists: $RUN"; exit 1; }
step() { echo; echo "==== $(date '+%F %T')  $*"; }
# fail if a zstash log reports a problem; $1 = log file
no_errors() { ! grep -qE "^ERROR|Traceback|could not be archived" "$1" || { grep -E -m 10 "^ERROR|Traceback|could not be archived" "$1"; return 1; }; }

echo "zstash update of the Cess2 latlon re-run on $(hostname), job ${SLURM_JOB_ID:-none}"
echo "source $SRC ($DIRS) -> HPSS $HPSS ($(zstash version 2>&1 | tail -1)); include: $INCLUDE"
cd "$SRC" || die "no source folder $SRC"

# ---- 1 lists of the files and links on disk (names relative to SRC, as zstash stores them)
step "1 files and links on disk"
# shellcheck disable=SC2086
find $DIRS -type f | sort > "$RUN/disk_files.txt"
# shellcheck disable=SC2086
find $DIRS -type l | sort > "$RUN/disk_links.txt"
# shellcheck disable=SC2086
n_empty=$(find $DIRS -type d -empty | wc -l)
n_files=$(wc -l < "$RUN/disk_files.txt"); n_links=$(wc -l < "$RUN/disk_links.txt")
# shellcheck disable=SC2086
n_bytes=$(find $DIRS -type f -printf '%s\n' | awk '{s += $1} END {printf "%.0f", s}')
echo "files: $n_files (expected $EXPECT_FILES), links: $n_links (expected $EXPECT_LINKS), empty folders: $n_empty, $(awk -v b="$n_bytes" 'BEGIN {printf "%.1f", b / 1e9}') GB"
[ "$n_files" -eq "$EXPECT_FILES" ] || die "the number of files is not $EXPECT_FILES"
[ "$n_links" -eq "$EXPECT_LINKS" ] || die "the number of links is not $EXPECT_LINKS"
# zstash would store an empty folder as an entry of its own; the checks below know only files and links
[ "$n_empty" -eq 0 ] || die "$n_empty empty folders below $DIRS: remove them or extend the checks"

# ---- 2 the archive must exist; dry run against its index
step "2 dry run"
listing=$(hsi -q "ls -l $HPSS" 2>&1) || die "cannot list $HPSS: $listing"
grep -qE "\sindex\.db\s*$" <<< "$listing" || die "$HPSS holds no index.db: this job only updates an existing archive"
GROUP=$(awk '$NF ~ /(^|\/)index\.db$/ {print $4}' <<< "$listing")
echo "HPSS index.db group: ${GROUP:-unknown}"
# the index of an earlier run is set aside: HPSS is the reference (zstash update gets index.db from HPSS when the cache has none)
for c in "$CACHE" "$VCACHE"; do
    if [ -f "$c/index.db" ]; then mv "$c/index.db" "$c/index.db.old_job${SLURM_JOB_ID:-$$}"; fi
done
zstash update --hpss="$HPSS" --cache="$CACHE" --include="$INCLUDE" --dry-run > "$RUN/dryrun.out" 2> "$RUN/dryrun.log" || { tail -20 "$RUN/dryrun.log"; die "zstash update --dry-run"; }
no_errors "$RUN/dryrun.log" || die "the dry run reported errors, see $RUN/dryrun.log"
[ -f "$CACHE/index.db" ] || die "the dry run did not fetch index.db into $CACHE"
# the index before the update, for the unchanged-rows check of step 5
cp -p "$CACHE/index.db" "$RUN/index_pre.db" || die "cannot copy the index before the update"
# the entries that zstash has to add, by its own rule (name, lstat size with 0 for links, modification time within 1 s), files and links
PYI - "$RUN/index_pre.db" "$SRC" "$RUN/disk_files.txt" "$RUN/disk_links.txt" "$RUN/pending.txt" << 'EOF' || die "cannot compare the disk with the index"
import datetime as dt, os, sqlite3, stat, sys
db, root, files_list, links_list, out = sys.argv[1:6]
names = [n for p in (files_list, links_list) for n in open(p).read().splitlines() if n]
con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
rows = {}
# every index row of the names on disk: (size, mtime) of each copy
for name, size, mtime in con.execute("SELECT name, size, mtime FROM files"):
    rows.setdefault(name, []).append((size, dt.datetime.fromisoformat(str(mtime))))
todo = []
# an entry is pending unless one of its rows has the same size (0 for a link) and a time within 1 s (zstash update.py)
for name in names:
    st = os.lstat(os.path.join(root, name))
    size = 0 if stat.S_ISLNK(st.st_mode) else st.st_size
    mtime = dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc).replace(tzinfo=None)
    if not any(s == size and abs((mtime - t).total_seconds()) <= 1.0 for s, t in rows.get(name, [])):
        todo.append(name)
open(out, "w").write("".join(f"{n}\n" for n in todo))
print(f"{len(todo)} of {len(names)} entries (files and links) are not in the index yet")
EOF
CHECK dryrun --list "$RUN/pending.txt" --dryrun-output "$RUN/dryrun.out" || die "the dry run does not list exactly the entries that are missing"

if [ -s "$RUN/pending.txt" ]; then
    # ---- 3 a dated copy of the index in HPSS, before anything is added
    step "3 copy of the HPSS index.db"
    bak="index.db.bak_$(date +%Y%m%d)_job${SLURM_JOB_ID:-$$}_pre_latlon"
    hsi -q "cd $HPSS; cp index.db $bak" || die "cannot copy index.db in HPSS"
    size_now=$(hsi -q "ls -l $HPSS/index.db" 2>&1 | awk '$NF ~ /index\.db$/ {print $5}')
    size_bak=$(hsi -q "ls -l $HPSS/$bak" 2>&1 | awk -v n="$bak" 'index($NF, n) {print $5}')
    echo "$bak: $size_bak bytes (index.db $size_now, local copy $(stat -c %s "$RUN/index_pre.db"))"
    [ -n "$size_bak" ] && [ "$size_bak" = "$size_now" ] && [ "$size_now" = "$(stat -c %s "$RUN/index_pre.db")" ] || die "the copy of index.db in HPSS does not have its size"

    # ---- 4 the update
    step "4 zstash update"
    zstash update --hpss="$HPSS" --cache="$CACHE" --include="$INCLUDE" > "$RUN/update.log" 2>&1 || { tail -20 "$RUN/update.log"; die "zstash update"; }
    no_errors "$RUN/update.log" || die "zstash update reported errors, see $RUN/update.log"
    echo "members added: $(grep -c '^INFO: Archiving ' "$RUN/update.log") (pending: $(wc -l < "$RUN/pending.txt"))"
else
    echo "every entry is archived already: nothing to add, going on with the read-back"
fi

# ---- 5 read the index back from HPSS and compare it with the disk and with the index before the update
step "5 index read back from HPSS"
( cd "$VCACHE" && hsi -q "get index.db : $HPSS/index.db" ) || die "cannot get $HPSS/index.db"
CHECK index --root "$SRC" --list "$RUN/disk_files.txt" --db "$VCACHE/index.db" || die "the index in HPSS does not hold all files"
# links: the newest row of every link has no md5 (zstash stores a link as a link); the old rows are all still there, unchanged; the tars of
# the newest rows of all files and links are written to tars.txt (the tars that steps 6 and 7 read)
PYI - "$VCACHE/index.db" "$RUN/index_pre.db" "$RUN/disk_files.txt" "$RUN/disk_links.txt" "$RUN/tars.txt" "$LAST_OLD_TAR" << 'EOF' || die "the index in HPSS fails the link, old-row or tar checks"
import sqlite3, sys
post_db, pre_db, files_list, links_list, out, last_old = sys.argv[1:7]
files = set(open(files_list).read().split())
links = set(open(links_list).read().split())
cols = "name, size, mtime, md5, tar, offset"
pre = set(sqlite3.connect(f"file:{pre_db}?mode=ro", uri=True).execute(f"SELECT {cols} FROM files"))
post_rows = list(sqlite3.connect(f"file:{post_db}?mode=ro", uri=True).execute(f"SELECT {cols} FROM files ORDER BY tar, offset"))
newest = {}
# the newest row of every name (rows in tar and offset order: a later row replaces an earlier one, as zstash extract does)
for row in post_rows:
    newest[row[0]] = row
missing = sorted((files | links) - newest.keys())
bad_links = sorted(n for n in links if n in newest and newest[n][3] is not None)
lost = pre - set(post_rows)
tars = sorted({newest[n][4] for n in files | links if n in newest})
print(f"{len(files) + len(links) - len(missing)} of {len(files) + len(links)} files and links are in the index; {len(links) - len(bad_links) - len(set(missing) & links)} of {len(links)} links are in it as links")
print(f"{len(pre) - len(lost)} of {len(pre)} rows of the index before the update are unchanged; {len(post_rows) - len(pre)} rows added")
print(f"tars that hold the newest copy of the {len(files) + len(links)} entries: {tars[0] if tars else '-'} .. {tars[-1] if tars else '-'} ({len(tars)})")
for name in missing[:5]:
    print(f"  not in the index: {name}")
for name in bad_links[:5]:
    print(f"  not a link in the index: {name}")
# every newest copy must be in a tar written after the first tracking (hexadecimal tar numbers)
old_tars_used = sorted(t for t in tars if int(t[:6], 16) <= int(last_old, 16))
if old_tars_used:
    print(f"  entries still come from tars of the first run: {old_tars_used[:5]}")
open(out, "w").write(",".join(t.removesuffix(".tar") for t in tars) + "\n")
sys.exit(1 if missing or bad_links or lost or old_tars_used else 0)
EOF
TARS=$(cat "$RUN/tars.txt")
hsi -q "ls -l $HPSS" > "$RUN/hpss_ls.txt" 2>&1 || die "cannot list $HPSS"
CHECK sizes --db "$VCACHE/index.db" --tars "$TARS" --listing "$RUN/hpss_ls.txt" || die "HPSS sizes do not agree with the index"

# ---- 6 zstash check of the new tars: read back from HPSS, the md5 of every file; the tars stay in VCACHE for step 7
step "6 zstash check (reads the new tars back from HPSS)"
( cd "$RUN/empty" && zstash check --hpss="$HPSS" --cache="$VCACHE" --tars="$TARS" --keep ) > "$RUN/check.log" 2>&1 || { tail -20 "$RUN/check.log"; die "zstash check"; }
# zstash check exits 0 even when files fail: its closing message is the result
grep -q "No failures detected when checking the files" "$RUN/check.log" || { grep -m 20 -E "ERROR|md5 mismatch|Traceback" "$RUN/check.log"; die "zstash check found problems, see $RUN/check.log"; }
if grep -qE "md5 mismatch|size mismatch for|Encountered an error for files|Traceback" "$RUN/check.log"; then die "zstash check found problems, see $RUN/check.log"; fi
# ... and every file and link must have been among the members it checked (one "INFO: Checking <name>" line per member)
n_checked=$(grep -c "^INFO: Checking " "$RUN/check.log")
echo "members checked: $n_checked (files and links on disk: $((n_files + n_links)))"
[ "$n_checked" -ge "$((n_files + n_links))" ] || die "zstash check looked at fewer members than there are files and links"

# ---- 7 restore samples from the kept tars and compare them with the originals
step "7 sample files restored and compared"
# the first and the last file of every folder two levels down (mcs/stats, mcs/derived_products, ...), and the first link
awk -F/ '{k = $1 "/" $2; first[k] = first[k] ? first[k] : $0; last[k] = $0} END {for (d in first) {print first[d]; print last[d]}}' "$RUN/disk_files.txt" | sort -u > "$RUN/samples.txt"
head -1 "$RUN/disk_links.txt" > "$RUN/sample_link.txt"
echo "samples: $(wc -l < "$RUN/samples.txt") files, 1 link"
# the tars are in VCACHE (kept by the check): zstash extract opens them there and does not download them again
# shellcheck disable=SC2046
( cd "$RUN/restore" && zstash extract --hpss="$HPSS" --cache="$VCACHE" --keep $(cat "$RUN/samples.txt" "$RUN/sample_link.txt") ) > "$RUN/extract.log" 2>&1 || { tail -20 "$RUN/extract.log"; die "zstash extract"; }
no_errors "$RUN/extract.log" || die "zstash extract reported errors, see $RUN/extract.log"
# compare each restored file with the original, byte for byte
n_same=0
while read -r name; do
    cmp -s "$SRC/$name" "$RUN/restore/$name" || die "restored $name differs from the original (or is missing)"
    n_same=$((n_same + 1))
done < "$RUN/samples.txt"
link=$(cat "$RUN/sample_link.txt")
[ -L "$RUN/restore/$link" ] && [ "$(readlink "$RUN/restore/$link")" = "$(readlink "$SRC/$link")" ] || die "the restored link $link does not point where the original does"
echo "$n_same sample files identical to the originals; the link $link points to $(readlink "$SRC/$link")"

# ---- 8 group of the new HPSS files; clean up the kept tars and the restored copies
step "8 group and clean-up"
if [ -n "$GROUP" ]; then
    names="index.db"
    # the tars of the re-run and the dated index copy of this run
    for t in ${TARS//,/ }; do names="$names $t.tar"; done
    if [ -n "${bak:-}" ]; then names="$names $bak"; fi
    hsi -q "cd $HPSS; chgrp $GROUP $names" || echo "WARNING: chgrp $GROUP failed for $names"
fi
for t in ${TARS//,/ }; do /bin/rm -f "${VCACHE:?}/$t.tar"; done
/bin/rm -rf "${RUN:?}/restore"
echo "tars removed from $VCACHE; restored copies removed"

step "DONE: $n_files files and $n_links links of $DIRS (below $SRC) are in $HPSS (tars $TARS) and were read back; logs in $RUN"
