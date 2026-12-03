"""Start the game, the state reader and walk the menus into a fight.

    with Game(match=SOLO_MATCH) as game:      # game + reader running, fight on
        env = game.make_env()

``Game`` needs the recomp checkout built from your own dump (set
``SSBU_RECOMP_DIR``, or put it beside this repository as ``ssbu-recomp``) with
the RL runtime patches.  All input, menus included, goes through the pads block
(``/dev/shm/ssbu_pads.bin``), so no uinput device or window focus is needed.

The menu walk lands on the wrong screen about one launch in three when the
machine is busy, so ``start`` restarts the game and walks again (``attempts``).
"""
from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time
from typing import Callable

from ssbu_gym.input.pads_block import PadsBlock
from ssbu_gym.env.gym_env import RawSnapshotReader
from ssbu_gym.memory import schema
from ssbu_gym.memory.memapi import nested_pid
from ssbu_gym import rules

#: One player against the CPU (player 2 is the CPU, level in ``cpu=``).  The tournament rules are 3 stocks and
#: 5 minutes (``ssbu_gym.rules``), enforced in Python; the match string carries the game's wide internal rule
#: (``rules.MATCH_RULES``), because the game ending its own fight blocks the in-fight reset between games.
SOLO_MATCH = ("p1=donkey,p1=human,p2=donkey,p2=cpu,cpu=7,stage=end,players=2,"
              f"{rules.MATCH_RULES},items=off,hazards=off")


def _char(name: str) -> str:
    """A fighter's internal name (``donkey``, ``mario``, ``pikachu``, ``samus``, ...)."""
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,24}", str(name)):
        raise ValueError(f"not a fighter name: {name!r} (lowercase internal name, e.g. 'donkey')")
    return str(name)


def solo_match(cpu_level: int = 7, p1: str = "donkey", p2: str = "donkey") -> str:
    """One player against the CPU: your fighter ``p1``, the CPU plays ``p2``."""
    if not 1 <= int(cpu_level) <= 9:
        raise ValueError("CPU level must be 1..9")
    return (SOLO_MATCH.replace("cpu=7", f"cpu={int(cpu_level)}")
            .replace("p1=donkey,p1=human,p2=donkey", f"p1={_char(p1)},p1=human,p2={_char(p2)}"))


def duel_match(p1: str = "donkey", p2: str = "donkey") -> str:
    """Two human-controlled fighters (policy against policy)."""
    return DUEL_MATCH.replace("p1=donkey,p1=human,p2=donkey", f"p1={_char(p1)},p1=human,p2={_char(p2)}")


#: Two pads: both players are driven from the pads block.  The match string carries the game's wide internal
#: rule (``rules.MATCH_RULES``); 3 stocks and 5 minutes are enforced by the arena, see ``ssbu_gym.rules``.
DUEL_MATCH = ("p1=donkey,p1=human,p2=donkey,p2=human,stage=end,players=2,"
              f"{rules.MATCH_RULES},items=off,hazards=off")

#: Boot -> fight, one step per screen: (keys, hold s, wait s) at game speed 1.
#: Every screen advances on A; at the character select the hand must travel up
#: into the roster before A picks.
MENU_MACRO: tuple[tuple[str, float, float], ...] = (
    ("A", 0.10, 0.9),          # "PRESS ANY BUTTON" -> main menu
    ("A", 0.10, 0.9),          # Smash tile -> Smash submenu
    ("A", 0.10, 0.9),          # regular Smash -> rules
    ("A", 0.10, 0.9),          # rules -> stage select
    ("A", 0.10, 1.6),          # stage -> loading, then character select
    ("A", 0.10, 1.6),          # character select: open the roster
    ("up", 0.50, 0.4),         # hand up into the roster
    ("right", 0.30, 0.4),      # onto Donkey Kong
    ("A", 0.10, 0.9),          # pick -> "READY TO FIGHT"
    ("A", 0.10, 2.0),          # start the match
)

_DIRS = {"up": (0.0, 1.0), "down": (0.0, -1.0),
         "left": (-1.0, 0.0), "right": (1.0, 0.0)}


class LaunchError(RuntimeError):
    pass


def find_recomp(path: str | None = None) -> str:
    cands = [path, os.environ.get("SSBU_RECOMP_DIR"),
             os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "..", "..", "..", "ssbu-recomp")]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "play.sh")):
            return os.path.abspath(c)
    raise LaunchError("ssbu-recomp not found: set SSBU_RECOMP_DIR to the checkout "
                      "built from your game dump")


