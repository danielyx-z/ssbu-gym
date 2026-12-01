"""Play a series of games (episodes) between two competitors and rank them.

The rules (3 stocks, 5 minutes, who wins a game and a match) are in :mod:`ssbu_gym.rules`.

``play_match(a, b, make_duel, episodes=...)``: ``a`` and ``b`` are policies or
:class:`~ssbu_gym.duel.CPU`.  Episode ``i`` uses seed ``seed + i // 2`` and
sides alternate every episode, so each pairing of seed and side is played
once: a policy that only works on the left, or only on one seed, gains
nothing.  ``make_duel(players)`` returns a ready :class:`~ssbu_gym.duel.Duel`
for the ordered pair ``(player0, player1)``; the runner never touches the game
directly.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ssbu_gym import rules
from ssbu_gym.duel import CPU, Duel, PolicyFault, Score, check_opponent


#: A policy fault (raised, died, invalid action, too slow) loses the game, and the faulting side's tiebreak
#: score loses this much (one stock).  Without it a policy could crash on purpose to cap a losing game.  The
#: opponent's tiebreak score is not credited (it stays as it stood); the opponent wins the game.
FAULT_PENALTY = rules.FAULT_PENALTY


class GameEndedFight(RuntimeError):
    """The game ended the fight itself.  Its own rule is set wide (``rules.MATCH_RULES``), so this is never a
    legitimate end of a tournament game (a broken launch, or its stock count / timer running out)."""


@dataclass
class Episode:
    index: int
    seed: int
    a_side: int                  # 0 or 1: the player slot A had
    steps: int
    end_reason: str | None
    a: dict                      # Score.as_dict() from A's view
    b: dict
    late: tuple = (0, 0)         # late decisions (A, B)
    error: str | None = None
    fault: str | None = None     # "a" / "b": the competitor whose policy faulted (``error`` says how)
    void: bool = False           # infrastructure failed even after retries: the episode is not scored
    infra_retries: int = 0       # times the episode was replayed after the game/reader failed
    time_capped: bool = False    # cut short by the match deadline: partial, not a fault and not void
    result: str | None = None    # who won the game: "a", "b" or "draw" (None: void, not scored)
    decided_by: str | None = None  # rules.BY_STOCKS / BY_DAMAGE / BY_DRAW / BY_FAULT


@dataclass
class MatchResult:
    episodes: list = field(default_factory=list)
    #: the match deadline ended it early (an episode was cut short, or the rest were not started)
    time_capped: bool = False

    @property
    def a_score(self) -> float:
        """A's tiebreak total (``rules``: dealt - taken + 500 * (kos - deaths), minus fault penalties)."""
        return sum(e.a["score"] for e in self.episodes)

    @property
    def b_score(self) -> float:
        return sum(e.b["score"] for e in self.episodes)

    def games(self, who: str) -> int:
        """Games ``who`` ("a", "b" or "draw") won (draws for "draw")."""
        return sum(1 for e in self.episodes if not e.void and e.result == who)

    def points(self, who: str) -> float:
        """Match points: win 1, draw 0.5 per scored game."""
        return sum(rules.points(None if e.result == "draw" else e.result, who)
                   for e in self.episodes if not e.void and e.result is not None)

    @property
    def void_episodes(self) -> int:
        return sum(1 for e in self.episodes if e.void)

    @property
    def complete(self) -> bool:
        """Every requested episode was scored (no void episode, nothing cut by a deadline)."""
        return self.void_episodes == 0 and not self.time_capped

    @property
    def decided_by(self) -> str | None:
        """"games" (more game points), "tiebreak" (equal points, higher tiebreak total) or None (a draw)."""
        return self._decide()[1]

    @property
    def winner(self) -> str | None:
        """The competitor with more game points; equal points: the higher tiebreak total; else None."""
        return self._decide()[0]

    def _decide(self) -> tuple:
        pa, pb = self.points("a"), self.points("b")
        if pa != pb:
            return ("a" if pa > pb else "b"), "games"
        if self.a_score != self.b_score:
            return ("a" if self.a_score > self.b_score else "b"), "tiebreak"
        return None, None

    def summary(self) -> dict:
        tot = lambda k, who: sum(getattr(e, who)[k] for e in self.episodes)   # noqa: E731
        side = lambda who: {"games_won": self.games(who), "points": self.points(who),   # noqa: E731
                            "score": self.a_score if who == "a" else self.b_score,
                            "dealt": tot("dealt", who), "taken": tot("taken", who),
                            "kos": tot("kos", who), "deaths": tot("deaths", who)}
        return {
            "episodes": len(self.episodes),
            "games": {"a": self.games("a"), "b": self.games("b"), "draws": self.games("draw")},
            "a": side("a"),
            "b": side("b"),
            "winner": self.winner,
            "decided_by": self.decided_by,
            "errors": [e.error for e in self.episodes if e.error],
            "faults": {"a": sum(e.fault == "a" for e in self.episodes),
                       "b": sum(e.fault == "b" for e in self.episodes)},
            "late_decisions": {"a": sum(e.late[0] for e in self.episodes),
                               "b": sum(e.late[1] for e in self.episodes)},
            "void_episodes": self.void_episodes,
            "time_capped": self.time_capped,
            "complete": self.complete,
        }


