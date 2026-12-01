#!/usr/bin/env bash
# Run ONLY through the shared queue.  LAUNCHES launches of the vs-CPU game (default 3), each with 3 games
# (self-destruct, self-destruct, self-destruct): launch verification, stocks vs CPU 7, reset after a death.
source /tmp/ssbu_gym_venv/bin/activate
export SSBU_SAVE_BACKUP=/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin
export PYTHONUNBUFFERED=1
T=/home/daniel/Projects/SSBU/ssbu-gym/tools/rules_live
OUT=${OUT:-/tmp/rules_logs}; PLAN=${PLAN:-sd,sd,sd}; mkdir -p $OUT
cd /tmp
echo "sha256: $(sha256sum /home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work/ssbu_native)"
for k in $(seq 1 ${LAUNCHES:-3}); do
  timeout -k 30 700 python $T/verify_stocks.py --mode solo --tag solo$k --plan $PLAN --out $OUT > $OUT/solo$k.out 2>&1
  echo "solo$k rc=$?"
  grep -v "^  \[" $OUT/solo$k.out | cut -c1-330
  grep SLOW $OUT/solo$k.out | cut -c1-900
done
