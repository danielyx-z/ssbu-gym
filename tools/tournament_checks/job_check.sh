#!/usr/bin/env bash
# usage (only through the shared queue): job_check.sh pytest <pytest -k expr> | soak [episodes steps] | diag3
source /tmp/ssbu_gym_venv/bin/activate
export SSBU_SAVE_BACKUP=/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin
export PYTHONUNBUFFERED=1
G=/home/daniel/Projects/SSBU/ssbu-gym
echo "sha256: $(sha256sum /home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work/ssbu_native)"; date +%T
what=$1; shift
# the unlocked save the projectile tests use is rewritten by every game session: put it back afterwards
FULL=~/.local/share/ssbu-recomp/userdata_full/save/save_data/system_data.bin
KEEP=/tmp/rules_logs/userdata_full_system_data.keep; mkdir -p /tmp/rules_logs
if [ -f $FULL ]; then cp -p $FULL $KEEP; trap 'cp -p $KEEP $FULL; echo "userdata_full save restored: $(sha256sum $FULL | cut -c1-16)"' EXIT; echo "userdata_full save: $(sha256sum $FULL | cut -c1-16)"; fi
case $what in
  pytest) cd $G; SSBU_LIVE=1 timeout -k 30 ${T:-1500} python -m pytest -v -rs --durations=0 -p no:cacheprovider tests/test_live_game.py -k "$1" 2>&1 ;;
  soak)   cd /tmp; OUT_DIR=/tmp/rules_logs timeout -k 30 ${T:-1800} python $G/tools/tournament_checks/soak.py "$@" ;;
  diag3)  mkdir -p /tmp/det_logs; cd /tmp; timeout -k 30 ${T:-600} python $G/tools/tournament_checks/diag3.py 2>&1 | tee /tmp/det_logs/diag3_$(date +%H%M%S).log ;;
esac
echo "$what rc=$?"; date +%T
