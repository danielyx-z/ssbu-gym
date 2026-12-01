"""Sandbox worker: runs one submitted policy in a restricted process.

Started by :class:`ssbu_gym.sandbox.SandboxedPolicy` as
``python -I -m ssbu_gym._worker <submission dir>``.  Order matters:

1. import numpy and the SDK (so the policy needs few files later),
2. close every inherited file descriptor except stdin/stdout,
3. apply Landlock (filesystem: read-only on the submission and on Python's own
   libraries, nothing else; TCP: no connect/bind) and a seccomp filter (no new
   sockets, no ptrace / process_vm_*, no exec),
4. only then import and build the submitted policy.

Protocol on stdin/stdout, one JSON object per line.  stdout is reserved for the
protocol: the policy's own prints go to stderr.
"""
from __future__ import annotations

import ctypes
import json
import os
import struct
import sys

# ---------------------------------------------------------------------------
# Landlock
# ---------------------------------------------------------------------------
_SYS_CREATE, _SYS_ADD, _SYS_RESTRICT = 444, 445, 446
_FS_EXEC, _FS_WRITE, _FS_READ_FILE, _FS_READ_DIR = 1 << 0, 1 << 1, 1 << 2, 1 << 3
_FS_ALL_V1 = (1 << 13) - 1                 # every fs access right of ABI 1
_NET_BIND, _NET_CONNECT = 1 << 0, 1 << 1


def _libc():
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    libc.syscall.restype = ctypes.c_long
    return libc


def landlock_abi() -> int:
    v = _libc().syscall(_SYS_CREATE, None, 0, 1)
    return int(v) if v > 0 else 0


def apply_landlock(read_paths: list[str]) -> int:
    """Restrict this process: read-only on ``read_paths``, no TCP.  Returns the ABI."""
    libc = _libc()
    abi = landlock_abi()
    if abi < 4:
        raise RuntimeError(f"Landlock ABI {abi} < 4: no filesystem+network sandbox here")
    fs_mask = _FS_ALL_V1
    if abi >= 2:
        fs_mask |= 1 << 13                  # REFER
    if abi >= 3:
        fs_mask |= 1 << 14                  # TRUNCATE
    if abi >= 5:
        fs_mask |= 1 << 15                  # IOCTL_DEV
    net_mask = _NET_BIND | _NET_CONNECT
    # struct landlock_ruleset_attr { u64 handled_access_fs; u64 handled_access_net; u64 scoped; }
    scoped = 0
    if abi >= 6:
        scoped = 0b11                       # abstract unix sockets, signals to other domains
    attr = struct.pack("QQQ", fs_mask, net_mask, scoped)
    fd = libc.syscall(_SYS_CREATE, attr, len(attr) if abi >= 6 else 16, 0)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset")
    allow = _FS_EXEC | _FS_READ_FILE | _FS_READ_DIR
    for path in sorted(set(read_paths)):
        try:
            pfd = os.open(path, os.O_PATH | os.O_CLOEXEC)
        except OSError:
            continue
        try:
            # struct landlock_path_beneath_attr { u64 allowed_access; s32 parent_fd; } (packed)
            access = allow if os.path.isdir(path) else (_FS_EXEC | _FS_READ_FILE)   # READ_DIR is directory-only
            rule = struct.pack("=Qi", access, pfd)
            if libc.syscall(_SYS_ADD, fd, 1, rule, 0) < 0:
                raise OSError(ctypes.get_errno(), f"landlock_add_rule {path}")
        finally:
            os.close(pfd)
    libc.prctl(38, 1, 0, 0, 0)              # PR_SET_NO_NEW_PRIVS
    if libc.syscall(_SYS_RESTRICT, fd, 0) < 0:
        raise OSError(ctypes.get_errno(), "landlock_restrict_self")
    os.close(fd)
    return abi


# ---------------------------------------------------------------------------
# seccomp (x86-64): deny-list returning EPERM
# ---------------------------------------------------------------------------
_DENY_X86_64 = {
    "socket": 41, "connect": 42, "accept": 43, "bind": 49, "listen": 50, "accept4": 288,
    "socketpair": 53, "ptrace": 101, "process_vm_readv": 310, "process_vm_writev": 311,
    "execve": 59, "execveat": 322, "io_uring_setup": 425, "io_uring_enter": 426,
    "io_uring_register": 427, "mount": 165, "kexec_load": 246, "perf_event_open": 298,
    "pidfd_open": 434, "pidfd_getfd": 438,
    # kernel-attack-surface and namespace/mount tricks a policy never needs
    "userfaultfd": 323, "bpf": 321, "keyctl": 250, "add_key": 248, "request_key": 249, "setns": 308,
    "unshare": 272, "umount2": 166, "pivot_root": 155, "chroot": 161, "init_module": 175, "finit_module": 313,
    "delete_module": 176, "reboot": 169, "swapon": 167, "swapoff": 168, "modify_ldt": 154,
    "open_by_handle_at": 304, "name_to_handle_at": 303, "move_mount": 429, "open_tree": 428, "fsopen": 430,
    "fsconfig": 431, "fsmount": 432, "fspick": 433, "process_madvise": 440, "memfd_secret": 447,
    "mount_setattr": 442, "acct": 163, "settimeofday": 164, "clock_settime": 227,
}


_SYS_FORK, _SYS_VFORK, _SYS_CLONE, _SYS_CLONE3 = 57, 58, 56, 435
_CLONE_THREAD = 0x00010000


