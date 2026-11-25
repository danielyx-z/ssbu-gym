"""Policy-vs-policy: ego state, scoring, pads, and the Duel stepper (mock game)."""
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


class FakePads:
    def __init__(self):
        self.writes = []
        self.cur = {}

    def set(self, player, **kw):
        self.cur[player] = ("set", kw)

    def neutral(self, player, connected=True):
        self.cur[player] = ("neutral", connected)

    def write(self):
        self.writes.append(dict(self.cur))


class Scripted:
    def __init__(self, button=None, stick=(0.0, 0.0)):
        self.button, self.stick = button, stick
        self.resets, self.states = 0, []

    def reset(self):
        self.resets += 1

    def act(self, state):
        self.states.append(state)
        b = np.zeros(12, np.int8)
        if self.button:
            b[["A", "B"].index(self.button)] = 1
        return {"buttons": b, "stick": self.stick, "cstick": (0.0, 0.0)}


class ClockedPolicy(Scripted):
    """Advances a fake clock by ``slow`` seconds per decision."""

    def __init__(self, clock, slow):
        super().__init__("A")
        self.clock, self.slow = clock, slow

    def act(self, state):
        self.clock[0] += self.slow
        return super().act(state)


class DuelTest(unittest.TestCase):
    def setUp(self):
        self.fix = ge.ShmFixture()
        self.fix.set_fighters([ge.make_fighter(x=-30, damage=0),
                               ge.make_fighter(x=30, damage=0)])
        self.fix.start_publisher(hz=500)
        self.env = ge.SSBUGymEnv(
            shm_path=self.fix.path, reset_fn=lambda: None,
            max_steps=50, frame_timeout=2.0, reset_timeout=3.0,
            spawn_stable_frames=1, **duel.duel_env_kwargs())
        self.pads = FakePads()

    def tearDown(self):
        self.env.close()
        self.fix.close()

    def test_rejects_bad_players(self):
        with self.assertRaises(TypeError):
            duel.Duel(self.env, (object(), Scripted()), pads=self.pads)
        with self.assertRaises(ValueError):
            duel.Duel(self.env, (duel.CPU(7), duel.CPU(7)), pads=self.pads)
        with self.assertRaises(ValueError):
            duel.CPU(0)

    def test_both_policies_act_each_step_with_their_own_view(self):
        a, b = Scripted("A", (1.0, 0.0)), Scripted("B", (-1.0, 0.0))
        d = duel.Duel(self.env, (a, b), pads=self.pads)
        states, _ = d.reset()
        self.assertEqual((a.resets, b.resets), (1, 1))
        self.assertEqual((states[0]["side"], states[1]["side"]), (0, 1))
        for _ in range(3):
            d.step()
        self.assertEqual((len(a.states), len(b.states)), (3, 3))
        last = self.pads.writes[-1]
        self.assertEqual(last[0][1]["buttons"], ["A"])
        self.assertEqual(last[1][1]["buttons"], ["B"])
        self.assertEqual(last[0][1]["stick"], (1.0, 0.0))
        self.assertEqual(last[1][1]["stick"], (-1.0, 0.0))
        self.assertEqual(a.states[0]["self"]["x"], -30.0)
        self.assertEqual(b.states[0]["self"]["x"], 30.0)

    def test_cpu_slot_is_never_written(self):
        a = Scripted("A")
        d = duel.Duel(self.env, (duel.CPU(7), a), pads=self.pads)
        states, _ = d.reset()
        self.assertIsNone(states[0])
        d.step()
        last = self.pads.writes[-1]
        self.assertEqual(last[0], ("neutral", False))      # CPU pad disconnected
        self.assertEqual(last[1][0], "set")

    def test_pads_are_released_on_reset(self):
        d = duel.Duel(self.env, (Scripted("A"), Scripted("B")), pads=self.pads)
        d.reset()
        self.assertEqual(self.pads.writes[0],
                         {0: ("neutral", True), 1: ("neutral", True)})

    def test_slow_decision_becomes_neutral_and_is_counted(self):
        clock = [0.0]
        slow = ClockedPolicy(clock, 0.5)
        d = duel.Duel(self.env, (slow, Scripted("B")), pads=self.pads,
                      clock=lambda: clock[0], decision_timeout=0.1)
        d.reset()
        d.step()
        self.assertEqual(d.late_decisions, [1, 0])
        self.assertEqual(self.pads.writes[-1][0][1]["buttons"], [])
        self.assertEqual(self.pads.writes[-1][1][1]["buttons"], ["B"])

    def test_scores_follow_the_game(self):
        d = duel.Duel(self.env, (Scripted(), Scripted()), pads=self.pads)
        d.reset()
        self.fix.set_fighters([ge.make_fighter(x=-30, damage=0),
                               ge.make_fighter(x=30, damage=20)])
        for _ in range(3):
            d.step()
        self.assertEqual(d.scores[0].dealt, 20.0)
        self.assertEqual(d.scores[1].taken, 20.0)
        self.assertEqual(d.scores[0].value, 20.0)

    def test_truncation_is_reported(self):
        self.env.max_steps = 2
        d = duel.Duel(self.env, (Scripted(), Scripted()), pads=self.pads)
        d.reset()
        r1, r2 = d.step(), d.step()
        self.assertFalse(r1.truncated)
        self.assertTrue(r2.truncated)
        self.assertEqual(r2.end_reason, "max_steps")


if __name__ == "__main__":
    unittest.main()
