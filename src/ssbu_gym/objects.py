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

from ssbu_gym import kinds as _kinds
from ssbu_gym.extra import extra_state as _es
from ssbu_gym.memory.memapi import ProcessMemory, find_game_pid, guest_image_base

FREE_ID = 0x50000000
POOL_FIGHTER, POOL_WEAPON, POOL_ENEMY, POOL_GIMMICK, POOL_ITEM = 0, 1, 2, 3, 4
MAX_SLOTS_PER_POOL = 128
CATEGORY = {POOL_WEAPON: "weapon", POOL_ENEMY: "enemy", POOL_GIMMICK: "stage", POOL_ITEM: "item"}

#: Weapon names come from the game's own table (``ssbu_gym.kinds``, 614 kinds): ``mario_fireball``,
#: ``samus_cshot``, ``link_bowarrow``, ``robot_gyro``.  Some weapons are props a fighter holds
#: (``ganon_sword``, ``link_bow``) rather than things that fly; they have no hitbox of their own.
#: This dict overrides the table (kept for compatibility; empty by default).
WEAPON_NAMES: dict[int, str] = {}

#: StopModule (accessor + 0x90): +0x10 u32 hitlag frames left (``get_hit_stop_real_frame``).
#: MotionModule (accessor + 0x88): +0x68 Hash40 motion kind, +0x70 f32 frame, +0x7C f32 rate,
#: end frame as the ``0x49c140`` getter computes it (see extra_state._read_motion).
ACC_MOTION, ACC_STOP = 0x88, 0x90


#: Values read from the fighter's modules, offsets from the game's own getters and checked live (2026-12-02).
#: WorkModule (accessor + 0x50): +0x18 -> work kinds; kind 0: floats at +0x10 (4 bytes each), ints at +0x20 (8 bytes each).
#: Ids are the game's FIGHTER_*_WORK_ID_* constants (skyline-smash lua_const.rs).
ACC_WORK, ACC_HIT = 0x50, 0xB0
FLOAT_SHIELD, FLOAT_SHIELD_MAX, FLOAT_HITSTUN = 0x6, 0x8, 0x13
INT_LEDGE_GRABS = 0xAB
#: character -> {resource name: ("i" int / "f" float, work id)}; only values seen to behave on the real game
RESOURCES = {
    "donkey": {"punch_charge": ("i", 0xBE)},                 # 0..110, 1 per frame of wind-up
    "samus": {"charge_shot": ("i", 0xBE)},                   # 0..112
    "sheik": {"needles": ("i", 0xBD)},                       # 0..6
    "robot": {"laser_energy": ("f", 0x4C), "booster_fuel": ("f", 0x4E)},   # fuel 160 = full
    "cloud": {"limit_gauge": ("f", 0x4C)},
}
#: state["..."]["hit_status"]: HitModule::get_total_status
HIT_NORMAL, HIT_INVINCIBLE, HIT_INTANGIBLE, HIT_OFF = 0, 1, 2, 3

#: AttackModule layout (found live, see docs/ENVIRONMENT.md): accessor + 0xA0 -> module;
#: module + 0x68 -> array of AttackData, 0x130 bytes each; in an element, +0x20 damage f32,
#: +0x24 size f32, +0x28 angle i32, +0x2C base-knockback growth i32, +0x30 fixed knockback i32,
#: +0x34 base knockback i32.  A hitbox is live when its +0x100 pointer is set (the game
#: allocates it while the hitbox is active and clears it when the hitbox ends).
ACC_ATTACK = 0xA0
ATTACK_ARRAY = 0x68
ATTACK_STRIDE = 0x130
ATTACK_SLOTS = 8
#: the live hitbox object (AttackData + 0x100): +0x10 f32 x, y, z of the hitbox centre in world
#: coordinates (checked live: Mario's jab at -30/-27/-24 with Mario at -36; a fireball's centre
#: equals the fireball's position), +0x40..+0x54 the box it swept since the last frame
LIVE_CENTER = 0x10


