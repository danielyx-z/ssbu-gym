"""Decisions per second of the game INSIDE the runner container (never run this on a host with a game of your own:
it uses the shared /dev/shm blocks and stops any ssbu_native it can see).

    docker compose cp tools/docker_live/speed.py runner:/tmp/speed.py
    docker compose exec runner python3 /tmp/speed.py [WxH] [NAME=VALUE ...]      # while no job is running

Starts one fight against the CPU, steps 600 decisions with a trivial policy and prints one JSON line.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time

import numpy as np

from ssbu_gym import duel, launch


class Rush:
    def reset(self):
        self.n = 0

    def act(self, state):
        self.n += 1
        buttons = np.zeros(12, np.float32)
        buttons[0] = (self.n // 3) % 2
        return {"buttons": buttons, "stick": (1.0 if state["self"]["dx"] > 0 else -1.0, 0.0), "cstick": (0, 0)}


def main(argv):
    if not os.path.exists("/.dockerenv"):
        raise SystemExit("refusing to run outside a container")
    window, env = None, {}
    for a in argv:
        if re.fullmatch(r"\d+x\d+", a):
            window = tuple(int(v) for v in a.split("x"))
        else:
            k, _, v = a.partition("=")
            env[k] = v
    t0 = time.monotonic()
    game = launch.Game(launch.SOLO_MATCH, speed=4, window=window, extra_env=env, log=lambda m: print(m, file=sys.stderr))
    out = {"window": window, "env": env}
    try:
        game.start(attempts=3, menu_timeout=90.0)
        out["startup_s"] = round(time.monotonic() - t0, 1)
        d = game.make_duel((Rush(), duel.CPU(7)), max_steps=600)
        d.reset(seed=1)
        t1, n = time.monotonic(), 0
        while True:
            r = d.step()
            n += 1
            if r.terminated or r.truncated:
                break
        out.update(decisions=n, decisions_per_s=round(n / (time.monotonic() - t1), 1))
        d.close()
        log = open(os.path.join(game.log_dir, "game.log"), errors="ignore").read()
        perf = re.findall(r"present ([0-9.]+) \| per frame", log)
        out["present_ms"] = perf[-2:]
        out["fps"] = re.findall(r"nvn_vk: frames \d+\.\.\d+: ([0-9.]+) fps", log)[-3:]
        out["vmhwm"] = [line.split()[1] for p in launch.game_pids() for line in open(f"/proc/{p}/status")
                        if line.startswith("VmHWM")]
    except Exception:
        # a stall: show what the game, the reader and the processes were doing, before anything is stopped
        out["error_after_decisions"] = locals().get("n")
        os.system("echo --- processes; ps -eo pid,stat,pcpu,rss,wchan:30,comm; "
                  "echo --- reader; tail -4 ~/.cache/ssbu_gym/reader.log | cut -c1-250; "
                  "echo --- game; grep -v nvn_ ~/.cache/ssbu_gym/game.log | tail -15 | cut -c1-250; "
                  "echo --- threads; p=$(pgrep -x ssbu_native); for t in /proc/$p/task/*; do "
                  "echo \"$(cat $t/comm) $(awk '{print $3}' $t/stat) $(cat $t/wchan 2>/dev/null)\"; done | sort | uniq -c; "
                  "cp ~/.cache/ssbu_gym/game.log /spool/stall_game.log")
        raise
    finally:
        game.stop()
        print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
