"""What a contestant uses: Action/helpers, the numpy network helpers, init / check / pack."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
import zipfile

import numpy as np

from ssbu_gym import arena, nn, participant, sandbox, submission
from ssbu_gym import helpers
from ssbu_gym.helpers import Action

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOX = None if sandbox.available()[0] else False        # sandbox when this machine has one


def state(x=0.0, fx=30.0, **kw):
    s = submission.synthetic_states(1)[0]
    s["self"].update(x=x, y=0.0, facing=1)
    s["opponent"].update(x=fx, y=0.0)
    s["self"]["dx"], s["opponent"]["dx"] = fx - x, x - fx          # each fighter's own "opponent minus self"
    s.update(kw)
    return s


class ActionTest(unittest.TestCase):
    def test_is_the_dict_the_game_wants(self):
        a = Action().move(1, -0.5).press("A", "shield").smash(0, 1)
        self.assertIsInstance(a, dict)
        self.assertEqual(a["buttons"][helpers.A], 1)
        self.assertEqual(a["buttons"][helpers.ZL], 1)
        self.assertEqual(sum(a["buttons"]), 2)
        self.assertEqual(a["stick"], [1.0, -0.5])
        self.assertEqual(a["cstick"], [0.0, 1.0])
        submission._check_action(a)                                  # the tournament's own check
        json.dumps(a)                                                 # crosses the sandbox pipe as is

    def test_clips_and_names(self):
        a = Action("a", move=(5, -5))
        self.assertEqual(a["stick"], [1.0, -1.0])
        self.assertEqual(Action().press("jump")["buttons"][helpers.X], 1)
        self.assertEqual(Action().press("grab")["buttons"][helpers.L], 1)

    def test_unknown_button_says_what_is_valid(self):
        with self.assertRaises(ValueError) as cm:
            Action().press("C")
        self.assertIn("ZL", str(cm.exception))

    def test_actions_do_not_share_lists(self):
        a, b = Action().press("A"), Action()
        self.assertEqual(sum(b["buttons"]), 0)


class StateHelpersTest(unittest.TestCase):
    def test_toward_is_right_from_both_seats(self):
        s = state(x=-20, fx=10)
        self.assertEqual(helpers.toward(s), 1.0)
        self.assertEqual(helpers.distance(s), 30.0)
        mirror = dict(s, self=s["opponent"], opponent=s["self"])
        self.assertEqual(helpers.toward(mirror), -1.0)

    def test_offstage(self):
        self.assertFalse(helpers.offstage(state(x=0)))
        self.assertTrue(helpers.offstage(state(x=90)))
        s = state(x=0)
        s["self"]["y"] = -30
        self.assertTrue(helpers.offstage(s))
        self.assertEqual(helpers.toward_stage(state(x=90)), -1.0)

    def test_nearest_projectile_by_owner(self):
        s = state()
        s["projectiles"] = [{"owner": "self", "x": 1}, {"owner": "opponent", "x": 2}]
        self.assertEqual(helpers.nearest_projectile(s)["x"], 2)
        self.assertIsNone(helpers.nearest_projectile(s, "none"))


# ---------------------------------------------------------------------------
class NnTest(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(1)

    def weights(self):
        return {"net__0__weight": self.rng.normal(size=(5, 3)).astype(np.float32),
                "net__0__bias": self.rng.normal(size=5).astype(np.float32),
                "net__3__weight": self.rng.normal(size=(2, 5)).astype(np.float32),
                "net__3__bias": self.rng.normal(size=2).astype(np.float32)}

    def test_mlp_matches_the_definition(self):
        w, x = self.weights(), self.rng.normal(size=3).astype(np.float32)
        want = w["net__3__weight"] @ np.maximum(w["net__0__weight"] @ x + w["net__0__bias"], 0) + w["net__3__bias"]
        np.testing.assert_allclose(nn.mlp(w, "net", x), want, rtol=1e-5)

    def test_mlp_missing_prefix_lists_names(self):
        with self.assertRaises(KeyError) as cm:
            nn.mlp(self.weights(), "trunk", np.zeros(3))
        self.assertIn("net.0.weight", str(cm.exception))

    def test_gru_matches_the_sample_submissions_reference(self):
        sys.path.insert(0, os.path.join(ROOT, "example_submissions", "bot_dk_bc"))
        try:
            import importlib
            ref = importlib.import_module("policy")._gru_last_state
        finally:
            sys.path.pop(0)
        hid, inp = 4, 3
        w = {"enc__weight_ih_l0": self.rng.normal(size=(3 * hid, inp)).astype(np.float32),
             "enc__weight_hh_l0": self.rng.normal(size=(3 * hid, hid)).astype(np.float32),
             "enc__bias_ih_l0": self.rng.normal(size=3 * hid).astype(np.float32),
             "enc__bias_hh_l0": self.rng.normal(size=3 * hid).astype(np.float32)}
        seq = self.rng.normal(size=(6, inp)).astype(np.float32)
        np.testing.assert_allclose(
            nn.gru_last(w, "enc", seq),
            ref(seq, w["enc__weight_ih_l0"], w["enc__weight_hh_l0"], w["enc__bias_ih_l0"], w["enc__bias_hh_l0"]),
            rtol=1e-6)

    def test_export_and_load_round_trip(self):
        class Fake:                                   # anything with a state_dict (a torch module in real life)
            def state_dict(self):
                return {"net.0.weight": np.ones((2, 2), np.float64), "net.0.bias": np.zeros(2, np.float64)}
        with tempfile.TemporaryDirectory() as tmp:
            path = nn.export(Fake(), os.path.join(tmp, "w.npz"), obs_mean=np.arange(3.0))
            w = nn.load(path)
        self.assertEqual(sorted(w), ["net__0__bias", "net__0__weight", "obs_mean"])
        self.assertEqual(w["net__0__weight"].dtype, np.float32)
        np.testing.assert_allclose(nn.mlp(w, "net", np.array([1.0, 2.0])), [3.0, 3.0])

    def test_export_refuses_bad_extra_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                nn.export({"a": np.zeros(1)}, os.path.join(tmp, "w.npz"), **{"x__y": 1})
            with self.assertRaises(ValueError):
                nn.export({"a": np.zeros(1)}, os.path.join(tmp, "w.txt"))

    def test_categorical_is_seedable(self):
        logits = np.array([0.0, 1.0, 2.0])
        a = [nn.categorical(logits, np.random.default_rng(3)) for _ in range(3)]
        self.assertEqual(len(set(a)), 1)
        self.assertEqual(nn.categorical(logits, temperature=0), 2)


# ---------------------------------------------------------------------------
class Tmp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.addCleanup(self._tmp.cleanup)

    def make(self, name, policy, manifest=None, extra=None):
        d = os.path.join(self.dir, name)
        os.makedirs(d)
        m = {"format": submission.FORMAT, "name": name, "version": "1", "entry": "policy:Policy"}
        json.dump(manifest or m, open(os.path.join(d, "submission.json"), "w"))
        open(os.path.join(d, "policy.py"), "w").write(policy)
        for k, v in (extra or {}).items():
            open(os.path.join(d, k), "w").write(v)
        return d

    def check(self, path):
        lines = []
        ok = participant.check(path, sandbox=BOX, out=lines.append)
        return ok, "\n".join(lines)


class InitTest(Tmp):
    def test_every_template_passes_check_out_of_the_box(self):
        for template in participant.TEMPLATES:
            with self.subTest(template):
                folder = participant.init("bot_" + template, self.dir, template)
                ok, text = self.check(folder)
                self.assertTrue(ok, text)
                self.assertIn("ready to pack", text)

    def test_refuses_existing_folder_and_bad_names(self):
        participant.init("mybot", self.dir)
        with self.assertRaises(FileExistsError):
            participant.init("mybot", self.dir)
        for bad in ("My Bot", "1bot", "a", "../x" + "y" * 40):
            with self.assertRaises(ValueError):
                participant.init(bad, self.dir)
        with self.assertRaises(ValueError):
            participant.init("fine", self.dir, template="nope")

    def test_default_is_the_behaviour_clone_and_copies_only_what_it_needs(self):
        folder = participant.init("cloned", self.dir)
        self.assertEqual(sorted(os.listdir(folder)), ["README.md", "policy.py", "submission.json", "weights.npz"])
        self.assertEqual(json.load(open(os.path.join(folder, "submission.json")))["name"], "cloned")
        self.assertIn("baseline to beat", open(os.path.join(folder, "README.md")).read())
        pol = submission.load_policy(folder)
        pol.reset()
        act = pol.act(state())
        submission._check_action(act)
        self.assertTrue(submission.validate(folder, 30, sandbox=BOX).ok)

    def test_another_character_writes_the_manifest_and_falls_back_to_rushdown(self):
        lines = []
        folder = participant.init("mario_bot", self.dir, character="mario", say=lines.append)
        m = json.load(open(os.path.join(folder, "submission.json")))
        self.assertEqual(m["character"], "mario")
        self.assertFalse(os.path.exists(os.path.join(folder, "weights.npz")))   # rushdown, not bc
        self.assertIn("rushdown", "\n".join(lines))

    def test_an_explicit_bc_with_another_character_is_an_error(self):
        with self.assertRaises(ValueError):
            participant.init("link_bot", self.dir, template="bc", character="link")

    def test_an_unknown_character_lists_the_allowed_names(self):
        with self.assertRaises(ValueError) as cm:
            participant.init("luigi_bot", self.dir, character="pickel")
        self.assertIn("donkey", str(cm.exception))
        self.assertIn("mario", str(cm.exception))

    def test_the_rushdown_bot_actually_moves_and_attacks(self):
        folder = participant.init("movesbot", self.dir, "rushdown")
        pol = submission.load_policy(folder)
        pol.reset()
        far = pol.act(state(x=-30, fx=30))
        self.assertEqual(far["stick"][0], 1.0)                        # runs at the opponent
        near = [pol.act(state(x=0, fx=5)) for _ in range(2)]
        self.assertEqual(sorted(sum(a["buttons"]) for a in near), [0, 1])   # attack taps alternate

    def test_cli(self):
        old = os.getcwd()
        os.chdir(self.dir)
        try:
            self.assertEqual(arena.main(["init", "clibot", "--author", "me"]), 0)
            self.assertEqual(json.load(open("clibot/submission.json"))["author"], "me")
            self.assertEqual(arena.main(["init", "clibot"]), arena.EXIT_BAD_SETUP)
        finally:
            os.chdir(old)

    def test_cli_character(self):
        old = os.getcwd()
        os.chdir(self.dir)
        try:
            self.assertEqual(arena.main(["init", "pika", "--character", "pikachu"]), 0)
            self.assertEqual(json.load(open("pika/submission.json"))["character"], "pikachu")
            self.assertEqual(arena.main(["init", "bad", "--character", "pickel"]), arena.EXIT_BAD_SETUP)
        finally:
            os.chdir(old)


class LintTest(Tmp):
    BASE = "class Policy:\n    def reset(self): pass\n    def act(self, state):\n        return {'buttons': [0]*12, 'stick': (0, 0), 'cstick': (0, 0)}\n"

    def test_torch_is_an_error_with_the_way_out(self):
        d = self.make("t", "import torch\n" + self.BASE)
        errors, _ = participant.lint(d)
        self.assertEqual(len(errors), 1)
        self.assertIn("ssbu_gym.nn.export", errors[0])
        ok, text = self.check(d)
        self.assertFalse(ok)
        self.assertIn("'torch' is not available", text)

    def test_stdlib_numpy_ssbu_gym_and_local_modules_are_fine(self):
        d = self.make("ok", "import os, json, collections\nimport numpy as np\nfrom ssbu_gym import nn\nimport helper_mod\n"
                      + self.BASE, extra={"helper_mod.py": "X = 1\n"})
        self.assertEqual(participant.lint(d), ([], []))

    def test_opponent_dx_sign_trap(self):
        d = self.make("dx", self.BASE.replace("return", "foe = state['opponent']\n        d = foe['dx']\n        e = state['opponent']['facing_rel']\n        return"))
        errors, warns = participant.lint(d)
        self.assertEqual(errors, [])
        self.assertEqual(len(warns), 2)
        self.assertIn("reversed", warns[0])
        self.assertEqual(participant.lint(self.make("dxok", self.BASE.replace("return", "d = state['self']['dx']\n        return"))), ([], []))

    def test_stock_warning_and_syntax_error(self):
        _, warns = participant.lint(self.make("st", self.BASE.replace("return", "s = state['self']['stock']\n        return")))
        self.assertIn("stock", warns[0])
        errors, _ = participant.lint(self.make("bad", "def (:\n"))
        self.assertIn("cannot be read as Python", errors[0])

    def test_opponent_controller_input_is_flagged(self):
        d = self.make("ctrl", self.BASE.replace("return", "b = state['opponent']['buttons']\n        return"))
        errors, warns = participant.lint(d)
        self.assertEqual(errors, [])
        self.assertTrue(any("controller input is hidden" in w for w in warns))

    def test_check_explains_a_slow_policy(self):
        d = self.make("slow", "import time\n" + self.BASE.replace("return", "time.sleep(0.4)\n        return"))
        lines = []
        ok = participant.check(d, decisions=20, sandbox=BOX, out=lines.append)
        self.assertFalse(ok)
        self.assertIn("act() is too slow", "\n".join(lines))


class PackTest(Tmp):
    def test_pack_is_checked_deterministic_and_clean(self):
        folder = participant.init("packme", self.dir)
        os.makedirs(os.path.join(folder, "__pycache__"))
        open(os.path.join(folder, "__pycache__", "x.pyc"), "wb").write(b"junk")
        open(os.path.join(folder, ".hidden"), "w").write("secret")
        lines = []
        z1 = participant.pack(folder, os.path.join(self.dir, "a.zip"), say=lines.append)
        os.utime(os.path.join(folder, "policy.py"), (1, 1))             # other mtimes must not matter
        z2 = participant.pack(folder, os.path.join(self.dir, "b.zip"), say=lines.append)
        self.assertEqual(hashlib.sha256(open(z1, "rb").read()).hexdigest(),
                         hashlib.sha256(open(z2, "rb").read()).hexdigest())
        names = zipfile.ZipFile(z1).namelist()
        self.assertEqual(sorted(names), ["README.md", "policy.py", "submission.json", "weights.npz"])
        self.assertTrue(submission.validate(z1, 20, sandbox=BOX).ok)
        self.assertIn("sha256", "\n".join(lines))

    def test_pack_refuses_a_failing_submission_and_writes_nothing(self):
        d = self.make("broken", "import torch\n" + LintTest.BASE)
        lines = []
        out = os.path.join(self.dir, "broken.zip")
        self.assertIsNone(participant.pack(d, out, say=lines.append))
        self.assertFalse(os.path.exists(out))

    def test_pack_of_a_zip_says_send_it(self):
        z = participant.pack(participant.init("zz", self.dir), os.path.join(self.dir, "zz.zip"), say=lambda s: None)
        lines = []
        self.assertIsNone(participant.pack(z, say=lines.append))
        self.assertIn("already a zip", lines[0])

    def test_default_name_is_name_version(self):
        old = os.getcwd()
        os.chdir(self.dir)
        try:
            self.assertEqual(arena.main(["init", "defname"]), 0)
            self.assertEqual(arena.main(["pack", "defname"]), 0)
            self.assertTrue(os.path.isfile("defname-0.1.0.zip"))
        finally:
            os.chdir(old)

    def test_a_returned_action_crosses_the_sandbox(self):
        ok, _ = sandbox.available()
        if not ok:
            self.skipTest("no sandbox on this machine")
        folder = participant.init("boxed", self.dir, "net")
        pol = sandbox.SandboxedPolicy(folder)
        try:
            pol.reset()
            act = pol.act(state())
            submission._check_action(act)
        finally:
            pol.close()


if __name__ == "__main__":
    unittest.main()
