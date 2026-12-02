"""Two-player play: policies, ego-relative state, scoring and the duel stepper.

A *policy* is the standard submitted object::

    class MyPolicy:
        def reset(self) -> None: ...
        def act(self, state: dict) -> dict | numpy.ndarray: ...

``act`` returns anything :func:`ssbu_gym.env.gym_action.decode_action` accepts
(``{"buttons", "stick", "cstick"}`` or a flat 16-vector).  The same object can
play either side, because ``state`` is ego-relative: ``state["self"]`` is the
fighter the policy controls and ``state["opponent"]`` the other one.

An opponent is either a policy or :class:`CPU` (the game's own AI, level 1-9).

:class:`Duel` runs two policies on one game: both actions are written before
the lockstep gate advances, so they take effect on the same frame boundary.
Nothing here imports torch or any training code.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, runtime_checkable

import numpy as np

from ssbu_gym.env import gym_action, gym_obs
from ssbu_gym import objects as objects_mod
from ssbu_gym import set_state, stages
from ssbu_gym import kinds
from ssbu_gym import rules
from ssbu_gym.memory import status_kinds
from ssbu_gym.state_schema import CONTROLLER_FIELDS

# ---------------------------------------------------------------------------
# policies and opponents
# ---------------------------------------------------------------------------


@runtime_checkable
class Policy(Protocol):
    def reset(self) -> None: ...

    def act(self, state: dict) -> Any: ...


@dataclass(frozen=True)
class CPU:
    """The game's built-in AI as an opponent."""

    level: int = 7

    def __post_init__(self):
        if not 1 <= int(self.level) <= 9:
            raise ValueError("CPU level must be 1..9")


class PolicyFault(RuntimeError):
    """A competitor's policy broke the rules (raised, died, returned an invalid action, was too
    slow).  ``side`` is the player slot it controlled.  Anything else that goes wrong in an
    episode (the game, the reader, a refused reset) is infrastructure, not the policy's fault."""

    def __init__(self, side: int, reason: str):
        super().__init__(f"player {side + 1}'s policy: {reason}")
        self.side, self.reason = int(side), str(reason)


def check_policy(obj: Any, what: str = "policy") -> Any:
    """Return ``obj`` if it is a usable policy, else raise a clear error."""
    for name in ("reset", "act"):
        if not callable(getattr(obj, name, None)):
            raise TypeError(f"{what} must have a callable {name}()")
    return obj


def check_opponent(obj: Any) -> Any:
    return obj if isinstance(obj, CPU) else check_policy(obj, "opponent")


# ---------------------------------------------------------------------------
# ego-relative state
# ---------------------------------------------------------------------------


