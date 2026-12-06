#!/bin/bash
#SBATCH -A m1867
#SBATCH -J track202011
#SBATCH --qos=regular
#SBATCH --nodes=1
#SBATCH -C cpu
#SBATCH --time=02:00:00
#SBATCH --exclusive
#SBATCH --output=logs/log_track202011_%j.log

# One node, one job of config/generate_tbpf_mcstracking_scripts.py: a track job (idfeature, tracksingle, gettracks of one month), the
# plain job of a chunk of one month (all steps), or a stats job on one node (--stats-nodes 1: the links and the stitched track numbers of
# its chunk first, then trackstats ... speed over the whole chunk). The run script starts its own Dask LocalCluster (run_parallel: 1 and
# nprocesses in the config). The filled copies of this template are written by the generator, which says what each job does.
date

module load python
source activate /global/common/software/m1867/python/pyflex26.3
export PYTHONPATH=/pscratch/sd/f/feng045/tbpf_code_19a3373${PYTHONPATH:+:$PYTHONPATH}

# the exit status of python (not of the last date) is the exit status of the job, so a failed step shows as FAILED in sacct
python /pscratch/sd/f/feng045/tbpf_code_19a3373/runscripts/run_mcs_tbpf_unified.py /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/campaign/config_mcs_tbpf_SCREAMv1-Cess2-P4K_conserve_template_track202011.yml
status=$?

date
exit $status
