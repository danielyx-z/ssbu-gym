"""Play the FIRST fight of fresh game launches against the CPU with a scripted bot and compare the trajectories.

    python first_fight.py OUT.pkl [--launches 3] [--steps 600] [--cpu 7] [--no-park]

Each launch: Game(SSBU_RL_FIRST_PARK=1), make_duel((Scripted, CPU)), reset(seed=5), steps.  The runtime adopts the parked first
fight as the episode, so the CPU's AI is clean.  Run inside the game lock.
"""
from __future__ import annotations

import argparse
import pickle
import sys

import numpy as np

from ssbu_gym import duel, launch


class Scripted:
    def reset(self):
        self.t = 0

    def act(self, state):
        t = self.t; self.t += 1
        b = [0] * 12
        b[0] = int((t // 8) % 3 == 0 and t > 20)
        b[2] = int(t % 29 == 0 and t > 0)
        return {"buttons": b, "stick": (float(np.sin(t / 7)) if t > 10 else 0.0, 0.0), "cstick": (0.0, 0.0)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--launches", type=int, default=3)
    ap.add_argument("--steps", type=int, default=600)
    ap.add_argument("--cpu", type=int, default=7)
    ap.add_argument("--no-park", action="store_true")
    ap.add_argument("--wait", type=float, default=0.0, help="seconds to wait with the fight parked before the first reset")
    a = ap.parse_args()
    runs = []
    for n in range(a.launches):
        import json, os
        env = {} if a.no_park else {"SSBU_RL_FIRST_PARK": "1"}
        env.update(json.loads(os.environ.get("TRACE_EXTRA_ENV", "{}")))
        game = launch.Game(launch.solo_match(a.cpu), speed=4, log_dir=f"{a.out}.game{n}", extra_env=env)
        try:
            game.start()
            if a.wait:
                import time
                time.sleep(a.wait)                  # parked at the ready-go edge: let the loader threads finish
            d = game.make_duel((Scripted(), duel.CPU(a.cpu)), max_steps=a.steps)
            _, info = d.reset(seed=5)
            rows = []
            while True:
                r = d.step()
                s = d._snap
                rows.append((int(s.game_frame), tuple((round(float(f["x"]), 4), round(float(f["y"]), 4), int(f["action_state"]),
                                                       round(float(f["action_frame"]), 2), round(float(f["damage"]), 3)) for f in s.fighters[:2])))
                if r.terminated or r.truncated:
                    break
            d.close()
            runs.append({"info": {k: info.get(k) for k in ("reset_attempts", "reset_at_spawn", "reset_frames_advanced")}, "rows": rows})
            print("launch", n, runs[-1]["info"], len(rows), flush=True)
        finally:
            game.stop()
            pickle.dump(runs, open(a.out, "wb"))


if __name__ == "__main__":
    main()
