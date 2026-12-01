#!/usr/bin/env bash
# Baseline determinism measurement on the current binary (no rebuild). Run via job_generic.sh (inside the game lock).
source /tmp/ssbu_gym_venv/bin/activate
export SSBU_SAVE_BACKUP=/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin
T=/home/daniel/Projects/SSBU/ssbu-gym/tools/determinism
OUT=/tmp/det_logs/baseline; mkdir -p $OUT
cd /tmp
ls -la /home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work/ssbu_native
timeout 1100 python $T/measure.py --mode solo --resets 15 --resets-second 4 --seed 5 --seed2 9 --out $OUT > $OUT/solo.out 2>&1; echo "solo rc=$?"
pkill -x ssbu_native; sleep 2
timeout 1100 python $T/measure.py --mode duel --resets 15 --resets-second 4 --seed 5 --seed2 9 --out $OUT > $OUT/duel.out 2>&1; echo "duel rc=$?"
pkill -x ssbu_native
tail -80 $OUT/solo.out; tail -80 $OUT/duel.out
