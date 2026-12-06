#!/bin/bash
# =====================================================================================================================================
# Downstream products of the SCREAM Cess2 P4K MCS tracking (the steps of the mcs_resolution analysis; rain-rate histograms at 0.1 degree only).
# Run on an interactive CPU node after the P4K stats job, e.g.
#     srun --jobid=<interactive job> --overlap -N1 -n1 -c 256 ./run_cess2_p4k_products.sh [step ...]
# Steps (default: all, in this order; every step can be run again):
#   parquet   combined track tables, tropics and global (scripts/combine_filter_mcs_trackstats.py), into <P4K>/stats
#   climo     12-month climatology of the monthly rain maps, 2019-08 .. 2021-02, into <P4K>/stats/monthly
#   cfs       copy of stats/ (row tables, dense netCDF, track numbers, Parquet) and stats/monthly/ to CFS, checked with rsync -c
#   rainhist  0.1 degree rain-rate histograms (rainrate_hist config 3km_TUNE_P4K_0p1deg), run, combine, check, copy to CFS
#   env       MCS environment v1.2 (mcs_environment source 3km_TUNE_P4K; reads the CFS Parquet): extract, check, combine, copy to CFS
#   derived   copies of the histograms, the environment and the monthly environment maps into <P4K>/derived_products (layout of P0K),
#             so that the HPSS archive of the processed data (hpss/slurm_zstash_cess2_p4k.sbatch) holds them
# The monthly environment maps of P4K do not depend on the tracking (made 2026-12-05, CFS <P4K_CFS>/monthly_env).
# =====================================================================================================================================
set -euo pipefail
umask 002
export HDF5_USE_FILE_LOCKING=FALSE OMP_NUM_THREADS=1

# ---- Paths -----------------------------------------------------------------------------------------------------------------------------
P4K=/pscratch/sd/w/wcmca1/SCREAMv1-cess2-P4K/mcs                       # tracking root of the P4K run
P4K_CFS=/global/cfs/cdirs/m1867/zfeng/SCREAM-cess2/P4K                 # CFS copies of the P4K products
CODE=/pscratch/sd/f/feng045/tbpf_code_19a3373                          # PyFLEXTRKR of the tracking (pyflextrkr.rowstats for the row tables)
SCREAM=/global/u1/f/feng045/program/scream                             # scream repository
PY=/global/common/software/m1867/python/pyflex26.3/bin/python
ENV_OUT=/pscratch/sd/f/feng045/mcs_env                                 # production folder of mcs_environment (one folder per source)
HIST_OUT=/pscratch/sd/f/feng045/mcs_rainhist                           # work_root of rainrate_hist
STEPS=${*:-parquet climo cfs rainhist env derived}
MONTHLY_ENV=/pscratch/sd/f/feng045/mcs_env/monthly/3km_TUNE_P4K     # monthly environment maps of P4K