def ego_state(snap: Any, side: int, *, normalize: bool = False,
              damage_mode: str = "raw", frame_skip: int = 2,
              builder: gym_obs.PolicyObservation | None = None,
              projectiles: list | None = None, characters: tuple | None = None,
              stage: dict | None = None, score: dict | None = None,
              step: int = 0, max_steps: int | None = None,
              fighter_extra: dict | None = None, stocks: int = rules.STOCKS) -> dict:
    """The state a policy sees when it controls player ``side`` (0 or 1).

    ``obs`` is the flat observation with the ego fighter first, so a network
    trained as player 1 plays either side unchanged.  ``self``/``opponent``
    are the raw fighter dicts (copies): ``self`` keeps the controller fields,
    ``opponent`` does not (the opponent's inputs are hidden).  ``stocks_left``
    in each fighter dict is derived from ``score`` (deaths / kos), ``time_left``
    from ``max_steps``.
    """
    if side not in (0, 1):
        raise ValueError("side must be 0 or 1")
    fighters = snap.fighters
    me, other = fighters[side], fighters[1 - side]
    builder = builder or gym_obs.PolicyObservation(normalize=normalize,
                                                   damage_mode=damage_mode)
    chars = characters or (None, None)

    sc = score or {}
    lost = {side: int(sc.get("deaths", 0)), 1 - side: int(sc.get("kos", 0))}

    def fighter(f: dict, slot: int, hide_controller: bool = False) -> dict:
        ch = chars[slot] or kinds.fighter_name(int(f.get("kind", -1)))
        st = int(f.get("action_state", 0))
        d = dict(f, character=ch, status_name=kinds.status_name(st, ch), status_group=kinds.status_group(st, ch))
        fx = (fighter_extra or {}).get(slot)
        d.update(objects_mod.fighter_extra_dict(fx, ch, (float(f["x"]), float(f["y"]))))
        d["stocks_left"] = rules.stocks_left(lost[slot], stocks)
        if hide_controller:
            for key in CONTROLLER_FIELDS:
                d.pop(key, None)
        return d

    return {
        "obs": builder.build([me, other]),
        "self": fighter(me, side),
        "opponent": fighter(other, 1 - side, hide_controller=True),
        "frame": int(snap.game_frame),
        "stage_id": int(snap.stage_id),
        "blast": tuple(snap.blast),
        "side": int(side),
        "frame_skip": int(frame_skip),
        # weapons and items on the stage (nearest first); see ssbu_gym.objects
        "projectiles": objects_mod.relative(projectiles or [], side, me),
        "stage": dict(stage or {}),
        # running tally of this episode from your side: damage dealt / taken, KOs, deaths
        "score": dict(score or {}),
        "step": int(step),                       # decisions taken so far in this episode
        "max_steps": max_steps,                  # decisions in the episode (None: no limit)
        # decisions left on the game clock (None: no limit)
        "time_left": None if max_steps is None else max(0, int(max_steps) - int(step)),
    }


# ---------------------------------------------------------------------------
# pads
# ---------------------------------------------------------------------------

_PAD_NAMES = {"DPAD_L": "LEFT", "DPAD_R": "RIGHT"}


def canonical_to_pad(action: Any) -> dict:
    """Canonical action -> ``PadsBlock.set`` keyword arguments.

    ZL/ZR have no digital XInput bit; either one becomes a full left trigger.
    """
    can = gym_action.decode_action(action)
    names = []
    trigger = float(can["trigger"])
    for n in can["button_names"]:
        if n == "PLUS":
            continue                       # pauses the game: never reaches a pad during an episode
        if n in ("ZL", "ZR"):
            trigger = 1.0
        else:
            names.append(_PAD_NAMES.get(n, n))
    return {"buttons": names, "stick": tuple(float(v) for v in can["stick"]),
            "cstick": tuple(float(v) for v in can["cstick"]),
            "trigger": trigger}


# ---------------------------------------------------------------------------
# scoring
# ---------------------------------------------------------------------------

DEATH_WEIGHT = rules.DEATH_WEIGHT


@dataclass
class Score:
    """Running tally of one game from one side's view (see :mod:`ssbu_gym.rules`)."""

    dealt: float = 0.0
    taken: float = 0.0
    kos: int = 0          # opponent deaths
    deaths: int = 0       # own deaths
    percent: float = 0.0  # own damage percent now (decides a timed-out game with equal stocks)
    stocks: int = rules.STOCKS

    @property
    def value(self) -> float:
        """The tiebreak / diagnostic score: ``dealt - taken + 500 * (kos - deaths)``."""
        return self.dealt - self.taken + DEATH_WEIGHT * (self.kos - self.deaths)

    @property
    def stocks_left(self) -> int:
        return rules.stocks_left(self.deaths, self.stocks)

    def as_dict(self) -> dict:
        return {"dealt": self.dealt, "taken": self.taken, "kos": self.kos,
                "deaths": self.deaths, "score": self.value,
                "stocks_left": self.stocks_left, "percent": self.percent}


