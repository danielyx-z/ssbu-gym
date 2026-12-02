"""Contestant self-check: every memory offset the kit reads gives sane live values.

    ssbu-arena selfcheck

Plays one short scripted game on the ALREADY BUILT game (about 2 minutes, no
rebuild) and checks the recorded states.  Every check is a pure function over
the record, so the tests run without the game.
"""
from __future__ import annotations

import numbers
import os
from dataclasses import dataclass

from ssbu_gym import launch, runtime, state_schema
from ssbu_gym.helpers import Action, toward

#: decisions in the scripted game (about 2-3 minutes at speed 4)
MAX_STEPS = 700
#: the game image the runtime patches need (see launch/doctor)
ELF = os.path.join("build-linux", "binaries", "13.0.4", "main.elf")


class Scripted:
    """The sequence verified on the real game: player 0 charges DK's punch, dodges and
    shields; player 1 jumps once, then walks in and jabs."""

    def __init__(self, side: int, record: list):
        self.side, self.record, self.t = side, record, 0

    def reset(self) -> None:
        self.t = 0
        self.record.clear()

    def act(self, state: dict):
        self.record.append(state)
        t = self.t
        self.t += 1
        a = Action()
        if self.side == 0:
            if t in (20, 21):                      # Donkey Kong's punch wind-up
                a.press("B")
            elif 110 <= t <= 112:                  # cancel it with a dodge
                a.press("ZL").move(0, -1)
            elif 150 <= t <= 189:                  # hold the shield: shield_hp drains
                a.press("ZL")
            elif 230 <= t <= 232:                  # spot dodge: hit_status 2
                a.press("ZL").move(0, -1)
            return a
        if t == 240:                               # jump once: jumps_left drops
            a.press("X")
        if t >= 280:                               # walk in and jab
            if abs(state["opponent"]["x"] - state["self"]["x"]) >= 14:
                a.move(toward(state))
            elif t % 12 < 2:
                a.press("A")
        return a


@dataclass
class Records:
    """The states each side saw, one per decision (player 0's view includes both fighters)."""

    p0: list
    p1: list


def _fighters(states, who="self"):
    return [st.get(who) or {} for st in states]


def _numbers(values):
    return [float(v) for v in values if isinstance(v, numbers.Real) and not isinstance(v, bool)]


def _window(states, start, stop=None):
    """The decisions in a window, or every decision when the record is shorter (a truncated game)."""
    return states[start:stop] or states


# ---------------------------------------------------------------------------
# checks: pure functions over Records -> (ok, short detail)
# ---------------------------------------------------------------------------


def check_state_schema(rec: Records) -> tuple:
    for side, states in (("player 1", rec.p0), ("player 2", rec.p1)):
        for i, st in enumerate(states):
            try:
                state_schema.check_state(st)
            except Exception as exc:                      # noqa: BLE001
                return False, f"{side} decision {i}: {exc}"
    return True, f"{len(rec.p0)} + {len(rec.p1)} states"


def check_positions(rec: Records) -> tuple:
    xs = _numbers([f.get("x") for f in _fighters(_window(rec.p0, 250), "opponent")])
    if len(xs) < 2:
        return False, "too few decisions after the walk starts"
    return max(xs) - min(xs) > 5.0, f"player 2 moved {max(xs) - min(xs):.1f} units"


def check_jumps(rec: Records) -> tuple:
    before = _numbers([f.get("jumps_left") for f in _fighters(_window(rec.p0, 200, 241), "opponent")])
    after = _numbers([f.get("jumps_left") for f in _fighters(_window(rec.p0, 241, 290), "opponent")])
    if not before or not after:
        return False, "no decisions around the jump"
    return min(after) < max(before), f"jumps_left {max(before):g} -> {min(after):g}"


def check_status_changes(rec: Records) -> tuple:
    names = {f.get("status_name") for f in _fighters(rec.p0, "self")} - {None, ""}
    ids = {f.get("action_state") for f in _fighters(rec.p0, "self")} - {None}
    return len(ids) > 1 and len(names) > 1, f"{len(ids)} action_state, {len(names)} status_name"


def check_shield(rec: Records) -> tuple:
    shielded = [f for f in _fighters(rec.p0, "self") if f.get("status_group") == "shield"]
    if not shielded:
        return False, "no shielded decision"
    maxes = _numbers([f.get("shield_max") for f in shielded])
    hps = _numbers([f.get("shield_hp") for f in shielded])
    if not maxes or not hps:
        return False, "no shield numbers read"
    ok = abs(max(maxes) - 50.0) < 0.5 and max(hps) >= 49.5 and min(hps) < maxes[0] - 0.5
    return ok, f"shield_max {max(maxes):g}, shield_hp {min(hps):g}..{max(hps):g}"


def check_dodge(rec: Records) -> tuple:
    for i, f in enumerate(_fighters(rec.p0, "self")):
        if f.get("hit_status") == 2:
            return True, f"hit_status 2 at decision {i}"
    return False, "never intangible (hit_status 2)"


