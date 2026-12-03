"""Command line: check a submission, check the machine, play matches.

    ssbu-arena init NAME [--character donkey] [--template bc|rushdown|net]  start a submission folder
    ssbu-arena check SUBMISSION                        no game needed; explains what to fix
    ssbu-arena pack SUBMISSION                         check, then build the zip to send in
    ssbu-arena runtime status|apply|build              the RL patches for the ssbu-recomp runtime
    ssbu-arena selfcheck                               verify your built game reads sane live values
    python -m ssbu_gym.arena validate SUBMISSION
    python -m ssbu_gym.arena doctor
    python -m ssbu_gym.arena manifest write|check FILE
    python -m ssbu_gym.arena run SUBMISSION [--opponent cpu:7 | OTHER_SUBMISSION]
                                 [--episodes 4] [--seed 0] [--out result.json]
    python -m ssbu_gym.arena tournament ENTRIES_DIR --out OUT_DIR   group stage, then a knockout

A game (episode) is 3 stocks, 5 minutes; see ``ssbu_gym.rules``.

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

from ssbu_gym import duel, launch, manifest, match, participant, rules, runner_cli, runtime, sandbox, submission
from ssbu_gym import selfcheck

#: decisions per game: the 5-minute clock (rules.GAME_STEPS = 9000); pinned in the manifest
EPISODE_STEPS = rules.GAME_STEPS
#: games per ``ssbu-arena run`` by default (even, so both sides play every seed against another bot)
DEFAULT_GAMES = 4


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
    print("ready (next: ssbu-arena selfcheck verifies the memory reads on the running game)" if not bad else f"{bad} problem(s)")
    return 1 if bad else 0


#: v2 (3-stock rules): adds per-game ``result``/``decided_by``, ``summary.games``/``points``/``decided_by``,
#: ``rules``; ``summary.winner`` is decided by games first.  v1 files (development rules: winner by score) are
#: still read by :func:`read_result`.
RESULT_FORMAT = "ssbu-arena-result-v2"
RESULT_FORMATS = ("ssbu-arena-result-v1", RESULT_FORMAT)
EXIT_OK, EXIT_BAD_SUBMISSION, EXIT_BAD_SETUP, EXIT_INCOMPLETE = 0, 1, 2, 3


def read_result(doc: dict) -> dict:
    """A result file (v1 or v2) as a v2 dict: a v1 file (development rules, no game results) gets
    ``games``/``points``/``decided_by`` derived from its scores, and is marked ``"rules": "v1-development"``."""
    fmt = doc.get("format")
    if fmt not in RESULT_FORMATS:
        raise ValueError(f"not an ssbu-arena result: format {fmt!r}")
    if fmt == RESULT_FORMAT:
        return doc
    out = dict(doc, format=RESULT_FORMAT, rules="v1-development")
    s = dict(out.get("summary") or {})
    eps = []
    for e in out.get("episodes") or []:
        e = dict(e)
        if not e.get("void"):
            w = ("a" if e["a"]["score"] > e["b"]["score"] else "b" if e["b"]["score"] > e["a"]["score"] else "draw")
            e.setdefault("result", w)
            e.setdefault("decided_by", "score")
        eps.append(e)
    out["episodes"] = eps
    s.setdefault("games", {k: sum(1 for e in eps if e.get("result") == w) for k, w in
                           (("a", "a"), ("b", "b"), ("draws", "draw"))})
    s.setdefault("decided_by", "score" if s.get("winner") else None)
    out["summary"] = s
    return out


def game_line(e) -> str:
    """One line per game for ``run``'s output (``episode N:``: scripts wait for that prefix; an episode is a game)."""
    if e.void:
        return (f"episode {e.index + 1}: seed {e.seed}  VOID (game/infrastructure failure after "
                f"{e.infra_retries} retries): {e.error}")
    won = {"a": "A wins", "b": "B wins", "draw": "draw"}.get(e.result or "", "?")
    how = "" if e.decided_by in (None, "draw") else f" ({e.decided_by})"
    return (f"episode {e.index + 1}: seed {e.seed} A on side {e.a_side + 1}  {won}{how}  "
            f"stocks A {e.a.get('stocks_left', '?')} B {e.b.get('stocks_left', '?')}  "
            f"damage A {e.a.get('percent', 0):.0f}% B {e.b.get('percent', 0):.0f}%  "
            f"tiebreak A {e.a['score']:+.1f} (dealt {e.a['dealt']:.0f} taken {e.a['taken']:.0f} "
            f"KO {e.a['kos']} died {e.a['deaths']}) B {e.b['score']:+.1f}  "
            f"{e.steps} decisions, {e.end_reason}"
            + (f"  [replayed {e.infra_retries}x after a game failure]" if e.infra_retries else "")
            + (f"  POLICY FAULT ({e.fault.upper()}): {e.error}" if e.fault else "")
            + (f"  late {e.late}" if any(e.late) else ""))


