"""Regression tests from the tournament-readiness pass (no game needed)."""
import json
import os
import shutil
import tempfile
import time
import textwrap
import unittest
from unittest import mock

from types import SimpleNamespace

import numpy as np

from ssbu_gym import sandbox, submission
from ssbu_gym.env import gym_action, gym_env

OK, WHY = sandbox.available()
GOOD = {"format": "ssbu-submission-v1", "name": "t", "version": "1", "entry": "policy:Policy"}
HEAD = "import numpy as np\nZ = {'buttons': [0] * 12, 'stick': (0, 0), 'cstick': (0, 0)}\n"


def make_sub(code: str) -> str:
    d = tempfile.mkdtemp()
    json.dump(GOOD, open(os.path.join(d, "submission.json"), "w"))
    open(os.path.join(d, "policy.py"), "w").write(HEAD + textwrap.dedent(code))
    return d


class ActionDecodeTest(unittest.TestCase):
    def test_nan_or_inf_buttons_are_refused_not_pressed(self):
        # a NaN used to cast to int8 garbage that read as "pressed" (including PLUS = pause)
        for bad in (np.full(12, np.nan), np.full(12, np.inf)):
            with self.assertRaises(ValueError):
                gym_action.decode_action({"buttons": bad, "stick": (0, 0), "cstick": (0, 0)})

    def test_large_button_values_do_not_wrap(self):
        can = gym_action.decode_action({"buttons": [256.0] + [0] * 11, "stick": (0, 0), "cstick": (0, 0)})
        self.assertEqual(int(can["buttons"][0]), 1)

    def test_fractions_below_one_stay_released(self):
        can = gym_action.decode_action({"buttons": [0.9] * 12, "stick": (0, 0), "cstick": (0, 0)})
        self.assertEqual(int(can["buttons"].sum()), 0)


class EnvCloseTest(unittest.TestCase):
    def test_close_releases_the_lockstep_reset_client(self):
        # regression: every episode leaked one control-block fd (+1 fd per Duel in a soak run)
        env = gym_env.SSBUGymEnv(shm_path="/nonexistent/none.bin", frame_skip=2,
                                 input_adapter=gym_env.NoopInputAdapter())
        closed = []
        env._lock_reset = SimpleNamespace(close=lambda: closed.append(1))
        env.close()
        self.assertEqual(closed, [1])
        self.assertIsNone(env._lock_reset)
        env.close()                                         # idempotent
        self.assertEqual(closed, [1])


class SaveRestoreTest(unittest.TestCase):
    def test_a_known_good_save_is_restored_before_each_launch(self):
        from ssbu_gym import launch
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        backup, target = os.path.join(d, "good.bin"), os.path.join(d, "live.bin")
        open(backup, "wb").write(b"good")
        open(target, "wb").write(b"drifted")
        env = {"SSBU_SAVE_BACKUP": backup, "SSBU_SAVE_TARGET": target}
        with mock.patch.dict(os.environ, env), mock.patch.object(launch, "find_recomp", return_value="/x"):
            g = launch.Game(launch.SOLO_MATCH, log_dir=d)
            g._restore_save()
        self.assertEqual(open(target, "rb").read(), b"good")
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(launch, "find_recomp", return_value="/x"):
            os.environ.pop("SSBU_SAVE_BACKUP", None)
            open(target, "wb").write(b"drifted")
            launch.Game(launch.SOLO_MATCH, log_dir=d)._restore_save()      # no backup set: untouched
        self.assertEqual(open(target, "rb").read(), b"drifted")

    def test_another_save_folder_is_never_overwritten_with_the_default_backup(self):
        from ssbu_gym import launch
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        backup, own = os.path.join(d, "good.bin"), os.path.join(d, "ud", "save", "save_data", "system_data.bin")
        os.makedirs(os.path.dirname(own))
        open(backup, "wb").write(b"good")
        open(own, "wb").write(b"unlocked")
        with mock.patch.dict(os.environ, {"SSBU_SAVE_BACKUP": backup}), \
                mock.patch.object(launch, "find_recomp", return_value="/x"):
            os.environ.pop("SSBU_SAVE_TARGET", None)
            launch.Game(launch.SOLO_MATCH, log_dir=d, userdata=os.path.join(d, "ud"))._restore_save()
        self.assertEqual(open(own, "rb").read(), b"unlocked")


