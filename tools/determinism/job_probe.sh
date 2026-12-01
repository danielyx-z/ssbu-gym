#!/usr/bin/env bash
# usage: job_probe.sh <debug_mode.c> <outdir> <spec>...    (run via job_generic.sh, inside the game lock)
# Hot-links the source, runs probe_reset.py per spec "<mode>:<mask>:<trials>", then puts the previous binary back.
source /tmp/ssbu_gym_venv/bin/activate
export SSBU_SAVE_BACKUP=/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin
T=/home/daniel/Projects/SSBU/ssbu-gym/tools/determinism
SRC=$1; OUT=$2; shift 2; mkdir -p $OUT
W=/home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work
cd /tmp
pkill -x ssbu_native; sleep 2
cp -f $W/ssbu_native $OUT/ssbu_native.prev; cp -f $W/debug_mode.c $OUT/debug_mode.c.prev
timeout 600 ssbu-gym-host-link $SRC > $OUT/link.out 2>&1 || { echo "LINK FAILED"; tail -20 $OUT/link.out; exit 1; }
for spec in "$@"; do
  IFS=: read mode mask n <<< "$spec"
  tag=${mode}_m${mask}
  SSBU_RL_TRACE=1 timeout 900 python $T/probe_reset.py --mode $mode --trials $n --env SSBU_RL_DETERMINISTIC_RESET=$mask --env SSBU_RL_TRACE=1 --tag $tag --out $OUT > $OUT/$tag.out 2>&1
  echo "$tag rc=$?"; pkill -x ssbu_native; sleep 2
  tail -3 $OUT/$tag.out
done
cp -f $OUT/ssbu_native.prev $W/ssbu_native; cp -f $OUT/debug_mode.c.prev $W/debug_mode.c; sha256sum $W/ssbu_native
