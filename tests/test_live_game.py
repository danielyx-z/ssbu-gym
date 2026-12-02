"""Checks that run on the real game.  ``SSBU_LIVE=1 pytest tests/test_live_game.py``

They start the game themselves (needs ssbu-recomp built from a dump and the RL
runtime patches; see docs/ENVIRONMENT.md) and take a few minutes.  Nothing else
may be using the game.
"""
import os
import time
import unittest

import numpy as np

from ssbu_gym import duel, launch, match, rules, state_schema, submission

LIVE = os.environ.get("SSBU_LIVE") == "1"
SAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "example_submissions", "bot_dk_bc")


class Scripted:
    """Holds one stick direction and optionally one button."""

    def __init__(self, stick=(0.0, 0.0), button=None):
        self.stick, self.button = stick, button

    def reset(self):
        pass

    def act(self, state):
        b = np.zeros(12, np.float32)
        if self.button:
            b[["A", "B", "X", "Y"].index(self.button)] = 1
        return {"buttons": b, "stick": self.stick, "cstick": (0.0, 0.0)}


def run(d: duel.Duel, steps: int) -> list:
    return [d.step() for _ in range(steps)]


@unittest.skipUnless(LIVE, "set SSBU_LIVE=1 to run on the real game")
class SoloLiveTest(unittest.TestCase):
    """Player 1 is ours (pads block), player 2 is the level-7 CPU."""

    @classmethod
    def setUpClass(cls):
        cls.game = launch.Game(launch.SOLO_MATCH, speed=4)
        cls.game.start(attempts=3)

    @classmethod
    def tearDownClass(cls):
        cls.game.stop()

    def duel(self, policy, steps=300):
        d = self.game.make_duel((policy, duel.CPU(7)), max_steps=steps)
        self.addCleanup(d.env.close)
        return d

    def test_a_decision_is_exactly_two_frames(self):
        d = self.duel(Scripted())
        d.reset(seed=1)
        for r in run(d, 20):
            self.assertEqual(r.info["frames_advanced"], 2)

    def test_our_pad_moves_our_fighter(self):
        d = self.duel(Scripted(stick=(1.0, 0.0)))
        d.reset(seed=1)
        x0 = d.env.last_snapshot.fighters[0]["x"]
        run(d, 30)
        self.assertGreater(abs(d.env.last_snapshot.fighters[0]["x"] - x0), 5.0)

    def test_idle_policy_does_not_move(self):
        d = self.duel(Scripted())
        d.reset(seed=1)
        x0 = d.env.last_snapshot.fighters[0]["x"]
        dmg0 = d.env.last_snapshot.fighters[0]["damage"]
        run(d, 15)
        me = d.env.last_snapshot.fighters[0]
        if me["damage"] == dmg0:                 # the level-7 CPU may hit an idle fighter within half a second: only then it moves
            self.assertLess(abs(me["x"] - x0), 1.0)

    def test_the_cpu_plays_by_itself(self):
        d = self.duel(Scripted())
        d.reset(seed=1)
        x0 = d.env.last_snapshot.fighters[1]["x"]
        run(d, 120)
        self.assertGreater(abs(d.env.last_snapshot.fighters[1]["x"] - x0), 3.0)

    def test_reset_returns_our_fighter_to_the_spawn(self):
        # Our policy stands still while the CPU attacks it.  (A reset right after
        # our fighter died hands back a respawned one at x=0; that is a known
        # limitation, see docs/ENVIRONMENT.md.)  The CPU keeps its own state
        # across rematches, so only our side is checked.
        d = self.duel(Scripted())
        d.reset(seed=1)
        for _ in range(3):
            run(d, 100)
            d.reset(seed=1)
            me = d.env.last_snapshot.fighters[0]
            self.assertAlmostEqual(abs(me["x"]), 36.0, delta=8.0)
            self.assertEqual(me["damage"], 0.0)
            self.assertEqual(me["action_state"], 0)

    def test_reset_after_our_fighter_died_is_still_clean(self):
        d = self.duel(Scripted(stick=(1.0, 0.0)))
        d.reset(seed=1)
        run(d, 60)                                   # runs off the stage and dies
        died = [f["action_state"] for f in d.env.last_snapshot.fighters[:1]]
        for _ in range(2):
            d.reset(seed=1)
            me = d.env.last_snapshot.fighters[0]
            self.assertAlmostEqual(abs(me["x"]), 36.0, delta=8.0, msg=me)   # the CPU may already have moved
            self.assertEqual(me["damage"], 0.0)
            self.assertEqual(me["action_state"], 0)

    def test_make_duel_checks_the_players_against_the_match(self):
        with self.assertRaises(ValueError):
            self.game.make_duel((Scripted(), Scripted()))
        with self.assertRaises(ValueError):
            self.game.make_duel((duel.CPU(7), Scripted()))

    def test_match_runner_against_the_cpu(self):
        def make(players):
            return self.game.make_duel(players, max_steps=100)
        res = match.play_match(Scripted(button="A"), duel.CPU(7), make, episodes=2)
        self.assertEqual([e.error for e in res.episodes], [None, None])
        self.assertEqual([e.a_side for e in res.episodes], [0, 0])
        self.assertEqual([e.steps for e in res.episodes], [100, 100])
        self.assertEqual([e.end_reason for e in res.episodes], [rules.END_TIME] * 2)   # the clock (100 here)
        self.assertTrue(all(e.result in ("a", "b", "draw") for e in res.episodes))
        res = match.play_match(duel.CPU(7), Scripted(), make, episodes=1)
        self.assertEqual(res.episodes[0].a_side, 1)          # the CPU is player 2
        self.assertTrue(np.isfinite(res.summary()["a"]["score"]))

    def test_the_sample_submission_plays_the_real_game(self):
        policy = submission.load_policy(SAMPLE)
        d = self.game.make_duel((policy, duel.CPU(7)), max_steps=200)
        self.addCleanup(d.env.close)
        d.reset(seed=3)
        rs = run(d, 150)
        mean_ms = 1000 * np.mean([r.act_seconds[0] for r in rs])
        self.assertLess(mean_ms, 20.0)
        self.assertEqual(d.late_decisions, [0, 0])
        acted = sum(bool(np.any(r.actions[0]["buttons"]) or np.any(r.actions[0]["stick"]))
                    for r in rs)
        self.assertGreater(acted, 30)                     # it plays, it does not stand still
        snap = d.env.last_snapshot
        self.assertTrue(snap.fight_on)

    def test_our_fighter_starts_every_episode_in_the_same_state(self):
        # The CPU is not reproducible episode to episode (it keeps its own state across rematches,
        # see docs/ENVIRONMENT.md), but our own fighter must start identically whatever the seed.
        firsts = []
        for seed in (3, 3, 4, 5):
            d = self.duel(Scripted(), 20)
            d.reset(seed=seed)
            f = d._snap.fighters[0]
            firsts.append((round(float(f["x"]), 2), round(float(f["y"]), 2), int(f["action_state"]),
                           int(f["on_ground"])))
            d.close()
        self.assertEqual(len(set(firsts)), 1, firsts)

    def test_make_env_is_a_gymnasium_env(self):
        env = self.game.make_env(max_steps=40)
        self.addCleanup(env.close)
        obs, info = env.reset(seed=1)
        self.assertEqual((obs.shape, obs.dtype), ((112,), np.float32))
        self.assertTrue(env.observation_space.contains(obs))
        for i in range(40):
            obs, r, term, trunc, info = env.step(env.action_space.sample())
            self.assertTrue(env.observation_space.contains(obs))
            self.assertIsInstance(r, float)
            self.assertEqual(info["frames_advanced"], 2)
        self.assertTrue(trunc and info["end_reason"] == "max_steps")

    def test_make_env_ends_on_the_third_stock_and_the_next_reset_gives_them_back(self):
        env = self.game.make_env()
        self.addCleanup(env.close)
        for seed in (1, 2):
            env.reset(seed=seed)
            self.assertEqual([f["damage"] for f in env.last_snapshot.fighters[:2]], [0.0, 0.0])
            side, stocks = None, []
            for _ in range(3000):                     # walk off, away from the CPU, and fast-fall
                me, other = env.last_snapshot.fighters[:2]
                side = side or (-1.0 if other["x"] > me["x"] else 1.0)
                stick = (side, 0.0) if me["on_ground"] else (0.4 * side, -1.0)
                _, _, term, trunc, info = env.step({"buttons": np.zeros(12, np.int8), "stick": np.array(stick),
                                                    "cstick": np.zeros(2)})
                if not stocks or stocks[-1] != info["stocks_left"][0]:
                    stocks.append(info["stocks_left"][0])
                if term or trunc:
                    break
            self.assertEqual((term, trunc, info["end_reason"]), (True, False, rules.END_STOCKS), stocks)
            self.assertEqual(stocks, [3, 2, 1, 0])

    def test_a_match_of_real_games_ends_on_stocks_and_ranks_them(self):
        class Leave(Scripted):
            def reset(self):
                self.side = None

            def act(self, state):
                me = state["self"]
                self.side = self.side or (-1.0 if state["opponent"]["x"] > me["x"] else 1.0)
                stick = (self.side, 0.0) if me["on_ground"] else (0.4 * self.side, -1.0)
                return {"buttons": np.zeros(12), "stick": stick, "cstick": (0.0, 0.0)}
        res = match.play_match(Leave(), duel.CPU(7), lambda players: self.game.make_duel(players), episodes=2)
        self.assertEqual([(e.end_reason, e.a["stocks_left"], e.result, e.decided_by, e.error) for e in res.episodes],
                         [(rules.END_STOCKS, 0, "b", rules.BY_STOCKS, None)] * 2)
        self.assertEqual((res.winner, res.decided_by, res.points("b")), ("b", "games", 2.0))

    def test_a_policy_fault_ends_that_episode_and_the_game_carries_on(self):
        class Bomb(Scripted):
            def act(self, state):
                if state["step"] >= 5:
                    raise RuntimeError("bomb")
                return super().act(state)

        def make(players):
            return self.game.make_duel(players, max_steps=40)
        res = match.play_match(Bomb(stick=(1.0, 0.0)), duel.CPU(7), make, episodes=2, seed=1)
        self.assertEqual([e.fault for e in res.episodes], ["a", "a"])
        self.assertTrue(all("bomb" in e.error and e.end_reason == "policy_error" and e.steps == 5
                            for e in res.episodes))
        self.assertTrue(res.complete)
        ok = match.play_match(Scripted(), duel.CPU(7), make, episodes=1, seed=1)     # the game still plays
        self.assertEqual((ok.episodes[0].error, ok.episodes[0].steps), (None, 40))

    def test_a_late_decision_is_neutral(self):
        d = self.duel(Scripted(stick=(1.0, 0.0)))
        d.decision_timeout = 0.0                      # every decision is late
        d.reset(seed=1)
        x0 = d.env.last_snapshot.fighters[0]["x"]
        run(d, 10)
        self.assertEqual(d.late_decisions[0], 10)
        # the stick never reached the game (the CPU may still push the fighter around, so
        # position is not a reliable check against it)
        self.assertAlmostEqual(d.env.last_snapshot.fighters[0]["stick_x"], 0.0, places=2)


