import glob
import json
import os
import unittest

from ssbu_gym import manifest, participant

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class VersionsTest(unittest.TestCase):
    def test_the_examples_say_what_they_were_built_with(self):
        now = manifest.versions()
        self.assertEqual(set(now), {"ssbu_gym", "game", "ssbu_recomp", "runtime"})
        paths = glob.glob(os.path.join(ROOT, "example_submissions", "*", "submission.json"))
        self.assertEqual(len(paths), 2)
        for path in paths:
            with open(path) as f:
                self.assertEqual(participant.version_warnings(json.load(f)), [], path)

    def test_a_missing_or_old_version_only_warns(self):
        self.assertEqual(len(participant.version_warnings({})), 1)
        old = dict(manifest.versions(), ssbu_gym="0.0.1")
        self.assertIn("ssbu_gym 0.0.1", participant.version_warnings({"built_with": old})[0])
