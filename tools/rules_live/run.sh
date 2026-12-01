#!/usr/bin/env bash
# Live check of the 3-stock / 5-minute rules (tools/rules_live/verify_stocks.py).  Run ONLY through the shared
# queue (/tmp/awac_test/job_generic.sh rules_stocks ...), which holds the game lock, restores the save and logs.
# A: the shipped match strings (the game's wide rule; 3 stocks / 5 minutes enforced in Python):
#    duel (5 games) and solo vs CPU 7 (5 games).
# B: only if the A duel fails: the same Python-counted rules with the game's own rule out of the way
#    (stock=255,time=999, the old development setting), to tell the game's interference from our counting.
source /tmp/ssbu_gym_venv/bin/activate
export SSBU_SAVE_BACKUP=/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin
export PYTHONUNBUFFERED=1
T=/home/daniel/Projects/SSBU/ssbu-gym/tools/rules_live
OUT=/tmp/rules_logs; mkdir -p $OUT
cd /tmp
echo "binary: $(ls -la --time-style=+%F_%T /home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work/ssbu_native | cut -c30-)"
echo "sha256: $(sha256sum /home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work/ssbu_native)"
echo "ssbu-gym: $(git -C /home/daniel/Projects/SSBU/ssbu-gym rev-parse --short HEAD) (+ working tree)"
python -c "from ssbu_gym import launch; print('DUEL_MATCH', launch.DUEL_MATCH); print('SOLO_MATCH', launch.SOLO_MATCH)"

timeout -k 30 1800 python $T/verify_stocks.py --mode duel --tag A_duel --plan sd,idle_sd,sd,full,full --out $OUT > $OUT/A_duel.out 2>&1
RA=$?; echo "A_duel rc=$RA"
timeout -k 30 1800 python $T/verify_stocks.py --mode solo --tag A_solo --plan sd,full,sd,sd,sd --out $OUT > $OUT/A_solo.out 2>&1
echo "A_solo rc=$?"
if [ "$RA" != "0" ]; then
  timeout -k 30 1500 python $T/verify_stocks.py --mode duel --tag B_duel --plan sd,idle_sd,sd,full \
    --match "p1=donkey,p1=human,p2=donkey,p2=human,stage=end,players=2,stock=255,time=999,items=off,hazards=off" \
    --out $OUT > $OUT/B_duel.out 2>&1
  echo "B_duel rc=$?"
fi
for f in A_duel A_solo B_duel; do
  [ -f $OUT/$f.out ] || continue
  echo "================ $f"
  grep -v "^  \[" $OUT/$f.out | tail -60 | cut -c1-330
done
