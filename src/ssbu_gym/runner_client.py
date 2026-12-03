"""Client of the hosted runner: ``ssbu-arena submit``.

Checks the bot locally first (same messages as ``ssbu-arena check``), packs a folder into a zip, uploads
it, and with ``--wait`` polls the job, downloads ``result.json`` and ``video.mp4`` and prints a summary.
Stdlib only.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import shutil
import tempfile
import time
import urllib.parse
import zipfile
from typing import Callable

from ssbu_gym import participant

EXIT_OK, EXIT_BAD_SUBMISSION, EXIT_BAD_SETUP, EXIT_INCOMPLETE = 0, 1, 2, 3
MAX_DOWNLOAD = 200 << 20            # a 5-minute HD video is at most 140 MB

#: The organiser's hosted test service.  ``--server`` or ``SSBU_RUNNER_URL`` replaces it.
DEFAULT_SERVER = "https://ssbu.yuxuanz.xyz"


class ClientError(Exception):
    """Something to tell the user in one line (no traceback)."""


def run_name(result: dict) -> str:
    """``<bot>_v_<opponent>``, from a result: ``dk-rl-ppo-b1_v_cpu9-robot``, ``mybot_v_otherbot``."""
    def clean(x: str) -> str:
        x = "".join(c if c.isalnum() or c in "-._" else "-" for c in str(x).replace(":", "")).strip("-._")
        return x[:40] or "x"
    comp = result.get("competitors") or {}
    a = (comp.get("a") or {}).get("name") or "bot"
    b = comp.get("b") or {}
    spec = b.get("name") or b.get("spec") or "cpu"
    if str(spec).startswith("cpu:"):
        spec = str(spec)[4:].replace(":", "-")
        spec = "cpu" + spec
    return f"{clean(a)}_v_{clean(spec)}"


def unique_dir(base: str) -> str:
    """``base``, or ``base_2``, ``base_3`` ... : earlier results are never overwritten."""
    path, n = base, 1
    while os.path.exists(path):
        n += 1
        path = f"{base}_{n}"
    return path


def _connect(base: str, timeout: float) -> tuple:
    u = urllib.parse.urlsplit(base)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ClientError(f"--server must look like http://host:port, got {base!r}")
    cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    return cls(u.hostname, u.port, timeout=timeout), u.netloc


def _explain(status: int, body: bytes, headers) -> str:
    try:
        said = json.loads(body).get("error", "")
    except (ValueError, AttributeError):
        said = ""
    hint = {401: "this server wants a token: set SSBU_RUNNER_TOKEN",
            413: "the zip is larger than the server accepts",
            429: "the server says to slow down" + (f" (retry in {headers.get('Retry-After')} s)"
                                                   if headers.get("Retry-After") else ""),
            411: "the server needs a Content-Length", 415: "the server wants the zip as application/zip"}.get(status, "")
    return f"server answered {status}: {said or hint}" + (f" ({hint})" if said and hint else "")


#: ``X-Author`` / ``X-Linkedin`` of the bot being submitted: how the server tells people on one network apart.
_IDENTITY: dict[str, str] = {}


def _device_id() -> str:
    """A hash of this computer's id with a project salt (the id itself never leaves the machine); "" where there is none."""
    for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            with open(path) as f:
                mid = f.read().strip()
        except OSError:
            continue
        if mid:
            return hashlib.sha256(("ssbu-gym:" + mid).encode()).hexdigest()[:32]
    return ""


