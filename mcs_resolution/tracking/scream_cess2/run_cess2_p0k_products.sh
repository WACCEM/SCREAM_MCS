#!/bin/bash
# =====================================================================================================================================
# Downstream products of the SCREAM Cess2 P0K MCS tracking with conservative remapping (the re-track of 2026-12-04/05, mcs_resolution
# dataset scream3_tune / 3-km TUNE). The products of the HEALPix (Delaunay) tracking of 2026-12-03 are moved, not deleted, into folders
# named archive_20261204_healpix_delaunay beside them.
# Run on an interactive CPU node after the P0K stats job, e.g.
#     srun --jobid=<interactive job> --overlap -N1 -n1 -c 256 ./run_cess2_p0k_products.sh [step ...]
# Steps (default: all, in this order):
#   archive   move the Delaunay copies: SCREAM-decadal/cess2/{stats,monthly} (pscratch and CFS), mcs_rainhist/3km_TUNE and mcs_env/3km_TUNE
#             (pscratch and CFS) into archive_20261204_healpix_delaunay/; stops if a target exists (run it once)
#   parquet   combined track tables, tropics and global (scripts/combine_filter_mcs_trackstats.py), into <P0K>/stats
#   climo     12-month climatology of the monthly rain maps, 2019-08 .. 2021-02, into <P0K>/stats/monthly
#   copies    the Parquet tables to SCREAM-decadal/cess2/stats (pscratch and CFS), the climatology to the pscratch monthly/ and all monthly rain
#             maps with the climatology to the CFS monthly/ (the layout of 2026-12-03); checked with rsync -c
#   coarsen   the pixel files to 1 degree (rainrate_hist/coarsen_1deg.py, config 3km_TUNE), with the output check and a numpy check of 20 files
#   rainhist  rain-rate histograms at 1 degree (3km_TUNE) and at 0.1 degree (3km_TUNE_0p1deg, --source native), checks, CFS copies
#   env       MCS environment v1.2 (mcs_environment source 3km_TUNE; reads the CFS Parquet of the copies step): extract, check, combine, CFS copy
#   stage     copies of <P0K>/stats (without monthly/) and <P0K>/stats/monthly to the staging folder of the shared CFS folder of wcmca1
#             (the swap into E3SM/SCREAMv1/cess2/global/mcs is done by wcmca1 with scripts/cess2_cfs_swap_conserve_wcmca1.sh, run from its copy
#             /pscratch/sd/w/wcmca1/SCREAMv1-cess2/scripts/cess2_cfs_swap_conserve_wcmca1.sh: wcmca1 cannot read feng045's home)
#   derived   copies of the histograms and the environment into <P0K>/derived_products (the layout of the archived tree), for HPSS
# Every step except archive can be run again.
# =====================================================================================================================================
set -euo pipefail
umask 002
export HDF5_USE_FILE_LOCKING=FALSE OMP_NUM_THREADS=1

# ---- Paths -----------------------------------------------------------------------------------------------------------------------------
P0K=/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs                           # tracking root of the conservative P0K run
CODE=/pscratch/sd/f/feng045/tbpf_code_19a3373                          # PyFLEXTRKR of the tracking (pyflextrkr.rowstats for the row tables)
SCREAM=/global/u1/f/feng045/program/scream                             # scream repository
PY=/global/common/software/m1867/python/pyflex26.3/bin/python
PS_CESS2=/pscratch/sd/f/feng045/SCREAM-decadal/cess2                   # pscratch copies of the statistics (stats/, monthly/)
CFS_CESS2=/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/cess2           # CFS copies of the statistics (stats/, monthly/)
HIST_OUT=/pscratch/sd/f/feng045/mcs_rainhist                           # work_root of rainrate_hist
HIST_CFS=/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/mcs_rainhist     # CFS copy of the histograms
ENV_OUT=/pscratch/sd/f/feng045/mcs_env                                 # production folder of mcs_environment (one folder per source)
ENV_CFS=/global/cfs/cdirs/m1867/zfeng/SCREAM-decadal/mcs_env           # CFS copy of the environment
STAGE=/global/cfs/cdirs/m1867/zfeng/E3SM/SCREAMv1/cess2/global/conserve_rerun_20261205_staging   # staging folder for the wcmca1 swap
ARCH=archive_20261204_healpix_delaunay                                 # name of the archive folders of the Delaunay products
STEPS=${*:-archive parquet climo copies coarsen rainhist env stage derived}

