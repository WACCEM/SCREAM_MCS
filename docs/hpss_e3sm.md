# Archiving the E3SM MCS-tracking output on HPSS (htar) and getting it back

`tracking_e3sm/hpss_e3sm_backup.py` writes every top-level directory of `<root>/<model>_remap_0.1deg` to NERSC HPSS as ONE tar archive;
`tracking_e3sm/hpss_e3sm_restore.py` brings back whole archives or any sub-folder of them. Both run `htar`, which works on login nodes and in the
**xfer QOS** (free of charge, up to 48 h, runs on a login-type node), not on compute nodes: `tracking_e3sm/slurm_hpss_e3sm_backup.sbatch` and
`slurm_hpss_e3sm_restore.sbatch` are the job scripts, `tracking_e3sm/hpss_e3sm_lib.py` the library, `tests/test_hpss_e3sm.py` the tests.
The scripts are modeled on `airscape/MRMS_Processing/scripts/hpss_backup.py` / `hpss_restore.py` (same plan / `--run` / verify / CSV pattern, same limits).

## Layout

```text
/home/f/feng045/E3SM_polun/ne120_remap_0.1deg/<dir>.tar            (+ <dir>.tar.idx written by htar, + <dir>.tar.links.tsv written by the script)
/home/f/feng045/E3SM_polun/ne30_remap_0.1deg/<dir>.tar
```

`E3SM_polun` also holds four older archives (`E3SM_CTL.tar`, `maps.tar`, `OBS_180W-179E.tar`, `stats.tar`, 26 Oct 2026): the scripts do not touch them.

| directory | what it is | ne120 (GB) | ne30 (GB) |
|---|---|---|---|
| `mcs_tbpf` | the 10 mm/h production: cloudid and track files, pixel files, statistics, trackpcp (ne120 2009-2011, ne30 2009-2020) | 634.7 | 958.7 |
| `mcs_tbpf_hr2p0` | the 2.0 mm/h production (matchpf to trackpcp); links into `mcs_tbpf` | 336.4 | 522.9 |
| `mcs_tbpf_sens` | the one-year `heavy_rainrate_thresh` sensitivity runs; links into `mcs_tbpf` | 655.2 | 213.0 |
| `olr_pcp` | the regridded OLR / precipitation input | 149.5 | 201.9 |

(plan of 2026-11-18: 8 archives, 3.67 TB, 26,000 to 318,000 members each, none refused). Every archive is inside the 100 GB - 2 TB range NERSC recommends.
`animations_2panel_tbpf` and `quicklooks_2panel_tbpf` are not backed up unless named with `--dirs`.
The members are the paths relative to the model folder (`mcs_tbpf/2010/mcstracking/.../mcstrack_*.nc`), so extracting into a folder recreates the tree.

**State on 2026-11-26: ne120 `mcs_tbpf_sens` is on HPSS except 548 files** (6.7 GB, `heavyrain_10p0/2010/mcstracking/.../mcstrack_20100123_190000.nc`
to `..._20100215_140000.nc`; the other seven folder archives of the first plan are verified). See the next section.

## The 1 degree pixel files (`mcs_tbpf_hr2p0_mcstracking_1deg.tar`)

The 1 degree files (`mcs_tbpf_hr2p0/<year>/mcstracking_1deg/<period>/mcstrack_*.nc`, made by `rainrate_hist/`) were written after `mcs_tbpf_hr2p0` had
been archived, and htar cannot append, so each model has one more archive, **`mcs_tbpf_hr2p0_mcstracking_1deg.tar`**, with all years
(ne120 26,281 files, 9.0 GB; ne30 105,131 files, 31.4 GB; below the 100 GB NERSC recommends per bundle, written all the same).
`tracking_e3sm/hpss_e3sm_backup_1deg.py` writes it with the same checks as the other archives (`write_archive`: CRCs, read-back, CSV);
`slurm_hpss_e3sm_backup_1deg.sbatch` is its job script.