def match_line(s: dict) -> str:
    """The match outcome line (``summary`` of a MatchResult)."""
    g = s["games"]
    return (f"games A {g['a']} B {g['b']} draws {g['draws']}  (points A {s['a']['points']:g} B {s['b']['points']:g}; "
            f"tiebreak A {s['a']['score']:+.1f} B {s['b']['score']:+.1f})  winner: "
            + (f"{s['winner'].upper()} (on {s['decided_by']})" if s["winner"] else "draw"))


def _fingerprint(spec: str) -> dict:
    """Name, version and a content hash of a competitor, so a result names exactly what played."""
    if spec.lower().startswith("cpu:"):
        return {"spec": spec, "kind": "cpu"}
    import hashlib
    h = hashlib.sha256()
    path = spec
    if os.path.isdir(path):
        for root, dirs, files in os.walk(path):
            dirs.sort()
            for f in sorted(files):
                fp = os.path.join(root, f)
                h.update(os.path.relpath(fp, path).encode())
                try:
                    h.update(open(fp, "rb").read())
                except OSError:
                    pass
    else:
        h.update(open(path, "rb").read())
    out = {"spec": spec, "kind": "submission", "sha256": h.hexdigest()}
    try:
        m = submission.read_manifest(path if os.path.isdir(path) else _unzipped(path))
        out.update(name=m["name"], version=m["version"], character=m.get("character", "donkey"))
    except Exception:                                      # noqa: BLE001
        pass
    return out


