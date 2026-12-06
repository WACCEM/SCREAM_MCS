#!/bin/bash
#SBATCH -A m1867
#SBATCH -J Cess2mcs
#SBATCH -t 24:00:00
#SBATCH -q regular
#SBATCH -C cpu
#SBATCH --nodes=5
#SBATCH --cpus-per-task=128
#SBATCH --exclusive
#SBATCH --output=logs/log_SCREAM-Cess2_global.log
#SBATCH --mail-type=END
#SBATCH --mail-user=zhe.feng@pnnl.gov

# SUPERSEDED (2026-12-03): job script of the FIRST Cess2 tracking (fixed pixel area), kept as its record; its folders were archived and
# .../SCREAMv1-cess2/mcs now holds the re-run. Current tracking: gen_cess2_tracking_campaign.py
echo "ERROR: superseded job script of the first Cess2 tracking, see gen_cess2_tracking_campaign.py"
exit 1

date

module load python
source activate /global/common/software/m1867/python/pyflex-dev

# Run Python
cd /global/homes/f/feng045/program/PyFLEXTRKR-dev/runscripts
python run_mcs_tbpf_mcsmip.py /global/homes/f/feng045/program/scream/mcs_resolution/tracking/scream_cess2/config_mcs_tbpf_SCREAMv1-Cess2-P0K_healpix_fixedarea.yml

date
