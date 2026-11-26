#!/bin/bash
# Back up the 1 degree MCS pixel files of the E3SM runs to HPSS with htar in the xfer QOS (tracking_e3sm/hpss_e3sm_backup_1deg.py; docs/hpss_e3sm.md).
# One archive per model: <HPSS_DIR>/<model>_remap_0.1deg/mcs_tbpf_hr2p0_mcstracking_1deg.tar. xfer jobs run on a login-type node and are free of
# charge; htar does not work on compute nodes. Submitting the same job again after a failure continues: an archive that is in HPSS with its index
# is skipped.
#
# See the plan first (writes nothing):   python tracking_e3sm/hpss_e3sm_backup_1deg.py
# Submit one job per model:              for M in ne120 ne30; do sbatch --export=ALL,MODELS=$M tracking_e3sm/slurm_hpss_e3sm_backup_1deg.sbatch; done
#
#   MODELS   ne120, ne30 or both (a space-separated list: MODELS="ne120 ne30" in front of sbatch)           (default: ne120 ne30)
#   EXTRA    more hpss_e3sm_backup_1deg.py options in one string, e.g. "--verify-existing"
#   ROOT, HPSS_DIR (must exist in HPSS), REPO, PY: where the data, the archives and the code are.
#SBATCH --job-name=e3sm_hpss_1deg
#SBATCH --account=m1657
#SBATCH --qos=xfer
#SBATCH --constraint=cron
#SBATCH --time=24:00:00
#SBATCH --mem=8G
#SBATCH --licenses=SCRATCH,hpss
#SBATCH --output=/pscratch/sd/f/feng045/E3SM_polun/_hpss_logs/slurm/%x_%j.out

# ---- what to back up (overridable from the environment)
REPO="${REPO:-/global/u1/f/feng045/program/scream}"
PY="${PY:-/global/common/software/m1867/python/py312/bin/python}"
ROOT="${ROOT:-/pscratch/sd/f/feng045/E3SM_polun}"
MODELS="${MODELS:-ne120 ne30}"
HPSS_DIR="${HPSS_DIR:-/home/f/feng045/E3SM_polun}"   # must exist
EXTRA="${EXTRA:-}"                             # more options, e.g. "--verify-existing"

echo "HPSS backup of the 1 degree files on $(hostname), job ${SLURM_JOB_ID:-none}: models $MODELS from $ROOT to $HPSS_DIR, commit $(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo unknown) (plus uncommitted changes, if any)"
# shellcheck disable=SC2086
"$PY" -u -I "$REPO/tracking_e3sm/hpss_e3sm_backup_1deg.py" --root "$ROOT" --models $MODELS --hpss-dir "$HPSS_DIR" $EXTRA --run
rc=$?
echo "hpss_e3sm_backup_1deg exited with $rc"
exit $rc
