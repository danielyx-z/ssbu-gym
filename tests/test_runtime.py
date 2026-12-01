"""The RL runtime patch series: its description, status on a checkout, and applying it (in throw-away clones only)."""
import os
import subprocess
import tempfile
import unittest

from ssbu_gym import launch, runtime


def real_recomp():
    try:
        path = launch.find_recomp()
    except launch.LaunchError:
        return None
    base = runtime.base_commit()
    ok = subprocess.run(["git", "-C", path, "cat-file", "-e", base + "^{commit}"], capture_output=True).returncode == 0
    return path if ok else None


class SeriesTest(unittest.TestCase):
    def test_series_is_described_by_its_patches(self):
        self.assertRegex(runtime.base_commit(), r"^[0-9a-f]{40}$")
        files = runtime.patched_files()
        self.assertIn("runtime/debug_mode.c", files)
        self.assertIn("docs/RL_RUNTIME.md", files)
        sources = runtime.host_sources()
        self.assertIn("debug_mode.c", sources)
        self.assertIn("hostrt.h", sources)                     # a header: staging it rebuilds the files that include it
        self.assertTrue(all(s.endswith((".c", ".h", ".cpp")) for s in sources))
        self.assertNotIn("RL_RUNTIME.md", " ".join(sources))

    def test_the_series_has_no_private_features(self):
        text = "".join(open(p, encoding="utf-8", errors="replace").read() for p in runtime.patches())
        for private in ("DAgger", "g_rl_drill_on", "SSBU_RL_P2REC", "SSBU_RL_HASHDUMP", "rl_handover"):
            self.assertNotIn(private, text, f"{private} must not be in the public series")
        for needed in ("SSBU_GATE", "SSBU_RL_P2SLOT", "SSBU_PAD_FROM_CTL", "SSBU_RL_MODE"):
            self.assertIn(needed, text)


class StatusTest(unittest.TestCase):
    def fake(self, patched, built):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = tmp.name
        os.makedirs(os.path.join(d, "runtime"))
        os.makedirs(os.path.join(d, "build-linux", "work"))
        open(os.path.join(d, "play.sh"), "w").close()
        marker = b"SSBU_GATE SSBU_RL_P2SLOT" if patched else b"nothing here"
        open(os.path.join(d, "runtime", "debug_mode.c"), "wb").write(marker)
        if built is not None:
            open(os.path.join(d, "build-linux", "work", "ssbu_native"), "wb").write(
                b"SSBU_GATE SSBU_RL_P2SLOT" if built else b"stock")
        return d

    def rows(self, d):
        return {r[0]: r for r in runtime.status(d)}

    def test_unpatched_checkout_says_what_to_run(self):
        rows = self.rows(self.fake(False, True))
        self.assertFalse(rows["runtime sources have the RL patches"][1])
        self.assertIn("runtime apply", rows["runtime sources have the RL patches"][2])

    def test_patched_sources_but_old_binary(self):
        rows = self.rows(self.fake(True, False))
        self.assertTrue(rows["runtime sources have the RL patches"][1])
        self.assertFalse(rows["game binary has the RL patches"][1])
        self.assertIn("runtime build", rows["game binary has the RL patches"][2])

    def test_no_binary(self):
        rows = self.rows(self.fake(True, None))
        self.assertFalse(rows["game binary built"][1])

    def test_all_good(self):
        d = self.fake(True, True)
        rows = self.rows(d)
        self.assertTrue(all(r[1] for k, r in rows.items() if r[3]))

    def test_missing_checkout(self):
        old = os.environ.pop("SSBU_RECOMP_DIR", None)
        try:
            rows = runtime.status("/nonexistent/place")
        finally:
            if old:
                os.environ["SSBU_RECOMP_DIR"] = old
        # a sibling checkout may legitimately be found; otherwise the row says it is missing
        self.assertTrue(rows[0][0] == "ssbu-recomp checkout")


@unittest.skipUnless(real_recomp(), "needs the ssbu-recomp checkout (SSBU_RECOMP_DIR) with the upstream base commit")
class ApplyTest(unittest.TestCase):
    """Runs git am for real, in a clone of the checkout at the upstream base: the checkout itself is never touched."""

    def clone(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dest = os.path.join(tmp.name, "recomp")
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", real_recomp(), dest], check=True, capture_output=True)
        subprocess.run(["git", "-C", dest, "checkout", "-q", runtime.base_commit()], check=True, capture_output=True)
        open(os.path.join(dest, "play.sh"), "a").close() if not os.path.exists(os.path.join(dest, "play.sh")) else None
        return dest

    def test_check_then_apply_then_again(self):
        dest = self.clone()
        said = []
        self.assertFalse(runtime.source_patched(dest))
        self.assertEqual(runtime.apply(dest, check_only=True, say=said.append), 0, said)
        self.assertFalse(runtime.source_patched(dest))                     # --check changed nothing
        self.assertEqual(subprocess.run(["git", "-C", dest, "branch", "--list", runtime.BRANCH],
                                        capture_output=True, text=True).stdout.strip(), "")
        self.assertEqual(runtime.apply(dest, say=said.append), 0, said)
        self.assertTrue(runtime.source_patched(dest))
        branch = subprocess.run(["git", "-C", dest, "branch", "--show-current"], capture_output=True, text=True).stdout.strip()
        self.assertEqual(branch, runtime.BRANCH)
        for f in runtime.patched_files():
            self.assertTrue(os.path.exists(os.path.join(dest, f)), f)
        said.clear()
        self.assertEqual(runtime.apply(dest, say=said.append), 0)
        self.assertIn("already have", said[0])

    def test_dirty_checkout_is_refused_and_left_alone(self):
        dest = self.clone()
        path = os.path.join(dest, "README.md")
        open(path, "a").write("local edit\n")
        said = []
        self.assertEqual(runtime.apply(dest, say=said.append), 2)
        self.assertIn("uncommitted", said[0])
        self.assertTrue(open(path).read().endswith("local edit\n"))
        self.assertFalse(runtime.source_patched(dest))

    def test_existing_branch_is_refused(self):
        dest = self.clone()
        subprocess.run(["git", "-C", dest, "branch", runtime.BRANCH], check=True, capture_output=True)
        said = []
        self.assertEqual(runtime.apply(dest, say=said.append), 2)
        self.assertIn("already exists", said[0])

    def test_patches_that_do_not_apply_leave_the_checkout_as_it_was(self):
        dest = self.clone()
        # a checkout where the files differ: commit a change to a patched file, so the patch context is gone
        path = os.path.join(dest, "runtime", "nntime.c")
        open(path, "w").write("int different;\n")
        subprocess.run(["git", "-C", dest, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "diverge"],
                       check=True, capture_output=True)
        before = subprocess.run(["git", "-C", dest, "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        branch0 = subprocess.run(["git", "-C", dest, "branch", "--show-current"], capture_output=True, text=True).stdout
        said = []
        self.assertEqual(runtime.apply(dest, say=said.append), 2)
        self.assertIn("do not apply", said[-1])
        self.assertEqual(subprocess.run(["git", "-C", dest, "rev-parse", "HEAD"], capture_output=True, text=True).stdout, before)
        self.assertEqual(subprocess.run(["git", "-C", dest, "branch", "--show-current"], capture_output=True, text=True).stdout, branch0)
        self.assertEqual(subprocess.run(["git", "-C", dest, "branch", "--list", runtime.BRANCH],
                                        capture_output=True, text=True).stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