@dataclass
class Hitbox:
    slot: int
    damage: float
    size: float            # radius, world units
    angle: int
    kbg: int
    fkb: int
    bkb: int
    x: float = float("nan")  # centre in world coordinates (nan when the game has not placed it)
    y: float = float("nan")

    def as_dict(self, fx: float = 0.0, fy: float = 0.0) -> dict:
        x = self.x if math.isfinite(self.x) else fx
        y = self.y if math.isfinite(self.y) else fy
        return {"id": self.slot, "damage": self.damage, "size": self.size, "angle": self.angle,
                "kbg": self.kbg, "fkb": self.fkb, "bkb": self.bkb, "x": x, "y": y}


@dataclass
class FighterExtra:
    """What the fighter block does not carry: live hitboxes, hitlag, animation."""
    entry: int
    hitboxes: list = field(default_factory=list)
    hitlag: int = 0
    motion: int = 0                 # Hash40 of the animation
    motion_frame: float = 0.0
    motion_end: float = -1.0        # last frame of the animation (-1 unknown)
    motion_rate: float = 1.0
    shield_hp: float = 50.0
    shield_max: float = 50.0
    hitstun_frames: float = 0.0
    hit_status: int = 0
    ledge_grabs: int = 0
    work: dict = field(default_factory=dict)       # ("i"/"f", id) -> value, for the ids in RESOURCES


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
    def id_category(self) -> int:
        return (self.id >> 28) & 0xF

    @property
    def key(self) -> tuple:
        return (self.pool, self.id, self.kind)

    @property
    def name(self) -> str:
        if self.pool == POOL_WEAPON:
            return WEAPON_NAMES.get(self.kind) or _kinds.weapon_name(self.kind)
        if self.pool == POOL_ITEM:
            return _kinds.item_name(self.kind)
        return f"{CATEGORY.get(self.pool, 'pool%d' % self.pool)}_{self.kind}"

    @property
    def category(self) -> str:
        return CATEGORY.get(self.pool, f"pool{self.pool}")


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

    def read_fighters(self) -> dict[int, FighterExtra]:
        """Per fighter entry (0 = player 1): live hitboxes, hitlag frames and animation."""
        m = self.mem
        out: dict[int, FighterExtra] = {}
        bom = m.u64(self._bom_global)
        pool = m.u64(bom) if bom else 0
        if not pool:
            return out
        count, arr = m.u32(pool + 0x18), m.u64(pool + 8)
        if not count or not arr or count > 0x1000:
            return out
        for j in range(min(count, 8)):
            head = m.read(arr + _es.BOM_POOL_STRIDES[0] * j, 0x40)
            if not head or len(head) < 0x40:
                continue
            oid = struct.unpack_from("<I", head, 8)[0]
            entry = struct.unpack_from("<q", head, 0x10)[0]
            acc = struct.unpack_from("<Q", head, 0x20)[0]
            if oid == FREE_ID or head[0x3A] <= 3 or not 0 <= entry < 8 or not acc or not m.is_mapped(acc, 0x160):
                continue
            fx = FighterExtra(entry=int(entry))
            try:
                fx.hitboxes = self._hitboxes(acc)
            except Exception:                                  # noqa: BLE001
                self.errors += 1
            stop = m.u64(acc + ACC_STOP)
            if stop:
                v = m.u32(stop + 0x10)
                fx.hitlag = int(v) if v is not None and v < 1000 else 0
            mot = m.u64(acc + ACC_MOTION)
            if mot:
                fx.motion = int(m.u64(mot + 0x68) or 0)
                fr, rate = m.f32(mot + 0x70), m.f32(mot + 0x7C)
                fx.motion_frame = float(fr) if fr is not None and math.isfinite(fr) else 0.0
                fx.motion_rate = float(rate) if rate is not None and math.isfinite(rate) else 1.0
                end = None
                if m.u8(mot + 0x239):
                    if m.u64(mot + 0x10):
                        end = m.f32(mot + 0x8C)
                elif m.u8(mot + 0x250) or m.u8(mot + 0x252):
                    end = m.f32(mot + 0x228)
                if end is not None and math.isfinite(end) and 0 <= end < 10000:
                    fx.motion_end = float(int(end))
            try:
                self._values(acc, fx)
            except Exception:                                  # noqa: BLE001
                self.errors += 1
            out.setdefault(fx.entry, fx)
        return out

    def _values(self, acc: int, fx: FighterExtra) -> None:
        m = self.mem

        def number(v, default):
            return default if v is None or not math.isfinite(v) or abs(v) > 100000 else v

        work = m.u64(acc + ACC_WORK)
        kinds = m.u64(work + 0x18) if work else None
        kind0 = m.u64(kinds) if kinds else None
        if kind0:
            floats, ints = m.u64(kind0 + 0x10), m.u64(kind0 + 0x20)
            if floats:
                fx.shield_hp = number(m.f32(floats + 4 * FLOAT_SHIELD), fx.shield_hp)
                fx.shield_max = number(m.f32(floats + 4 * FLOAT_SHIELD_MAX), fx.shield_max)
                fx.hitstun_frames = number(m.f32(floats + 4 * FLOAT_HITSTUN), 0.0)
            if ints:
                fx.ledge_grabs = int(number(m.i32(ints + 8 * INT_LEDGE_GRABS), 0))
            for table in RESOURCES.values():       # the reader does not know the character: read every listed id
                for key in table.values():
                    base = ints if key[0] == "i" else floats
                    if base:
                        v = m.i32(base + 8 * key[1]) if key[0] == "i" else m.f32(base + 4 * key[1])
                        fx.work[key] = number(v, 0)
        hit = m.u64(acc + ACC_HIT)
        status = m.u64(hit + 0x60) if hit else None
        if status:
            a, b = m.i32(status + 0x1C), m.i32(status + 0x20)
            if a is not None and b is not None and 0 <= b <= 3:
                fx.hit_status = max(a, b, 0)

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
            live = struct.unpack_from("<Q", raw, e + 0x100)[0]
            if not live:
                continue
            dmg, size = struct.unpack_from("<ff", raw, e + 0x20)
            ang, kbg, fkb, bkb = struct.unpack_from("<4i", raw, e + 0x28)
            # an object without a real AttackModule reads as garbage here: keep sane values only
            if not (math.isfinite(dmg) and math.isfinite(size) and 0.0 <= dmg <= 200.0
                    and 0.0 <= size <= 100.0 and -1 <= ang <= 361) or (dmg == 0.0 and size == 0.0):
                continue
            hx = hy = float("nan")
            c = m.read(live + LIVE_CENTER, 8) if m.is_mapped(live, 0x20) else None
            if c and len(c) == 8:
                cx, cy = struct.unpack("<2f", c)
                if math.isfinite(cx) and math.isfinite(cy) and abs(cx) < 1000 and abs(cy) < 1000:
                    hx, hy = float(cx), float(cy)
            out.append(Hitbox(i, float(dmg), float(size), ang, kbg, fkb, bkb, hx, hy))
        return out


