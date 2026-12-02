"""A Gymnasium env for training on your own game.

:class:`TrainEnv` drives a :class:`~ssbu_gym.duel.Duel` with the learner as player 1.
The important difference from :meth:`~ssbu_gym.launch.Game.make_env` is the state:
``info["state"]`` is exactly the ego state a tournament ``act(state)`` receives
(``self``/``opponent``, ``projectiles``, ``score``, ``time_left``, ...), and ``obs``
is ``state["obs"]``.  One ``step`` is one Duel decision (``frame_skip`` game frames).

:meth:`~ssbu_gym.launch.Game.make_train_env` builds one for a running game.

    with launch.Game(launch.SOLO_MATCH) as game:
        env = game.make_train_env(max_steps=600)
        obs, info = env.reset(seed=0)
        while True:
            obs, reward, terminated, truncated, info = env.step(policy(obs))
            if terminated or truncated:
                break
"""
from __future__ import annotations

from typing import Any, Callable

import gymnasium as gym
import numpy as np

from ssbu_gym import duel, rules
from ssbu_gym.env import gym_action, gym_obs


class _ActionPolicy:
    """The Duel's player 0: returns whatever :class:`TrainEnv` was last given."""

    def __init__(self):
        self.action = None

    def reset(self) -> None:
        pass

    def act(self, state: dict) -> Any:
        return self.action


class TrainEnv(gym.Env):
    """One learner against ``opponent``, with the tournament's ``state``.

    ``game`` is a started :class:`~ssbu_gym.launch.Game`.  ``opponent`` is a policy
    (the game must have been started with ``launch.duel_match``) or
    :class:`~ssbu_gym.duel.CPU` (``launch.solo_match``); :meth:`~ssbu_gym.launch.Game.make_train_env`
    picks the level the game was started with.

    ``reward`` is ``callable(previous_state, state) -> float``.  The default is the
    change in the learner's ``state["score"]["score"]``.  Decisions have no wall-clock
    timeout.  Before a reset on a worn-out game (``game.worn_out()``) the Duel is
    closed, the game restarted and a new Duel made.  :meth:`close` closes the Duel,
    not the game.
    """

    metadata = {"render_modes": []}

    def __init__(self, game: Any, opponent: Any = None, *,
                 max_steps: int = rules.GAME_STEPS,
                 reward: Callable[[dict, dict], float] | None = None,
                 seed: int = 0, frame_skip: int = rules.FRAME_SKIP,
                 stocks: int = rules.STOCKS, **duel_kwargs):
        super().__init__()
        self.game = game
        self.opponent = duel.CPU(7) if opponent is None else duel.check_opponent(opponent)
        self.max_steps = int(max_steps)
        self.reward = reward
        self.seed = 0 if seed is None else int(seed)
        self.frame_skip = int(frame_skip)
        self.stocks = int(stocks)
        self.duel_kwargs = dict(duel_kwargs)
        self._agent = _ActionPolicy()
        self._duel: duel.Duel | None = None
        self._state: dict | None = None
        self.observation_space = gym_obs.observation_space(False)
        self.action_space = gym_action.make_action_space()

    # -- lifecycle ------------------------------------------------------
    def _make_duel(self) -> duel.Duel:
        kwargs = dict(self.duel_kwargs)
        kwargs.setdefault("seed", self.seed)
        kwargs.setdefault("max_steps", self.max_steps)
        kwargs.setdefault("frame_skip", self.frame_skip)
        kwargs.setdefault("stocks", self.stocks)
        kwargs.setdefault("decision_timeout", None)     # the learner may be slow
        return self.game.make_duel((self._agent, self.opponent), **kwargs)

    def _close_duel(self) -> None:
        d, self._duel, self._state = self._duel, None, None
        if d is not None:
            d.close()

    def close(self) -> None:
        """Close the Duel (the game stays running)."""
        self._close_duel()

    # -- gym-like -------------------------------------------------------
    def reset(self, *, seed: int | None = None, options: dict | None = None):
        """Start a fresh game; return ``(state["obs"], info)`` with ``info["state"]``.

        ``options={"set_state": {"self": spec, "opponent": spec}}`` places either fighter, see
        :mod:`ssbu_gym.set_state`.
        """
        super().reset(seed=seed)
        if self.game.worn_out():
            self._close_duel()
            self.game.restart()
        if self._duel is None:
            self._duel = self._make_duel()
        _, info = self._duel.reset(seed=self.seed if seed is None else int(seed),
                                   **self._duel_options(options))
        self._state = self._duel.state(0)
        info = dict(info)
        info["state"] = self._state
        return self._obs(self._state), info

    @staticmethod
    def _duel_options(options: dict | None) -> dict:
        """``"self"`` / ``"opponent"`` as the Duel's sides (the learner is player 1)."""
        if not options or options.get("set_state") is None:
            return {}
        sides = {"self": 0, "opponent": 1}
        spec = options["set_state"]
        if set(spec) - set(sides):
            raise ValueError('set_state: the keys are "self" and "opponent"')
        return {"options": {"set_state": {sides[k]: v for k, v in spec.items()}}}

    def step(self, action: Any):
        """One Duel decision; the returned state is the next decision's ``act`` state."""
        if self._duel is None:
            raise RuntimeError("reset() the environment before step()")
        previous = self._state if self._state is not None else self._duel.state(0)
        self._agent.action = action
        result = self._duel.step()
        state = self._duel.state(0)
        if self.reward is None:
            reward = float(state["score"]["score"]) - float(previous["score"]["score"])
        else:
            reward = float(self.reward(previous, state))
        self._state = state
        info = dict(result.info)
        info["state"] = state
        info["actions"] = result.actions
        info["act_seconds"] = result.act_seconds
        return self._obs(state), reward, bool(result.terminated), bool(result.truncated), info

    def render(self):
        return None

    @staticmethod
    def _obs(state: dict) -> np.ndarray:
        return np.asarray(state["obs"], dtype=np.float32)
