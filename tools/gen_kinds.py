"""Regenerate ``src/ssbu_gym/data/kinds.json`` from skyline-smash's ``lua_const.rs``.

    curl -sfLO https://raw.githubusercontent.com/ultimate-research/skyline-smash/master/src/lua_const.rs
    python tools/gen_kinds.py lua_const.rs

skyline-smash (MIT, ultimate-research) lists the game's own constants.  Only the numbers and
names are taken: fighter kinds, weapon kinds, item kinds, the common fighter status kinds and
each fighter's own status kinds.  Every id the env has met live agrees with the table
(fireball 21, charge shot 37, thunder jolt 77, Link's bomb item 120, ledge 117/118, dead 181,
up-special 478, shield 27/28, ...).
"""
import json
import os
import re
import sys

MARKERS = re.compile(r"^(NONE|NUM|MAX|TERM|PREV|ALL|RANDOM|TABLE_EX_START|TABLE_EX_TERM|.*_(HEAD|TAIL|NUM|TERM))$")

#: items a fighter's own moves make -> the fighters that can make them (lowercase internal names)
FIGHTER_ITEMS = {
    "diddypeanuts": ["diddy"], "linkbomb": ["link"], "linkarrow": ["link"], "peachdaikon": ["peach"],
    "daisydaikon": ["daisy"], "robotgyro": ["robot"], "toonlinkbomb": ["toonlink"],
    "younglinkbomb": ["younglink"], "wariobike": ["wario"], "wariobikea": ["wario"], "wariobikeb": ["wario"],
    "wariobikec": ["wario"], "wariobiked": ["wario"], "wariobikee": ["wario"], "book": ["reflet"],
    "thundersword": ["reflet"], "pacmancherry": ["pacman"], "pacmanstrawberry": ["pacman"],
    "pacmanorange": ["pacman"], "pacmanapple": ["pacman"], "pacmanmelon": ["pacman"], "pacmanboss": ["pacman"],
    "pacmanbell": ["pacman"], "pacmankey": ["pacman"], "poweresa": ["pacman"], "metalblade": ["rockman"],
    "wiifitball": ["wiifit"], "log": ["murabito", "shizue"], "wood": ["murabito", "shizue"],
    "murabitofruit": ["murabito", "shizue"], "doll": ["murabito", "shizue"], "mechakoopa": ["koopajr"],
    "kroolcrown": ["krool"], "snakegrenade": ["snake"], "snakecbox": ["snake"],
    "simonholywater": ["simon"], "richterholywater": ["richter"], "buddybomb": ["buddy"],
    "pickelobject": ["pickel"], "pickelbomb": ["pickel"],
}


def table(src: str, prefix: str, limit: int = 0x10000) -> dict:
    out = {}
    for name, val in re.findall(r"\n\s*" + prefix + r"([A-Z0-9_]+): (0x[0-9A-Fa-f]+|\d+),", src):
        v = int(val, 0)
        if v >= limit or MARKERS.search(name):
            continue
        out.setdefault(v, name.lower())
    return dict(sorted(out.items()))


def main(path: str) -> None:
    src = open(path).read()
    fighters = table(src, "FIGHTER_KIND_", 0x100)
    weapons = table(src, "WEAPON_KIND_")
    items = {k: v for k, v in table(src, "ITEM_KIND_").items() if not v.startswith("for_duet_")}
    common = table(src, "FIGHTER_STATUS_KIND_", 0x1E0)
    own = {}
    for fname in fighters.values():
        t = table(src, f"FIGHTER_{fname.upper()}_STATUS_KIND_", 0x400)
        t = {k: v for k, v in t.items() if k >= 0x1E0}       # the per-fighter range starts at 0x1E0
        if t:
            own[fname] = t
    weapon_owner = {}
    for k, w in weapons.items():                               # mario_fireball -> mario
        head = w.split("_")[0]
        if head in fighters.values():
            weapon_owner[k] = head
    doc = {
        "source": "skyline-smash src/lua_const.rs (MIT, ultimate-research); numbers and names only",
        "fighter": {str(k): v for k, v in fighters.items()},
        "weapon": {str(k): v for k, v in weapons.items()},
        "weapon_character": {str(k): v for k, v in weapon_owner.items()},
        "item": {str(k): v for k, v in items.items()},
        "item_characters": {str(k): FIGHTER_ITEMS[v] for k, v in items.items() if v in FIGHTER_ITEMS},
        "status_common": {str(k): v for k, v in common.items()},
        "status_fighter": {f: {str(k): v for k, v in t.items()} for f, t in sorted(own.items())},
    }
    out = os.path.join(os.path.dirname(__file__), "..", "src", "ssbu_gym", "data", "kinds.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        json.dump(doc, f, indent=0, sort_keys=False)
    print(f"wrote {out}: {len(fighters)} fighters, {len(weapons)} weapons, {len(items)} items, "
          f"{len(common)} common statuses, {sum(map(len, own.values()))} fighter statuses over {len(own)} fighters")


if __name__ == "__main__":
    main(sys.argv[1])
