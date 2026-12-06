#!/bin/bash
# Back up the PROCESSED data of the SCREAM Cess2 P4K run (+4 K SST) to a new zstash archive in HPSS, in the xfer QOS:
#   mcs/            the MCS tracking tree (campaign, tracking, mcstracking pixel files, stats, profile, and derived_products: the 0.1 degree
#                   rain-rate histograms and the MCS environment, copied there after their runs)
#   remap_0.1deg/   the hourly output remapped conservatively to 0.1 degree (the input of the tracking; 108 GB)
#   maps/           the ne1024pg2 -> 0.1 degree conservative map (3.5 GB)
# The raw model output in the same folder (1hi.INSTANT, 1ma_ne30pg2, 3hi_ne120pg2, 3hi_ne30pg2, 6hi_ne30pg2) is input, not processed data,
# and is excluded (zstash --exclude). A copy of slurm_zstash_cess2_latlon.sbatch (P0K) with these names, the exclusion and the folder check.
#
#   mkdir -p /pscratch/sd/f/feng045/SCREAM-decadal/cess2/hpss_p4k/logs      # the Slurm log folder must exist before sbatch
#   EXPECT_FILES=<n> EXPECT_LINKS=<n> sbatch mcs_resolution/tracking/scream_cess2/hpss/slurm_zstash_cess2_p4k.sbatch
# (count the files and links of the three folders just before; the job stops when the counts differ)
#
# Submitting the job again continues: an archive that holds index.db is updated (nothing is added when the tree did not change) and
# checked again. Never run two jobs on this archive at the same time: both would rewrite its index.db.
#
# Steps; any failure stops the job:
#   1 the top folder holds only the processed and the excluded folders; the numbers of files and links of the processed ones are the expected ones
#   2 zstash create (or update) with the exclusion, with no error and no "could not be archived" in its output (zstash exits 0 even then)
#   3 index.db is read back from HPSS into a second, empty cache: every file is in it with its size and time, every link is in it, and the
#     sizes of index.db and of the tars in HPSS agree with it
#   4 zstash check reads every tar back from HPSS and compares the md5 of every file; the tars are kept in the second cache for step 5
#   5 sample files (the first and the last file of every top folder) and one link are extracted from these tars and compared with the
#     originals byte for byte; then the kept tars and the extracted copies are deleted
#SBATCH --job-name=zstash_cess2_p4k
#SBATCH --account=m1867
#SBATCH --qos=xfer
#SBATCH --constraint=cron
#SBATCH --time=48:00:00
#SBATCH --mem=10G
#SBATCH --licenses=SCRATCH,hpss
#SBATCH --output=/pscratch/sd/f/feng045/SCREAM-decadal/cess2/hpss_p4k/logs/%x_%j.out

# ---- settings (each can be replaced from the environment of sbatch)
SRC="${SRC:-/pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K}"             # the folder zstash runs in: member names are relative to it
HPSS="${HPSS:-/home/f/feng045/SCREAMv1-cess2-P4K_processed}"       # the new HPSS folder of the archive
KEEP_DIRS="${KEEP_DIRS:-mcs remap_0.1deg maps}"                   # the processed folders that are archived
RAW_DIRS="${RAW_DIRS:-1hi.INSTANT 1ma_ne30pg2 3hi_ne120pg2 3hi_ne30pg2 6hi_ne30pg2}"   # raw model output: excluded
EXPECT_FILES="${EXPECT_FILES:?give the number of regular files of KEEP_DIRS}"
EXPECT_LINKS="${EXPECT_LINKS:?give the number of symbolic links of KEEP_DIRS}"
REPO="${REPO:-/global/u1/f/feng045/program/scream}"
PY="${PY:-/global/common/software/m1867/python/py312/bin/python}"
WORK="${WORK:-/pscratch/sd/f/feng045/SCREAM-decadal/cess2/hpss_p4k}"

RUN="$WORK/job${SLURM_JOB_ID:-$$}"          # lists and logs of this run
CACHE="$WORK/cache_create"                  # zstash cache of create / update (index.db and the tar being built)
VCACHE="$WORK/cache_verify"                 # second cache of the read-back, filled from HPSS only
mkdir -p "$RUN" "$CACHE" "$VCACHE" "$RUN/empty" "$RUN/restore"

# zstash comes with the E3SM unified environment (it must be loaded before set -u)
source /global/common/software/e3sm/anaconda_envs/load_latest_e3sm_unified_pm-cpu.sh
set -uo pipefail

