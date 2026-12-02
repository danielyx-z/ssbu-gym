"""Record a per-step trace of dk_bc vs starter games with alternating seats (run inside the game lock).

    python trace_duel.py OUT.pkl [--games 4] [--steps 600]

Each game: ``Game.make_duel`` + a manual step loop, as ``match.play_match`` does.  Per step the game frame, both fighters'
(x, y, action_state, action_frame, damage) and both players' actions.  Compare two runs with ``trace_cmp.py``.
"""
from __future__ import annotations

import argparse
import pickle

import numpy as np

from ssbu_gym import duel, launch
from ssbu_gym import sandbox

G = "/home/daniel/Projects/SSBU/ssbu-gym/examples"


def load(name):
    return sandbox.SandboxedPolicy(f"{G}/{name}")          # as ssbu-arena runs them


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--games", type=int, default=4)
    ap.add_argument("--steps", type=int, default=600)
    a = ap.parse_args()
    import json, os
    game = launch.Game(launch.DUEL_MATCH, speed=4, log_dir=a.out + ".game", extra_env=json.loads(os.environ.get("TRACE_EXTRA_ENV", "{}")))
    game.start()
    games = []
    try:
        for g in range(a.games):
            dk, st = load("dk_bc"), load("starter")
            players = (dk, st) if g % 2 == 0 else (st, dk)
            d = game.make_duel(players, max_steps=a.steps)
            _, info = d.reset(seed=3 + g // 2)
            rows = []
            while True:
                r = d.step()
                s = d._snap
                rows.append((int(s.game_frame),
                             tuple((round(float(f["x"]), 4), round(float(f["y"]), 4), int(f["action_state"]),
                                    round(float(f["action_frame"]), 2), round(float(f["damage"]), 3)) for f in s.fighters[:2]),
                             tuple(None if x is None else str(x) for x in r.actions)))
                if r.terminated or r.truncated:
                    break
            games.append({"game": g, "seats": "dk,st" if g % 2 == 0 else "st,dk", "info": {k: info.get(k) for k in
                          ("reset_attempts", "reset_at_spawn", "reset_settle_steps", "reset_frames_advanced")}, "rows": rows})
            d.close()
            for p in (dk, st):
                getattr(p, "close", lambda: None)()
            print("game", g, games[-1]["seats"], games[-1]["info"], len(rows), flush=True)
    finally:
        game.stop()
        pickle.dump(games, open(a.out, "wb"))


if __name__ == "__main__":
    main()
