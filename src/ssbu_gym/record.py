"""Record the game window to an MP4 with ``ffmpeg -f x11grab``.

    rec = Recorder("match.mp4")
    rec.start()                 # False (and ``rec.reason`` says why) if it cannot; never raises
    ...                         # play
    result = rec.stop()         # RecordResult(ok, reason, path, size, encoder)

The video is the first ``max_seconds`` (default 60) of the match: the recorder finishes the file by
itself at that point and the caller plays on.  A recorder problem (no ffmpeg, no display, ffmpeg crashing or ignoring ``q``, a too big file) never
raises and never blocks for long: the caller plays on and reports ``video: false`` with the reason.
The window is located with ``xdotool`` (as the live view does); without it a fixed region is grabbed.
Only the screen is read: the recorder never touches the game or its memory.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable

MAX_SECONDS = 300                  # the whole of a full 5-minute game
SAFETY_SECONDS = 5                 # ffmpeg's own hard stop (-t) is the limit plus this
MAX_BYTES = 90 * 1024 * 1024       # ffmpeg stops writing there (-fs); a bigger file is discarded (worst case ~69 MB)
FALLBACK_REGION = (0, 0, 1280, 720)    # (x, y, width, height) when the window cannot be located
# Smallish on purpose (the default window is 960x540): constant quality 30 under a 1.8 Mbit/s ceiling, at most ~13 MB
# a minute.  A full 5-minute game is at most ~69 MB and cannot run into MAX_BYTES (90 MB).
CAP = ["-maxrate", "1800k", "-bufsize", "3600k"]
X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "30", *CAP]
NVENC = ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "30", "-b:v", "0", *CAP]
# --hd: 1280x720 at quality 24 under 3 Mbit/s: at most ~22 MB a minute, a full 5-minute game ~115 MB (HD_MAX_BYTES)
HD_MAX_BYTES = 140 * 1024 * 1024
HD_CAP = ["-maxrate", "3M", "-bufsize", "6M"]
HD_X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24", *HD_CAP]
HD_NVENC = ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "24", "-b:v", "0", *HD_CAP]


@dataclass
class RecordResult:
    ok: bool
    reason: str = ""
    path: str | None = None
    size: int = 0
    encoder: str = ""
    seconds: float = 0.0           # length of the recording
    truncated: bool = False        # it stopped at the time limit while the match went on


def game_window_region() -> tuple | None:
    """(x, y, width, height) of the game window (xdotool, uses the process's DISPLAY), or None."""
    try:
        from ssbu_gym.scripts.live_view import _game_window_geometry
        return _game_window_geometry(timeout=2.0)
    except Exception:                                      # noqa: BLE001
        return None


def pick_encoder(ffmpeg: str, env: dict | None = None, timeout: float = 20.0) -> tuple[str, list]:
    """``("h264_nvenc", args)`` only if ffmpeg lists it and a one-second test encode works,
    else ``("libx264", args)``."""
    try:
        listed = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True,
                                timeout=timeout, env=env).stdout
        if "h264_nvenc" in listed:
            test = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                 "testsrc=duration=1:size=320x240:rate=30", *NVENC, "-pix_fmt", "yuv420p", "-f", "null", "-"],
                capture_output=True, timeout=timeout, env=env)
            if test.returncode == 0:
                return "h264_nvenc", NVENC
    except (OSError, subprocess.SubprocessError):
        pass
    return "libx264", X264