@unittest.skipUnless(LIVE, "set SSBU_LIVE=1 to run on the real game")
class TwoPlayerLiveTest(unittest.TestCase):
    """Two human fighters, each on its own pad."""

    @classmethod
    def setUpClass(cls):
        cls.game = launch.Game(launch.DUEL_MATCH, speed=4)
        cls.game.start(attempts=3)

    @classmethod
    def tearDownClass(cls):
        cls.game.stop()

    def moved(self, d, who):
        """Reset, drive only pad ``who`` to the right for 6 decisions; return the
        absolute x displacement of each fighter."""
        d.reset(seed=1)
        pol = [Scripted(), Scripted()]
        pol[who] = Scripted(stick=(1.0, 0.0))
        d.players = tuple(pol)
        before = [f["x"] for f in d.env.last_snapshot.fighters[:2]]
        run(d, 6)
        after = [f["x"] for f in d.env.last_snapshot.fighters[:2]]
        return [abs(a - b) for a, b in zip(after, before)]

    def test_each_pad_moves_only_its_own_fighter(self):
        d = self.game.make_duel((Scripted(), Scripted()), max_steps=400)
        self.addCleanup(d.env.close)
        m0 = self.moved(d, 0)
        m1 = self.moved(d, 1)
        self.assertGreater(m0[0], 3.0, "pad 0 did not move player 1's fighter")
        self.assertLess(m0[1], 1.0, "pad 0 moved player 2's fighter")
        self.assertGreater(m1[1], 3.0, "pad 1 did not move player 2's fighter")
        self.assertLess(m1[0], 1.0, "pad 1 moved player 1's fighter")

    def test_two_policies_play_a_match_and_scores_are_zero_sum(self):
        def make(players):
            return self.game.make_duel(players, max_steps=200)
        res = match.play_match(Scripted(stick=(1.0, 0.0), button="A"),
                               Scripted(stick=(-1.0, 0.0), button="A"),
                               make, episodes=2, seed=3)
        self.assertEqual([e.error for e in res.episodes], [None, None])
        self.assertEqual([e.a_side for e in res.episodes], [0, 1])
        for e in res.episodes:
            self.assertAlmostEqual(e.a["score"] + e.b["score"], 0.0, places=3)
            self.assertEqual(e.steps, 200)

    def test_the_sample_submission_plays_another_policy(self):
        a = submission.load_policy(SAMPLE)
        b = submission.load_policy(SAMPLE)
        d = self.game.make_duel((a, b), max_steps=150)
        self.addCleanup(d.env.close)
        d.reset(seed=4)
        rs = run(d, 150)
        self.assertEqual(d.late_decisions, [0, 0])
        for who in (0, 1):                       # both sides actually act
            acted = sum(bool(np.any(r.actions[who]["buttons"]) or np.any(r.actions[who]["stick"]))
                        for r in rs)
            self.assertGreater(acted, 30, f"player {who + 1} stood still")