class WornOutGameTest(unittest.TestCase):
    """The game's own stock count runs down over the games of one launch; a new env / Duel restarts it in time."""

    def game(self, stock):
        from ssbu_gym import launch
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.object(launch, "find_recomp", return_value="/x"):
            g = launch.Game(launch.DUEL_MATCH, log_dir=d, log=lambda m: None)
        g.reader = mock.Mock()
        g.reader.read_latest.return_value = mock.Mock(fighters=({"stock": stock[0]}, {"stock": stock[1]}))
        return g

    def test_when_it_is_worn_out(self):
        for stock, worn in (((255, 255), False), ((99, 255), False), ((5, 99), False), ((4, 99), True),
                            ((99, 0), True), ((-1, -1), False)):
            self.assertEqual(self.game(stock).worn_out(3), worn, stock)

    def test_only_a_used_launch_is_restarted_before_the_next_env(self):
        g = self.game((4, 255))
        with mock.patch.object(g, "restart") as restart:
            g._before_new_env(3)                    # the first env of a launch
            restart.assert_not_called()
            g._before_new_env(3)
            restart.assert_called_once()


class ContainerGameTest(unittest.TestCase):
    """A game in a container, seen from the host, is not ours: not read, not stopped."""

    def test_the_launcher_does_not_see_it(self):
        from ssbu_gym import launch
        found = mock.Mock(stdout="11\n22\n")
        with mock.patch.object(launch.subprocess, "run", return_value=found), \
                mock.patch.object(launch, "nested_pid", lambda pid: pid == 22):
            self.assertEqual(launch.game_pids(), [11])

    def test_the_reader_does_not_attach_to_it(self):
        from ssbu_gym.memory import memapi
        comm = mock.mock_open(read_data="ssbu_native\n")
        with mock.patch.object(memapi.os, "listdir", return_value=["self", "11", "22"]), \
                mock.patch("builtins.open", comm), mock.patch.object(memapi, "nested_pid", lambda pid: pid == 11):
            self.assertEqual(memapi.find_game_pid(), 22)

    def test_a_process_of_our_own_namespace_is_not_nested(self):
        from ssbu_gym.memory import memapi
        self.assertFalse(memapi.nested_pid(os.getpid()))
        self.assertFalse(memapi.nested_pid(2 ** 30))          # no such process


class ResetSeedTest(unittest.TestCase):
    def test_reset_seed_reaches_the_games_rng(self):
        # Duel.reset(seed=k) used to leave the lockstep seed at the value given to
        # enable_lockstep, so every episode ran on the same RNG stream
        env = gym_env.SSBUGymEnv(shm_path="/nonexistent/none.bin", frame_skip=2,
                                 input_adapter=gym_env.NoopInputAdapter())
        env._lockstep = True
        env._lock_seed = 0
        seen = []
        with mock.patch.object(env, "_reset_lockstep", lambda t0, placed=None: seen.append(env._lock_seed) or ({}, {})):
            env.reset(seed=7)
            env.reset(seed=None)           # no seed given: keep the last one
            env.reset(seed=9)
        self.assertEqual(seen, [7, 7, 9])


