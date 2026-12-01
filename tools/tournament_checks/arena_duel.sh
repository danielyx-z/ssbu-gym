#!/bin/bash
source /tmp/ssbu_gym_venv/bin/activate
cd /tmp
G=/home/daniel/Projects/SSBU/ssbu-gym
hr() { echo; echo "################ $* $(date +%T)"; }
hr "policy vs policy via CLI: dk_bc vs starter, 4 episodes x 200 steps"
ssbu-arena run $G/examples/dk_bc --opponent $G/examples/starter --episodes 4 --steps 200 --seed 3 --out /tmp/sg_logs/D1.json 2>&1 | cut -c1-260
echo "D1 rc=${PIPESTATUS[0]}"
hr "policy vs a policy that raises mid-match (B faults in all episodes)"
ssbu-arena run $G/examples/dk_bc --opponent /tmp/adv2/raise --episodes 2 --steps 150 --seed 3 --out /tmp/sg_logs/D2.json 2>&1 | cut -c1-260
echo "D2 rc=${PIPESTATUS[0]}"
hr "mirror, same submission both sides"
ssbu-arena run $G/examples/starter --opponent $G/examples/starter --episodes 2 --steps 150 --seed 3 --out /tmp/sg_logs/D3.json 2>&1 | cut -c1-260
echo "D3 rc=${PIPESTATUS[0]}"
hr "zip submission"
(cd /tmp && rm -f /tmp/sg_logs/starter.zip && cd $G/examples && zip -qr /tmp/sg_logs/starter.zip starter)
ssbu-arena run /tmp/sg_logs/starter.zip --opponent cpu:3 --episodes 2 --steps 100 --out /tmp/sg_logs/D4.json 2>&1 | cut -c1-260
echo "D4 rc=${PIPESTATUS[0]}"
pkill -x ssbu_native
