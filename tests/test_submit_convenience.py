"""``ssbu-arena submit`` defaults: server, token discovery, output folder names, and the host's ``token new``."""
import os
import tempfile
import unittest
from unittest import mock

from ssbu_gym import arena, runner_client as rc


class Defaults(unittest.TestCase):
    def test_the_default_server(self):
        self.assertTrue(rc.DEFAULT_SERVER.startswith("https://"))

    def test_no_token_files_are_read_or_written_in_the_home_folder(self):
        for name in ("find_token", "read_token_file", "TOKEN_HOME", "TOKEN_NAMES"):
            self.assertFalse(hasattr(rc, name), name)
        with self.assertRaises(SystemExit):
            arena.main(["login"])


class Device(unittest.TestCase):
    def test_the_id_is_a_salted_hash_never_the_raw_machine_id(self):
        raw = open("/etc/machine-id").read().strip() if os.path.exists("/etc/machine-id") else None
        got = rc._device_id()
        if raw is None:
            self.skipTest("no machine-id here")
        self.assertRegex(got, r"^[0-9a-f]{32}$")
        self.assertNotIn(raw[:16], got)
        self.assertEqual(got, rc._device_id())                      # stable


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


class Author(unittest.TestCase):
    def manifest(self, **extra):
        from ssbu_gym import submission
        d = tempfile.mkdtemp(); self.addCleanup(__import__("shutil").rmtree, d, True)
        m = {"format": submission.FORMAT, "name": "x", "version": "1", "entry": "policy:Policy", **extra}
        import json
        open(os.path.join(d, "submission.json"), "w").write(json.dumps(m))
        return submission.read_manifest(d), submission

    def test_author_is_plain_text_and_linkedin_is_optional(self):
        m, _ = self.manifest(author="Ada L. <3 any text", linkedin="https://www.linkedin.com/in/ada")
        self.assertEqual(m["author"], "Ada L. <3 any text")
        self.manifest(author="no link at all")
        self.manifest()                                               # even the author is optional

    def test_bad_values_are_refused_in_plain_words(self):
        m, sub = self.manifest()
        for extra in ({"author": "a" * 101}, {"author": "two\nlines"}, {"linkedin": "http://www.linkedin.com/in/x"},
                      {"linkedin": "https://evil.example/linkedin.com"}, {"linkedin": "https://notlinkedin.com/x"}):
            with self.subTest(extra), self.assertRaises(sub.SubmissionError):
                self.manifest(**extra)

    def test_init_writes_the_author(self):
        from ssbu_gym import participant
        d = tempfile.mkdtemp(); self.addCleanup(__import__("shutil").rmtree, d, True)
        f = participant.init("mybot", d, template="rushdown", author="Ada", linkedin="https://www.linkedin.com/in/ada")
        import json
        m = json.load(open(os.path.join(f, "submission.json")))
        self.assertEqual((m["author"], m["linkedin"]), ("Ada", "https://www.linkedin.com/in/ada"))
        f2 = participant.init("otherbot", d, template="rushdown")
        self.assertEqual(json.load(open(os.path.join(f2, "submission.json")))["author"], "anonymous")


if __name__ == "__main__":
    unittest.main()
