"""Watch a bot play: run a match and open the arena view beside the game window.

    ssbu-watch mybot                                  # 3 episodes against the level-7 CPU, with the view
    ssbu-watch mybot --opponent other_bot.zip --episodes 6
    ssbu-watch mybot --no-view                        # same as ssbu-arena run
    ssbu-watch mybot --window 1600x900 --view-focus 120

Everything except ``--no-view``, ``--view-full`` and ``--view-focus`` is passed to ``ssbu-arena run`` (see its
options). The view (``ssbu-view --compact``) shows the stage, both fighters, projectiles and hitboxes, the controller
overlay, the score, how long your policy took per decision and whether the game is waiting for you. It closes by
itself when the match ends. Without a display or tkinter the match still runs and says why there is no view.
"""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time

DEFAULT_EPISODES = 3
LOG = os.path.join(os.path.expanduser("~"), ".cache", "ssbu_gym", "view.log")


def viewer_command(compact: bool = True, focus: float = 0.0) -> list[str]:
    cmd = [sys.executable, "-m", "ssbu_gym.scripts.view"]
    if compact:
        cmd.append("--compact")
    if focus:
        cmd += ["--focus", str(focus)]
    return cmd


def viewer_available() -> tuple[bool, str]:
    """Can a window be opened here?  ``(ok, why not)``."""
    if not os.environ.get("DISPLAY"):
        return False, "no display (DISPLAY is not set)"
    try:
        import tkinter  # noqa: F401
    except ImportError:
        return False, "tkinter is not installed (Debian/Ubuntu: sudo apt install python3-tk)"
    return True, ""


class Viewer:
    """The view as a child process that is stopped when the match ends, whatever happens to the match."""

    def __init__(self, command: list[str], log_path: str = LOG, settle: float = 1.5, popen=subprocess.Popen):
        self.command, self.log_path, self.settle, self._popen = command, log_path, settle, popen
        self.proc = None
        self.problem = ""

    def __enter__(self) -> "Viewer":
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        try:
            log = open(self.log_path, "ab")
            self.proc = self._popen(self.command, stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                                    start_new_session=True)       # its own session: a Ctrl+C aimed at the match leaves it to us
        except OSError as exc:
            self.problem = f"could not start the view: {exc}"
            return self
        deadline = time.monotonic() + self.settle
        while time.monotonic() < deadline:                       # a view that dies at once (no display...) says so
            if self.proc.poll() is not None:
                self.problem = f"the view exited at once (code {self.proc.returncode}); see {self.log_path}"
                self.proc = None
                break
            time.sleep(0.05)
        return self

    def __exit__(self, *exc) -> None:
        proc, self.proc = self.proc, None
        if proc is None or proc.poll() is not None:
            return
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            return
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            proc.wait(timeout=3.0)


def main(argv=None, run=None, viewer_factory=Viewer) -> int:
    ap = argparse.ArgumentParser(prog="ssbu-watch", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-view", action="store_true", help="do not open the view")
    ap.add_argument("--view-full", action="store_true", help="the large view instead of the narrow one beside the game")
    ap.add_argument("--view-focus", type=float, default=0.0, help="fixed half-width of the map in world units")
    own, rest = ap.parse_known_args(argv)
    if not rest or rest[0].startswith("-"):
        ap.error("give a submission (a folder or zip) first, then any `ssbu-arena run` option")
    if "--episodes" not in rest:
        rest += ["--episodes", str(DEFAULT_EPISODES)]
    if run is None:
        from ssbu_gym import arena
        run = lambda args: arena.main(["run", *args])           # noqa: E731
    if own.no_view:
        return run(rest)
    ok, why = viewer_available()
    if not ok:
        print(f"watch: no view ({why}); playing the match without it", file=sys.stderr)
        return run(rest)
    with viewer_factory(viewer_command(not own.view_full, own.view_focus)) as view:
        if view.problem:
            print(f"watch: {view.problem}; playing the match without it", file=sys.stderr)
        return run(rest)


if __name__ == "__main__":
    raise SystemExit(main())