```bash
python tracking_e3sm/hpss_e3sm_backup_1deg.py                                                    # the plan (nothing is written)
for M in ne120 ne30; do sbatch --export=ALL,MODELS=$M tracking_e3sm/slurm_hpss_e3sm_backup_1deg.sbatch; done
python tracking_e3sm/hpss_e3sm_restore.py --models ne120 --dirs mcs_tbpf_hr2p0_mcstracking_1deg --dest $SCRATCH/restore
# one year only
python tracking_e3sm/hpss_e3sm_restore.py --models ne120 --dirs mcs_tbpf_hr2p0_mcstracking_1deg --path mcs_tbpf_hr2p0/2010 --dest $SCRATCH/restore
```

The members of this archive lie below `mcs_tbpf_hr2p0/`, not below a folder with the archive's name, so the restore script judges it by the folders
that hold the files (`<year>/mcstracking_1deg/<period>`): it extracts them also when other parts of `mcs_tbpf_hr2p0` are in `--dest` already.
**Order matters the other way round:** if the 1 degree archive was restored first, a later restore of all of `mcs_tbpf_hr2p0` finds that folder in
`--dest` and leaves it alone: restore both in one command, or `mcs_tbpf_hr2p0` first, or add `--overwrite`.

The 1 degree files of the SCREAM runs and of IMERG are in zstash archives: `rainrate_hist/README.md`.

## Splitting a directory that htar cannot write (ne120 `mcs_tbpf_sens`)

