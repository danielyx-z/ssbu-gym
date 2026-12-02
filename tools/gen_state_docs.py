"""Regenerate ``docs/STATES.md`` from the code.

    python tools/gen_state_docs.py            # write docs/STATES.md
    python tools/gen_state_docs.py --check    # exit 1 if the file is stale

Every table is built from the modules at run time (``state_schema``, ``gym_obs``,
``kinds``, ``rules``, ``stages``), so there is no second copy to keep in sync.
"""
from __future__ import annotations

import sys
from pathlib import Path

from ssbu_gym import kinds, rules, stages, state_schema
from ssbu_gym.env import gym_obs
from ssbu_gym.memory import schema

ROOT = Path(__file__).resolve().parents[1]
DOC_PATH = ROOT / "docs" / "STATES.md"


def _table(headers, rows) -> str:
    lines = ["| " + " | ".join(headers) + " |",
             "| " + " | ".join("---" for _ in headers) + " |"]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def _obs_rows():
    scalars = dict(gym_obs.SCALAR_FIELDS)
    relatives = dict(gym_obs.RELATIVE_FIELDS)
    families = dict(gym_obs.FAMILY_FLAGS)
    curated = {name: status_id for name, status_id in gym_obs.CURATED_ACTION_STATES}
    rows = []
    for index, name in enumerate(gym_obs.FEATURE_NAMES):
        field = name.split("_", 1)[1]
        if field.startswith("action_") and field not in scalars:
            which = field[len("action_"):]
            if which == "OTHER":
                meaning = "one-hot: OTHER (every other status id)"
            else:
                meaning = f"one-hot: {which} (id {curated[which]})"
            rows.append((index, name, "-", meaning))
        elif field in families:
            ids = ", ".join(str(i) for i in families[field])
            rows.append((index, name, "-", f"1.0 if action_state is one of {ids}"))
        else:
            divisor = scalars.get(field, relatives.get(field))
            if field == "distance":
                desc = "distance between the fighters (hypot(dx, dy))"
            else:
                desc = f"fighter field `{field}`"
                if field in ("vx", "vy"):
                    desc += " (units/second)"
            rows.append((index, name, f"{divisor:g}" if divisor else "-", desc))
    return rows


def _curated_rows():
    rows = [(i, name, status_id)
            for i, (name, status_id) in enumerate(gym_obs.CURATED_ACTION_STATES)]
    rows.append((gym_obs.OTHER_INDEX, "OTHER", "-"))
    return rows


def _family_rows():
    return [(name, ", ".join(str(i) for i in ids)) for name, ids in gym_obs.FAMILY_FLAGS]


def _common_rows():
    table = kinds._table()["status_common"]
    return [(i, kinds.status_name(i), kinds.status_group(i))
            for i in sorted(int(k) for k in table) if i < kinds.FIGHTER_STATUS_BASE]


def _character_rows(character):
    table = kinds._table()["status_fighter"]
    own = table.get(character)
    note = ""
    if own is None:
        base = kinds.STATUS_BASE.get(character)
        own = table.get(base, {})
        if base:
            note = f"No table of its own; the game reuses `{base}`'s table (`kinds.STATUS_BASE`)."
        else:
            note = "No character-specific status table in `data/kinds.json`."
    ids = sorted(int(k) for k in own if int(k) >= kinds.FIGHTER_STATUS_BASE)
    return [(i, kinds.status_name(i, character), kinds.status_group(i, character))
            for i in ids], note


def _stage_rows():
    rows = []
    for name, stage in stages.STAGES.items():
        rows.append((name, stage["floor_y"], stage["ledge_x"], stage["ledge_y"],
                     stage["spawn_x"], ", ".join(stage["platforms"]) or "-",
                     stage["hazards"]))
    return rows