def game_pids() -> list[int]:
    """The games running on this machine.  A game inside a container is not one of ours: it has its own shared
    memory, and stopping "the" game must not kill it."""
    out = subprocess.run(["pgrep", "-x", "ssbu_native"], capture_output=True, text=True)
    return [int(p) for p in out.stdout.split() if not nested_pid(int(p))]


def stop_game(timeout: float = 10.0) -> None:
    pids = game_pids()
    for p in pids:
        try:
            os.kill(p, signal.SIGTERM)
        except ProcessLookupError:
            pass
    t0 = time.monotonic()
    while game_pids() and time.monotonic() - t0 < timeout:
        time.sleep(0.2)
    for p in game_pids():
        try:
            os.kill(p, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _tap(pads: PadsBlock, player: int, keys: str, hold: float) -> None:
    stick = _DIRS.get(keys)
    if stick is not None:
        pads.set(player, stick=stick)
    else:
        pads.set(player, buttons=keys.split("+"))
    pads.write()
    time.sleep(hold)
    pads.set(player)
    pads.write()


def fight_is_on(reader: RawSnapshotReader, fighters: int = 2) -> bool:
    try:
        s = reader.read_latest(timeout=1.0)
    except Exception:                                  # noqa: BLE001
        return False
    live = [f for f in s.fighters if int(f.get("kind", -1)) >= 0]   # kind 0 is Mario
    return bool(s.fight_on and int(s.match_state) == 1 and len(live) >= fighters)


#: First half of the macro: advance A through the title, main menu, rules and stage
#: screens.  Second half: the character select (hand into the roster, pick, start).
#: Only the first half is repeated while the game is booting, and it never moves a
#: stick, so a press that lands on the wrong screen cannot wander off into another
#: menu (a stray "right" on the main menu opens the Vault).
# the boot also prints panels 2..4; only the character select reaches panel 7
SELECT_MARKER = "debug match: select screen: panel 7 forced"


#: the save the menu walk expects (rulesets, CPU panel, unlocked fighters), shipped with the repository
BUNDLED_SAVE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                            "runtime", "save", "system_data.bin")

def default_log_dir() -> str:
    """Where the game's logs go: ``logs/`` in the folder you run from (``SSBU_LOG_DIR`` picks another)."""
    return os.path.abspath(os.environ.get("SSBU_LOG_DIR") or "logs")


READY_GO_MARKER = "debug match: fight 0 on"
#: the ready-go line also says what player 2 is: ``type`` 0 human / 1 CPU, and the CPU's power
_READY_GO_P2 = re.compile(r"debug match: fight 0 on .*?p2 kind -?\d+ \([^)]*\) type (\d+) cpu power (\d+)")
#: and the panel the menus left for player 1 (0 human, 1 CPU)
_P1_PANEL = re.compile(r"debug match: player 0: screen choice [0-9a-f]+ type (\d+)")
#: CPU level 1..9 -> the power the game gives the player record
CPU_POWER = (0, 15, 21, 31, 42, 48, 60, 75, 100)


def wrong_match(match: str, log_text: str) -> str:
    """'' if the fight that started is the requested kind, else what is wrong.

    A menu walk sometimes takes a wrong path (2 of about 30 launches on 2026-12-01): player 1's panel is left as a
    CPU, and the game ends that fight by itself after 15 s, over and over; against the CPU, player 2 then also
    reads as a human.  A log without these lines is accepted."""
    panel = _P1_PANEL.findall(log_text)
    if "p1=human" in match and panel and panel[-1] != "0":
        return f"the menus left player 1 as panel type {panel[-1]} (0 = human): a wrong menu path"
    found = _READY_GO_P2.search(log_text)
    if not found:
        return ""
    kind, power = int(found.group(1)), int(found.group(2))
    level = re.search(r"\bcpu=(\d)", match)
    want = 1 if "p2=cpu" in match else 0
    if "p2=cpu" not in match and "p2=human" not in match:
        return ""
    if kind != want:
        return f"player 2 is type {kind} in the fight that started, expected {want} (1 = CPU, 0 = human)"
    if want == 1 and level and power != CPU_POWER[int(level.group(1)) - 1]:
        return f"the CPU has power {power}, level {level.group(1)} is {CPU_POWER[int(level.group(1)) - 1]}"
    return ""


