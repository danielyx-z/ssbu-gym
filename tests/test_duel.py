"""Policy-vs-policy: ego state, scoring and pad mapping (pure functions; the live game is in test_live_game.py)."""
import unittest
from types import SimpleNamespace

import numpy as np

from ssbu_gym import duel
from ssbu_gym.env import gym_env as ge
from ssbu_gym.env.gym_obs import PER_FIGHTER_SIZE


def snap(f0=None, f1=None, frame=0):
    return SimpleNamespace(
        fighters=(f0 or ge.make_fighter(), f1 or ge.make_fighter()),
        game_frame=frame, stage_id=3, blast=(-240.0, 240.0, 180.0, -140.0))


class EgoStateTest(unittest.TestCase):
    def test_sides_see_themselves_first(self):
        s = snap(ge.make_fighter(x=-30.0, damage=10.0),
                 ge.make_fighter(x=40.0, damage=80.0))
        a, b = duel.ego_state(s, 0), duel.ego_state(s, 1)
        self.assertEqual(a["self"]["damage"], 10.0)
        self.assertEqual(a["opponent"]["damage"], 80.0)
        self.assertEqual(b["self"]["damage"], 80.0)
        self.assertEqual(b["opponent"]["damage"], 10.0)
        self.assertEqual((a["side"], b["side"]), (0, 1))

    def test_obs_is_ego_first_so_one_net_plays_both_sides(self):
        s = snap(ge.make_fighter(x=-30.0), ge.make_fighter(x=40.0))
        a, b = duel.ego_state(s, 0), duel.ego_state(s, 1)
        n = PER_FIGHTER_SIZE
        np.testing.assert_array_equal(a["obs"][:n], b["obs"][n:])
        np.testing.assert_array_equal(a["obs"][n:], b["obs"][:n])
        self.assertEqual(a["obs"].dtype, np.float32)

    def test_state_is_a_copy(self):
        s = snap()
        st = duel.ego_state(s, 0)
        st["self"]["damage"] = 999
        self.assertNotEqual(s.fighters[0].get("damage"), 999)

    def test_bad_side(self):
        with self.assertRaises(ValueError):
            duel.ego_state(snap(), 2)

    def test_the_opponents_controller_input_is_hidden(self):
        fields = ("buttons", "stick_x", "stick_y", "cstick_x", "cstick_y", "trigger")
        s = snap(ge.make_fighter(buttons=1, stick_x=0.5, stick_y=-0.5, cstick_x=0.25, cstick_y=-0.25, trigger=1.0),
                 ge.make_fighter(buttons=2, stick_x=-1.0))
        a, b = duel.ego_state(s, 0), duel.ego_state(s, 1)
        for key in fields:
            self.assertIn(key, a["self"])
            self.assertNotIn(key, a["opponent"])
            self.assertIn(key, b["self"])
            self.assertNotIn(key, b["opponent"])
        self.assertEqual((a["self"]["buttons"], b["self"]["buttons"]), (1, 2))
        # the observation is built from the same two dicts and is unchanged
        from ssbu_gym.env.gym_obs import PolicyObservation
        np.testing.assert_array_equal(PolicyObservation().build([a["self"], a["opponent"]]), a["obs"])


class ScoreTest(unittest.TestCase):
    def test_damage_and_deaths(self):
        k = duel.ScoreKeeper()
        k.reset(snap())
        k.update(snap(ge.make_fighter(damage=0), ge.make_fighter(damage=12)))
        k.update(snap(ge.make_fighter(damage=5), ge.make_fighter(damage=12)))
        self.assertEqual((k.scores[0].dealt, k.scores[0].taken), (12.0, 5.0))
        self.assertEqual((k.scores[1].dealt, k.scores[1].taken), (5.0, 12.0))
        self.assertEqual(k.scores[0].value, 7.0)
        self.assertEqual(k.scores[1].value, -7.0)

    def test_death_counts_once_and_damage_reset_is_not_dealt(self):
        k = duel.ScoreKeeper()
        k.reset(snap(ge.make_fighter(damage=140), ge.make_fighter()))
        for st in (181, 470, 470):          # entry, then flight: one death
            k.update(snap(ge.make_fighter(damage=0, action_state=st),
                          ge.make_fighter()))
        self.assertEqual((k.scores[0].deaths, k.scores[1].kos), (1, 1))
        self.assertEqual(k.scores[0].taken, 0.0)
        self.assertEqual(k.scores[1].dealt, 0.0)
        self.assertEqual(k.scores[1].value, 500.0)
        self.assertEqual(k.scores[0].value, -500.0)
        # a second, separate death after respawn counts again
        k.update(snap(ge.make_fighter(action_state=0), ge.make_fighter()))
        k.update(snap(ge.make_fighter(action_state=181), ge.make_fighter()))
        self.assertEqual(k.scores[0].deaths, 2)

    def test_scores_are_zero_sum(self):
        k = duel.ScoreKeeper()
        k.reset(snap())
        k.update(snap(ge.make_fighter(damage=30), ge.make_fighter(damage=9)))
        self.assertEqual(k.scores[0].value + k.scores[1].value, 0.0)


class PadMapTest(unittest.TestCase):
    def test_buttons_sticks_and_triggers(self):
        act = {"buttons": np.array([1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], np.int8),
               "stick": [0.5, -1.0], "cstick": [0.0, 1.0]}
        kw = duel.canonical_to_pad(act)
        self.assertEqual(sorted(kw["buttons"]), ["A", "RIGHT"])
        self.assertEqual(kw["trigger"], 1.0)           # ZL -> trigger
        self.assertEqual(kw["stick"], (0.5, -1.0))

    def test_flat_vector(self):
        v = np.zeros(16, np.float32)
        v[1] = 1
        self.assertEqual(duel.canonical_to_pad(v)["buttons"], ["B"])


if __name__ == "__main__":
    unittest.main()
