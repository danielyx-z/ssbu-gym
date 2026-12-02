"""Find where the game keeps "Up Special already used" for the player-1 fighter.

    python upb_probe.py OUT.pkl [--cpu 1] [--steps 220]

Plays a scripted jump + Up Special + land, twice, and records every decision: the action state and the raw memory of the
WorkModule's instance kind object plus every array it points to.  `upb_analyse.py` then lists the words that change.
Run inside the game lock (queued job); it launches a game.
"""
from __future__ import annotations

import argparse
import pickle
import struct

from ssbu_gym import duel, launch
from ssbu_gym.helpers import Action
from ssbu_gym.memory import gamestate as gs_mod


class Script:
    def reset(self):
        self.t = 0

    def act(self, state):
        t = self.t; self.t += 1
        a = Action()
        for start in (8, 120):                              # jump, then Up Special 12 decisions later, hold 3
            if t == start:
                a.press("X")
            if start + 12 <= t < start + 15:
                a.press("B").move(0, 1)
        return a


def dump(gs, impl):
    m = gs.mem
    entry = m.u64(impl + gs_mod.IMPL_ENTRIES)
    obj = m.u64(entry + gs_mod.ENTRY_FIGHTER)
    acc = m.u64(obj + gs_mod.OBJ_ACCESSOR)
    work = m.u64(acc + gs_mod.ACC_WORK)
    kind0 = m.u64(m.u64(work + gs_mod.WORK_KIND_ARRAY))
    out = {"kind0": m.read(kind0, 0x100)}
    for off in range(0, 0x100, 8):
        p = struct.unpack_from("<Q", out["kind0"], off)[0]
        if 0x10000 < p < 0x7FFFFFFFFFFF and p % 4 == 0:
            blob = m.read(p, 0x600)
            if blob:
                out[f"ptr@{off:#x}"] = blob
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--cpu", type=int, default=1)
    ap.add_argument("--steps", type=int, default=220)
    a = ap.parse_args()
    game = launch.Game(launch.solo_match(a.cpu), speed=4, log_dir=a.out + ".game")
    rows = []
    try:
        game.start()
        d = game.make_duel((Script(), duel.CPU(a.cpu)), max_steps=a.steps)
        d.reset(seed=5)
        gs = gs_mod.GameState(launch.game_pids()[0])
        while True:
            r = d.step()
            f = d._snap.fighters[0]
            impl = gs.manager_impl()
            rows.append({"state": int(f["action_state"]), "ground": int(f.get("on_ground", 0)), "jumps": int(f.get("jumps_left", -1)),
                         "y": float(f["y"]), "mem": dump(gs, impl) if impl else None})
            if r.terminated or r.truncated:
                break
        d.close()
    finally:
        game.stop()
        pickle.dump(rows, open(a.out, "wb"))
    print("rows", len(rows), "states", sorted({r["state"] for r in rows}))


if __name__ == "__main__":
    main()
