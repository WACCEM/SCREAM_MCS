#!/bin/bash
# Back up the 1 degree MCS pixel files (mcstracking_1deg) of the SCREAM runs and of IMERG to HPSS with zstash, in the xfer QOS.
# (The E3SM 1 degree files go to htar archives: tracking_e3sm/slurm_hpss_e3sm_backup_1deg.sbatch.)
#
#   mkdir -p /pscratch/sd/f/feng045/mcs_rainhist/hpss/logs          # the Slurm log folder must exist before sbatch
#   for T in scream cess2 imerg; do sbatch --export=ALL,TARGET=$T rainrate_hist/hpss/slurm_zstash_1deg.sbatch; done
#
#   TARGET   scream  update /home/f/feng045/SCREAM-decadal           (ne1024, ne256/ctl, ne256/tune)
#            cess2   update /home/f/feng045/SCREAMv1-cess2           (SCREAMv1 Cess2, the 3-km TUNE run): DONE for the first Cess2 tracking; since
#                    the tracking re-run of 2026-12 the folder holds new 1 degree files, which are archived with the whole re-run tree by
#                    mcs_resolution/tracking/scream_cess2/hpss/slurm_zstash_cess2_update.sbatch (into this same archive) and
#                    slurm_zstash_cess2_latlon.sbatch (the separate archive /home/f/feng045/SCREAMv1-cess2_mcs_latlon): this target stops at once
#            imerg   create /home/f/feng045/SCREAM-decadal/IMERGv7   (IMERG V7; later submissions update it)
#                    2007-2017: 96,394 files (2026-11-25); 2018-2020 added 2026-11-28 (26,298 files): 122,692
#
# The three archives are independent and may run at the same time. Never run two jobs on ONE archive: both would rewrite its index.db.
# zstash create / update have no --workers option (only extract and check have it): one process builds one tar at a time.
# The index comes from HPSS at the start of every job (a fresh cache folder of this script, outside the source tree), so submitting a job again
# continues from what HPSS holds.
#
# Steps; any failure stops the job:
#   1 the number of 1 degree files on disk is the expected one
#   2 (update) zstash update --dry-run names exactly the files that are not in the index yet: nothing else gets added
#   3 (update) a dated copy of the HPSS index.db is made (index.db.bak_<date>_job<id>_pre1deg)
#   4 zstash update (or create), with no error and no "could not be archived" in its output (zstash exits 0 even then)
#   5 index.db is read back from HPSS into a second, empty cache: every 1 degree file is in it with its size and time, and the sizes of
#     index.db and of the tars in HPSS agree with it
#   6 zstash check reads the tars that hold the 1 degree files back from HPSS and compares the md5 of every file
#SBATCH --job-name=zstash_1deg
#SBATCH --account=m1867
#SBATCH --qos=xfer
#SBATCH --constraint=cron
#SBATCH --time=24:00:00
#SBATCH --mem=10G
#SBATCH --licenses=SCRATCH,hpss
#SBATCH --output=/pscratch/sd/f/feng045/mcs_rainhist/hpss/logs/%x_%j.out

TARGET="${TARGET:?set TARGET=scream, cess2 or imerg}"
REPO="${REPO:-/global/u1/f/feng045/program/scream}"
PY="${PY:-/global/common/software/m1867/python/py312/bin/python}"
WORK="${WORK:-/pscratch/sd/f/feng045/mcs_rainhist/hpss}"

# ---- what each target archives: the folder zstash runs in, the HPSS folder, the zstash filter, the same files as globs, and their number
case "$TARGET" in
    scream)
        SRC=/pscratch/sd/w/wcmca1/SCREAM-decadal/mcs_tbpf
        HPSS=/home/f/feng045/SCREAM-decadal
        INCLUDE="ne1024/*/mcstracking_1deg/*.nc,ne256/*/mcstracking_1deg/*.nc"
        GLOBS=("ne1024/*/mcstracking_1deg/*/*.nc" "ne256/*/*/mcstracking_1deg/*/*.nc")
        EXPECT=289047 ;;
    cess2)
        # the 1 degree files of the re-run are archived with the whole re-run tree by the Cess2 scripts (see the header), not here
        echo "TARGET=cess2 is closed: the 1 degree files of the Cess2 re-run are archived by mcs_resolution/tracking/scream_cess2/hpss/slurm_zstash_cess2_update.sbatch"; exit 2
        SRC=/pscratch/sd/w/wcmca1/SCREAMv1-cess2
        HPSS=/home/f/feng045/SCREAMv1-cess2
        INCLUDE="mcs/mcstracking_1deg/*.nc"
        GLOBS=("mcs/mcstracking_1deg/*/*.nc")
        EXPECT=13920 ;;
    imerg)
        SRC=/pscratch/sd/w/wcmca1/MCSMIP
        HPSS=/home/f/feng045/SCREAM-decadal/IMERGv7
        INCLUDE="mcstracking_1deg/*.nc"
        GLOBS=("mcstracking_1deg/*/*.nc")
        EXPECT=122692 ;;
    *)
        echo "unknown TARGET '$TARGET' (scream, cess2 or imerg)"; exit 2 ;;
