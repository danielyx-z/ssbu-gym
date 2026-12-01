"""The tournament rules (3 stocks, 5 minutes): game end, who wins a game and a match, results (no game needed).

The Duel runs on a fake env whose snapshots follow a script (who dies when, the damage), so the termination,
the stock count, the decision and the match totals are the real code's.
"""
import json
import unittest
from types import SimpleNamespace

import numpy as np

from ssbu_gym import arena, duel, launch, manifest, match, rules, state_schema, submission
from ssbu_gym.env import gym_env as ge
from ssbu_gym.memory.status_kinds import KO_KINDS
from ssbu_gym.utils import match_config

KO = min(KO_KINDS)


class ScriptEnv:
    """Stands in for SSBUGymEnv under a Duel.  ``deaths[side]`` = decisions (counted from the reset, after the
    settle) on which that fighter enters a KO status; ``damage(side, t)`` its percent at decision t;
    ``fight_off_at`` = the decision on which the game ends the fight itself."""

    normalize_obs, damage_mode, frame_skip = False, "raw", 2

    def __init__(self, deaths=None, damage=None, max_steps=rules.GAME_STEPS, fight_off_at=None):
        self.deaths = {0: set(), 1: set()}
        for k, v in (deaths or {}).items():
            self.deaths[k] = set(v)
        self.damage = damage or (lambda side, t: 0.0)
        self.max_steps, self.fight_off_at = max_steps, fight_off_at
        self._step_count, self.resets = 0, 0
        self.last_snapshot = self._snap(0)

    def _snap(self, t):
        fs = []
        for side in (0, 1):
            ko = t in self.deaths[side]
            fs.append(ge.make_fighter(entry_id=side, kind=1, x=(-36.0 if side == 0 else 36.0), y=0.0, on_ground=1,
                                      action_state=KO if ko else 0, damage=0.0 if ko else self.damage(side, t)))
        return SimpleNamespace(fighters=tuple(fs), game_frame=2 * t, stage_id=3, blast=(-240.0, 240.0, 180.0, -140.0))

    def reset(self, seed=None, options=None):
        self.resets += 1
        self._step_count = 0
        self.last_snapshot = self._snap(0)
        return None, {}

    def step(self, action):
        self._step_count += 1
        t = self._step_count
        self.last_snapshot = self._snap(t)
        trunc = self.max_steps is not None and t >= self.max_steps
        term = self.fight_off_at is not None and t >= self.fight_off_at
        reason = "fight_off" if term else ("max_steps" if trunc else None)
        return None, 0.0, term, trunc and not term, {"end_reason": reason}

    def close(self):
        pass


PADS = SimpleNamespace(neutral=lambda *a, **k: None, set=lambda *a, **k: None, write=lambda: None)


class Idle:
    def __init__(self):
        self.states = []

    def reset(self):
        pass

    def act(self, state):
        self.states.append(state)
        return {"buttons": [0] * 12, "stick": (0, 0), "cstick": (0, 0)}


def make(env, players=None):
    return duel.Duel(env, players or (Idle(), Idle()), pads=PADS, decision_timeout=None)


def play(d):
    d.reset(seed=0)
    while True:
        r = d.step()
        if r.terminated or r.truncated:
            return r


