"""Run a tournament: a group stage, then a single-elimination bracket.

    ssbu-arena tournament ENTRIES_DIR --out OUT_DIR [--seed 0] [--plan] ...

``ENTRIES_DIR`` holds submission folders and/or zips.  Every entry is checked with
:func:`ssbu_gym.submission.validate` before the first game.  The format is in
``docs/TOURNAMENT.md``: groups of about four play a round robin once, the lowest ranked player of
each group is eliminated, and the rest play a seeded single-elimination bracket.  One game per
pairing; the game rules are ``ssbu_gym.rules`` (3 stocks, 5 minutes).

``OUT_DIR/tournament.json`` records the format, seed, steps, entrants and every finished game.  It
is written atomically after each game, so rerunning the same command resumes.  Results and videos
go to ``OUT_DIR/games/<NN>-<a>-vs-<b>/`` and the tables to ``OUT_DIR/standings.md``.

The pure part (group sizes, ranking, seeding, the bracket) and the playing of one game
(:func:`default_play_game`) are separate: :func:`run_tournament` takes a ``play_game`` callable so
the format can be tested without the game.
"""
from __future__ import annotations

import argparse
import contextlib
import functools
import hashlib
import itertools
import json
import os
import random
import re
import sys
import tempfile
import time
from dataclasses import dataclass
from typing import Any, Callable

from ssbu_gym import arena, match, record, rules, sandbox, submission

TOURNAMENT_FORMAT = "ssbu-tournament-v1"
GAME_FORMAT = "ssbu-tournament-game-v1"
EXIT_OK, EXIT_BAD_SUBMISSION, EXIT_BAD_SETUP, EXIT_INCOMPLETE = (
    arena.EXIT_OK, arena.EXIT_BAD_SUBMISSION, arena.EXIT_BAD_SETUP, arena.EXIT_INCOMPLETE)
#: entrants are checked with this many synthetic decisions before the first game
VALIDATE_DECISIONS = 50
#: a knockout draw is replayed at most this many times; then the higher seed advances
DRAW_REPLAYS = 2
#: ids longer than this are cut in a file name (the directory also has a game number)
MAX_FILE_ID = 48


class TournamentError(RuntimeError):
    """The tournament cannot start or continue (bad entries, a different saved tournament)."""


@dataclass(frozen=True)
class Entrant:
    """One submission: its unique id, where it came from, and what it says about itself."""
    id: str
    path: str = ""
    name: str = ""
    author: str = ""
    version: str = ""
    character: str = "donkey"
    sha256: str = ""

    def as_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "author": self.author, "version": self.version,
                "character": self.character, "sha256": self.sha256}


@dataclass
class Standing:
    """One player's group record and place."""
    entrant: Entrant
    played: int = 0
    wins: int = 0
    draws: int = 0
    losses: int = 0
    points: float = 0.0
    stock_diff: float = 0.0
    score: float = 0.0
    rank: int = 0
    group: int = -1
    eliminated: bool = False

    @property
    def position(self) -> int:
        """0 for a group winner, 1 for a runner-up, ..."""
        return max(0, self.rank - 1)


@dataclass
class GameSpec:
    """One game to play, with everything the player needs."""
    key: str
    a: Entrant
    b: Entrant
    seed: int
    a_side: int
    kind: str
    group: int | None = None
    round: int | None = None
    steps: int = rules.GAME_STEPS
    video: bool = True
    game_dir: str = ""


# ---------------------------------------------------------------------------
# entrants
# ---------------------------------------------------------------------------
def list_entry_paths(entries_dir: str) -> list[str]:
    """The submission folders and zips in ``entries_dir``, in file-name order (hidden files skipped)."""
    if not os.path.isdir(entries_dir):
        raise TournamentError(f"{entries_dir}: not a directory of submissions")
    return [os.path.join(entries_dir, name) for name in sorted(os.listdir(entries_dir))
            if not name.startswith(".")]


def _manifest_of(path: str) -> dict:
    if os.path.isdir(path):
        return submission.read_manifest(path)
    with tempfile.TemporaryDirectory() as tmp:
        return submission.read_manifest(submission.extract(path, tmp))


def build_entrants(paths: list[str]) -> list[Entrant]:
    """An :class:`Entrant` per path.  The id is the manifest name, with ``-2``, ``-3`` for duplicates."""
    seen: dict[str, int] = {}
    out = []
    for path in paths:
        manifest = _manifest_of(path)
        name = manifest["name"]
        seen[name] = seen.get(name, 0) + 1
        eid = name if seen[name] == 1 else f"{name}-{seen[name]}"
        fingerprint = arena._fingerprint(path)
        out.append(Entrant(id=eid, path=path, name=name, author=manifest.get("author", ""),
                           version=manifest.get("version", ""),
                           character=manifest.get("character", "donkey"),
                           sha256=fingerprint.get("sha256", "")))
    return out


