"""The hosted runner's core: a job queue, the safe-submit checks, and a worker that plays one match.

No HTTP here (see ``ssbu_gym.server``).  The server process never imports or runs submitted code: a
zip is only unpacked for its manifest, and every run of the policy (the ``check``, the match) happens
in the sandbox process (``ssbu_gym.sandbox``).  One job runs at a time, under the machine's game lock.

Job life: ``queued -> validating -> (rejected | queued (waiting for the game) -> running -> done | failed)``.
A match is ``episodes`` games of the tournament rules (3 stocks, 3 minutes; ``ssbu_gym.rules``).  It is capped
at ``max_match_seconds`` of wall clock (game start-up is not part of it but has its own timeout, and the whole job
has a hard cap).  A capped match is ``time_capped``: dev feedback, never rankable.

Sizing: a full 3-minute game is 5400 decisions, about 2 to 3 minutes of wall clock plus start-up; the default is one
game.  The job cap is start-up (150 s) + the match cap + 150 s for the reset retries and wrap-up.

The game, the policy, the recorder and the validator are injected (``Backends``), so all of this is
tested with fakes and a fake clock.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
import zipfile
from dataclasses import asdict, dataclass
from typing import Any, Callable

from ssbu_gym import arena, duel, launch, match, participant, record, rules, sandbox, submission

log = logging.getLogger("ssbu_gym.runner")

DEFAULT_SPOOL = "runner_spool"
GAME_LOCK = "/tmp/ssbu_game.lock"
HD_MENU_SPEED = float(os.environ.get("SSBU_MENU_SPEED_HD") or 1.25)     # see docker-compose.yml: menu fps / 60
ACTIVE = ("queued", "validating", "running")
TERMINAL = ("done", "failed", "rejected")
JOB_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")
CPU_SPEC = re.compile(r"cpu:([1-9])(?::([a-z][a-z0-9_]{1,24}))?")
ARTIFACTS = ("result.json", "video.mp4")
LOG_LIMIT = 64 * 1024
INFRA = "the match runner had a problem; this is not your bot's fault, please try again later"
NOT_RANKABLE = "hosted run: dev feedback only, not rankable"


class RunnerError(Exception):
    """The service cannot start (no sandbox, bad configuration)."""


class Rejected(Exception):
    """A request the service refuses; ``code`` is the HTTP status, ``message`` is safe to show."""

    def __init__(self, code: int, message: str, job: "Job | None" = None):
        super().__init__(message)
        self.code, self.message, self.job = code, message, job


class JobAborted(Exception):
    """The supervisor ended the job (start-up timeout, job cap)."""


@dataclass
class Config:
    spool: str = DEFAULT_SPOOL
    max_upload_bytes: int = 50 << 20
    keep_hours: float = 48.0
    opponent: str = "cpu:7"
    episodes: int = 1                       # games (3 stocks, 3 minutes each)
    steps: int = arena.EPISODE_STEPS        # decisions on a game's clock (5400 = 3 minutes); the most a job may ask for
    seed: int = 0
    max_match_seconds: float = 300.0        # two full-length games (104-143 s each measured)
    startup_timeout: float = 150.0
    job_timeout: float = 600.0              # from the game lock to the end: start-up + match + wrap-up
    lock_path: str = GAME_LOCK
    lock_wait_seconds: float = 3600.0
    lock_poll: float = 2.0
    max_queue: int = 20                     # queued + running jobs, all clients
    per_client_active: int = 1
    per_ip_active: int = 5                  # backstop for one network (a school) whose users give different authors
    per_client_per_hour: int = 20
    decisions: int = 100                    # synthetic decisions the check runs
    window: tuple | None = None             # game window size (w, h)
    hd_window: tuple = (1280, 720)          # the window of a job that asked for a high-resolution video
    record_video: bool = True
    max_video_seconds: float = record.MAX_SECONDS   # the video is the first N seconds of the match
    max_spool_bytes: int = 5 << 30                  # oldest finished jobs go first when the spool is bigger

    def __post_init__(self):
        self.spool = os.path.abspath(os.path.expanduser(self.spool))
        if not CPU_SPEC.fullmatch(self.opponent):
            raise RunnerError(f"--opponent {self.opponent!r}: use cpu:<level 1-9> or cpu:<level>:<character>")
        for name in ("episodes", "steps", "max_queue", "per_client_active", "per_ip_active", "per_client_per_hour"):
            if int(getattr(self, name)) < 1:
                raise RunnerError(f"{name} must be at least 1")
        for name in ("max_match_seconds", "startup_timeout", "job_timeout", "max_upload_bytes",
                     "max_video_seconds", "max_spool_bytes"):
            if float(getattr(self, name)) <= 0:
                raise RunnerError(f"{name} must be positive")


@dataclass
class Job:
    id: str
    client: str                              # who: "a:<hash of author+linkedin>", a token hash, or "ip:<address>"; never a token
    sha256: str
    size: int
    created: float
    status: str = "queued"
    message: str = "queued"
    started: float | None = None
    finished: float | None = None
    has_result: bool = False
    has_video: bool = False
    ip: str = ""                             # the caller's network address (the per-network limit)
    device: str = ""                         # a salted hash of the caller's computer id (the per-computer limit)
    hd: bool = False                         # a high-resolution video was asked for (--hd)
    steps: int = 0                           # decisions asked for at submit (--seconds x 30); 0 = the server's default
    opponent: str = ""                       # "cpu:<level>[:<character>]" asked for at submit; "" = the server's default


@dataclass
class Backends:
    """What touches the outside world; every field is replaceable in tests."""
    validate: Callable[[str], tuple]         # zip path -> (ok, readable lines); runs the policy sandboxed
    make_policy: Callable[[str], Any]        # submission directory -> policy (reset/act/close)
    make_game: Callable[[str], Any]          # match string -> a game, not started yet (start/make_duel/stop)
    make_recorder: Callable[[str], Any]      # video path -> start() -> bool, stop() -> RecordResult, abort()


def default_backends(cfg: Config) -> Backends:
    def validate(path: str) -> tuple:
        lines: list = []
        ok = participant.check(path, decisions=cfg.decisions, sandbox=True, out=lines.append)
        return ok, lines

    def make_game(matchstr: str, hd: bool = False):
        if hd:       # a bigger window: the menus run slower, so the menu walk's button holds are longer
            return launch.Game(matchstr, speed=4, window=cfg.hd_window, menu_speed=HD_MENU_SPEED,
                               log=lambda m: log.info("game: %s", m))
        return launch.Game(matchstr, speed=4, window=cfg.window, log=lambda m: log.info("game: %s", m))

    def make_recorder(path: str, hd: bool = False):
        return record.Recorder(path, max_seconds=cfg.max_video_seconds, **({"hd": True} if hd else {}))

    return Backends(validate=validate, make_policy=lambda d: sandbox.SandboxedPolicy(d),
                    make_game=make_game, make_recorder=make_recorder)


# -- helpers ------------------------------------------------------------------------------------
_PATH = re.compile(r"(?:/[\w.+@=~-]+)+/([\w.+-]+)")


def scrub(text: str, limit: int = 3000) -> str:
    """Text safe to show a contestant: directories removed, length capped."""
    text = _PATH.sub(r"<dir>/\1", str(text))
    return text if len(text) <= limit else text[:limit] + " [...]"


def parse_opponent(spec: str) -> tuple:
    m = CPU_SPEC.fullmatch(spec)
    if not m:
        raise RunnerError(f"bad opponent {spec!r}")
    if m.group(2) and m.group(2) not in rules.CHARACTERS:
        raise RunnerError(f"bad opponent {spec!r}: unknown character (one of {', '.join(rules.CHARACTERS)})")
    return int(m.group(1)), m.group(2) or "donkey"


def _recorder_call(fn: Callable[[], Any], failed: Any) -> Any:
    """A recorder problem never fails a job: whatever it raises, the match goes on without a video."""
    try:
        return fn()
    except Exception:                                      # noqa: BLE001
        log.exception("the recorder failed")
        return failed


def check_zip(path: str) -> str | None:
    """Why an uploaded file cannot be a submission zip (central directory only; nothing is unpacked)."""
    try:
        if not zipfile.is_zipfile(path):
            return "the upload is not a zip file"
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError):
        return "the upload is not a readable zip file"
    if len(infos) > submission.MAX_FILES:
        return f"the zip has {len(infos)} entries; the limit is {submission.MAX_FILES}"
    total = sum(i.file_size for i in infos) / 1e6
    if total > submission.MAX_SIZE_MB:
        return f"the zip unpacks to {total:.0f} MB; the limit is {submission.MAX_SIZE_MB} MB"
    for i in infos:
        n = i.filename
        if n.startswith("/") or "\\" in n or "\0" in n or ".." in n.split("/"):
            return "the zip has an unsafe file path"
    return None


class GameLock:
    """``flock`` on the machine's game lock, the same lock the arena scripts take."""

    def __init__(self, path: str):
        self.path, self.fd = path, None

    def try_acquire(self) -> bool:
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o664)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return False
        os.ftruncate(fd, 0)
        os.write(fd, f"ssbu-runner {os.getpid()} {time.time():.0f}\n".encode())
        self.fd = fd
        return True

    def release(self) -> None:
        if self.fd is not None:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            finally:
                os.close(self.fd)
                self.fd = None


