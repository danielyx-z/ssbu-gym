"""The training env: tournament-state parity, one decision per step, reward, restart, endings (no game)."""
import unittest
from types import SimpleNamespace

import numpy as np

from ssbu_gym import duel, rules
from ssbu_gym.env import gym_action
from ssbu_gym.env import gym_env as ge
from ssbu_gym.memory.status_kinds import KO_KINDS
from ssbu_gym.train import TrainEnv

KO = min(KO_KINDS)

PADS = SimpleNamespace(neutral=lambda *a, **k: None, set=lambda *a, **k: None,
                       write=lambda: None)


class ScriptEnv:
    """Stands in for SSBUGymEnv under a Duel: scripted deaths and damage per decision."""

    normalize_obs, damage_mode, frame_skip = False, "raw", 2

    def __init__(self, damage=None, deaths=None, max_steps=100):
        self.deaths = {0: set((deaths or {}).get(0, ())), 1: set((deaths or {}).get(1, ()))}
        self.damage = damage or (lambda side, t: 0.0)
        self.max_steps = max_steps
        self._step_count = 0
        self.steps = 0
        self.last_snapshot = self._snap(0)
        self.closed = False

    def _snap(self, t):
        fighters = []
        for side in (0, 1):
            ko = t in self.deaths[side]
            fighters.append(ge.make_fighter(
                entry_id=side, kind=1, x=(-36.0 if side == 0 else 36.0), y=0.0,
                on_ground=1, action_state=KO if ko else 0,
                damage=0.0 if ko else self.damage(side, t)))
        return SimpleNamespace(fighters=tuple(fighters), game_frame=2 * t, stage_id=3,
                               blast=(-240.0, 240.0, 180.0, -140.0))

    def reset(self, seed=None, options=None):
        self._step_count = 0
        self.steps = 0
        self.last_snapshot = self._snap(0)
        return None, {}

    def step(self, action):
        self.steps += 1
        self._step_count += 1
        self.last_snapshot = self._snap(self._step_count)
        truncated = self.max_steps is not None and self._step_count >= self.max_steps
        return None, 0.0, False, truncated, {"end_reason": "max_steps" if truncated else None}

    def close(self):
        self.closed = True


class Recorder:
    """A policy that keeps the exact states the Duel hands it, then plays the real one."""

    def __init__(self, inner, states):
        self.inner, self.states = inner, states

    def reset(self):
        self.inner.reset()

    def act(self, state):
        self.states.append(state)
        return self.inner.act(state)


class FakeGame:
    """A Game whose make_duel builds a real Duel on scripted fake envs."""

    def __init__(self, factory):
        self.factory = factory
        self.pads = PADS
        self.worn = False
        self.restarts = 0
        self.duels = []
        self.envs = []
        self.records = []

    def worn_out(self, stocks=rules.STOCKS):
        return self.worn

    def restart(self):
        self.restarts += 1
        self.worn = False
        return self

    def make_duel(self, players, **kwargs):
        kwargs.pop("seed", None)
        max_steps = kwargs.pop("max_steps", 100)
        frame_skip = kwargs.pop("frame_skip", 2)
        env = self.factory(max_steps=max_steps, frame_skip=frame_skip)
        self.envs.append(env)
        agent, opponent = players
        d = duel.Duel(env, (Recorder(agent, self.records), opponent),
                      pads=self.pads, **kwargs)
        self.duels.append(d)
        return d


def make_game(damage=None, deaths=None):
    def factory(max_steps=100, frame_skip=2):
        env = ScriptEnv(damage=damage, deaths=deaths, max_steps=max_steps)
        env.frame_skip = frame_skip
        return env
    return FakeGame(factory)


def assert_state_equal(test, a, b):
    test.assertEqual({k: v for k, v in a.items() if k != "obs"},
                     {k: v for k, v in b.items() if k != "obs"})
    np.testing.assert_array_equal(a["obs"], b["obs"])


def neutral():
    return gym_action.neutral_action()