@dataclass
class _Track:
    x: float
    y: float
    frame: int
    born: int
    vx: float = 0.0
    vy: float = 0.0
    owner: int = -1
    owner_source: str = "none"


def infer_owner(o: GameObject, fighters: list | None, characters: tuple | None) -> tuple[int, str]:
    """(entry, how) of the fighter an object belongs to.

    * weapon with a player entry in its slot: that entry (``"game"``);
    * a fighter-made item (``linkbomb``) or a weapon without a usable entry: the one player whose
      character makes that kind (``"character"``); in a mirror match the fighter nearest to where it
      appeared (``"nearest"``);
    * an item no single character makes (``explosionbomb``): the env plays with items off, so it
      came from a fighter's move: the fighter nearest to where it appeared (``"nearest"``);
    * stage objects and enemies: -1 (``"none"``).
    """
    if o.pool == POOL_WEAPON and o.owner in (0, 1):
        return o.owner, "game"
    if o.pool == POOL_WEAPON:
        makers = [c for c in [_kinds.weapon_character(o.kind)] if c]
    elif o.pool == POOL_ITEM:
        makers = _kinds.item_characters(o.kind)
    else:
        makers = []
    if not makers:
        if o.pool == POOL_ITEM and fighters and len(fighters) >= 2:
            d = [math.hypot(o.x - f[0], o.y - f[1]) for f in fighters[:2]]
            return (0 if d[0] <= d[1] else 1), "nearest"
        return -1, "none"
    sides = [s for s in (0, 1) if characters and characters[s] in makers]
    if len(sides) == 1:
        return sides[0], "character"
    if fighters and len(fighters) >= 2 and (len(sides) == 2 or not characters or not any(characters)):
        d = [math.hypot(o.x - f[0], o.y - f[1]) for f in fighters[:2]]
        return (0 if d[0] <= d[1] else 1), "nearest"
    return -1, "none"


