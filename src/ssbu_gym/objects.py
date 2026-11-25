"""Battle objects other than the two fighters: projectiles, items, and so on.

The game keeps every battle object in five pools (``BattleObjectManager``).  A
pool slot is read straight from the game's memory, like the extra block:

====  =====================  ===========================================
pool  category (id >> 28)    what it holds (checked live)
====  =====================  ===========================================
0     0                      fighters (skipped here)
1     1                      weapons: Mario's fireball, Samus's charge
                             shot, Pikachu's thunder jolt, Link's arrow, ...
2     2                      enemies (not seen in versus)
3     3                      stage gimmicks
4     4                      items, and thrown things such as Link's bombs
====  =====================  ===========================================

Per slot (all offsets from the slot start, verified against the game):

* ``+0x08`` u32 id (``category << 28 | index << 16``), free slots read ``0x50000000``;
* ``+0x0C`` u32 **kind**: which weapon or item it is.  It is stable per
  character (Mario's fireball is 21, Samus's charge shot 37, Pikachu's thunder
  jolt 77, ...), so the table below is per character;
* ``+0x10`` s64 owner **entry** for a weapon (0 = player 1, 1 = player 2).  For
  items it is not an owner: it is ignored here;
* ``+0x3A`` u8 active flag (4 when live);
* the module accessor at ``+0x20`` gives position (posture module) and status kind.

Positions are the same world coordinates as the fighters'.  Velocity is not
stored by the game in a place we read; :class:`ObjectTracker` derives it from
consecutive decisions.

This needs read access to the game's memory (same user, ``ptrace_scope`` 0 or
1 with the game as a child of the reader, or CAP_SYS_PTRACE).  The host does the
reading; a sandboxed policy only receives the resulting list.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field

from ssbu_gym.extra import extra_state as _es
from ssbu_gym.memory.memapi import ProcessMemory, find_game_pid, guest_image_base

FREE_ID = 0x50000000
POOL_WEAPON, POOL_ITEM = 1, 4
MAX_SLOTS_PER_POOL = 128

#: Names of weapon kinds (kind id -> name).  Only kinds whose behaviour was watched on the
#: real game are named; any other kind is reported as ``kind_<n>`` (the number is stable per
#: character).  Add to this table with ``examples/probe_objects.py``.
WEAPON_NAMES: dict[int, str] = {
    21: "mario_fireball",
}


#: AttackModule layout (found live, see docs/ENVIRONMENT.md): accessor + 0xA0 -> module;
#: module + 0x68 -> array of AttackData, 0x130 bytes each; in an element, +0x20 damage f32,
#: +0x24 size f32, +0x28 angle i32, +0x2C base-knockback growth i32, +0x30 fixed knockback i32,
#: +0x34 base knockback i32.  A hitbox is live when its +0x100 pointer is set (the game
#: allocates it while the hitbox is active and clears it when the hitbox ends).
ACC_ATTACK = 0xA0
ATTACK_ARRAY = 0x68
ATTACK_STRIDE = 0x130
ATTACK_SLOTS = 8


@dataclass
class Hitbox:
    slot: int
    damage: float
    size: float            # radius, world units
    angle: int
    kbg: int
    fkb: int
    bkb: int


@dataclass
class GameObject:
    pool: int
    id: int
    kind: int
    owner: int            # entry (0 / 1) for weapons, -1 when the pool has no owner
    x: float
    y: float
    status_kind: int
    status_flag: int
    hitboxes: list = field(default_factory=list)

    @property
    def category(self) -> int:
        return (self.id >> 28) & 0xF

    @property
    def key(self) -> tuple:
        return (self.pool, self.id, self.kind)

    @property
    def name(self) -> str:
        return WEAPON_NAMES.get(self.kind, f"kind_{self.kind}") if self.pool == POOL_WEAPON \
            else f"item_{self.kind}"


class ObjectReader:
    """Reads the live non-fighter battle objects from a running game."""

    def __init__(self, pid: int | None = None):
        self.pid = pid or find_game_pid()
        if self.pid is None:
            raise RuntimeError("no running game to read objects from")
        self.mem = ProcessMemory(self.pid)
        base = guest_image_base(self.pid)
        self._bom_global = base + (_es.G_BOM_GLOBAL - 0x7100000000)
        self.errors = 0

    def close(self) -> None:
        self.mem.close()

    def read(self) -> list[GameObject]:
        m = self.mem
        out: list[GameObject] = []
        bom = m.u64(self._bom_global)
        if not bom:
            return out
        for k in range(1, _es.BOM_POOLS):                    # pool 0 is the fighters
            pool = m.u64(bom + 8 * k)
            if not pool:
                continue
            count, arr = m.u32(pool + 0x18), m.u64(pool + 8)
            if not count or not arr or count > 0x1000:
                continue
            stride = _es.BOM_POOL_STRIDES[k]
            for j in range(min(count, MAX_SLOTS_PER_POOL)):
                slot = arr + stride * j
                head = m.read(slot, 0x40)
                if not head or len(head) < 0x40:
                    continue
                oid, kind = struct.unpack_from("<II", head, 8)
                owner = struct.unpack_from("<q", head, 0x10)[0]
                acc = struct.unpack_from("<Q", head, 0x20)[0]
                flag = head[0x3A]
                if oid == FREE_ID or flag <= 3 or not acc or not m.is_mapped(acc, 0x160):
                    continue
                posture = m.u64(acc + _es.ACC_POSTURE)
                raw = m.read(posture + _es.POSTURE_POS, 12) if posture else None
                if not raw or len(raw) != 12:
                    continue
                x, y, _ = struct.unpack("<3f", raw)
                if not (math.isfinite(x) and math.isfinite(y)):
                    continue
                status_mod = m.u64(acc + _es.ACC_STATUS)
                sk = m.u32(status_mod + _es.STATUS_KIND) if status_mod else None
                try:
                    hitboxes = self._hitboxes(acc)
                except Exception:                              # noqa: BLE001
                    hitboxes = []                              # never lose the object over its hitboxes
                    self.errors += 1
                out.append(GameObject(
                    pool=k, id=oid, kind=kind, owner=int(owner) if k == POOL_WEAPON else -1,
                    x=float(x), y=float(y), status_kind=int(sk) if sk is not None else -1,
                    status_flag=int(flag), hitboxes=hitboxes))
        return out


    def _hitboxes(self, acc: int) -> list[Hitbox]:
        """The live hitboxes of the battle object whose accessor is ``acc``."""
        m = self.mem
        module = m.u64(acc + ACC_ATTACK)
        block = m.u64(module + ATTACK_ARRAY) if module and m.is_mapped(module, 0x80) else None
        if not block or not m.is_mapped(block, ATTACK_STRIDE * ATTACK_SLOTS):
            return []
        raw = m.read(block, ATTACK_STRIDE * ATTACK_SLOTS)
        if not raw or len(raw) < ATTACK_STRIDE * ATTACK_SLOTS:
            return []
        out = []
        for i in range(ATTACK_SLOTS):
            e = i * ATTACK_STRIDE
            if not struct.unpack_from("<Q", raw, e + 0x100)[0]:
                continue
            dmg, size = struct.unpack_from("<ff", raw, e + 0x20)
            ang, kbg, fkb, bkb = struct.unpack_from("<4i", raw, e + 0x28)
            # an object without a real AttackModule reads as garbage here: keep sane values only
            if not (math.isfinite(dmg) and math.isfinite(size) and 0.0 <= dmg <= 200.0
                    and 0.0 <= size <= 100.0 and -1 <= ang <= 361) or (dmg == 0.0 and size == 0.0):
                continue
            out.append(Hitbox(i, float(dmg), float(size), ang, kbg, fkb, bkb))
        return out


@dataclass
class _Track:
    x: float
    y: float
    frame: int
    born: int
    vx: float = 0.0
    vy: float = 0.0


@dataclass
class ObjectTracker:
    """Adds velocity and age to objects between decisions."""

    max_jump: float = 40.0                 # a bigger move between decisions is a new object
    tracks: dict = field(default_factory=dict)

    def reset(self) -> None:
        self.tracks.clear()

    def update(self, objs: list[GameObject], frame: int) -> list[dict]:
        out, seen = [], {}
        for o in objs:
            t = self.tracks.get(o.key)
            if t is not None and frame > t.frame and math.hypot(o.x - t.x, o.y - t.y) <= self.max_jump:
                dt = frame - t.frame
                t = _Track(o.x, o.y, frame, t.born, (o.x - t.x) / dt, (o.y - t.y) / dt)
            elif t is not None and frame == t.frame:
                pass                                           # the same frame read twice
            else:
                t = _Track(o.x, o.y, frame, frame)
            seen[o.key] = t
            out.append({"pool": o.pool, "kind": o.kind, "name": o.name, "owner": o.owner,
                        "x": o.x, "y": o.y, "vx": t.vx, "vy": t.vy,
                        "age": frame - t.born, "status": o.status_kind,
                        "hitboxes": [{"damage": h.damage, "size": h.size, "angle": h.angle,
                                      "kbg": h.kbg, "fkb": h.fkb, "bkb": h.bkb} for h in o.hitboxes]})
        self.tracks = seen
        return out


def relative(items: list[dict], side: int, me: dict, limit: int = 16) -> list[dict]:
    """The list a policy sees: ``owner`` becomes ``"self"`` / ``"opponent"`` / ``"none"``,
    nearest to the policy's fighter first, at most ``limit`` entries."""
    res = []
    for it in items:
        d = dict(it)
        o = d["owner"]
        d["owner"] = "none" if o < 0 else ("self" if o == side else "opponent")
        d["dx"] = d["x"] - me["x"]
        d["dy"] = d["y"] - me["y"]
        res.append(d)
    res.sort(key=lambda d: d["dx"] ** 2 + d["dy"] ** 2)
    return res[:limit]