class JobContext:
    """What the supervisor knows about a running job: its phase, and what to kill if it hangs."""

    def __init__(self, clock: Callable[[], float], startup_timeout: float, job_timeout: float):
        self.clock, self.startup_timeout, self.job_timeout = clock, startup_timeout, job_timeout
        self.t0 = clock()
        self.phase, self.phase_since = "playing", self.t0
        self.reason: str | None = None
        self._closers: list = []
        self._lock = threading.Lock()

    def set_phase(self, phase: str) -> None:
        self.phase, self.phase_since = phase, self.clock()

    def track(self, closer: Callable[[], None]) -> None:
        with self._lock:
            if self.reason is None:
                self._closers.append(closer)
                return
        self._close(closer)                                # already aborted: do not leave it running

    def overdue(self) -> str | None:
        now = self.clock()
        if now - self.t0 > self.job_timeout:
            return f"the job exceeded its {self.job_timeout:.0f} s limit"
        if self.phase == "starting" and now - self.phase_since > self.startup_timeout:
            return f"the game did not start within {self.startup_timeout:.0f} s"
        return None

    @staticmethod
    def _close(closer) -> None:
        try:
            closer()
        except Exception:                                  # noqa: BLE001
            log.exception("closing a job resource failed")

    def abort(self, reason: str) -> None:
        with self._lock:
            self.reason = reason
            closers, self._closers = self._closers[::-1], []
        for c in closers:
            self._close(c)