@dataclass
class ObjectTracker:
    """Adds velocity, age and (for items) an owner to objects between decisions."""

    max_jump: float = 40.0                 # a bigger move between decisions is a new object
    tracks: dict = field(default_factory=dict)

    def reset(self) -> None:
        self.tracks.clear()

    def update(self, objs: list[GameObject], frame: int, fighters: list | None = None,
               characters: tuple | None = None) -> list[dict]:
        """``fighters``: [(x, y), (x, y)] of players 1 and 2; ``characters``: their internal names."""
        out, seen = [], {}
        for o in objs:
            t = self.tracks.get(o.key)
            if t is not None and frame > t.frame and math.hypot(o.x - t.x, o.y - t.y) <= self.max_jump:
                dt = frame - t.frame
                t = _Track(o.x, o.y, frame, t.born, (o.x - t.x) / dt, (o.y - t.y) / dt, t.owner, t.owner_source)
            elif t is not None and frame == t.frame:
                pass                                           # the same frame read twice
            else:
                owner, how = infer_owner(o, fighters, characters)   # decided once, where it appeared
                t = _Track(o.x, o.y, frame, frame, owner=owner, owner_source=how)
            if o.pool == POOL_WEAPON and o.owner in (0, 1):
                t.owner, t.owner_source = o.owner, "game"
            seen[o.key] = t
            out.append({"pool": o.pool, "category": o.category, "kind": o.kind, "name": o.name,
                        "owner": t.owner, "owner_source": t.owner_source,
                        "x": o.x, "y": o.y, "vx": t.vx, "vy": t.vy,
                        "age": frame - t.born, "status": o.status_kind,
                        "hitboxes": [h.as_dict(o.x, o.y) for h in o.hitboxes]})
        self.tracks = seen
        return out


def fighter_extra_dict(fx: FighterExtra | None, character: str | None, fx_pos: tuple) -> dict:
    """The per-fighter fields that come from the object reader (resting values without one)."""
    hitboxes = [h.as_dict(*fx_pos) for h in fx.hitboxes] if fx else []
    fx = fx or FighterExtra(entry=0)
    return {"hitboxes": hitboxes, "hitlag": int(fx.hitlag),
            "motion": _kinds.motion_name(fx.motion) if fx.motion else "", "motion_frame": float(fx.motion_frame),
            "motion_end": float(fx.motion_end), "shield_hp": float(fx.shield_hp), "shield_max": float(fx.shield_max),
            "hitstun_frames": float(fx.hitstun_frames), "hit_status": int(fx.hit_status),
            "ledge_grabs": int(fx.ledge_grabs),
            "resources": {name: float(fx.work.get(key, 0)) for name, key in RESOURCES.get(character or "", {}).items()}}


def relative(items: list[dict], side: int, me: dict, limit: int = 32) -> list[dict]:
    """The list a policy sees: ``owner`` becomes ``"self"`` / ``"opponent"`` / ``"none"``,
    nearest to the policy's fighter first, at most ``limit`` entries."""
    res = []
    for it in items:
        d = dict(it)
        o = d["owner"]
        d["owner"] = "none" if o not in (0, 1) else ("self" if o == side else "opponent")
        d["dx"] = d["x"] - me["x"]
        d["dy"] = d["y"] - me["y"]
        res.append(d)
    res.sort(key=lambda d: d["dx"] ** 2 + d["dy"] ** 2)
    return res[:limit]
