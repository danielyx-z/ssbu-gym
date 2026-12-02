"""Set state: start an episode with fighters at chosen positions, damage and speed (training drills).

    env.reset(options={"set_state": {"opponent": {"x": 110, "y": 0, "damage": 90, "vx": -1.0}}})

Needs the patched runtime (``ssbu-arena runtime apply && ssbu-arena runtime build``).  See ``docs/TRAINING.md``.
"""
from __future__ import annotations

import math
import struct

from ssbu_gym import stages
from ssbu_gym.input import control_block as cb

KEYS = ("x", "y", "damage", "vx", "vy", "helpless", "facing")
SPAWN_X = (36.0, -36.0)                       # player 1, player 2 on Final Destination
LEDGE_X = stages.stage_info("end")["ledge_x"]
LIMITS = {"x": (-200.0, 200.0), "y": (-80.0, 150.0), "damage": (0.0, 999.0), "vx": (-10.0, 10.0), "vy": (-10.0, 10.0)}
HELPLESS, SLOT1, AIRBORNE, FACING, RIGHT = 1, 2, 4, 8, 16
#: frames after the reset until a placement and its speed are in (the lockstep reset runs at least this many)
APPLY_FRAMES = 3


def normalise(spec: dict, side: int) -> dict:
    """One fighter's spec with every value filled in; ``ValueError`` if it cannot be done."""
    if side not in (0, 1):
        raise ValueError("set_state: the side must be 0 (player 1) or 1 (player 2)")
    unknown = set(spec) - set(KEYS)
    if unknown:
        raise ValueError(f"set_state: unknown keys {sorted(unknown)}; known: {', '.join(KEYS)}")
    out = {"x": SPAWN_X[side], "y": 0.0, "damage": 0.0, "vx": 0.0, "vy": 0.0}
    for k in out:
        v = float(spec.get(k, out[k]))
        lo, hi = LIMITS[k]
        if not (math.isfinite(v) and lo <= v <= hi):
            raise ValueError(f"set_state: {k}={v} is outside {lo:g}..{hi:g}")
        out[k] = v
    off_stage = abs(out["x"]) > LEDGE_X
    if out["y"] < 0 and not off_stage:
        raise ValueError(f"set_state: y < 0 is inside the stage unless |x| > {LEDGE_X}")
    helpless = bool(spec.get("helpless", False))
    airborne = helpless or off_stage or out["y"] > 0.5
    if (out["vx"] or out["vy"]) and not airborne:
        raise ValueError("set_state: a speed needs an airborne fighter (y > 0, or off the stage)")
    facing = spec.get("facing")
    if facing not in (None, "left", "right"):
        raise ValueError('set_state: facing is "left" or "right"')
    out.update(helpless=helpless, airborne=airborne, facing=facing)
    return out


def parse(spec: dict) -> dict:
    """``{side: normalised spec}`` from ``{0 | 1: spec}``; sides that are None or missing start as usual."""
    out = {side: normalise(s, side) for side, s in spec.items() if s is not None}
    if not out:
        raise ValueError("set_state: no fighter given")
    return out


def _bits(v: float) -> int:
    return struct.unpack("<I", struct.pack("<f", v))[0]


def send(control, placed: dict) -> None:
    """Tell the running (not parked) game where its next reset puts the fighters.  ``placed`` comes from :func:`parse`."""
    control.send_command(cb.CMD_CLEAR_PLACE)
    for side, s in placed.items():
        flags = (SLOT1 * side | HELPLESS * s["helpless"] | AIRBORNE * s["airborne"]
                 | (FACING | RIGHT * (s["facing"] == "right") if s["facing"] else 0))
        control.send_command(cb.CMD_PLACE, _bits(s["x"]), _bits(s["y"]), _bits(s["damage"]), flags)
        if s["vx"] or s["vy"]:
            control.send_command(cb.CMD_PLACE_SPEED, _bits(s["vx"]), _bits(s["vy"]), 0, side)


def check(snap, placed: dict) -> None:
    """Did the game do it?  A runtime without the set-state patch silently ignores the commands."""
    for side, s in placed.items():
        f = snap.fighters[side]
        damage, x = float(f.get("damage", 0.0)), float(f.get("x", 0.0))
        if abs(damage - s["damage"]) > 1.0 or abs(x - s["x"]) > 5.0 + APPLY_FRAMES * 2 * abs(s["vx"]):
            raise RuntimeError(
                f"set_state did not apply to player {side + 1} (wanted x {s['x']:g}, {s['damage']:g}%; got x {x:g}, "
                f"{damage:g}%). Rebuild the runtime: ssbu-arena runtime apply && ssbu-arena runtime build")
