"""Run a submitted policy in a separate, restricted process.

    policy = SandboxedPolicy("my_submission")      # has reset() and act(state)
    policy.reset(); action = policy.act(state)
    policy.close()

The worker (``ssbu_gym._worker``) applies, before it imports the submission:

* **Landlock**: the filesystem is read-only and limited to the submission folder
  and Python's own libraries.  ``/dev/shm`` (the game's state, control and pad
  blocks), ``/proc/<other pid>``, ``$HOME`` and every writable place are gone;
  TCP connect and bind are refused.
* **seccomp**: no new sockets, no ``ptrace`` / ``process_vm_readv``, no ``exec``,
  no ``io_uring``.
* resource limits: address space, CPU seconds, no core files.

This needs a Linux kernel with Landlock ABI 4 (6.7+) and does not need root.
``bwrap`` and user namespaces are not used: they are blocked on many systems.
Not a defence against a kernel bug; the tournament host should still run it as an
unprivileged user on a machine without secrets.
"""
from __future__ import annotations

import json
import os
import resource
import subprocess
import sys
import time
from typing import Any

import numpy as np

DEFAULT_MEMORY_MB = 4096
DEFAULT_CPU_SECONDS = 3600
LOAD_TIMEOUT_S = 120.0
MAX_REPLY_BYTES = 1 << 20          # an action is a few hundred bytes; a bigger reply is an attack
CALL_TIMEOUT_S = 10.0              # hard limit per call; the soft decision budget is the Duel's


class SandboxError(RuntimeError):
    pass


def available() -> tuple[bool, str]:
    """(ok, why not) for this machine."""
    from ssbu_gym._worker import landlock_abi
    abi = landlock_abi()
    if abi < 4:
        return False, f"Landlock ABI {abi}: need 4+ (Linux 6.7+ with the landlock LSM enabled)"
    if os.uname().machine != "x86_64":
        return False, "the seccomp filter is x86-64 only"
    return True, f"Landlock ABI {abi}"


def _limits(memory_mb: int, cpu_s: int):
    def apply():
        resource.setrlimit(resource.RLIMIT_AS, (memory_mb << 20, memory_mb << 20))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        os.setsid()
    return apply