@unittest.skipUnless(OK, f"sandbox unavailable: {WHY}")
class ValidateIsSandboxedTest(unittest.TestCase):
    def test_validate_does_not_run_submission_code_in_this_process(self):
        marker = os.path.join(tempfile.mkdtemp(), "pwned")
        self.addCleanup(shutil.rmtree, os.path.dirname(marker), True)
        d = make_sub(f"open({marker!r}, 'w').write('x')\n"
                     "class Policy:\n    def reset(self): pass\n    def act(self, s): return Z\n")
        self.addCleanup(shutil.rmtree, d, True)
        rep = submission.validate(d, decisions=3)             # default: sandboxed
        self.assertFalse(os.path.exists(marker), "import-time code wrote a file from validate()")
        self.assertFalse(rep.ok)                              # its write is refused, so it fails to load

    def test_validate_refuses_when_the_sandbox_is_required_but_missing(self):
        d = make_sub("class Policy:\n    def reset(self): pass\n    def act(self, s): return Z\n")
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch("ssbu_gym.sandbox.available", return_value=(False, "no landlock")):
            rep = submission.validate(d, decisions=3, sandbox=True)
            self.assertFalse(rep.ok)
            self.assertIn("cannot sandbox", rep.errors[0])
            auto = submission.validate(d, decisions=3)        # auto: falls back, with a warning
            self.assertTrue(auto.ok)
            self.assertTrue(any("not in the sandbox" in w for w in auto.warnings))

    def test_a_hanging_or_dead_policy_fails_validation_quickly(self):
        for body in ("while True: pass", "import os; os._exit(3)"):
            d = make_sub(f"class Policy:\n    def reset(self): pass\n    def act(self, s):\n        {body}\n")
            self.addCleanup(shutil.rmtree, d, True)
            with self.subTest(body=body):
                rep = submission.validate(d, decisions=3, budget_s=0.1)
                self.assertFalse(rep.ok)


@unittest.skipUnless(OK, f"sandbox unavailable: {WHY}")
class SandboxLimitsTest(unittest.TestCase):
    def policy(self, body, **kw):
        d = make_sub("class Policy:\n    def reset(self): pass\n    def act(self, s):\n"
                     + textwrap.indent(textwrap.dedent(body), "        "))
        self.addCleanup(shutil.rmtree, d, True)
        p = sandbox.SandboxedPolicy(d, **kw)
        self.addCleanup(p.close)
        return p

    STATE = {"obs": np.zeros(112, np.float32), "self": {}, "opponent": {}}

    def test_a_policy_cannot_start_a_process(self):
        p = self.policy("""
            import os
            out = []
            for _ in range(2):
                try:
                    pid = os.fork()
                    if pid == 0:
                        os._exit(0)
                    out.append("forked")
                except OSError as e:
                    out.append("blocked")
            return dict(Z, buttons=[1 if x == "forked" else 0 for x in out] + [0] * 10)
        """)
        self.assertEqual(sum(p.act(self.STATE)["buttons"]), 0, "fork() succeeded in the sandbox")

    def test_threads_still_work(self):       # numpy/BLAS need them
        p = self.policy("""
            import threading
            r = []
            t = threading.Thread(target=lambda: r.append(1)); t.start(); t.join()
            return dict(Z, buttons=[1] + [0] * 11) if r else Z
        """)
        self.assertEqual(p.act(self.STATE)["buttons"][0], 1)

    def test_an_oversized_reply_is_cut_off(self):
        p = self.policy("return dict(Z, junk='x' * 50_000_000)")
        with self.assertRaises(sandbox.SandboxError) as cm:
            p.act(self.STATE)
        self.assertIn("larger than", str(cm.exception))
        self.assertIsNotNone(p.proc.wait(5) if p.proc.poll() is None else p.proc.poll())

    def test_a_partial_reply_without_a_newline_cannot_block_the_host(self):
        p = self.policy("""
            import os, time
            for fd in range(3, 20):
                try:
                    os.write(fd, b'{"ok": tru')
                except OSError:
                    pass
            time.sleep(1000)
        """, call_timeout=2)
        t = time.monotonic()
        with self.assertRaises(sandbox.SandboxError):
            p.act(self.STATE)
        self.assertLess(time.monotonic() - t, 6, "the host blocked on a line that never ended")
        p.reset()                                        # and the next episode gets a fresh process
        self.assertEqual(p.restarts, 1)

    def test_a_malformed_reply_is_an_error_not_a_crash_of_the_host(self):
        p = self.policy("""
            import os
            for fd in range(3, 20):
                try:
                    os.write(fd, b'not json at all\\n')
                except OSError:
                    pass
            return Z
        """, call_timeout=3)
        with self.assertRaises(sandbox.SandboxError) as cm:
            p.act(self.STATE)
        self.assertIn("malformed", str(cm.exception))

    def test_the_sample_submission_still_runs_in_the_sandbox(self):
        sample = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "example_submissions", "bot_dk_bc")
        rep = submission.validate(sample, decisions=30, sandbox=True)
        self.assertTrue(rep.ok, rep.errors)


