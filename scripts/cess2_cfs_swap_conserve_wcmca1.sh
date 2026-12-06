#!/bin/bash
# cess2_cfs_swap_conserve_wcmca1.sh: put the SCREAM Cess2 (3-km TUNE, P0K) MCS tracking re-run with conservative remapping of the raw output into
# the shared CFS folder, and archive the tracking from the HEALPix store (Delaunay + nearest, 2026-12-03) there (run it as wcmca1).
#
# Why this file exists: .../cess2/global/mcs and its stats/ and monthly/ are owned by wcmca1, so feng045 can not create, move or delete anything in
# them. feng045 copied the re-run outputs (2026-12-04/05, pinned code tbpf_code_19a3373, template
# scream/mcs_resolution/tracking/scream_cess2/config_mcs_tbpf_SCREAMv1-Cess2-P0K_conserve_template.yml) to the staging folder
#   /global/cfs/cdirs/m1867/zfeng/E3SM/SCREAMv1/cess2/global/conserve_rerun_20261205_staging/{stats,monthly}/
# (step stage of mcs_resolution/tracking/scream_cess2/run_cess2_p0k_products.sh, checked with rsync -c). The script works in four steps:
#   1. checks: user is wcmca1; every staged file exists in the pscratch re-run with the same size; the archive folder does not exist yet;
#   2. creates mcs/archive_20261204_healpix_delaunay/ and MOVES the current stats/ and monthly/ into it, with a README.md;
#   3. MOVES the staged stats/ and monthly/ into mcs/ (a rename inside the same file system: instant, no second copy);
#   4. removes the (now empty) staging folder and lists the result.
# Not touched: mcs/archive_20261202_fixed_area/ and mcs/tracking/.
#
# wcmca1 cannot read feng045's home, so the script is run from its copy in wcmca1's pscratch tree (this file in the scream repo is the source):
#   /pscratch/sd/w/wcmca1/SCREAMv1-cess2/scripts/cess2_cfs_swap_conserve_wcmca1.sh
# Usage (as wcmca1):
#   bash /pscratch/sd/w/wcmca1/SCREAMv1-cess2/scripts/cess2_cfs_swap_conserve_wcmca1.sh --dry-run   # prints every step, changes nothing (run this first)
#   bash /pscratch/sd/w/wcmca1/SCREAMv1-cess2/scripts/cess2_cfs_swap_conserve_wcmca1.sh             # does the swap and writes a log into the archive folder
# The script stops at the first problem (set -e); nothing is deleted, only moved, so a stop in the middle can be undone with the mv commands
# of the log (the README.md of the archive tells how to restore the HEALPix tracking).
set -euo pipefail

DRY=0
if [ "${1:-}" = "--dry-run" ]; then DRY=1; elif [ -n "${1:-}" ]; then echo "usage: $0 [--dry-run]"; exit 2; fi

# ----- Paths -----
BASE=/global/cfs/cdirs/m1867/zfeng/E3SM/SCREAMv1/cess2/global
MCS=$BASE/mcs                                          # shared folder (owned by wcmca1)
STAGE=$BASE/conserve_rerun_20261205_staging            # staging folder made by feng045: stats/ and monthly/
ARCH=$MCS/archive_20261204_healpix_delaunay            # archive of the tracking from the HEALPix store (new)
SRC=/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs           # the re-run on pscratch (the originals of the staged files)
PARTS=(stats monthly)                                  # the folders that are swapped

# ----- Helper: run a command, or only print it in a dry run -----
run() {
  if [ $DRY -eq 1 ]; then echo "DRY RUN: $*"; else echo "+ $*"; "$@"; fi
}

# ----- Step 1: checks -----
echo "=== Step 1: checks ($(date '+%F %T')) ==="
if [ "$(id -un)" != "wcmca1" ]; then echo "ERROR: run this as wcmca1 (you are $(id -un))"; exit 1; fi
[ -w "$MCS" ] || { echo "ERROR: $MCS is not writable for $(id -un)"; exit 1; }
[ ! -e "$ARCH" ] || { echo "ERROR: $ARCH exists already (already swapped?)"; exit 1; }
for p in "${PARTS[@]}"; do
  [ -d "$MCS/$p" ] || { echo "ERROR: $MCS/$p not found"; exit 1; }
  [ -d "$STAGE/$p" ] || { echo "ERROR: staging folder $STAGE/$p not found"; exit 1; }