class RulesTest(unittest.TestCase):
    def test_the_numbers(self):
        self.assertEqual((rules.STOCKS, rules.MATCH_MINUTES, rules.DECISIONS_PER_SECOND), (3, 5, 30))
        self.assertEqual(rules.GAME_STEPS, 5 * 60 * 30)
        self.assertEqual(rules.GAME_FRAMES, 18000)
        self.assertEqual(rules.steps_for(rules.MATCH_MINUTES), rules.GAME_STEPS)
        self.assertEqual(arena.EPISODE_STEPS, rules.GAME_STEPS)

    def test_match_strings_carry_the_game_rule_and_parse(self):
        # The tournament rule (3 stocks, 5 minutes) is enforced in Python; the game's own rule stays wide so
        # the game never ends the fight itself (which would refuse the in-fight reset between games).
        for m in (launch.SOLO_MATCH, launch.DUEL_MATCH, launch.solo_match(3, "donkey", "mario"), launch.duel_match()):
            self.assertIn(f"stock={rules.GAME_RULE_STOCK},time={rules.GAME_RULE_MINUTES}", m)
            self.assertNotIn(f"stock={rules.STOCKS},time=", m)
            cfg = match_config.MatchSpec.from_string(m)
            self.assertEqual((cfg.stock, cfg.time, cfg.stage), (rules.GAME_RULE_STOCK, rules.GAME_RULE_MINUTES, "end"))

    def test_manifest_pins_the_rules(self):
        s = manifest.SETTINGS
        self.assertEqual((s["stocks"], s["minutes"], s["episode_decisions"]), (3, 5, 9000))
        self.assertEqual((s["solo_match"], s["duel_match"]), (launch.SOLO_MATCH, launch.DUEL_MATCH))
        self.assertEqual(s["score"], rules.SCORE_FORMULA)

    def test_decide(self):
        d = lambda deaths, pct: {"deaths": deaths, "percent": pct}          # noqa: E731
        self.assertEqual(rules.decide(d(0, 120.0), d(1, 0.0)), ("a", rules.BY_STOCKS))
        self.assertEqual(rules.decide(d(2, 0.0), d(1, 99.0)), ("b", rules.BY_STOCKS))
        self.assertEqual(rules.decide(d(3, 0.0), d(2, 150.0)), ("b", rules.BY_STOCKS))
        self.assertEqual(rules.decide(d(1, 40.0), d(1, 41.0)), ("a", rules.BY_DAMAGE))
        self.assertEqual(rules.decide(d(1, 40.04), d(1, 40.0)), (None, rules.BY_DRAW))   # to 0.1 %
        self.assertEqual(rules.decide(d(0, 0.0), d(0, 0.0)), (None, rules.BY_DRAW))
        self.assertEqual(rules.decide(d(3, 0.0), d(3, 10.0)), (None, rules.BY_DRAW))     # double KO on last stocks
        # stocks_left wins over deaths when present
        self.assertEqual(rules.decide({"stocks_left": 1, "deaths": 0}, {"stocks_left": 2}), ("b", rules.BY_STOCKS))
        self.assertEqual([rules.points(w, "a") for w in ("a", "b", None)], [1.0, 0.0, 0.5])


