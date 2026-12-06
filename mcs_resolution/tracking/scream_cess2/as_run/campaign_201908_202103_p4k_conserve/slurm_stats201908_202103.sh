#!/bin/bash
#SBATCH -A m1867
#SBATCH -J stats201908_202103
#SBATCH --qos=regular
#SBATCH --nodes=4
#SBATCH -C cpu
#SBATCH --time=04:00:00
#SBATCH --exclusive
#SBATCH --output=logs/log_stats201908_202103_%j.log

# The stats job of a chunk on several nodes (config/generate_tbpf_mcstracking_scripts.py --stats-nodes N): the links to the cloudid and track
# files of the months and the stitched track numbers first (serial, a few minutes), then trackstats ... speed over the whole chunk with
# run_parallel: 2. A Dask scheduler runs on the first node and 64 workers on every node (the scheduler file is the second argument
# of the run script). The serial steps (identifymcs, robustmcs) run on the first node while the others wait, so more nodes pay only when the
# parallel steps (trackstats, matchpf, mapfeature, speed) dominate.
date

module load python
source activate /global/common/software/m1867/python/pyflex26.3
export PYTHONPATH=/pscratch/sd/f/feng045/tbpf_code_19a3373${PYTHONPATH:+:$PYTHONPATH}

# Join the periods of this chunk: one folder with links to their files, the stitched tracknumbers file (--require-seams: a boundary
# without a shared cloudid file would restart the tracks there, the job stops instead)
python /pscratch/sd/f/feng045/tbpf_code_19a3373/runscripts/link_period_folders.py /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/campaign_201908_202103 /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2019-08/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2019-09/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2019-10/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2019-11/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2019-12/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-01/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-02/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-03/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-04/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-05/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-06/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-07/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-08/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-09/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-10/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-11/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-12/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2021-01/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2021-02/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2021-03/ || exit 1
python /pscratch/sd/f/feng045/tbpf_code_19a3373/runscripts/stitch_tracknumbers.py /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20190803.0000_20210306.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20190803.0000_20190901.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20190901.0000_20191001.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20191001.0000_20191101.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20191101.0000_20191201.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20191201.0000_20200101.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20200101.0000_20200201.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20200201.0000_20200301.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20200301.0000_20200401.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20200401.0000_20200501.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20200501.0000_20200601.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20200601.0000_20200701.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20200701.0000_20200801.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20200801.0000_20200901.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20200901.0000_20201001.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20201001.0000_20201101.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20201101.0000_20201201.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20201201.0000_20210101.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20210101.0000_20210201.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20210201.0000_20210301.0000.nc /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/stats/tracknumbers_20210301.0000_20210306.0000.nc --tracking-dirs /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2019-08/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2019-09/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2019-10/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2019-11/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2019-12/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-01/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-02/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-03/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-04/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-05/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-06/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-07/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-08/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-09/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-10/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-11/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2020-12/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2021-01/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2021-02/ /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/tracking/2021-03/ --require-seams || exit 1
ulimit -n 32000
export DASK_DISTRIBUTED__COMM__TIMEOUTS__CONNECT=360s
export DASK_DISTRIBUTED__COMM__TIMEOUTS__TCP=360s
workers_per_node=64
scheduler_file=$SCRATCH/scheduler_${SLURM_JOB_ID}.json
rm -f $scheduler_file

dask-scheduler --scheduler-file=$scheduler_file > logs/dask_scheduler_${SLURM_JOB_ID}.log 2>&1 &
until [ -s $scheduler_file ]; do sleep 2; done
srun --kill-on-bad-exit=0 -N $SLURM_NNODES --ntasks-per-node=$workers_per_node --cpus-per-task=2 --cpu-bind=cores \
    dask-worker --scheduler-file=$scheduler_file --nthreads 1 --memory-limit=7GB --local-directory=/tmp \
    --worker-class distributed.Worker > logs/dask_workers_${SLURM_JOB_ID}.log 2>&1 &
# the run starts when all the workers are there (10 min at most)
python -c "
from dask.distributed import Client
client = Client(scheduler_file='$scheduler_file', timeout=120)
client.wait_for_workers($workers_per_node * $SLURM_NNODES, timeout=600)
client.close()"
status=$?
if [ $status -ne 0 ]; then
    echo "the Dask workers did not connect"
    exit $status
fi

# the exit status of python (not of the last date) is the exit status of the job, so a failed step shows as FAILED in sacct
python /pscratch/sd/f/feng045/tbpf_code_19a3373/runscripts/run_mcs_tbpf_unified.py /pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs/campaign/config_mcs_tbpf_SCREAMv1-Cess2-P4K_conserve_template_stats201908_202103.yml $scheduler_file
status=$?

date
exit $status
