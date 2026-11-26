"""Shared field layout for the SSBU state bridge.

reader.py writes this block, verify_gui.py and probe.py read it.  It lives in
POSIX shared memory (/dev/shm/ssbu_state.bin) as a plain mmap-able file, so a
reader maps it once and reads the latest frame with no copies and no locks.

Concurrency model: single writer, many readers, no locks.
  * the writer publishes `seq` as an ODD value, writes the body, then bumps
    `seq` to the next EVEN value.
  * a reader that sees an odd `seq` (or a changed `seq` across its read) knows
    it raced and retries.  Every field is a plain little-endian scalar at a
    fixed offset, so a torn read is always detectable.

Change VERSION when the layout changes; readers refuse a mismatched version.
"""

from __future__ import annotations

import mmap
import os
import struct

MAGIC = b"SSBU"
VERSION = 7

SHM_PATH = "/dev/shm/ssbu_state.bin"
MAX_FIGHTERS = 2          # we only care about player 0 and 1

# ---- header -------------------------------------------------------------
# magic, version, n_fighters, seq, ts_ns, fps, reader_pid, fight_on,
# match_state, blast_left, blast_right, blast_top, blast_bottom,
# stage_id, game_frame, flags, pad, pad, pad
HEADER_FIELDS = [
    ("magic",         "4s"),
    ("version",       "I"),
    ("n_fighters",    "I"),
    ("seq",           "I"),
    ("ts_ns",         "Q"),
    ("fps",           "f"),
    ("reader_pid",    "I"),
    ("fight_on",      "I"),
    ("match_state",   "I"),
    ("blast_left",    "f"),
    ("blast_right",   "f"),
    ("blast_top",     "f"),
    ("blast_bottom",  "f"),
    ("stage_id",      "i"),
    ("game_frame",    "I"),
    ("flags",         "I"),
    ("pad0",          "I"),
    ("pad1",          "I"),
    ("pad2",          "I"),
]
HEADER_NAMES = [name for name, _fmt in HEADER_FIELDS]
HEADER_FMT = "<" + "".join(fmt for _name, fmt in HEADER_FIELDS)
HEADER_SIZE = 80
SEQ_OFFSET = 12
TS_OFFSET = 16
FPS_OFFSET = 24
FIGHT_OFFSET = 32
NFIGHTERS_OFFSET = 8
MATCH_STATE_OFFSET = 36
BLAST_OFFSET = 40         # float32 left, right, top, bottom
STAGE_ID_OFFSET = 56
GAME_FRAME_OFFSET = 60
FLAGS_OFFSET = 64

#: header.flags bits
HEADER_FLAG_STAGE_ID = 1 << 0        # stage_id was read this frame
HEADER_FLAG_CONTROL_LAYOUT = 1 << 1  # the ControlModule virtual getters were resolved

# ---- one fighter --------------------------------------------------------
# 32 slots x 4 bytes = 128 bytes (CONTRACTS.md v7).
# FIELDS[i] is exactly the i-th value in FIGHTER_FMT.
FIELDS = [
    # (name,           dtype,     description)
    ("entry_id",        "int32",   "player slot 0..7"),
    ("kind",            "int32",   "fighter kind (Mario = 0, Donkey Kong = 1)"),
    ("stock",           "int32",   "remaining stocks (u32 at record+0xD8, stored signed)"),
    ("damage",          "float32", "damage percent shown on the HUD"),
    ("x",               "float32", "world position x"),
    ("y",               "float32", "world position y"),
    ("facing",          "float32", "facing direction (+1 right / -1 left)"),
    ("action_state",    "int32",   "fighter status kind"),
    ("action_frame",    "float32", "frames into the current action"),
    ("on_ground",       "int32",   "1 when standing on a surface"),
    ("is_actionable",   "int32",   "1 when the game's transition terms allow an action"),
    ("jumps_left",      "int32",   "air jumps remaining"),
    ("vx",              "float32", "velocity x (derived from position)"),
    ("vy",              "float32", "velocity y (derived from position)"),
    ("dist_to_blast",   "float32", "closest distance to any blast zone"),
    ("dx",              "float32", "opponent x - self x"),
    ("dy",              "float32", "opponent y - self y"),
    ("facing_rel",      "int32",   "+1 opponent in front, -1 behind, 0 unknown"),
    ("is_cpu",          "int32",   "1 when the record says CPU (record+0x92)"),
    ("is_on_rebirth",   "int32",   "1 while on the revival platform (record+0x38C)"),
    ("shield",          "int32",   "1 while in a GUARD status (v1, derived)"),
    ("shield_size",     "float32", "shield size (0 until a source is known)"),
    ("is_enable_cancel", "int32",  "CancelModule::is_enable_cancel (module+0x1C)"),
    ("hitstun",         "int32",   "1 while in a DAMAGE reaction status (derived)"),
    ("buttons",         "uint32",  "raw ControlModule button bitmask"),
    ("stick_x",         "float32", "left stick x [-1, 1]"),
    ("stick_y",         "float32", "left stick y [-1, 1]"),
    ("trigger",         "float32", "analog trigger/shoulder value [0, 1]"),
    ("cstick_x",        "float32", "C-stick x [-1, 1]"),
    ("cstick_y",        "float32", "C-stick y [-1, 1]"),
    ("raw_flags",       "uint32",  "bit i = field i was readable this frame"),
    ("pad",             "uint32",  "padding"),
]