class SandboxedPolicy:
    """A policy that lives in a sandboxed subprocess."""

    def __init__(self, path: str, *, memory_mb: int = DEFAULT_MEMORY_MB,
                 cpu_seconds: int = DEFAULT_CPU_SECONDS, sandbox: bool = True,
                 call_timeout: float = CALL_TIMEOUT_S):
        from ssbu_gym import submission
        self._tmp = None
        if not os.path.isdir(path):
            import tempfile
            self._tmp = tempfile.TemporaryDirectory()
            path = submission.extract(path, self._tmp.name)
        submission.read_manifest(path)
        self.path = os.path.realpath(path)
        self.call_timeout = float(call_timeout)
        if sandbox:
            ok, why = available()
            if not ok:
                raise SandboxError(f"cannot sandbox here: {why}")
        self._env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1",
                     "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
                     "SSBU_SANDBOX": "1" if sandbox else "0",
                     "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
        self._memory_mb, self._cpu_seconds = memory_mb, cpu_seconds
        self.restarts = 0
        self._spawn()

    def _spawn(self) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "-m", "ssbu_gym._worker", self.path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=self._env, cwd="/", close_fds=True, bufsize=0,
            preexec_fn=_limits(self._memory_mb, self._cpu_seconds))
        # the policy's own prints (the worker sends them to stderr) must never fill the pipe and block it:
        # drain them into a small ring buffer, kept for the "process died" message
        import collections
        import threading
        self._err_tail = collections.deque(maxlen=40)
        self._buf = b""

        def drain(stream, tail):
            try:                                           # in chunks: one endless line must not fill the host's memory
                while True:
                    chunk = stream.read(65536)
                    if not chunk:
                        break
                    tail.append(chunk[-300:].decode("utf-8", "replace"))
            except (ValueError, OSError):
                pass
        self._err_thread = threading.Thread(target=drain, args=(self.proc.stderr, self._err_tail),
                                            daemon=True)
        self._err_thread.start()
        first = self._read(LOAD_TIMEOUT_S)
        if not first.get("ok"):
            self.close()
            raise SandboxError(f"submission failed to load: {first.get('error')}")
        self.landlock_abi = first.get("landlock_abi", 0)

    def restart(self) -> None:
        """Start a fresh worker (after the old one died or was killed).  The policy loses its memory,
        which is what ``reset()`` asks of it anyway."""
        self.kill()
        for st in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                st.close()
            except Exception:                              # noqa: BLE001
                pass
        try:
            self.proc.wait(2)
        except Exception:                                  # noqa: BLE001
            pass
        self.restarts += 1
        self._spawn()

    # -- protocol -----------------------------------------------------------
    def _read(self, timeout: float) -> dict:
        """One JSON line from the worker.  Reads the raw pipe in small chunks, so a policy that writes a
        partial line (the protocol pipe is an open file descriptor in its process), never ends it, or
        floods it cannot block the host past ``timeout`` or make it buffer more than MAX_REPLY_BYTES."""
        import select
        fd = self.proc.stdout.fileno()
        deadline = time.monotonic() + timeout
        while True:
            nl = self._buf.find(b"\n")
            if nl >= 0:
                line, self._buf = self._buf[:nl], self._buf[nl + 1:]
                try:
                    return json.loads(line)
                except ValueError:
                    self.kill()
                    raise SandboxError("the policy sent a malformed reply") from None
            if len(self._buf) >= MAX_REPLY_BYTES:
                self.kill()
                raise SandboxError(f"the policy's reply is larger than {MAX_REPLY_BYTES >> 10} KB")
            left = deadline - time.monotonic()
            if left <= 0:
                self.kill()
                raise SandboxError(f"the policy did not answer within {timeout:.0f} s")
            r, _, _ = select.select([fd], [], [], min(left, 0.5))
            if r:
                chunk = os.read(fd, 65536)
                if not chunk:
                    err = self._stderr()
                    raise SandboxError("the policy process died" + (f": {err}" if err else ""))
                self._buf += chunk
            elif self.proc.poll() is not None:
                raise SandboxError("the policy process died: " + self._stderr())

    def _stderr(self) -> str:
        try:
            self.proc.wait(timeout=2)
            self._err_thread.join(timeout=1)
            return "".join(self._err_tail).strip()[-600:]
        except Exception:                                  # noqa: BLE001
            return ""

    def _call(self, msg: dict) -> dict:
        try:
            self.proc.stdin.write((json.dumps(msg) + "\n").encode())
        except (BrokenPipeError, ValueError, OSError):
            raise SandboxError("the policy process died: " + self._stderr()) from None
        out = self._read(self.call_timeout)
        if not out.get("ok"):
            raise SandboxError(out.get("error", "policy error"))
        return out

    # -- the Policy interface -----------------------------------------------
    def reset(self) -> None:
        if self.proc.poll() is not None:        # it died in the last episode: give the next one a new process
            self.restart()
        self._call({"cmd": "reset"})

    def act(self, state: dict) -> dict:
        wire = {k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in state.items()}
        out = self._call({"cmd": "act", "state": _plain(wire)})
        return out["action"]

    def kill(self) -> None:
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, 9)
            except (ProcessLookupError, PermissionError):
                self.proc.kill()
            try:
                self.proc.wait(2)                          # reaped, so poll() says dead right away
            except Exception:                              # noqa: BLE001
                pass

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                self.proc.stdin.write((json.dumps({"cmd": "quit"}) + "\n").encode())
                self.proc.wait(timeout=2)
            except Exception:                              # noqa: BLE001
                self.kill()
        for s in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                s.close()
            except Exception:                              # noqa: BLE001
                pass
        if self._tmp is not None:
            self._tmp.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __del__(self):
        try:
            self.kill()
        except Exception:                                  # noqa: BLE001
            pass


def _plain(x: Any):
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if isinstance(x, (np.floating, np.integer)):
        return x.item()
    return x