def validate_entries(paths: list[str], *, sandbox: bool = True,
                     say: Callable[[str], None] = print) -> bool:
    """Check every entry; print why and return false on the first bad one."""
    for path in paths:
        say(f"checking {os.path.basename(path)}")
        report = submission.validate(path, decisions=VALIDATE_DECISIONS, sandbox=sandbox)
        say("\n".join(report.lines()))
        if not report.ok:
            say(f"error: {path} cannot enter the tournament")
            return False
    return True


# ---------------------------------------------------------------------------
# pure format: groups and ranking
# ---------------------------------------------------------------------------
def group_sizes(n: int) -> list[int]:
    """Sizes of ``g = max(1, (n + 2) // 4)`` groups, differing by at most one."""
    n = int(n)
    if n <= 0:
        return []
    groups = max(1, (n + 2) // 4)
    base, extra = divmod(n, groups)
    return [base + 1] * extra + [base] * (groups - extra)


def deal_groups(entrants: list[Any], seed: int = 0) -> list[list[Entrant]]:
    """Shuffle with ``random.Random(seed)`` and deal into groups.  Two entrants go straight to a final."""
    players = [_as_entrant(e) for e in entrants]
    if len(players) <= 2:                       # no group stage: one final
        return []
    rng = random.Random(seed)
    rng.shuffle(players)
    groups, start = [], 0
    for size in group_sizes(len(players)):
        groups.append(players[start:start + size])
        start += size
    return groups


def _entrant_id(value: Any) -> str:
    return value.id if isinstance(value, Entrant) else str(value)


def _side_values(value: Any) -> tuple[float, float]:
    if isinstance(value, dict):
        return _number(value.get("a")), _number(value.get("b"))
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return _number(value[0]), _number(value[1])
    return 0.0, 0.0


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _game_points(winner: Any, who: str) -> float:
    if winner is None:
        return rules.DRAW_POINTS
    return rules.WIN_POINTS if winner == who else rules.LOSS_POINTS


def rank_group(group: list[Any], games, seed: int = 0, group_index: int = 0) -> list[Standing]:
    """Rank one group: points, then points among the tied players, stock diff, score, a seeded draw."""
    members = [_as_entrant(e) for e in group]
    by_id = {e.id: e for e in members}
    table = {e.id: Standing(entrant=e, group=group_index) for e in members}
    scored = [g for g in games if not g.get("void") and g.get("kind") != "knockout" and _entrant_id(g.get("a")) in by_id
              and _entrant_id(g.get("b")) in by_id]
    for game in scored:
        a, b = _entrant_id(game["a"]), _entrant_id(game["b"])
        winner = game.get("winner")
        sa, sb = _side_values(game.get("stocks"))
        score_a, score_b = _side_values(game.get("score"))
        for who, other in ((a, b), (b, a)):
            table[who].played += 1
        table[a].points += _game_points(winner, "a")
        table[b].points += _game_points(winner, "b")
        if winner == "a":
            table[a].wins += 1
            table[b].losses += 1
        elif winner == "b":
            table[b].wins += 1
            table[a].losses += 1
        else:
            table[a].draws += 1
            table[b].draws += 1
        table[a].stock_diff += sa - sb
        table[b].stock_diff += sb - sa
        table[a].score += score_a
        table[b].score += score_b
    ranked: list[Standing] = []
    for points in sorted({s.points for s in table.values()}, reverse=True):
        tied = [s for s in table.values() if s.points == points]
        head = {s.entrant.id: 0.0 for s in tied}
        for game in scored:                       # points in games among the tied players
            a, b = _entrant_id(game["a"]), _entrant_id(game["b"])
            if a in head and b in head:
                head[a] += _game_points(game.get("winner"), "a")
                head[b] += _game_points(game.get("winner"), "b")
        tied.sort(key=lambda s: (-head[s.entrant.id], -s.stock_diff, -s.score,
                                 _draw(seed, f"group-{group_index}", s.entrant.id), s.entrant.id))
        ranked.extend(tied)
    for rank, standing in enumerate(ranked, 1):
        standing.rank = rank
        standing.eliminated = len(ranked) > 1 and rank == len(ranked)
    return ranked


def seed_advancers(groups: list[list[Standing]], seed: int = 0) -> list[Standing]:
    """All but each group's last player, by finishing position then per-game record."""
    qualified = [s for group in groups for s in group if not s.eliminated]
    by_position: dict[int, list[Standing]] = {}
    for standing in qualified:
        by_position.setdefault(standing.position, []).append(standing)
    seeded: list[Standing] = []
    for position in sorted(by_position):
        candidates = by_position[position]
        candidates.sort(key=lambda s: (
            -(s.points / max(1, s.played)), -(s.stock_diff / max(1, s.played)),
            -(s.score / max(1, s.played)), _draw(seed, f"seeds-{position}", s.entrant.id),
            s.entrant.id))
        seeded.extend(candidates)
    return seeded


def _draw(seed: int, scope: str, who: str) -> float:
    """A deterministic random value for a tie that no result can break."""
    return random.Random(f"{seed}:{scope}:{who}").random()


def _seed_for(seed: int, key: str) -> int:
    digest = hashlib.sha256(f"{seed}:{key}".encode()).digest()
    return int.from_bytes(digest[:4], "big") & 0x7FFFFFFF


def _side_for(seed: int, key: str) -> int:
    return _seed_for(seed, f"side:{key}") & 1


# ---------------------------------------------------------------------------
# pure format: the bracket
# ---------------------------------------------------------------------------
def _seed_slots(size: int) -> list[int]:
    """Standard bracket seed numbers in slot order: 1 v lowest, 4 v 5, 3 v 6, 2 v 7 for 8."""
    if size <= 1:
        return [1]
    previous = _seed_slots(size // 2)
    out = []
    for seed in previous:
        out += [seed, size + 1 - seed]
    return out


def bracket_pairs(slots: list[Any]) -> list[tuple[Any, Any]]:
    return [(slots[i], slots[i + 1]) for i in range(0, len(slots), 2)]


def build_bracket(seeded: list[Any], seed: int = 0) -> list[Entrant | None]:
    """First-round slots for ``seeded`` (best first), with byes to the top seeds.

    Where possible a first-round pair of two players from the same group is swapped with a player
    of the same finishing position; byes are never moved.
    """
    items = [s.entrant if isinstance(s, Standing) else _as_entrant(s) for s in seeded]
    if not items:
        return []
    info = {s.entrant.id: s for s in seeded if isinstance(s, Standing)}
    group_of = {e.id: info[e.id].group if e.id in info else -1 for e in items}
    position_of = {e.id: info[e.id].position if e.id in info else 0 for e in items}
    size = 1
    while size < len(items):
        size *= 2
    slots = _seed_slots(size)
    by_seed = {number: items[number - 1] for number in range(1, len(items) + 1)}

    def at(number: int) -> Entrant | None:
        return by_seed.get(number) if number <= len(items) else None

    for _ in range(size * size):                  # best effort, and it always terminates
        moved = False
        for i in range(0, size, 2):
            second = slots[i + 1]
            a, b = at(slots[i]), at(second)
            if a is None or b is None or group_of.get(a.id, -1) < 0:
                continue
            if group_of[a.id] != group_of[b.id]:
                continue
            candidate = None
            for j in range(0, size, 2):
                if j == i:
                    continue
                third, fourth = slots[j], slots[j + 1]
                c, d = at(third), at(fourth)
                if c is None or d is None:
                    continue                          # do not move a bye
                if (position_of.get(c.id) == position_of.get(b.id)
                        and group_of.get(c.id) != group_of.get(a.id)
                        and group_of.get(d.id) != group_of.get(b.id)):
                    candidate = third
                    break
                if (position_of.get(d.id) == position_of.get(b.id)
                        and group_of.get(d.id) != group_of.get(a.id)
                        and group_of.get(c.id) != group_of.get(b.id)):
                    candidate = fourth
                    break
            if candidate is not None:
                by_seed[second], by_seed[candidate] = by_seed[candidate], by_seed[second]
                moved = True
                break
        if not moved:
            break
    return [at(number) for number in slots]


def _match_winner(a: Entrant, b: Entrant, round_no: int, match_no: int,
                  seed_numbers: dict[str, int], results: dict) -> tuple[Entrant | None, bool, dict]:
    """The stored outcome of a knockout match: (winner, done, details).  Pending when a game is missing."""
    base = f"ko-r{round_no}-m{match_no}"
    attempts = []
    for attempt in range(DRAW_REPLAYS + 1):
        result = results.get(f"{base}-t{attempt}")
        if result is None or result.get("void"):
            return None, False, {"attempts": attempts}
        attempts.append(result)
        winner = result.get("winner")
        if winner == "a":
            return a, True, {"attempts": attempts}
        if winner == "b":
            return b, True, {"attempts": attempts}
    # still level after every replay: the higher seed advances
    winner = a if seed_numbers.get(a.id, 1 << 30) <= seed_numbers.get(b.id, 1 << 30) else b
    return winner, True, {"attempts": attempts, "by_seed": True}


# ---------------------------------------------------------------------------
# standings.md
# ---------------------------------------------------------------------------
def _markdown(text: Any) -> str:
    clean = "".join(c for c in str(text if text is not None else "") if ord(c) >= 32)
    return clean.replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def _fmt(value: float) -> str:
    value = _number(value)
    return f"{value:+.1f}" if abs(value - round(value)) > 1e-9 else f"{int(round(value)):+d}"


def _points(value: float) -> str:
    value = _number(value)
    return str(int(value)) if abs(value - round(value)) < 1e-9 else f"{value:.1f}"


def standings_document(entrants: list[Any], seed: int, steps: int,
                       games, complete: bool = False, champion: Entrant | None = None) -> str:
    """The markdown tables: group tables, knockout results by round, the champion."""
    players = [_as_entrant(e) for e in entrants]
    results = {g["key"]: g for g in games if isinstance(g, dict) and g.get("key")}
    lines = ["# Tournament standings", "",
             f"{len(players)} entrants, {rules.STOCKS} stocks, {rules.MATCH_MINUTES} minutes. "
             f"Seed {seed}, {steps} decisions per game.", ""]
    groups = deal_groups(players, seed)
    groups_ranked: list[list[Standing]] = []
    group_done = True
    for index, group in enumerate(groups):
        ranked = rank_group(group, results.values(), seed, index)
        groups_ranked.append(ranked)
        lines += [f"## Group {index + 1}", "",
                  "| Rank | Player | Character | Author | Played | W | D | L | Points | Stock diff | Score |",
                  "|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|"]
        finished = all(spec.key in results for spec in group_specs(groups, seed, steps) if spec.group == index)
        for standing in ranked:
            player = _markdown(standing.entrant.id)
            if standing.eliminated and finished:
                player += " (eliminated)"
            lines.append(
                f"| {standing.rank} | {player} | {_markdown(standing.entrant.character)} | "
                f"{_markdown(standing.entrant.author)} | {standing.played} | {standing.wins} | "
                f"{standing.draws} | {standing.losses} | {_points(standing.points)} | "
                f"{_fmt(standing.stock_diff)} | {_fmt(standing.score)} |")
        lines.append("")
    if groups:
        specs = group_specs(groups, seed, steps)
        group_done = all(spec.key in results for spec in specs)
    if not group_done:
        lines += ["## Knockout", "", "_Starts when every group game is played._", ""]
        return "\n".join(lines)

    if len(players) <= 2:
        seeded = [Standing(entrant=e, rank=i + 1, group=-1) for i, e in enumerate(players)]
    else:
        seeded = seed_advancers(groups_ranked, seed)
    seed_numbers = {s.entrant.id: i + 1 for i, s in enumerate(seeded)}
    slots = build_bracket(seeded, seed)
    lines += ["## Knockout", ""]
    round_no = 0
    while len(slots) > 1:
        matches = []
        next_slots: list[Entrant | None] = []
        done = True
        for match_no, (a, b) in enumerate(bracket_pairs(slots)):
            if a is None and b is None:
                next_slots.append(None)
                continue
            if a is None or b is None:
                winner = a or b
                next_slots.append(winner)
                matches.append({"a": a, "b": b, "winner": winner, "bye": True})
                continue
            winner, finished, detail = _match_winner(a, b, round_no, match_no, seed_numbers, results)
            next_slots.append(winner)
            matches.append({"a": a, "b": b, "winner": winner, "bye": False, "done": finished, **detail})
            done = done and finished
        title = "Final" if len(matches) == 1 else f"Round {round_no + 1}"
        lines += [f"### {title}", "", "| Match | Result |", "|---:|---|"]
        for match_no, item in enumerate(matches, 1):
            a, b, winner = item.get("a"), item.get("b"), item.get("winner")
            if item.get("bye"):
                text = f"{_markdown((winner or a or b).id)}: bye"
            elif not item.get("done"):
                text = f"{_markdown(a.id)} vs {_markdown(b.id)}: to play"
            else:
                attempts = item.get("attempts") or []
                if item.get("by_seed"):
                    text = (f"{_markdown(winner.id)} advances on the higher seed "
                            f"(three draws)")
                else:
                    how = attempts[-1].get("decided_by") if attempts else ""
                    text = f"{_markdown(winner.id)} beat {_markdown(b.id if winner.id == a.id else a.id)}"
                    if how and how != "draw":
                        text += f" ({_markdown(how)})"
                    if len(attempts) > 1:
                        text += f" after {len(attempts)} games"
            lines.append(f"| {match_no} | {text} |")
        lines.append("")
        if not done:
            return "\n".join(lines)
        slots = next_slots
        round_no += 1
    if slots and slots[0] is not None:
        lines += ["## Champion", "", f"**{_markdown(slots[0].id)}**", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# the one game
# ---------------------------------------------------------------------------
def _as_entrant(value: Any) -> Entrant:
    if isinstance(value, Entrant):
        return value
    if isinstance(value, dict):
        eid = value.get("id") or value.get("name") or "entry"
        return Entrant(id=str(eid), path=str(value.get("path", "")), name=str(value.get("name", eid)),
                       author=str(value.get("author", "")), version=str(value.get("version", "")),
                       character=str(value.get("character", "donkey")), sha256=str(value.get("sha256", "")))
    text = str(value)
    base = os.path.basename(os.path.normpath(text)) or text
    return Entrant(id=base, path=text, name=base)


def _forfeit(winner: str, error: str) -> dict:
    loser = "b" if winner == "a" else "a"
    return {"winner": winner, "decided_by": "fault", "void": False, "error": error,
            "stocks": {winner: rules.STOCKS, loser: 0},
            "percent": {winner: 0.0, loser: 0.0},
            "score": {winner: 0.0, loser: -rules.FAULT_PENALTY}}


def _load_policy(path: str, no_sandbox: bool, stack: contextlib.ExitStack) -> Any:
    if not no_sandbox:
        return sandbox.SandboxedPolicy(path)
    tmp = stack.enter_context(tempfile.TemporaryDirectory())
    return submission.load_policy(submission.extract(path, tmp))


def default_play_game(spec: GameSpec, *, no_sandbox: bool = False,
                      window: tuple | None = None, say: Callable[[str], None] = print) -> dict:
    """Play one game of ``spec`` on the real game and record its video.  Returns the outcome dict.

    A policy that cannot load forfeits the game.  A game that cannot start or is void after the
    retries returns ``{"void": True, ...}``; the tournament then stops without recording it.
    """
    manager = arena.GameManager(window)
    recorder = None
    rec = {"on": False, "tried": False, "t0": 0.0}
    policies: list = []
    with contextlib.ExitStack() as stack:
        try:
            try:
                pa = _load_policy(spec.a.path, no_sandbox, stack)
                policies.append(pa)
                pb = _load_policy(spec.b.path, no_sandbox, stack)
                policies.append(pb)
            except Exception as exc:                   # noqa: BLE001
                loser = "a" if len(policies) == 0 else "b"
                return _forfeit("b" if loser == "a" else "a",
                                f"player {loser}'s policy failed to load: {type(exc).__name__}: {exc}")
            chars = {id(pa): spec.a.character or "donkey", id(pb): spec.b.character or "donkey"}
            def new_recorder():
                return record.Recorder(os.path.join(spec.game_dir, "video.mp4")) if spec.video else None

            recorder = new_recorder()
            problems: list = []

            def make(players):
                game = manager.get(chars[id(players[0])], chars[id(players[1])], None)
                game_duel = game.make_duel(players, max_steps=spec.steps)
                if recorder is not None and not rec["on"] and not rec["tried"]:
                    # the video starts at the first decision, not at the menu or the reset
                    record.start_at_first_reset(game_duel, recorder, rec)
                return game_duel

            def infra(exc):
                nonlocal recorder
                if recorder is not None:                   # the replay gets its own video, from its start
                    recorder.abort()
                    recorder = new_recorder()
                    rec.update(on=False, tried=False, t0=0.0)
                problems.append(f"{type(exc).__name__}: {exc}")
                say(f"game problem ({type(exc).__name__}: {str(exc)[:200]}); restarting the game")
                manager.close()

            res = None
            video = record.RecordResult(False, "video recording is switched off")
            try:
                res = match.play_match(pa, pb, make, episodes=1, seed=spec.seed, schedule=[spec.a_side],
                                       on_infra_error=infra, infra_retries=3)
            finally:
                if recorder is not None:
                    if rec["on"]:
                        try:
                            video = recorder.stop()
                        except Exception as exc:           # noqa: BLE001
                            video = record.RecordResult(False, f"the recorder failed: {exc}")
                    else:
                        video = record.RecordResult(False, getattr(recorder, "reason", "")
                                                    or "the recorder failed")
                manager.close()
            scored = [e for e in res.episodes if not e.void] if res is not None else []
            if video.ok and scored:
                if not record.retime_to_game(recorder, video, sum(e.steps for e in scored),
                                             time.monotonic() - rec["t0"], rules.DECISIONS_PER_SECOND):
                    say("warning: the video could not be stretched to game time; the result is unchanged")
            if not video.ok and spec.video:
                say(f"warning: no video: {video.reason or 'the recorder failed'}")
            if res is None or not res.episodes or res.episodes[0].void:
                error = res.episodes[0].error if res is not None and res.episodes else "no episode"
                return {"void": True, "error": error, "winner": None, "decided_by": None,
                        "stocks": {"a": None, "b": None}, "percent": {"a": None, "b": None},
                        "score": {"a": None, "b": None}, "video": {"ok": video.ok, "reason": video.reason}}
            episode = res.episodes[0]
            return {"winner": None if episode.result == "draw" else episode.result,
                    "decided_by": episode.decided_by or ("draw" if episode.result == "draw" else ""),
                    "void": False, "error": episode.error or "",
                    "stocks": {"a": episode.a.get("stocks_left"), "b": episode.b.get("stocks_left")},
                    "percent": {"a": episode.a.get("percent"), "b": episode.b.get("percent")},
                    "score": {"a": episode.a.get("score"), "b": episode.b.get("score")},
                    "steps": episode.steps, "end_reason": episode.end_reason,
                    "video": {"ok": video.ok, "reason": video.reason}}
        finally:
            for policy in reversed(policies):
                try:
                    policy.close()
                except Exception:                            # noqa: BLE001
                    pass
            manager.close()


# ---------------------------------------------------------------------------
# the tournament
# ---------------------------------------------------------------------------
def group_specs(groups: list[list[Entrant]], seed: int, steps: int = rules.GAME_STEPS,
                video: bool = True) -> list[GameSpec]:
    """Every group pairing once, in a stable order."""
    specs = []
    for index, group in enumerate(groups):
        for number, (a, b) in enumerate(itertools.combinations(group, 2)):
            key = f"g{index}-m{number}"
            specs.append(GameSpec(key=key, a=a, b=b, seed=_seed_for(seed, key),
                                  a_side=_side_for(seed, key), kind="group", group=index,
                                  steps=steps, video=video))
    return specs


def _atomic_write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)


def _atomic_json(path: str, doc: Any) -> None:
    _atomic_write(path, json.dumps(doc, indent=1, default=str) + "\n")


def _safe_name(text: Any) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text)).strip("-._")
    return (name[:MAX_FILE_ID] or "entry")


