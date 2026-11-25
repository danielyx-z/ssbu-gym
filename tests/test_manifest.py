import copy
import unittest
from ssbu_gym import launch, manifest

try:
    launch.find_recomp()
    HAVE = True
except launch.LaunchError:
    HAVE = False


@unittest.skipUnless(HAVE, "needs an ssbu-recomp checkout")
class ManifestTest(unittest.TestCase):
    def test_a_fresh_manifest_checks_clean_apart_from_dirtiness(self):
        m = manifest.build()
        errors, _ = manifest.check(m)
        self.assertEqual([e for e in errors if "uncommitted" not in e], [])

    def test_every_difference_is_reported(self):
        m = manifest.build()
        bad = copy.deepcopy(m)
        bad["main_elf_sha256"] = "0" * 64
        bad["recomp"]["runtime_tree"] = "1" * 40
        bad["settings"]["frame_skip"] = 4
        errors, _ = manifest.check(bad)
        self.assertTrue(any("main.elf" in e for e in errors))
        self.assertTrue(any("runtime/" in e for e in errors))
        self.assertTrue(any("settings" in e for e in errors))
        self.assertEqual(manifest.check({"format": "x"})[0], ["not a ssbu-manifest-v1 file"])