@unittest.skipUnless(LIVE, "set SSBU_LIVE=1 to run on the real game")
class ProjectileLiveTest(unittest.TestCase):
    """Mario's fireball on the real game: object list, owner, motion (needs the 100% save)."""

    @classmethod
    def setUpClass(cls):
        ud = os.path.expanduser("~/.local/share/ssbu-recomp/userdata_full")
        if not os.path.isdir(ud):
            raise unittest.SkipTest("needs the unlocked save in ~/.local/share/ssbu-recomp/userdata_full")
        match = launch.DUEL_MATCH.replace("donkey", "mario")
        cls.game = launch.Game(match, speed=4, userdata=ud)
        cls.game.start(attempts=3)

    @classmethod
    def tearDownClass(cls):
        cls.game.stop()

    def fireball_run(self, caster):
        class Fire:
            t = 0
            def reset(s): s.t = 0
            def act(s, st):
                s.t += 1
                b = np.zeros(12, np.float32)
                b[1] = 1 if s.t == 3 else 0
                return {"buttons": b, "stick": (0.0, 0.0), "cstick": (0.0, 0.0)}
        pol = [Scripted(), Scripted()]
        pol[caster] = Fire()
        d = self.game.make_duel(tuple(pol), max_steps=900)
        self.addCleanup(d.env.close)
        d.reset(seed=1)
        for _ in range(300):                          # past the entry
            d.step()
        pol[caster].t = 0
        seen = []
        for _ in range(40):
            d.step()
            for p in d._states()[caster]["projectiles"]:
                seen.append((caster, p, d._snap.fighters[caster]))
        return d, seen

    def test_a_fireball_is_listed_with_its_owner_and_moves(self):
        for caster in (0, 1):
            d, seen = self.fireball_run(caster)
            balls = [(c, p, f) for c, p, f in seen if p["name"] == "mario_fireball"]
            self.assertGreater(len(balls), 5, f"no fireball seen for player {caster + 1}")
            for c, p, f in balls:
                self.assertEqual(p["owner"], "self")
                self.assertEqual(p["pool"], 1)
            speeds = [abs(p["vx"]) for c, p, f in balls if p["age"] >= 4]
            self.assertTrue(speeds and max(speeds) > 0.5 and max(speeds) < 4.0, speeds)
            # it travels away from the caster's side, towards the other fighter
            f0 = balls[0][2]
            x_first = balls[0][1]["x"]
            self.assertLess(abs(x_first - f0["x"]), 20.0)
            other_side = np.sign(d._snap.fighters[1 - caster]["x"] - f0["x"])
            moving = [np.sign(p["vx"]) for c, p, f in balls if abs(p["vx"]) > 0.5]
            self.assertTrue(all(m == other_side for m in moving), (other_side, moving))
            # from the other player's view the same ball belongs to the opponent
            st = d._states()[1 - caster]
            self.assertTrue(all(p["owner"] == "opponent" for p in st["projectiles"]
                                if p["name"] == "mario_fireball"))

    def test_the_fireball_hitbox_has_the_games_damage_and_size(self):
        d, seen = self.fireball_run(0)
        boxes = [h for c, p, f in seen if p["name"] == "mario_fireball" for h in p["hitboxes"]]
        self.assertTrue(boxes, "no live hitbox on the fireball")
        seen = {(h["damage"], round(h["size"], 2), h["angle"], h["kbg"], h["bkb"]) for h in boxes}
        # the fireball weakens as it travels: three hitbox versions, the first at full strength
        self.assertIn((5.0, 2.4, 361, 20, 35), seen)
        self.assertLessEqual(seen, {(5.0, 2.4, 361, 20, 35), (5.0, 2.2, 361, 15, 28),
                                    (4.0, 2.0, 361, 10, 22)})
        self.assertGreater(len(seen), 1, "the hitbox never changed as the fireball travelled")

    def test_real_states_match_the_documented_schema(self):
        d = self.game.make_duel((Scripted(), Scripted()), max_steps=100)
        self.addCleanup(d.env.close)
        d.reset(seed=1)
        for _ in range(5):
            d.step()
        for st in d._states():
            state_schema.check_state(st)
        a, b = d._states()
        self.assertEqual((a["self"]["character"], a["opponent"]["character"]), ("mario", "mario"))
        self.assertEqual(a["stage"]["name"], "end")
        self.assertEqual((a["step"], a["max_steps"]), (5, 100))
        self.assertEqual(a["score"]["deaths"], 0)
        self.assertEqual(a["self"]["x"], b["opponent"]["x"])

    def test_without_a_projectile_the_list_is_empty(self):
        d = self.game.make_duel((Scripted(), Scripted()), max_steps=100)
        self.addCleanup(d.env.close)
        d.reset(seed=1)
        for _ in range(10):
            d.step()
        self.assertEqual([p for p in d._states()[0]["projectiles"] if p["pool"] == 1], [])