class Recorder:
    """One recording of the screen to ``path`` (written as ``path + ".part"``, renamed when whole)."""

    def __init__(self, path: str, *, display: str | None = None, ffmpeg: str = "ffmpeg", fps: int = 30,
                 region: tuple | None = None, fallback_region: tuple = FALLBACK_REGION,
                 locate: Callable[[], tuple | None] = game_window_region,
                 max_seconds: float = MAX_SECONDS, max_bytes: int = MAX_BYTES,
                 stop_timeout: float = 10.0, start_check: float = 1.0, hd: bool = False):
        self.path, self.hd = path, bool(hd)
        if self.hd and max_bytes == MAX_BYTES:
            max_bytes = HD_MAX_BYTES
        self.display = display or os.environ.get("DISPLAY") or ":0"
        self.ffmpeg, self.fps = ffmpeg, int(fps)
        self.region, self.fallback_region, self.locate = region, tuple(fallback_region), locate
        self.max_seconds, self.max_bytes = float(max_seconds), int(max_bytes)
        self.stop_timeout, self.start_check = float(stop_timeout), float(start_check)
        self.reason = ""
        self.encoder = ""
        self._proc: subprocess.Popen | None = None
        self._log_path = path + ".ffmpeg.log"
        self._log = None
        self._timer: threading.Timer | None = None
        self._t0 = 0.0
        self._truncated = False
        self._seconds = 0.0
        self._lock = threading.Lock()

    def _fail(self, why: str) -> bool:
        self.reason = why
        return False

    def start(self) -> bool:
        """Begin recording; False (with ``self.reason``) when it cannot."""
        if self._proc is not None:
            return self._fail("already started")
        if shutil.which(self.ffmpeg) is None:
            return self._fail("ffmpeg is not installed")
        env = dict(os.environ, DISPLAY=self.display)
        try:
            region = self.region or self.locate() or self.fallback_region
            x, y, w, h = (int(v) for v in region)
            w, h = w - w % 2, h - h % 2                         # yuv420p needs even sizes
            if w < 16 or h < 16:
                return self._fail(f"the capture region {w}x{h} is too small")
            self.encoder, enc = pick_encoder(self.ffmpeg, env)
            if self.hd:
                enc = HD_NVENC if self.encoder == "h264_nvenc" else HD_X264
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            self._log = open(self._log_path, "wb")
            cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                   "-f", "x11grab", "-framerate", str(self.fps), "-draw_mouse", "0",
                   "-video_size", f"{w}x{h}", "-i", f"{self.display}+{x},{y}",
                   "-t", f"{self.max_seconds + SAFETY_SECONDS:g}", *enc, "-pix_fmt", "yuv420p",
                   "-movflags", "+faststart", "-fs", str(self.max_bytes), "-f", "mp4", self.path + ".part"]
            self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                          stderr=self._log, env=env, start_new_session=True)
        except (OSError, ValueError, TypeError) as exc:
            self._close_log()
            return self._fail(f"could not start ffmpeg: {type(exc).__name__}")
        try:                                                   # a bad display makes ffmpeg exit at once
            self._proc.wait(timeout=self.start_check)
        except subprocess.TimeoutExpired:
            self._t0 = time.monotonic()
            self._timer = threading.Timer(self.max_seconds, self._limit_reached)
            self._timer.daemon = True
            self._timer.start()
            return True
        return self._fail(f"ffmpeg exited at start: {self._tail() or 'no message'}")

    @staticmethod
    def _quit(proc: subprocess.Popen) -> None:
        """Ask ffmpeg to finish the file (``q`` on stdin); does not wait."""
        try:
            proc.stdin.write(b"q\n")
            proc.stdin.flush()
        except (OSError, ValueError, AttributeError):
            pass

    def _limit_reached(self) -> None:
        with self._lock:
            if self._proc is not None and not self._truncated:
                self._truncated, self._seconds = True, self.max_seconds
                self._quit(self._proc)

    def _tail(self) -> str:
        try:
            with open(self._log_path, "rb") as f:
                return f.read()[-300:].decode("utf-8", "replace").strip().replace("\n", " ")
        except OSError:
            return ""

    def _close_log(self) -> None:
        if self._log is not None:
            self._log.close()
            self._log = None

    @staticmethod
    def _wait(proc: subprocess.Popen, seconds: float) -> bool:
        try:
            proc.wait(timeout=seconds)
            return True
        except subprocess.TimeoutExpired:
            return False

    def stop(self) -> RecordResult:
        """Stop and finish the file: ``q`` on stdin, then SIGINT, then kill.  A killed recording has no
        index and is discarded."""
        if self._timer is not None:
            self._timer.cancel()
        with self._lock:
            proc, self._proc = self._proc, None
            if proc is None:
                return RecordResult(False, self.reason or "not recording", encoder=self.encoder)
            truncated = self._truncated
            seconds = self._seconds if truncated else min(self.max_seconds, time.monotonic() - self._t0)
            if not truncated:
                self._quit(proc)
        part = self.path + ".part"
        graceful = proc.poll() is not None
        if not graceful:
            graceful = self._wait(proc, self.stop_timeout)
        if not graceful:
            try:
                os.killpg(proc.pid, signal.SIGINT)
            except (ProcessLookupError, PermissionError):
                pass
            graceful = self._wait(proc, min(5.0, self.stop_timeout))
        if not graceful:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
            self._wait(proc, 5.0)
        try:
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        self._close_log()
        rc = proc.returncode
        try:
            if not graceful:
                return self._discard(part, "ffmpeg did not stop when asked and was killed")
            if rc not in (0, 255):                             # 255: ffmpeg's code for a SIGINT stop
                return self._discard(part, f"ffmpeg failed (exit {rc}): {self._tail() or 'no message'}")
            size = os.path.getsize(part) if os.path.isfile(part) else 0
            if size == 0:
                return self._discard(part, "ffmpeg wrote no video")
            if size > self.max_bytes:
                return self._discard(part, f"the video is larger than {self.max_bytes >> 20} MB")
            os.replace(part, self.path)
            return RecordResult(True, "", self.path, size, self.encoder, round(seconds, 1), truncated)
        finally:
            try:
                os.unlink(self._log_path)
            except OSError:
                pass

    def retime(self, factor: float) -> bool:
        """Stretch the finished video by ``factor`` (game seconds / wall seconds) without re-encoding: the game does not
        run at real time while the screen is grabbed in wall-clock time.  On failure the original file is kept."""
        out = self.path + ".retime"
        try:
            subprocess.run([self.ffmpeg, "-v", "error", "-y", "-itsscale", f"{factor:.6f}", "-i", self.path,
                            "-c", "copy", "-movflags", "+faststart", "-f", "mp4", out],
                           check=True, capture_output=True, timeout=120)
            os.replace(out, self.path)
            return True
        except (OSError, subprocess.SubprocessError):
            if os.path.exists(out):
                os.unlink(out)
            return False

    def _discard(self, part: str, why: str) -> RecordResult:
        self.reason = why
        try:
            os.unlink(part)
        except OSError:
            pass
        return RecordResult(False, why, encoder=self.encoder)

    def abort(self) -> None:
        """Kill ffmpeg now (the job was cancelled); nothing is kept."""
        if self._timer is not None:
            self._timer.cancel()
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                pass
        self._close_log()
        for p in (self.path + ".part", self._log_path):
            try:
                os.unlink(p)
            except OSError:
                pass


