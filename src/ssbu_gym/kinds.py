"""The game's own names for fighters, weapons, items and status kinds.

The table (``data/kinds.json``) is generated from skyline-smash's ``lua_const.rs`` (MIT,
ultimate-research) by ``tools/gen_kinds.py``; only numbers and names are taken.  Every id the env
has met on the real game agrees with it: Mario's fireball is weapon 21, Samus's charge shot 37,
Link's bomb item 120, a jab is status 39 (``attack``), a held shield 27/28, the ledge 117/118,
a KO 181 (``dead``) / 470 (``standby``), an up-special 478 (``special_hi``).

    >>> weapon_name(21), item_name(120), fighter_name(1), status_name(39), status_name(481, "donkey")
    ('mario_fireball', 'linkbomb', 'donkey', 'attack', 'super_lift_wait')

Status kinds below 0x1E0 (480) are common to every fighter; from 0x1E0 up each fighter has its
own (DK's 481 is ``super_lift_wait``, Mario's is something else), so those need the character.
"""
from __future__ import annotations

import json
import os
import re
import zlib
from functools import lru_cache

FIGHTER_STATUS_BASE = 0x1E0


@lru_cache(maxsize=1)
def _table() -> dict:
    with open(os.path.join(os.path.dirname(__file__), "data", "kinds.json")) as f:
        return json.load(f)


def fighter_name(kind: int) -> str | None:
    """Internal fighter name of a fighter kind (``1 -> 'donkey'``), None if unknown."""
    return _table()["fighter"].get(str(int(kind)))


def fighter_kind(name: str) -> int | None:
    for k, v in _table()["fighter"].items():
        if v == name:
            return int(k)
    return None


def weapon_name(kind: int) -> str:
    """``mario_fireball`` etc.; ``weapon_<n>`` when not in the table."""
    return _table()["weapon"].get(str(int(kind)), f"weapon_{int(kind)}")


def weapon_character(kind: int) -> str | None:
    """The fighter a weapon kind belongs to (``21 -> 'mario'``)."""
    return _table()["weapon_character"].get(str(int(kind)))


def item_name(kind: int) -> str:
    """``linkbomb`` etc.; ``item_<n>`` when not in the table."""
    return _table()["item"].get(str(int(kind)), f"item_{int(kind)}")


def item_characters(kind: int) -> list[str]:
    """Fighters whose own moves make this item kind (``120 -> ['link']``); [] for ordinary items."""
    return list(_table()["item_characters"].get(str(int(kind)), []))


#: fighters with no status table of their own use the one of the fighter they are built on
#: (Toon Link's 483 is Link's special_hi_end)
STATUS_BASE = {"toonlink": "link", "younglink": "link", "daisy": "peach", "pitb": "pit", "lucina": "marth",
               "chrom": "roy", "ken": "ryu", "richter": "simon", "samusd": "samus", "mariod": "mario",
               "pichu": "pikachu", "koopag": "koopa", "ice_climber": "popo", "nana": "popo", "flame": "eflame",
               "light": "elight", "fushigisou": "pfushigisou", "lizardon": "plizardon", "zenigame": "pzenigame"}


def status_name(status: int, character: str | None = None) -> str:
    """Name of a fighter status kind.  Common ids (< 480) need no character; a fighter's own ids
    (>= 480) are looked up for ``character`` and fall back to ``status_<n>``."""
    s = int(status)
    t = _table()
    if s < FIGHTER_STATUS_BASE:
        return t["status_common"].get(str(s), f"status_{s}")
    if character:
        own = t["status_fighter"].get(character) or t["status_fighter"].get(STATUS_BASE.get(character, ""), {})
        name = own.get(str(s))
        if name:
            return name
    return f"status_{s}"


#: every value :func:`status_group` can return; the same group means the same thing for every
#: character (a fighter's own up-special follow-ups are ``special_hi`` like the common 478)
STATUS_GROUPS = ("idle", "move", "jump", "fall", "helpless", "landing", "shield", "shield_break", "dodge",
                 "air_dodge", "attack", "smash", "attack_air", "special_n", "special_s", "special_hi",
                 "special_lw", "special", "final", "grab", "throw", "grabbed", "hitstun", "tumble", "down",
                 "tech", "ledge", "ko", "taunt", "other")

_SPECIAL = re.compile(r"(?:^|_)special_(?:air_|ground_)?(n|s|hi|lw)(?:_|\d|$)")


def status_group(status: int, character: str | None = None) -> str:
    """A coarse, character-independent group of a status (see :data:`STATUS_GROUPS`).

    Common statuses (< 480) are the same id for every fighter, so up-B starts as 478 ``special_hi``
    for everyone; the ids from 480 up are each fighter's own (DK's 481 ``super_lift_wait``), and are
    grouped by their names (``special_hi_*`` -> ``special_hi``, ``final_*`` -> ``final``...).
    """
    s = int(status)
    if s >= FIGHTER_STATUS_BASE and not character:
        return "special"
    return _group_of(status_name(s, character), s >= FIGHTER_STATUS_BASE)


