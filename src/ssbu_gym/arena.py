"""Command line: check a submission, check the machine, play matches.

    python -m ssbu_gym.arena validate SUBMISSION
    python -m ssbu_gym.arena doctor
    python -m ssbu_gym.arena manifest write|check FILE
    python -m ssbu_gym.arena run SUBMISSION [--opponent cpu:7 | OTHER_SUBMISSION]
                                 [--episodes 10] [--seed 0] [--out result.json]

A competitor is a submission folder or zip, or ``cpu:<level>``.  Submissions run
in the sandbox (``ssbu_gym.sandbox``) unless ``--no-sandbox``.  ``run`` starts the
game itself (needs the recomp built from your dump; see ``doctor``).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time

from ssbu_gym import duel, launch, manifest, match, sandbox, submission

EPISODE_STEPS = 900


def competitor(spec: str, use_sandbox: bool):
    """``cpu:N[:character]`` -> (CPU(N), character); otherwise a (sandboxed) policy from the
    path, with the character its manifest names."""
    if spec.lower().startswith("cpu:"):
        parts = spec.split(":")
        return duel.CPU(int(parts[1])), (parts[2] if len(parts) > 2 else "donkey")
    manifest = submission.read_manifest(spec if os.path.isdir(spec) else _unzipped(spec))
    char = manifest.get("character", "donkey")
    if use_sandbox:
        return sandbox.SandboxedPolicy(spec), char
    import tempfile
    tmp = tempfile.mkdtemp()
    return submission.load_policy(submission.extract(spec, tmp)), char


def _unzipped(path: str) -> str:
    import tempfile
    return submission.extract(path, tempfile.mkdtemp())


class GameManager:
    """One game at a time: starts the game for a (player 1, player 2, CPU level) setup and
    restarts it only when the setup changes."""

    def __init__(self, window=None):
        self.game, self.key, self.window = None, None, window

    def get(self, p1: str, p2: str, cpu: int | None):
        key = (p1, p2, cpu)
        if key != self.key:
            self.close()
            matchstr = launch.solo_match(cpu, p1, p2) if cpu else launch.duel_match(p1, p2)
            self.game = launch.Game(matchstr, speed=4, window=self.window).start()
            self.key = key
        return self.game

    def close(self):
        if self.game is not None:
            self.game.stop()
        self.game, self.key = None, None


def doctor() -> int:
    rows = []

    def check(name, ok, detail="", fatal=True):
        rows.append((name, ok, detail, fatal))

    import numpy, gymnasium
    check("python", sys.version_info >= (3, 10), sys.version.split()[0])
    check("numpy / gymnasium", True, f"{numpy.__version__} / {gymnasium.__version__}")
    ok, why = sandbox.available()
    check("sandbox (Landlock + seccomp)", ok, why, fatal=False)
    try:
        recomp = launch.find_recomp()
        check("ssbu-recomp checkout", True, recomp)
        binary = os.path.join(recomp, "build-linux", "work", "ssbu_native")
        check("game binary built", os.path.isfile(binary), binary)
        check("main.elf from your dump",
              os.path.isfile(os.path.join(recomp, "build-linux", "binaries", "13.0.4", "main.elf")),
              "build-linux/binaries/13.0.4/main.elf")
        try:
            import subprocess
            has = subprocess.run(["strings", binary], capture_output=True, text=True).stdout
            check("runtime has the RL patches", "SSBU_RL_P2SLOT" in has and "SSBU_GATE" in has,
                  "needs SSBU_GATE and SSBU_RL_P2SLOT (branch rl-runtime)")
        except Exception as exc:                          # noqa: BLE001
            check("runtime has the RL patches", False, f"could not inspect: {exc}")
    except launch.LaunchError as exc:
        check("ssbu-recomp checkout", False, str(exc))
    check("/dev/shm writable", os.access("/dev/shm", os.W_OK), "")
    display = os.environ.get("DISPLAY") or ":0"
    check("a display for the game window", bool(shutil.which("xdpyinfo")) and
          os.system(f"DISPLAY={display} xdpyinfo >/dev/null 2>&1") == 0, display, fatal=False)
    check("no game already running", not launch.game_pids(), "stop it before a run")
    width = max(len(r[0]) for r in rows)
    bad = 0
    for name, ok, detail, fatal in rows:
        mark = "ok  " if ok else ("FAIL" if fatal else "warn")
        bad += (not ok) and fatal
        print(f"[{mark}] {name:<{width}}  {detail}")
    print("ready" if not bad else f"{bad} problem(s)")
    return 1 if bad else 0


def run(args) -> int:
    use_box = not args.no_sandbox
    if use_box:
        ok, why = sandbox.available()
        if not ok:
            print(f"error: {why}; use --no-sandbox only for your own code", file=sys.stderr)
            return 2
    specs = [args.submission, args.opponent]
    for s in specs:
        if not s.lower().startswith("cpu:"):
            rep = submission.validate(s, decisions=50)
            print("\n".join(rep.lines()))
            if not rep.ok:
                return 1
    (a, a_char), (b, b_char) = (competitor(s, use_box) for s in specs)
    chars = {id(a): a_char, id(b): b_char}
    cpu = [c for c in (a, b) if isinstance(c, duel.CPU)]
    window = tuple(int(v) for v in args.window.split("x")) if args.window else None
    manager = GameManager(window)
    # two policies of different characters: all episodes with A as player 1 first, then the
    # other side, so the game restarts once instead of every episode
    schedule = None
    if not cpu and a_char != b_char:
        half = (args.episodes + 1) // 2
        schedule = [0] * half + [1] * (args.episodes - half)
    t0 = time.time()
    try:
        def make(players):
            game = manager.get(chars[id(players[0])], chars[id(players[1])], cpu[0].level if cpu else None)
            return game.make_duel(players, max_steps=args.steps)

        def show(e):
            print(f"episode {e.index + 1}: seed {e.seed} A on side {e.a_side + 1}  "
                  f"A {e.a['score']:+.1f} (dealt {e.a['dealt']:.0f} taken {e.a['taken']:.0f} "
                  f"KO {e.a['kos']} died {e.a['deaths']})  B {e.b['score']:+.1f}  "
                  f"{e.steps} steps, {e.end_reason}" + (f"  ERROR {e.error}" if e.error else ""))
        res = match.play_match(a, b, make, episodes=args.episodes, seed=args.seed,
                               on_episode=show, schedule=schedule)
    finally:
        manager.close()
        for c in (a, b):
            if hasattr(c, "close"):
                c.close()
    out = {"a": args.submission, "b": args.opponent, "seed": args.seed,
           "steps_per_episode": args.steps, "seconds": round(time.time() - t0),
           "summary": res.summary(),
           "episodes": [e.__dict__ for e in res.episodes]}
    s = out["summary"]
    print(f"\nA {s['a']['score']:+.1f}  B {s['b']['score']:+.1f}  winner: {s['winner'] or 'draw'}  "
          f"({s['episodes']} episodes, {out['seconds']} s)")
    if args.out:
        json.dump(out, open(args.out, "w"), indent=1, default=str)
        print("wrote", args.out)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ssbu-arena", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="check a submission without a game")
    v.add_argument("submission")
    v.add_argument("--decisions", type=int, default=200)
    sub.add_parser("doctor", help="check this machine")
    m = sub.add_parser("manifest", help="write or check the tournament manifest")
    m.add_argument("action", choices=["write", "check"])
    m.add_argument("file")
    r = sub.add_parser("run", help="play a match on the game")
    r.add_argument("submission")
    r.add_argument("--opponent", default="cpu:7", help="cpu:<1-9> or a submission")
    r.add_argument("--episodes", type=int, default=10)
    r.add_argument("--steps", type=int, default=EPISODE_STEPS, help="decisions per episode")
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--out")
    r.add_argument("--no-sandbox", action="store_true")
    r.add_argument("--window", help="game window size, e.g. 1600x900")
    a = ap.parse_args(argv)
    if a.cmd == "validate":
        rep = submission.validate(a.submission, a.decisions)
        print("\n".join(rep.lines()))
        return 0 if rep.ok else 1
    if a.cmd == "doctor":
        return doctor()
    if a.cmd == "manifest":
        if a.action == "write":
            json.dump(manifest.build(), open(a.file, "w"), indent=1)
            print("wrote", a.file)
            return 0
        errors, warns = manifest.check(json.load(open(a.file)))
        for e in errors:
            print("FAIL", e)
        for w in warns:
            print("warn", w)
        print("matches the manifest" if not errors else f"{len(errors)} difference(s)")
        return 1 if errors else 0
    return run(a)


if __name__ == "__main__":
    raise SystemExit(main())
