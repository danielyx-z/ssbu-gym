#!/usr/bin/env bash
# usage (only through the shared queue): arena.sh cpu|duel   One real `ssbu-arena run` with the default games
# (3 stocks, 5 minutes), watched by observe.py, checked by check_result.py.
source /tmp/ssbu_gym_venv/bin/activate
export SSBU_SAVE_BACKUP=/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin
export PYTHONUNBUFFERED=1
G=/home/daniel/Projects/SSBU/ssbu-gym
OUT=/tmp/rules_logs; mkdir -p $OUT
case $1 in
  cpu)  OPP=cpu:7 ;;
  duel) OPP=$G/examples/starter ;;
esac
N=arena_$1
cd /tmp
echo "sha256: $(sha256sum /home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work/ssbu_native)"; date +%T
rm -f $OUT/$N.json $OUT/$N.obs.json
python $G/tools/rules_live/observe.py $OUT/$N.obs.json & OBS=$!
timeout -k 30 1500 ssbu-arena run $G/examples/dk_bc --opponent $OPP --seed 11 --out $OUT/$N.json 2>&1 | tee $OUT/$N.out | cut -c1-300
echo "arena rc=${PIPESTATUS[0]}"
kill -TERM $OBS; wait $OBS
python $G/tools/rules_live/check_result.py $OUT/$N.json $OUT/$N.out $OUT/$N.obs.json
echo "check rc=$?"; date +%T
