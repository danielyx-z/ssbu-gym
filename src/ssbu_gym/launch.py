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
import signal
import subprocess
import sys
import time
from typing import Callable

from ssbu_gym.input.pads_block import PadsBlock
from ssbu_gym.env.gym_env import RawSnapshotReader
from ssbu_gym.memory import schema

#: One player against the CPU (player 2 is the CPU, level in ``cpu=``).
SOLO_MATCH = ("p1=donkey,p1=human,p2=donkey,p2=cpu,cpu=7,stage=end,players=2,"
              "stock=255,time=999,items=off,hazards=off")
#: Two pads: both players are driven from the pads block.
DUEL_MATCH = ("p1=donkey,p1=human,p2=donkey,p2=human,stage=end,players=2,"
              "stock=255,time=999,items=off,hazards=off")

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
    out = subprocess.run(["pgrep", "-x", "ssbu_native"], capture_output=True, text=True)
    return [int(p) for p in out.stdout.split()]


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
    live = [f for f in s.fighters if f.get("kind")]
    return bool(s.fight_on and int(s.match_state) == 1 and len(live) >= fighters)


def walk_menus(pads: PadsBlock, reader: RawSnapshotReader, *, speed: float = 1.0,
               timeout: float = 120.0, player: int = 0,
               log: Callable[[str], None] = print) -> bool:
    """Press through the menus with ``player``'s pad until the fight is on."""
    scale = 1.0 / max(1.0, float(speed))
    t0 = time.monotonic()
    cycle = 0
    while time.monotonic() - t0 < timeout:
        cycle += 1
        for keys, hold, wait in MENU_MACRO:
            if fight_is_on(reader):
                log(f"menu walk: fight is on after {time.monotonic() - t0:.0f}s")
                return True
            _tap(pads, player, keys, hold * scale)
            time.sleep(max(0.03, wait * scale))
        log(f"menu walk: pass {cycle} did not reach the fight, retrying")
    return fight_is_on(reader)


class Game:
    """The running game plus its state reader."""

    def __init__(self, match: str = SOLO_MATCH, *, recomp_dir: str | None = None,
                 speed: int = 4, log_dir: str | None = None,
                 extra_env: dict | None = None, display: str | None = None,
                 log: Callable[[str], None] = print):
        self.match = match
        self.recomp = find_recomp(recomp_dir)
        self.speed = int(speed)
        self.log_dir = os.path.expanduser(log_dir or "~/.cache/ssbu_gym")
        self.extra_env = dict(extra_env or {})
        self.display = display or os.environ.get("DISPLAY") or ":0"
        self.log = log
        self.pads: PadsBlock | None = None
        self.reader: RawSnapshotReader | None = None
        self._game: subprocess.Popen | None = None
        self._reader_proc: subprocess.Popen | None = None
        os.makedirs(self.log_dir, exist_ok=True)

    # -- lifecycle -------------------------------------------------------
    def _env(self) -> list[str]:
        env = {
            "SSBU_SKIP_MOVIES": "1", "SSBU_KEYBOARD_PLAYER": "0",
            "SSBU_RL": "1", "SSBU_RL_MODE": "1", "SSBU_INPUT_NO_FOCUS": "1",
            "SSBU_GATE": "1", "SSBU_SPEED": str(self.speed),
            "SSBU_PAD_FROM_CTL": "1", "SSBU_DEBUG_MATCH": self.match,
        }
        env.update(self.extra_env)
        out = []
        for k, v in env.items():
            out += ["--env", f"{k}={v}"]
        return out

    def _spawn(self) -> None:
        stop_game()
        self._kill_reader()
        for p in ("/dev/shm/ssbu_state.bin",):
            try:
                os.unlink(p)
            except OSError:
                pass
        genv = dict(os.environ, DISPLAY=self.display, SSBU_RECOMP_DIR=self.recomp)
        self._game_log = open(os.path.join(self.log_dir, "game.log"), "w")
        self._game = subprocess.Popen(
            ["./play.sh"] + self._env(), cwd=self.recomp, env=genv,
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

    def start(self, attempts: int = 4, menu_timeout: float = 120.0) -> "Game":
        """Launch and walk into the fight; restart the game if the walk fails."""
        last = "no attempt"
        for n in range(1, attempts + 1):
            self.log(f"launch attempt {n}/{attempts}")
            try:
                self._spawn()
                if self.pads is None:
                    self.pads = PadsBlock().open()
                for p in (0, 1):
                    self.pads.neutral(p, connected=True)
                self.pads.write()
                if self.reader is None:
                    self.reader = RawSnapshotReader(schema.SHM_PATH, timeout=1.0)
                if not self._wait_state():
                    last = "the state block never appeared"
                    continue
                if self.walk(menu_timeout):
                    return self
                last = "the menu walk did not reach the fight"
            except LaunchError as exc:
                last = str(exc)
            self.log(f"attempt {n} failed: {last}")
        self.stop()
        raise LaunchError(f"could not start a fight after {attempts} attempts: {last}")

    def walk(self, timeout: float = 120.0) -> bool:
        return walk_menus(self.pads, self.reader, speed=self.speed,
                          timeout=timeout, log=self.log)

    def make_duel(self, players: tuple, *, seed: int = 0, max_steps: int = 1800,
                  decision_timeout: float | None = 0.25, frame_skip: int = 2,
                  **env_kwargs):
        """A lockstep :class:`~ssbu_gym.duel.Duel` on this game.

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
        env = SSBUGymEnv(max_steps=max_steps, reward_mode="none",
                         frame_skip=frame_skip, reset_timeout=30.0,
                         **duel.duel_env_kwargs(), **env_kwargs)
        env.enable_lockstep(seed=seed)
        return duel.Duel(env, players, pads=self.pads,
                         decision_timeout=decision_timeout)

    def stop(self) -> None:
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
