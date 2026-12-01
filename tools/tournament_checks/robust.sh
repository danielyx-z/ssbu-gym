#!/bin/bash
# Runs INSIDE the game lock. Robustness of the arena on the real game.
source /tmp/ssbu_gym_venv/bin/activate
cd /tmp
G=/home/daniel/Projects/SSBU/ssbu-gym
SAVE=~/.local/share/ssbu-recomp/userdata/save/save_data/system_data.bin
GOOD=/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin
hr() { echo; echo "################ $* $(date +%T)"; }
# this machine's game only (not one in a container): launch.game_pids
hostgame() { python -c "from ssbu_gym import launch; print(' '.join(map(str, launch.game_pids())))"; }
stopgame() { local g; g=$(hostgame); [ -n "$g" ] && kill $g 2>/dev/null; return 0; }
hostreader() { for p in $(pgrep -f ssbu_gym.memory.reader); do awk '/^NSpid:/ && NF==2 {print $2}' /proc/$p/status 2>/dev/null; done; }
echo "sha256: $(sha256sum /home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work/ssbu_native)"

hr "doctor (no game running)"
stopgame; sleep 2
ssbu-arena doctor; echo "doctor rc=$?"

hr "R1 stale/junk shm files + leftover pads, then a normal run (vs CPU, 3 episodes x 200 steps)"
cp -f $GOOD $SAVE
echo junk > /dev/shm/ssbu_state.bin
head -c 200 /dev/urandom > /dev/shm/ssbu_pads.bin
ls -la /dev/shm/ssbu_* 2>&1 | head
ssbu-arena run $G/examples/dk_bc --opponent cpu:7 --episodes 3 --steps 200 --seed 5 --out /tmp/sg_logs/R1.json 2>&1 | cut -c1-240
echo "R1 rc=${PIPESTATUS[0]}"

hr "R4 same command again, back to back (determinism + second run works; NO save restore this time = menu-walk resilience)"
ssbu-arena run $G/examples/dk_bc --opponent cpu:7 --episodes 3 --steps 200 --seed 5 --out /tmp/sg_logs/R4.json 2>&1 | cut -c1-240
echo "R4 rc=${PIPESTATUS[0]}"
python3 - <<'PY'
import json
a=json.load(open("/tmp/sg_logs/R1.json")); b=json.load(open("/tmp/sg_logs/R4.json"))
ea=[(e["seed"],e["a_side"],e["steps"],e["a"]["dealt"],e["a"]["taken"],e["a"]["kos"],e["a"]["deaths"]) for e in a["episodes"]]
eb=[(e["seed"],e["a_side"],e["steps"],e["a"]["dealt"],e["a"]["taken"],e["a"]["kos"],e["a"]["deaths"]) for e in b["episodes"]]
print("RERUN IDENTICAL:", ea==eb); print(ea); print(eb)
PY

hr "R2 game killed mid-match (episode 2 of 3, 600 steps)"
cp -f $GOOD $SAVE
( PYTHONUNBUFFERED=1 ssbu-arena run $G/examples/dk_bc --opponent cpu:7 --episodes 3 --steps 600 --seed 1 --out /tmp/sg_logs/R2.json > /tmp/sg_logs/R2.out 2>&1 ) &   # unbuffered: otherwise "episode 1:" only appears when the run is over and the kill misses
APID=$!
for i in $(seq 1 400); do grep -q "^episode 1:" /tmp/sg_logs/R2.out 2>/dev/null && break; sleep 1; done
sleep 5
G2=$(hostgame); echo "killing game: $G2"; [ -n "$G2" ] && kill $G2 2>/dev/null
wait $APID; echo "R2 rc=$?"
cut -c1-240 /tmp/sg_logs/R2.out

hr "R3 arena SIGKILLed mid-run, then a fresh run must recover"
cp -f $GOOD $SAVE
( PYTHONUNBUFFERED=1 ssbu-arena run $G/examples/dk_bc --opponent cpu:7 --episodes 2 --steps 600 --seed 2 > /tmp/sg_logs/R3a.out 2>&1 ) &   # unbuffered, as R2: buffered, "episode 1:" only appeared at exit and the SIGKILL hit nothing (seen 2026-12-01 08:39)
for i in $(seq 1 400); do grep -q "^episode 1:" /tmp/sg_logs/R3a.out 2>/dev/null && break; sleep 1; done
sleep 4
pkill -9 -P $APID; kill -9 $APID 2>/dev/null; sleep 1   # only the run started above (not one in a container)
echo "after SIGKILL: game=$(hostgame) workers=$(pgrep -f ssbu_gym._worker | tr '\n' ' ') reader=$(hostreader | tr '\n' ' ')"
sleep 3
echo "3s later workers=$(pgrep -f ssbu_gym._worker | tr '\n' ' ')"
ssbu-arena run $G/examples/dk_bc --opponent cpu:7 --episodes 2 --steps 100 --seed 2 --out /tmp/sg_logs/R3.json 2>&1 | cut -c1-240
echo "R3 rc=${PIPESTATUS[0]}"
echo "leftovers: game=$(hostgame) workers=$(pgrep -f ssbu_gym._worker | tr '\n' ' ') reader=$(hostreader | tr '\n' ' ')"
stopgame; r=$(hostreader); [ -n "$r" ] && kill $r

# leave a valid pads block behind for other users of the game
python - <<'PY'
from ssbu_gym.input.pads_block import PadsBlock
p = PadsBlock().open(); p.neutral(0); p.neutral(1); p.write(); p.close(); print("pads block re-initialised")
PY
echo ALLDONE