def _identity_of(zip_path: str) -> dict[str, str]:
    """The author and LinkedIn address in the zip's submission.json, and this computer's hashed id, as request headers."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            name = next(n for n in z.namelist() if n == "submission.json" or n.endswith("/submission.json"))
            info = z.getinfo(name)
            m = json.loads(z.read(name)) if info.file_size <= (1 << 20) else {}
    except (StopIteration, OSError, ValueError, zipfile.BadZipFile):
        return {}
    out = {"X-Device": _device_id()} if _device_id() else {}
    for key, header in (("author", "X-Author"), ("linkedin", "X-Linkedin")):
        if isinstance(m.get(key), str) and m[key].strip():
            out[header] = urllib.parse.quote(m[key].strip()[:300])
    return out


def request(base: str, method: str, path: str, token: str | None = None, *, body=None,
            headers: dict | None = None, timeout: float = 30.0, sink=None):
    """One request.  Returns ``(status, headers, body bytes)``; with ``sink`` (a file) the body is streamed
    into it (at most ``MAX_DOWNLOAD`` bytes) and the bytes returned are empty."""
    conn, netloc = _connect(base, timeout)
    h = dict(_IDENTITY, **(headers or {}))
    if token:
        h["Authorization"] = f"Bearer {token}"
    try:
        try:
            conn.request(method, path, body=body, headers=h)
        except (BrokenPipeError, ConnectionResetError):
            pass                                           # the server may have answered early (413...)
        resp = conn.getresponse()
        if sink is not None and resp.status == 200:
            total = 0
            while True:
                block = resp.read(65536)
                if not block:
                    break
                total += len(block)
                if total > MAX_DOWNLOAD:
                    raise ClientError("the download is larger than expected: stopped")
                sink.write(block)
            return resp.status, resp.headers, b""
        return resp.status, resp.headers, resp.read(1 << 20)
    except ConnectionRefusedError:
        raise ClientError(f"cannot connect to {netloc}: connection refused (is the server running?)") from None
    except (OSError, http.client.HTTPException) as exc:
        raise ClientError(f"cannot talk to {netloc}: {type(exc).__name__}: {exc}") from None
    finally:
        conn.close()


def _json(status: int, headers, body: bytes, ok=(200, 202)) -> dict:
    if status not in ok:
        raise ClientError(_explain(status, body, headers))
    try:
        return json.loads(body)
    except ValueError:
        raise ClientError("the server sent something that is not JSON: is this a runner?") from None


def upload(base: str, zip_path: str, token: str | None, opponent: str | None = None, seconds: int | None = None,
           hd: bool = False) -> dict:
    sha = hashlib.sha256(open(zip_path, "rb").read()).hexdigest()
    with open(zip_path, "rb") as f:
        status, headers, body = request(
            base, "POST", "/submit", token, body=f, timeout=120.0,
            headers={"Content-Type": "application/zip", "Content-Length": str(os.path.getsize(zip_path)),
                     "X-Content-SHA256": sha, **({"X-Opponent": opponent} if opponent else {}),
                     **({"X-Seconds": str(int(seconds))} if seconds else {}),
                     **({"X-Video": "hd"} if hd else {})})
    return _json(status, headers, body)


def wait(base: str, job: str, token: str | None, *, timeout: float = 2400.0, first: float = 2.0,
         longest: float = 10.0, say: Callable[[str], None] = print,
         sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> dict:
    """Poll until the job is finished (backing off); ``ClientError`` after ``timeout`` seconds."""
    t0, delay, last = clock(), first, None
    while True:
        view = _json(*request(base, "GET", f"/jobs/{job}", token), ok=(200,))
        line = f"{view['status']}: {view['message']}" + (f" (position {view['position']})" if view["position"] else "")
        if line != last:
            say(line)
            last = line
        if view["status"] in ("done", "failed", "rejected"):
            return view
        if clock() - t0 > timeout:
            raise ClientError(f"gave up waiting after {timeout:.0f} s; the job keeps running on the server: "
                              f"check it later with job id {job}")
        sleep(delay)
        delay = min(longest, delay * 1.5)


def download(base: str, job: str, token: str | None, name: str, out_dir: str) -> str:
    path = os.path.join(out_dir, name)
    with open(path + ".part", "wb") as f:
        status, headers, body = request(base, "GET", f"/jobs/{job}/{name}", token, sink=f, timeout=300.0)
    if status != 200:
        os.unlink(path + ".part")
        raise ClientError(_explain(status, body, headers))
    os.replace(path + ".part", path)
    return path


def summarize(result: dict, video: str | None, say: Callable[[str], None] = print) -> None:
    """Print a result (``ssbu-arena-result-v2``; a v1 file of the old development rules prints its scores only)."""
    won = {"a": "you win", "b": "you lose", "draw": "draw"}
    single = len(result["episodes"]) == 1
    for e in result["episodes"]:
        if single and not e["void"]:                       # one game: the stock line below says it all
            continue
        if e["void"]:
            say(f"game {e['index'] + 1}: VOID (game failure, not scored)")
            continue
        a, b = e["a"], e["b"]
        how = "" if e.get("decided_by") in (None, "draw") else f" ({e['decided_by']})"
        head = (f"{won.get(e['result'], e['result'])}{how}, stocks {a.get('stocks_left', '?')}-"
                f"{b.get('stocks_left', '?')}, damage {a.get('percent', 0):.0f}%-{b.get('percent', 0):.0f}%  "
                if e.get("result") else "")
        say(f"game {e['index'] + 1}: seed {e['seed']}  {head}tiebreak you {a['score']:+.1f} (dealt {a['dealt']:.0f} "
            f"taken {a['taken']:.0f} KO {a['kos']} died {a['deaths']})  {result['b']} {b['score']:+.1f}  "
            f"{e['steps']} decisions, {e['end_reason']}"
            + (f"  late {e['late'][0]}" if e["late"][0] else "")
            + ("  TIME-CAPPED" if e.get("time_capped") else "")
            + (f"  POLICY FAULT: {e['error']}" if e["fault"] else ""))
    s = result["summary"]
    games = s.get("games")
    if len(result["episodes"]) == 1 and not result["episodes"][0]["void"]:   # one game: the stock result is the result
        e = result["episodes"][0]
        a, b = e["a"], e["b"]
        who = {"a": "you win", "b": f"{result['b']} wins", "draw": "draw"}.get(e.get("result"), "")
        say(f"\nstocks left: you {a.get('stocks_left', '?')}, {result['b']} {b.get('stocks_left', '?')}  -> {who}"
            f"  (you took {a['kos']} stocks and lost {a['deaths']}; damage {a.get('percent', 0):.0f}% vs {b.get('percent', 0):.0f}%;"
            f" {e['steps'] // 30} s of game time, ended on {e['end_reason']})")
    elif games:
        verdict = {"a": "you win", "b": f"{result['b']} wins", None: "draw"}[s.get("winner")]
        say(f"\ngames: you {games['a']}, {result['b']} {games['b']}, draws {games['draws']}  -> {verdict}"
            + (f" (on {s['decided_by']})" if s.get("decided_by") else "")
            + f"  ({s['episodes']}/{result['episodes_requested']} games, {result['seconds']} s)")
        say(f"tiebreak: you {s['a']['score']:+.1f}  {result['b']} {s['b']['score']:+.1f}")
    else:
        say(f"\nyou {s['a']['score']:+.1f}  {result['b']} {s['b']['score']:+.1f}  "
            f"({s['episodes']}/{result['episodes_requested']} episodes, {result['seconds']} s)")
    say(f"policy faults: {s['faults']['a']}   late decisions: {s['late_decisions']['a']}")
    if result["time_capped"]:
        say(f"TIME-CAPPED at {result['hosted']['max_match_seconds']:.0f} s: not rankable, dev feedback only")
    elif not result["complete"]:
        say("INCOMPLETE: not rankable, dev feedback only")
    else:
        say("complete, but a hosted run is dev feedback only (not rankable)")
    h = result["hosted"]
    say((f"video: {video}" + (f" (the first {h['video_seconds']:.0f} s of the match)" if h.get("video_truncated") else ""))
        if video else f"no video: {result['hosted'].get('video_reason') or 'not available'}")


def submit(target: str, server: str, token: str | None, *, wait_for: bool = False, out: str | None = None,
           timeout: float = 2400.0, opponent: str | None = None, seconds: int | None = None, hd: bool = False,
           say: Callable[[str], None] = print) -> int:
    """The whole ``ssbu-arena submit`` command; returns the process exit code.  A waited-for run keeps what it printed
    as ``submit.log`` in its results folder (``results/job_<id>/`` when the match gave no result)."""
    tmp = job = directory = None
    printed: list = []
    out_say = say

    def say(line: str) -> None:
        printed.append(str(line))
        out_say(line)

    try:
        if os.path.isdir(target):
            tmp = tempfile.mkdtemp(prefix="ssbu_submit_")
            zip_path = participant.pack(target, os.path.join(tmp, "submission.zip"))   # checks first
            if not zip_path:
                return EXIT_BAD_SUBMISSION
        elif os.path.isfile(target):
            if not participant.check(target):
                return EXIT_BAD_SUBMISSION
            zip_path = target
        else:
            raise ClientError(f"{target}: no such folder or zip")
        _IDENTITY.clear()
        _IDENTITY.update(_identity_of(zip_path))
        info = upload(server, zip_path, token, opponent, seconds, hd)
        job = info["job"]
        say(f"job {job}: {info['status']}" + (" (this exact zip was already submitted)" if info["duplicate"] else ""))
        if not wait_for:
            say(f"check it with:  GET {server.rstrip('/')}/jobs/{job}   (or rerun with --wait)")
            return EXIT_OK
        view = wait(server, job, token, timeout=timeout, say=say)
        if view["status"] == "rejected":
            say("\n" + view["message"])
            return EXIT_BAD_SUBMISSION
        if view["status"] == "failed":
            say("\n" + view["message"])
            return EXIT_INCOMPLETE
        if out:
            directory = out
            os.makedirs(directory, exist_ok=True)
            result_path = download(server, job, token, "result.json", directory)
        else:                                   # name the folder after the match: results/<bot>_v_<opponent>
            scratch = tempfile.mkdtemp(prefix="ssbu_result_")
            try:
                first = download(server, job, token, "result.json", scratch)
                directory = unique_dir(os.path.join("results", run_name(json.load(open(first)))))
                os.makedirs(directory)
                result_path = os.path.join(directory, "result.json")
                shutil.move(first, result_path)
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
        video = download(server, job, token, "video.mp4", directory) if view["video"] else None
        result = json.load(open(result_path))
        summarize(result, video, say)
        say(f"result: {result_path}")
        return EXIT_OK if result["complete"] and not result["time_capped"] else EXIT_INCOMPLETE
    except ClientError as exc:
        say(f"error: {exc}")
        return EXIT_BAD_SETUP
    finally:
        _IDENTITY.clear()
        if job and wait_for:
            directory = directory or out or unique_dir(os.path.join("results", f"job_{job[:8]}"))
            os.makedirs(directory, exist_ok=True)
            with open(os.path.join(directory, "submit.log"), "w") as f:
                f.write("\n".join(printed) + "\n")
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
