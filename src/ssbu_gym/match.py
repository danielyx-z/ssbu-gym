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

from dataclasses import dataclass, field
from typing import Any, Callable

from ssbu_gym.duel import CPU, Duel, check_opponent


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


@dataclass
class MatchResult:
    episodes: list = field(default_factory=list)

    @property
    def a_score(self) -> float:
        return sum(e.a["score"] for e in self.episodes)

    @property
    def b_score(self) -> float:
        return sum(e.b["score"] for e in self.episodes)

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
        }


def play_episode(duel: Duel, seed: int, max_steps: int | None = None) -> tuple:
    """Run one episode to its end; return ``(steps, end_reason)``."""
    duel.reset(seed=seed)
    steps, reason = 0, None
    while True:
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
               schedule: list[int] | None = None) -> MatchResult:
    """Play ``episodes`` episodes of A vs B (sides alternate between two policies).

    A competitor that raises during an episode ends it: the episode is recorded
    with its ``error`` and whatever the scores were at that point.  With
    ``keep_going=False`` the first error is re-raised.
    """
    check_opponent(a), check_opponent(b)
    if schedule is not None and len(schedule) != int(episodes):
        raise ValueError("schedule needs one side (0 or 1) per episode")
    if isinstance(a, CPU) and isinstance(b, CPU):
        raise ValueError("at least one competitor must be a policy")
    result = MatchResult()
    vs_cpu = isinstance(a, CPU) or isinstance(b, CPU)
    for i in range(int(episodes)):
        if vs_cpu:                         # the CPU is always player 2
            a_side = 1 if isinstance(a, CPU) else 0
        else:
            a_side = schedule[i] if schedule is not None else i % 2
        players = (a, b) if a_side == 0 else (b, a)
        # episodes with the same side get consecutive seeds, so both sides see the same seeds
        ep_seed = int(seed) + (i if vs_cpu else
                               sum(1 for k in range(i) if (schedule[k] if schedule is not None else k % 2) == a_side))
        duel = make_duel(players)
        err = None
        steps, reason = 0, None
        try:
            steps, reason = play_episode(duel, ep_seed, max_steps)
        except Exception as exc:                      # noqa: BLE001
            if not keep_going:
                duel.close()
                raise
            err = f"{type(exc).__name__}: {exc}"
            reason = "error"
        s = duel.scores
        late = tuple(duel.late_decisions)
        duel.close()                                  # one Duel per episode
        ep = Episode(index=i, seed=ep_seed, a_side=a_side, steps=steps,
                     end_reason=reason, a=s[a_side].as_dict(),
                     b=s[1 - a_side].as_dict(),
                     late=(late[a_side], late[1 - a_side]), error=err)
        result.episodes.append(ep)
        if on_episode:
            on_episode(ep)
    return result
