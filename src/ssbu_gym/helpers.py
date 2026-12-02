"""Small helpers that make a policy shorter and harder to get wrong.

Nothing here is required: ``act()`` may still return a plain dict or a flat vector.

    from ssbu_gym.helpers import Action, toward, distance, offstage

    def act(self, state):
        a = Action()
        if offstage(state):
            a.move(-state["self"]["x"] / abs(state["self"]["x"]), 1).press("B")
        elif distance(state) > 14:
            a.move(toward(state))                 # run at the opponent
        else:
            a.press("A")                          # attack
        return a

Things the helpers get right so you do not have to learn them the hard way:

* ``toward(state)`` is +1 when the opponent is to your right.  Compute it from ``x`` as here, or use
  ``state["self"]["dx"]``.  ``state["opponent"]["dx"]`` is *their* view of you, so its sign is reversed.
* ``L`` and ``R`` are **grab**; shield is ``ZL`` or ``ZR``.
* ``PLUS`` is ignored by the game (it would pause it).
* ``stock`` in the state is not a count; use ``state["self"]["stocks_left"]`` and
  ``state["opponent"]["stocks_left"]`` (3 at the start of a game; a game ends when one reaches 0), and
  ``state["time_left"]`` (decisions left on the 3-minute clock).
"""
from __future__ import annotations

from ssbu_gym.memory import schema

#: Button names in the order of the 12-value ``buttons`` list.
BUTTONS = schema.BUTTON_ORDER
#: ``A, B, X, Y, L, R, ZL, ZR, PLUS, MINUS, DPAD_L, DPAD_R`` as list indices, for hand-built ``buttons`` lists.
A, B, X, Y, L, R, ZL, ZR, PLUS, MINUS, DPAD_L, DPAD_R = range(len(BUTTONS))
_INDEX = {name: i for i, name in enumerate(BUTTONS)}
_ALIASES = {"ATTACK": "A", "SPECIAL": "B", "JUMP": "X", "SHIELD": "ZL", "GRAB": "L"}


def _clip(v: float) -> float:
    v = float(v)
    return -1.0 if v < -1.0 else 1.0 if v > 1.0 else v


class Action(dict):
    """An action you build with chained calls.  It *is* the dict the game wants
    (``buttons``, ``stick``, ``cstick``), so you can return it directly from ``act()``.

        Action().move(1, 0).press("A")      # run right and attack
        Action().press("shield")            # names are case-insensitive; shield, jump, attack, special,
                                            # grab are accepted as well as A, B, X, Y, L, R, ZL, ZR ...
        Action().smash(0, 1)                # c-stick up: up smash
    """

    def __init__(self, *pressed: str, move: tuple = (0.0, 0.0), smash: tuple = (0.0, 0.0)):
        super().__init__(buttons=[0] * len(BUTTONS), stick=[0.0, 0.0], cstick=[0.0, 0.0])
        self.press(*pressed)
        self.move(*move)
        self.smash(*smash)

    def press(self, *names: str) -> "Action":
        """Hold these buttons for this decision."""
        for name in names:
            key = str(name).upper()
            key = _ALIASES.get(key, key)
            if key not in _INDEX:
                raise ValueError(f"unknown button {name!r}; use one of {', '.join(BUTTONS)} "
                                 f"or {', '.join(a.lower() for a in _ALIASES)}")
            self["buttons"][_INDEX[key]] = 1
        return self

    def move(self, x: float, y: float = 0.0) -> "Action":
        """Left stick, -1..1.  x: -1 left, +1 right.  y: -1 down, +1 up."""
        self["stick"] = [_clip(x), _clip(y)]
        return self

    def smash(self, x: float, y: float = 0.0) -> "Action":
        """Right stick (c-stick), -1..1: smash attacks."""
        self["cstick"] = [_clip(x), _clip(y)]
        return self


# ---------------------------------------------------------------------------
# reading the state
# ---------------------------------------------------------------------------
def toward(state: dict) -> float:
    """+1 if the opponent is to your right, -1 if to your left (the way you are facing when level)."""
    dx = state["opponent"]["x"] - state["self"]["x"]
    if dx > 0:
        return 1.0
    if dx < 0:
        return -1.0
    return float(state["self"].get("facing", 1.0) or 1.0)


def distance(state: dict) -> float:
    """Horizontal distance to the opponent (world units; the stage ledge is at 83.6)."""
    return abs(state["opponent"]["x"] - state["self"]["x"])


def distance_xy(state: dict) -> float:
    """Straight-line distance to the opponent."""
    me, foe = state["self"], state["opponent"]
    return ((foe["x"] - me["x"]) ** 2 + (foe["y"] - me["y"]) ** 2) ** 0.5


def offstage(state: dict, margin: float = 8.0) -> bool:
    """True when you are past the ledge (less ``margin``) or below the stage: time to recover."""
    me = state["self"]
    ledge = float((state.get("stage") or {}).get("ledge_x") or 83.6)
    return abs(me["x"]) > ledge - margin or me["y"] < -10.0


def toward_stage(state: dict) -> float:
    """The stick direction (+1 / -1) that moves you towards the middle of the stage."""
    x = state["self"]["x"]
    return -1.0 if x > 0 else 1.0


def in_group(fighter: dict, *groups: str) -> bool:
    """Is the fighter in one of these status groups (``shield``, ``hitstun``, ``ledge``, ``attack``, ``special_hi``...)?
    The full list is ``ssbu_gym.kinds.STATUS_GROUPS``.  Works for any character."""
    return fighter.get("status_group") in groups


def nearest_projectile(state: dict, owner: str = "opponent") -> dict | None:
    """The closest projectile/item owned by ``owner`` (``"self"``, ``"opponent"``, ``"none"``), or None."""
    for p in state.get("projectiles", ()):             # already nearest first
        if p.get("owner") == owner:
            return p
    return None
