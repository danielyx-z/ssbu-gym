"""The wall-clock deadline of ``match.play_match`` (fake clock, fake duels; no game)."""
import unittest
from types import SimpleNamespace

from ssbu_gym import duel as duel_mod, match


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class TimedDuel:
    """Every step costs ``cost`` seconds of fake time; the episode ends by itself after ``length`` steps."""

    def __init__(self, clock, cost, length=100, fault_at=None):
        self.clock, self.cost, self.length, self.fault_at = clock, cost, length, fault_at
        self.steps = 0
        self.scores = [duel_mod.Score(dealt=10.0, taken=4.0), duel_mod.Score(dealt=4.0, taken=10.0)]
        self.late_decisions = [0, 0]
        self.closed = False

    def reset(self, seed=None):
        return None, {}

    def step(self):
        self.steps += 1
        self.clock.t += self.cost
        if self.steps == self.fault_at:
            raise duel_mod.PolicyFault(0, "act() failed: boom")
        return SimpleNamespace(terminated=False, truncated=self.steps >= self.length, end_reason="max_steps")

    def close(self):
        self.closed = True


class P:
    def reset(self): pass
    def act(self, s): return {}


def play(clock, costs, deadline, episodes=10, **kw):
    made = []

    def make(players):
        d = TimedDuel(clock, costs[min(len(made), len(costs) - 1)], **kw)
        made.append(d)
        return d
    res = match.play_match(P(), duel_mod.CPU(7), make, episodes=episodes, deadline=deadline, clock=clock)
    return res, made


class DeadlineTest(unittest.TestCase):
    def test_without_a_deadline_nothing_changes(self):
        c = Clock()
        res, _ = play(c, [1.0], None, episodes=3)
        self.assertTrue(res.complete)
        self.assertFalse(res.time_capped)
        self.assertEqual(len(res.episodes), 3)

    def test_an_episode_that_cannot_finish_is_not_started(self):
        c = Clock()                                   # 100 s per episode, 180 s to play
        res, made = play(c, [1.0], deadline=180.0)
        self.assertEqual(len(res.episodes), 1)        # 100 + an estimated 100 > 180
        self.assertEqual(len(made), 1)
        self.assertTrue(res.time_capped)
        self.assertFalse(res.complete)
        self.assertFalse(res.episodes[0].time_capped)  # the one that ran finished normally
        self.assertEqual(res.episodes[0].end_reason, "max_steps")
        self.assertEqual(res.summary()["time_capped"], True)

    def test_the_running_episode_is_cut_at_the_deadline_and_nobody_is_blamed(self):
        c = Clock()                                   # two 20 s episodes, then one at 5 s a step
        res, made = play(c, [0.2, 0.2, 5.0], deadline=180.0)
        last = res.episodes[-1]
        self.assertEqual(len(res.episodes), 3)
        self.assertEqual((last.end_reason, last.time_capped), ("time_capped", True))
        self.assertEqual(last.steps, 28)              # 40 + 28 * 5 = 180
        self.assertIsNone(last.fault)
        self.assertIsNone(last.error)
        self.assertFalse(last.void)
        self.assertEqual(res.summary()["faults"], {"a": 0, "b": 0})
        self.assertEqual(last.a["score"], 6.0)        # as it stood: no fault penalty
        self.assertTrue(made[-1].closed)              # the duel is closed like any other
        self.assertTrue(res.time_capped)
        self.assertFalse(res.complete)
        self.assertEqual(res.summary()["void_episodes"], 0)

    def test_a_deadline_already_past_plays_nothing(self):
        c = Clock()
        c.t = 500.0
        res, made = play(c, [1.0], deadline=180.0)
        self.assertEqual((res.episodes, made, res.time_capped), ([], [], True))

    def test_the_longest_finished_episode_is_the_estimate(self):
        c = Clock()                                   # 30 s, then 90 s: after 120 s one more 90 s does not fit
        res, made = play(c, [0.3, 0.9], deadline=200.0)
        self.assertEqual(len(res.episodes), 2)
        self.assertTrue(res.time_capped)

    def test_a_real_fault_is_still_a_fault_not_a_time_cap(self):
        c = Clock()
        res, _ = play(c, [1.0], deadline=1000.0, episodes=2, fault_at=3)
        self.assertEqual(res.summary()["faults"]["a"], 2)
        self.assertFalse(res.time_capped)
        self.assertTrue(res.complete)

    def test_play_episode_checks_the_clock_every_step(self):
        c = Clock()
        d = TimedDuel(c, 1.0, length=1000)
        steps, reason = match.play_episode(d, 0, deadline=10.0, clock=c)
        self.assertEqual((steps, reason), (10, "time_capped"))


if __name__ == "__main__":
    unittest.main()
