"""Submission loader / validator and the bundled sample (numpy only)."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

import numpy as np

from ssbu_gym import duel, match, submission
from ssbu_gym.env import gym_env as ge

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(ROOT, "examples", "dk_ppo_v21")

GOOD = {"format": "ssbu-submission-v1", "name": "t", "version": "1",
        "entry": "policy:Policy"}
POLICY = '''
import numpy as np
class Policy:
    def reset(self): pass
    def act(self, state):
        return {"buttons": np.zeros(12), "stick": (0.0, 0.0), "cstick": (0.0, 0.0)}
'''

BASE = POLICY.split("    def act")[0]


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def make(self, manifest=GOOD, code=POLICY):
        if manifest is not None:
            json.dump(manifest, open(os.path.join(self.dir, "submission.json"), "w"))
        if code is not None:
            open(os.path.join(self.dir, "policy.py"), "w").write(code)
        return self.dir


class ValidateTest(Tmp):
    def test_minimal_policy_passes(self):
        rep = submission.validate(self.make(), decisions=20)
        self.assertTrue(rep.ok, rep.errors)

    def test_manifest_problems(self):
        for manifest, text in [
            (None, "missing submission.json"),
            ({**GOOD, "format": "x"}, "format must be"),
            ({k: v for k, v in GOOD.items() if k != "entry"}, "missing 'entry'"),
            ({**GOOD, "entry": "policy"}, "entry must look like"),
            ({**GOOD, "name": 3}, "'name' must be str"),
        ]:
            with self.subTest(text=text):
                shutil.rmtree(self.dir)
                os.makedirs(self.dir)
                rep = submission.validate(self.make(manifest), decisions=5)
                self.assertFalse(rep.ok)
                self.assertIn(text, " ".join(rep.errors))

    def test_missing_module_or_class(self):
        self.make(code=None)
        self.assertIn("not found", " ".join(submission.validate(self.dir).errors))
        self.make(code="class Other: pass\n")
        self.assertIn("no 'Policy'", " ".join(submission.validate(self.dir).errors))

    def test_policy_that_cannot_be_built_or_has_no_act(self):
        rep = submission.validate(self.make(code="class Policy:\n"
                                                 "    def __init__(self): raise OSError('weights.bin')\n"))
        self.assertIn("could not build", rep.errors[0])
        rep = submission.validate(self.make(code="class Policy:\n    def reset(self): pass\n"))
        self.assertFalse(rep.ok)

    def test_bad_actions(self):
        for body, text in [
            ("return np.zeros(3)", "cannot decode"),
            ("return {'buttons': np.zeros(12), 'stick': (float('nan'), 0), 'cstick': (0, 0)}", "finite"),
            ("return {'buttons': np.full(12, np.nan), 'stick': (0, 0), 'cstick': (0, 0)}", "NaN"),
            ("raise ValueError('boom')", "boom"),
        ]:
            with self.subTest(body=body):
                code = BASE + f"    def act(self, state):\n        {body}\n"
                rep = submission.validate(self.make(code=code), decisions=5)
                self.assertFalse(rep.ok)
                self.assertIn(text, " ".join(rep.errors))

    def test_slow_policy_fails_and_slow_mean_warns(self):
        code = BASE + (
            "    def act(self, state):\n        import time; time.sleep(0.05)\n"
            "        return {'buttons': np.zeros(12), 'stick': (0, 0), 'cstick': (0, 0)}\n")
        d = self.make(code=code)
        self.assertFalse(submission.validate(d, decisions=3, budget_s=0.02).ok)
        rep = submission.validate(d, decisions=3, budget_s=0.15)
        self.assertTrue(rep.ok)
        self.assertTrue(rep.warnings)

    def test_unseeded_randomness_is_a_warning_not_an_error(self):
        code = BASE + (
            "    def act(self, state):\n"
            "        b = np.zeros(12); b[np.random.randint(12)] = 1\n"
            "        return {'buttons': b, 'stick': (0, 0), 'cstick': (0, 0)}\n")
        rep = submission.validate(self.make(code=code), decisions=30)
        self.assertTrue(rep.ok)
        self.assertTrue(any("reset()" in w for w in rep.warnings))

    def test_state_is_not_shared_between_calls(self):
        code = BASE + (
            "    def act(self, state):\n        state['self']['damage'] = 1e9\n"
            "        return {'buttons': np.zeros(12), 'stick': (0, 0), 'cstick': (0, 0)}\n")
        self.assertTrue(submission.validate(self.make(code=code), decisions=5).ok)


class ZipTest(Tmp):
    def test_zip_with_a_top_level_folder_and_without(self):
        self.make()
        for prefix in ("", "sub/"):
            z = os.path.join(self.dir, f"s{len(prefix)}.zip")
            with zipfile.ZipFile(z, "w") as zf:
                zf.write(os.path.join(self.dir, "submission.json"), prefix + "submission.json")
                zf.write(os.path.join(self.dir, "policy.py"), prefix + "policy.py")
            self.assertTrue(submission.validate(z, decisions=5).ok, prefix)

    def test_path_traversal_is_refused(self):
        z = os.path.join(self.dir, "evil.zip")
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("../escape.txt", "x")
        rep = submission.validate(z)
        self.assertFalse(rep.ok)
        self.assertIn("unsafe path", rep.errors[0])
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.dir), "escape.txt")))

    def test_not_a_zip(self):
        p = os.path.join(self.dir, "f.txt")
        open(p, "w").write("hi")
        self.assertFalse(submission.validate(p).ok)


class SampleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, SAMPLE)
        import policy as sample                  # noqa: PLC0415
        cls.sample = sample
        sys.path.remove(SAMPLE)

    def test_sample_validates(self):
        rep = submission.validate(SAMPLE, decisions=60)
        self.assertTrue(rep.ok, rep.errors)
        self.assertEqual(rep.warnings, [])

    def test_numpy_network_matches_the_torch_model(self):
        net = self.sample.Network(os.path.join(SAMPLE, "weights.npz"))
        g = np.load(os.path.join(SAMPLE, "golden.npz"))
        for i in range(len(g["windows"])):
            np.testing.assert_allclose(net.logits(g["windows"][i], g["prev"][i]),
                                       g["logits"][i], atol=1e-4)

    def test_reset_makes_it_reproducible(self):
        p = submission.load_policy(SAMPLE)
        states = submission.synthetic_states(40)
        runs = []
        for _ in range(2):
            p.reset()
            runs.append([tuple(p.act(s)["buttons"]) + tuple(p.act(s)["stick"])
                         for s in states])
        self.assertEqual(runs[0], runs[1])

    def test_up_special_memory(self):
        p = submission.load_policy(SAMPLE)
        s = submission.synthetic_states(1)[0]
        for status, grounded, expect in [(478, 0, True), (14, 0, True),
                                         (117, 0, False), (478, 0, True),
                                         (0, 1, False)]:
            s["self"].update(action_state=status, on_ground=grounded)
            p.act(s)
            self.assertEqual(p.upb_used, expect, (status, grounded))

    def test_sample_plays_both_sides_of_a_mock_match(self):
        fixes = []

        def make(players):
            fix = ge.ShmFixture()
            fixes.append(fix)
            fix.set_fighters([ge.make_fighter(x=-30), ge.make_fighter(x=30)])
            fix.start_publisher(hz=500)
            env = ge.SSBUGymEnv(shm_path=fix.path, reset_fn=lambda: None,
                                max_steps=6, frame_timeout=2.0, reset_timeout=3.0,
                                spawn_stable_frames=1, **duel.duel_env_kwargs())
            from tests.test_duel import FakePads
            return duel.Duel(env, players, pads=FakePads())
        try:
            a = submission.load_policy(SAMPLE)
            b = submission.load_policy(SAMPLE)
            res = match.play_match(a, b, make, episodes=2)
        finally:
            for f in fixes:
                f.close()
        self.assertEqual([e.error for e in res.episodes], [None, None])
        self.assertTrue(all(e.steps == 6 for e in res.episodes))


if __name__ == "__main__":
    unittest.main()