# -- the match runner: policy faults vs infrastructure failures ---------------------------------
from types import SimpleNamespace

from ssbu_gym import duel as duel_mod, match


class FakeDuel:
    """Stands in for a Duel: 3 steps, then truncation.  ``script`` may raise at a step."""
    def __init__(self, players, script=None, scores=None):
        self.players, self.script = players, script or {}
        self.steps = 0
        self.scores = scores or [duel_mod.Score(dealt=10.0, taken=4.0), duel_mod.Score(dealt=4.0, taken=10.0)]
        self.late_decisions = [0, 0]
        self.closed = False

    def reset(self, seed=None):
        self.seed = seed
        fn = self.script.get("reset")
        if fn:
            fn()
        return None, {}

    def step(self):
        self.steps += 1
        fn = self.script.get(self.steps)
        if fn:
            fn()
        return SimpleNamespace(terminated=False, truncated=self.steps >= 3, end_reason="max_steps")

    def close(self):
        self.closed = True


class _P:
    def reset(self): pass
    def act(self, s): return {"buttons": [0] * 12, "stick": (0, 0), "cstick": (0, 0)}


class MatchFailureTest(unittest.TestCase):
    def play(self, make, **kw):
        return match.play_match(_P(), _P(), make, episodes=kw.pop("episodes", 2), seed=5, **kw)

    def test_clean_episodes_are_scored_as_before(self):
        res = self.play(lambda pl: FakeDuel(pl))
        self.assertTrue(res.complete)
        self.assertEqual([e.end_reason for e in res.episodes], ["max_steps"] * 2)
        self.assertEqual(res.summary()["faults"], {"a": 0, "b": 0})
        # sides alternate; each score is from A's own side
        self.assertEqual([e.a["score"] for e in res.episodes], [6.0, -6.0])

    def test_a_policy_fault_costs_the_faulting_side_one_stock_and_does_not_credit_the_other(self):
        def make(pl):
            def boom():
                raise duel_mod.PolicyFault(0, "act() failed: ValueError: boom")   # player 1 faults
            return FakeDuel(pl, {2: boom})
        res = self.play(make, episodes=2)
        e0, e1 = res.episodes                      # episode 0: A is player 1 -> A faulted; episode 1: B did
        self.assertEqual((e0.fault, e1.fault), ("a", "b"))
        self.assertEqual(e0.end_reason, "policy_error")
        self.assertEqual(e0.a["score"], 6.0 - match.FAULT_PENALTY)
        self.assertEqual(e0.b["score"], -6.0)      # not credited: as it stood
        self.assertIn("boom", e0.error)
        self.assertEqual(res.summary()["faults"], {"a": 1, "b": 1})
        self.assertTrue(res.complete)

    def test_an_infrastructure_error_replays_the_episode_after_the_hook_ran(self):
        calls, hooks = [], []

        def make(pl):
            calls.append(1)
            def die():
                raise TimeoutError("game stalled")
            return FakeDuel(pl, {1: die} if len(calls) == 1 else {})
        res = self.play(make, episodes=1, on_infra_error=hooks.append)
        e = res.episodes[0]
        self.assertEqual((len(hooks), e.infra_retries, e.void, e.fault), (1, 1, False, None))
        self.assertEqual(e.end_reason, "max_steps")
        self.assertEqual(e.seed, 5)

    def test_an_episode_that_keeps_failing_is_void_and_the_match_incomplete(self):
        hooks = []

        def make(pl):
            raise RuntimeError("could not start a fight after 4 attempts")
        res = self.play(make, episodes=2, infra_retries=1, on_infra_error=hooks.append)
        self.assertEqual(len(hooks), 4)
        self.assertTrue(all(e.void and e.end_reason == "infra_error" for e in res.episodes))
        self.assertFalse(res.complete)
        self.assertEqual(res.summary()["void_episodes"], 2)
        self.assertEqual((res.a_score, res.b_score), (0.0, 0.0))

    def test_the_match_stops_after_consecutive_void_episodes(self):
        def make(pl):
            raise RuntimeError("no game")
        res = self.play(make, episodes=10, infra_retries=0, max_void=3)
        self.assertEqual(len(res.episodes), 3)
        self.assertFalse(res.complete)

    def test_keep_going_false_reraises(self):
        with self.assertRaises(duel_mod.PolicyFault):
            self.play(lambda pl: FakeDuel(pl, {1: lambda: (_ for _ in ()).throw(duel_mod.PolicyFault(0, "x"))}),
                      keep_going=False)