@unittest.skipUnless(LIVE, "set SSBU_LIVE=1 to run on the real game")
class PikachuProjectileTest(unittest.TestCase):
    """A second character (Pikachu's thunder jolt: two hitboxes, 6.0 / size 3.0 and 5.0 / size 1.8, weaker later)."""

    def test_thunder_jolt_hitboxes(self):
        ud = os.path.expanduser("~/.local/share/ssbu-recomp/userdata_full")
        if not os.path.isdir(ud):
            self.skipTest("needs the unlocked save")

        class Fire:
            t = 0
            def reset(s): s.t = 0
            def act(s, st):
                s.t += 1
                b = np.zeros(12, np.float32)
                b[1] = 1 if s.t == 3 else 0
                return {"buttons": b, "stick": (0.0, 0.0), "cstick": (0.0, 0.0)}
        with launch.Game(launch.duel_match("pikachu", "donkey"), speed=4, userdata=ud) as game:
            pol = (Fire(), Scripted())
            d = game.make_duel(pol, max_steps=900)
            d.reset(seed=1)
            for _ in range(300):
                d.step()
            pol[0].t = 0
            boxes = set()
            for _ in range(60):
                d.step()
                for p in d._states()[0]["projectiles"]:
                    if p["kind"] == 77:
                        boxes.update((h["damage"], round(h["size"], 2)) for h in p["hitboxes"])
            self.assertIn((6.0, 3.0), boxes)          # full strength, two hitboxes
            self.assertIn((5.0, 1.8), boxes)
            self.assertLessEqual(boxes, {(6.0, 3.0), (5.0, 1.8), (5.0, 3.0), (4.0, 1.8)})