# ---- Helpers -----------------------------------------------------------------------------------------------------------------------------
# move a file or folder into an archive folder; stop if the target exists (nothing is overwritten)
archive_move() {
    local src=$1 dst=$2
    if [ ! -e "$src" ]; then echo "nothing to archive: $src"; return 0; fi
    if [ -e "$dst" ]; then echo "STOP: $dst exists"; exit 1; fi
    mkdir -p "$(dirname "$dst")"
    mv "$src" "$dst"
    echo "archived $src -> $dst"
}
# rsync dry run with checksums; stop with the list of differences if there are any
check_copy() {
    local diffs
    diffs=$(rsync -rcn --itemize-changes "$@")
    if [ -n "$diffs" ]; then echo "copy differs ($*):"; echo "$diffs"; exit 1; fi
}

echo "$(hostname) $(date -Is) steps: $STEPS"
# ---- Loop over the steps -----------------------------------------------------------------------------------------------------------------
for step in $STEPS; do
    echo "===== $step $(date -Is)"
    case $step in
    archive)
        # statistics copies: the pscratch Parquet tables are the pre-repair tables (= CFS <ARCH>/stats/before_fix_202612, md5 checked
        # 2026-12-05), the climatology the Delaunay one
        for root in $PS_CESS2 $CFS_CESS2; do
            # Loop over the files of stats/ and monthly/: each into the archive folder of its kind
            for f in "$root"/stats/*.parquet; do
                [ -e "$f" ] || continue
                if [ "$root" = "$PS_CESS2" ]; then archive_move "$f" "$root/$ARCH/stats/before_fix_202612/$(basename "$f")"; else archive_move "$f" "$root/$ARCH/stats/$(basename "$f")"; fi
            done
            for f in "$root"/monthly/*.nc; do
                [ -e "$f" ] || continue
                archive_move "$f" "$root/$ARCH/monthly/$(basename "$f")"
            done
        done
        # histograms (1 degree; the 0.1 degree set of the Delaunay run is the dataset 3km_TUNE_delaunay_0p1deg) and the environment
        archive_move $HIST_OUT/3km_TUNE $HIST_OUT/$ARCH/3km_TUNE
        archive_move $HIST_CFS/3km_TUNE $HIST_CFS/$ARCH/3km_TUNE
        archive_move $ENV_OUT/3km_TUNE $ENV_OUT/$ARCH/3km_TUNE
        archive_move $ENV_CFS/3km_TUNE $ENV_CFS/$ARCH/3km_TUNE
        ;;
    parquet)
        # one Parquet file per region from the row tables of the final tracks
        cd $SCREAM
        for region in tropics global; do
            env PYTHONPATH=$CODE $PY scripts/combine_filter_mcs_trackstats.py --indir $P0K/stats --pattern 'mcs_tracks_final_*.rows' \
                --region $region --outdir $P0K/stats
        done
        ls -la $P0K/stats/*.parquet
        ;;
    climo)
        # climatology of the 19 complete months (2021-03 holds only 5 days)
        cd $SCREAM
        $PY scripts/calc_mcs_rainmap_climo_from_monthly.py --indir $P0K/stats/monthly --outdir $P0K/stats/monthly --start-date 2019-08 --end-date 2021-02
        ;;
    copies)
        # the layout of 2026-12-03: Parquet in stats/; the climatology in the pscratch monthly/, all monthly files in the CFS monthly/
        CLIMO=$P0K/stats/monthly/mcs_rainmap_monthly_climo_201908_202102.nc
        mkdir -p $PS_CESS2/stats $PS_CESS2/monthly $CFS_CESS2/stats $CFS_CESS2/monthly
        for dst in $PS_CESS2/stats $CFS_CESS2/stats; do
            rsync -t $P0K/stats/*.parquet $dst/
            check_copy $P0K/stats/*.parquet $dst/
        done
        rsync -t $CLIMO $PS_CESS2/monthly/
        check_copy $CLIMO $PS_CESS2/monthly/
        rsync -t $P0K/stats/monthly/*.nc $CFS_CESS2/monthly/
        check_copy $P0K/stats/monthly/*.nc $CFS_CESS2/monthly/
        echo "copies checked (rsync -c: no difference)"
        ;;
    coarsen)
        # 1 degree files of every pixel file, into <P0K>/mcstracking_1deg
        cd $SCREAM/rainrate_hist
        $PY coarsen_1deg.py run --config config/3km_TUNE.yaml --workers 128
        $PY coarsen_1deg.py check-outputs --config config/3km_TUNE.yaml
        $PY coarsen_1deg.py verify --config config/3km_TUNE.yaml --n 20
        ;;
    rainhist)
        # histograms of the 1 degree files and of the 0.1 degree pixel files, then the CFS copies of the two dataset folders
        cd $SCREAM/rainrate_hist
        $PY calc_rainrate_hist.py run --config config/3km_TUNE.yaml
        $PY calc_rainrate_hist.py combine --config config/3km_TUNE.yaml
        $PY calc_rainrate_hist.py check --config config/3km_TUNE.yaml
        $PY calc_rainrate_hist.py run --source native --config config/3km_TUNE_0p1deg.yaml
        $PY calc_rainrate_hist.py combine --source native --config config/3km_TUNE_0p1deg.yaml
        $PY calc_rainrate_hist.py check --source native --config config/3km_TUNE_0p1deg.yaml
        for d in 3km_TUNE 3km_TUNE_0p1deg; do
            rsync -rt $HIST_OUT/$d $HIST_CFS/
            check_copy $HIST_OUT/$d $HIST_CFS/
        done
        ;;
    env)
        # environment along the tracks: one file per year, the checks of every year, one combined file; then the CFS copy
        cd $SCREAM/mcs_environment
        $PY extract_mcs_env.py --source 3km_TUNE --years 2019 2021 --nproc 128 --out-dir $ENV_OUT
        for year in 2019 2020 2021; do
            $PY check_mcs_env_output.py $ENV_OUT/3km_TUNE/mcs_env_3km_TUNE_$year.parquet --brute-force 20
        done
        $PY combine_mcs_env.py --source 3km_TUNE --years 2019 2021 --dir $ENV_OUT
        rsync -rt $ENV_OUT/3km_TUNE $ENV_CFS/
        check_copy $ENV_OUT/3km_TUNE $ENV_CFS/
        ;;
    stage)
        # the files that wcmca1 moves into the shared folder (stats/ without monthly/, and monthly/)
        mkdir -p $STAGE/stats $STAGE/monthly
        rsync -rt --exclude monthly/ $P0K/stats/ $STAGE/stats/
        rsync -rt $P0K/stats/monthly/ $STAGE/monthly/
        check_copy --exclude monthly/ $P0K/stats/ $STAGE/stats/
        check_copy $P0K/stats/monthly/ $STAGE/monthly/
        echo "staging copy checked: $STAGE"
        ;;
    derived)
        # one folder per product, named as in the archived tree; checked with rsync -c
        mkdir -p $P0K/derived_products
        rsync -rt $HIST_OUT/3km_TUNE/ $P0K/derived_products/mcs_rainhist_3km_TUNE/
        rsync -rt $HIST_OUT/3km_TUNE_0p1deg/ $P0K/derived_products/mcs_rainhist_3km_TUNE_0p1deg/
        rsync -rt $ENV_OUT/3km_TUNE/ $P0K/derived_products/mcs_env_3km_TUNE/
        check_copy $HIST_OUT/3km_TUNE/ $P0K/derived_products/mcs_rainhist_3km_TUNE/
        check_copy $HIST_OUT/3km_TUNE_0p1deg/ $P0K/derived_products/mcs_rainhist_3km_TUNE_0p1deg/
        check_copy $ENV_OUT/3km_TUNE/ $P0K/derived_products/mcs_env_3km_TUNE/
        ;;
    *)
        echo "unknown step $step"; exit 2
        ;;
    esac
done
echo "done $(date -Is)"
