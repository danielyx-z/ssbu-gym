#!/usr/bin/env bash
# usage: job_py.sh "<host source files>" <outdir> <script.py args...>   (via job_generic.sh, in the game lock)
# Hot-links the files, runs the script, puts the previous binary back.
source /tmp/ssbu_gym_venv/bin/activate
export SSBU_SAVE_BACKUP=/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin
T=/home/daniel/Projects/SSBU/ssbu-gym/tools/determinism
FILES=$1; OUT=$2; shift 2; mkdir -p $OUT
W=/home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work
cd /tmp
pkill -x ssbu_native; sleep 2
cp -f $W/ssbu_native $OUT/ssbu_native.prev; mkdir -p $OUT/prevsrc
for f in $FILES; do cp -f $W/$(basename $f) $OUT/prevsrc/; done
restore() { cp -f $OUT/ssbu_native.prev $W/ssbu_native; cp -f $OUT/prevsrc/* $W/; echo restored; }
timeout 600 ssbu-gym-host-link $FILES > $OUT/link.out 2>&1 || { echo "LINK FAILED"; tail -20 $OUT/link.out; restore; exit 1; }
sha256sum $W/ssbu_native
timeout 1200 python "$T/$1" "${@:2}" 2>&1 | tee $OUT/run.out | tail -40
pkill -x ssbu_native; sleep 2
restore; sha256sum $W/ssbu_native
