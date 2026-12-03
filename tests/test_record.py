"""The screen recorder, against a fake ``ffmpeg`` executable (no real ffmpeg, display or encoder)."""
import json
import os
import shutil
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

from ssbu_gym import record

FAKE = '''#!{python}
import json, os, signal, sys, time
args = sys.argv[1:]
mode = os.environ.get("FAKE_MODE", "ok")
if "-encoders" in args:
    print(" V....D libx264              libx264 H.264")
    if os.environ.get("FAKE_NVENC") == "1":
        print(" V....D h264_nvenc           NVIDIA NVENC H.264")
    sys.exit(0)
if "lavfi" in args:
    sys.exit(0 if os.environ.get("FAKE_NVENC_OK") == "1" else 1)
open(os.environ["FAKE_LOG"], "w").write(json.dumps(args))
out = args[-1]
if mode == "crash":
    print("Cannot open display :9", file=sys.stderr)
    sys.exit(1)
if mode == "ignore_q":
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    open(out, "wb").write(b"partial")
    while True:
        time.sleep(1)
if mode == "crash_later":
    time.sleep(0.4)
    print("encoder blew up", file=sys.stderr)
    sys.exit(1)
size = int(args[args.index("-fs") + 1]) + 10 if mode == "big" else 4096
open(out, "wb").write(b"\\0" * (0 if mode == "empty" else size))
sys.stdin.readline()                     # recording until "q"
sys.exit(0)
'''


class RecorderTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.ffmpeg = os.path.join(self.dir, "ffmpeg")
        with open(self.ffmpeg, "w") as f:
            f.write(FAKE.format(python=sys.executable))
        os.chmod(self.ffmpeg, os.stat(self.ffmpeg).st_mode | stat.S_IXUSR)
        self.log = os.path.join(self.dir, "argv.json")
        self.out = os.path.join(self.dir, "out", "video.mp4")
        patch = mock.patch.dict(os.environ, {"FAKE_LOG": self.log, "FAKE_MODE": "ok"})
        patch.start()
        self.addCleanup(patch.stop)

    def rec(self, **kw):
        kw.setdefault("region", (0, 0, 1280, 720))
        kw.setdefault("start_check", 0.3)
        kw.setdefault("stop_timeout", 2.0)
        return record.Recorder(self.out, ffmpeg=self.ffmpeg, display=":9", **kw)

    def argv(self):
        return json.load(open(self.log))

    def leftovers(self):
        d = os.path.dirname(self.out)
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def test_a_recording_is_a_finished_mp4_and_the_command_is_what_we_expect(self):
        r = self.rec(region=(10, 20, 1281, 721))
        self.assertTrue(r.start(), r.reason)
        res = r.stop()
        self.assertTrue(res.ok, res.reason)
        self.assertEqual((res.path, res.size, res.encoder), (self.out, 4096, "libx264"))
        self.assertEqual(self.leftovers(), ["video.mp4"])           # no .part, no log left behind
        a = self.argv()
        pair = lambda k: a[a.index(k) + 1]                          # noqa: E731
        self.assertEqual((pair("-f"), pair("-video_size"), pair("-i")), ("x11grab", "1280x720", ":9+10,20"))
        self.assertEqual((pair("-pix_fmt"), pair("-movflags"), pair("-t"), pair("-c:v")),
                         ("yuv420p", "+faststart", "305", "libx264"))
        self.assertEqual((pair("-preset"), pair("-crf")), ("veryfast", "30"))
        self.assertEqual(pair("-fs"), str(record.MAX_BYTES))
        self.assertTrue(a[-1].endswith("video.mp4.part"))           # renamed only when whole

    def test_nvenc_only_when_listed_and_a_test_encode_works(self):
        for listed, works, want in (("1", "1", "h264_nvenc"), ("1", "0", "libx264"), ("0", "1", "libx264")):
            with self.subTest(listed=listed, works=works), mock.patch.dict(
                    os.environ, {"FAKE_NVENC": listed, "FAKE_NVENC_OK": works}):
                r = self.rec()
                self.assertTrue(r.start(), r.reason)
                res = r.stop()
                self.assertEqual(res.encoder, want)
                self.assertEqual(self.argv()[self.argv().index("-c:v") + 1], want)

    def test_missing_ffmpeg_degrades_without_raising(self):
        r = record.Recorder(self.out, ffmpeg="no-such-ffmpeg-binary", display=":9")
        self.assertFalse(r.start())
        self.assertIn("not installed", r.reason)
        res = r.stop()
        self.assertFalse(res.ok)
        self.assertEqual(self.leftovers(), [])

    def test_ffmpeg_that_dies_at_once_reports_its_message(self):          # a display that is not there
        with mock.patch.dict(os.environ, {"FAKE_MODE": "crash"}):
            r = self.rec()
            self.assertFalse(r.start())
            self.assertIn("Cannot open display", r.reason)
            self.assertFalse(r.stop().ok)
        self.assertEqual(self.leftovers(), [])

    def test_ffmpeg_that_crashes_mid_recording_leaves_no_video(self):
        with mock.patch.dict(os.environ, {"FAKE_MODE": "crash_later"}):
            r = self.rec(start_check=0.05)
            self.assertTrue(r.start())
            time.sleep(0.8)
            res = r.stop()
        self.assertFalse(res.ok)
        self.assertIn("encoder blew up", res.reason)
        self.assertEqual(self.leftovers(), [])

    def test_ffmpeg_that_ignores_q_and_sigint_is_killed_after_the_timeout(self):
        with mock.patch.dict(os.environ, {"FAKE_MODE": "ignore_q"}):
            r = self.rec(stop_timeout=0.4)
            self.assertTrue(r.start())
            proc = r._proc
            t = time.monotonic()
            res = r.stop()
            took = time.monotonic() - t
        self.assertFalse(res.ok)
        self.assertIn("killed", res.reason)
        self.assertLess(took, 5.0)
        self.assertIsNotNone(proc.poll())                             # really gone
        self.assertEqual(self.leftovers(), [])

    def test_the_video_stops_by_itself_at_the_time_limit_and_says_so(self):
        r = self.rec(max_seconds=0.6)
        self.assertTrue(r.start())
        time.sleep(1.2)                                   # the match goes on; ffmpeg was told q at 0.6 s
        self.assertIsNotNone(r._proc.poll())
        res = r.stop()
        self.assertTrue(res.ok, res.reason)
        self.assertTrue(res.truncated)
        self.assertEqual(res.seconds, 0.6)

    def test_a_short_match_is_not_truncated(self):
        r = self.rec(max_seconds=30)
        self.assertTrue(r.start())
        res = r.stop()
        self.assertTrue(res.ok)
        self.assertFalse(res.truncated)
        self.assertLess(res.seconds, 5)

    def test_the_default_limit_is_a_whole_game_and_90_mb(self):
        self.assertEqual((record.MAX_SECONDS, record.MAX_BYTES), (300, 90 << 20))

    def test_the_size_cap_is_passed_to_ffmpeg_and_an_oversized_file_is_dropped(self):
        with mock.patch.dict(os.environ, {"FAKE_MODE": "big"}):
            r = self.rec(max_bytes=1000)
            self.assertTrue(r.start())
            res = r.stop()
        self.assertEqual(self.argv()[self.argv().index("-fs") + 1], "1000")
        self.assertFalse(res.ok)
        self.assertIn("larger", res.reason)
        self.assertEqual(self.leftovers(), [])

    def test_an_empty_file_is_not_a_video(self):
        with mock.patch.dict(os.environ, {"FAKE_MODE": "empty"}):
            r = self.rec()
            self.assertTrue(r.start())
            res = r.stop()
        self.assertFalse(res.ok)
        self.assertEqual(self.leftovers(), [])

    def test_region_comes_from_the_window_finder_then_the_fixed_fallback(self):
        r = self.rec(region=None, locate=lambda: (5, 6, 801, 601))
        self.assertTrue(r.start())
        r.stop()
        a = self.argv()
        self.assertEqual((a[a.index("-video_size") + 1], a[a.index("-i") + 1]), ("800x600", ":9+5,6"))
        r = self.rec(region=None, locate=lambda: None, fallback_region=(1, 2, 640, 360))
        self.assertTrue(r.start())
        r.stop()
        a = self.argv()
        self.assertEqual((a[a.index("-video_size") + 1], a[a.index("-i") + 1]), ("640x360", ":9+1,2"))

    def test_abort_kills_ffmpeg_and_removes_everything(self):
        r = self.rec()
        self.assertTrue(r.start())
        proc = r._proc
        r.abort()
        self.assertIsNotNone(proc.poll())
        self.assertEqual(self.leftovers(), [])
        r.abort()                                                     # idempotent

    def test_stop_without_start_is_harmless(self):
        self.assertFalse(self.rec().stop().ok)


if __name__ == "__main__":
    unittest.main()


class RetimeTest(unittest.TestCase):
    def test_a_failed_retime_keeps_the_original_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "video.mp4")
            with open(path, "wb") as f:
                f.write(b"not really a video")
            rec = record.Recorder(path, ffmpeg=os.path.join(d, "no-such-ffmpeg"))
            self.assertFalse(rec.retime(1.7))
            self.assertEqual(open(path, "rb").read(), b"not really a video")
            self.assertEqual(os.listdir(d), ["video.mp4"])


class HdTest(unittest.TestCase):
    def test_hd_has_a_bigger_budget_and_a_worst_case_that_fits(self):
        rec = record.Recorder("/tmp/x.mp4", hd=True)
        self.assertEqual(rec.max_bytes, record.HD_MAX_BYTES)
        self.assertEqual(record.Recorder("/tmp/x.mp4").max_bytes, record.MAX_BYTES)
        for args in (record.HD_X264, record.HD_NVENC):
            rate, buf = (int(args[args.index(k) + 1][:-1]) for k in ("-maxrate", "-bufsize"))
            self.assertLess((rate * (record.MAX_SECONDS + record.SAFETY_SECONDS) + buf) * 1e6 / 8, record.HD_MAX_BYTES)
