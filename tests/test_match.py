"""Match runner: side alternation, seeds, totals, error handling (mock game)."""
import unittest

import numpy as np

from ssbu_gym import duel, match
from ssbu_gym.env import gym_env as ge
from tests.test_duel import FakePads, Scripted


class Hitter(Scripted):
    def __init__(self, name):
        super().__init__()
        self.name = name


class Boom(Scripted):
    def act(self, state):
        raise RuntimeError("policy crashed")


class MatchTest(unittest.TestCase):
    def setUp(self):
        self.made = []
        self.fixes = []

    def tearDown(self):
        for f in self.fixes:
            f.close()

    def make_duel(self, players):
        fix = ge.ShmFixture()
        self.fixes.append(fix)
        fix.set_fighters([ge.make_fighter(x=-30), ge.make_fighter(x=30)])
        fix.start_publisher(hz=500)
        env = ge.SSBUGymEnv(shm_path=fix.path, reset_fn=lambda: None,
                            max_steps=4, frame_timeout=2.0, reset_timeout=3.0,
                            spawn_stable_frames=1, **duel.duel_env_kwargs())
        d = duel.Duel(env, players, pads=FakePads())
        self.made.append((players, fix))
        return d

    def test_sides_alternate_and_seeds_pair_up(self):
        a, b = Scripted(), Scripted()
        res = match.play_match(a, b, self.make_duel, episodes=4, seed=10)
        self.assertEqual([e.a_side for e in res.episodes], [0, 1, 0, 1])
        self.assertEqual([e.seed for e in res.episodes], [10, 10, 11, 11])
        self.assertIs(self.made[0][0][0], a)
        self.assertIs(self.made[1][0][0], b)        # swapped on episode 1
        self.assertTrue(all(e.end_reason == "max_steps" for e in res.episodes))
        self.assertTrue(all(e.steps == 4 for e in res.episodes))

    def test_scores_follow_the_competitor_not_the_slot(self):
        # whoever is in slot 1 takes 20 damage every episode
        a, b = Scripted(), Scripted()

        def make(players):
            d = self.make_duel(players)
            fix, orig = self.fixes[-1], d.reset

            def reset(**kw):                     # damage lands after the reset
                out = orig(**kw)
                fix.set_fighters([ge.make_fighter(x=-30),
                                  ge.make_fighter(x=30, damage=20)])
                return out
            d.reset = reset
            return d

        res = match.play_match(a, b, make, episodes=2)
        # episode 0: a in slot 0 -> a dealt 20; episode 1: a in slot 1 -> a took 20
        self.assertEqual(res.episodes[0].a["dealt"], 20.0)
        self.assertEqual(res.episodes[1].a["taken"], 20.0)
        self.assertEqual(res.a_score, 0.0)
        self.assertEqual(res.b_score, 0.0)
        self.assertIsNone(res.winner)
        s = res.summary()
        self.assertEqual(s["a"]["dealt"], 20.0)
        self.assertEqual(s["b"]["dealt"], 20.0)

    def test_cpu_opponent(self):
        res = match.play_match(Scripted(), duel.CPU(7), self.make_duel, episodes=2)
        self.assertEqual(len(res.episodes), 2)
        with self.assertRaises(ValueError):
            match.play_match(duel.CPU(3), duel.CPU(7), self.make_duel)

    def test_a_crashing_policy_is_recorded_not_fatal(self):
        res = match.play_match(Boom(), Scripted(), self.make_duel, episodes=2)
        self.assertEqual(len(res.episodes), 2)
        self.assertTrue(all(e.error and "policy crashed" in e.error
                            for e in res.episodes))
        self.assertEqual(len(res.summary()["errors"]), 2)

    def test_can_stop_on_first_error(self):
        with self.assertRaises(RuntimeError):
            match.play_match(Boom(), Scripted(), self.make_duel, episodes=2,
                             keep_going=False)

    def test_callback_and_runner_cap(self):
        seen = []
        res = match.play_match(Scripted(), Scripted(), self.make_duel,
                               episodes=1, max_steps=2, on_episode=seen.append)
        self.assertEqual(len(seen), 1)
        self.assertEqual(res.episodes[0].end_reason, "runner_max_steps")


if __name__ == "__main__":
    unittest.main()