def _load_document(out_dir: str) -> dict | None:
    path = os.path.join(out_dir, "tournament.json")
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise TournamentError(f"cannot read {path}: {exc}") from exc


def _check_saved(saved: dict, entrants: list[Entrant], seed: int, steps: int) -> None:
    if saved.get("format") != TOURNAMENT_FORMAT:
        raise TournamentError(f"the saved tournament has format {saved.get('format')!r}, not {TOURNAMENT_FORMAT!r}")
    if int(saved.get("seed", -1)) != int(seed):
        raise TournamentError(f"the saved tournament used seed {saved.get('seed')}, not {seed}")
    if int(saved.get("steps", -1)) != int(steps):
        raise TournamentError(f"the saved tournament used {saved.get('steps')} decisions, not {steps}")
    old = {str(e.get("id")): str(e.get("sha256", "")) for e in saved.get("entrants") or []}
    now = {e.id: e.sha256 for e in entrants}
    if old != now:
        changed = sorted(set(old) | set(now))
        changed = [name for name in changed if old.get(name) != now.get(name)]
        raise TournamentError("the entries differ from the saved tournament (" + ", ".join(changed)
                              + "); use the same entries or a new --out")


def _outcome(raw: dict) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    winner = raw.get("winner")
    if winner not in ("a", "b", None):
        winner = None
    return {"winner": winner, "decided_by": raw.get("decided_by") or ("draw" if winner is None else ""),
            "void": bool(raw.get("void")), "error": str(raw.get("error") or ""),
            "stocks": _pair(raw.get("stocks")), "percent": _pair(raw.get("percent")),
            "score": _pair(raw.get("score")), "steps": raw.get("steps"),
            "end_reason": raw.get("end_reason"), "video": raw.get("video") or {}}


