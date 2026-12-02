"""Load and check a submission directory.

A submission is a directory (or zip of one) with::

    submission.json     manifest, see MANIFEST_KEYS
    policy.py           defines the class named by ``entry`` (``"policy:Policy"``)
    ...                 any weights / data files it loads relative to itself

``validate`` runs the policy on synthetic states, with no game, and reports
everything that would make a tournament run fail: a bad manifest, a policy that
cannot be built, actions of the wrong shape, NaNs, a decision that is too
slow, or a ``reset()`` that does not restore the start state.

    python -m ssbu_gym.submission path/to/submission
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import time
import urllib.parse
import zipfile
import tempfile
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ssbu_gym import duel, kinds, rules
from ssbu_gym import objects as objects_mod
from ssbu_gym import stages
from ssbu_gym.env import gym_action, gym_env
from ssbu_gym.env.gym_obs import PolicyObservation

FORMAT = "ssbu-submission-v1"
MANIFEST = "submission.json"
MANIFEST_KEYS = {"format": str, "name": str, "version": str, "entry": str}
OPTIONAL_KEYS = {"author": str, "linkedin": str, "character": str, "requires": list,
                 "description": str, "built_with": dict}
MAX_AUTHOR_CHARS = 100
#: Per-decision wall-clock budget the tournament uses (seconds).  A decision is
#: 2 game frames = 1/30 s of game time, but the game waits for the policy.
DECISION_BUDGET_S = 0.25
MAX_SIZE_MB = 200
MAX_FILES = 5000


class SubmissionError(Exception):
    pass


def read_manifest(directory: str) -> dict:
    path = os.path.join(directory, MANIFEST)
    if not os.path.isfile(path):
        raise SubmissionError(f"missing {MANIFEST}")
    try:
        m = json.load(open(path))
    except json.JSONDecodeError as exc:
        raise SubmissionError(f"{MANIFEST} is not valid JSON: {exc}") from exc
    for key, typ in {**MANIFEST_KEYS}.items():
        if key not in m:
            raise SubmissionError(f"{MANIFEST}: missing '{key}'")
        if not isinstance(m[key], typ):
            raise SubmissionError(f"{MANIFEST}: '{key}' must be {typ.__name__}")
    for key, typ in OPTIONAL_KEYS.items():
        if key in m and not isinstance(m[key], typ):
            raise SubmissionError(f"{MANIFEST}: '{key}' must be {typ.__name__}")
    if m["format"] != FORMAT:
        raise SubmissionError(f"{MANIFEST}: format must be '{FORMAT}', got {m['format']!r}")
    author = m.get("author", "")
    if len(author) > MAX_AUTHOR_CHARS or any(ord(c) < 32 for c in author):
        raise SubmissionError(f"{MANIFEST}: 'author' is plain text on one line, at most {MAX_AUTHOR_CHARS} characters")
    link = m.get("linkedin", "")
    if link:
        host = urllib.parse.urlparse(link).hostname or ""
        if not link.startswith("https://") or not (host == "linkedin.com" or host.endswith(".linkedin.com")) or len(link) > 200:
            raise SubmissionError(f"{MANIFEST}: 'linkedin' (optional) must be a https://www.linkedin.com/... address")
    if m["entry"].count(":") != 1 or not all(m["entry"].split(":")):
        raise SubmissionError(f"{MANIFEST}: entry must look like 'policy:Policy'")
    character = m.get("character", "donkey")
    if character not in rules.CHARACTERS:
        raise SubmissionError(f"{MANIFEST}: character {character!r} is not a fighter; "
                              f"choose one of {', '.join(rules.CHARACTERS)}")
    return m


def extract(path: str, into: str) -> str:
    """Directory as-is, or a zip unpacked into ``into`` (path traversal refused)."""
    if os.path.isdir(path):
        return path
    if not zipfile.is_zipfile(path):
        raise SubmissionError(f"{path} is neither a directory nor a zip file")
    root = os.path.realpath(into)
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        total = sum(i.file_size for i in infos) / 1e6          # declared sizes: refuse a zip bomb before unpacking
        if total > MAX_SIZE_MB:
            raise SubmissionError(f"the zip unpacks to {total:.0f} MB; the limit is {MAX_SIZE_MB} MB")
        if len(infos) > MAX_FILES:
            raise SubmissionError(f"the zip has {len(infos)} entries; the limit is {MAX_FILES}")
        for name in z.namelist():
            if not os.path.realpath(os.path.join(root, name)).startswith(root + os.sep):
                raise SubmissionError(f"unsafe path in zip: {name}")
        z.extractall(root)
    entries = os.listdir(root)
    if MANIFEST not in entries and len(entries) == 1 and \
            os.path.isdir(os.path.join(root, entries[0])):
        return os.path.join(root, entries[0])
    return root


def load_policy(directory: str, manifest: dict | None = None) -> Any:
    """Import the entry class from ``directory`` and build it (no arguments)."""
    manifest = manifest or read_manifest(directory)
    module_name, cls_name = manifest["entry"].split(":")
    file = os.path.join(directory, *module_name.split(".")) + ".py"
    if not os.path.isfile(file):
        raise SubmissionError(f"entry module not found: {module_name}.py")
    added = directory not in sys.path
    if added:
        sys.path.insert(0, directory)                 # sibling imports
    try:
        spec = importlib.util.spec_from_file_location(
            f"_submission_{module_name}", file)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        cls = getattr(mod, cls_name, None)
        if cls is None:
            raise SubmissionError(f"{module_name}.py has no '{cls_name}'")
        pol = cls() if isinstance(cls, type) else cls
    finally:
        if added:
            sys.path.remove(directory)
    return duel.check_policy(pol)


# ---------------------------------------------------------------------------
# synthetic states
# ---------------------------------------------------------------------------
def synthetic_states(n: int, seed: int = 0, character: str = "donkey") -> list[dict]:
    """A varied sequence of ego states: moving fighters, damage, odd statuses.

    ``character`` is the ego fighter's name (the manifest's); the opponent stays Donkey Kong."""
    rng = np.random.default_rng(seed)
    builder = PolicyObservation()
    statuses = [0, 1, 2, 14, 16, 27, 28, 31, 54, 71, 73, 117, 119, 181, 470, 478]
    out = []
    x = [-30.0, 30.0]
    for i in range(n):
        fs = []
        for k in (0, 1):
            x[k] = float(np.clip(x[k] + rng.normal(0, 3), -120, 120))
            fs.append(gym_env.make_fighter(
                x=x[k], y=float(rng.normal(0, 20)), damage=float(rng.uniform(0, 150)),
                action_state=int(rng.choice(statuses)), vx=float(rng.normal(0, 1)),
                vy=float(rng.normal(0, 1)), dx=float(x[1 - k] - x[k]),
                dy=float(rng.normal(0, 10)), facing_rel=int(rng.choice([-1, 1])),
                on_ground=int(rng.random() < 0.5)))
        side = i % 2                       # both sides get exercised
        me, other = fs[side], fs[1 - side]
        deaths = (min(rules.STOCKS - 1, i // 70), min(rules.STOCKS - 1, i // 90))   # stocks go down over a check
        me["stocks_left"] = rules.stocks_left(deaths[side])
        other["stocks_left"] = rules.stocks_left(deaths[1 - side])
        for f, ch in ((me, character), (other, "donkey")):
            f["character"] = ch
            f["status_name"] = kinds.status_name(f["action_state"], ch)
            f["status_group"] = kinds.status_group(f["action_state"], ch)
            f.update(objects_mod.fighter_extra_dict(None, ch, (f["x"], f["y"])))
        for key in duel.CONTROLLER_FIELDS:                 # the opponent's inputs are hidden
            other.pop(key, None)
        if i % 4 == 1:                     # a jab in progress
            me["hitboxes"] = [{"id": 0, "x": me["x"] + 8.0, "y": me["y"] + 6.0, "damage": 2.2, "size": 1.8,
                               "angle": 361, "kbg": 25, "fkb": 0, "bkb": 20}]
            me["motion"], me["motion_frame"], me["motion_end"] = "attack_11", 2.0, 17.0
        out.append({"obs": builder.build([me, other]), "self": me,
                    "opponent": other, "frame": 2 * i, "stage_id": 3,
                    "blast": (-240.0, 240.0, 180.0, -140.0), "side": side,
                    "frame_skip": 2,
                    "stage": stages.stage_info("end"),
                    "score": {"dealt": 0.0, "taken": 0.0, "kos": deaths[1 - side], "deaths": deaths[side],
                              "score": 500.0 * (deaths[1 - side] - deaths[side]),
                              "stocks_left": rules.stocks_left(deaths[side]), "percent": me["damage"]},
                    "step": i, "max_steps": rules.GAME_STEPS, "time_left": rules.GAME_STEPS - i,
                    "projectiles": objects_mod.relative(
                        [] if i % 3 else [
                            {"pool": 1, "category": "weapon", "kind": 21, "name": "mario_fireball", "owner": side,
                             "owner_source": "game", "x": me["x"] + 10.0, "y": me["y"] + 4.0, "vx": 1.4, "vy": -0.3,
                             "age": 5, "status": 0,
                             "hitboxes": [{"id": 0, "x": me["x"] + 10.0, "y": me["y"] + 4.0, "damage": 5.0,
                                           "size": 2.4, "angle": 361, "kbg": 20, "fkb": 0, "bkb": 35}]},
                            {"pool": 4, "category": "item", "kind": 120, "name": "linkbomb", "owner": 1 - side,
                             "owner_source": "character", "x": other["x"], "y": other["y"] + 20, "vx": -1.4,
                             "vy": 0.2, "age": 2, "status": 0, "hitboxes": []}], side, me)})
    return out


@dataclass
class Report:
    name: str = ""
    ok: bool = True
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    decisions: int = 0
    mean_ms: float = 0.0
    max_ms: float = 0.0

    def fail(self, msg: str) -> None:
        self.ok = False
        self.errors.append(msg)

    def lines(self) -> list[str]:
        out = [f"submission: {self.name or '?'}"]
        if self.decisions:
            out.append(f"  {self.decisions} decisions, mean {self.mean_ms:.2f} ms, "
                       f"max {self.max_ms:.2f} ms (budget {DECISION_BUDGET_S * 1000:.0f} ms)")
        out += [f"  warning: {w}" for w in self.warnings]
        out += [f"  ERROR: {e}" for e in self.errors]
        out.append("  OK" if self.ok else "  FAILED")
        return out


def _check_action(raw: Any) -> None:
    can = gym_action.decode_action(raw)                # raises on a bad shape
    for key in ("stick", "cstick"):
        if not np.all(np.isfinite(can[key])):
            raise ValueError(f"{key} is not finite")
    arr = np.asarray(raw["buttons"] if isinstance(raw, dict) else raw, np.float64)
    if not np.all(np.isfinite(arr)):
        raise ValueError("action contains NaN or inf")


def validate(path: str, decisions: int = 200, seed: int = 0,
             budget_s: float = DECISION_BUDGET_S, sandbox: bool | None = None) -> Report:
    """Check a submission.  The submission's code is untrusted, so by default it runs in the
    sandbox process (``ssbu_gym.sandbox``), exactly as in a match.  ``sandbox=None`` means
    "sandboxed when this machine supports it"; ``True`` fails when it does not; ``False`` runs the
    code inside this process (only for your own code)."""
    from ssbu_gym import sandbox as _sandbox
    rep = Report()
    can_box, why = _sandbox.available()
    use_box = can_box if sandbox is None else bool(sandbox)
    if use_box and not can_box:
        rep.fail(f"cannot sandbox here: {why}; pass --no-sandbox to run your own code unsandboxed")
        return rep
    if not use_box:
        rep.warnings.append("the submission ran inside this process, not in the sandbox"
                            + ("" if sandbox is False else f" ({why})"))
    with tempfile.TemporaryDirectory() as tmp:
        policy = None
        try:
            directory = extract(path, tmp)
            size = sum(os.path.getsize(os.path.join(r, f))
                       for r, _, fs in os.walk(directory) for f in fs) / 1e6
            if size > MAX_SIZE_MB:
                rep.fail(f"submission is {size:.0f} MB; the limit is {MAX_SIZE_MB} MB")
            manifest = read_manifest(directory)
            rep.name = f"{manifest['name']} {manifest['version']}"
            character = manifest.get("character", "donkey")
            if not rep.ok:
                return rep
            if use_box:
                policy = _sandbox.SandboxedPolicy(directory, call_timeout=max(5.0, 8 * budget_s))
            else:
                policy = load_policy(directory, manifest)
        except SubmissionError as exc:
            rep.fail(str(exc))
            return rep
        except Exception as exc:                           # noqa: BLE001
            rep.fail(f"could not build the policy: {type(exc).__name__}: {exc}")
            return rep
        try:
            _run_checks(rep, policy, decisions, seed, budget_s, character)
        finally:
            closer = getattr(policy, "close", None)
            if callable(closer):
                closer()
    return rep


def _run_checks(rep: Report, policy: Any, decisions: int, seed: int, budget_s: float,
                character: str = "donkey") -> None:
    states = synthetic_states(decisions, seed, character)
    times: list = []

    def run() -> list:
        policy.reset()
        acts = []
        for st in states:
            t = time.perf_counter()
            raw = policy.act(dict(st, self=dict(st["self"]), opponent=dict(st["opponent"])))
            dt = time.perf_counter() - t
            _check_action(raw)
            acts.append(gym_action.decode_action(raw))
            times.append(dt)
            if sum(t > budget_s for t in times) >= 5:      # clearly too slow: do not wait for all
                break
        return acts

    try:
        first = run()
    except Exception as exc:                               # noqa: BLE001
        rep.fail(f"act() failed on a valid state: {type(exc).__name__}: {exc}")
        return
    rep.decisions = len(times)
    rep.mean_ms = 1000 * float(np.mean(times))
    rep.max_ms = 1000 * float(np.max(times))
    if max(times) > budget_s:
        rep.fail(f"a decision took {rep.max_ms:.0f} ms; the budget is {budget_s * 1000:.0f} ms")
        return
    elif float(np.mean(times)) > budget_s / 4:
        rep.warnings.append("mean decision time is over a quarter of the budget")

    try:                                                   # reset() must restore the start
        second = run()
        same = all(np.array_equal(a["buttons"], b["buttons"]) and np.allclose(a["stick"], b["stick"])
                   for a, b in zip(first, second))
        if not same:
            rep.warnings.append(
                "two runs after reset() differ: fine if the policy samples "
                "with an unseeded RNG, but results will not be reproducible")
    except Exception as exc:                               # noqa: BLE001
        rep.fail(f"reset() then act() failed: {type(exc).__name__}: {exc}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check a submission without a game.")
    ap.add_argument("path", help="submission directory or .zip")
    ap.add_argument("--decisions", type=int, default=200)
    ap.add_argument("--budget-ms", type=float, default=DECISION_BUDGET_S * 1000)
    ap.add_argument("--no-sandbox", action="store_true",
                    help="run the policy inside this process (default: in the sandbox when available)")
    a = ap.parse_args(argv)
    rep = validate(a.path, a.decisions, budget_s=a.budget_ms / 1000,
                   sandbox=False if a.no_sandbox else None)
    print("\n".join(rep.lines()))
    return 0 if rep.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