@unittest.skipUnless(LIVE, "set SSBU_LIVE=1 to run on the real game")
class RangedCpuLiveTest(unittest.TestCase):
    """The sample policy against a CPU that shoots (Samus, then Link): the CPU's projectiles show
    up as the opponent's, with live hitboxes, and the match runs without errors."""

    def play(self, char, steps=1500):
        """Play until the CPU has had a live-hitbox projectile out for a while (or ``steps``): a CPU
        sometimes only charges or walks for the first ~15 s, so a fixed short window is flaky."""
        ud = os.path.expanduser("~/.local/share/ssbu-recomp/userdata_full")
        if not os.path.isdir(ud):
            self.skipTest("needs the unlocked save")
        pol = submission.load_policy(SAMPLE)
        seen = []
        with launch.Game(launch.solo_match(7, "donkey", char), speed=4, userdata=ud) as game:
            d = game.make_duel((pol, duel.CPU(7)), max_steps=steps + 10)
            d.reset(seed=3)
            hit_steps = 0
            for _ in range(steps):
                d.step()
                st = d._states()[0]
                state_schema.check_state(st)
                seen += st["projectiles"]
                if any(p["owner"] == "opponent" and p["hitboxes"] for p in st["projectiles"]):
                    hit_steps += 1
                if hit_steps >= 30:
                    break
            self.assertEqual(d.object_errors, 0)
            self.assertEqual(st["opponent"]["character"], char)
        return seen

    def check(self, seen, kinds):
        self.assertTrue(seen, "the CPU never made a projectile")
        mine = [p for p in seen if p["owner"] == "self"]
        self.assertEqual(mine, [], "the policy cannot make projectiles as Donkey Kong")
        boxes = [p for p in seen if p["owner"] == "opponent" and p["hitboxes"]]
        summary = sorted({(p["kind"], p["owner"], bool(p["hitboxes"])) for p in seen})
        self.assertTrue(boxes, f"no live hitbox on any of the CPU's projectiles; seen (kind, owner, hitbox): {summary}")
        for p in boxes:
            for h in p["hitboxes"]:
                self.assertTrue(0 < h["damage"] <= 60 and 0 < h["size"] <= 20, h)
        self.assertTrue({p["kind"] for p in seen} & kinds, {p["kind"] for p in seen})

    def test_samus(self):
        self.check(self.play("samus"), {37, 42, 43, 45})

    def test_link(self):
        self.check(self.play("link"), {29, 30, 31, 120})