TIME_CAPPED = "time_capped"


def play_episode(duel: Duel, seed: int, max_steps: int | None = None, *,
                 deadline: float | None = None, clock: Callable[[], float] = time.monotonic) -> tuple:
    """Run one episode to its end; return ``(steps, end_reason)``.  When ``clock()`` reaches
    ``deadline`` the episode stops with ``end_reason == "time_capped"``."""
    duel.reset(seed=seed)
    steps, reason = 0, None
    while True:
        if deadline is not None and clock() >= deadline:
            reason = TIME_CAPPED
            break
        r = duel.step()
        steps += 1
        if r.terminated or r.truncated:
            reason = r.end_reason
            break
        if max_steps is not None and steps >= max_steps:
            reason = "runner_max_steps"
            break
    return steps, reason


def play_match(a: Any, b: Any, make_duel: Callable[[tuple], Duel], *,
               episodes: int = 10, seed: int = 0,
               max_steps: int | None = None,
               on_episode: Callable[[Episode], None] | None = None,
               keep_going: bool = True,
               schedule: list[int] | None = None,
               infra_retries: int = 2,
               on_infra_error: Callable[[Exception], None] | None = None,
               max_void: int | None = 3,
               deadline: float | None = None,
               clock: Callable[[], float] = time.monotonic) -> MatchResult:
    """Play ``episodes`` episodes of A vs B (sides alternate between two policies).

    Two kinds of failure are told apart:

    * a **policy fault** (:class:`~ssbu_gym.duel.PolicyFault`: the policy raised, died, returned an
      invalid action or was too slow) ends the episode.  It is recorded with its ``error`` and
      ``fault``; the faulting side loses the game and :data:`FAULT_PENALTY` of tiebreak score, and the
      other side's tiebreak score is not credited.

    A fight the game ends by itself (``rules.END_GAME``) is infrastructure too (:class:`GameEndedFight`).

    Every other game is decided by :func:`ssbu_gym.rules.decide` on the scores as the game ended (stocks
    left, then damage, else a draw), whatever ended it (last stock, the clock, ``max_steps``, the deadline).
    * anything else is **infrastructure** (the game died, a reset was refused, the game would not
      start).  ``on_infra_error`` is called (the arena restarts the game there) and the same episode,
      with the same seed, is played again, up to ``infra_retries`` times.  If it still fails the
      episode is ``void``: not scored, and the match is not ``complete``.

    After ``max_void`` void episodes in a row the match stops (the game is not coming back).

    ``deadline`` (a ``clock()`` time) is a hard wall-clock cap.  No episode is started that cannot
    plausibly finish (the longest finished episode is the estimate), and the running one is stopped at
    the deadline.  Neither is a fault or a void episode: the episode ends ``time_capped`` (decided as it
    stood, like a timeout) and the result is marked ``time_capped`` (and so not ``complete``).

    With ``keep_going=False`` the first failure of either kind is re-raised.
    """
    check_opponent(a), check_opponent(b)
    if schedule is not None and len(schedule) != int(episodes):
        raise ValueError("schedule needs one side (0 or 1) per episode")
    if isinstance(a, CPU) and isinstance(b, CPU):
        raise ValueError("at least one competitor must be a policy")
    result = MatchResult()
    voids = 0
    vs_cpu = isinstance(a, CPU) or isinstance(b, CPU)
    longest = 0.0                          # wall seconds of the longest finished episode
    for i in range(int(episodes)):
        if deadline is not None and clock() + longest >= deadline:
            result.time_capped = True      # the rest cannot finish in time: do not start it
            break
        t_episode = clock()
        if vs_cpu:                         # the CPU is always player 2
            a_side = 1 if isinstance(a, CPU) else 0
        else:
            a_side = schedule[i] if schedule is not None else i % 2
        players = (a, b) if a_side == 0 else (b, a)
        # episodes with the same side get consecutive seeds, so both sides see the same seeds
        ep_seed = int(seed) + (i if vs_cpu else
                               sum(1 for k in range(i) if (schedule[k] if schedule is not None else k % 2) == a_side))
        ep = None
        for attempt in range(int(infra_retries) + 1):
            duel, err, fault_side, steps, reason = None, None, None, 0, None
            try:
                duel = make_duel(players)
                steps, reason = play_episode(duel, ep_seed, max_steps, deadline=deadline, clock=clock)
                if reason == rules.END_GAME:           # infrastructure: restart the game and replay
                    raise GameEndedFight(f"the game ended the fight itself after {steps} decisions")
            except PolicyFault as exc:
                if not keep_going:
                    if duel is not None:
                        duel.close()
                    raise
                err, fault_side, reason = str(exc), exc.side, "policy_error"
                steps = int(getattr(duel, "steps_taken", 0) or 0)       # decisions played before the fault
            except Exception as exc:                  # noqa: BLE001
                if not keep_going:
                    if duel is not None:
                        duel.close()
                    raise
                err = f"{type(exc).__name__}: {exc}"
                if duel is not None:
                    try:
                        duel.close()
                    except Exception:                 # noqa: BLE001
                        pass
                if on_infra_error is not None:
                    try:
                        on_infra_error(exc)
                    except Exception:                 # noqa: BLE001
                        pass
                if attempt < int(infra_retries):
                    continue
                ep = Episode(index=i, seed=ep_seed, a_side=a_side, steps=0, end_reason="infra_error",
                             a=Score().as_dict(), b=Score().as_dict(), error=err, void=True,
                             infra_retries=attempt)
                break
            s = duel.scores
            late = tuple(duel.late_decisions)
            sa, sb = s[a_side].as_dict(), s[1 - a_side].as_dict()
            fault = None
            if fault_side is not None:           # a policy fault loses the game and costs one stock of tiebreak
                fault = "a" if fault_side == a_side else "b"
                loser = sa if fault == "a" else sb
                loser["fault_penalty"] = FAULT_PENALTY
                loser["score"] -= FAULT_PENALTY
                winner, how = ("b" if fault == "a" else "a"), rules.BY_FAULT
            else:                                # stocks left, then damage, else a draw (rules.decide)
                winner, how = rules.decide(sa, sb)
            duel.close()                              # one Duel per episode
            ep = Episode(index=i, seed=ep_seed, a_side=a_side, steps=steps, end_reason=reason,
                         a=sa, b=sb, late=(late[a_side], late[1 - a_side]), error=err, fault=fault,
                         infra_retries=attempt, time_capped=reason == TIME_CAPPED,
                         result=winner or "draw", decided_by=how)
            break
        result.episodes.append(ep)
        if on_episode:
            on_episode(ep)
        if ep.time_capped:
            result.time_capped = True
            break
        if not ep.void:
            longest = max(longest, clock() - t_episode)
        voids = voids + 1 if ep.void else 0
        if max_void is not None and voids >= max_void:
            break
    return result