class ScoreKeeper:
    """Accumulates damage and deaths from successive snapshots.

    Damage counts only increases (it falls to 0 on a death, which is not
    damage dealt).  A death is a transition into a KO status; it is also
    the stock count (the game's own ``stock`` field is not reliable).
    """

    def __init__(self, stocks: int = rules.STOCKS):
        self.stocks = int(stocks)
        self.scores = [Score(stocks=self.stocks), Score(stocks=self.stocks)]
        self._prev: Any = None

    def reset(self, snap: Any = None) -> None:
        self.scores = [Score(stocks=self.stocks), Score(stocks=self.stocks)]
        self._prev = snap
        if snap is not None:
            self._percent(snap)

    def _percent(self, snap: Any) -> None:
        for i in (0, 1):
            f = snap.fighters[i]
            if gym_obs.fighter_valid(f):
                try:
                    # a KO'd fighter still shows the lost stock's damage until it respawns (434 of 435
                    # recorded deaths): the stock it has left is at 0 %
                    self.scores[i].percent = 0.0 if self._ko(f) else float(f.get("damage", 0.0))
                except (TypeError, ValueError):
                    pass

    @property
    def out(self) -> list[int]:
        """Sides that have lost their last stock."""
        return [i for i in (0, 1) if self.scores[i].stocks_left <= 0]

    @staticmethod
    def _ko(f: dict) -> bool:
        try:
            return int(f.get("action_state", -1)) in status_kinds.KO_KINDS
        except (TypeError, ValueError):
            return False

    def update(self, snap: Any) -> None:
        prev, self._prev = self._prev, snap
        if prev is None:
            return
        for i in (0, 1):
            j = 1 - i
            pi, ci = prev.fighters[i], snap.fighters[i]
            if not (gym_obs.fighter_valid(pi) and gym_obs.fighter_valid(ci)):
                continue
            gain = float(ci.get("damage", 0)) - float(pi.get("damage", 0))
            if gain > 0 and not self._ko(ci):
                self.scores[i].taken += gain
                self.scores[j].dealt += gain
            if self._ko(ci) and not self._ko(pi):
                self.scores[i].deaths += 1
                self.scores[j].kos += 1
        self._percent(snap)


# ---------------------------------------------------------------------------
# the duel
# ---------------------------------------------------------------------------


@dataclass
class DuelStep:
    frame: int
    terminated: bool
    truncated: bool
    end_reason: str | None
    actions: tuple          # canonical action per side (None for CPU / untouched)
    act_seconds: tuple      # wall time each policy took (0.0 for CPU)
    info: dict = field(default_factory=dict)


