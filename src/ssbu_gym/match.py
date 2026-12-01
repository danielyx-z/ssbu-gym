"""Play a series of episodes between two competitors and total the scores.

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

from ssbu_gym.duel import CPU, DEATH_WEIGHT, Duel, PolicyFault, Score, check_opponent


#: Points a competitor loses in an episode its policy faulted in (raised, died, invalid action, too
#: slow): one stock.  Without it a policy could crash on purpose to cap a losing episode at its
#: current score.  The opponent is not credited (its score is as it stood).
FAULT_PENALTY = DEATH_WEIGHT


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


@dataclass
class MatchResult:
    episodes: list = field(default_factory=list)
    #: the match deadline ended it early (an episode was cut short, or the rest were not started)
    time_capped: bool = False

    @property
    def a_score(self) -> float:
        return sum(e.a["score"] for e in self.episodes)

    @property
    def b_score(self) -> float:
        return sum(e.b["score"] for e in self.episodes)

    @property
    def void_episodes(self) -> int:
        return sum(1 for e in self.episodes if e.void)

    @property
    def complete(self) -> bool:
        """Every requested episode was scored (no void episode, nothing cut by a deadline)."""
        return self.void_episodes == 0 and not self.time_capped

    @property
    def winner(self) -> str | None:
        if self.a_score > self.b_score:
            return "a"
        if self.b_score > self.a_score:
            return "b"
        return None

    def summary(self) -> dict:
        tot = lambda k, who: sum(getattr(e, who)[k] for e in self.episodes)   # noqa: E731
        return {
            "episodes": len(self.episodes),
            "a": {"score": self.a_score, "dealt": tot("dealt", "a"),
                  "taken": tot("taken", "a"), "kos": tot("kos", "a"),
                  "deaths": tot("deaths", "a")},
            "b": {"score": self.b_score, "dealt": tot("dealt", "b"),
                  "taken": tot("taken", "b"), "kos": tot("kos", "b"),
                  "deaths": tot("deaths", "b")},
            "winner": self.winner,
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
      ``fault``; the faulting side loses :data:`FAULT_PENALTY` and the other side is not credited.
    * anything else is **infrastructure** (the game died, a reset was refused, the game would not
      start).  ``on_infra_error`` is called (the arena restarts the game there) and the same episode,
      with the same seed, is played again, up to ``infra_retries`` times.  If it still fails the
      episode is ``void``: not scored, and the match is not ``complete``.

    After ``max_void`` void episodes in a row the match stops (the game is not coming back).

    ``deadline`` (a ``clock()`` time) is a hard wall-clock cap.  No episode is started that cannot
    plausibly finish (the longest finished episode is the estimate), and the running one is stopped at
    the deadline.  Neither is a fault or a void episode: the episode ends ``time_capped`` and the
    result is marked ``time_capped`` (and so not ``complete``).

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
            if fault_side is not None:           # a policy fault costs one stock
                fault = "a" if fault_side == a_side else "b"
                loser = sa if fault == "a" else sb
                loser["fault_penalty"] = FAULT_PENALTY
                loser["score"] -= FAULT_PENALTY
            duel.close()                              # one Duel per episode
            ep = Episode(index=i, seed=ep_seed, a_side=a_side, steps=steps, end_reason=reason,
                         a=sa, b=sb, late=(late[a_side], late[1 - a_side]), error=err, fault=fault,
                         infra_retries=attempt, time_capped=reason == TIME_CAPPED)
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