# ---- helpers
# the system hsi and the py312 python must not pick up the libraries of the E3SM environment
HSI_BIN=$(type -P hsi || echo /usr/bin/hsi)
hsi() { env -u LD_LIBRARY_PATH -u LD_PRELOAD "$HSI_BIN" "$@"; }
# the index, tar and size checks of the 1 degree backup (they work on any list of regular files)
CHECK() { env -u LD_LIBRARY_PATH -u LD_PRELOAD "$PY" -I "$REPO/rainrate_hist/hpss/check_zstash_1deg.py" "$@"; }
die() { echo "FAILED: $*"; echo "logs and lists: $RUN"; exit 1; }
step() { echo; echo "==== $(date '+%F %T')  $*"; }
# fail if a zstash log reports a problem; $1 = log file
no_errors() { ! grep -qE "^ERROR|Traceback|could not be archived" "$1" || { grep -E -m 10 "^ERROR|Traceback|could not be archived" "$1"; return 1; }; }

# the zstash exclusion: every file below a raw folder (zstash matches the member names, which have no leading ./)
EXCLUDE=$(for d in $RAW_DIRS; do printf '%s/*,' "$d"; done); EXCLUDE=${EXCLUDE%,}
echo "zstash backup of the processed Cess2 P4K data on $(hostname), job ${SLURM_JOB_ID:-none}"
echo "archived: $KEEP_DIRS; excluded: $EXCLUDE"
echo "source $SRC -> HPSS $HPSS ($(zstash version 2>&1 | tail -1))"
cd "$SRC" || die "no source folder $SRC"

# ---- 1 lists of the files and links on disk (names relative to SRC, as zstash stores them)
step "1 files and links on disk"
# every entry of the top folder must be a processed or a raw folder (anything new would be archived without being counted)
for e in $(ls -A); do
    case " $KEEP_DIRS $RAW_DIRS " in *" $e "*) ;; *) die "unexpected entry $SRC/$e: add it to KEEP_DIRS or RAW_DIRS";; esac
done
find $KEEP_DIRS -type f | sort > "$RUN/disk_files.txt"
find $KEEP_DIRS -type l | sort > "$RUN/disk_links.txt"
n_files=$(wc -l < "$RUN/disk_files.txt"); n_links=$(wc -l < "$RUN/disk_links.txt")
n_bytes=$(find $KEEP_DIRS -type f -printf '%s\n' | awk '{s += $1} END {printf "%.0f", s}')
echo "files: $n_files (expected $EXPECT_FILES), links: $n_links (expected $EXPECT_LINKS), $(awk -v b="$n_bytes" 'BEGIN {printf "%.1f", b / 1e9}') GB"
[ "$n_files" -eq "$EXPECT_FILES" ] || die "the number of files is not $EXPECT_FILES"
[ "$n_links" -eq "$EXPECT_LINKS" ] || die "the number of links is not $EXPECT_LINKS"

# ---- create or update: decided by what HPSS holds (hsi writes its listing to stderr)
listing=$(hsi -q "ls -l $HPSS" 2>&1); listing_rc=$?
if grep -qE "\sindex\.db\s*$" <<< "$listing"; then
    MODE=update
elif grep -qE "\.tar\s*$" <<< "$listing"; then
    die "$HPSS holds tar files but no index.db (an interrupted create?): look at it before going on"
elif [ "$listing_rc" -ne 0 ] && ! grep -q "HPSS_ENOENT" <<< "$listing"; then
    # a failed listing is not the same as "there is no archive": never create on top of it
    die "cannot list $HPSS: $listing"
else
    MODE=create
fi
echo "mode: $MODE"

# the index of an earlier run is set aside: HPSS is the reference
for c in "$CACHE" "$VCACHE"; do
    if [ -f "$c/index.db" ]; then mv "$c/index.db" "$c/index.db.old_job${SLURM_JOB_ID:-$$}"; fi
done

# ---- 2 write the archive
step "2 zstash $MODE"
if [ "$MODE" = create ]; then
    zstash create --hpss="$HPSS" --cache="$CACHE" --exclude="$EXCLUDE" . > "$RUN/create.log" 2>&1 || { tail -20 "$RUN/create.log"; die "zstash create"; }
    no_errors "$RUN/create.log" || die "zstash create reported errors, see $RUN/create.log"
    echo "members added: $(grep -c '^INFO: Archiving ' "$RUN/create.log")"
else
    zstash update --hpss="$HPSS" --cache="$CACHE" --exclude="$EXCLUDE" > "$RUN/update.log" 2>&1 || { tail -20 "$RUN/update.log"; die "zstash update"; }
    no_errors "$RUN/update.log" || die "zstash update reported errors, see $RUN/update.log"
    echo "members added: $(grep -c '^INFO: Archiving ' "$RUN/update.log")"
fi