def start_at_first_reset(duel, recorder: Recorder, state: dict, *, clock: Callable[[], float] = time.monotonic,
                         start: Callable[[], bool] | None = None,
                         on_start: Callable[[], None] | None = None) -> None:
    """Make ``recorder`` start when ``duel.reset()`` is first called.

    ``state`` is updated with ``"tried"`` (``recorder.start`` was called), ``"on"`` (it returned
    true) and ``"t0"`` (the wall-clock time it started), the shape ``runner._play`` uses.  A
    recorder problem must not break the game: pass a ``start`` that catches its exceptions.
    """
    reset = duel.reset
    start = start or recorder.start

    def first_reset(*args, **kwargs):
        out = reset(*args, **kwargs)
        duel.reset = reset
        if not state.get("tried"):
            state["tried"] = True
            if on_start is not None:
                on_start()
            state["on"] = start()
            state["t0"] = clock()
        return out

    duel.reset = first_reset


def retime_to_game(recorder: Recorder, video: RecordResult, decisions: int, elapsed: float,
                   decisions_per_second: int = 30) -> bool:
    """Stretch ``video`` so ``decisions`` look like game time (the game runs faster than real time).

    ``elapsed`` is the wall-clock time since the first reset.  A failure keeps the original file
    and returns false; the caller only warns."""
    if not video.ok or elapsed <= 0:
        return False
    factor = float(decisions) / float(decisions_per_second) / float(elapsed)
    try:
        if not recorder.retime(factor):
            return False
    except Exception:                                      # noqa: BLE001
        return False
    video.seconds = round(video.seconds * factor, 1)
    return True
