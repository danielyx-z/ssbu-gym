"""Everything a policy's ``act(state)`` can read, in one place.

``STATE`` lists every top-level key, ``FIGHTER`` the fields of ``state["self"]`` and
``state["opponent"]``, ``PROJECTILE`` and ``HITBOX`` the entries of
``state["projectiles"]``.  :func:`check_state` verifies a state against them (used on
real game states in the live tests and on the synthetic states of ``validate``).
:func:`describe` prints the table.
"""
from __future__ import annotations

import numbers

from ssbu_gym.memory import schema

STATE: dict[str, str] = {
    "obs": "float32 vector (112): your fighter first, then the opponent; see env.gym_obs.FEATURE_NAMES",
    "self": "your fighter: dict of FIGHTER fields",
    "opponent": "the other fighter: dict of FIGHTER fields",
    "frame": "game frame counter",
    "stage_id": "the game's stage id",
    "stage": "dict: name, floor_y, ledge_x, ledge_y, spawn_x, platforms, hazards (see stages.py)",
    "blast": "blast zones (left, right, top, bottom)",
    "side": "0 or 1: which player you are (positions are world coordinates, not mirrored)",
    "frame_skip": "game frames per decision (2)",
    "projectiles": "weapons and items on the stage, nearest first (at most 16): PROJECTILE dicts",
    "score": "this game so far, from your side: dealt, taken, kos, deaths, score (the tiebreak: dealt - taken + "
             "500 * (kos - deaths)), stocks_left, percent",
    "step": "decisions taken so far in this game",
    "max_steps": "decisions on the game clock (5400 = 3 minutes; None: no limit)",
    "time_left": "decisions left on the game clock: max_steps - step (None: no limit)",
}

# the 32 fields the game exports for a fighter (``raw_flags`` and ``pad`` are bookkeeping),
# plus what the env adds: names, the fighter's own hitboxes, hitlag, animation
FIGHTER: dict[str, str] = {name: desc for name, _dt, desc in schema.FIELDS}
FIGHTER["action_state"] = ("fighter status kind; ids below 480 mean the same for every character "
                           "(39 jab, 478 up-B, 28 shield, 118 ledge...), 480 and up are the character's own")
FIGHTER["character"] = "internal fighter name ('donkey', 'cloud', 'robot'...): the match's, else from the game's kind"
FIGHTER["status_name"] = "the game's name of action_state ('attack', 'special_hi', 'cliff_catch', 'super_lift_wait')"
FIGHTER["status_group"] = "character-independent group of action_state (kinds.STATUS_GROUPS: 'special_hi', 'shield', 'ledge'...)"
FIGHTER["hitboxes"] = "the fighter's live attack hitboxes: HITBOX dicts in world coordinates (empty when not attacking)"
FIGHTER["hitlag"] = "hitlag (freeze) frames left after a hit landed or was taken"
FIGHTER["motion"] = "animation name ('attack_11', 'special_hi'...) or its Hash40 in hex when uncommon; '' unknown"
FIGHTER["motion_frame"] = "frame of the animation"
FIGHTER["motion_end"] = "last frame of the animation (-1 unknown): motion_end - motion_frame is what is left"
FIGHTER["stocks_left"] = ("stocks this fighter has left in the game (3 at the start; counted by the arena from deaths: "
                          "use this, not 'stock')")
FIGHTER["stock"] = "the game's raw stock field: NOT a reliable count (reads -1, 0 or the configured count); use stocks_left"

#: fighter fields that are not plain numbers
FIGHTER_NON_NUMERIC = {"character", "status_name", "status_group", "motion", "hitboxes"}

PROJECTILE: dict[str, str] = {
    "pool": "1 weapon, 2 enemy, 3 stage object, 4 item",
    "category": "'weapon' (fireball, charge shot, arrow, held props like ganon_sword), 'item' (Link's bomb, "
                "Diddy's peanut...), 'enemy' or 'stage'",
    "kind": "the game's weapon/item kind number",
    "name": "the game's name for it (mario_fireball, samus_cshot, robot_gyro, linkbomb...); weapon_<n>/item_<n> "
            "if not in the table",
    "owner": "'self', 'opponent' or 'none' (stage objects, ordinary items)",
    "owner_source": "how the owner is known: 'game' (the weapon says so), 'character' (only that fighter makes "
                    "this kind), 'nearest' (mirror match: the fighter it appeared next to) or 'none'",
    "x": "world x", "y": "world y",
    "dx": "x minus your x", "dy": "y minus your y",
    "vx": "x velocity per game frame (from the last two decisions)",
    "vy": "y velocity per game frame",
    "age": "game frames since first seen",
    "status": "the object's status kind",
    "hitboxes": "live hitboxes: HITBOX dicts (empty when none is live)",
}

HITBOX: dict[str, str] = {
    "id": "hitbox slot (0..7) in the attack",
    "x": "world x of the hitbox centre", "y": "world y of the hitbox centre",
    "damage": "base damage of the hitbox (the game applies multipliers)",
    "size": "radius in world units",
    "angle": "knockback angle (361 = the game's 'Sakurai' angle)",
    "kbg": "knockback growth", "fkb": "fixed knockback", "bkb": "base knockback",
}


class StateError(ValueError):
    pass


def _check_keys(what: str, got: dict, want: dict, optional: set = frozenset()) -> None:
    missing = [k for k in want if k not in got and k not in optional]
    extra = [k for k in got if k not in want]
    if missing or extra:
        raise StateError(f"{what}: missing {missing}, undocumented {extra}")


def _number(what: str, v) -> None:
    if not isinstance(v, numbers.Real):
        raise StateError(f"{what} should be a number, got {type(v).__name__}")


def check_state(state: dict) -> dict:
    """Raise :class:`StateError` if ``state`` differs from the documented shape; else return it."""
    _check_keys("state", state, STATE)
    for who in ("self", "opponent"):
        _check_keys(f"state[{who!r}]", state[who], FIGHTER)
        for k, v in state[who].items():
            if k not in FIGHTER_NON_NUMERIC:
                _number(f"state[{who!r}][{k!r}]", v)
        for h in state[who]["hitboxes"]:
            _check_keys(f"state[{who!r}] hitbox", h, HITBOX)
    for i, p in enumerate(state["projectiles"]):
        _check_keys(f"projectile {i}", p, PROJECTILE)
        for h in p["hitboxes"]:
            _check_keys(f"projectile {i} hitbox", h, HITBOX)
        if p["owner"] not in ("self", "opponent", "none") or p["owner_source"] not in ("game", "character", "nearest", "none"):
            raise StateError(f"projectile {i}: owner {p['owner']!r}")
    for k in ("dealt", "taken", "kos", "deaths", "score"):     # stocks_left / percent: added in v2, optional
        if k not in state["score"]:
            raise StateError(f"state['score'] lacks {k!r}")
    if len(state["obs"]) != 112:
        raise StateError(f"obs has {len(state['obs'])} values, expected 112")
    return state


def describe() -> str:
    out = []
    for title, table in (("state", STATE), ("state['self'] / state['opponent']", FIGHTER),
                         ("state['projectiles'][i]", PROJECTILE), ("... ['hitboxes'][j]", HITBOX)):
        out.append(f"{title}")
        out += [f"  {k:<16} {v}" for k, v in table.items()]
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    print(describe())