esac

RUN="$WORK/$TARGET/job${SLURM_JOB_ID:-$$}"          # lists and logs of this run
CACHE="$WORK/cache_$TARGET"                          # zstash cache of create / update (index.db and the tar being built)
VCACHE="$WORK/cache_${TARGET}_verify"                # second cache of the read-back, filled from HPSS only
mkdir -p "$RUN" "$CACHE" "$VCACHE" "$RUN/empty"

# zstash comes with the E3SM unified environment (it must be loaded before set -u)
source /global/common/software/e3sm/anaconda_envs/load_latest_e3sm_unified_pm-cpu.sh
set -uo pipefail

# the system hsi and the py312 python must not pick up the libraries of the E3SM environment (zstash cleans these variables for hsi too)
HSI_BIN=$(type -P hsi || echo /usr/bin/hsi)
hsi() { env -u LD_LIBRARY_PATH -u LD_PRELOAD "$HSI_BIN" "$@"; }
CHECK() { env -u LD_LIBRARY_PATH -u LD_PRELOAD "$PY" -I "$REPO/rainrate_hist/hpss/check_zstash_1deg.py" "$@"; }
die() { echo "FAILED: $*"; echo "logs and lists: $RUN"; exit 1; }
step() { echo; echo "==== $(date '+%F %T')  $*"; }
# fail if a zstash log reports a problem; $1 = log file
no_errors() { ! grep -qE "^ERROR|Traceback|could not be archived" "$1" || { grep -E -m 10 "^ERROR|Traceback|could not be archived" "$1"; return 1; }; }

echo "zstash backup of the 1 degree files, TARGET=$TARGET on $(hostname), job ${SLURM_JOB_ID:-none}"
echo "source $SRC -> HPSS $HPSS ($(zstash version 2>&1 | tail -1))"
cd "$SRC" || die "no source folder $SRC"

step "1 files on disk"
CHECK files --root "$SRC" --glob "${GLOBS[@]}" --expect "$EXPECT" --list "$RUN/disk.txt" || die "the number of 1 degree files is not $EXPECT"

# create or update: decided by what HPSS holds (hsi writes its listing to stderr)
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
if [ "$TARGET" != imerg ] && [ "$MODE" != update ]; then die "no index.db in $HPSS: this target must already exist"; fi
echo "mode: $MODE"

# the group of the files in the archive (SCREAM-decadal is shared with group m1867): new files get the same one. For a new archive, the
# group of the archive it sits in
if [ "$MODE" = update ]; then ref="$HPSS/index.db"; else ref="$(dirname "$HPSS")/index.db"; fi
GROUP=$(hsi -q "ls -l $ref" 2>&1 | awk '$NF ~ /index\.db$/ {print $4}')
echo "group of $ref: ${GROUP:-unknown}"

# the index of an earlier run is set aside: HPSS is the reference
for c in "$CACHE" "$VCACHE"; do
    if [ -f "$c/index.db" ]; then mv "$c/index.db" "$c/index.db.old_job${SLURM_JOB_ID:-$$}"; fi
done

if [ "$MODE" = create ]; then
    step "4 zstash create"
    zstash create --hpss="$HPSS" --cache="$CACHE" --include="$INCLUDE" . > "$RUN/create.log" 2>&1 || { tail -20 "$RUN/create.log"; die "zstash create"; }
    no_errors "$RUN/create.log" || die "zstash create reported errors, see $RUN/create.log"
    echo "files added: $(grep -c '^INFO: Archiving ' "$RUN/create.log")"