class DuelGameEndTest(unittest.TestCase):
    def test_the_third_death_ends_the_game(self):
        env = ScriptEnv(deaths={1: [10, 50, 90]})
        p0 = Idle()
        d = make(env, (p0, Idle()))
        r = play(d)
        self.assertEqual((r.terminated, r.truncated, r.end_reason), (True, False, rules.END_STOCKS))
        self.assertEqual(d.steps_taken, 90)
        self.assertEqual([s.stocks_left for s in d.scores], [3, 0])
        self.assertEqual((d.scores[0].kos, d.scores[1].deaths), (3, 3))
        self.assertEqual(d.outcome(), (0, rules.BY_STOCKS))
        self.assertEqual(r.info["stocks_left"], [3, 0])
        # what the policy saw: 3 each at the start, the opponent's count going down after each death
        seen = [(s["self"]["stocks_left"], s["opponent"]["stocks_left"]) for s in p0.states]
        self.assertEqual(seen[0], (3, 3))
        self.assertEqual(seen[10], (3, 2))                        # the state after decision 10
        self.assertEqual(seen[89], (3, 1))
        self.assertEqual(p0.states[0]["time_left"], rules.GAME_STEPS)
        self.assertEqual(p0.states[89]["time_left"], rules.GAME_STEPS - 89)

    def test_a_ko_status_held_for_several_decisions_is_one_death(self):
        env = ScriptEnv(deaths={0: [5, 6, 7, 8, 30, 31, 60]})
        d = make(env)
        r = play(d)
        self.assertEqual((r.end_reason, d.steps_taken, d.scores[0].deaths), (rules.END_STOCKS, 60, 3))

    def test_two_deaths_do_not_end_the_game(self):
        env = ScriptEnv(deaths={0: [5, 30]}, max_steps=100)
        d = make(env)
        r = play(d)
        self.assertEqual((r.end_reason, d.steps_taken), (rules.END_TIME, 100))
        self.assertEqual(d.outcome(), (1, rules.BY_STOCKS))

    def test_the_clock_ends_the_game_and_lower_damage_wins_on_equal_stocks(self):
        env = ScriptEnv(damage=lambda side, t: (30.0 if side == 0 else 55.0), max_steps=50)
        d = make(env)
        r = play(d)
        self.assertEqual((r.terminated, r.truncated, r.end_reason, d.steps_taken), (False, True, rules.END_TIME, 50))
        self.assertEqual(d.outcome(), (0, rules.BY_DAMAGE))
        self.assertEqual([s.percent for s in d.scores], [30.0, 55.0])

    def test_more_stocks_beats_lower_damage_at_the_clock(self):
        env = ScriptEnv(deaths={0: [10]}, damage=lambda side, t: (5.0 if side == 0 else 140.0), max_steps=40)
        d = make(env)
        play(d)
        self.assertEqual(d.outcome(), (1, rules.BY_STOCKS))

    def test_equal_stocks_and_damage_is_a_draw(self):
        d = make(ScriptEnv(max_steps=20))
        play(d)
        self.assertEqual(d.outcome(), (None, rules.BY_DRAW))

    def test_both_last_stocks_on_the_same_decision_is_a_draw(self):
        d = make(ScriptEnv(deaths={0: [10, 20, 30], 1: [15, 25, 30]}))
        r = play(d)
        self.assertEqual((r.end_reason, d.steps_taken), (rules.END_STOCKS, 30))
        self.assertEqual(d.outcome(), (None, rules.BY_DRAW))

    def test_a_match_replays_a_fight_the_game_ended_itself(self):
        envs = [ScriptEnv(fight_off_at=40, max_steps=100), ScriptEnv(max_steps=100)]
        restarts = []
        res = match.play_match(Idle(), duel.CPU(7), lambda players: make(envs.pop(0), players), episodes=1,
                               on_infra_error=restarts.append)
        self.assertEqual([type(e) for e in restarts], [match.GameEndedFight])
        e = res.episodes[0]
        self.assertEqual((e.end_reason, e.infra_retries, e.void, res.complete), (rules.END_TIME, 1, False, True))
        res = match.play_match(Idle(), duel.CPU(7), lambda players: make(ScriptEnv(fight_off_at=5), players),
                               episodes=1)                       # keeps happening: void, never scored
        self.assertEqual((res.episodes[0].void, res.episodes[0].result, res.winner, res.complete),
                         (True, None, None, False))

    def test_the_game_ending_the_fight_itself_is_decided_like_the_clock(self):
        env = ScriptEnv(deaths={1: [12]}, fight_off_at=40)
        d = make(env)
        r = play(d)
        self.assertEqual((r.terminated, r.end_reason, d.steps_taken), (True, rules.END_GAME, 40))
        self.assertEqual(d.outcome(), (0, rules.BY_STOCKS))

    def test_reset_gives_both_fighters_three_stocks_and_a_full_clock(self):
        env = ScriptEnv(deaths={1: [10, 50, 90]})
        p0 = Idle()
        d = make(env, (p0, Idle()))
        play(d)
        states, _ = d.reset(seed=1)
        self.assertEqual([s.stocks_left for s in d.scores], [3, 3])
        self.assertEqual((states[0]["self"]["stocks_left"], states[0]["opponent"]["stocks_left"]), (3, 3))
        self.assertEqual((states[0]["step"], states[0]["time_left"]), (0, rules.GAME_STEPS))
        self.assertEqual(states[0]["score"]["stocks_left"], 3)

    def test_against_the_cpu(self):
        env = ScriptEnv(deaths={1: [3, 6, 9]})
        d = make(env, (Idle(), duel.CPU(7)))
        play(d)
        self.assertEqual(d.outcome(), (0, rules.BY_STOCKS))

    def test_the_duel_env_does_not_use_the_games_stock_field(self):
        kw = duel.duel_env_kwargs()
        self.assertEqual((kw["stock_termination"], kw["require_positive_stock"]), (False, False))

    def test_live_states_pass_the_schema(self):
        p0 = Idle()
        d = make(ScriptEnv(deaths={1: [3]}, max_steps=5), (p0, Idle()))
        play(d)
        for s in p0.states:
            state_schema.check_state(s)


