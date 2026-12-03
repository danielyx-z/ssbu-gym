"""A manifest that pins what a tournament runs on, so results are comparable.

    ssbu-arena manifest write runtime/tournament.json     # the host, once
    ssbu-arena manifest check runtime/tournament.json     # anyone, before a run

It records the game version, the upstream ssbu-recomp commit and the hash of its
``runtime/`` tree (the part this project patches), the hash of the built binary,
the ``main.elf`` hash (your own dump: contestants must have the same game
version, which the hash proves without sharing the file), the ssbu-gym version, the Python / numpy / gymnasium versions (a warning if they differ),
and the match settings (stage, characters, decision length, the 3-stock / 5-minute rule, the scoring).
``check`` lists every difference; a built binary may differ between machines, so
that one is only a warning.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
from importlib import metadata

import ssbu_gym
from ssbu_gym import launch, rules

FORMAT = "ssbu-manifest-v1"
#: the match settings a tournament pins (``ssbu_gym.rules``); ``episode_decisions`` = arena.EPISODE_STEPS
SETTINGS = {"frame_skip": rules.FRAME_SKIP, "episode_decisions": rules.GAME_STEPS,
            "stocks": rules.STOCKS, "minutes": rules.MATCH_MINUTES,
            "solo_match": launch.SOLO_MATCH, "duel_match": launch.DUEL_MATCH, "speed": 4,
            "score": rules.SCORE_FORMULA}


def _sha(path: str) -> str | None:
    if not os.path.isfile(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _version(dist: str) -> str | None:
    try:
        return metadata.version(dist)
    except metadata.PackageNotFoundError:
        return None


def environment() -> dict:
    """The moving parts of the machine a policy runs on: what a bot's numbers can depend on (all but ``python`` and ``os`` are
    pip packages).  Compared as warnings: a different minor Python or numpy rarely changes a policy, but it can."""
    return {"python": platform.python_version(), "os": f"{platform.system()} {platform.machine()}",
            "numpy": _version("numpy"), "gymnasium": _version("gymnasium")}


def versions() -> dict:
    """What a bot was made with, written into ``submission.json`` as ``built_with``: this kit, the game, the upstream
    ssbu-recomp (OpenSmash) commit and the patched ``runtime/`` tree pinned in ``runtime/tournament.json``."""
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "runtime")
    out = {"ssbu_gym": ssbu_gym.__version__}
    try:
        with open(os.path.join(root, "tournament.json")) as f:
            m = json.load(f)
        out.update(game=m["game_version"], ssbu_recomp=m["recomp"]["upstream"], runtime=m["recomp"]["runtime_tree"])
    except (OSError, ValueError, KeyError):
        pass
    return out


def _upstream() -> str | None:
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "runtime", "BASE")
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _git(recomp: str, *args: str) -> str:
    return subprocess.run(["git", "-C", recomp, *args], capture_output=True, text=True).stdout.strip()


def build(recomp_dir: str | None = None) -> dict:
    r = launch.find_recomp(recomp_dir)
    elf = os.path.join(r, "build-linux", "binaries", "13.0.4", "main.elf")
    return {
        "format": FORMAT,
        "ssbu_gym": ssbu_gym.__version__,
        "game_version": "13.0.4",
        "main_elf_sha256": _sha(elf),
        "recomp": {
            "upstream": _upstream(),           # the OpenSmash-Ultimate/ssbu-recomp commit the patches go on
            "runtime_tree": _git(r, "rev-parse", "HEAD:runtime"),
            "runtime_dirty": bool(_git(r, "status", "--porcelain", "runtime")),
        },
        "binary_sha256": _sha(os.path.join(r, "build-linux", "work", "ssbu_native")),
        "settings": SETTINGS,
        "environment": environment(),
    }


def check(manifest: dict, recomp_dir: str | None = None) -> tuple[list[str], list[str]]:
    """(errors, warnings): what differs between this machine and the manifest."""
    if manifest.get("format") != FORMAT:
        return [f"not a {FORMAT} file"], []
    now = build(recomp_dir)
    errors, warns = [], []
    if now["game_version"] != manifest["game_version"]:
        errors.append(f"game version {now['game_version']} != {manifest['game_version']}")
    if now["main_elf_sha256"] != manifest["main_elf_sha256"]:
        errors.append("main.elf differs: a different game dump than the tournament's")
    if now["recomp"]["runtime_tree"] != manifest["recomp"]["runtime_tree"]:
        errors.append(f"runtime/ is {now['recomp']['runtime_tree'][:10]}, tournament pins "
                      f"{manifest['recomp']['runtime_tree'][:10]} (upstream {str(manifest['recomp'].get('upstream'))[:10]} + runtime/patches)")
    if now["recomp"]["runtime_dirty"]:
        errors.append("runtime/ has uncommitted changes")
    if now["settings"] != manifest["settings"]:
        errors.append("match settings differ")
    if now["binary_sha256"] != manifest["binary_sha256"]:
        warns.append("built binary differs (expected across machines and compilers)")
    for key, want in (manifest.get("environment") or {}).items():
        have = now["environment"].get(key)
        if have != want:
            warns.append(f"{key} is {have}, the tournament pinned {want}")
    return errors, warns
