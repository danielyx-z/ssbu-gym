#!/usr/bin/env bash
# Run ONLY through the shared queue (tools/rules_live/worn.py).
source /tmp/ssbu_gym_venv/bin/activate
export SSBU_SAVE_BACKUP=/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin
export PYTHONUNBUFFERED=1
mkdir -p /tmp/rules_logs
cd /tmp
echo "sha256: $(sha256sum /home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work/ssbu_native)"; date +%T
timeout -k 30 900 python /home/daniel/Projects/SSBU/ssbu-gym/tools/rules_live/worn.py 2>&1 | tee /tmp/rules_logs/worn.out
echo "rc=${PIPESTATUS[0]}"; date +%T
