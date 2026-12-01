"""ssbu-watch: the view is a child of the match, started and stopped around it."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from ssbu_gym import watch


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class ViewerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.log = os.path.join(self._tmp.name, "v.log")

    def test_command(self):
        cmd = watch.viewer_command()
        self.assertEqual(cmd[1:4], ["-m", "ssbu_gym.scripts.view", "--compact"])
        full = watch.viewer_command(compact=False, focus=120)
        self.assertNotIn("--compact", full)
        self.assertEqual(full[-2:], ["--focus", "120"])

    def test_child_runs_during_and_is_gone_after(self):
        with watch.Viewer([sys.executable, "-c", "import time; time.sleep(60)"], self.log, settle=0.3) as v:
            self.assertEqual(v.problem, "")
            pid = v.proc.pid
            self.assertTrue(alive(pid))
        time.sleep(0.2)
        self.assertFalse(alive(pid))

    def test_it_is_stopped_when_the_match_raises(self):
        pid = None
        with self.assertRaises(RuntimeError):
            with watch.Viewer([sys.executable, "-c", "import time; time.sleep(60)"], self.log, settle=0.3) as v:
                pid = v.proc.pid
                raise RuntimeError("match blew up")
        time.sleep(0.2)
        self.assertFalse(alive(pid))

    def test_a_child_that_ignores_sigterm_is_killed(self):
        code = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"
        t0 = time.monotonic()
        with watch.Viewer([sys.executable, "-c", code], self.log, settle=0.5) as v:
            pid = v.proc.pid
        self.assertLess(time.monotonic() - t0, 8)
        time.sleep(0.2)
        self.assertFalse(alive(pid))

    def test_a_view_that_dies_at_once_is_reported_not_fatal(self):
        with watch.Viewer([sys.executable, "-c", "raise SystemExit(3)"], self.log, settle=2.0) as v:
            self.assertIn("exited at once (code 3)", v.problem)
            self.assertIsNone(v.proc)

    def test_a_missing_program_is_reported(self):
        with watch.Viewer(["/nonexistent/viewer"], self.log) as v:
            self.assertIn("could not start", v.problem)


class MainTest(unittest.TestCase):
    class FakeViewer:
        events = []

        def __init__(self, command):
            self.command, self.problem = command, ""

        def __enter__(self):
            self.events.append(("start", self.command))
            return self

        def __exit__(self, *exc):
            self.events.append(("stop",))

    def setUp(self):
        self.FakeViewer.events = []
        self.runs = []

    def run_(self, args):
        self.FakeViewer.events.append(("run",))
        self.runs.append(args)
        return 0

    def go(self, argv, **kw):
        with mock.patch.object(watch, "viewer_available", return_value=(True, "")):
            return watch.main(argv, run=self.run_, viewer_factory=self.FakeViewer, **kw)

    def test_view_surrounds_the_match_and_options_are_forwarded(self):
        self.assertEqual(self.go(["mybot", "--opponent", "cpu:5", "--window", "1600x900"]), 0)
        self.assertEqual([e[0] for e in self.FakeViewer.events], ["start", "run", "stop"])
        self.assertEqual(self.runs[0], ["mybot", "--opponent", "cpu:5", "--window", "1600x900", "--episodes", "3"])

    def test_explicit_episodes_are_kept(self):
        self.go(["mybot", "--episodes", "7"])
        self.assertEqual(self.runs[0].count("--episodes"), 1)
        self.assertIn("7", self.runs[0])

    def test_no_view(self):
        self.assertEqual(self.go(["mybot", "--no-view"]), 0)
        self.assertEqual([e[0] for e in self.FakeViewer.events], ["run"])

    def test_view_options_choose_the_command(self):
        self.go(["mybot", "--view-full", "--view-focus", "90"])
        cmd = self.FakeViewer.events[0][1]
        self.assertNotIn("--compact", cmd)
        self.assertEqual(cmd[-2:], ["--focus", "90.0"])

    def test_no_display_still_runs_the_match(self):
        with mock.patch.object(watch, "viewer_available", return_value=(False, "no display")):
            rc = watch.main(["mybot"], run=self.run_, viewer_factory=self.FakeViewer)
        self.assertEqual(rc, 0)
        self.assertEqual([e[0] for e in self.FakeViewer.events], ["run"])

    def test_the_view_stops_even_if_the_match_raises(self):
        def boom(args):
            raise KeyboardInterrupt
        with mock.patch.object(watch, "viewer_available", return_value=(True, "")):
            with self.assertRaises(KeyboardInterrupt):
                watch.main(["mybot"], run=boom, viewer_factory=self.FakeViewer)
        self.assertEqual([e[0] for e in self.FakeViewer.events], ["start", "stop"])

    def test_needs_a_submission(self):
        with self.assertRaises(SystemExit):
            watch.main(["--no-view"], run=self.run_)
        with self.assertRaises(SystemExit):
            watch.main([], run=self.run_)

    def test_the_default_run_is_ssbu_arena_run(self):
        with mock.patch("ssbu_gym.arena.main", return_value=5) as m, \
                mock.patch.object(watch, "viewer_available", return_value=(False, "x")):
            self.assertEqual(watch.main(["mybot"]), 5)
        m.assert_called_once_with(["run", "mybot", "--episodes", "3"])


if __name__ == "__main__":
    unittest.main()