class MatchResultTest(unittest.TestCase):
    """play_match with real Duels on scripted envs: a "Weak" policy dies three times early in every game."""

    class Weak(Idle):
        pass

    def make_duel(self, players, fault_at=None):
        weak = [i for i in (0, 1) if isinstance(players[i], self.Weak)]
        deaths = {weak[0]: [10, 20, 30]} if weak else {}
        return make(ScriptEnv(deaths=deaths, max_steps=200), players)

    def test_games_points_and_winner_with_alternating_sides(self):
        a, b = Idle(), self.Weak()
        res = match.play_match(a, b, self.make_duel, episodes=4, seed=7)
        self.assertEqual([e.a_side for e in res.episodes], [0, 1, 0, 1])
        self.assertEqual([e.seed for e in res.episodes], [7, 7, 8, 8])          # every seed on both sides
        self.assertEqual([e.result for e in res.episodes], ["a"] * 4)
        self.assertEqual([e.decided_by for e in res.episodes], [rules.BY_STOCKS] * 4)
        self.assertEqual([e.end_reason for e in res.episodes], [rules.END_STOCKS] * 4)
        self.assertEqual([e.steps for e in res.episodes], [30] * 4)
        s = res.summary()
        self.assertEqual(s["games"], {"a": 4, "b": 0, "draws": 0})
        self.assertEqual((s["a"]["points"], s["b"]["points"]), (4.0, 0.0))
        self.assertEqual((s["winner"], s["decided_by"]), ("a", "games"))
        self.assertEqual((s["a"]["games_won"], s["a"]["kos"], s["b"]["deaths"]), (4, 12, 12))
        self.assertEqual(res.episodes[0].a["stocks_left"], 3)
        self.assertEqual(res.episodes[0].b["stocks_left"], 0)

    def test_draws_go_to_the_tiebreak(self):
        res = match.play_match(Idle(), Idle(), self.make_duel, episodes=2)
        s = res.summary()
        self.assertEqual((s["games"], s["winner"], s["decided_by"]), ({"a": 0, "b": 0, "draws": 2}, None, None))
        self.assertEqual(s["a"]["points"], 1.0)

    def test_a_fault_forfeits_the_game_and_costs_tiebreak(self):
        class Crash(Idle):
            def act(self, state):
                if state["step"] == 5:
                    raise ValueError("boom")
                return super().act(state)
        a, b = Crash(), self.Weak()                               # B would lose on stocks, but A crashes first
        res = match.play_match(a, b, self.make_duel, episodes=2)
        for e in res.episodes:
            self.assertEqual((e.fault, e.result, e.decided_by, e.end_reason), ("a", "b", rules.BY_FAULT, "policy_error"))
            self.assertEqual(e.a["fault_penalty"], rules.FAULT_PENALTY)
        s = res.summary()
        self.assertEqual((s["games"]["b"], s["winner"], s["faults"]["a"]), (2, "b", 2))

    def test_the_tiebreak_score_is_the_old_formula(self):
        sc = duel.Score(dealt=40.0, taken=10.0, kos=1, deaths=2)
        self.assertEqual(sc.value, 40 - 10 + 500 * (1 - 2))
        self.assertEqual(sc.as_dict()["stocks_left"], 1)


class ResultFileTest(unittest.TestCase):
    def test_v2_and_old_v1_results_are_read(self):
        self.assertEqual(arena.RESULT_FORMAT, "ssbu-arena-result-v2")
        v1 = {"format": "ssbu-arena-result-v1", "summary": {"winner": "a", "a": {"score": 10.0}, "b": {"score": -10.0}},
              "episodes": [{"void": False, "a": {"score": 10.0}, "b": {"score": -10.0}},
                           {"void": True, "a": {"score": 0.0}, "b": {"score": 0.0}}]}
        out = arena.read_result(json.loads(json.dumps(v1)))
        self.assertEqual((out["format"], out["rules"]), (arena.RESULT_FORMAT, "v1-development"))
        self.assertEqual(out["episodes"][0]["result"], "a")
        self.assertEqual(out["summary"]["games"], {"a": 1, "b": 0, "draws": 0})
        with self.assertRaises(ValueError):
            arena.read_result({"format": "something else"})

    def test_lines_name_the_game_winner_and_the_match_winner(self):
        res = match.play_match(Idle(), MatchResultTest.Weak(), MatchResultTest().make_duel, episodes=2)
        line = arena.game_line(res.episodes[0])
        self.assertIn("A wins (stocks)", line)
        self.assertIn("stocks A 3 B 0", line)
        self.assertIn("winner: A (on games)", arena.match_line(res.summary()))
        json.dumps({"episodes": [e.__dict__ for e in res.episodes], "summary": res.summary()})   # serialisable

    def test_synthetic_states_have_the_new_keys_and_pass_the_schema(self):
        states = submission.synthetic_states(200)
        for s in states:
            state_schema.check_state(s)
            self.assertEqual(s["max_steps"], rules.GAME_STEPS)
            self.assertEqual(s["time_left"], rules.GAME_STEPS - s["step"])
        self.assertEqual({s["self"]["stocks_left"] for s in states}, {1, 2, 3})


