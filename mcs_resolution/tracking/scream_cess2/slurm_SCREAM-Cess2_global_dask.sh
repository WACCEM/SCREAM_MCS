#!/bin/bash
#SBATCH -A m1867
#SBATCH -J Cess2mcs
#SBATCH --qos=regular
#SBATCH --nodes=5
#SBATCH --ntasks-per-node=128   # 128 workers per node (1 worker per core)
#SBATCH --cpus-per-task=1       # 1 CPU per worker
#SBATCH -C cpu
#SBATCH --time=24:00:00
#SBATCH --exclusive
#SBATCH --mail-user=zhe.feng@pnnl.gov
#SBATCH --mail-type=END
#SBATCH --output=logs/log_SCREAM-Cess2_global.log

# SUPERSEDED (2026-12-03): job script of the FIRST Cess2 tracking (fixed pixel area), kept as its record; its folders were archived and
# .../SCREAMv1-cess2/mcs now holds the re-run. Current tracking: gen_cess2_tracking_campaign.py
echo "ERROR: superseded job script of the first Cess2 tracking, see gen_cess2_tracking_campaign.py"
exit 1

date

# Calculate total tasks
ntasks=$(( $SLURM_NNODES * $SLURM_NTASKS_PER_NODE ))

echo "Total tasks: $ntasks"
echo "Tasks per node: $SLURM_NTASKS_PER_NODE"

echo "Starting scheduler and workers..."

# Generate a scheduler filename with a random string
random_str=`echo $RANDOM | md5sum | head -c 10`
scheduler_file=$SCRATCH/scheduler_${random_str}.json

rm -f $scheduler_file

module load python
source activate /global/common/software/m1867/python/pyflex-dev

# Set environment variables for timeouts globally
export DASK_DISTRIBUTED__COMM__TIMEOUTS__CONNECT=3600s
export DASK_DISTRIBUTED__COMM__TIMEOUTS__TCP=3600s

# Start Dask Scheduler
dask scheduler \
    --interface hsn0 \
    --scheduler-file $scheduler_file &

dask_pid=$!

# Wait for the scheduler to start
sleep 5
until [ -f $scheduler_file ]
do
    sleep 5
done

echo "Starting workers"

# Start Dask Workers
srun --ntasks=$ntasks --ntasks-per-node=$SLURM_NTASKS_PER_NODE \
     dask worker \
     --scheduler-file $scheduler_file \
     --interface hsn0 \
     --nthreads 1 \
     --memory-limit auto &

# Wait a bit to ensure workers have started
sleep 10

# Run Python
python /global/homes/f/feng045/program/PyFLEXTRKR-dev/runscripts/run_mcs_tbpf_mcsmip.py \
    /global/homes/f/feng045/program/scream/mcs_resolution/tracking/scream_cess2/config_mcs_tbpf_SCREAMv1-Cess2-P0K_healpix_fixedarea.yml \
    $scheduler_file

# Clean up the scheduler
echo "Cleaning up scheduler..."
kill -9 $dask_pid

date