FIELD_NAMES = [f[0] for f in FIELDS]
FIELD_INDEX = {name: i for i, name in enumerate(FIELD_NAMES)}
RAW_FLAGS_INDEX = FIELD_INDEX["raw_flags"]
PAD_INDEX = FIELD_INDEX["pad"]
FIGHTER_WORDS = len(FIELDS)
FIGHTER_SIZE = FIGHTER_WORDS * 4

_TYPE_CODE = {"int32": "i", "uint32": "I", "float32": "f"}
FIGHTER_FMT = "<" + "".join(_TYPE_CODE[dtype] for _name, dtype, _desc in FIELDS)

BLOCK_SIZE = HEADER_SIZE + FIGHTER_SIZE * MAX_FIGHTERS

_HEADER = struct.Struct(HEADER_FMT)
_FIGHTER = struct.Struct(FIGHTER_FMT)

assert len(FIELDS) == 32, len(FIELDS)
assert _HEADER.size == HEADER_SIZE, _HEADER.size
assert _FIGHTER.size == FIGHTER_SIZE, _FIGHTER.size
assert BLOCK_SIZE == 336, BLOCK_SIZE

# ---- canonical button order ---------------------------------------------
# CONTRACTS.md: A B X Y L R ZL ZR PLUS MINUS DPAD_L DPAD_R.
# The bit positions are the game's own ControlModule mask, proven by the
# check_button table the game reads at guest 0x4538fec (lua_bind
# ControlModule__check_button_trigger_impl: mask & s_button_bits[id]):
#   0 A=0x1, 1 B=0x2, 2 X=0x4, 3 Y=0x8, 4 L=0x20, 5 R=0x400,
#   6 ZL=0x1000, 7 ZR=0x2000, 8 PLUS=0x4000, 9 MINUS=0x10,
#   10 DPAD_L=0x40, 11 DPAD_R=0x80
BUTTON_ORDER = ("A", "B", "X", "Y", "L", "R", "ZL", "ZR",
                "PLUS", "MINUS", "DPAD_L", "DPAD_R")
BUTTON_BITS = {
    "A": 0x0001, "B": 0x0002, "X": 0x0004, "Y": 0x0008,
    "L": 0x0020, "R": 0x0400, "ZL": 0x1000, "ZR": 0x2000,
    "PLUS": 0x4000, "MINUS": 0x0010, "DPAD_L": 0x0040, "DPAD_R": 0x0080,
}
BUTTON_MASKS = tuple(BUTTON_BITS[n] for n in BUTTON_ORDER)


def decode_buttons(mask: int) -> tuple[int, ...]:
    """Raw ControlModule bitmask -> 12 ints in BUTTON_ORDER."""
    mask = int(mask or 0) & 0xFFFFFFFF
    return tuple(1 if mask & bit else 0 for bit in BUTTON_MASKS)


def buttons_pressed(mask: int) -> list[str]:
    """Names of the buttons set in a raw ControlModule bitmask."""
    mask = int(mask or 0) & 0xFFFFFFFF
    return [name for name in BUTTON_ORDER if mask & BUTTON_BITS[name]]


def encode_buttons(names) -> int:
    """Canonical button names (or a 12-element 0/1 vector) -> raw mask."""
    mask = 0
    if isinstance(names, dict):
        for name, on in names.items():
            if on and name in BUTTON_BITS:
                mask |= BUTTON_BITS[name]
        return mask
    for i, item in enumerate(names):
        if isinstance(item, str):
            if item in BUTTON_BITS:
                mask |= BUTTON_BITS[item]
        elif item and i < len(BUTTON_ORDER):
            mask |= BUTTON_MASKS[i]
    return mask


# ---- match_state enum ---------------------------------------------------
class MatchState:
    MENU      = 0
    IN_MATCH  = 1
    RESULTS   = 2


# ---- blast zone fallback (only used before the live bounds are known) ----
# The live bounds are read from the game's camera manager (see gamestate.py);
# these constants are a last resort so the value is never NaN.
FD_BLAST_LEFT   = -240.0
FD_BLAST_RIGHT  =  240.0
FD_BLAST_TOP    =  180.0
FD_BLAST_BOTTOM = -140.0