def _pair(value: Any) -> dict:
    if isinstance(value, dict):
        return {"a": value.get("a"), "b": value.get("b")}
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return {"a": value[0], "b": value[1]}
    return {"a": None, "b": None}


def run_tournament(entries: list[Any], out_dir: str, seed: int = 0, steps: int = rules.GAME_STEPS,
                   play_game: Callable[[GameSpec], dict] | None = None, *,
                   video: bool = True, no_sandbox: bool = False, window: tuple | None = None,
                   say: Callable[[str], None] = print) -> dict:
    """Run or resume the tournament in ``out_dir``; returns a summary dict.

    ``play_game`` is called once per game with a :class:`GameSpec`; the default plays it on the
    game.  Its return value needs ``winner`` (``"a"``/``"b"``/None), ``stocks``, ``percent`` and
    ``score`` per side, ``decided_by`` and ``void``.  A void game is not recorded and stops the run.
    """
    entrants = [_as_entrant(e) for e in entries]
    if len(entrants) < 2:
        raise TournamentError("a tournament needs at least 2 entries")
    play = play_game or functools.partial(default_play_game, no_sandbox=no_sandbox,
                                          window=window, say=say)
    os.makedirs(out_dir, exist_ok=True)
    saved = _load_document(out_dir)
    if saved is not None:
        _check_saved(saved, entrants, seed, steps)
        by_id = {e.id: e for e in entrants}
        entrants = [by_id[str(e["id"])] for e in saved.get("entrants") or []]
        results = {g["key"]: g for g in saved.get("games") or [] if isinstance(g, dict) and g.get("key")}
        doc = saved
    else:
        results = {}
        doc = {"format": TOURNAMENT_FORMAT, "seed": int(seed), "steps": int(steps),
               "entrants": [e.as_dict() for e in entrants], "games": [], "complete": False,
               "champion": None}

    def save() -> None:
        doc["games"] = list(results.values())
        _atomic_json(os.path.join(out_dir, "tournament.json"), doc)

    def write_standings() -> None:
        text = standings_document(entrants, seed, steps, list(results.values()))
        _atomic_write(os.path.join(out_dir, "standings.md"), text)

    stopped = {"on": False, "reason": ""}

    def play_new(spec: GameSpec) -> dict | None:
        spec.game_dir = os.path.join(out_dir, "games",
                                     f"{len(results) + 1:02d}-{_safe_name(spec.a.id)}-vs-{_safe_name(spec.b.id)}")
        outcome = _outcome(play(spec))
        if outcome["void"]:
            stopped["on"] = True
            stopped["reason"] = outcome["error"] or "the game could not be played"
            say(f"tournament stopped: {stopped['reason']}; rerun the same command to resume")
            return None
        result = {"format": GAME_FORMAT, "key": spec.key, "number": len(results) + 1,
                  "kind": spec.kind, "group": spec.group, "round": spec.round,
                  "a": spec.a.id, "b": spec.b.id, "a_side": spec.a_side, "seed": spec.seed,
                  "winner": outcome["winner"], "decided_by": outcome["decided_by"],
                  "stocks": outcome["stocks"], "percent": outcome["percent"],
                  "score": outcome["score"], "steps": outcome["steps"],
                  "end_reason": outcome["end_reason"], "video": outcome["video"]}
        os.makedirs(spec.game_dir, exist_ok=True)
        _atomic_json(os.path.join(spec.game_dir, "result.json"), result)
        results[spec.key] = result
        write_standings()
        doc["complete"] = False
        doc["champion"] = None
        save()
        return result

    if saved is None:
        save()
        write_standings()

    slots: list[Entrant | None] | None = None
    if len(entrants) > 2:
        groups = deal_groups(entrants, seed)
        for spec in group_specs(groups, seed, steps, video):
            if spec.key in results:
                continue
            if play_new(spec) is None:
                break
    if not stopped["on"]:
        if len(entrants) > 2:
            groups_ranked = [rank_group(group, results.values(), seed, index)
                             for index, group in enumerate(groups)]
            seeded = seed_advancers(groups_ranked, seed)
        else:
            seeded = [Standing(entrant=e, rank=index + 1, group=-1) for index, e in enumerate(entrants)]
        seed_numbers = {s.entrant.id: index + 1 for index, s in enumerate(seeded)}
        slots = build_bracket(seeded, seed)
        round_no = 0

        def resolve(a: Entrant, b: Entrant, match_no: int) -> Entrant | None:
            base = f"ko-r{round_no}-m{match_no}"
            base_seed, base_side = _seed_for(seed, base), _side_for(seed, base)
            for attempt in range(DRAW_REPLAYS + 1):
                key = f"{base}-t{attempt}"
                if key in results:
                    winner = results[key].get("winner")
                else:
                    spec = GameSpec(key=key, a=a, b=b, seed=base_seed + attempt,
                                    a_side=base_side if attempt % 2 == 0 else 1 - base_side,
                                    kind="knockout", round=round_no, steps=steps, video=video)
                    result = play_new(spec)
                    if result is None:
                        return None
                    winner = result.get("winner")
                if winner == "a":
                    return a
                if winner == "b":
                    return b
            return a if seed_numbers[a.id] <= seed_numbers[b.id] else b

        while len(slots) > 1 and not stopped["on"]:
            next_slots: list[Entrant | None] = []
            for match_no, (a, b) in enumerate(bracket_pairs(slots)):
                if a is None and b is None:
                    next_slots.append(None)
                elif a is None or b is None:
                    next_slots.append(a or b)
                else:
                    winner = resolve(a, b, match_no)
                    if winner is None:
                        stopped["on"] = True
                        break
                    next_slots.append(winner)
            if stopped["on"]:
                break
            slots = next_slots
            round_no += 1

    write_standings()
    champion = None
    if not stopped["on"] and slots is not None and len(slots) == 1:
        champion = slots[0]
    doc["complete"] = bool(champion is not None)
    doc["champion"] = champion.id if champion is not None else None
    save()
    complete = bool(doc["complete"])
    if complete:
        say(f"champion: {doc['champion']}")
    elif stopped["on"]:
        say("the tournament is incomplete; rerun the same command to resume")
    return {"complete": complete, "stopped": stopped["on"], "champion": doc["champion"],
            "games": len(results), "out_dir": out_dir, "entrants": entrants,
            "error": stopped["reason"]}


