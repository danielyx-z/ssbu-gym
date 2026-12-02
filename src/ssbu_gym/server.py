"""HTTP front of the hosted runner (stdlib only).  Every endpoint assumes a hostile caller.

    POST /submit                    body = the zip (Content-Length required, size capped before reading)
    GET  /jobs/<id>                 status JSON
    GET  /jobs/<id>/result.json     the result (ssbu-arena-result-v2 plus a "hosted" block)
    GET  /jobs/<id>/video.mp4       the match video (Range supported)
    GET  /healthz

Clients are told generic things; details go to the server log.  File names never come from the client
and every path is built from a job id this service generated (``Service.path`` re-checks it).
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import urllib.parse
import secrets
import socket
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ssbu_gym.runner import Rejected, RunnerError, Service, parse_opponent

log = logging.getLogger("ssbu_gym.server")

ZIP_TYPES = ("application/zip", "application/octet-stream", "application/x-zip-compressed")
MIN_TOKEN_CHARS = 16
CHUNK = 65536


def load_tokens(path: str) -> list:
    """One token per line (blank lines and ``#`` comments ignored); each at least 16 characters."""
    try:
        with open(path) as f:
            tokens = [t.strip() for t in f if t.strip() and not t.lstrip().startswith("#")]
    except OSError as exc:
        raise RunnerError(f"cannot read the token file: {exc.strerror}") from None
    if not tokens:
        raise RunnerError("the token file has no tokens")
    if any(len(t) < MIN_TOKEN_CHARS for t in tokens):
        raise RunnerError(f"every token needs at least {MIN_TOKEN_CHARS} characters "
                          "(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')")
    return tokens


def check_bind(host: str, allow_public: bool, tokens: list) -> None:
    """Anything but loopback needs ``--allow-public`` (listening on the network is a decision, not a default).  A token file is an
    optional lock on top; without one, clients are told apart by address and limited per address."""
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if loopback:
        return
    if not allow_public:
        raise RunnerError(f"refusing to listen on {host}: a public address needs --allow-public "
                          "(or keep 127.0.0.1 and put a TLS proxy in front)")


def author_identity(author: str | None, linkedin: str | None = None) -> str | None:
    """``a:<hash>`` of the normalised author (+ LinkedIn address), or None when no usable author was given."""
    def clean(v):
        v = urllib.parse.unquote(v or "")[:300]
        return " ".join(v.split()).casefold() if v.isprintable() else ""
    name = clean(author)
    if not name or len(name) > 100:
        return None
    return "a:" + hashlib.sha256(f"{name}|{clean(linkedin)}".encode()).hexdigest()[:16]


def parse_range(header: str | None, size: int):
    """``None`` (send it all), ``(start, end)`` inclusive, or ``False`` (unsatisfiable)."""
    if not header:
        return None
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if not m or (m.group(1) == "" and m.group(2) == ""):
        return None                                        # multiple or odd ranges: just send the file
    first, last = m.groups()
    if first == "":                                        # the last N bytes
        n = int(last)
        return (max(0, size - n), size - 1) if n > 0 and size else False
    start = int(first)
    end = min(int(last), size - 1) if last else size - 1
    return (start, end) if start < size and start <= end else False


class RunnerHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, address, service: Service, tokens: list, *, body_deadline: float = 180.0,
                 socket_timeout: float = 20.0, max_connections: int = 64, trusted_proxies: list | None = None):
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        self.service, self.tokens = service, list(tokens)
        self.body_deadline, self.socket_timeout = float(body_deadline), float(socket_timeout)
        #: networks whose connections are a reverse proxy (Caddy): for those the real client address is the last
        #: entry of X-Forwarded-For (the proxy appends the address it saw).  Without this every contestant behind
        #: the proxy shares one address, and ten bad tokens from one of them would lock everybody out.
        self.trusted_proxies = [ipaddress.ip_network(n, strict=False) for n in (trusted_proxies or [])]
        self._slots = threading.BoundedSemaphore(max_connections)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):        # too many open connections: drop, do not queue
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


