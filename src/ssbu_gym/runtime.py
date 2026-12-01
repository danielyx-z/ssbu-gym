"""The RL patches for the ssbu-recomp runtime: what they are, whether your checkout has them, how to add them.

``ssbu-gym`` drives the game through hooks that upstream ``ssbu-recomp`` does not have (a control block, a lockstep
frame gate, a fast in-fight reset, seeding, two pads read from shared memory, input without window focus ...).
They are shipped here as a patch series, ``runtime/patches/``, made against the upstream commit in ``runtime/BASE``;
``runtime/README.md`` and the runtime's own ``docs/RL_RUNTIME.md`` describe them.

    ssbu-arena runtime status          does my checkout and my game binary have them?
    ssbu-arena runtime apply --check   would they apply cleanly? (tries it in a throw-away clone)
    ssbu-arena runtime apply           branch rl-runtime in your checkout, patches applied with git am
    ssbu-arena runtime build           rebuild just the game's host binary (seconds, not hours)

Nothing here touches the game library or your game files.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile

from ssbu_gym import launch

#: the repository's runtime/ folder next to src/ (an editable install from a checkout is the documented install)
RUNTIME_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "runtime")
BRANCH = "rl-runtime"
#: strings only the patched runtime contains (source files and the built binary)
MARKERS = (b"SSBU_GATE", b"SSBU_RL_P2SLOT")


class PatchError(Exception):
    pass


def patch_dir() -> str:
    return os.path.join(RUNTIME_DIR, "patches")


def patches() -> list[str]:
    d = patch_dir()
    if not os.path.isdir(d):
        raise PatchError(f"{d} is missing: use a checkout of the ssbu-gym repository")
    out = sorted(os.path.join(d, f) for f in os.listdir(d) if f.endswith(".patch"))
    if not out:
        raise PatchError(f"no patches in {d}")
    return out


def base_commit() -> str:
    return open(os.path.join(RUNTIME_DIR, "BASE")).read().strip()


def patched_files() -> list[str]:
    """Every file the series changes, from the patches themselves (``runtime/debug_mode.c`` ...)."""
    seen: list[str] = []
    for p in patches():
        for m in re.finditer(r"^diff --git a/(\S+) b/", open(p, encoding="utf-8", errors="replace").read(), re.M):
            if m.group(1) not in seen:
                seen.append(m.group(1))
    return seen


def host_sources() -> list[str]:
    """The runtime C sources and headers of the series, relative to ``runtime/`` (what the host link needs)."""
    return [f[len("runtime/"):] for f in patched_files()
            if f.startswith("runtime/") and f.endswith((".c", ".h", ".cpp"))]


def _git(recomp: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run(["git", "-C", recomp, *args], capture_output=True, text=True)
    if check and r.returncode:
        raise PatchError(f"git {' '.join(args[:3])} failed: {(r.stderr or r.stdout).strip()[:400]}")
    return r


def _is_git(recomp: str) -> bool:
    return _git(recomp, "rev-parse", "--git-dir", check=False).returncode == 0


def source_patched(recomp: str) -> bool:
    try:
        text = open(os.path.join(recomp, "runtime", "debug_mode.c"), "rb").read()
    except OSError:
        return False
    return all(m in text for m in MARKERS)


def binary_path(recomp: str) -> str:
    return os.path.join(recomp, "build-linux", "work", "ssbu_native")


def status(recomp: str | None = None) -> list[tuple[str, bool, str, bool]]:
    """Rows of ``(check, ok, detail, fatal)``."""
    rows: list[tuple[str, bool, str, bool]] = []
    try:
        recomp = launch.find_recomp(recomp)
    except launch.LaunchError as exc:
        return [("ssbu-recomp checkout", False, str(exc), True)]
    rows.append(("ssbu-recomp checkout", True, recomp, True))
    if _is_git(recomp):
        branch = _git(recomp, "branch", "--show-current", check=False).stdout.strip() or "(detached)"
        head = _git(recomp, "rev-parse", "--short", "HEAD", check=False).stdout.strip()
        rows.append(("git", True, f"{branch} at {head}", False))
        base = base_commit()
        has_base = _git(recomp, "merge-base", "--is-ancestor", base, "HEAD", check=False).returncode == 0
        rows.append(("history contains the patches' upstream commit", has_base,
                     f"{'contains' if has_base else 'does not contain'} {base[:10]}", False))
    else:
        rows.append(("git", False, "not a git checkout: the patches cannot be applied with git am", False))
    patched = source_patched(recomp)
    rows.append(("runtime sources have the RL patches", patched,
                 "" if patched else "run: ssbu-arena runtime apply", True))
    binary = binary_path(recomp)
    if not os.path.isfile(binary):
        rows.append(("game binary built", False, binary + " (run the recomp's scripts/setup.py first)", True))
        return rows
    try:
        with open(binary, "rb") as f:
            blob = f.read()
        has = all(m in blob for m in MARKERS)
    except OSError as exc:
        rows.append(("game binary readable", False, str(exc), True))
        return rows
    rows.append(("game binary has the RL patches", has, "" if has else "run: ssbu-arena runtime build", True))
    if patched and has:
        newest = max((os.path.getmtime(os.path.join(recomp, "runtime", f)) for f in host_sources()
                      if os.path.isfile(os.path.join(recomp, "runtime", f))), default=0.0)
        fresh = os.path.getmtime(binary) >= newest
        rows.append(("game binary newer than the runtime sources", fresh,
                     "" if fresh else "sources changed since the last build: ssbu-arena runtime build", False))
    return rows


def print_status(rows) -> int:
    width = max(len(r[0]) for r in rows)
    bad = 0
    for name, ok, detail, fatal in rows:
        bad += (not ok) and fatal
        print(f"[{'ok  ' if ok else 'FAIL' if fatal else 'warn'}] {name:<{width}}  {detail}")
    print("ready" if not bad else f"{bad} problem(s)")
    return 1 if bad else 0


def _am(repo: str) -> subprocess.CompletedProcess:
    ident = []
    for key, value in (("user.name", "ssbu-gym"), ("user.email", "ssbu-gym@localhost")):
        if _git(repo, "config", key, check=False).returncode:
            ident += ["-c", f"{key}={value}"]
    r = subprocess.run(["git", "-C", repo, *ident, "am", "--3way", "--quiet", *patches()],
                       capture_output=True, text=True)
    if r.returncode:
        _git(repo, "am", "--abort", check=False)
    return r


def apply(recomp: str | None = None, check_only: bool = False, say=print) -> int:
    """Put the patches on a new branch ``rl-runtime`` of the checkout (``check_only``: try in a throw-away clone)."""
    try:
        recomp = launch.find_recomp(recomp)
        if not _is_git(recomp):
            raise PatchError(f"{recomp} is not a git checkout; clone ssbu-recomp with git to apply the patches")
        if source_patched(recomp):
            say("the runtime sources already have the RL patches: nothing to apply "
                "(if the game does not, run: ssbu-arena runtime build)")
            return 0
        dirty = _git(recomp, "status", "--porcelain", "--untracked-files=no").stdout.strip()
        if dirty:
            raise PatchError("the checkout has uncommitted changes; commit or stash them first:\n" + dirty[:400])
        if _git(recomp, "merge-base", "--is-ancestor", base_commit(), "HEAD", check=False).returncode:
            say(f"warning: HEAD does not descend from {base_commit()[:10]}, the commit the patches were made on; "
                "trying a three-way merge")
        if check_only:
            with tempfile.TemporaryDirectory() as tmp:
                clone = os.path.join(tmp, "clone")
                head = _git(recomp, "rev-parse", "HEAD").stdout.strip()
                subprocess.run(["git", "clone", "-q", "--no-hardlinks", "--no-checkout", recomp, clone], check=True,
                               capture_output=True)
                _git(clone, "checkout", "-q", head)
                r = _am(clone)
            if r.returncode:
                raise PatchError("the patches do not apply to this checkout:\n" + (r.stderr or r.stdout)[-600:])
            say(f"the {len(patches())} patches apply cleanly to {head[:10]} (nothing was changed)")
            return 0
        if _git(recomp, "rev-parse", "--verify", "-q", BRANCH, check=False).returncode == 0:
            raise PatchError(f"branch {BRANCH} already exists in {recomp}; check it out "
                                f"(git checkout {BRANCH}) or delete it first")
        start = _git(recomp, "branch", "--show-current").stdout.strip() or _git(recomp, "rev-parse", "HEAD").stdout.strip()
        _git(recomp, "checkout", "-q", "-b", BRANCH)
        r = _am(recomp)
        if r.returncode:
            _git(recomp, "checkout", "-q", start, check=False)
            _git(recomp, "branch", "-q", "-D", BRANCH, check=False)
            raise PatchError("the patches do not apply to this checkout (it was left as it was):\n"
                                + (r.stderr or r.stdout)[-600:])
        say(f"branch {BRANCH} created with the {len(patches())} RL patches ({', '.join(host_sources())})")
        say("next: ssbu-arena runtime build   (seconds; it relinks only the host binary)")
        return 0
    except PatchError as exc:
        say(f"error: {exc}")
        return 2


def build(recomp: str | None = None) -> int:
    """Hot-rebuild the host binary with every source of the series (stops if the game is running)."""
    from ssbu_gym.scripts import host_link
    try:
        recomp = launch.find_recomp(recomp)
    except launch.LaunchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not source_patched(recomp):
        print("error: the runtime sources do not have the RL patches yet: run ssbu-arena runtime apply first",
              file=sys.stderr)
        return 2
    os.environ["SSBU_RECOMP_DIR"] = recomp
    return host_link.main(host_sources())
