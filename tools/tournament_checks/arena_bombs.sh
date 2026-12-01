#!/bin/bash
# inside the game lock. policy bombs vs CPU through the real arena CLI
source /tmp/ssbu_gym_venv/bin/activate
cd /tmp
for n in raise exit hang nan shape slow oom huge plus; do
  echo "=================== bomb_$n"
  ( time ssbu-arena run /tmp/adv2/$n --opponent cpu:7 --episodes 2 --steps 120 --out /tmp/sg_logs/bomb_$n.json ) 2>&1 | grep -v "^$" | cut -c1-260
  echo "rc=$?  (arena rc printed below)"
  python3 - <<PY
import json; r=json.load(open("/tmp/sg_logs/bomb_$n.json")); print("complete",r["complete"],"faults",r["summary"]["faults"],"late",r["summary"]["late_decisions"],[ (e["steps"],e["end_reason"],round(e["a"]["score"],1)) for e in r["episodes"]])
PY
done
