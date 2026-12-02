"""Find out which weapon/item kinds a character makes (and map new ones).

    python examples/scripts/probe_objects.py pikachu [donkey]

Player 1 (the character) runs through B, side-B, down-B, jabs, tilts and smashes against an idle
player 2.  Prints every projectile/item kind that appeared: its pool, owner, first position,
how many decisions it lived and its top speed.  Names come from the game's own table
(``ssbu_gym.kinds``); a ``weapon_<n>`` / ``item_<n>`` means a kind missing from it.
"""
import sys

import numpy as np

from ssbu_gym import launch

ACTS = [("B", (0, 0), (0, 0), 1), ("side-B", (1, 0), (0, 0), 1), ("down-B", (0, -1), (0, 0), 1),
        ("A", (0, 0), (0, 0), 0), ("side-A", (0.6, 0), (0, 0), 0), ("up-A", (0, 1), (0, 0), 0),
        ("down-A", (0, -1), (0, 0), 0), ("smash R", (0, 0), (1, 0), None), ("smash U", (0, 0), (0, 1), None),
        ("smash D", (0, 0), (0, -1), None), ("Z", (0, 0), (0, 0), 6)]


class Moves:
    t = 0

    def reset(self):
        self.t = 0

    def act(self, state):
        i, phase = divmod(self.t, 36)
        self.t += 1
        _, stick, cstick, button = ACTS[i % len(ACTS)]
        b = np.zeros(12, np.float32)
        if phase in (1, 2):
            if button is not None:
                b[button] = 1
            return {"buttons": b, "stick": list(stick), "cstick": list(cstick)}
        return {"buttons": b, "stick": [0.0, 0.0], "cstick": [0.0, 0.0]}


class Idle:
    def reset(self):
        pass

    def act(self, state):
        return {"buttons": np.zeros(12, np.float32), "stick": [0.0, 0.0], "cstick": [0.0, 0.0]}


char, other = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "donkey")
seen = {}
with launch.Game(launch.duel_match(char, other), speed=4) as game:
    d = game.make_duel((Moves(), Idle()), max_steps=36 * len(ACTS) + 400)
    d.reset(seed=1)
    for step in range(36 * len(ACTS) + 40):
        d.step()
        for p in d._states()[0]["projectiles"]:
            e = seen.setdefault((p["pool"], p["name"], p["owner"]),
                                {"first": (step, round(p["x"], 1), round(p["y"], 1)), "n": 0, "vmax": 0.0})
            e["n"] += 1
            e["vmax"] = max(e["vmax"], (p["vx"] ** 2 + p["vy"] ** 2) ** 0.5)
for (pool, name, owner), e in sorted(seen.items()):
    print(f"pool {pool} {name:28s} owner {owner:8s} first at step {e['first'][0]} "
          f"({e['first'][1]}, {e['first'][2]})  seen {e['n']} decisions  top speed {e['vmax']:.1f}/frame")