def run(args) -> int:
    use_box = not args.no_sandbox
    if use_box:
        ok, why = sandbox.available()
        if not ok:
            print(f"error: {why}; use --no-sandbox only for your own code", file=sys.stderr)
            return EXIT_BAD_SETUP
    specs = [args.submission, args.opponent]
    for s in specs:
        if s.lower().startswith("cpu:"):
            try:
                parts = s.split(":")
                duel.CPU(int(parts[1]))
                if len(parts) > 3 or (len(parts) == 3 and launch._char(parts[2]) != parts[2]):
                    raise ValueError
            except (ValueError, IndexError):
                print(f"error: {s!r}: use cpu:<level 1-9> or cpu:<level>:<character>", file=sys.stderr)
                return EXIT_BAD_SETUP
        else:
            rep = submission.validate(s, decisions=50, sandbox=use_box)
            print("\n".join(rep.lines()))
            if not rep.ok:
                return EXIT_BAD_SUBMISSION
    if all(s.lower().startswith("cpu:") for s in specs):
        print("error: at least one competitor must be a submission", file=sys.stderr)
        return EXIT_BAD_SETUP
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
    res = None
    episodes: list = []
    infra_errors: list = []
    fatal = None
    try:
        def make(players):
            game = manager.get(chars[id(players[0])], chars[id(players[1])], cpu[0].level if cpu else None)
            return game.make_duel(players, max_steps=args.steps)

        def show(e):
            episodes.append(e)
            print(game_line(e))

        def infra(exc):
            infra_errors.append(f"{type(exc).__name__}: {exc}")
            print(f"game problem ({type(exc).__name__}: {str(exc)[:200]}); restarting the game", file=sys.stderr)
            manager.close()

        res = match.play_match(a, b, make, episodes=args.episodes, seed=args.seed,
                               on_episode=show, schedule=schedule, on_infra_error=infra)
    except KeyboardInterrupt:
        fatal = "interrupted"
    except Exception as exc:                               # noqa: BLE001
        fatal = f"{type(exc).__name__}: {exc}"
        print(f"fatal: {fatal}", file=sys.stderr)
    finally:
        manager.close()
        for c in (a, b):
            if hasattr(c, "close"):
                c.close()
    res = res or match.MatchResult(episodes=episodes)     # keep what was played if the match aborted
    summary = res.summary()
    complete = res.complete and fatal is None and len(res.episodes) == args.episodes
    out = {"format": RESULT_FORMAT, "a": args.submission, "b": args.opponent,
           "competitors": {"a": _fingerprint(args.submission), "b": _fingerprint(args.opponent)},
           "seed": args.seed, "steps_per_episode": args.steps, "episodes_requested": args.episodes,
           "rules": dict(rules.RULES, game_steps=args.steps, standard=args.steps == rules.GAME_STEPS),
           "sandbox": use_box, "fault_penalty": match.FAULT_PENALTY,
           "score_formula": rules.SCORE_FORMULA,
           "seconds": round(time.time() - t0), "complete": complete, "fatal": fatal,
           "infra_errors": infra_errors, "summary": summary,
           "episodes": [e.__dict__ for e in res.episodes]}
    s = summary
    print(f"\n{match_line(s)}  ({s['episodes']}/{args.episodes} games, {out['seconds']} s)")
    if s["faults"]["a"] or s["faults"]["b"]:
        print(f"policy faults: A {s['faults']['a']}, B {s['faults']['b']}")
    if not complete:
        print(f"INCOMPLETE: {s['void_episodes']} void game(s)"
              + (f", aborted: {fatal}" if fatal else "") + "; this result must not be used for ranking")
    if args.out:
        tmp = args.out + ".tmp"
        with open(tmp, "w") as f:
            json.dump(out, f, indent=1, default=str)
        os.replace(tmp, args.out)
        print("wrote", args.out)
    return EXIT_OK if complete else EXIT_INCOMPLETE


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ssbu-arena", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="check a submission without a game")
    v.add_argument("submission")
    v.add_argument("--decisions", type=int, default=200)
    v.add_argument("--no-sandbox", action="store_true", help="run the policy inside this process")
    i = sub.add_parser("init", help="start a new submission folder that already runs")
    i.add_argument("name")
    i.add_argument("--character", default="donkey",
                   help="your fighter, e.g. mario (default: donkey); the names are listed in README.md")
    i.add_argument("--template", choices=participant.TEMPLATES, default=None,
                   help="bc (default): the Donkey Kong behavioural clone; rushdown: a hand-written bot to edit; "
                        "net: a numpy neural network to put your weights in")
    i.add_argument("--author", default="", help="your name or handle, any plain text (default: anonymous)")
    i.add_argument("--linkedin", default="", help="optional: your LinkedIn address, https://www.linkedin.com/in/...")
    c = sub.add_parser("check", help="check a submission without a game, and explain what to fix")
    c.add_argument("submission")
    c.add_argument("--no-sandbox", action="store_true", help="run the policy inside this process")
    p = sub.add_parser("pack", help="check a submission folder and build the zip to send in")
    p.add_argument("submission")
    p.add_argument("--out", help="zip path (default NAME-VERSION.zip)")
    rt = sub.add_parser("runtime", help="the RL patches for the ssbu-recomp runtime: status, apply, build")
    rt.add_argument("action", choices=["status", "apply", "build"])
    rt.add_argument("--recomp", help="the ssbu-recomp checkout (default: SSBU_RECOMP_DIR or a sibling ssbu-recomp)")
    rt.add_argument("--check", action="store_true", help="apply: only try it in a throw-away clone")
    sub.add_parser("doctor", help="check this machine")
    sub.add_parser("selfcheck", help="verify on your built game that the kit reads sane live values")
    m = sub.add_parser("manifest", help="write or check the tournament manifest")
    m.add_argument("action", choices=["write", "check"])
    m.add_argument("file")
    m.add_argument("--allow-dirty", action="store_true", help="write even if runtime/ has uncommitted changes")
    r = sub.add_parser("run", help="play a match on the game")
    r.add_argument("submission")
    r.add_argument("--opponent", default="cpu:7", help="cpu:<1-9> or a submission")
    r.add_argument("--episodes", type=int, default=DEFAULT_GAMES,
                   help=f"games to play (default {DEFAULT_GAMES}; each is {rules.STOCKS} stocks, {rules.MATCH_MINUTES} minutes)")
    r.add_argument("--steps", type=int, default=EPISODE_STEPS,
                   help=f"decisions on a game's clock (default {EPISODE_STEPS} = {rules.MATCH_MINUTES} min; "
                        "another value is not the tournament's rule)")
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--out")
    r.add_argument("--no-sandbox", action="store_true")
    r.add_argument("--window", help="game window size, e.g. 1600x900")
    from ssbu_gym import tournament
    tournament.add_parser(sub)
    runner_cli.add_parsers(sub)
    a = ap.parse_args(argv)
    if a.cmd in ("serve", "submit"):
        return runner_cli.dispatch(a)
    if a.cmd == "tournament":
        return tournament.cli(a)
    if a.cmd == "validate":
        rep = submission.validate(a.submission, a.decisions, sandbox=not a.no_sandbox)
        print("\n".join(rep.lines()))
        return 0 if rep.ok else 1
    if a.cmd == "init":
        try:
            folder = participant.init(a.name, template=a.template, author=a.author, linkedin=a.linkedin,
                                      character=a.character)
        except (ValueError, FileExistsError, FileNotFoundError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_BAD_SETUP
        print(f"created {folder}/  (submission.json, policy.py, README.md)")
        print(f"next:  ssbu-arena check {folder}     then edit {folder}/policy.py")
        return 0
    if a.cmd == "check":
        return 0 if participant.check(a.submission, sandbox=False if a.no_sandbox else None) else 1
    if a.cmd == "pack":
        return 0 if participant.pack(a.submission, a.out) else 1
    if a.cmd == "runtime":
        if a.action == "status":
            return runtime.print_status(runtime.status(a.recomp))
        if a.action == "apply":
            return runtime.apply(a.recomp, check_only=a.check)
        return runtime.build(a.recomp)
    if a.cmd == "doctor":
        return doctor()
    if a.cmd == "selfcheck":
        return selfcheck.run()
    if a.cmd == "manifest":
        if a.action == "write":
            built = manifest.build()
            if built["recomp"]["runtime_dirty"] and not a.allow_dirty:
                print("error: runtime/ has uncommitted changes, so the manifest would pin nothing "
                      "reproducible; commit them (or pass --allow-dirty to write it anyway)", file=sys.stderr)
                return EXIT_BAD_SETUP
            json.dump(built, open(a.file, "w"), indent=1)
            print("wrote", a.file)
            return 0
        try:
            with open(a.file) as f:
                pinned = json.load(f)
        except (OSError, ValueError) as exc:
            print(f"error: cannot read the manifest {a.file}: {exc}", file=sys.stderr)
            return EXIT_BAD_SETUP
        errors, warns = manifest.check(pinned)
        for e in errors:
            print("FAIL", e)
        for w in warns:
            print("warn", w)
        print("matches the manifest" if not errors else f"{len(errors)} difference(s)")
        return 1 if errors else 0
    return run(a)


if __name__ == "__main__":
    raise SystemExit(main())