class _Moves:
    """Runs through B, side-B, down-B, up-B, jab, tilts, smashes and grab, 40 decisions each."""
    ACTS = [((0, 0), (0, 0), 1), ((1, 0), (0, 0), 1), ((0, -1), (0, 0), 1), ((0, 1), (0, 0), 1),
            ((0, 0), (0, 0), 0), ((0.6, 0), (0, 0), 0), ((0, 1), (0, 0), 0), ((0, -1), (0, 0), 0),
            ((0, 0), (1, 0), None), ((0, 0), (0, 1), None), ((0, 0), (0, 0), 4)]

    def __init__(self, offset):
        self.offset = offset

    def reset(self):
        self.t = 0

    def act(self, state):
        t = self.t + self.offset
        self.t += 1
        i, phase = divmod(t, 40)
        stick, cstick, button = self.ACTS[i % len(self.ACTS)]
        b = np.zeros(12, np.float32)
        me = state["self"]
        if abs(me["x"]) > 70 or me["y"] < -15:
            return {"buttons": b, "stick": [-float(np.sign(me["x"])), 0.0], "cstick": [0, 0]}
        if phase in (1, 2):
            if button is not None:
                b[button] = 1
            return {"buttons": b, "stick": list(stick), "cstick": list(cstick)}
        return {"buttons": b, "stick": [0.0, 0.0], "cstick": [0.0, 0.0]}


