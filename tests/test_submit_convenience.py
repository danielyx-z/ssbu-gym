"""``ssbu-arena submit`` defaults: server, token discovery, output folder names, and the host's ``token new``."""
import os
import tempfile
import unittest
from unittest import mock

from ssbu_gym import arena, runner_client as rc


class TokenFinding(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.d, True)
        self.home = os.path.join(self.d, "home_token")
        p = mock.patch.object(rc, "TOKEN_HOME", self.home)
        p.start(); self.addCleanup(p.stop)

    def write(self, path, text):
        with open(path, "w") as f:
            f.write(text)

    def test_order(self):
        self.write(os.path.join(self.d, "token"), "# mine\nfile-token-file-token\n")
        self.write(self.home, "home-token-home-token\n")
        self.assertEqual(rc.find_token(cwd=self.d, env={}), ("file-token-file-token", os.path.join(self.d, "token")))
        self.assertEqual(rc.find_token(cwd=self.d, env={"SSBU_RUNNER_TOKEN": "env-token-env-token"})[0], "env-token-env-token")
        self.assertEqual(rc.find_token("flag", cwd=self.d, env={"SSBU_RUNNER_TOKEN": "x"})[0], "flag")
        os.remove(os.path.join(self.d, "token"))
        self.assertEqual(rc.find_token(cwd=self.d, env={})[0], "home-token-home-token")
        os.remove(self.home)
        self.assertEqual(rc.find_token(cwd=self.d, env={}), (None, ""))

    def test_a_token_file_inside_the_submitted_folder_is_not_used(self):
        bot = os.path.join(self.d, "bot"); os.mkdir(bot)
        self.write(os.path.join(bot, "token"), "inside-inside-inside\n")
        self.assertEqual(rc.find_token(cwd=bot, keep_out=bot, env={})[0], None)

    def test_the_default_server(self):
        self.assertTrue(rc.DEFAULT_SERVER.startswith("https://"))


class Names(unittest.TestCase):
    def result(self, a, spec, name=None):
        b = {"spec": spec, "kind": "cpu"} if spec.startswith("cpu:") else {"name": name or spec, "kind": "submission"}
        return {"competitors": {"a": {"name": a}, "b": b}}

    def test_names(self):
        self.assertEqual(rc.run_name(self.result("dk-rl-ppo-b1", "cpu:9:robot")), "dk-rl-ppo-b1_v_cpu9-robot")
        self.assertEqual(rc.run_name(self.result("mybot", "cpu:5")), "mybot_v_cpu5")
        self.assertEqual(rc.run_name(self.result("mybot", "x", "other bot/../1")), "mybot_v_other-bot-..-1")
        self.assertEqual(rc.run_name(self.result("..", "cpu:7")), "x_v_cpu7")
        self.assertNotIn("/", rc.run_name(self.result("../../etc", "cpu:7")))

    def test_unique_dir_never_overwrites(self):
        d = tempfile.mkdtemp(); self.addCleanup(__import__("shutil").rmtree, d, True)
        base = os.path.join(d, "a_v_b")
        self.assertEqual(rc.unique_dir(base), base)
        os.mkdir(base)
        self.assertEqual(rc.unique_dir(base), base + "_2")
        os.mkdir(base + "_2")
        self.assertEqual(rc.unique_dir(base), base + "_3")


class HostTokens(unittest.TestCase):
    def test_token_new_appends_and_prints(self):
        d = tempfile.mkdtemp(); self.addCleanup(__import__("shutil").rmtree, d, True)
        f = os.path.join(d, "tokens.txt")
        import contextlib, io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(arena.main(["token", "new", "--file", f, "--count", "2"]), 0)
        printed = buf.getvalue().split()
        self.assertEqual(len(printed), 2)
        self.assertEqual(open(f).read().split(), printed)
        self.assertTrue(all(len(t) >= 16 for t in printed))


if __name__ == "__main__":
    unittest.main()