def make_server(service: Service, host: str, port: int, tokens: list, *, allow_public: bool = False,
                **kw) -> RunnerHTTPServer:
    check_bind(host, allow_public, tokens)
    return RunnerHTTPServer((host, port), service, tokens, **kw)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ssbu-runner"
    sys_version = ""
    server: RunnerHTTPServer

    def setup(self):
        self.timeout = self.server.socket_timeout          # a client that stalls is dropped
        super().setup()

    def peer(self) -> str:
        """The caller's address: the socket peer, or behind a trusted proxy the last X-Forwarded-For entry."""
        addr = self.client_address[0]
        if self.server.trusted_proxies:
            try:
                ip = ipaddress.ip_address(addr.split("%")[0])
                if any(ip in net for net in self.server.trusted_proxies):
                    last = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
                    return str(ipaddress.ip_address(last))
            except ValueError:
                pass                                       # not an address: keep the socket peer
        return addr

    def log_message(self, fmt, *args):
        log.info("%s %s", self.peer(), fmt % args)

    # -- responses -------------------------------------------------------------------------------
    def _send(self, code: int, body: bytes, ctype: str = "application/json", headers: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj: dict, headers: dict | None = None) -> None:
        self._send(code, json.dumps(obj).encode(), headers=headers)

    def _error(self, code: int, message: str, headers: dict | None = None, close: bool = False) -> None:
        if close:
            self.close_connection = True
            headers = {**(headers or {}), "Connection": "close"}
        self._json(code, {"error": message}, headers)

    def send_error(self, code, message=None, explain=None):   # the library's HTML pages say too much
        self.close_connection = True
        try:
            phrase = HTTPStatus(code).phrase
        except ValueError:
            phrase = "error"
        self._json(code, {"error": phrase.lower()}, {"Connection": "close"})

    def _guard(self, fn) -> None:
        try:
            fn()
        except (BrokenPipeError, ConnectionResetError, socket.timeout, TimeoutError):
            self.close_connection = True
        except Exception:                                   # noqa: BLE001
            log.exception("request failed")
            self.close_connection = True
            try:
                self._json(500, {"error": "internal error"}, {"Connection": "close"})
            except OSError:
                pass

    def _device(self) -> str:
        """``X-Device``: the client's salted hash of its computer id (16 to 64 hex digits), or ""."""
        v = (self.headers.get("X-Device") or "").strip().lower()
        return v if re.fullmatch(r"[0-9a-f]{16,64}", v) else ""

    # -- auth ------------------------------------------------------------------------------------
    def _client(self) -> str | None:
        """The caller's identity, or None after answering 401/429.  With a token file: the token's hash.  Without: the
        ``X-Author`` / ``X-Linkedin`` the client sends (percent-encoded; from submission.json), so people behind one address
        (a school's wifi) are told apart; with neither, the address."""
        tokens = self.server.tokens
        if not tokens:
            return author_identity(self.headers.get("X-Author"), self.headers.get("X-Linkedin")) or "ip:" + self.peer()
        auth = self.headers.get("Authorization", "")
        given = auth[7:].strip().encode() if auth[:7].lower() == "bearer " else b""
        match = None
        for t in tokens:                                   # constant time, no early exit
            if hmac.compare_digest(given, t.encode()) and match is None:
                match = t
        if match is not None:
            return "t:" + hashlib.sha256(match.encode()).hexdigest()[:16]
        if self.server.service.auth_failed(self.peer()):
            self._error(429, "too many failed attempts", {"Retry-After": "60"}, close=True)
        else:
            self._error(401, "a valid bearer token is needed", {"WWW-Authenticate": "Bearer"}, close=True)
        return None

    # -- GET -------------------------------------------------------------------------------------
    def do_GET(self):
        self._guard(self._get)

    do_HEAD = do_GET

    def _get(self) -> None:
        parts = [p for p in self.path.split("?", 1)[0].split("/") if p]
        svc = self.server.service
        if parts == ["healthz"]:
            return self._json(200, svc.health())
        if not (1 < len(parts) < 4 and parts[0] == "jobs"):
            return self._error(404, "not found")
        client = None                                      # open runner: the unguessable job id is the capability
        if self.server.tokens:                             # a token-locked runner: only the token that made the job
            client = self._client()
            if client is None:
                return
        job = svc.get(parts[1], client)
        if job is None:
            return self._error(404, "not found")
        if len(parts) == 2:
            return self._json(200, svc.view(job))
        name = parts[2]
        path = svc.artifact(job, name) if name in ("result.json", "video.mp4") else None
        if path is None:
            return self._error(404, "not found")
        if name == "video.mp4":
            self._file(path, "video/mp4", {"Cache-Control": "private, max-age=3600",
                                           "Content-Disposition": f'inline; filename="{job.id}.mp4"'})
        else:
            self._file(path, "application/json")

    def _file(self, path: str, ctype: str, headers: dict | None = None) -> None:
        try:
            f = open(path, "rb")
        except OSError:
            return self._error(404, "not found")
        with f:
            size = os.fstat(f.fileno()).st_size
            rng = parse_range(self.headers.get("Range"), size)
            if rng is False:
                return self._error(416, "range not satisfiable", {"Content-Range": f"bytes */{size}"})
            start, end = rng if rng else (0, size - 1)
            self.send_response(206 if rng else 200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(max(0, end - start + 1)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("X-Content-Type-Options", "nosniff")
            if "Cache-Control" not in (headers or {}):
                self.send_header("Cache-Control", "no-store")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            if rng:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            f.seek(start)
            left = end - start + 1
            while left > 0:
                block = f.read(min(CHUNK, left))
                if not block:
                    break
                self.wfile.write(block)
                left -= len(block)

    # -- POST ------------------------------------------------------------------------------------
    def do_POST(self):
        self._guard(self._post)

    def handle_expect_100(self):
        """``Expect: 100-continue``: refuse before the client sends the body."""
        return self._precheck() is not None and super().handle_expect_100()

    def _precheck(self):
        """(client, length) for a valid upload request, else None after answering."""
        if self.path.split("?", 1)[0] != "/submit":
            self._error(404, "not found", close=True)
            return None
        client = self._client()
        if client is None:
            return None
        if self.headers.get("Transfer-Encoding") is not None:
            self._error(411, "chunked uploads are not supported: send Content-Length", close=True)
            return None
        lengths = self.headers.get_all("Content-Length") or []
        if not lengths:
            self._error(411, "Content-Length is required", close=True)
            return None
        if len(lengths) > 1 or not re.fullmatch(r"\d{1,12}", lengths[0].strip()):
            self._error(400, "bad Content-Length", close=True)
            return None
        length = int(lengths[0])
        cap = self.server.service.cfg.max_upload_bytes
        if length > cap:
            self._error(413, f"the upload is larger than the limit of {cap >> 20} MB", close=True)
            return None
        if length == 0:
            self._error(400, "empty upload", close=True)
            return None
        if self.headers.get_content_type() not in ZIP_TYPES:
            self._error(415, "send the zip as application/zip or application/octet-stream", close=True)
            return None
        return client, length

    def _post(self) -> None:
        got = self._precheck()
        if got is None:
            return
        client, length = got
        svc = self.server.service
        hint = (self.headers.get("X-Content-SHA256") or "").strip().lower()
        hint = hint if re.fullmatch(r"[0-9a-f]{64}", hint) else None
        opponent = (self.headers.get("X-Opponent") or "").strip()
        if opponent:                                       # the CPU to play against: cpu:<level>[:<character>]
            try:
                parse_opponent(opponent)
            except RunnerError as exc:
                return self._error(400, str(exc), close=True)
        steps = 0
        seconds = (self.headers.get("X-Seconds") or "").strip()
        if seconds:                                        # a shorter game: whole seconds, 5 up to the server's game length
            cap = svc.cfg.steps // 30
            if not re.fullmatch(r"\d{1,4}", seconds) or not 5 <= int(seconds) <= cap:
                return self._error(400, f"--seconds must be a whole number from 5 to {cap}", close=True)
            steps = int(seconds) * 30
        video = (self.headers.get("X-Video") or "").strip().lower()
        if video not in ("", "low", "hd"):
            return self._error(400, "--hd: the video is low (default) or hd", close=True)
        hd = video == "hd"
        tmp = os.path.join(svc.incoming, secrets.token_hex(16))
        try:
            with svc.uploading(client, hint, opponent, self.peer(), self._device(), steps, hd) as dup:
                if dup is not None:                        # same bytes already known: nothing to read
                    return self._accepted(dup, False, close=True)
                sha = self._receive(tmp, length)
                job, created = svc.submit(client, tmp, sha, length, opponent, self.peer(), self._device(), steps, hd)
                return self._accepted(job, created)
        except Rejected as exc:
            self._error(exc.code, exc.message, {"Retry-After": "30"} if exc.code == 429 else None, close=True)
        except TimeoutError:
            log.info("%s: upload too slow", self.peer())
            self._error(408, "the upload was too slow", close=True)
        except ConnectionError:
            self.close_connection = True                   # truncated body: nobody is listening
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def _accepted(self, job, created: bool, close: bool = False) -> None:
        view = self.server.service.view(job)
        self._json(202 if created else 200, {**view, "job": job.id, "duplicate": not created},
                   {"Connection": "close"} if close else None)
        self.close_connection = self.close_connection or close

    def _receive(self, dest: str, length: int) -> str:
        """Stream exactly ``length`` bytes to ``dest`` and return their sha256; slow or short bodies raise."""
        h, left = hashlib.sha256(), length
        deadline = time.monotonic() + self.server.body_deadline
        with open(dest, "wb") as out:
            while left:
                if time.monotonic() > deadline:
                    raise TimeoutError("body deadline")
                block = self.rfile.read1(min(CHUNK, left))          # one recv: bounded by the socket timeout
                if not block:
                    raise ConnectionError("body ended early")
                out.write(block)
                h.update(block)
                left -= len(block)
        return h.hexdigest()