def render() -> str:
    out = [
        "# SSBU state reference",
        "",
        "Generated from the code by `python tools/gen_state_docs.py`; do not edit by hand.",
        "`python tools/gen_state_docs.py --check` exits 1 when this file is stale.",
        "",
        "## Top-level state keys",
        "",
        _table(("key", "meaning"), state_schema.STATE.items()),
        "",
        "## Fighter fields",
        "",
        "Fields of `state[\"self\"]` and `state[\"opponent\"]` (the opponent has no controller fields).",
        "",
        _table(("field", "meaning"), state_schema.FIGHTER.items()),
        "",
        "## Projectile fields",
        "",
        "Entries of `state[\"projectiles\"]`, nearest first.",
        "",
        _table(("field", "meaning"), state_schema.PROJECTILE.items()),
        "",
        "## Hitbox fields",
        "",
        "Entries of a fighter's or projectile's `hitboxes` list.",
        "",
        _table(("field", "meaning"), state_schema.HITBOX.items()),
        "",
        "## Observation (`state[\"obs\"]`, 112 values)",
        "",
        "The ego fighter is first, then the opponent: `p1_*` is 56 values, `p2_*` the next 56.",
        "`normalize=False` (the default used by `duel.ego_state`) keeps the raw values; the",
        "divisor column is what `normalize=True` divides by. One-hots and family flags are already 0/1.",
        "",
        _table(("index", "name", "divisor", "meaning"), _obs_rows()),
        "",
        "## Curated action-state one-hot (32 values)",
        "",
        f"One-hot block of {gym_obs.ACTION_ONEHOT_SIZE} values per fighter: the ids below in this",
        "order, then `OTHER` (index 31) for every other status id.",
        "",
        _table(("index", "name", "status id"), _curated_rows()),
        "",
        "## Action-state family flags",
        "",
        "One 0/1 value per fighter, after the relative block. The ids are from `memory.status_kinds`.",
        "",
        _table(("flag", "1.0 when action_state is one of"), _family_rows()),
        "",
        "## Common action states (id < 480)",
        "",
        f"Ids below `kinds.FIGHTER_STATUS_BASE` ({kinds.FIGHTER_STATUS_BASE}) are the same for every fighter.",
        "",
        _table(("id", "name", "group"), _common_rows()),
        "",
        "## Character-specific action states (id >= 480)",
        "",
        "Only the fighters in `ssbu_gym.rules.CHARACTERS` are listed. Ids from 480 up are the",
        "fighter's own; `status_group` groups them by name.",
        "",
    ]
    for character in rules.CHARACTERS:
        rows, note = _character_rows(character)
        out += [f"### {character}", ""]
        if note:
            out += [note, ""]
        out += [_table(("id", "name", "group"), rows), ""]
    out += [
        "## Status groups",
        "",
        ", ".join(f"`{group}`" for group in kinds.STATUS_GROUPS),
        "",
        "## Stages",
        "",
        "Layouts known to `ssbu_gym.stages.STAGES`; world coordinates match the fighters' `x`/`y`.",
        "The live blast zones are in `state[\"blast\"]`; `memory.schema` has fallback constants",
        f"(`FD_BLAST_LEFT` {schema.FD_BLAST_LEFT}, `FD_BLAST_RIGHT` {schema.FD_BLAST_RIGHT},",
        f"`FD_BLAST_TOP` {schema.FD_BLAST_TOP}, `FD_BLAST_BOTTOM` {schema.FD_BLAST_BOTTOM})",
        "only for when the live bounds are unknown.",
        "",
        _table(("name", "floor_y", "ledge_x", "ledge_y", "spawn_x", "platforms", "hazards"),
               _stage_rows()),
        "",
        "## Units",
        "",
        "Fighter `vx`/`vy` are world units per **second**: `memory/gamestate.py` derives them as",
        "`(x - previous_x) / dt` with `dt` in seconds (game frames / 60), and the velocity limit",
        "in `gym_obs` is documented in units/second.",
        "",
        "Projectile `vx`/`vy` are world units per **game frame**: `objects.py` divides the",
        "position delta by the frame delta (`dt = frame - t.frame`), and",
        "`state_schema.PROJECTILE` says \"per game frame\".",
        "",
        "The two are therefore different units. The code states no conversion other than",
        f"`rules.GAME_FPS` = {rules.GAME_FPS} frames per second.",
        "",
    ]
    return "\n".join(out)


def check() -> bool:
    """True when ``docs/STATES.md`` is exactly what :func:`render` produces."""
    try:
        return DOC_PATH.read_text(encoding="utf-8") == render()
    except FileNotFoundError:
        return False


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--check" in argv:
        if not check():
            print(f"{DOC_PATH} is stale; run python tools/gen_state_docs.py", file=sys.stderr)
            return 1
        print(f"{DOC_PATH} is up to date")
        return 0
    text = render()
    DOC_PATH.parent.mkdir(parents=True, exist_ok=True)
    DOC_PATH.write_text(text, encoding="utf-8")
    print(f"wrote {DOC_PATH} ({len(text.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
