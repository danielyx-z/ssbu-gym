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
    "score": "this episode so far, from your side: dealt, taken, kos, deaths, score",
    "step": "decisions taken so far in this episode",
    "max_steps": "decisions in the episode (None: no limit)",
}

# the 32 fields the game exports for a fighter (``raw_flags`` and ``pad`` are bookkeeping),
# plus ``character``
FIGHTER: dict[str, str] = {name: desc for name, _dt, desc in schema.FIELDS}
FIGHTER["character"] = "internal fighter name the match was started with, e.g. 'donkey' (None if unknown)"

PROJECTILE: dict[str, str] = {
    "pool": "1 weapon (fireball, charge shot, arrow...), 4 item or thrown object",
    "kind": "weapon/item kind number, stable per character",
    "name": "readable name when known (mario_fireball), else kind_<n>",
    "owner": "'self', 'opponent' or 'none' (items have no owner)",
    "x": "world x", "y": "world y",
    "dx": "x minus your x", "dy": "y minus your y",
    "vx": "x velocity per game frame (from the last two decisions)",
    "vy": "y velocity per game frame",
    "age": "game frames since first seen",
    "status": "the object's status kind",
    "hitboxes": "live hitboxes: HITBOX dicts (empty when none is live)",
}

HITBOX: dict[str, str] = {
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
            if k != "character":
                _number(f"state[{who!r}][{k!r}]", v)
    for i, p in enumerate(state["projectiles"]):
        _check_keys(f"projectile {i}", p, PROJECTILE)
        for h in p["hitboxes"]:
            _check_keys(f"projectile {i} hitbox", h, HITBOX)
        if p["owner"] not in ("self", "opponent", "none"):
            raise StateError(f"projectile {i}: owner {p['owner']!r}")
    for k in ("dealt", "taken", "kos", "deaths", "score"):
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