def _wait_log(path: str, marker: str, timeout: float) -> bool:
    """True once ``marker`` is in the log file (checked every 0.1 s)."""
    t0 = time.monotonic()
    while True:
        try:
            if marker in open(path, errors="ignore").read():
                return True
        except OSError:
            pass
        if time.monotonic() - t0 >= timeout:
            return False
        time.sleep(0.1)


def _select_steps(humans: int) -> list:
    """(player, keys, hold, wait) at the character select.

    One human: open the roster, hand up and right, pick, start.  Two humans:
    player 2's pad presses A to take over the CPU panel (and A again to pick up its
    token), both hands go up into the roster, both drop their token, and player 1
    starts the match from the "READY TO FIGHT" banner.
    """
    if humans == 1:
        return [(0, k, h, w) for k, h, w in MENU_MACRO[5:]]
    return [(1, "A", 0.10, 1.0), (1, "A", 0.10, 1.0),
            (0, "A", 0.10, 0.9), (0, "up", 0.60, 0.4), (0, "right", 0.30, 0.4),
            (1, "up", 0.60, 0.4), (1, "left", 0.30, 0.4),
            (0, "A", 0.10, 0.9), (1, "A", 0.10, 1.2),
            (0, "A", 0.10, 2.0)]



def walk_menus(pads: PadsBlock, reader: RawSnapshotReader, *, speed: float = 1.0,
               timeout: float = 120.0, player: int = 0, humans: int = 1,
               log: Callable[[str], None] = print,
               game_log: str | None = None, extra_a: int = 0,
               alive: Callable[[], bool] | None = None) -> bool:
    """Press through the menus with ``player``'s pad until the fight is on.

    The character select is recognised from the game log (``game_log``), so the
    hand movements only happen there.  Without a log the whole macro repeats.

    ``extra_a``: that many more A presses, 3 s apart, after the log first shows the select marker and before
    the first hand movement, for a setup where the marker is printed while the rules screen is still loading
    (rules -> stage select -> character select: 2).

    ``alive``: the walk gives up as soon as this says the game has exited, instead of pressing until ``timeout``.
    """
    scale = 1.0 / max(1.0, float(speed))
    t0 = time.monotonic()

    def at_select() -> bool:
        if not game_log:
            return True
        try:
            return SELECT_MARKER in open(game_log, errors="ignore").read()
        except OSError:
            return False

    phase_b_passes = 0
    while time.monotonic() - t0 < timeout:
        if alive is not None and not alive():
            log(f"menu walk: the game exited after {time.monotonic() - t0:.0f}s")
            return False
        if fight_is_on(reader):
            t_on = time.monotonic()
            # the snapshot says "fight" while the intro still runs; the runtime only accepts a
            # reset (and the fighters only take input) once the game's ready-go is on, which it
            # logs as "debug match: fight 0 on"
            waited = _wait_log(game_log, READY_GO_MARKER, 30.0) if game_log else True
            log(f"menu walk: fight is on after {t_on - t0:.0f}s, ready-go "
                f"{'+%.1fs' % (time.monotonic() - t_on) if waited else 'NOT seen'}")
            return True
        if not at_select():
            # one A every 3 s until the character select is up (4 are needed from
            # the title).  Faster presses land on a screen that is still loading and
            # open the Edit menu / rule settings instead of advancing.
            _tap(pads, player, "A", 0.10 * scale)
            for _ in range(12):
                if at_select() or fight_is_on(reader):
                    break
                time.sleep(0.25)
            continue
        if phase_b_passes == 0:
            time.sleep(1.5)                                  # let the select screen settle
            for _ in range(extra_a):
                _tap(pads, player, "A", 0.10 * scale)
                time.sleep(3.0)
        phase_b_passes += 1
        steps = _select_steps(humans)
        for who, keys, hold, wait in steps:
            if fight_is_on(reader):
                break
            _tap(pads, who, keys, hold * scale)
            time.sleep(max(0.03, wait * scale))
        if phase_b_passes % 3 == 0:
            log(f"menu walk: select pass {phase_b_passes} did not reach the fight")
    return fight_is_on(reader)


def fatal_line(log_text: str) -> str:
    """The last ``FATAL`` line of a game log (e.g. the GPU ran out of memory), or ''."""
    found = [ln.strip() for ln in log_text.splitlines() if "FATAL" in ln]
    return found[-1][:200] if found else ""