class PolicyFaultInDuelTest(unittest.TestCase):
    """``Duel.step`` turns a broken policy into a PolicyFault carrying the side."""
    def make(self, policy1, late_limit=None, clock=None):
        from ssbu_gym.env import gym_env as ge
        d = duel_mod.Duel.__new__(duel_mod.Duel)
        snap = SimpleNamespace(fighters=(ge.make_fighter(), ge.make_fighter()), game_frame=0, stage_id=3,
                               blast=(1, 2, 3, 4))
        d.players = (_P(), policy1)
        d.env = SimpleNamespace(frame_skip=2, max_steps=10, step=lambda a: (None, 0, False, False, {}),
                                last_snapshot=snap)
        d.pads = SimpleNamespace(neutral=lambda *a, **k: None, set=lambda *a, **k: None, write=lambda: None)
        d.clock = clock or (lambda: 0.0)
        d.decision_timeout = 0.25
        d.late_decisions, d.late_limit = [0, 0], late_limit
        d._neutral = gym_action.neutral_action()
        d._builder = None
        d._snap, d._objs, d._fext, d.characters, d.stage = snap, [], {}, (None, None), {}
        d.steps_taken, d.object_errors = 0, 0
        d._act_seconds, d.status_path = (0.0, 0.0), None
        d.keeper = duel_mod.ScoreKeeper()
        d.objects = None
        d._tracker = None
        d._states = lambda: ({}, {})
        d._refresh_objects = lambda: None
        return d

    def test_exception_and_bad_actions_name_the_side(self):
        class Raises(_P):
            def act(self, s): raise ValueError("boom")

        class Nan(_P):
            def act(self, s): return {"buttons": [float("nan")] * 12, "stick": (0, 0), "cstick": (0, 0)}

        class Shape(_P):
            def act(self, s): return {"buttons": [1] * 5, "stick": (0, 0), "cstick": (0, 0)}
        for cls, text in ((Raises, "act() failed: ValueError: boom"), (Nan, "invalid action"),
                          (Shape, "invalid action")):
            with self.subTest(cls=cls.__name__):
                d = self.make(cls())
                d._states = lambda: ({}, {})
                with self.assertRaises(duel_mod.PolicyFault) as cm:
                    d.step()
                self.assertEqual(cm.exception.side, 1)
                self.assertIn(text, str(cm.exception))

    def test_too_many_late_decisions_is_a_fault(self):
        t = iter(x * 1.0 for x in range(100))          # every act() "takes" 1 s
        d = self.make(_P(), late_limit=2, clock=lambda: next(t))
        d.players = (duel_mod.CPU(7), _P())
        d.step()
        d.step()
        with self.assertRaises(duel_mod.PolicyFault) as cm:
            d.step()
        self.assertIn("too slow", str(cm.exception))
        self.assertEqual(d.late_decisions[1], 3)

    def test_plus_never_reaches_a_pad(self):
        act = {"buttons": [0] * 8 + [1, 1, 0, 0], "stick": (0, 0), "cstick": (0, 0)}
        self.assertEqual(duel_mod.canonical_to_pad(act)["buttons"], ["MINUS"])