def apply_seccomp() -> None:
    """Deny-list filter: the syscalls in ``_DENY_X86_64`` and ``fork``/``vfork`` fail with EPERM; ``clone``
    is allowed only for threads (CLONE_THREAD), and ``clone3`` answers ENOSYS so libc falls back to
    ``clone``.  A policy can use threads (BLAS) but cannot start a process."""
    import platform
    if platform.machine() != "x86_64":
        raise RuntimeError("seccomp filter is written for x86-64")
    BPF_LD, BPF_W, BPF_ABS, BPF_JMP, BPF_JEQ, BPF_JSET, BPF_K, BPF_RET = 0x00, 0x00, 0x20, 0x05, 0x10, 0x40, 0x00, 0x06
    AUDIT_ARCH_X86_64 = 0xC000003E
    EPERM, ENOSYS = 1, 38
    ALLOW, KILL = 0x7FFF0000, 0
    errno = lambda e: 0x00050000 | e                              # noqa: E731
    # (code, jump-if-true label, jump-if-false label, k); labels are resolved below
    prog: list[tuple] = []
    labels: dict[str, int] = {}

    def ins(code, k, jt=None, jf=None):
        prog.append((code, jt, jf, k))

    def label(name):
        labels[name] = len(prog)

    ins(BPF_LD | BPF_W | BPF_ABS, 4)                              # arch
    ins(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_X86_64, "arch_ok", "kill")
    label("kill")
    ins(BPF_RET | BPF_K, KILL)
    label("arch_ok")
    ins(BPF_LD | BPF_W | BPF_ABS, 0)                              # syscall number
    for n in sorted(set(_DENY_X86_64.values()) | {_SYS_FORK, _SYS_VFORK}):
        ins(BPF_JMP | BPF_JEQ | BPF_K, n, "eperm", None)
    ins(BPF_JMP | BPF_JEQ | BPF_K, _SYS_CLONE3, "enosys", None)
    ins(BPF_JMP | BPF_JEQ | BPF_K, _SYS_CLONE, "clone", None)
    ins(BPF_RET | BPF_K, ALLOW)
    label("clone")
    ins(BPF_LD | BPF_W | BPF_ABS, 16)                             # clone flags (low 32 bits of arg 0)
    ins(BPF_JMP | BPF_JSET | BPF_K, _CLONE_THREAD, "allow", "eperm")
    label("allow")
    ins(BPF_RET | BPF_K, ALLOW)
    label("eperm")
    ins(BPF_RET | BPF_K, errno(EPERM))
    label("enosys")
    ins(BPF_RET | BPF_K, errno(ENOSYS))
    blob = b""
    for i, (code, jt, jf, k) in enumerate(prog):
        t = 0 if jt is None else labels[jt] - i - 1
        f = 0 if jf is None else labels[jf] - i - 1
        blob += struct.pack("HBBI", code, t, f, k)
    buf = ctypes.create_string_buffer(blob, len(blob))
    fprog = struct.pack("HxxxxxxQ", len(prog), ctypes.addressof(buf))
    fbuf = ctypes.create_string_buffer(fprog, len(fprog))
    libc = _libc()
    libc.prctl(38, 1, 0, 0, 0)
    if libc.prctl(22, 2, ctypes.addressof(fbuf), 0, 0) != 0:     # PR_SET_SECCOMP, SECCOMP_MODE_FILTER
        raise OSError(ctypes.get_errno(), "seccomp")


def python_read_paths() -> list[str]:
    paths = {sys.prefix, sys.base_prefix, sys.exec_prefix, "/usr/lib", "/lib", "/lib64",
             "/usr/lib64", "/proc/self", "/sys/devices/system/cpu", "/dev/null",
             "/dev/urandom", "/etc/ld.so.cache", "/usr/share/zoneinfo"}
    for p in sys.path:
        if p and os.path.exists(p):
            paths.add(os.path.realpath(p))
    import ssbu_gym
    paths.add(os.path.dirname(os.path.realpath(ssbu_gym.__file__)))
    return sorted(paths)


# ---------------------------------------------------------------------------
# protocol
# ---------------------------------------------------------------------------
def _encode(x):
    import numpy as np
    if isinstance(x, np.ndarray):
        return x.tolist()
    if isinstance(x, (np.floating, np.integer)):
        return x.item()
    if isinstance(x, dict):
        return {k: _encode(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_encode(v) for v in x]
    return x


def main(argv: list[str]) -> int:
    directory = os.path.realpath(argv[1])
    out = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)                                  # the policy's prints cannot corrupt the protocol
    import numpy as np                             # noqa: F401  (before the sandbox)
    from ssbu_gym import submission                # noqa: F401
    for fd in range(3, 256):                       # only stdin/stdout/stderr and our protocol pipe
        if fd != out.fileno():
            try:
                os.close(fd)
            except OSError:
                pass
    if os.environ.get("SSBU_SANDBOX", "1") != "0":
        paths = python_read_paths() + [directory]
        abi = apply_landlock(paths)
        apply_seccomp()
    else:
        abi = 0
    try:
        policy = submission.load_policy(directory)
    except BaseException as exc:                   # noqa: BLE001
        out.write(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}) + "\n")
        return 2
    out.write(json.dumps({"ok": True, "landlock_abi": abi}) + "\n")
    for line in sys.stdin:
        try:
            msg = json.loads(line)
            cmd = msg["cmd"]
            if cmd == "reset":
                policy.reset()
                out.write(json.dumps({"ok": True}) + "\n")
            elif cmd == "act":
                st = msg["state"]
                st["obs"] = np.asarray(st["obs"], np.float32)
                act = policy.act(st)
                out.write(json.dumps({"ok": True, "action": _encode(act)}) + "\n")
            elif cmd == "quit":
                return 0
        except BaseException as exc:               # noqa: BLE001
            out.write(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