class PadAdapter:
    """Input adapter for :class:`~ssbu_gym.env.gym_env.SSBUGymEnv`: writes the action to one pad of
    the pads block (the game's own virtual controller; no uinput needed)."""

    name = "pads"

    def __init__(self, pads: PadsBlock, player: int = 0):
        self.pads, self.player = pads, int(player)

    def apply(self, action: dict) -> None:
        from ssbu_gym.duel import canonical_to_pad
        self.pads.set(self.player, **canonical_to_pad(action))
        self.pads.write()

    def close(self) -> None:                 # the pads belong to the Game
        pass


class Game:
    """The running game plus its state reader."""

    def __init__(self, match: str = SOLO_MATCH, *, recomp_dir: str | None = None,
                 speed: int = 4, log_dir: str | None = None,
                 extra_env: dict | None = None, display: str | None = None,
                 backend: str | None = None,
                 window: tuple[int, int] | None = None, menu_speed: float | None = None,
                 userdata: str | None = None,
                 log: Callable[[str], None] = print):
        # "pads": the synthetic pads block, one pad per player (default).  With a human
        # player 2 the runtime gives that fighter controller slot 1 (SSBU_RL_P2SLOT).
        # "uinput": real uinput controllers joining through the game's pad layer
        # (experimental: two humans never get a READY TO FIGHT banner).
        if backend is None:
            backend = "pads"
        if backend not in ("pads", "uinput"):
            raise ValueError("backend must be 'pads' or 'uinput'")
        self.backend = backend
        self.match = match
        self.recomp = find_recomp(recomp_dir)
        self.speed = int(speed)
        self.log_dir = os.path.expanduser(log_dir) if log_dir else default_log_dir()
        self.extra_env = dict(extra_env or {})
        self.userdata = userdata        # a save folder (play.sh --userdata); default: the game's own
        self.menu_speed = menu_speed    # the menu walk's speed when it is not the game speed (a big window in a slow container)
        self.window = window            # (width, height) of the game window, e.g. (1600, 900)
        self.display = display or os.environ.get("DISPLAY") or ":0"
        self.log = log
        self.pads: PadsBlock | None = None
        self.reader: RawSnapshotReader | None = None
        self._game: subprocess.Popen | None = None
        self._reader_proc: subprocess.Popen | None = None
        self._used = False              # an env / Duel was made since the launch
        os.makedirs(self.log_dir, exist_ok=True)

    # -- lifecycle -------------------------------------------------------
    def _env(self) -> list[str]:
        env = {
            "SSBU_SKIP_MOVIES": "1", "SSBU_KEYBOARD_PLAYER": "0",
            "SSBU_RL": "1", "SSBU_RL_MODE": "1", "SSBU_INPUT_NO_FOCUS": "1",
            "SSBU_GATE": "1", "SSBU_SPEED": str(self.speed),
            "SSBU_DEBUG_MATCH": self.match,
        }
        if self.backend == "pads":
            env["SSBU_PAD_FROM_CTL"] = "1"
            if "p2=human" in self.match:
                env["SSBU_RL_P2SLOT"] = "1"
        if self.window:
            env["SSBU_GRAPHICS_CONFIG"] = self._graphics_ini(*self.window)
        env.update(self.extra_env)
        out = []
        for k, v in env.items():
            out += ["--env", f"{k}={v}"]
        return out

    def _graphics_ini(self, width: int, height: int) -> str:
        """A copy of the game's graphics.ini with another window size (the original is untouched)."""
        import re
        src = os.path.join(self.recomp, "build-linux", "config", "graphics.ini")
        text = open(src).read() if os.path.isfile(src) else ""
        for key, val in (("width", width), ("height", height)):
            if re.search(rf"(?m)^{key}\s*=", text):
                text = re.sub(rf"(?m)^{key}\s*=.*$", f"{key} = {int(val)}", text)
            else:
                text += f"\n{key} = {int(val)}\n"
        path = os.path.join(self.log_dir, "graphics.ini")
        open(path, "w").write(text)
        return path

    def save_target(self) -> str:
        """The save file the game rewrites every session (``system_data.bin``)."""
        base = self.userdata or os.path.expanduser("~/.local/share/ssbu-recomp/userdata")
        return os.environ.get("SSBU_SAVE_TARGET") or os.path.join(base, "save", "save_data", "system_data.bin")

    def _restore_save(self) -> None:
        """Before each launch put back a known-good ``system_data.bin``: every game session rewrites it, and a drifted
        copy makes the menu walk stop on the rule-set picker.  The copy is ``SSBU_SAVE_BACKUP``, by default the one
        shipped in ``runtime/save/`` (set it to empty to leave the save alone).  The first time a different save would
        be overwritten it is kept as ``system_data.bin.before-ssbu-gym``.  A game started on its own save folder
        (``userdata=``) is left alone unless ``SSBU_SAVE_TARGET`` names the file."""
        backup = os.environ.get("SSBU_SAVE_BACKUP", BUNDLED_SAVE if os.path.isfile(BUNDLED_SAVE) else "")
        if not backup or (self.userdata and not os.environ.get("SSBU_SAVE_TARGET")):
            return
        import filecmp
        import shutil
        target = self.save_target()
        keep = target + ".before-ssbu-gym"
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if os.path.isfile(target) and not os.path.exists(keep) and not filecmp.cmp(backup, target, shallow=False):
                shutil.copyfile(target, keep)
            shutil.copyfile(backup, target)
        except OSError as exc:
            self.log(f"could not restore the save from {backup}: {exc}")

    def _spawn(self) -> None:
        stop_game()
        self._restore_save()
        self._kill_reader()
        for p in ("/dev/shm/ssbu_state.bin",):
            try:
                os.unlink(p)
            except OSError:
                pass
        genv = dict(os.environ, DISPLAY=self.display, SSBU_RECOMP_DIR=self.recomp)
        self._game_log = open(os.path.join(self.log_dir, "game.log"), "w")
        self._game = subprocess.Popen(
            ["./play.sh"] + (["--userdata", self.userdata] if self.userdata else []) + self._env(), cwd=self.recomp, env=genv,
            stdout=self._game_log, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, start_new_session=True)
        t0 = time.monotonic()
        while not game_pids():
            if time.monotonic() - t0 > 90 or self._game.poll() is not None:
                raise LaunchError("the game did not start; see "
                                  + os.path.join(self.log_dir, "game.log"))
            time.sleep(0.5)
        self._reader_log = open(os.path.join(self.log_dir, "reader.log"), "w")
        self._reader_proc = subprocess.Popen(
            [sys.executable, "-m", "ssbu_gym.memory.reader",
             "--fps", str(60 * self.speed)],
            env=genv, stdout=self._reader_log, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, start_new_session=True)

    def _kill_reader(self) -> None:
        if self._reader_proc and self._reader_proc.poll() is None:
            self._reader_proc.terminate()
            try:
                self._reader_proc.wait(5)
            except subprocess.TimeoutExpired:
                self._reader_proc.kill()
        self._reader_proc = None

    def _wait_state(self, timeout: float = 120.0) -> bool:
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            try:
                self.reader.read_latest(timeout=1.0)
                return True
            except Exception:                          # noqa: BLE001
                time.sleep(0.25)
        return False

    def start(self, attempts: int = 4, menu_timeout: float | None = None) -> "Game":
        """Launch and walk into the fight; restart the game if the walk fails.

        ``menu_timeout`` is the time one menu walk gets before the game is restarted (default 120 s, or
        ``SSBU_MENU_TIMEOUT`` seconds: a failed walk costs the whole timeout, so a host whose good walks take
        about 30 s can set 60)."""
        if menu_timeout is None:
            try:
                menu_timeout = float(os.environ.get("SSBU_MENU_TIMEOUT", "120"))
            except ValueError:
                raise LaunchError("SSBU_MENU_TIMEOUT must be a number of seconds") from None
        others = [p for p in game_pids() if not (self._game is not None and p == self._game_pid())]
        if others:
            raise LaunchError(f"a game is already running on this machine (pid {others[0]}): not starting a second one, "
                              "which would stop it (the games share /dev/shm). Finish it, or stop it with: pkill -x ssbu_native")
        last = "no attempt"
        for n in range(1, attempts + 1):
            self.log(f"launch attempt {n}/{attempts}")
            try:
                self._spawn()
                self._make_pads()
                if self.reader is None:
                    self.reader = RawSnapshotReader(schema.SHM_PATH, timeout=1.0)
                if not self._wait_state():
                    last = "the state block never appeared"
                    continue
                if self.walk(menu_timeout):
                    if self._first_parked():
                        bad = ""
                        for pad in (0, 1):                  # the menu walk's last presses must not reach the first game
                            self.pads.neutral(pad, connected=(pad == 0 or "p2=human" in self.match))
                        self.pads.write()
                    else:
                        bad = self._dead_pads()
                    wrong = wrong_match(self.match, self._log_text())
                    if not bad and not wrong:
                        return self
                    last = wrong or f"pad {bad} does not move its fighter"
                else:
                    last = "the menu walk did not reach the fight"
            except LaunchError as exc:
                last = str(exc)
            fatal = fatal_line(self._log_text())
            if fatal:
                last += f" (the game said: {fatal})"
            self.log(f"attempt {n} failed: {last}")
            self._keep_log()
        self.stop()
        raise LaunchError(f"could not start a fight after {attempts} attempts: {last}")

    def _keep_log(self) -> None:
        """Keep a failed launch's game log: the next attempt overwrites ``game.log``."""
        import shutil
        try:
            shutil.copy(os.path.join(self.log_dir, "game.log"),
                        os.path.join(self.log_dir, f"failed_launch_{int(time.time())}.log"))
        except OSError:
            pass

    def _game_pid(self) -> int | None:
        pids = game_pids()
        return pids[0] if pids else None

    def _first_parked(self) -> bool:
        """With ``SSBU_RL_FIRST_PARK`` the runtime holds the first fight at its ready-go edge until the first reset: nothing moves
        yet, so the pad check cannot run (a dead pad then shows up in the first game)."""
        return (str(self.extra_env.get("SSBU_RL_FIRST_PARK", "0")) not in ("", "0")
                and "first fight parked at the ready-go edge" in self._log_text())

    def _dead_pads(self) -> str:
        """Push each human pad towards the stage centre for a moment: '' if every fighter moved, else
        the pad number that did not move its fighter.  A launch where a pad does not reach
        its fighter (seen about once in thirty launches) is restarted instead of played."""
        humans = 1 if "p2=cpu" in self.match else 2
        for pad in range(humans):
            moved = 0.0
            for _ in range(4):                      # a fighter just out of the intro may not take input yet
                try:
                    x0 = float(self.reader.read_latest(timeout=1.0).fighters[pad]["x"])
                    self.pads.set(pad, stick=(-1.0 if x0 > 0 else 1.0, 0.0))   # towards the centre
                    self.pads.write()
                    time.sleep(0.3)
                    x1 = float(self.reader.read_latest(timeout=1.0).fighters[pad]["x"])
                finally:
                    self.pads.neutral(pad, connected=True)
                    self.pads.write()
                moved = abs(x1 - x0)
                if moved > 1.0:
                    break
                time.sleep(1.0)
            if moved <= 1.0:
                return str(pad + 1)
            time.sleep(0.7)                         # let it stop before the next check
        return ""

    def _log_text(self) -> str:
        try:
            return open(os.path.join(self.log_dir, "game.log"), errors="ignore").read()
        except OSError:
            return ""

    def _wait_log(self, needle: str, timeout: float) -> bool:
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            if needle in self._log_text():
                return True
            time.sleep(0.25)
        return False

    def _make_pads(self) -> None:
        """Create the controllers for this run (after the game's pad layer is up)."""
        if self.backend == "pads":
            if self.pads is None:
                self.pads = PadsBlock().open()
            for p in (0, 1):
                self.pads.neutral(p, connected=True)
            self.pads.write()
            return
        from ssbu_gym.input.uinput_pads import UinputPads
        if self.pads is not None:
            self.pads.close()
        self.pads = UinputPads()
        if not self._wait_log("nn::pad: keyboard =", 90):
            raise LaunchError("the game's pad layer did not come up")
        players = 1 if "p2=cpu" in self.match else 2
        for i in range(players):
            self.pads.create(i)
            if not self._wait_log(f"-> player {i + 1}", 20):
                raise LaunchError(f"the game did not join controller {i + 1}")
            self.log(f"controller {i + 1} joined")

    def walk(self, timeout: float = 120.0) -> bool:
        # the button holds and waits assume the game really runs at ``speed`` x 60 fps; where it cannot (the
        # runner's container presents into Xvfb at well under that) set SSBU_MENU_SPEED to what it does reach
        try:
            speed = self.menu_speed or float(os.environ.get("SSBU_MENU_SPEED") or self.speed)
        except ValueError:
            raise LaunchError("SSBU_MENU_SPEED must be a number") from None
        try:
            extra_a = int(os.environ.get("SSBU_MENU_EXTRA_A") or 0)
        except ValueError:
            raise LaunchError("SSBU_MENU_EXTRA_A must be a whole number") from None
        return walk_menus(self.pads, self.reader, speed=speed, timeout=timeout, extra_a=extra_a,
                          humans=1 if (self.backend == "pads" or "p2=cpu" in self.match) else 2, log=self.log,
                          game_log=os.path.join(self.log_dir, "game.log"),
                          alive=lambda: self._game is None or self._game.poll() is None)

    def make_env(self, *, seed: int = 0, max_steps: int = rules.GAME_STEPS, frame_skip: int = rules.FRAME_SKIP,
                 **env_kwargs):
        """A single-agent Gymnasium env: you are player 1 (Donkey Kong), the CPU is player 2.

        Needs a game started with a CPU opponent (``SOLO_MATCH``).  ``reset(seed=k)`` re-seeds the game's
        RNG, so the same seed gives the same first observation.  One step is ``frame_skip`` game frames.
        An episode is one game of the tournament rules: it ends when a fighter loses its 3rd stock
        (``end_reason == "stocks"``, counted from deaths; ``stocks=None`` turns it off) or after
        ``max_steps`` decisions (the 5-minute clock).  Close the env before making another one on the same game.
        """
        from ssbu_gym.env.gym_env import SSBUGymEnv
        if "p2=cpu" not in self.match:
            raise ValueError("make_env needs a game started against the CPU; use make_duel for two policies")
        env_kwargs.setdefault("reward_mode", "combat")
        env_kwargs.setdefault("reset_timeout", 30.0)
        env_kwargs.setdefault("stocks", rules.STOCKS)
        env_kwargs.setdefault("stock_termination", False)          # the stock field is not a count
        env_kwargs.setdefault("require_positive_stock", False)
        self._before_new_env(env_kwargs["stocks"] or rules.STOCKS)
        env = SSBUGymEnv(max_steps=max_steps, frame_skip=frame_skip,
                         input_adapter=PadAdapter(self.pads, 0), **env_kwargs)
        env.enable_lockstep(seed=seed)
        return env

    def make_duel(self, players: tuple, *, seed: int = 0, max_steps: int = rules.GAME_STEPS,
                  decision_timeout: float | None = 0.25, frame_skip: int = rules.FRAME_SKIP,
                  stocks: int = rules.STOCKS,
                  objects_enabled: bool = os.environ.get("SSBU_GYM_NO_OBJECTS") != "1",
                  **env_kwargs):
        """A lockstep :class:`~ssbu_gym.duel.Duel` on this game: one episode is one game of the rules
        (``stocks`` stocks, ``max_steps`` decisions on the clock; defaults 3 and 9000 = 5 minutes).

        ``players`` is ``(player0, player1)``: each a policy or ``CPU(level)``.
        A decision is ``frame_skip`` game frames (2 = 30 per second of game time).
        """
        from ssbu_gym import duel
        from ssbu_gym.env.gym_env import SSBUGymEnv
        vs_cpu = "p2=cpu" in self.match
        if vs_cpu and not (isinstance(players[1], duel.CPU)
                           and not isinstance(players[0], duel.CPU)):
            raise ValueError("this game was started with a CPU as player 2: "
                             "players must be (policy, CPU(level))")
        if not vs_cpu and any(isinstance(p, duel.CPU) for p in players):
            raise ValueError("this game was started with two human players: "
                             "both players must be policies")
        self._before_new_env(stocks)
        env = SSBUGymEnv(max_steps=max_steps, reward_mode="none",
                         frame_skip=frame_skip, reset_timeout=30.0,
                         **duel.duel_env_kwargs(), **env_kwargs)
        env.enable_lockstep(seed=seed)
        from ssbu_gym import objects
        reader = objects.ObjectReader(self.pid()) if objects_enabled else None
        names = [re.search(rf"p{i}=([a-z0-9_]+),p{i}=", self.match) for i in (1, 2)]
        stage = re.search(r"stage=([a-z0-9_]+)", self.match)
        return duel.Duel(env, players, pads=self.pads,
                         decision_timeout=decision_timeout, objects=reader,
                         characters=tuple(n.group(1) if n else None for n in names),
                         diagnose=self.diagnose, late_limit=max(1, int(max_steps) // 10), stocks=stocks,
                         status_path=os.path.join(self.log_dir, "status.json"),
                         stage=stage.group(1) if stage else None)

    def make_train_env(self, opponent=None, *, seed: int = 0,
                       max_steps: int = rules.GAME_STEPS, reward=None,
                       frame_skip: int = rules.FRAME_SKIP, stocks: int = rules.STOCKS,
                       **duel_kwargs):
        """A Gymnasium env for training whose state is the tournament's ``act(state)``.

        You are player 1.  ``opponent`` is a policy (start the game with ``launch.duel_match``)
        or :class:`~ssbu_gym.duel.CPU` (start it with ``launch.solo_match``); the default is
        the CPU the game was started with.  One ``step`` is one Duel decision (``frame_skip`` game frames).

        ``obs`` is ``state["obs"]`` (112 floats) and ``info["state"]`` is the full ego state,
        exactly as the next decision's ``act(state)`` receives it (``score``, ``time_left``,
        ``projectiles``, ``shield_hp``, ``hit_status``, resources, ...).  ``reward`` is
        ``callable(previous_state, state) -> float``; the default is the change in the
        learner's ``state["score"]["score"]``.  Decisions have no time limit.

        A reset on a worn-out game (``worn_out()``) closes the Duel and restarts the game
        automatically.  ``close()`` closes the Duel, not the game.
        """
        from ssbu_gym import duel
        from ssbu_gym.train import TrainEnv
        if opponent is None:
            level = re.search(r"\bcpu=(\d)", self.match)
            if "p2=cpu" not in self.match or not level:
                raise ValueError("this game has two human players: pass opponent=<policy>")
            opponent = duel.CPU(int(level.group(1)))        # the level the game was started with
        return TrainEnv(self, opponent=opponent, seed=seed, max_steps=max_steps,
                        reward=reward, frame_skip=frame_skip, stocks=stocks,
                        **duel_kwargs)

    def diagnose(self) -> str:
        """What the game log says about resets and the fight, and a saved copy of the log."""
        import shutil
        path = os.path.join(self.log_dir, "game.log")
        try:
            lines = [l for l in open(path, errors="ignore").read().splitlines()
                     if l.startswith(("debug reset:", "debug match: fight", "debug match: select"))]
            keep = os.path.join(self.log_dir, f"reset_failure_{int(time.time())}.log")
            shutil.copy(path, keep)
            worn = ("; the game's own stock count ran out: restart the game (Game.restart)"
                    if self.worn_out(0) else "")
            return (f" | game {'running' if game_pids() else 'NOT running'}{worn}; log copied to {keep}; last: "
                    + " / ".join(l[:90] for l in lines[-5:]))
        except OSError as exc:
            return f" | no game log: {exc}"

    def worn_out(self, stocks: int = rules.STOCKS) -> bool:
        """Is the game's own stock count too low for one more game of ``stocks`` stocks?

        The in-fight reset does not give stocks back, so the game's wide count (``rules.MATCH_RULES``) runs down
        over the games of one launch: a fighter's 100th death ends the fight and every later reset is refused
        (seen on the real game 2026-12-01).  The raw ``stock`` field reads 255 until the first death, then 99,
        98, ...; :meth:`restart` starts a fresh count."""
        if self.reader is None:
            return False
        try:
            snap = self.reader.read_latest(timeout=1.0)
            return any(0 <= int(f["stock"]) <= int(stocks) + 1 for f in snap.fighters[:2])
        except Exception:                              # noqa: BLE001
            return False

    def restart(self) -> "Game":
        """Stop and start the game again (about 40 s).  Close every env / Duel on it first."""
        self.stop()
        return self.start()

    def _before_new_env(self, stocks: int) -> None:
        if self._used and self.worn_out(stocks):       # a fresh launch is never worn out
            self.log("the game's stock count is nearly used up: restarting the game")
            self.restart()
        self._used = True

    def pid(self) -> int:
        """The process id of the game THIS object started.  Another game may be visible on the machine (one in a
        container): the first ``ssbu_native`` that ``pgrep`` finds is not necessarily ours."""
        pids = game_pids()
        if self._game is not None:
            for p in pids:
                try:
                    if os.getsid(p) == self._game.pid:     # play.sh was started in its own session
                        return p
                except (ProcessLookupError, PermissionError):
                    pass
        if not pids:
            raise LaunchError("no game is running")
        return pids[0]

    def stop(self) -> None:
        self._used = False
        stop_game()
        self._kill_reader()
        if self.reader is not None:
            self.reader.close()
            self.reader = None
        if self.pads is not None:
            try:
                self.pads.neutral(0)
                self.pads.neutral(1)
                self.pads.write()
            except Exception:                          # noqa: BLE001
                pass
            self.pads.close()
            self.pads = None

    def __enter__(self) -> "Game":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()