@lru_cache(maxsize=4096)
def _group_of(n: str, own: bool) -> str:
    if n in ("dead", "standby", "rebirth") or n.startswith("rebirth"):
        return "ko"
    m = _SPECIAL.search(n)
    if m:
        return "special_" + m.group(1)
    if "final" in n:
        return "final"
    if n in ("attack_air", "landing_attack_air") or "attack_air" in n:
        return "attack_air"
    if re.match(r"attack_(s4|hi4|lw4)", n):
        return "smash"
    if n.startswith("attack") or n in ("down_stand_attack", "cliff_attack", "slip_stand_attack"):
        return "attack"
    if n.startswith("guard") or (own and n.startswith("shield_guard")):
        return "shield"
    if own and n.startswith("rockbuster"):                 # Mega Man's buster: his jab / tilt / aerial gun
        return "attack"
    if own and n.startswith(("super_lift", "shoulder")):    # DK's cargo carry after a forward throw
        return "throw"
    if n.startswith(("shield_break", "furafura")):
        return "shield_break"
    if n in ("escape", "escape_f", "escape_b"):
        return "dodge"
    if n.startswith("escape_air"):
        return "air_dodge"
    if n.startswith("catch"):
        return "grab"
    if n.startswith("throw"):
        return "throw"
    if n.startswith(("capture", "thrown", "catched", "clung", "swallowed", "bitten", "shouldered", "koopa_dived",
                     "demon_dived", "bind")):
        return "grabbed"
    if n == "damage_fall" or n.startswith("damage_fly_roll"):
        return "tumble"
    if n.startswith(("damage", "saving_damage", "down_damage")):
        return "hitstun"
    if n.startswith("passive"):
        return "tech"
    if n.startswith(("down", "lay_down", "slip")):
        return "down"
    if n.startswith("cliff"):
        return "ledge"
    if n in ("fall_special", "landing_fall_special"):
        return "helpless"
    if n.startswith("landing"):
        return "landing"
    if n in ("jump_squat", "jump", "jump_aerial", "wall_jump") or n.startswith("jump"):
        return "jump"
    if n in ("fall", "fall_aerial", "fly", "pass"):
        return "fall"
    if n == "wait":
        return "idle"
    if n.startswith(("walk", "dash", "run", "turn", "squat", "ottotto")):
        return "move"
    if n in ("appeal", "smash_appeal"):
        return "taunt"
    if own:                                             # a fighter's own status that is none of the above
        return "special"
    return "other"


def hash40(text: str) -> int:
    """The game's Hash40 of a name: ``len << 32 | crc32``.  ``hash40('wait') == 0x47dee83e5``."""
    b = text.encode()
    return (len(b) << 32) | zlib.crc32(b)


#: animation (motion) names a policy is likely to meet, by Hash40; motion_kind values not in
#: here are reported as their hex hash
COMMON_MOTIONS = [
    "wait", "wait_2", "wait_3", "walk_slow", "walk_middle", "walk_fast", "walk_brake", "dash", "run", "run_brake",
    "turn", "turn_dash", "turn_run", "turn_run_brake", "jump_squat", "jump_f", "jump_b", "jump_aerial_f",
    "jump_aerial_b", "fall", "fall_f", "fall_b", "fall_aerial", "fall_aerial_f", "fall_aerial_b", "fall_special",
    "squat", "squat_wait", "squat_rv", "landing_light", "landing_heavy", "landing_fall_special",
    "landing_air_n", "landing_air_f", "landing_air_b", "landing_air_hi", "landing_air_lw",
    "guard_on", "guard", "guard_off", "guard_damage", "escape", "escape_f", "escape_b", "escape_air",
    "escape_air_slide", "attack_11", "attack_12", "attack_13", "attack_100", "attack_100_end", "attack_dash",
    "attack_s3_hi", "attack_s3_s", "attack_s3_lw", "attack_hi3", "attack_lw3", "attack_s4_hold", "attack_s4_s",
    "attack_s4_hi", "attack_s4_lw", "attack_hi4_hold", "attack_hi4", "attack_lw4_hold", "attack_lw4",
    "attack_air_n", "attack_air_f", "attack_air_b", "attack_air_hi", "attack_air_lw", "special_n",
    "special_air_n", "special_s", "special_air_s", "special_hi", "special_air_hi", "special_lw",
    "special_air_lw", "catch", "catch_dash", "catch_turn", "catch_wait", "catch_attack", "catch_cut",
    "throw_f", "throw_b", "throw_hi", "throw_lw", "capture_wait_hi", "capture_damage_hi", "capture_cut",
    "damage_hi_1", "damage_hi_2", "damage_hi_3", "damage_n_1", "damage_n_2", "damage_n_3", "damage_lw_1",
    "damage_lw_2", "damage_lw_3", "damage_air_1", "damage_air_2", "damage_air_3", "damage_fly_hi",
    "damage_fly_n", "damage_fly_lw", "damage_fly_top", "damage_fly_roll", "damage_fall", "down_bound_u",
    "down_bound_d", "down_wait_u", "down_wait_d", "down_stand_u", "down_stand_d", "down_forward_u",
    "down_back_u", "down_attack_u", "down_attack_d", "passive", "passive_stand_f", "passive_stand_b",
    "passive_wall", "passive_ceil", "cliff_catch", "cliff_wait", "cliff_climb_quick", "cliff_climb_slow",
    "cliff_attack_quick", "cliff_attack_slow", "cliff_escape_quick", "cliff_escape_slow", "cliff_jump_quick1",
    "cliff_jump_quick2", "cliff_jump_slow1", "cliff_jump_slow2", "furafura", "furafura_start_u",
    "shield_break_fly", "item_light_throw_f", "item_light_throw_b", "appeal_hi_l", "appeal_hi_r",
    "appeal_s_l", "appeal_s_r", "appeal_lw_l", "appeal_lw_r", "entry_l", "entry_r", "rebirth", "dead",
]
_MOTION = {hash40(n): n for n in COMMON_MOTIONS}


def motion_name(h: int) -> str:
    """Name of a motion (animation) Hash40 when it is a common one, else its hex hash."""
    return _MOTION.get(int(h), f"0x{int(h):x}")
