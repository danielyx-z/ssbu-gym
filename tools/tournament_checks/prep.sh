#!/bin/bash
# run INSIDE the flock: kill stale game, restore save, clean shm
pgrep -a ssbu_native && pkill -x ssbu_native && sleep 2
cp -f /home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin ~/.local/share/ssbu-recomp/userdata/save/save_data/system_data.bin