class Duel:
    """Drive both players of one match from two policies (or CPU).

    ``env`` is an :class:`~ssbu_gym.env.gym_env.SSBUGymEnv` that does **not**
    write input itself (``input_adapter=NoopInputAdapter()``); this class
    writes both pads.  ``pads`` is anything with ``set(player, **kw)``,
    ``neutral(player, connected=...)`` and ``write()`` (a
    :class:`~ssbu_gym.input.pads_block.PadsBlock` by default).

    ``players`` is ``(player0, player1)`` where each entry is a policy or
    :class:`CPU`.  A CPU slot's pad is left disconnected.
    """

    def __init__(self, env: Any, players: tuple, pads: Any = None,
                 clock: Callable[[], float] = time.perf_counter,
                 decision_timeout: float | None = None, objects: Any = None,
                 characters: tuple | None = None, stage: str | None = None,
                 diagnose: Callable[[], str] | None = None, status_path: str | None = None,
                 late_limit: int | None = None, stocks: int = rules.STOCKS):
        if len(players) != 2:
            raise ValueError("players must be (player0, player1)")
        self.players = tuple(check_opponent(p) for p in players)
        if all(isinstance(p, CPU) for p in self.players):
            raise ValueError("at least one side must be a policy")
        self.env = env
        self._own_pads = pads is None
        if pads is None:
            from ssbu_gym.input.pads_block import PadsBlock
            pads = PadsBlock().open()
        self.pads = pads
        self.clock = clock
        self.decision_timeout = decision_timeout
        if int(stocks) < 1:
            raise ValueError("stocks must be >= 1")
        #: stocks per fighter: a fighter that has died this many times has lost the game
        self.stocks = int(stocks)
        self.keeper = ScoreKeeper(self.stocks)
        self._builder = gym_obs.PolicyObservation(
            normalize=env.normalize_obs, damage_mode=env.damage_mode)
        self._snap = None
        self.characters = tuple(characters) if characters else (None, None)
        self.stage = stages.stage_info(stage)
        self.steps_taken = 0
        self.objects = objects             # an ObjectReader (or anything with read() and close())
        self._tracker = objects_mod.ObjectTracker()
        self._objs: list[dict] = []
        self._fext: dict = {}
        self.object_errors = 0
        self.reset_retries = 0
        self.status_path = status_path     # a JSON file the live view reads (None: off)
        self._act_seconds = (0.0, 0.0)
        self.diagnose = diagnose           # () -> text about the game, added to a failed reset
        self.late_decisions = [0, 0]
        #: more late decisions than this in one episode is a policy fault (None: no limit)
        self.late_limit = late_limit
        self._neutral = gym_action.neutral_action()

    # -- helpers --------------------------------------------------------
    def _cpu(self, side: int) -> bool:
        return isinstance(self.players[side], CPU)

    def _release(self) -> None:
        for s in (0, 1):
            self.pads.neutral(s, connected=not self._cpu(s))
        self.pads.write()

    # -- gym-like -------------------------------------------------------
    #: Spawn points on Final Destination: x = +-36 on the ground.
    SPAWN_X = 36.0
    SPAWN_TOLERANCE = 8.0
    RESET_ATTEMPTS = 3

    @classmethod
    def at_spawn(cls, snap: Any) -> bool:
        """Both fighters standing at their spawn points."""
        for f in snap.fighters[:2]:
            if (abs(abs(float(f.get("x", 0))) - cls.SPAWN_X) > cls.SPAWN_TOLERANCE
                    or abs(float(f.get("y", 0))) > 3.0
                    or int(f.get("on_ground", 0)) != 1):
                return False
        return True

    def _humans_waiting(self, snap: Any) -> bool:
        """Every human-controlled fighter in WAIT (status 0).  A reset that leaves one falling or landing (the previous
        game ended in the air) starts that game differently: ask for another rematch, which converges."""
        return all(int(snap.fighters[side].get("action_state", -1)) == 0
                   for side in (0, 1) if not self._cpu(side))

    SETTLE_STEPS = 12

    def _at_rest(self, prev: Any, snap: Any) -> bool:
        """Every human-controlled fighter idle (WAIT) and not drifting."""
        for side in (0, 1):
            if self._cpu(side):
                continue
            a, b = prev.fighters[side], snap.fighters[side]
            if (int(b.get("action_state", -1)) != 0
                    or abs(float(b.get("x", 0)) - float(a.get("x", 0))) > 0.02):
                return False
        return True

    def _settle(self) -> int:
        """A reset keeps the last run's momentum for a few frames (a fighter that
        was running when the episode ended slides on from the spawn point).  Step
        neutral decisions until our fighters stand still, so both sides start the
        episode at rest.  The steps are not counted in the episode.  Not done against
        the CPU: it attacks at once, so there is no resting state to wait for."""
        if any(self._cpu(side) for side in (0, 1)):
            return 0
        n = 0
        while n < self.SETTLE_STEPS:
            prev = self._snap
            self.env.step(self._neutral)
            self._snap = self.env.last_snapshot
            n += 1
            if self._at_rest(prev, self._snap):
                break
        self.env._step_count = 0
        return n

    RESET_RETRIES = 4

    def _reset_once(self, seed, options):
        """``env.reset`` that survives the runtime refusing a reset (no live fight at that
        instant): wait a moment for the fight to be live and ask again."""
        from ssbu_gym.input.gym_reset import ResetError
        for retry in range(self.RESET_RETRIES + 1):
            try:
                return self.env.reset(seed=seed, options=options)
            except ResetError as exc:
                if retry == self.RESET_RETRIES:
                    extra = self.diagnose() if self.diagnose else ""
                    raise ResetError(f"{exc}{extra}") from exc
                self.reset_retries += 1
                time.sleep(1.0 + retry)
        raise AssertionError("unreachable")

    def reset(self, *, seed: int | None = None, options: dict | None = None):
        """Start a fresh episode with both fighters at their spawn points.

        ``options={"set_state": {side: spec}}`` (side 0 = player 1) places fighters instead, see
        :mod:`ssbu_gym.set_state`.

        A reset right after a death hands back a fighter that is still
        respawning at the stage centre, so the reset is repeated (from a live
        state the next one is clean) up to ``RESET_ATTEMPTS`` times.
        """
        self._release()                      # no held input leaks across episodes
        placed = None
        if options and options.get("set_state") is not None:
            placed = set_state.parse(options["set_state"])
            options = dict(options, set_state=placed)
        for attempt in range(1, self.RESET_ATTEMPTS + 1):
            _, info = self._reset_once(seed, options)
            self._snap = self.env.last_snapshot
            if placed or (self.at_spawn(self._snap) and self._humans_waiting(self._snap)):
                break
        info["reset_attempts"] = attempt
        info["reset_at_spawn"] = self.at_spawn(self._snap)
        if placed:
            set_state.check(self._snap, placed)
        info["reset_settle_steps"] = 0 if placed else self._settle()
        self._tracker.reset()
        self._refresh_objects()
        self.keeper.reset(self._snap)
        self.steps_taken = 0
        self.write_status()
        self.late_decisions = [0, 0]
        for side, p in enumerate(self.players):
            if not isinstance(p, CPU):
                try:
                    p.reset()
                except Exception as exc:                   # noqa: BLE001
                    raise PolicyFault(side, f"reset() failed: {type(exc).__name__}: {exc}") from exc
        return self._states(), info

    def write_status(self) -> None:
        """Publish where the episode is (step, scores, decision times) for ``ssbu_gym.scripts.view``."""
        if not self.status_path:
            return
        import json
        import os
        names = ["cpu" if self._cpu(i) else type(self.players[i]).__name__ for i in (0, 1)]
        doc = {"written": time.time(), "step": self.steps_taken, "max_steps": self.env.max_steps,
               "frame": int(self._snap.game_frame) if self._snap is not None else 0,
               "players": names, "characters": list(self.characters),
               "scores": [s.as_dict() for s in self.keeper.scores],
               "stocks_left": [s.stocks_left for s in self.keeper.scores],
               "late": list(self.late_decisions), "act_ms": [round(1000 * v, 3) for v in self._act_seconds],
               "budget_ms": None if self.decision_timeout is None else 1000 * self.decision_timeout,
               "reset_retries": self.reset_retries, "object_errors": self.object_errors}
        tmp = self.status_path + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(doc, f)
            os.replace(tmp, self.status_path)
        except OSError:
            self.status_path = None                       # never let the viewer break the run

    def _refresh_objects(self) -> None:
        """Read the projectiles/items for the current frame (a failed read keeps none)."""
        if self.objects is None:
            return
        fighters = [(float(f["x"]), float(f["y"])) for f in self._snap.fighters[:2]]
        chars = tuple(self.characters[i] or kinds.fighter_name(int(self._snap.fighters[i].get("kind", -1)))
                      for i in (0, 1))
        try:
            self._objs = self._tracker.update(self.objects.read(), int(self._snap.game_frame),
                                              fighters=fighters, characters=chars)
        except Exception:                                  # noqa: BLE001
            self.object_errors += 1
            self._objs = []
        read_f = getattr(self.objects, "read_fighters", None)
        try:
            self._fext = read_f() if read_f else {}
        except Exception:                                  # noqa: BLE001
            self.object_errors += 1
            self._fext = {}

    def state(self, side: int) -> dict:
        """The ego state player ``side`` sees for the current decision.

        Read-only: it builds the state from the snapshot, projectiles, extra fighter fields
        and score already current after the last ``reset`` / ``step``.  It does not read the
        game or advance the object tracker, so calling it between decisions returns exactly
        the state the next ``act`` receives.
        """
        return ego_state(
            self._snap, side, frame_skip=self.env.frame_skip,
            builder=self._builder, projectiles=self._objs,
            characters=self.characters, stage=self.stage,
            score=self.keeper.scores[side].as_dict(), step=self.steps_taken,
            max_steps=self.env.max_steps, fighter_extra=self._fext,
            stocks=getattr(self, "stocks", rules.STOCKS))

    def _states(self) -> tuple:
        return tuple(None if self._cpu(s) else self.state(s) for s in (0, 1))

    def step(self) -> DuelStep:
        states = self._states()
        acts, secs = [None, None], [0.0, 0.0]
        for s in (0, 1):
            if self._cpu(s):
                continue
            t = self.clock()
            try:
                raw = self.players[s].act(states[s])
            except Exception as exc:                       # noqa: BLE001
                raise PolicyFault(s, f"act() failed: {type(exc).__name__}: {exc}") from exc
            secs[s] = self.clock() - t
            late = (self.decision_timeout is not None
                    and secs[s] > self.decision_timeout)
            if late:                          # a late decision is a neutral one
                self.late_decisions[s] += 1
                raw = self._neutral
                if self.late_limit is not None and self.late_decisions[s] > self.late_limit:
                    raise PolicyFault(s, f"too slow: more than {self.late_limit} decisions over "
                                         f"{1000 * (self.decision_timeout or 0):.0f} ms in one episode")
            try:
                acts[s] = gym_action.decode_action(raw)
            except Exception as exc:                       # noqa: BLE001
                raise PolicyFault(s, f"invalid action: {type(exc).__name__}: {exc}") from exc
        for s in (0, 1):
            if acts[s] is None:
                self.pads.neutral(s, connected=False)
            else:
                self.pads.set(s, **canonical_to_pad(acts[s]))
        self.pads.write()
        _, _, term, trunc, info = self.env.step(self._neutral)
        self._snap = self.env.last_snapshot
        self.steps_taken += 1
        self._refresh_objects()
        self.keeper.update(self._snap)
        self._act_seconds = tuple(secs)
        # the game ends at the first of: a fighter's last stock, the clock, the game ending the fight itself
        reason = info.get("end_reason")
        if self.keeper.out:
            term, trunc, reason = True, False, rules.END_STOCKS
        elif trunc:
            reason = rules.END_TIME
        elif term:
            reason = rules.END_GAME
        info["end_reason"] = reason
        info["stocks_left"] = [s.stocks_left for s in self.keeper.scores]
        self.write_status()
        return DuelStep(frame=int(self._snap.game_frame), terminated=bool(term),
                        truncated=bool(trunc), end_reason=reason if (term or trunc) else None,
                        actions=tuple(acts), act_seconds=tuple(secs), info=info)

    @property
    def scores(self) -> list[Score]:
        return self.keeper.scores

    def outcome(self) -> tuple:
        """``(winner side 0/1 or None for a draw, decided_by)`` of the game as it stands (:func:`rules.decide`)."""
        w, how = rules.decide(self.keeper.scores[0].as_dict(), self.keeper.scores[1].as_dict())
        return (None if w is None else (0 if w == "a" else 1)), how

    def close(self) -> None:
        try:
            self._release()
        finally:
            if self.objects is not None:
                self.objects.close()
            closer = getattr(self.pads, "close", None)
            if self._own_pads and callable(closer):     # a Game's pads stay open
                closer()
            self.env.close()


def duel_env_kwargs() -> dict:
    """Keyword arguments for an ``SSBUGymEnv`` that a :class:`Duel` drives.

    The Duel counts stocks itself (deaths), so the env neither ends an episode on nor waits for the game's
    ``stock`` field (it is not a reliable count)."""
    from ssbu_gym.env.gym_env import NoopInputAdapter
    return {"input_adapter": NoopInputAdapter(), "stock_termination": False,
            "require_positive_stock": False}