def dist_to_blastzone(x: float, y: float, bounds=None) -> float:
    """Closest distance to any blast zone boundary.

    `bounds` is (left, right, top, bottom) read live from the game's camera
    manager.  Falls back to the Final Destination constants when unknown.
    """
    left, right, top, bottom = bounds if bounds else (
        FD_BLAST_LEFT, FD_BLAST_RIGHT, FD_BLAST_TOP, FD_BLAST_BOTTOM)
    dx = min(x - left, right - x)
    dy = min(y - bottom, top - y)
    return max(0.0, min(dx, dy))


# ---- header helpers -----------------------------------------------------
def pack_header(n_fighters: int, seq: int, ts_ns: int, fps: float,
                reader_pid: int, fight_on: int, match_state: int,
                bounds=None, stage_id: int = 0, game_frame: int = 0,
                flags: int = 0) -> bytes:
    left, right, top, bottom = bounds if bounds else (0.0, 0.0, 0.0, 0.0)
    return _HEADER.pack(MAGIC, VERSION, n_fighters, seq, ts_ns, fps,
                        reader_pid, fight_on, match_state,
                        left, right, top, bottom, int(stage_id), int(game_frame),
                        int(flags) & 0xFFFFFFFF, 0, 0, 0)


def unpack_header(buf) -> dict:
    vals = _HEADER.unpack_from(buf, 0)
    return dict(zip(HEADER_NAMES, vals))


# ---- fighter helpers ----------------------------------------------------
_INT32_MIN, _INT32_MAX = -2 ** 31, 2 ** 31 - 1


def _coerce(dtype: str, value):
    """Keep a live value inside what the shared layout can hold."""
    if value is None:
        return 0.0 if dtype == "float32" else 0
    if dtype == "float32":
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0
    try:
        iv = int(value)
    except (TypeError, ValueError):
        return 0
    if dtype == "uint32":
        return max(0, min(2 ** 32 - 1, iv))
    return max(_INT32_MIN, min(_INT32_MAX, iv))


def pack_fighter(values: dict, raw_flags: int | None = None) -> bytes:
    if raw_flags is None:
        raw_flags = values.get("raw_flags", 0)
    raw_flags = int(raw_flags or 0) & 0xFFFFFFFF
    row = []
    for name, dtype, _desc in FIELDS:
        if name == "raw_flags":
            row.append(raw_flags)
        elif name == "pad":
            row.append(0)
        else:
            row.append(_coerce(dtype, values.get(name)))
    return _FIGHTER.pack(*row)


def unpack_fighter(buf, index: int) -> dict:
    off = HEADER_SIZE + FIGHTER_SIZE * index
    vals = _FIGHTER.unpack_from(buf, off)
    return dict(zip(FIELD_NAMES, vals))


def fighter_offset(index: int) -> int:
    return HEADER_SIZE + FIGHTER_SIZE * index


# ---- mapping helpers ----------------------------------------------------
def open_writer(path: str = SHM_PATH):
    """Create/truncate the block and return a writable mmap."""
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o666)
    os.ftruncate(fd, BLOCK_SIZE)
    mm = mmap.mmap(fd, BLOCK_SIZE)
    os.close(fd)
    return mm


def open_reader(path: str = SHM_PATH):
    """Map the block read-only. Raises FileNotFoundError if reader.py never ran."""
    fd = os.open(path, os.O_RDONLY)
    mm = mmap.mmap(fd, BLOCK_SIZE, prot=mmap.PROT_READ)
    os.close(fd)
    return mm


def describe() -> str:
    lines = [f"shm {SHM_PATH}  version {VERSION}  size {BLOCK_SIZE} bytes",
             f"header {HEADER_SIZE} bytes, {MAX_FIGHTERS} fighters x {FIGHTER_SIZE} bytes",
             f"match_state: 0=MENU 1=IN_MATCH 2=RESULTS",
             "buttons (canonical order / ControlModule bit): "
             + " ".join(f"{n}=0x{BUTTON_BITS[n]:x}" for n in BUTTON_ORDER)]
    for i, (name, dtype, desc) in enumerate(FIELDS):
        lines.append(f"  [{i:2d}] {name:<16} {dtype:<8} {desc}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(describe())

# ---- action_state human-readable names ------------------------------------
# The game's own status-kind names (ssbu_gym.kinds, generated from skyline-smash's lua_const.rs),
# upper-cased.  Ids below 480 are common to every fighter; 480 and up are each fighter's own and
# need the character (kinds.status_name(id, character)).  The table that used to be here came from
# another numbering and was wrong for nearly every id; it is gone.
def _game_status_names() -> dict:
    from ssbu_gym import kinds
    return {int(k): v.upper() for k, v in kinds._table()["status_common"].items()}


ACTION_STATE_NAMES = _game_status_names()

#: ids confirmed on the real game (live probes, recordings) - all agree with the game's table
VERIFIED_STATUS_NAMES = {k: ACTION_STATE_NAMES[k] for k in
                         (0, 16, 27, 28, 39, 55, 117, 118, 119, 181, 470, 476, 477, 478, 479)}

def action_state_name(state: int) -> str:
    return ACTION_STATE_NAMES.get(state, f"UNKNOWN({state})")