else
    step "2 dry run"
    zstash update --hpss="$HPSS" --cache="$CACHE" --include="$INCLUDE" --dry-run > "$RUN/dryrun.out" 2> "$RUN/dryrun.log" || { tail -20 "$RUN/dryrun.log"; die "zstash update --dry-run"; }
    no_errors "$RUN/dryrun.log" || die "the dry run reported errors, see $RUN/dryrun.log"
    CHECK pending --root "$SRC" --list "$RUN/disk.txt" --db "$CACHE/index.db" --out "$RUN/pending.txt" || die "cannot compare the files with the index"
    CHECK dryrun --list "$RUN/pending.txt" --dryrun-output "$RUN/dryrun.out" || die "the dry run does not list exactly the 1 degree files that are missing"

    if [ -s "$RUN/pending.txt" ]; then
        step "3 copy of the HPSS index.db"
        bak="index.db.bak_$(date +%Y%m%d)_job${SLURM_JOB_ID:-$$}_pre1deg"
        hsi -q "cd $HPSS; cp index.db $bak" || die "cannot copy index.db in HPSS"
        size_now=$(hsi -q "ls -l $HPSS/index.db" 2>&1 | awk '$NF ~ /index\.db$/ {print $5}')
        size_bak=$(hsi -q "ls -l $HPSS/$bak" 2>&1 | awk -v n="$bak" 'index($NF, n) {print $5}')
        [ -n "$size_now" ] && [ "$size_now" = "$size_bak" ] || die "the copy $bak has size '$size_bak', index.db '$size_now'"
        echo "$HPSS/$bak ($size_bak bytes)"

        step "4 zstash update"
        zstash update --hpss="$HPSS" --cache="$CACHE" --include="$INCLUDE" > "$RUN/update.log" 2>&1 || { tail -20 "$RUN/update.log"; die "zstash update"; }
        no_errors "$RUN/update.log" || die "zstash update reported errors, see $RUN/update.log"
        echo "files added: $(grep -c '^INFO: Archiving ' "$RUN/update.log")"
    else
        echo "every file is archived already: nothing to add, going on with the read-back"
    fi
fi

step "5 index read back from HPSS"
( cd "$VCACHE" && hsi -q "get index.db : $HPSS/index.db" ) || die "cannot get $HPSS/index.db"
CHECK index --root "$SRC" --list "$RUN/disk.txt" --db "$VCACHE/index.db" || die "the index in HPSS does not hold all 1 degree files"
TARS=$(CHECK tars --list "$RUN/disk.txt" --db "$VCACHE/index.db") || die "cannot list the tars"
echo "tars that hold the 1 degree files: $TARS"
# the same group as before for index.db, the tars of the 1 degree files, copies of index.db and, for a new archive, its folder
if [ -n "$GROUP" ]; then
    names="index.db"
    for t in ${TARS//,/ }; do names="$names $t.tar"; done
    [ "$TARGET" = imerg ] && { hsi -q "chgrp $GROUP $HPSS" || echo "WARNING: chgrp $GROUP $HPSS failed"; }
    hsi -q "cd $HPSS; chgrp $GROUP $names" || echo "WARNING: chgrp $GROUP failed for $names"
    if [ -n "${bak:-}" ]; then hsi -q "cd $HPSS; chgrp $GROUP $bak" || echo "WARNING: chgrp $GROUP $bak failed"; fi
fi
hsi -q "ls -l $HPSS" > "$RUN/hpss_ls.txt" 2>&1 || die "cannot list $HPSS"
CHECK sizes --db "$VCACHE/index.db" --tars "$TARS" --listing "$RUN/hpss_ls.txt" || die "HPSS sizes do not agree with the index"

step "6 zstash check (reads the tars back from HPSS)"
( cd "$RUN/empty" && zstash check --hpss="$HPSS" --cache="$VCACHE" --tars="$TARS" ) > "$RUN/check.log" 2>&1 || { tail -20 "$RUN/check.log"; die "zstash check"; }
# zstash check exits 0 even when files fail: its closing message is the result
grep -q "No failures detected when checking the files" "$RUN/check.log" || { grep -m 20 -E "ERROR|md5 mismatch|Traceback" "$RUN/check.log"; die "zstash check found problems, see $RUN/check.log"; }
if grep -qE "md5 mismatch|size mismatch for|Encountered an error for files|Traceback" "$RUN/check.log"; then die "zstash check found problems, see $RUN/check.log"; fi
# ... and every 1 degree file must have been among the files it checked (one "INFO: Checking <name>" line per file)
n_checked=$(grep -c "^INFO: Checking .*mcstracking_1deg/" "$RUN/check.log")
echo "files checked: $n_checked (1 degree files: $EXPECT)"
[ "$n_checked" -ge "$EXPECT" ] || die "zstash check looked at fewer files than there are"

step "DONE: $EXPECT 1 degree files of $TARGET are in $HPSS and were read back; logs in $RUN"