class TrainEnvTest(unittest.TestCase):
    def test_state_and_obs_are_exactly_what_a_duel_policy_gets(self):
        game = make_game(damage=lambda side, t: 7.0 * t if side == 1 else 0.0)
        env = TrainEnv(game, opponent=duel.CPU(7), max_steps=10)
        obs0, info0 = env.reset(seed=0)
        obs1, _, _, _, info1 = env.step(neutral())
        _, _, _, _, _ = env.step(neutral())
        self.assertEqual(len(game.records), 2)
        assert_state_equal(self, info0["state"], game.records[0])
        assert_state_equal(self, info1["state"], game.records[1])
        self.assertEqual((obs0.dtype, obs0.shape), (np.float32, (112,)))
        np.testing.assert_array_equal(obs0, info0["state"]["obs"])
        np.testing.assert_array_equal(obs1, info1["state"]["obs"])

    def test_one_duel_decision_per_step(self):
        game = make_game()
        env = TrainEnv(game, opponent=duel.CPU(7), max_steps=10)
        env.reset(seed=0)
        for _ in range(3):
            env.step(neutral())
        self.assertEqual(game.envs[0].steps, 3)
        self.assertEqual(len(game.records), 3)          # one act per decision
        self.assertEqual(env._duel.steps_taken, 3)

    def test_default_reward_is_the_score_delta(self):
        game = make_game(damage=lambda side, t: 10.0 * t if side == 1 else 0.0)
        env = TrainEnv(game, opponent=duel.CPU(7), max_steps=10)
        env.reset(seed=0)
        _, r1, _, _, _ = env.step(neutral())
        _, r2, _, _, _ = env.step(neutral())
        self.assertAlmostEqual(r1, 10.0)                # opponent damage 0 -> 10
        self.assertAlmostEqual(r2, 10.0)                # 10 -> 20

    def test_reset_restarts_a_worn_out_game_and_makes_a_new_duel(self):
        game = make_game()
        env = TrainEnv(game, opponent=duel.CPU(7), max_steps=10)
        env.reset(seed=0)
        old_duel, old_env = game.duels[0], game.envs[0]
        game.worn = True
        obs, info = env.reset(seed=1)
        self.assertEqual(game.restarts, 1)
        self.assertEqual(len(game.duels), 2)
        self.assertTrue(old_env.closed)
        self.assertIsNot(env._duel, old_duel)
        self.assertIs(env._duel, game.duels[1])
        self.assertEqual(obs.shape, (112,))
        self.assertEqual(info["state"]["step"], 0)
        game.worn = False
        env.reset()
        self.assertEqual(game.restarts, 1)              # a healthy game is reused
        self.assertEqual(len(game.duels), 2)

    def test_last_stock_terminates(self):
        game = make_game(deaths={0: [1]})
        env = TrainEnv(game, opponent=duel.CPU(7), max_steps=10, stocks=1)
        env.reset(seed=0)
        _, _, terminated, truncated, info = env.step(neutral())
        self.assertTrue(terminated)
        self.assertFalse(truncated)
        self.assertEqual(info["end_reason"], rules.END_STOCKS)

    def test_max_steps_truncates(self):
        game = make_game()
        env = TrainEnv(game, opponent=duel.CPU(7), max_steps=3)
        env.reset(seed=0)
        for _ in range(2):
            _, _, terminated, truncated, _ = env.step(neutral())
            self.assertFalse(terminated or truncated)
        _, _, terminated, truncated, info = env.step(neutral())
        self.assertFalse(terminated)
        self.assertTrue(truncated)
        self.assertEqual(info["end_reason"], rules.END_TIME)


if __name__ == "__main__":
    unittest.main()


class DefaultOpponentTest(unittest.TestCase):
    def test_default_opponent_is_the_started_cpu(self):
        from ssbu_gym import duel, launch
        game = launch.Game.__new__(launch.Game)
        game.match = launch.solo_match(3)
        self.assertEqual(game.make_train_env().opponent, duel.CPU(3))
        game.match = launch.duel_match()
        with self.assertRaises(ValueError):
            game.make_train_env()