class GymEnvStockRuleTest(unittest.TestCase):
    """SSBUGymEnv(stocks=3), as ``launch.Game.make_env`` builds it: deaths counted, the 3rd ends the episode."""

    def snapshot(self, seq, states):
        fs = [ge.make_fighter(entry_id=i, kind=1, action_state=st, x=-36.0 + 72 * i) for i, st in enumerate(states)]
        fs += [ge.make_fighter(entry_id=0, kind=0) for _ in range(ge.MAX_FIGHTERS - 2)]
        fs = [dict(f, raw_flags=1 if i < 2 else 0) for i, f in enumerate(fs)]
        return ge.RawSnapshot(version=7, seq=seq, ts_ns=0, fps=60.0, reader_pid=1, fight_on=1, match_state=1,
                              n_fighters=2, stage_id=3, game_frame=seq, flags=0, blast=(-240.0, 240.0, 180.0, -140.0),
                              fighters=tuple(fs), raw=np.zeros((ge.MAX_FIGHTERS, 32)))

    def test_third_death_terminates(self):
        env = ge.SSBUGymEnv(shm_path="/nonexistent/none.bin", frame_skip=2, stocks=3, stock_termination=False,
                            require_positive_stock=False, input_adapter=ge.NoopInputAdapter(), max_steps=100)
        self.addCleanup(env.close)
        script = [0, KO, 0, KO, KO, 0, 0, KO]                      # opponent: three separate deaths
        snaps = [self.snapshot(i + 1, (0, st)) for i, st in enumerate(script)]
        env._last_snapshot = self.snapshot(0, (0, 0))

        class Reader:                                          # each step's wait returns the next scripted frame
            def __init__(self):
                self.it, self.cur = iter(snaps), env._last_snapshot

            def read_latest(self, timeout=None):
                return self.cur

            def wait_frames(self, n, timeout=None, start=None):
                self.cur = next(self.it)
                return self.cur

            def close(self):
                pass
        env.reader = Reader()
        outs = [env.step(ge.gym_action.neutral_action()) for _ in range(len(script))]
        ends = [(o[2], o[4]["end_reason"]) for o in outs]
        self.assertEqual(ends[-1], (True, "stocks"))
        self.assertTrue(all(not t for t, _ in ends[:-1]))
        self.assertEqual(outs[-1][4]["stocks_left"], [3, 0])
        self.assertEqual(outs[2][4]["deaths"], [0, 1])

    def test_off_by_default(self):
        env = ge.SSBUGymEnv(shm_path="/nonexistent/none.bin", input_adapter=ge.NoopInputAdapter())
        self.addCleanup(env.close)
        self.assertIsNone(env.stocks)


class KoPercentTest(unittest.TestCase):
    """A KO'd fighter still carries the lost stock's damage until it respawns; it must not decide a timeout."""

    def test_a_ko_at_the_clock_counts_as_zero_percent(self):
        def snap(ko0, d0, ko1, d1):
            return SimpleNamespace(fighters=tuple(
                ge.make_fighter(entry_id=i, kind=1, action_state=KO if ko else 0, damage=d)
                for i, (ko, d) in enumerate(((ko0, d0), (ko1, d1)))))
        k = duel.ScoreKeeper()
        k.reset(snap(False, 0.0, False, 0.0))
        k.update(snap(False, 120.0, False, 30.0))
        k.update(snap(True, 120.0, False, 30.0))        # side 0 dies, its damage field still reads 120
        k.update(snap(False, 0.0, False, 30.0))
        k.update(snap(False, 0.0, True, 30.0))          # side 1 dies on the last decision
        self.assertEqual([s.stocks_left for s in k.scores], [2, 2])
        self.assertEqual([s.percent for s in k.scores], [0.0, 0.0])
        self.assertEqual([s.taken for s in k.scores], [120.0, 30.0])
        k.reset(snap(True, 80.0, False, 0.0))            # a game that starts on a KO'd fighter
        self.assertEqual((k.scores[0].percent, k.scores[0].deaths), (0.0, 0))


if __name__ == "__main__":
    unittest.main()
