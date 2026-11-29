#!/bin/bash
# HPSS backup of the GSMaPv8 MCS data (hpss_gsmap_backup.py) in the xfer QOS. htar does not work on compute nodes.
#
#   mkdir -p /pscratch/sd/f/feng045/gsmap_review/hpss/logs        # the Slurm log folder must exist before sbatch
#   SETS=stats sbatch --export=ALL slurm_hpss_gsmap.sbatch        # the two small archives of the analysis data (run first)
#   SETS=tracking sbatch --export=ALL slurm_hpss_gsmap.sbatch     # 11 archives, about 231 GB each
#   SETS=inputs sbatch --export=ALL slurm_hpss_gsmap.sbatch       # 11 archives of about 193 GB and the run reports
#
# Submitting the same job again continues: archives that passed every check have a record in <WORK>/done and are skipped.
# The plan without writing anything (login node): python hpss_gsmap_backup.py --sets tracking inputs
#
#   SETS   one or more of: stats tracking inputs (space separated, set in front of sbatch)
#   REPO, PY, WORK   the repository, the Python, and the folder of lists, logs, records and reports
#SBATCH --job-name=gsmap_hpss
#SBATCH --account=m1867
#SBATCH --qos=xfer
#SBATCH --constraint=cron
#SBATCH --time=48:00:00
#SBATCH --mem=8G
#SBATCH --licenses=SCRATCH,hpss
#SBATCH --output=/pscratch/sd/f/feng045/gsmap_review/hpss/logs/%x_%j.out

SETS="${SETS:?set SETS to one or more of: stats tracking inputs}"
REPO="${REPO:-/global/u1/f/feng045/program/scream}"
PY="${PY:-/global/common/software/m1867/python/py312/bin/python}"
WORK="${WORK:-/pscratch/sd/f/feng045/gsmap_review/hpss}"

echo "GSMaPv8 HPSS backup, SETS=$SETS on $(hostname), job ${SLURM_JOB_ID:-none}"
# SETS is split into words on purpose
PYTHONDONTWRITEBYTECODE=1 "$PY" -u "$REPO/mcs_resolution/tracking/gsmap/hpss/hpss_gsmap_backup.py" --sets $SETS --work-dir "$WORK" --run