@unittest.skipUnless(LIVE, "set SSBU_LIVE=1 to run on the real game")
class EverythingLiveTest(unittest.TestCase):
    """Mario and Link run through their moves; the state shows every attack, projectile and item, with
    the game's names, owners, hitbox positions, hitlag and animation."""

    def test_mario_vs_link(self):
        from ssbu_gym import kinds
        seen = {"proj": {}, "fhb": [[], []], "status": [set(), set()], "motion": [set(), set()], "hitlag": 0}
        with launch.Game(launch.duel_match("mario", "link"), speed=4) as game:
            d = game.make_duel((_Moves(0), _Moves(20)), max_steps=40 * len(_Moves.ACTS) + 20)
            d.reset(seed=1)
            for _ in range(40 * len(_Moves.ACTS)):
                d.step()
                a, b = d._states()
                for st in (a, b):
                    state_schema.check_state(st)
                for k, st in enumerate((a, b)):
                    me = st["self"]
                    seen["status"][k].add((me["action_state"], me["status_name"], me["status_group"]))
                    seen["motion"][k].add(me["motion"])
                    seen["hitlag"] = max(seen["hitlag"], me["hitlag"])
                    seen["fhb"][k] += [(h["x"] - me["x"], h["y"] - me["y"], h["damage"]) for h in me["hitboxes"]]
                for p in a["projectiles"]:
                    seen["proj"].setdefault(p["name"], set()).add((p["category"], p["owner"], p["owner_source"],
                                                                   bool(p["hitboxes"])))
            self.assertEqual(d.object_errors, 0)
            self.assertEqual((a["self"]["character"], a["opponent"]["character"]), ("mario", "link"))
        # both fighters' own attacks are there, placed around them, with sane numbers
        for k in (0, 1):
            self.assertTrue(seen["fhb"][k], f"no hitbox of player {k + 1}'s own attacks")
            for dx, dy, dmg in seen["fhb"][k]:
                self.assertTrue(abs(dx) < 45 and -20 < dy < 45 and 0 < dmg < 40, (k, dx, dy, dmg))
        self.assertGreater(seen["hitlag"], 0)                              # somebody got hit
        # the game's names, the same ids for both characters
        self.assertIn((39, "attack", "attack"), seen["status"][0])         # Mario's jab
        self.assertIn("attack_11", seen["motion"][0])
        self.assertIn((478, "special_hi", "special_hi"), seen["status"][1])  # Link's up-B
        for k, ch in ((0, "mario"), (1, "link")):
            for st, name, group in seen["status"][k]:
                self.assertFalse(name.startswith("status_"), (ch, st))
                self.assertIn(group, kinds.STATUS_GROUPS)
        # projectiles and items: named, owned by the right player (seen from Mario's side)
        self.assertIn(("weapon", "self", "game", True), seen["proj"].get("mario_fireball", set()))
        self.assertTrue(any(o == "opponent" for _c, o, _s, _h in seen["proj"].get("link_bowarrow", set())))
        self.assertIn(("item", "opponent", "character", True), seen["proj"].get("linkbomb", set()))
        for name, uses in seen["proj"].items():
            self.assertFalse(name.startswith(("weapon_", "item_")), name)
            expect = "self" if name.startswith("mario") else "opponent"
            self.assertEqual({o for _c, o, _s, _h in uses}, {expect}, name)


if __name__ == "__main__":
    unittest.main()