htar could not write `ne120/mcs_tbpf_sens` (655 GB, 52,790 files) as one archive: twice it sent all the data and crashed before the index
(`munmap_chunk(): invalid pointer`, exit -6). Smaller archives also stopped with `I/O error 14 on local file` (exit 70) on files that read without error
(all 8,798 files of `heavyrain_10p0` were read in full on a compute node; htar archived the first failing file alone, and a local `htar -E` of that
folder's whole list got past it). `htar -T 1` (one reader thread) failed on the same file, so the cause is not known; changing which files go into
an archive changes where, and whether, it fails.

Three options of the backup script deal with it:

| option | effect |
|---|---|
| `--dirs mcs_tbpf_sens/heavyrain_1p0` | a sub-directory gets its own archive, `mcs_tbpf_sens__heavyrain_1p0.tar` (`__` stands for `/`) |
| `--split N` | the files of each directory go into `N` archives `<name>__partKofN.tar` of consecutive files |
| `--only-chunks K ...` | with `--split N`, only these chunks: chunk `K` of `M` = chunks `(K-1)N/M+1 .. KN/M` of `N`, so a failed chunk can be written again in smaller pieces |

(`--htar-threads N` passes `-T N` to htar; it did not help here.) The restore script knows these names: `--dirs mcs_tbpf_sens` selects every part,
`--path` works as for a single archive, and the files of chunks are checked one by one, so restoring one chunk never makes another look restored.

What HPSS holds in `ne120_remap_0.1deg` (checked 2026-11-26 against the indexes: 52,242 of 52,790 files, none twice):

* `mcs_tbpf_sens__baseline_2010.tar`, `mcs_tbpf_sens__heavyrain_{1p0,1p5,2p0,3p0,5p0}.tar`;
* of `heavyrain_10p0`: `..__2010__stats.tar`, `..__2010__profile.tar`, `..__logs.tar`, `..__2010__mcstracking__part{2,4}of4.tar` and
  `..__part{1,3,4,9,10,11,12}of16.tar`. **Missing: chunk 2 of 16** (the 548 files above);
* three single files copied with `hsi put` (no htar): `mcs_tbpf_sens__submissions.jsonl`, `mcs_tbpf_sens__heavyrain_10p0__config_ne120_2010_hr10p0.yml`
  and `..__slurm_ne120_hr10p0.sh`;
* one link is in no manifest (it lies between the split sub-directories): `mcs_tbpf_sens/heavyrain_10p0/2010/tracking` ->
  `<root>/ne120_remap_0.1deg/mcs_tbpf/2010/tracking` (like the `tracking` link of the other runs);
* `*.incomplete_<date>*` are the pieces of the failed runs (no `.idx`, not usable; the scripts ignore them; none was deleted).

## The symbolic links (read this before restoring)

htar limits a link name to 99 characters, and the trees hold tens of thousands of absolute links whose targets are 110 to 116 characters long
(`mcs_tbpf/<year>/tracking/campaign_*/cloudid_*.nc`, `mcs_tbpf_hr2p0/<year>/stats/mcs_tracks_*.rows`, `.../tracking`). So:

* **htar archives the real files only.** The scan never follows a link, so a derived tree does not duplicate the files it links to.
* Every symbolic link and every empty directory goes into the **manifest** `<dir>.tar.links.tsv` (a header with the model folder the paths come from,
  `L<TAB>link<TAB>target`, `D<TAB>empty dir`), which the backup script copies to HPSS next to the tar (`hsi put`).
* The restore script reads the manifest back and recreates the links and empty directories (only those under the requested paths). `--relink` rewrites an
  absolute target that points into the original data root to point into `--dest`, so that a tree restored together with the tree it links to works.
* **`mcs_tbpf_hr2p0` and `mcs_tbpf_sens` are complete only together with `mcs_tbpf`** (their `tracking` folders and identifymcs row tables are links into it):
  restore both and use `--relink`.

## Back up

| | without `--run`: the **plan** (a dry run) | with `--run`: what the xfer job does |
|---|---|---|
| does | scans the directories and prints one line per archive: name, files, links, GB, notes | writes each archive with htar, reads it back to check its CRCs, copies the manifest, records the result |
| writes | **nothing**: no list file, no log, no CSV, nothing in HPSS | list files, htar logs, a CSV report in `<root>/_hpss_logs` and the archives |
| runs on | a login or compute node (it only lists and `stat`s files, about 1 min) | the **xfer QOS** only |

```bash
cd /global/u1/f/feng045/program/scream
python tracking_e3sm/hpss_e3sm_backup.py                                   # the plan of both models (nothing is written)
mkdir -p /pscratch/sd/f/feng045/E3SM_polun/_hpss_logs/slurm                # the Slurm log folder must exist before sbatch
for M in ne120 ne30; do sbatch --export=ALL,MODELS=$M,WORKERS=4 tracking_e3sm/slurm_hpss_e3sm_backup.sbatch; done     # one xfer job per model
tail -f /pscratch/sd/f/feng045/E3SM_polun/_hpss_logs/slurm/e3sm_hpss_backup_<jobid>.out     # the plan, then one line per finished archive
python tracking_e3sm/hpss_e3sm_restore.py --list                           # what HPSS holds now
```

**Reading the plan.** Columns: archive (below the HPSS folder), real files, links, GB, notes.

| note | meaning | what happens |
|---|---|---|
| `ok` | nothing to report | the archive is written |
| `SKIP: ...` | no files, or the newest file is younger than `--min-age-min` (default 30): the directory is probably still being written | left for later, run again when the files are final |
| `... below the recommended 100 GB`, `... above htar's soft limit` | warnings | written anyway |
| anything else (a `.tmp` / `.part` file, a path longer than 154 + 99 characters, a file above 64 GB, a bundle above 2 TB, a socket or fifo) | **refusal** | that archive is not written, exit status 1; the others are |

Options: `--models`, `--dirs NAME ...` (default: all directories but the two excluded ones; naming one includes it), `--hpss-dir` (must exist), `--workers` (archives at the
same time, default 3, HPSS allows 15 sessions), `--verify-existing` (read archives that are in HPSS already back and check their CRCs), `--no-crc`, `--min-age-min`, `--work-dir`.
The job script reads `MODELS`, `DIRS`, `WORKERS`, `EXTRA`, `ROOT`, `HPSS_DIR` from the environment (the header of `slurm_hpss_e3sm_backup.sbatch` has the recipes).

What `--run` does for each archive: checks the limits (a violation refuses it), writes the list of files, runs `htar -c -V -Hcrc -M n -L list` in the model folder, verifies with
`htar -K -Hverify=crc` (reads the archive back), confirms that the tar and its `.idx` are in HPSS and puts the manifest. Status per archive: `verified` (written and read back),
`written` (`--no-crc`), `exists` (already in HPSS with its index: skipped; a missing manifest is added), `skipped`, `refused`, `incomplete` (a tar without its `.idx`, the sign of an
interrupted htar: reported, never touched; check it, `hsi rm` it if it is garbage, run again), `failed` (see the log named in the message).
**Restart:** submit the same job again after a time-out or a failure. **htar cannot append:** archive a directory when its files are final (a later change is a new archive).
Nothing is ever deleted on scratch or in HPSS by these scripts.

## Restore

```bash
python tracking_e3sm/hpss_e3sm_restore.py --list
# the plan and the htar command of one sub-folder, nothing extracted
python tracking_e3sm/hpss_e3sm_restore.py --models ne120 --dirs mcs_tbpf_hr2p0 --path mcs_tbpf_hr2p0/2010/stats --dest $SCRATCH/restore --dry-run
# do it (small: on a login node; larger: in the xfer QOS)
python tracking_e3sm/hpss_e3sm_restore.py --models ne120 --dirs mcs_tbpf_hr2p0 --path mcs_tbpf_hr2p0/2010/stats --dest $SCRATCH/restore
PATHS="mcs_tbpf_hr2p0/2010/stats" DIRS="mcs_tbpf_hr2p0" sbatch --export=ALL,MODELS=ne120,DEST=$SCRATCH/restore tracking_e3sm/slurm_hpss_e3sm_restore.sbatch
# a whole tree with its links, together with the tree it links to
DIRS="mcs_tbpf mcs_tbpf_hr2p0" EXTRA="--relink" sbatch --export=ALL,MODELS=ne30,DEST=$SCRATCH/restore tracking_e3sm/slurm_hpss_e3sm_restore.sbatch
```

* `--dest` plays the role of the data root: the files come back as `<dest>/<model>_remap_0.1deg/<dir>/...`. Restoring into the original data root is refused.
* `--path` names folders or files of the archive (relative to the model folder). The member list is read from the index (no tape), and only those folders are named to `htar -x -p`.
  A path that is a link or that has no member below it is an error.
* A path that already exists in `--dest` is left alone (`--overwrite` extracts it again and replaces links that point elsewhere). After each archive the number of files per requested
  path is compared with the member list; a shortfall is a failure.
* `-Hcrc` is used while extracting (`--no-crc` to skip); `--nostage` is htar's `-Hnostage` for a few small members of an archive of 100 GB or more.
* The CSV of the run (`restore_<time>.csv`) and htar's logs are in `<dest>/_hpss_logs` (`--work-dir`).

## Checked

* `tests/test_hpss_e3sm.py` (20 tests, `python -m pytest tests/test_hpss_e3sm.py`): limits, links and manifest, skipping, interrupted / failed / refused archives, partial restores, relink, counts,
  dry runs, with `htar` / `hsi` replaced by small programs that keep a tape in a temporary folder.
* **Against real HPSS (2026-11-18, folder `/home/f/feng045/E3SM_polun/_smoke`, removed afterwards; login node):** `quicklooks_2panel_tbpf` (25 files, 45 MB) and a synthetic directory
  with a link whose target has 144 characters, a relative link, a link to a directory and an empty folder were written, **verified against their CRCs**, indexed and listed in 2-3 s each;
  restored they are identical: `diff -r` and `cmp` byte for byte, permissions and modification times equal, the same link targets, the empty folder back; a sub-path restore named only that
  folder to htar; `--relink` rewrote the 144-character target into the destination and the link resolves; a restore into the original data root and a path that is not in the archive are refused.