def check_punch_charge(rec: Records) -> tuple:
    vals = _numbers([(f.get("resources") or {}).get("punch_charge", 0) for f in _fighters(rec.p0, "self")])
    if not vals:
        return False, "no punch_charge read"
    return max(vals) > 0 and max(vals) > vals[0], f"punch_charge {vals[0]:g}..{max(vals):g}"


def check_hit_landed(rec: Records) -> tuple:
    me = _fighters(rec.p0, "self")
    dmg = _numbers([f.get("damage") for f in me])
    stun = _numbers([f.get("hitstun_frames") for f in me])
    lag = _numbers([f.get("hitlag") for f in me])
    if not dmg or not stun or not lag:
        return False, "no damage/hitstun/hitlag read"
    ok = max(dmg) > min(dmg) and max(dmg) > 0 and max(stun) > 0 and max(lag) > 0
    return ok, f"damage {max(dmg):g}, hitstun {max(stun):g}, hitlag {max(lag):g}"


def check_hitboxes(rec: Records) -> tuple:
    mine = sum(1 for f in _fighters(rec.p0, "self") if f.get("hitboxes"))
    theirs = sum(1 for f in _fighters(rec.p0, "opponent") if f.get("hitboxes"))
    return theirs > 0, f"decisions with live hitboxes: player 1 {mine}, player 2 {theirs}"


def check_motion(rec: Records) -> tuple:
    names = {(f.get("motion") or "") for who in ("self", "opponent") for f in _fighters(rec.p0, who)}
    names.discard("")
    return bool(names), (", ".join(sorted(names)[:4]) if names else "no motion name")


def check_time_left(rec: Records) -> tuple:
    vals = _numbers([st.get("time_left") for st in rec.p0])
    if len(vals) < 2:
        return False, "too few decisions"
    return vals[0] > vals[-1], f"time_left {vals[0]:g} -> {vals[-1]:g}"


CHECKS = (
    ("state matches state_schema", check_state_schema),
    ("the walking player moves", check_positions),
    ("jumps_left decreases after X", check_jumps),
    ("action_state / status_name changes", check_status_changes),
    ("shield_hp 50 and drains while shielding", check_shield),
    ("hit_status 2 on the dodge", check_dodge),
    ("punch_charge rose", check_punch_charge),
    ("damage, hitstun and hitlag after a hit", check_hit_landed),
    ("attack hitboxes seen", check_hitboxes),
    ("motion name is non-empty", check_motion),
    ("time_left decreases", check_time_left),
)


def evaluate(records: Records, say=print) -> int:
    """Run every check, print one line each, return 0 if all passed else 1."""
    bad = 0
    for name, fn in CHECKS:
        try:
            ok, detail = fn(records)
        except Exception as exc:                          # noqa: BLE001
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        bad += not ok
        say(f"[{'ok' if ok else 'FAIL'}] {name}: {detail}")
    say(f"{len(CHECKS) - bad}/{len(CHECKS)} checks passed")
    return 1 if bad else 0


def run(say=print) -> int:
    """Verify the built game reads sane values: 0 passed, 1 a check failed, 2 could not run."""
    try:
        recomp = launch.find_recomp()
    except launch.LaunchError as exc:
        say(f"error: {exc}")
        return 2
    elf = os.path.join(recomp, ELF)
    if not os.path.isfile(elf):
        say(f"error: main.elf is missing ({elf}); build the recomp from your dump first")
        return 2
    try:
        rows = runtime.status(recomp)
    except Exception as exc:                              # noqa: BLE001
        say(f"error: could not inspect the runtime: {exc}")
        return 2
    for name, ok, detail, fatal in rows:
        if not ok:
            say(f"[{'FAIL' if fatal else 'warn'}] {name}  {detail}")
    if any(not ok and fatal for _n, ok, _d, fatal in rows):
        say("error: the game runtime is not ready: fix the FAIL rows above")
        return 2
    if launch.game_pids():
        say("error: a game is already running; stop it before the self-check")
        return 2

    say("launching the game (about 2 minutes)...")
    record = ([], [])
    game = launch.Game(launch.duel_match("donkey", "donkey"), speed=4, log=say)
    d = None
    try:
        game.start()
        d = game.make_duel((Scripted(0, record[0]), Scripted(1, record[1])),
                           max_steps=MAX_STEPS, decision_timeout=None)
        d.reset(seed=1)
        for _ in range(MAX_STEPS):
            step = d.step()
            if step.terminated or step.truncated:
                break
    except Exception as exc:                              # noqa: BLE001
        say(f"error: could not run the self-check: {type(exc).__name__}: {exc}")
        say("see ~/.cache/ssbu_gym/game.log; if the menus stop on the wrong screen, check SSBU_SAVE_BACKUP")
        return 2
    finally:
        if d is not None:
            try:
                d.close()
            except Exception:                             # noqa: BLE001
                pass
        game.stop()
    return evaluate(Records(record[0], record[1]), say=say)