# -- the service --------------------------------------------------------------------------------
class Service:
    def __init__(self, cfg: Config, backends: Backends | None = None, *,
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time,
                 require_sandbox: bool = True):
        if require_sandbox:
            ok, why = sandbox.available()
            if not ok:
                raise RunnerError(f"this machine cannot sandbox submissions ({why}); the runner will not run "
                                  "untrusted code without it")
        self.cfg, self.clock, self.wall = cfg, clock, wall
        self.backends = backends or default_backends(cfg)
        self.jobs_dir = os.path.join(cfg.spool, "jobs")
        self.incoming = os.path.join(cfg.spool, "incoming")
        for d in (cfg.spool, self.jobs_dir, self.incoming):
            os.makedirs(d, mode=0o700, exist_ok=True)
        self._lock = threading.RLock()
        self._wake = threading.Condition(self._lock)
        self._jobs: dict[str, Job] = {}
        self._queue: list[str] = []                        # ids waiting for the worker, oldest first
        self._current: str | None = None
        self._uploads: dict[str, int] = {}
        self._uploading: dict[tuple, int] = {}     # uploads in flight, by ("ip" | "device", value)
        self._auth_failures: dict[str, list] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ctx: JobContext | None = None
        self._load()

    # -- storage ---------------------------------------------------------------------------------
    def path(self, job_id: str, name: str) -> str:
        """A file of a job.  The id must be one this service made, the name one of its own."""
        if not JOB_ID.fullmatch(job_id) or name not in ("submission.zip", "src", "job.json", "log.txt", *ARTIFACTS):
            raise ValueError("bad job path")
        return os.path.join(self.jobs_dir, job_id, name)

    def _save(self, job: Job) -> None:
        tmp = self.path(job.id, "job.json") + ".tmp"
        with open(tmp, "w") as f:
            json.dump(asdict(job), f)
        os.replace(tmp, self.path(job.id, "job.json"))

    def _load(self) -> None:
        for name in sorted(os.listdir(self.jobs_dir)):
            if not JOB_ID.fullmatch(name):
                continue
            try:
                with open(self.path(name, "job.json")) as f:
                    job = Job(**json.load(f))
            except (OSError, ValueError, TypeError):
                continue
            if job.id != name:
                continue
            self._jobs[job.id] = job
        for job in sorted(self._jobs.values(), key=lambda j: j.created):
            if job.status == "queued":
                self._queue.append(job.id)
            elif job.status in ("validating", "running"):
                job.status, job.message, job.finished = "failed", "the service restarted during this job; please submit again", self.wall()
                self._save(job)
                shutil.rmtree(self.path(job.id, "src"), ignore_errors=True)      # the killed run's leftovers
                for leftover in ("video.mp4.part", "video.mp4.ffmpeg.log", "result.json.tmp"):
                    with contextlib.suppress(OSError):
                        os.unlink(os.path.join(self.jobs_dir, job.id, leftover))

    def _log(self, job: Job, text: str) -> None:
        path = self.path(job.id, "log.txt")
        try:
            size = os.path.getsize(path) if os.path.exists(path) else 0
            if size >= LOG_LIMIT:
                return
            line = f"{time.strftime('%H:%M:%S')} {text}\n"[: LOG_LIMIT - size]
            with open(path, "a") as f:
                f.write(line if size + len(line) < LOG_LIMIT else line + "[log truncated]\n")
        except OSError:
            pass

    def _set(self, job: Job, status: str, message: str) -> None:
        with self._lock:
            job.status, job.message = status, message
            if status in TERMINAL:
                job.finished = self.wall()
            self._save(job)
        self._log(job, f"{status}: {message}")

    # -- admission (called by the HTTP layer) ------------------------------------------------------
    def _active(self, client: str | None = None) -> list:
        return [j for j in self._jobs.values() if j.status in ACTIVE and (client is None or j.client == client)]

    def _duplicate(self, client: str, sha: str, opponent: str = "", steps: int = 0, hd: bool = False) -> Job | None:
        for j in self._jobs.values():
            if (j.client == client and j.sha256 == sha and j.status != "failed"
                    and (j.opponent or self.cfg.opponent) == (opponent or self.cfg.opponent)
                    and (j.steps or self.cfg.steps) == (steps or self.cfg.steps) and j.hd == hd):
                return j
        return None

    def _check_limits(self, client: str, mine: int, ip: str = "", device: str = "") -> None:
        active = self._active(client)
        if len(active) + self._uploads.get(client, 0) - mine >= self.cfg.per_client_active:
            raise Rejected(429, "you already have a job queued or running"
                                + (f" (job {active[0].id})" if active else "")
                                + f": wait for it to finish (at most {self.cfg.per_client_active} at a time)")
        for attr, value, cap, what in (("device", device, self.cfg.per_client_active, "this computer already has a job queued or running"),
                                       ("ip", ip, self.cfg.per_ip_active,
                                        f"too many jobs from your network (at most {self.cfg.per_ip_active} at a time)")):
            if value and sum(1 for j in self._active() if getattr(j, attr) == value) + self._uploading.get((attr, value), 0) - mine >= cap:
                raise Rejected(429, what)
        if len(self._active()) + sum(self._uploads.values()) - mine >= self.cfg.max_queue:
            raise Rejected(429, f"the queue is full ({self.cfg.max_queue} jobs): try again later")
        hour = self.wall() - 3600
        if sum(1 for j in self._jobs.values() if j.client == client and j.created > hour) >= self.cfg.per_client_per_hour:
            raise Rejected(429, f"at most {self.cfg.per_client_per_hour} submissions per hour")

    @contextlib.contextmanager
    def uploading(self, client: str, sha_hint: str | None = None, opponent: str = "", ip: str = "", device: str = "",
                  steps: int = 0, hd: bool = False):
        """Reserve a slot before the body is read.  Yields the existing job when ``sha_hint`` names a
        duplicate (then there is nothing to read); raises ``Rejected(429)`` when over a limit."""
        with self._lock:
            dup = self._duplicate(client, sha_hint, opponent, steps, hd) if sha_hint else None
            if dup is None:
                self._check_limits(client, 0, ip, device)
                self._uploads[client] = self._uploads.get(client, 0) + 1
                for key in (("ip", ip), ("device", device)):
                    self._uploading[key] = self._uploading.get(key, 0) + 1
        try:
            yield dup
        finally:
            if dup is None:
                with self._lock:
                    self._uploads[client] -= 1
                    for key in (("ip", ip), ("device", device)):
                        self._uploading[key] -= 1

    def submit(self, client: str, tmp_path: str, sha256: str, size: int, opponent: str = "", ip: str = "",
               device: str = "", steps: int = 0, hd: bool = False) -> tuple:
        """Queue an uploaded file (inside an ``uploading`` block).  Returns ``(job, created)``; the file
        is moved into the job on success and is the caller's to delete otherwise."""
        why = check_zip(tmp_path)
        if why:
            raise Rejected(400, why)
        with self._lock:
            dup = self._duplicate(client, sha256, opponent, steps, hd)
            if dup is not None:
                return dup, False
            self._check_limits(client, 1, ip, device)
            job = Job(id=secrets.token_urlsafe(16), client=client, sha256=sha256, size=size, created=self.wall(),
                      opponent=opponent, ip=ip, device=device, steps=steps, hd=hd)
            os.makedirs(os.path.dirname(self.path(job.id, "job.json")), mode=0o700)
            os.replace(tmp_path, self.path(job.id, "submission.zip"))
            self._jobs[job.id] = job
            self._queue.append(job.id)
            self._save(job)
            self._wake.notify_all()
        self._log(job, f"queued: {size} bytes, sha256 {sha256}")
        return job, True

    def auth_failed(self, ip: str) -> bool:
        """Record a failed token; True when this address has failed too often lately (answer 429)."""
        now = self.clock()
        with self._lock:
            hits = [t for t in self._auth_failures.get(ip, []) if now - t < 60] + [now]
            self._auth_failures[ip] = hits
            if len(self._auth_failures) > 10000:
                self._auth_failures = {ip: hits}
            return len(hits) > 10

    # -- reading ---------------------------------------------------------------------------------
    def get(self, job_id: str, client: str | None) -> Job | None:
        """The job if the id is well formed, exists and belongs to ``client`` (any, if ``None``); else None (a 404)."""
        if not JOB_ID.fullmatch(job_id or ""):
            return None
        with self._lock:
            job = self._jobs.get(job_id)
            return job if job is not None and (client is None or job.client == client) else None

    def view(self, job: Job) -> dict:
        with self._lock:
            position = self._queue.index(job.id) + (1 if self._current else 0) if job.id in self._queue else 0
            return {"id": job.id, "status": job.status, "message": job.message,
                    "position": position,
                    "created": job.created, "started": job.started, "finished": job.finished,
                    "sha256": job.sha256, "result": job.has_result, "video": job.has_video}

    def artifact(self, job: Job, name: str) -> str | None:
        have = job.has_result if name == "result.json" else job.has_video
        return self.path(job.id, name) if name in ARTIFACTS and have else None

    def health(self) -> dict:
        with self._lock:
            return {"ok": True, "jobs_active": len(self._active()), "max_queue": self.cfg.max_queue}

    # -- the worker ------------------------------------------------------------------------------
    def start(self) -> "Service":
        self._thread = threading.Thread(target=self._loop, name="ssbu-runner-worker", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        with self._wake:
            self._wake.notify_all()
        ctx = self._ctx
        if ctx is not None:
            ctx.abort("the service is shutting down")
        if self._thread is not None:
            self._thread.join(20)

    def _loop(self) -> None:
        next_cleanup = 0.0
        while not self._stop.is_set():
            if self.clock() >= next_cleanup:
                next_cleanup = self.clock() + 60
                try:
                    self.cleanup()
                except Exception:                          # noqa: BLE001
                    log.exception("cleanup failed")
            with self._wake:
                if not self._queue:
                    self._wake.wait(1.0)
                    continue
                job = self._jobs[self._queue.pop(0)]
                self._current = job.id
            try:
                self._run(job)
            except Exception:                              # noqa: BLE001
                log.exception("job %s crashed", job.id)
                self._finish(job, "failed", INFRA)
            finally:
                with self._lock:
                    self._current = None
                self._ctx = None

    def _finish(self, job: Job, status: str, message: str) -> None:
        shutil.rmtree(self.path(job.id, "src"), ignore_errors=True)
        with self._lock:
            job.has_result = os.path.isfile(self.path(job.id, "result.json"))
            job.has_video = os.path.isfile(self.path(job.id, "video.mp4"))
        self._set(job, status, message)

    def _run(self, job: Job) -> None:
        cfg = self.cfg
        self._set(job, "validating", "checking your bot in the sandbox")
        ok, lines = self.backends.validate(self.path(job.id, "submission.zip"))
        if not ok:
            self._finish(job, "rejected", scrub("\n".join(lines)))
            return
        lock, t_wait, announced = GameLock(cfg.lock_path), self.clock(), False
        while not lock.try_acquire():
            if not announced:
                announced = True
                self._set(job, "queued", "queued (waiting for the game)")
            if self._stop.is_set() or self.clock() - t_wait > cfg.lock_wait_seconds:
                self._finish(job, "failed", "the game stayed busy for too long; please try again later")
                return
            self._stop.wait(cfg.lock_poll)
        try:
            job.started = self.wall()
            self._set(job, "running", "starting the game")
            ctx = self._ctx = JobContext(self.clock, cfg.startup_timeout, cfg.job_timeout)
            try:
                outcome = self._supervise(ctx, lambda: self._play(job, ctx))
            except JobAborted as exc:
                self._finish(job, "failed", f"{INFRA} ({exc})")
                return
            except submission.SubmissionError as exc:
                self._finish(job, "rejected", scrub(f"your bot could not be loaded: {exc}"))
                return
            except Exception as exc:                       # noqa: BLE001
                log.exception("job %s failed", job.id)
                self._log(job, f"infrastructure error: {type(exc).__name__}: {exc}")
                self._finish(job, "failed", INFRA)
                return
        finally:
            lock.release()
        self._finish(job, outcome["status"], outcome["message"])

    def _supervise(self, ctx: JobContext, fn: Callable[[], Any]) -> Any:
        """Run ``fn`` in a thread; on a start-up or job timeout kill what it started and give up on it."""
        box: dict = {}

        def target():
            try:
                box["out"] = fn()
            except BaseException as exc:                   # noqa: BLE001
                box["exc"] = exc

        t = threading.Thread(target=target, name="ssbu-runner-job", daemon=True)
        t.start()
        while t.is_alive():
            t.join(0.05)
            reason = ctx.overdue()
            if reason and ctx.reason is None:
                ctx.abort(reason)
                t.join(15)
                raise JobAborted(reason)
        if ctx.reason:
            raise JobAborted(ctx.reason)
        if "exc" in box:
            raise box["exc"]
        return box["out"]

    # -- one match -------------------------------------------------------------------------------
    def _play(self, job: Job, ctx: JobContext) -> dict:
        cfg, be = self.cfg, self.backends
        directory = submission.extract(self.path(job.id, "submission.zip"), self.path(job.id, "src"))
        manifest = submission.read_manifest(directory)
        char = manifest.get("character", "donkey")
        opponent = job.opponent or cfg.opponent
        steps = job.steps or cfg.steps
        hd_kw = {"hd": True} if job.hd else {}
        level, cpu_char = parse_opponent(opponent)
        matchstr = launch.solo_match(level, char, cpu_char)
        try:
            policy = be.make_policy(directory)
        except sandbox.SandboxError as exc:                # passed the check, but does not load in the match
            raise submission.SubmissionError(str(exc)) from None
        ctx.track(policy.close)
        holder: dict = {"game": None}

        def start_game():
            if ctx.reason is not None:
                raise JobAborted(ctx.reason)                # no restarts after the supervisor gave up
            game = holder["game"] = be.make_game(matchstr, **hd_kw)
            ctx.track(game.stop)                            # so a start-up that hangs can be killed
            ctx.set_phase("starting")
            try:
                game.start(attempts=2, menu_timeout=60.0)
            finally:
                ctx.set_phase("playing")

        def stop_game():
            game, holder["game"] = holder["game"], None
            if game is not None:
                game.stop()

        def make(players):
            if holder["game"] is None:                     # restarted after an infrastructure error
                start_game()
            d = holder["game"].make_duel(players, max_steps=steps)
            if recorder is not None and not rec["on"] and not rec["tried"]:
                reset = d.reset

                def first_reset(*a, **k):                   # the video starts at the first decision, not at the menu or the reset
                    out = reset(*a, **k)
                    d.reset = reset
                    if not rec["tried"]:
                        rec["tried"] = True
                        ctx.track(recorder.abort)
                        rec["on"] = _recorder_call(recorder.start, False)
                        rec["t0"] = self.clock()
                    return out
                d.reset = first_reset
            return d

        infra_errors: list = []
        rec = {"on": False, "tried": False, "t0": 0.0}

        def infra(exc):
            infra_errors.append(f"{type(exc).__name__}: {exc}")
            self._log(job, f"game problem, restarting: {infra_errors[-1][:300]}")
            stop_game()

        recorder = be.make_recorder(self.path(job.id, "video.mp4"), **hd_kw) if cfg.record_video else None
        video = record.RecordResult(False, "video recording is switched off")
        t0 = self.clock()
        try:
            start_game()
            deadline = self.clock() + cfg.max_match_seconds
            res = match.play_match(policy, duel.CPU(level), make, episodes=cfg.episodes, seed=cfg.seed,
                                   on_infra_error=infra, deadline=deadline, clock=self.clock)
        finally:
            if rec["on"]:
                video = _recorder_call(recorder.stop, record.RecordResult(False, "the recorder failed"))
            elif recorder is not None:
                video = record.RecordResult(False, getattr(recorder, "reason", "") or "the recorder failed")
            stop_game()
            policy.close()
        scored = [e for e in res.episodes if not e.void]
        if video.ok and scored:                            # stretch the video to real time
            factor = sum(e.steps for e in scored) / rules.DECISIONS_PER_SECOND / max(self.clock() - rec["t0"], 1e-6)
            if _recorder_call(lambda: recorder.retime(factor), False):
                video.seconds = round(video.seconds * factor, 1)
        if not scored:
            self._log(job, "no episode could be played: " + "; ".join(infra_errors[-3:]))
            return {"status": "failed", "message": INFRA + " (the game could not play an episode)"}
        out = self._result(job, manifest, res, video, infra_errors, round(self.clock() - t0))
        tmp = self.path(job.id, "result.json") + ".tmp"
        with open(tmp, "w") as f:
            json.dump(out, f, indent=1, default=str)
        os.replace(tmp, self.path(job.id, "result.json"))
        return {"status": "done", "message": self._summary(out)}

    def _result(self, job: Job, manifest: dict, res: match.MatchResult, video, infra_errors: list,
                seconds: int) -> dict:
        cfg = self.cfg
        episodes = []
        for e in res.episodes:
            d = dict(e.__dict__)
            d["error"] = ("game/infrastructure failure" if e.void else scrub(e.error, 500)) if e.error else None
            episodes.append(d)
        capped = res.time_capped
        steps = job.steps or self.cfg.steps
        complete = res.complete and len(res.episodes) == cfg.episodes     # never true when capped
        return {"format": arena.RESULT_FORMAT, "a": "submission", "b": job.opponent or cfg.opponent,
                "competitors": {"a": {"kind": "submission", "sha256": job.sha256, "name": manifest["name"],
                                      "version": manifest["version"], "character": manifest.get("character", "donkey"),
                                      "author": manifest.get("author", ""), "linkedin": manifest.get("linkedin", "")},
                                "b": {"spec": job.opponent or cfg.opponent, "kind": "cpu"}},
                "seed": cfg.seed, "steps_per_episode": steps, "episodes_requested": cfg.episodes,
                "rules": dict(rules.RULES, game_steps=steps, standard=steps == rules.GAME_STEPS),
                "sandbox": True, "fault_penalty": match.FAULT_PENALTY,
                "score_formula": rules.SCORE_FORMULA,
                "seconds": seconds, "complete": complete, "time_capped": capped,
                "rankable": False, "note": NOT_RANKABLE + (": time-capped" if capped else ""),
                "fatal": None, "infra_errors": [f"game problem {i + 1}" for i in range(len(infra_errors))],
                "summary": res.summary(), "episodes": episodes,
                "hosted": {"job": job.id, "sha256": job.sha256, "time_capped": capped, "video": video.ok,
                           "video_reason": "" if video.ok else video.reason,
                           "video_seconds": video.seconds if video.ok else 0.0,
                           "video_truncated": bool(video.ok and video.truncated),
                           "max_match_seconds": cfg.max_match_seconds}}

    @staticmethod
    def _summary(out: dict) -> str:
        s = out["summary"]
        g = s["games"]
        verdict = {"a": "your bot wins", "b": f"{out['b']} wins", None: "a draw"}[s["winner"]]
        one = [e for e in out["episodes"] if not e["void"]]
        if len(one) == 1 and out["episodes_requested"] == 1:           # one game: say it in stocks
            e = one[0]
            text = (f"{verdict}: stocks left you {e['a']['stocks_left']}, {out['b']} {e['b']['stocks_left']} "
                    f"(you took {e['a']['kos']}, lost {e['a']['deaths']}); damage {e['a']['percent']:.0f}% vs "
                    f"{e['b']['percent']:.0f}%; {e['steps'] // 30} s of game time, ended on {e['end_reason']}")
        else:
            text = (f"games: your bot {g['a']}, {out['b']} {g['b']}, draws {g['draws']} ({verdict}"
                    + (f" on {s['decided_by']}" if s["decided_by"] else "") + f"); tiebreak {s['a']['score']:+.1f} vs "
                    f"{s['b']['score']:+.1f} over {s['episodes']}/{out['episodes_requested']} games")
        if out["time_capped"]:
            text += f"; time-capped at {out['hosted']['max_match_seconds']:.0f} s: not rankable, dev feedback only"
        elif not out["complete"]:
            text += "; incomplete (a game failure voided an episode): not rankable"
        if s["faults"]["a"]:
            text += f"; {s['faults']['a']} policy fault(s)"
        h = out["hosted"]
        if h["video"] and h["video_truncated"]:
            text += f"; the video shows the first {h['video_seconds']:.0f} s of the match"
        return text

    # -- retention -------------------------------------------------------------------------------
    def _spool_bytes(self) -> int:
        total = 0
        for root, _, files in os.walk(self.cfg.spool):
            for f in files:
                try:
                    total += os.lstat(os.path.join(root, f)).st_size
                except OSError:
                    pass
        return total

    def _enforce_budget(self) -> None:
        """Over ``max_spool_bytes``: delete the oldest finished jobs (never a queued or running one)."""
        if self._spool_bytes() <= self.cfg.max_spool_bytes:
            return
        with self._lock:
            done = sorted((j for j in self._jobs.values() if j.status in TERMINAL),
                          key=lambda j: j.finished or j.created)
        for j in done:
            with self._lock:
                self._jobs.pop(j.id, None)
            shutil.rmtree(os.path.join(self.jobs_dir, j.id), ignore_errors=True)
            log.info("spool over budget: deleted job %s", j.id)
            if self._spool_bytes() <= self.cfg.max_spool_bytes:
                break

    def cleanup(self) -> int:
        """Delete finished jobs older than ``keep_hours`` and stray spool files; returns jobs removed."""
        cutoff = self.wall() - self.cfg.keep_hours * 3600
        with self._lock:
            old = [j for j in self._jobs.values() if j.status in TERMINAL and (j.finished or j.created) < cutoff]
            for j in old:
                del self._jobs[j.id]
        for j in old:
            shutil.rmtree(os.path.join(self.jobs_dir, j.id), ignore_errors=True)
        self._enforce_budget()
        stale = self.wall() - 3600                         # leftovers of a crash or an abandoned upload
        for directory in (self.jobs_dir, self.incoming):
            for name in os.listdir(directory):
                p = os.path.join(directory, name)
                try:
                    if (directory == self.incoming or name not in self._jobs) and os.stat(p).st_mtime < stale:
                        shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.unlink(p)
                except OSError:
                    pass
        return len(old)

