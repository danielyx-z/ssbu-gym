#!/usr/bin/env bash
# Does the game's own (wide) stock count run out over many games on one launch?  Run ONLY through the shared queue.
# One game launch, 40 duel games in a row in which player 1 loses all 3 stocks every time (120 deaths for player 1),
# with the shipped match string.  verify_stocks.py prints the raw stock field at each death and per game.
source /tmp/ssbu_gym_venv/bin/activate
export SSBU_SAVE_BACKUP=/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin
export PYTHONUNBUFFERED=1
T=/home/daniel/Projects/SSBU/ssbu-gym/tools/rules_live
OUT=${OUT:-/tmp/rules_logs}; TAG=${TAG:-drift}; N=${N:-40}; mkdir -p $OUT
cd /tmp
echo "sha256: $(sha256sum /home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work/ssbu_native)"
PLAN=$(python -c "print(','.join(['sd'] * $N))")
timeout -k 30 900 python $T/verify_stocks.py --mode duel --tag $TAG --plan $PLAN --out $OUT > $OUT/$TAG.out 2>&1
echo "$TAG rc=$?"
grep -v "^  \[" $OUT/$TAG.out | tail -70 | cut -c1-300