def print_plan(entrants: list[Any], seed: int, steps: int, say: Callable[[str], None] = print) -> None:
    """Print the entrants, groups and format without playing."""
    players = [_as_entrant(e) for e in entrants]
    say(f"format: {TOURNAMENT_FORMAT}; {rules.STOCKS} stocks, {rules.MATCH_MINUTES} minutes, "
        f"{steps} decisions; seed {seed}")
    say("")
    say("entrants:")
    for number, entrant in enumerate(players, 1):
        extra = f"  {entrant.character}" + (f"  by {entrant.author}" if entrant.author else "")
        say(f"  {number:2d}. {entrant.id}{extra}  sha256 {entrant.sha256[:12]}")
    groups = deal_groups(players, seed)
    say("")
    if not groups:
        say("groups: none (a straight final)")
        if len(players) == 2:
            say(f"final: {players[0].id} vs {players[1].id}")
    else:
        say(f"groups: {len(groups)}")
        for number, group in enumerate(groups, 1):
            say(f"  group {number}: " + ", ".join(e.id for e in group))
        say("each group plays a round robin once; the lowest ranked player is eliminated")
    say("knockout: single elimination, one game per match, seeded by group finishing position")
    say("draw policy: up to 2 replays with new seeds and swapped sides; then the higher seed advances")


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------
def _parse_window(text: str | None) -> tuple | None:
    if not text:
        return None
    try:
        width, height = text.lower().split("x")
        return int(width), int(height)
    except ValueError:
        raise TournamentError(f"--window must look like 1280x720, not {text!r}") from None