done
# Every staged file must have the size of its pscratch original (a partial copy would show here). stats/ is a copy of the re-run's stats/
# (with the tidy Parquet tables), monthly/ a copy of the re-run's stats/monthly/ (with the climatology, copied there on 2026-12-03: the first
# version of this script looked for it in feng045's own pscratch folder, which wcmca1 cannot read). All originals are in the wcmca1 tree
# (group m1867), so wcmca1 can read every one of them
nfiles=0
# Loop over the staged files: find the original of each and compare the sizes
while IFS= read -r -d '' f; do
  rel=${f#"$STAGE"/}
  name=${rel#*/}
  part=${rel%%/*}
  if [ "$part" = "monthly" ]; then orig=$SRC/stats/monthly/$name; else orig=$SRC/stats/$name; fi
  [ -r "$orig" ] || { echo "ERROR: no readable pscratch original of $rel (looked for $orig)"; exit 1; }
  a=$(stat -c %s "$f"); b=$(stat -c %s "$orig")
  [ "$a" = "$b" ] || { echo "ERROR: $rel has $a bytes, its original $orig $b"; exit 1; }
  nfiles=$((nfiles + 1))
done < <(find "$STAGE" -type f -print0)
[ $nfiles -gt 0 ] || { echo "ERROR: the staging folder has no files"; exit 1; }
echo "OK: $nfiles staged files with the sizes of their pscratch originals; the archive folder does not exist yet"

# From here on write a log into the archive folder (a dry run only prints)
if [ $DRY -eq 0 ]; then
  mkdir "$ARCH"
  exec > >(tee -a "$ARCH/swap_20261205.log") 2>&1
  echo "log of $(basename "$0"), user $(id -un), $(date '+%F %T')"
fi

# ----- Step 2: archive the HEALPix tracking's stats/ and monthly/ -----
echo "=== Step 2: archive the HEALPix (Delaunay) tracking into $ARCH ==="
for p in "${PARTS[@]}"; do run mv "$MCS/$p" "$ARCH/$p"; done
if [ $DRY -eq 0 ]; then
cat > "$ARCH/README.md" <<'EOF'
# Archive of the SCREAM Cess2 (3-km TUNE) MCS tracking from the HEALPix store (Delaunay + nearest; archived 2026-12)

`stats/` and `monthly/` were the PyFLEXTRKR MCS tracking outputs of the SCREAM Cess2 run (2019-08-03 .. 2021-03-06) in `../` from 2026-12-03 until
2026-12. That tracking (`area_method: latlon`, pinned code `tbpf_code_a73fd65`, template `config_mcs_tbpf_SCREAMv1-Cess2-P0K_healpix_template.yml`)
read the HEALPix zoom-9 store, which had been made from the ne1024pg2 output by Delaunay interpolation; the 0.1 degree grid took the nearest HEALPix cell.
The Cess2 +4 K run (P4K) was tracked from the raw output with conservative remapping. In a test month the method changed the rain intensity, the PF area
and the speed by 6-17 %, so P0K was tracked again the same way as P4K.

Replaced in `../` by the re-run from the raw `1hi.INSTANT` output with conservative remapping to 0.1 degree (the remap step of PyFLEXTRKR; 2026-12-04/05,
feng045, pinned code `tbpf_code_19a3373`, template `config_mcs_tbpf_SCREAMv1-Cess2-P0K_conserve_template.yml`). Both runs have the speed and periodic-boundary
fixes of PyFLEXTRKR perf-workflow 7ff4d53 / 53152db (the statistics archived here were repaired with them on 2026-12-05; the tables from before the
repair are in `SCREAM-decadal/cess2/archive_20261204_healpix_delaunay/stats/before_fix_202612/`).

| archived | what |
| --- | --- |
| `stats/` | track statistics of the HEALPix tracking: row tables `mcs_tracks*_<dates>.rows/`, dense `mcs_tracks_final_<dates>.nc`, `trackstats*`, `tracknumbers*`, the Parquet tables |
| `monthly/` | monthly MCS rain maps `mcs_rainmap_YYYYMM.nc` and their climatology |

The pixel files and the repaired statistics of the HEALPix tracking are in `/pscratch/sd/w/wcmca1/SCREAMv1-cess2/mcs_archive_20261204_healpix_delaunay/`
(pscratch: purged when inactive) and in HPSS (`/home/f/feng045/SCREAMv1-cess2_mcs_latlon`).

**To restore the HEALPix tracking** (as wcmca1): `cd ..; mkdir superseded_conserve; mv stats monthly superseded_conserve/; mv archive_20261204_healpix_delaunay/stats archive_20261204_healpix_delaunay/monthly .`
EOF
echo "wrote $ARCH/README.md"
else
  echo "DRY RUN: would write $ARCH/README.md (what, when, why, how to restore)"
fi

# ----- Step 3: move the staged folders into mcs/ -----
echo "=== Step 3: move the conservative re-run into $MCS ==="
for p in "${PARTS[@]}"; do run mv "$STAGE/$p" "$MCS/$p"; done

# ----- Step 4: remove the empty staging folder, list the result -----
echo "=== Step 4: clean up and list ==="
if [ $DRY -eq 0 ]; then
  rmdir "$STAGE" && echo "staging folder removed" || echo "NOTE: the staging folder is not empty, left in place: $STAGE"
  ls -la "$MCS" "$MCS/stats" "$ARCH"
  echo "DONE $(date '+%F %T')"
else
  echo "DRY RUN: would remove the empty staging folder and list $MCS, $MCS/stats and $ARCH"
  echo "DRY RUN finished: nothing was changed"
fi