# ---- 3 read the index back from HPSS and compare it with the disk
step "3 index read back from HPSS"
( cd "$VCACHE" && hsi -q "get index.db : $HPSS/index.db" ) || die "cannot get $HPSS/index.db"
CHECK index --root "$SRC" --list "$RUN/disk_files.txt" --db "$VCACHE/index.db" || die "the index in HPSS does not hold all files"
# every link is in the index (zstash stores a link with no md5; its size and time are those of the link, so they are not compared)
env -u LD_LIBRARY_PATH -u LD_PRELOAD "$PY" -I - "$VCACHE/index.db" "$RUN/disk_links.txt" << 'EOF' || die "the index in HPSS does not hold all links"
import sqlite3, sys
# the names of the links on disk, and those of the index entries without md5 (links, folders)
links = set(open(sys.argv[2]).read().split())
con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
no_md5 = {name for (name,) in con.execute("SELECT name FROM files WHERE md5 IS NULL")}
missing = sorted(links - no_md5)
print(f"{len(links) - len(missing)} of {len(links)} links are in the index")
sys.exit(1 if missing else 0)
EOF
TARS=$(CHECK tars --list "$RUN/disk_files.txt" --db "$VCACHE/index.db") || die "cannot list the tars"
echo "tars: $TARS"
hsi -q "ls -l $HPSS" > "$RUN/hpss_ls.txt" 2>&1 || die "cannot list $HPSS"
CHECK sizes --db "$VCACHE/index.db" --tars "$TARS" --listing "$RUN/hpss_ls.txt" || die "HPSS sizes do not agree with the index"

# ---- 4 zstash check: every tar back from HPSS, the md5 of every file; the tars stay in VCACHE for step 5
step "4 zstash check (reads the tars back from HPSS)"
( cd "$RUN/empty" && zstash check --hpss="$HPSS" --cache="$VCACHE" --keep ) > "$RUN/check.log" 2>&1 || { tail -20 "$RUN/check.log"; die "zstash check"; }
# zstash check exits 0 even when files fail: its closing message is the result
grep -q "No failures detected when checking the files" "$RUN/check.log" || { grep -m 20 -E "ERROR|md5 mismatch|Traceback" "$RUN/check.log"; die "zstash check found problems, see $RUN/check.log"; }
if grep -qE "md5 mismatch|size mismatch for|Encountered an error for files|Traceback" "$RUN/check.log"; then die "zstash check found problems, see $RUN/check.log"; fi
# ... and every file must have been among the members it checked (one "INFO: Checking <name>" line per member)
n_checked=$(grep -c "^INFO: Checking " "$RUN/check.log")
echo "members checked: $n_checked (regular files: $EXPECT_FILES)"
[ "$n_checked" -ge "$EXPECT_FILES" ] || die "zstash check looked at fewer members than there are files"

# ---- 5 restore samples from the kept tars and compare them with the originals
step "5 sample files restored and compared"
# the first and the last file of every top folder, and the first link
awk -F/ '{first[$1] = first[$1] ? first[$1] : $0; last[$1] = $0} END {for (d in first) {print first[d]; print last[d]}}' "$RUN/disk_files.txt" | sort -u > "$RUN/samples.txt"
head -1 "$RUN/disk_links.txt" > "$RUN/sample_link.txt"
echo "samples: $(wc -l < "$RUN/samples.txt") files, $(wc -l < "$RUN/sample_link.txt") link(s)"
# the tars are in VCACHE (kept by the check): zstash extract opens them there and does not download them again
( cd "$RUN/restore" && zstash extract --hpss="$HPSS" --cache="$VCACHE" --keep $(cat "$RUN/samples.txt" "$RUN/sample_link.txt") ) > "$RUN/extract.log" 2>&1 || { tail -20 "$RUN/extract.log"; die "zstash extract"; }
no_errors "$RUN/extract.log" || die "zstash extract reported errors, see $RUN/extract.log"
# compare each restored file with the original, byte for byte
n_same=0
while read -r name; do
    cmp -s "$SRC/$name" "$RUN/restore/$name" || die "restored $name differs from the original (or is missing)"
    n_same=$((n_same + 1))
done < "$RUN/samples.txt"
echo "$n_same sample files identical to the originals"
# the restored link points where the original does (a tree without links, EXPECT_LINKS=0, has none to check)
link=$(cat "$RUN/sample_link.txt")
if [ -n "$link" ]; then
    [ -L "$RUN/restore/$link" ] && [ "$(readlink "$RUN/restore/$link")" = "$(readlink "$SRC/$link")" ] || die "the restored link $link does not point where the original does"
    echo "the link $link points to $(readlink "$SRC/$link")"
fi

# ---- clean up: the kept tars (about 600 GB) and the restored copies
for t in ${TARS//,/ }; do /bin/rm -f "${VCACHE:?}/$t.tar"; done
/bin/rm -rf "${RUN:?}/restore"
echo "tars removed from $VCACHE; restored copies removed"

step "DONE: $EXPECT_FILES files and $EXPECT_LINKS links of $SRC are in $HPSS and were read back; logs in $RUN"