def cli(args: argparse.Namespace) -> int:
    """The ``ssbu-arena tournament`` command."""
    try:
        paths = list_entry_paths(args.entries)
    except TournamentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BAD_SETUP
    if len(paths) < 2:
        print(f"error: a tournament needs at least 2 entries; {args.entries} has {len(paths)}",
              file=sys.stderr)
        return EXIT_BAD_SUBMISSION
    use_box = not args.no_sandbox
    if use_box:
        ok, why = sandbox.available()
        if not ok:
            print(f"error: {why}; use --no-sandbox only for your own code", file=sys.stderr)
            return EXIT_BAD_SETUP
    if not validate_entries(paths, sandbox=use_box):
        return EXIT_BAD_SUBMISSION
    try:
        entrants = build_entrants(paths)
        window = _parse_window(args.window)
        if args.plan:
            print_plan(entrants, args.seed, args.steps)
            return EXIT_OK
        result = run_tournament(entrants, args.out, args.seed, args.steps,
                                video=not args.no_video, no_sandbox=args.no_sandbox, window=window)
        print(f"{result['games']} games played; results in {args.out}")
        return EXIT_OK if result["complete"] else EXIT_INCOMPLETE
    except TournamentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BAD_SETUP
    except KeyboardInterrupt:
        print("interrupted; rerun the same command to resume", file=sys.stderr)
        return EXIT_INCOMPLETE


def add_parser(sub) -> None:
    """Add ``tournament`` to ``ssbu-arena``'s subcommands."""
    parser = sub.add_parser("tournament", help="run a group stage and a knockout from a folder of submissions")
    parser.add_argument("entries", help="a folder of submission folders and/or zips")
    parser.add_argument("--out", required=True, help="where tournament.json, standings.md and games/ go")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--steps", type=int, default=rules.GAME_STEPS,
                        help=f"decisions per game (default {rules.GAME_STEPS} = {rules.MATCH_MINUTES} minutes)")
    parser.add_argument("--window", default="1280x720", help="game window size, e.g. 1280x720")
    parser.add_argument("--no-video", action="store_true", help="do not record video")
    parser.add_argument("--no-sandbox", action="store_true", help="run policies inside this process")
    parser.add_argument("--plan", action="store_true", help="print the entrants, groups and format, then stop")