@unittest.skipUnless(OK, f"sandbox unavailable: {WHY}")
class SandboxRestartAndNoiseTest(unittest.TestCase):
    def test_a_dead_policy_process_is_replaced_on_the_next_reset(self):
        d = make_sub("class Policy:\n    def reset(self): pass\n"
                     "    def act(self, s):\n        import os; os._exit(3)\n")
        self.addCleanup(shutil.rmtree, d, True)
        p = sandbox.SandboxedPolicy(d)
        self.addCleanup(p.close)
        p.reset()
        with self.assertRaises(sandbox.SandboxError):
            p.act({"obs": np.zeros(112, np.float32)})
        p.reset()                                        # the next episode starts with a new process
        self.assertEqual(p.restarts, 1)
        self.assertIsNone(p.proc.poll())

    def test_a_policy_that_prints_a_lot_is_not_wedged(self):
        d = make_sub("import sys\nclass Policy:\n    def reset(self): pass\n    def act(self, s):\n"
                     "        print('x' * 20000)\n        print('y' * 20000, file=sys.stderr)\n        return Z\n")
        self.addCleanup(shutil.rmtree, d, True)
        p = sandbox.SandboxedPolicy(d, call_timeout=5)
        self.addCleanup(p.close)
        p.reset()
        for _ in range(50):                              # 2 MB of noise: far over a 64 KB pipe
            p.act({"obs": np.zeros(112, np.float32)})


class ZipLimitsTest(unittest.TestCase):
    def test_a_zip_bomb_is_refused_before_unpacking(self):
        import zipfile
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        z = os.path.join(d, "bomb.zip")
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
            f.writestr("submission.json", json.dumps(GOOD))
            f.writestr("junk.bin", b"\0" * (submission.MAX_SIZE_MB * 1024 * 1024 + 10))   # compresses to ~200 KB
        self.assertLess(os.path.getsize(z), 5_000_000)
        out = os.path.join(d, "out")
        os.makedirs(out)
        with self.assertRaises(submission.SubmissionError):
            submission.extract(z, out)
        self.assertEqual(os.listdir(out), [])
        self.assertFalse(submission.validate(z, decisions=2).ok)


class ArenaSettingsTest(unittest.TestCase):
    def test_manifest_and_arena_agree_on_the_episode_length(self):
        from ssbu_gym import arena, manifest
        self.assertEqual(manifest.SETTINGS["episode_decisions"], arena.EPISODE_STEPS)


class WrongMatchTest(unittest.TestCase):
    """The launch is refused when the fight that started is not the requested kind (seen live 2026-12-01)."""

    LINE = ("debug match: fight 0 on (the game's ready-go) at presented frame 1698: p1 kind 1 (donkey), p2 kind 1 "
            "(donkey) type %d cpu power %d | stage id 0x3 (match block + 0x420)\n")

    def test_player_two_must_be_what_was_asked_for(self):
        from ssbu_gym import launch
        self.assertEqual(launch.wrong_match(launch.SOLO_MATCH, self.LINE % (1, 60)), "")
        self.assertEqual(launch.wrong_match(launch.DUEL_MATCH, self.LINE % (0, 0)), "")
        self.assertIn("type 0", launch.wrong_match(launch.SOLO_MATCH, self.LINE % (0, 60)))
        self.assertIn("type 1", launch.wrong_match(launch.DUEL_MATCH, self.LINE % (1, 60)))
        self.assertIn("power 60", launch.wrong_match(launch.solo_match(9), self.LINE % (1, 60)))
        self.assertEqual(launch.wrong_match(launch.SOLO_MATCH, "no such line\n"), "")
        panel = "debug match: player 0: screen choice c100350f1928c39b type %d level 4294967295 -> record x\n"
        self.assertEqual(launch.wrong_match(launch.DUEL_MATCH, panel % 0 + self.LINE % (0, 0)), "")
        self.assertIn("player 1", launch.wrong_match(launch.DUEL_MATCH, panel % 1 + self.LINE % (0, 0)))


if __name__ == "__main__":
    unittest.main()