echo "$(hostname) $(date -Is) steps: $STEPS"
# ---- Loop over the steps -----------------------------------------------------------------------------------------------------------------
for step in $STEPS; do
    echo "===== $step $(date -Is)"
    case $step in
    parquet)
        # one Parquet file per region from the row tables of the final tracks
        cd $SCREAM
        for region in tropics global; do
            env PYTHONPATH=$CODE $PY scripts/combine_filter_mcs_trackstats.py --indir $P4K/stats --pattern 'mcs_tracks_final_*.rows' \
                --region $region --outdir $P4K/stats
        done
        ls -la $P4K/stats/*.parquet
        ;;
    climo)
        # climatology of the 19 complete months (2021-03 holds only 5 days), as for P0K
        cd $SCREAM
        $PY scripts/calc_mcs_rainmap_climo_from_monthly.py --indir $P4K/stats/monthly --outdir $P4K/stats/monthly --start-date 2019-08 --end-date 2021-02
        ;;
    cfs)
        # stats/ without its monthly/ subfolder into <P4K_CFS>/stats, monthly/ into <P4K_CFS>/monthly; then a full-checksum dry run (no output = equal)
        mkdir -p $P4K_CFS/stats $P4K_CFS/monthly
        rsync -rt --exclude monthly/ $P4K/stats/ $P4K_CFS/stats/
        rsync -rt $P4K/stats/monthly/ $P4K_CFS/monthly/
        diffs=$(rsync -rcn --itemize-changes --exclude monthly/ $P4K/stats/ $P4K_CFS/stats/; rsync -rcn --itemize-changes $P4K/stats/monthly/ $P4K_CFS/monthly/)
        if [ -n "$diffs" ]; then echo "CFS copy differs:"; echo "$diffs"; exit 1; fi
        echo "CFS copy of stats and monthly checked (rsync -c: no difference)"
        ;;
    rainhist)
        # 0.1 degree histograms of the pixel files, then the CFS copy of the dataset folder
        cd $SCREAM/rainrate_hist
        $PY calc_rainrate_hist.py run --source native --config config/3km_TUNE_P4K_0p1deg.yaml
        $PY calc_rainrate_hist.py combine --source native --config config/3km_TUNE_P4K_0p1deg.yaml
        $PY calc_rainrate_hist.py check --source native --config config/3km_TUNE_P4K_0p1deg.yaml
        mkdir -p $P4K_CFS/mcs_rainhist
        rsync -rt $HIST_OUT/3km_TUNE_P4K_0p1deg $P4K_CFS/mcs_rainhist/
        if [ -n "$(rsync -rcn --itemize-changes $HIST_OUT/3km_TUNE_P4K_0p1deg $P4K_CFS/mcs_rainhist/)" ]; then echo "CFS copy of the histograms differs"; exit 1; fi
        ;;
    env)
        # environment along the tracks: one file per year, the checks of every year, one combined file; then the CFS copy
        cd $SCREAM/mcs_environment
        $PY extract_mcs_env.py --source 3km_TUNE_P4K --years 2019 2021 --nproc 128 --out-dir $ENV_OUT
        for year in 2019 2020 2021; do
            $PY check_mcs_env_output.py $ENV_OUT/3km_TUNE_P4K/mcs_env_3km_TUNE_P4K_$year.parquet --brute-force 20
        done
        $PY combine_mcs_env.py --source 3km_TUNE_P4K --years 2019 2021 --dir $ENV_OUT
        mkdir -p $P4K_CFS/mcs_env
        rsync -rt $ENV_OUT/3km_TUNE_P4K $P4K_CFS/mcs_env/
        if [ -n "$(rsync -rcn --itemize-changes $ENV_OUT/3km_TUNE_P4K $P4K_CFS/mcs_env/)" ]; then echo "CFS copy of the environment differs"; exit 1; fi
        ;;
    derived)
        # one folder per product, named as in the P0K tree; checked with rsync -c
        mkdir -p $P4K/derived_products
        rsync -rt $HIST_OUT/3km_TUNE_P4K_0p1deg/ $P4K/derived_products/mcs_rainhist_3km_TUNE_P4K_0p1deg/
        rsync -rt $ENV_OUT/3km_TUNE_P4K/ $P4K/derived_products/mcs_env_3km_TUNE_P4K/
        rsync -rt $MONTHLY_ENV/ $P4K/derived_products/monthly_env_3km_TUNE_P4K/
        diffs=$(rsync -rcn --itemize-changes $HIST_OUT/3km_TUNE_P4K_0p1deg/ $P4K/derived_products/mcs_rainhist_3km_TUNE_P4K_0p1deg/;
                rsync -rcn --itemize-changes $ENV_OUT/3km_TUNE_P4K/ $P4K/derived_products/mcs_env_3km_TUNE_P4K/;
                rsync -rcn --itemize-changes $MONTHLY_ENV/ $P4K/derived_products/monthly_env_3km_TUNE_P4K/)
        if [ -n "$diffs" ]; then echo "derived_products copy differs:"; echo "$diffs"; exit 1; fi
        ;;
    *)
        echo "unknown step $step"; exit 2
        ;;
    esac
done
echo "done $(date -Is)"
