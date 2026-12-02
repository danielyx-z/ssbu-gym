"""The hosted runner: safe submit, worker, caps, retention, HTTP, client.  No game, no ffmpeg, no display:
the game, the recorder and the clock are fakes; submissions run in the real sandbox where noted."""
import contextlib
import fcntl
import http.client
import io
import json
import os
import shutil
import socket
import tempfile
import textwrap
import threading
import time
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

from ssbu_gym import arena, duel as duel_mod, participant, record, runner, runner_client, sandbox, server, submission

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STARTER = os.path.join(ROOT, "example_submissions", "bot_starter")
OK, WHY = sandbox.available()
NEEDS_SANDBOX = unittest.skipUnless(OK, f"sandbox unavailable: {WHY}")
GOOD = {"format": "ssbu-submission-v1", "name": "t", "version": "1", "entry": "policy:Policy"}
HEAD = "import numpy as np\nZ = {'buttons': [0] * 12, 'stick': (0, 0), 'cstick': (0, 0)}\n"
VIDEO = bytes(range(256)) * 40                      # what the fake recorder "records"
TOKEN_A, TOKEN_B = "token-aaaaaaaaaaaaaaaa", "token-bbbbbbbbbbbbbbbb"


def zip_bytes(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def policy_zip(code: str, manifest: dict | None = None, version: str = "1") -> bytes:
    return zip_bytes({"submission.json": json.dumps(manifest or dict(GOOD, version=version)),
                      "policy.py": HEAD + textwrap.dedent(code)})


def starter_zip(tmp: str) -> str:
    with contextlib.redirect_stdout(io.StringIO()):
        return participant.pack(STARTER, os.path.join(tmp, "starter.zip"))


class FakeClock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


# -- fakes ----------------------------------------------------------------------------------------
class PolicyDuel:
    """One episode: the real (sandboxed) policy is asked for a decision each step; the clock may advance."""

    def __init__(self, game, players):
        self.game, self.players, self.steps = game, players, 0
        self.scores = [duel_mod.Score(dealt=10.0, taken=4.0), duel_mod.Score(dealt=4.0, taken=10.0)]
        self.late_decisions = [0, 0]
        rig = game.rig
        self.cost = rig.costs[min(rig.duels_made, len(rig.costs) - 1)]
        rig.duels_made += 1

    def reset(self, seed=None):
        rig = self.game.rig
        if rig.reset_failures:
            rig.reset_failures -= 1
            raise TimeoutError("game stalled in /home/someone/game.log")
        try:                                               # as Duel.reset does
            self.players[0].reset()
        except Exception as exc:                           # noqa: BLE001
            raise duel_mod.PolicyFault(0, f"reset() failed: {type(exc).__name__}: {exc}") from exc
        return None, {}

    def step(self):
        g = self.game
        if g.block_steps:
            g.stopped.wait(30)
            raise RuntimeError("the game was stopped")
        self.steps += 1
        if g.rig.fake_clock is not None:
            g.rig.fake_clock.t += self.cost
        state = dict(submission.synthetic_states(1)[0], frame=100_000)
        try:
            self.players[0].act(state)
        except Exception as exc:                           # noqa: BLE001
            raise duel_mod.PolicyFault(0, f"act() failed: {type(exc).__name__}: {exc}") from exc
        return SimpleNamespace(terminated=False, truncated=self.steps >= g.rig.length, end_reason="max_steps")

    def close(self):
        pass


class FakeGame:
    def __init__(self, rig):
        self.rig, self.stopped = rig, threading.Event()
        self.started = False
        self.block_steps = rig.block_steps

    def start(self, **kw):
        if self.rig.fail_start:
            raise RuntimeError(self.rig.fail_start)
        if self.rig.block_start:
            self.stopped.wait(30)
            raise RuntimeError("stopped while starting")
        self.started = True

    def make_duel(self, players, max_steps=None):
        return PolicyDuel(self, players)

    def stop(self):
        self.stopped.set()


class FakeRecorder:
    def __init__(self, rig, path):
        self.rig, self.path, self.reason, self.aborted = rig, path, "", False

    def start(self):
        if self.rig.rec_start_fails:
            self.reason = "ffmpeg is not installed"
            return False
        return True

    def retime(self, factor):
        self.rig.retimed = factor
        return False                                    # the fake game takes no time: keep the length as it is

    def stop(self):
        if self.rig.rec_stop_raises:
            raise RuntimeError("recorder exploded")
        with open(self.path, "wb") as f:
            f.write(VIDEO)
        return record.RecordResult(True, "", self.path, len(VIDEO), "libx264", 60.0, True)

    def abort(self):
        self.aborted = True


class Rig:
    """A Service on a temp spool with fake game/recorder and (by default) the real sandboxed validator."""

    def __init__(self, test, clock=None, wall=None, **cfg):
        self.dir = tempfile.mkdtemp()
        test.addCleanup(shutil.rmtree, self.dir, True)
        cfg.setdefault("episodes", 2)
        cfg.setdefault("steps", 20)
        self.cfg = runner.Config(spool=os.path.join(self.dir, "spool"), lock_path=os.path.join(self.dir, "lock"),
                                 lock_poll=0.02, **cfg)
        self.fake_clock = clock
        self.length, self.costs, self.duels_made, self.reset_failures = cfg["steps"], [0.0], 0, 0
        self.block_start = self.block_steps = self.rec_start_fails = self.rec_stop_raises = False
        self.fail_start = None
        self.games, self.recorders, self.policies = [], [], []
        real = runner.default_backends(self.cfg)
        self.validate = real.validate
        be = runner.Backends(validate=lambda p: self.validate(p), make_policy=self._policy,
                             make_game=self._game, make_recorder=self._recorder)
        self.svc = runner.Service(self.cfg, be, clock=clock or time.monotonic, wall=wall or time.time)
        test.addCleanup(self.svc.stop)

    def _policy(self, directory):
        p = sandbox.SandboxedPolicy(directory, call_timeout=1.0)
        self.policies.append(p)
        return p

    def _game(self, matchstr):
        self.matchstr = matchstr
        self.games.append(FakeGame(self))
        return self.games[-1]

    def _recorder(self, path):
        self.recorders.append(FakeRecorder(self, path))
        return self.recorders[-1]

    def post(self, data: bytes, client="ip:1.2.3.4"):
        tmp = os.path.join(self.svc.incoming, "up-%d" % time.monotonic_ns())
        with open(tmp, "wb") as f:
            f.write(data)
        import hashlib
        with self.svc.uploading(client) as dup:
            assert dup is None
            return self.svc.submit(client, tmp, hashlib.sha256(data).hexdigest(), len(data))

    def wait(self, job, timeout=60.0, until=runner.TERMINAL):
        t = time.monotonic()
        while job.status not in until:
            if time.monotonic() - t > timeout:
                raise AssertionError(f"job still {job.status}: {job.message}")
            time.sleep(0.02)
        return job

    def result(self, job):
        with open(self.svc.path(job.id, "result.json")) as f:
            return json.load(f)


# -- the safe-submit checks -----------------------------------------------------------------------
class ZipCheckTest(unittest.TestCase):
    def check(self, data: bytes):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "x.zip")
        open(p, "wb").write(data)
        return runner.check_zip(p)

    def test_a_real_submission_passes(self):
        self.assertIsNone(self.check(policy_zip("class Policy: pass\n")))

    def test_hostile_zips_are_refused_from_the_central_directory_alone(self):
        bomb = zip_bytes({"submission.json": "{}", "junk.bin": b"\0" * ((submission.MAX_SIZE_MB + 1) << 20)})
        self.assertLess(len(bomb), 5_000_000)
        many = zip_bytes({f"f{i}.txt": "" for i in range(submission.MAX_FILES + 1)})
        cases = {"not a zip": b"hello, this is not a zip file", "empty": b"", "truncated": policy_zip("x=1")[:40],
                 "declared size": bomb, "entry count": many,
                 "dotdot": zip_bytes({"../evil.py": "x"}), "nested dotdot": zip_bytes({"a/../../evil.py": "x"}),
                 "absolute": zip_bytes({"/etc/cron.d/x": "x"}), "backslash": zip_bytes({"..\\evil.py": "x"})}
        for name, data in cases.items():
            with self.subTest(name):
                self.assertIsInstance(self.check(data), str)

    def test_messages_do_not_contain_server_paths(self):
        why = self.check(b"not a zip")
        self.assertNotIn("/tmp", why)


# -- admission ------------------------------------------------------------------------------------
@NEEDS_SANDBOX
class AdmissionTest(unittest.TestCase):
    def rig(self, **kw):
        return Rig(self, **kw)

    def test_ids_are_random_and_every_path_comes_from_the_id(self):
        r = self.rig()
        a, _ = r.post(policy_zip("x=1", version="1"), "ip:a")
        b, _ = r.post(policy_zip("x=2", version="2"), "ip:b")
        self.assertNotEqual(a.id, b.id)
        self.assertTrue(runner.JOB_ID.fullmatch(a.id))
        self.assertTrue(r.svc.path(a.id, "submission.zip").startswith(r.svc.jobs_dir + os.sep + a.id))
        for bad in ("../x", "..", "a/b", a.id + "/../..", "", "x" * 200, a.id[:-1] + "\0"):
            with self.subTest(bad):
                with self.assertRaises(ValueError):
                    r.svc.path(bad, "job.json")
                self.assertIsNone(r.svc.get(bad, "ip:a"))
        with self.assertRaises(ValueError):
            r.svc.path(a.id, "../../etc/passwd")

    def test_a_job_belongs_to_its_client(self):
        r = self.rig()
        a, _ = r.post(policy_zip("x=1"), "ip:a")
        self.assertIs(r.svc.get(a.id, "ip:a"), a)
        self.assertIsNone(r.svc.get(a.id, "ip:b"))

    def test_the_same_zip_from_the_same_client_is_the_same_job(self):
        r = self.rig()
        data = policy_zip("x=1")
        a, created = r.post(data, "ip:a")
        self.assertTrue(created)
        with r.svc.uploading("ip:a", a.sha256) as dup:         # the client's hint: nothing to upload
            self.assertIs(dup, a)
        tmp = os.path.join(r.svc.incoming, "again")
        open(tmp, "wb").write(data)
        with r.svc.uploading("ip:b") as dup:                   # another client: its own job
            self.assertIsNone(dup)
            b, created_b = r.svc.submit("ip:b", tmp, a.sha256, len(data))
        self.assertTrue(created_b)
        self.assertNotEqual(a.id, b.id)

    def test_one_active_job_per_client_and_a_clear_429(self):
        r = self.rig()
        a, _ = r.post(policy_zip("x=1", version="1"), "ip:a")
        with self.assertRaises(runner.Rejected) as cm:
            r.post(policy_zip("x=2", version="2"), "ip:a")
        self.assertEqual(cm.exception.code, 429)
        self.assertIn(a.id, cm.exception.message)
        r.post(policy_zip("x=3", version="3"), "ip:b")        # someone else is fine

    def test_the_queue_is_capped(self):
        r = self.rig(max_queue=3)
        for i in range(3):
            r.post(policy_zip(f"x={i}", version=str(i)), f"ip:{i}")
        with self.assertRaises(runner.Rejected) as cm:
            r.post(policy_zip("x=9", version="9"), "ip:new")
        self.assertEqual(cm.exception.code, 429)
        self.assertIn("queue is full", cm.exception.message)

    def test_concurrent_uploads_of_one_client_are_counted(self):
        r = self.rig()
        with r.svc.uploading("ip:a"):
            with self.assertRaises(runner.Rejected):
                with r.svc.uploading("ip:a"):
                    pass
        with r.svc.uploading("ip:a"):                          # the slot is free again
            pass

    def test_submissions_per_hour_are_limited(self):
        wall = FakeClock(1_000_000.0)
        r = self.rig(wall=wall, per_client_per_hour=2, per_client_active=5)
        r.post(policy_zip("x=1", version="1"), "ip:a")
        r.post(policy_zip("x=2", version="2"), "ip:a")
        with self.assertRaises(runner.Rejected) as cm:
            r.post(policy_zip("x=3", version="3"), "ip:a")
        self.assertIn("per hour", cm.exception.message)
        wall.t += 3601
        r.post(policy_zip("x=3", version="3"), "ip:a")

    def test_failed_logins_are_throttled(self):
        r = self.rig()
        self.assertEqual([r.svc.auth_failed("9.9.9.9") for _ in range(11)], [False] * 10 + [True])
        self.assertFalse(r.svc.auth_failed("8.8.8.8"))

    def test_a_bad_zip_creates_no_job_and_leaves_no_file(self):
        r = self.rig()
        with self.assertRaises(runner.Rejected) as cm:
            r.post(b"not a zip")
        self.assertEqual(cm.exception.code, 400)
        self.assertEqual(os.listdir(r.svc.jobs_dir), [])

    def test_the_service_refuses_to_start_without_a_sandbox(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch("ssbu_gym.sandbox.available", return_value=(False, "no landlock")):
            with self.assertRaises(runner.RunnerError) as cm:
                runner.Service(runner.Config(spool=d))
        self.assertIn("will not run untrusted code", str(cm.exception))

    def test_config_is_validated(self):
        for kw in ({"opponent": "cpu:12"}, {"opponent": "mario"}, {"episodes": 0}, {"max_match_seconds": 0}):
            with self.subTest(**kw), self.assertRaises(runner.RunnerError):
                runner.Config(**kw)

    def test_defaults_fit_the_three_stock_three_minute_rules(self):
        from ssbu_gym import rules
        c = runner.Config(spool=tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, c.spool, True)
        self.assertEqual((c.episodes, c.steps, c.max_match_seconds, c.job_timeout, c.max_video_seconds),
                         (1, rules.GAME_STEPS, 300.0, 600.0, 180.0))
        full_game = rules.GAME_STEPS / 90.0 + 3.0               # ~90 decisions/s at speed 4, plus the reset
        self.assertGreaterEqual(c.max_match_seconds, c.episodes * full_game * 1.4)   # the full games, with slack
        self.assertGreaterEqual(c.job_timeout, c.startup_timeout + c.max_match_seconds)


# -- the worker -----------------------------------------------------------------------------------
@NEEDS_SANDBOX
class WorkerTest(unittest.TestCase):
    def run_job(self, rig, data, client="ip:a", timeout=60.0):
        rig.svc.start()
        job, _ = rig.post(data, client)
        return rig.wait(job, timeout)

    def test_a_good_bot_plays_and_gets_a_result_and_a_video(self):
        r = Rig(self)
        job = self.run_job(r, open(starter_zip(r.dir), "rb").read())
        self.assertEqual(job.status, "done", job.message)
        res = r.result(job)
        self.assertEqual(res["format"], arena.RESULT_FORMAT)
        self.assertEqual(res["hosted"], {"job": job.id, "sha256": job.sha256, "time_capped": False, "video": True,
                                         "video_reason": "", "video_seconds": 60.0,
                                         "video_truncated": True, "max_match_seconds": 300.0})
        self.assertGreater(r.retimed, 0)
        self.assertTrue(res["complete"])
        self.assertEqual(res["summary"]["faults"], {"a": 0, "b": 0})
        self.assertFalse(res["rankable"])
        self.assertEqual(res["summary"]["episodes"], 2)
        self.assertEqual(open(r.svc.path(job.id, "video.mp4"), "rb").read(), VIDEO)
        self.assertEqual(r.matchstr.count("cpu=7"), 1)
        self.assertIn("first 60 s of the match", job.message)
        view = r.svc.view(job)
        self.assertTrue(view["result"] and view["video"])
        blob = json.dumps(res) + json.dumps(view)
        self.assertNotIn(r.dir, blob)                          # no server paths in anything a client sees
        self.assertTrue(all(g.stopped.is_set() for g in r.games))
        self.assertTrue(all(p.proc.poll() is not None for p in r.policies))   # no sandbox process left
        self.assertIn("done:", open(r.svc.path(job.id, "log.txt")).read())

    def test_an_invalid_bot_is_rejected_with_the_readable_message_and_never_plays(self):
        r = Rig(self)
        job = self.run_job(r, policy_zip("import torch\nclass Policy:\n    def reset(self): pass\n"
                                         "    def act(self, s): return 1 / 0\n"))
        self.assertEqual(job.status, "rejected")
        self.assertIn("ERROR", job.message)
        self.assertIn("torch", job.message)
        self.assertNotIn("/tmp", job.message)
        self.assertEqual(r.games, [])

    def test_bots_that_pass_the_check_and_misbehave_in_the_match_fault_without_hurting_the_host(self):
        bodies = {
            "raises": "raise ValueError('boom')",
            "hangs": "while True: pass",
            "exits": "import os; os._exit(3)",
            "prints 100 MB": "print('x' * 100_000_000); return Z",
            "stderr 100 MB, no newline": "import sys; sys.stderr.write('x' * 100_000_000); return Z",
            "100 MB reply": "return dict(Z, junk='x' * 100_000_000)",
        }
        for name, body in bodies.items():
            with self.subTest(name):
                r = Rig(self, episodes=2, steps=3)
                code = (f"class Policy:\n    def reset(self): pass\n    def act(self, s):\n"
                        f"        if s['frame'] > 10000:\n            {body.replace('; ', chr(10) + '            ')}\n"
                        f"        return Z\n")
                job = self.run_job(r, zip_bytes({"submission.json": json.dumps(GOOD),
                                                 "policy.py": HEAD + code}))
                self.assertEqual(job.status, "done", job.message)
                res = r.result(job)
                if name.startswith(("prints", "stderr")):
                    self.assertEqual(res["summary"]["faults"]["a"], 0, "noise alone is not a fault")
                else:
                    self.assertEqual(res["summary"]["faults"]["a"], 2)
                    self.assertTrue(all(e["fault"] == "a" for e in res["episodes"]))
                self.assertTrue(res["complete"])
                self.assertFalse(res["time_capped"])
                self.assertNotIn(r.dir, json.dumps(res))
                self.assertTrue(all(p.proc.poll() is not None for p in r.policies))

    def test_a_worker_crash_fails_that_job_and_the_queue_goes_on(self):
        r = Rig(self)
        real, calls = r.validate, []

        def flaky(path):
            calls.append(path)
            if len(calls) == 1:
                raise RuntimeError("validator blew up at /srv/secret/path")
            return real(path)
        r.validate = flaky
        data = open(starter_zip(r.dir), "rb").read()
        a, _ = r.post(data, "ip:a")
        b, _ = r.post(policy_zip("class Policy:\n    def reset(self): pass\n    def act(self, s): return Z\n"), "ip:b")
        r.svc.start()
        r.wait(a)
        r.wait(b)
        self.assertEqual(a.status, "failed")
        self.assertEqual(a.message, runner.INFRA)
        self.assertNotIn("secret", a.message)
        self.assertEqual(b.status, "done", b.message)

    def test_a_game_that_cannot_start_is_an_infrastructure_failure(self):
        r = Rig(self)
        r.fail_start = "boom in /home/someone/ssbu-recomp"
        job = self.run_job(r, open(starter_zip(r.dir), "rb").read())
        self.assertEqual((job.status, job.message), ("failed", runner.INFRA))
        self.assertFalse(job.has_result)

    def test_a_game_failure_mid_match_replays_the_episode_on_a_restarted_game(self):
        r = Rig(self, episodes=1)
        r.reset_failures = 1
        job = self.run_job(r, open(starter_zip(r.dir), "rb").read())
        self.assertEqual(job.status, "done", job.message)
        res = r.result(job)
        self.assertEqual(len(r.games), 2)
        self.assertEqual(res["infra_errors"], ["game problem 1"])
        self.assertNotIn("someone", json.dumps(res))
        self.assertTrue(res["complete"])

    def test_all_episodes_void_is_failed_not_done(self):
        r = Rig(self, episodes=3)
        r.reset_failures = 99
        job = self.run_job(r, open(starter_zip(r.dir), "rb").read())
        self.assertEqual(job.status, "failed")
        self.assertIn("not your bot's fault", job.message)

    def test_a_game_start_that_hangs_is_killed_at_the_startup_timeout(self):
        r = Rig(self, startup_timeout=0.4)
        r.block_start = True
        t = time.monotonic()
        job = self.run_job(r, open(starter_zip(r.dir), "rb").read())
        self.assertEqual(job.status, "failed")
        self.assertIn("did not start within", job.message)
        self.assertIn("not your bot's fault", job.message)
        self.assertLess(time.monotonic() - t, 20)
        self.assertTrue(r.games[0].stopped.is_set())            # the game was told to stop (its children killed)
        self.assertTrue(all(p.proc.poll() is not None for p in r.policies))

    def test_the_job_cap_kills_a_wedged_match_and_the_next_job_runs(self):
        r = Rig(self, job_timeout=1.0)
        r.block_steps = True
        r.svc.start()
        a, _ = r.post(open(starter_zip(r.dir), "rb").read(), "ip:a")
        r.wait(a)
        self.assertEqual(a.status, "failed")
        self.assertIn("exceeded its 1 s limit", a.message)
        self.assertTrue(r.recorders[0].aborted)
        self.assertTrue(r.games[0].stopped.is_set())
        r.block_steps = False
        b, _ = r.post(policy_zip("class Policy:\n    def reset(self): pass\n    def act(self, s): return Z\n"), "ip:b")
        self.assertEqual(r.wait(b).status, "done", b.message)

    def test_the_game_lock_is_respected_and_the_wait_is_reported(self):
        r = Rig(self)
        fd = os.open(r.cfg.lock_path, os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX)                          # someone else's training job
        self.addCleanup(os.close, fd)
        r.svc.start()
        job, _ = r.post(open(starter_zip(r.dir), "rb").read())
        t = time.monotonic()
        while job.message != "queued (waiting for the game)":
            self.assertLess(time.monotonic() - t, 30, job.message)
            time.sleep(0.02)
        self.assertEqual(job.status, "queued")
        time.sleep(0.3)
        self.assertEqual((job.status, r.games), ("queued", []))   # nothing started while the lock is held
        fcntl.flock(fd, fcntl.LOCK_UN)
        self.assertEqual(r.wait(job).status, "done", job.message)

    def test_the_lock_wait_has_a_timeout(self):
        r = Rig(self, lock_wait_seconds=0.3)
        fd = os.open(r.cfg.lock_path, os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.addCleanup(os.close, fd)
        job = self.run_job(r, open(starter_zip(r.dir), "rb").read())
        self.assertEqual(job.status, "failed")
        self.assertIn("busy", job.message)

    def test_the_three_minute_cap_with_a_fake_clock_does_not_blame_the_bot(self):
        clock = FakeClock()
        r = Rig(self, clock=clock, episodes=10, steps=100, max_match_seconds=180.0)
        r.costs = [0.2, 0.2, 5.0]                               # 20 s, 20 s, then 5 s a step
        job = self.run_job(r, open(starter_zip(r.dir), "rb").read())
        self.assertEqual(job.status, "done", job.message)
        res = r.result(job)
        last = res["episodes"][-1]
        self.assertEqual((last["end_reason"], last["time_capped"], last["fault"], last["void"]),
                         ("time_capped", True, None, False))
        self.assertEqual(len(res["episodes"]), 3)
        self.assertEqual(res["summary"]["faults"], {"a": 0, "b": 0})
        self.assertTrue(res["time_capped"] and res["hosted"]["time_capped"])
        self.assertFalse(res["complete"])
        self.assertFalse(res["rankable"])
        self.assertIn("time-capped", res["note"])
        self.assertIn("not rankable, dev feedback only", job.message)
        self.assertAlmostEqual(clock.t, 180.0)                        # stopped exactly at the deadline
        self.assertTrue(res["hosted"]["video"])                 # the video of what was played is still kept

    def test_an_episode_that_cannot_finish_before_the_cap_is_not_started(self):
        r = Rig(self, clock=FakeClock(), episodes=10, steps=100, max_match_seconds=180.0)
        r.costs = [1.0]                                         # 100 s per episode
        job = self.run_job(r, open(starter_zip(r.dir), "rb").read())
        res = r.result(job)
        self.assertEqual(len(res["episodes"]), 1)
        self.assertTrue(res["time_capped"])
        self.assertFalse(res["episodes"][0]["time_capped"])

    def test_video_problems_never_fail_the_job(self):
        cases = {"start fails": dict(rec_start_fails=True), "stop raises": dict(rec_stop_raises=True)}
        for name, flags in cases.items():
            with self.subTest(name):
                r = Rig(self)
                for k, v in flags.items():
                    setattr(r, k, v)
                job = self.run_job(r, open(starter_zip(r.dir), "rb").read())
                self.assertEqual(job.status, "done", job.message)
                res = r.result(job)
                self.assertFalse(res["hosted"]["video"])
                self.assertTrue(res["hosted"]["video_reason"])
                self.assertFalse(job.has_video)
                self.assertTrue(res["complete"])
        r = Rig(self, record_video=False)
        job = self.run_job(r, open(starter_zip(r.dir), "rb").read())
        self.assertEqual(r.recorders, [])
        self.assertIn("switched off", r.result(job)["hosted"]["video_reason"])

    def test_positions_count_the_jobs_ahead(self):
        r = Rig(self)
        a, _ = r.post(policy_zip("x=1", version="1"), "ip:a")
        b, _ = r.post(policy_zip("x=2", version="2"), "ip:b")
        self.assertEqual((r.svc.view(a)["position"], r.svc.view(b)["position"]), (0, 1))

    def test_jobs_survive_a_restart_and_unfinished_runs_are_failed(self):
        r = Rig(self)
        job = self.run_job(r, open(starter_zip(r.dir), "rb").read())
        r.svc.stop()
        mid, _ = r.post(policy_zip("x=1", version="7"), "ip:z")
        r.svc._set(mid, "running", "starting the game")
        again = runner.Service(r.cfg, r.svc.backends)
        got = again.get(job.id, "ip:a")
        self.assertEqual(got.status, "done")
        self.assertTrue(got.has_result)
        self.assertEqual(again.get(mid.id, "ip:z").status, "failed")
        self.assertIn("restarted", again.get(mid.id, "ip:z").message)


# -- retention ------------------------------------------------------------------------------------
@NEEDS_SANDBOX
class RetentionTest(unittest.TestCase):
    def test_old_finished_jobs_and_stray_files_are_deleted_and_live_ones_kept(self):
        wall = FakeClock(1_000_000.0)
        r = Rig(self, wall=wall, keep_hours=48, per_client_active=9)
        old, _ = r.post(policy_zip("x=1", version="1"), "ip:a")
        waiting, _ = r.post(policy_zip("x=2", version="2"), "ip:a")
        r.svc._set(old, "done", "ok")                           # finished now
        wall.t += 47 * 3600
        self.assertEqual(r.svc.cleanup(), 0)
        wall.t += 2 * 3600                                      # 49 h after it finished
        stray = os.path.join(r.svc.jobs_dir, "x" * 22)
        os.makedirs(stray)
        os.utime(stray, (wall.t - 7200, wall.t - 7200))
        leftover = os.path.join(r.svc.incoming, "abandoned")
        open(leftover, "w").write("x")
        os.utime(leftover, (wall.t - 7200, wall.t - 7200))
        self.assertEqual(r.svc.cleanup(), 1)
        self.assertIsNone(r.svc.get(old.id, "ip:a"))
        self.assertFalse(os.path.exists(os.path.join(r.svc.jobs_dir, old.id)))
        self.assertTrue(os.path.exists(os.path.join(r.svc.jobs_dir, waiting.id)))   # still queued: kept
        self.assertFalse(os.path.exists(stray))
        self.assertFalse(os.path.exists(leftover))


@NEEDS_SANDBOX
class SpoolBudgetTest(unittest.TestCase):
    def test_the_oldest_finished_jobs_go_first_and_live_ones_are_never_deleted(self):
        wall = FakeClock(1_000_000.0)
        r = Rig(self, wall=wall, per_client_active=9, max_spool_bytes=10_000)
        jobs = []
        for i in range(4):
            j, _ = r.post(policy_zip(f"x={i}", version=str(i)), f"ip:{i}")
            open(r.svc.path(j.id, "video.mp4"), "wb").write(b"v" * 4000)
            jobs.append(j)
        for j in jobs[:3]:                                    # finished at increasing times; the 4th stays queued
            wall.t += 10
            r.svc._set(j, "done", "ok")
        self.assertGreater(r.svc._spool_bytes(), 16_000)
        r.svc.cleanup()
        alive = [os.path.isdir(os.path.join(r.svc.jobs_dir, j.id)) for j in jobs]
        self.assertEqual(alive, [False, False, True, True])    # two oldest dropped: now under 10 kB
        self.assertLessEqual(r.svc._spool_bytes(), 10_000)
        self.assertIsNone(r.svc.get(jobs[0].id, "ip:0"))
        r.svc.cfg.max_spool_bytes = 1                          # nothing left to delete but a queued job
        r.svc.cleanup()
        self.assertTrue(os.path.isdir(os.path.join(r.svc.jobs_dir, jobs[3].id)))
        self.assertFalse(os.path.isdir(os.path.join(r.svc.jobs_dir, jobs[2].id)))


# -- HTTP -----------------------------------------------------------------------------------------
@NEEDS_SANDBOX
class HttpTest(unittest.TestCase):
    TOKENS: list = []

    def up(self, tokens=None, run_worker=False, server_kw=None, **cfg):
        self.rig = Rig(self, **cfg)
        self.svc = self.rig.svc
        if run_worker:
            self.svc.start()
        self.httpd = server.make_server(self.svc, "127.0.0.1", 0, tokens or [], **(server_kw or {}))
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        return self

    def req(self, method, path, body=None, headers=None, token=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = dict(headers or {})
        if token:
            h["Authorization"] = "Bearer " + token
        try:
            conn.request(method, path, body=body, headers=h)
            r = conn.getresponse()
            return r.status, r.headers, r.read()
        finally:
            conn.close()

    def post(self, data, token=None, ctype="application/zip", **headers):
        return self.req("POST", "/submit", data, {"Content-Type": ctype, **headers}, token)

    def raw(self, data: bytes, wait=3.0, shut=False):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=wait)
        try:
            s.sendall(data)
            if shut:
                s.shutdown(socket.SHUT_WR)
            out = b""
            try:
                while True:
                    block = s.recv(65536)
                    if not block:
                        break
                    out += block
            except (socket.timeout, ConnectionResetError):
                pass
            return out
        finally:
            s.close()

    @staticmethod
    def code(resp: bytes) -> int:
        return int(resp.split(b" ", 2)[1]) if resp else 0

    def no_jobs(self):
        self.assertEqual(os.listdir(self.svc.jobs_dir), [])
        t = time.monotonic()
        while os.listdir(self.svc.incoming) and time.monotonic() - t < 3:
            time.sleep(0.05)
        self.assertEqual(os.listdir(self.svc.incoming), [], "an upload left a temp file behind")

    # -- hostile bodies
    def test_an_oversized_declared_length_is_refused_before_any_body_is_read(self):
        self.up(max_upload_bytes=1000)
        head = b"POST /submit HTTP/1.1\r\nHost: x\r\nContent-Type: application/zip\r\nContent-Length: %d\r\n\r\n"
        self.assertEqual(self.code(self.raw(head % 5000, wait=2)), 413)   # no body sent at all
        self.assertEqual(self.code(self.raw(head % (50 << 30), wait=2)), 413)
        self.assertEqual(self.post(b"x" * 5000)[0], 413)
        self.assertEqual(self.code(self.raw(head % 10**30, wait=2)), 400)
        self.no_jobs()

    def test_missing_or_chunked_or_bad_lengths_are_refused(self):
        self.up()
        base = b"POST /submit HTTP/1.1\r\nHost: x\r\nContent-Type: application/zip\r\n"
        self.assertEqual(self.code(self.raw(base + b"\r\n")), 411)
        self.assertEqual(self.code(self.raw(base + b"Transfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n")), 411)
        self.assertEqual(self.code(self.raw(base + b"Transfer-Encoding: chunked\r\nContent-Length: 5\r\n\r\nhello")), 411)
        self.assertEqual(self.code(self.raw(base + b"Content-Length: -5\r\n\r\n")), 400)
        self.assertEqual(self.code(self.raw(base + b"Content-Length: 5\r\nContent-Length: 6\r\n\r\nhello")), 400)
        self.assertEqual(self.code(self.raw(base + b"Content-Length: 0\r\n\r\n")), 400)
        self.no_jobs()

    def test_wrong_content_type_and_wrong_routes(self):
        self.up()
        data = policy_zip("x=1")
        self.assertEqual(self.post(data, ctype="text/html")[0], 415)
        self.assertEqual(self.req("POST", "/jobs", data, {"Content-Type": "application/zip"})[0], 404)
        self.assertEqual(self.req("PUT", "/submit", data)[0], 501)
        self.assertEqual(self.req("DELETE", "/jobs/x")[0], 501)
        self.no_jobs()

    def test_a_truncated_body_is_dropped_and_leaves_nothing(self):
        self.up()
        out = self.raw(b"POST /submit HTTP/1.1\r\nHost: x\r\nContent-Type: application/zip\r\n"
                       b"Content-Length: 1000\r\n\r\n0123456789", shut=True)
        self.assertEqual(out, b"")
        self.no_jobs()
        self.assertEqual(self.req("GET", "/healthz")[0], 200)

    def test_a_stalled_body_is_dropped_by_the_socket_timeout(self):
        self.up(server_kw={"socket_timeout": 0.3})
        t = time.monotonic()
        out = self.raw(b"POST /submit HTTP/1.1\r\nHost: x\r\nContent-Type: application/zip\r\n"
                       b"Content-Length: 1000\r\n\r\n0123456789", wait=5)     # then silence
        self.assertLess(time.monotonic() - t, 4)
        self.assertIn(self.code(out), (0, 408))
        self.no_jobs()

    def test_a_drip_fed_body_hits_the_overall_deadline(self):
        self.up(server_kw={"socket_timeout": 2.0, "body_deadline": 0.5})
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(s.close)
        s.sendall(b"POST /submit HTTP/1.1\r\nHost: x\r\nContent-Type: application/zip\r\nContent-Length: 1000\r\n\r\n")
        t, out = time.monotonic(), b""
        try:
            while time.monotonic() - t < 4 and not out:
                s.sendall(b"x")                                     # a byte every 0.2 s: never idle long enough
                time.sleep(0.2)
                s.settimeout(0.01)
                try:
                    out = s.recv(4096)
                except socket.timeout:
                    pass
        except OSError:
            pass
        self.assertLess(time.monotonic() - t, 3)
        self.assertIn(self.code(out), (0, 408))
        self.no_jobs()

    def test_hostile_zips_over_http_are_400_and_create_no_job(self):
        self.up()
        bomb = zip_bytes({"submission.json": "{}", "junk.bin": b"\0" * ((submission.MAX_SIZE_MB + 1) << 20)})
        for name, data in {"not a zip": b"GIF89a....", "bomb": bomb,
                           "entries": zip_bytes({f"f{i}": "" for i in range(submission.MAX_FILES + 1)}),
                           "traversal": zip_bytes({"../../../tmp/pwned.py": "x"}),
                           "absolute": zip_bytes({"/tmp/pwned.py": "x"})}.items():
            with self.subTest(name):
                status, _, body = self.post(data)
                self.assertEqual(status, 400, body)
                self.assertNotIn(b"/tmp", body)
                self.assertNotIn(b"Traceback", body)
        self.no_jobs()

    # -- ids and info leaks
    def test_guessed_and_malformed_ids_are_404_and_say_the_same_thing(self):
        self.up()
        job, _ = self.rig.post(policy_zip("x=1"), "ip:127.0.0.1")
        replies = set()
        for path in ("/jobs/..%2f..%2fetc%2fpasswd", "/jobs/../../etc/passwd", "/jobs/" + "a" * 22,
                     "/jobs/" + job.id + "/../..", f"/jobs/{job.id}/log.txt", f"/jobs/{job.id}/submission.zip",
                     f"/jobs/{job.id}/video.mp4", f"/jobs/{job.id}/result.json", "/jobs/%00", "/jobs", "/etc/passwd"):
            with self.subTest(path):
                status, _, body = self.req("GET", path)
                self.assertEqual(status, 404)
                replies.add(body)
        self.assertEqual(replies, {b'{"error": "not found"}'})
        self.assertEqual(self.req("GET", f"/jobs/{job.id}")[0], 200)

    def test_errors_never_contain_paths_or_tracebacks(self):
        self.up()
        with mock.patch.object(runner.Service, "view", side_effect=RuntimeError("secret /srv/x")):
            job, _ = self.rig.post(policy_zip("x=1"), "ip:127.0.0.1")
            status, _, body = self.req("GET", f"/jobs/{job.id}")
        self.assertEqual((status, json.loads(body)), (500, {"error": "internal error"}))

    # -- tokens
    def test_tokens_are_required_checked_and_scope_jobs_to_their_owner(self):
        self.up(tokens=[TOKEN_A, TOKEN_B])
        data = policy_zip("x=1")
        status, headers, _ = self.post(data)
        self.assertEqual((status, headers["WWW-Authenticate"]), (401, "Bearer"))
        self.assertEqual(self.post(data, token="nope")[0], 401)
        self.assertEqual(self.post(data, token=TOKEN_A[:-1])[0], 401)
        self.assertEqual(self.req("GET", "/jobs/" + "a" * 22)[0], 401)
        status, _, body = self.post(data, token=TOKEN_A)
        self.assertEqual(status, 202, body)
        job = json.loads(body)["job"]
        self.assertEqual(self.req("GET", f"/jobs/{job}", token=TOKEN_A)[0], 200)
        self.assertEqual(self.req("GET", f"/jobs/{job}", token=TOKEN_B)[0], 404)   # not yours: like unknown
        self.assertEqual(self.req("GET", "/healthz")[0], 200)                       # health needs no token
        self.assertNotIn(TOKEN_A.encode(), json.dumps(self.svc.get(job, "t:" + __import__("hashlib")
                         .sha256(TOKEN_A.encode()).hexdigest()[:16]).__dict__).encode())   # only a hash is stored

    def test_repeated_bad_tokens_get_429(self):
        self.up(tokens=[TOKEN_A])
        codes = [self.req("GET", "/jobs/" + "a" * 22, token="x" * 20)[0] for _ in range(12)]
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10:], [429, 429])

    def test_behind_a_trusted_proxy_one_attacker_does_not_lock_out_the_others(self):
        self.up(tokens=[TOKEN_A], server_kw={"trusted_proxies": ["127.0.0.0/8"]})
        bad = [self.req("GET", "/jobs/" + "a" * 22, token="x" * 20,
                        headers={"X-Forwarded-For": "203.0.113.9"})[0] for _ in range(12)]
        self.assertEqual(bad[10:], [429, 429])                       # the attacker is locked out ...
        other = self.req("GET", "/jobs/" + "a" * 22, token="y" * 20, headers={"X-Forwarded-For": "198.51.100.4"})[0]
        self.assertEqual(other, 401)                                 # ... another address is not
        good = self.req("GET", "/jobs/" + "a" * 22, token=TOKEN_A, headers={"X-Forwarded-For": "203.0.113.9"})[0]
        self.assertEqual(good, 404)                                  # and a valid token still works from the locked address?
        # a client's own X-Forwarded-For is only believed from a trusted peer; the proxy appends the real address
        spoof = self.req("GET", "/jobs/" + "a" * 22, token="z" * 20,
                         headers={"X-Forwarded-For": "1.2.3.4, 198.51.100.4"})[0]
        self.assertEqual(spoof, 401)

    def test_the_contestant_picks_the_cpu_opponent(self):
        self.up()
        z = policy_zip("x=1", version="1")
        hdr = {"Content-Type": "application/zip"}
        for bad in ("cpu:0", "cpu:10:mario", "cpu:5:notafighter", "bot:5", "cpu:5:Mario", "cpu:5:mario; rm"):
            status, _, body = self.req("POST", "/submit", z, {**hdr, "X-Opponent": bad})
            self.assertEqual(status, 400, bad)
        status, _, body = self.req("POST", "/submit", z, {**hdr, "X-Opponent": "cpu:5:mario"})
        self.assertEqual(status, 202)
        job = json.loads(body)["id"]
        self.assertEqual(self.svc._jobs[job].opponent, "cpu:5:mario")
        # the same bytes with the same opponent are the same job (the hash hint avoids a second upload) ...
        import hashlib
        h = {**hdr, "X-Content-SHA256": hashlib.sha256(z).hexdigest(), "X-Opponent": "cpu:5:mario"}
        again = json.loads(self.req("POST", "/submit", z, h)[2])["id"]
        self.assertEqual(again, job)
        # ... with another opponent they are not: the one-active-job rule answers instead of the old job
        self.assertEqual(self.req("POST", "/submit", z, {**h, "X-Opponent": "cpu:9"})[0], 429)

    def test_x_forwarded_for_is_ignored_without_a_trusted_proxy(self):
        self.up(tokens=[TOKEN_A])
        codes = [self.req("GET", "/jobs/" + "a" * 22, token="x" * 20,
                          headers={"X-Forwarded-For": f"10.0.0.{i}"})[0] for i in range(12)]
        self.assertEqual(codes[10:], [429, 429])                    # spoofing the header does not dodge the limit

    # -- limits over http
    def test_rate_limit_duplicate_and_queue_cap_over_http(self):
        self.up()
        a, b = policy_zip("x=1", version="1"), policy_zip("x=2", version="2")
        status, _, body = self.post(a)
        self.assertEqual(status, 202)
        first = json.loads(body)
        self.assertEqual(first["status"], "queued")
        status, headers, body = self.post(b)                        # one job at a time per client
        self.assertEqual(status, 429)
        self.assertIn("already have a job", json.loads(body)["error"])
        self.assertIn("Retry-After", headers)
        import hashlib
        status, _, body = self.post(a, **{"X-Content-SHA256": hashlib.sha256(a).hexdigest()})   # same bytes
        self.assertEqual((status, json.loads(body)["job"], json.loads(body)["duplicate"]), (200, first["job"], True))

    def test_authors_on_one_address_are_told_apart_and_the_same_author_waits(self):
        self.up()                                                   # no tokens: identity is the author the client sends
        zips = [policy_zip(f"x={i}", version=str(i)) for i in range(8)]
        ada = {"X-Author": "Ada", "X-Linkedin": "https://www.linkedin.com/in/ada"}
        self.assertEqual(self.post(zips[0], **ada)[0], 202)
        status, _, body = self.post(zips[1], **{"X-Author": " ada ", "X-Linkedin": ada["X-Linkedin"].upper()})
        self.assertEqual(status, 429)                               # same author, spelling and case aside: one at a time
        self.assertIn("already have a job", json.loads(body)["error"])
        self.assertEqual(self.post(zips[1], **{"X-Author": "Ada", "X-Linkedin": "https://www.linkedin.com/in/other"})[0], 202)
        self.assertEqual(self.post(zips[2], **{"X-Author": "%E5%BC%A0%E4%B8%89"})[0], 202)      # a non-ASCII author, percent-encoded
        for i, name in enumerate(("Bo", "Cy"), 3):
            self.assertEqual(self.post(zips[i], **{"X-Author": name})[0], 202)
        status, _, body = self.post(zips[5], **{"X-Author": "Di"})   # five from one network: the backstop
        self.assertEqual(status, 429)
        self.assertIn("your network", json.loads(body)["error"])

    def test_one_computer_gets_one_job_whatever_author_it_claims(self):
        self.up()
        z = [policy_zip(f"x={i}", version=str(i)) for i in range(4)]
        mine, other = "a" * 32, "b" * 32
        self.assertEqual(self.post(z[0], **{"X-Author": "Ada", "X-Device": mine})[0], 202)
        status, _, body = self.post(z[1], **{"X-Author": "Someone else", "X-Device": mine})   # a new name, the same computer
        self.assertEqual(status, 429)
        self.assertIn("this computer", json.loads(body)["error"])
        self.assertEqual(self.post(z[1], **{"X-Author": "Bo", "X-Device": other})[0], 202)     # another computer, same address
        self.assertEqual(self.post(z[2], **{"X-Author": "Cy", "X-Device": "not hex!"})[0], 202)  # a malformed id is ignored

    def test_hd_is_a_per_job_choice_and_bad_values_are_refused(self):
        self.up()
        status, _, body = self.post(policy_zip("x=1", version="1"), **{"X-Video": "ultra"})
        self.assertEqual(status, 400)
        status, _, body = self.post(policy_zip("x=1", version="1"), **{"X-Video": "hd"})
        self.assertEqual(status, 202)
        self.assertTrue(self.svc._jobs[json.loads(body)["job"]].hd)

    def test_a_shorter_game_can_be_asked_for_up_to_the_full_length(self):
        self.up(steps=5400)
        for bad in ("4", "181", "abc", "-5", "1e3", "0"):
            with self.subTest(bad):
                status, _, body = self.post(policy_zip("x=1", version="1"), **{"X-Seconds": bad})
                self.assertEqual(status, 400)
                self.assertIn("from 5 to 180", json.loads(body)["error"])
        status, _, body = self.post(policy_zip("x=1", version="1"), **{"X-Seconds": "30"})
        self.assertEqual(status, 202)
        self.assertEqual(self.svc._jobs[json.loads(body)["job"]].steps, 900)         # 30 s x 30 decisions

    def test_the_one_game_summary_is_in_stocks(self):
        ep = lambda a_left, b_left: {"void": False, "steps": 900, "end_reason": "stocks",
                                     "a": {"stocks_left": a_left, "kos": 3 - b_left, "deaths": 3 - a_left, "percent": 40.0},
                                     "b": {"stocks_left": b_left, "percent": 12.0}}
        out = {"summary": {"games": {"a": 0, "b": 1, "draws": 0}, "winner": "b", "decided_by": "stocks", "episodes": 1,
                           "a": {"score": 0}, "b": {"score": 0}, "faults": {"a": 0}},
               "episodes": [ep(0, 1)], "episodes_requested": 1, "b": "cpu:9:cloud", "time_capped": False, "complete": True,
               "hosted": {"video": False, "video_truncated": False}}
        text = runner.Service._summary(out)
        self.assertIn("stocks left you 0, cpu:9:cloud 1", text)
        self.assertIn("you took 2, lost 3", text)
        self.assertNotIn("games:", text)

    def test_no_author_falls_back_to_the_address(self):
        self.up()
        self.assertEqual(self.post(policy_zip("x=1", version="1"))[0], 202)
        self.assertEqual(self.post(policy_zip("x=2", version="2"))[0], 429)

    def test_too_many_connections_are_dropped_not_queued(self):
        self.up(server_kw={"max_connections": 2, "socket_timeout": 5.0})
        held = [socket.create_connection(("127.0.0.1", self.port)) for _ in range(2)]
        for s in held:
            self.addCleanup(s.close)
        time.sleep(0.2)
        extra = socket.create_connection(("127.0.0.1", self.port), timeout=3)
        self.addCleanup(extra.close)
        extra.sendall(b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n")
        self.assertEqual(extra.recv(100), b"")                      # closed without an answer

    # -- binding
    def test_public_binding_needs_allow_public_and_a_token_file_is_optional(self):
        for host in ("0.0.0.0", "::", "192.168.1.5", "example.org"):
            with self.subTest(host):
                with self.assertRaises(runner.RunnerError):
                    server.check_bind(host, False, [])
                with self.assertRaises(runner.RunnerError):
                    server.check_bind(host, False, [TOKEN_A])       # tokens, but not allowed
                server.check_bind(host, True, [])                   # allowed: open, limited per address
                server.check_bind(host, True, [TOKEN_A])
        for host in ("127.0.0.1", "::1", "localhost", "127.5.5.5"):
            server.check_bind(host, False, [])
        rig = Rig(self)
        with self.assertRaises(runner.RunnerError):
            server.make_server(rig.svc, "0.0.0.0", 0, [])            # refused before it binds

    def test_token_file_rules(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)

        def load(text):
            p = os.path.join(d, "t")
            open(p, "w").write(text)
            return server.load_tokens(p)
        self.assertEqual(load(f"# comment\n{TOKEN_A}\n\n  {TOKEN_B}  \n"), [TOKEN_A, TOKEN_B])
        for bad in ("", "# only a comment\n", "short\n"):
            with self.assertRaises(runner.RunnerError):
                load(bad)
        with self.assertRaises(runner.RunnerError):
            server.load_tokens(os.path.join(d, "missing"))

    def test_the_serve_command_refuses_a_public_address_without_a_token_file(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = arena.main(["serve", "--host", "0.0.0.0", "--port", "0", "--spool", tempfile.mkdtemp()])
        self.assertEqual(rc, 2)
        self.assertIn("refusing to listen", err.getvalue())

    def test_serve_flags_default_from_the_environment_for_containers(self):
        import argparse
        env = {"SSBU_RUNNER_SPOOL": "/data", "SSBU_RUNNER_LOCK": "/lock/game.lock", "SSBU_RUNNER_HOST": "0.0.0.0",
               "SSBU_RUNNER_PORT": "9001", "SSBU_RUNNER_TOKEN_FILE": "/run/tokens"}
        with mock.patch.dict(os.environ, env):
            ap = argparse.ArgumentParser()
            from ssbu_gym import runner_cli
            runner_cli.add_parsers(ap.add_subparsers(dest="cmd"))
            a = ap.parse_args(["serve"])
            self.assertEqual((a.spool, a.lock, a.host, a.port, a.token_file),
                             ("/data", "/lock/game.lock", "0.0.0.0", 9001, "/run/tokens"))
            self.assertEqual((a.max_video_seconds, a.max_spool_gb, a.max_match_seconds), (180, 5, 300))
            self.assertEqual(ap.parse_args(["serve", "--port", "1"]).port, 1)       # a flag wins

    def test_range_parsing(self):
        pr = server.parse_range
        self.assertIsNone(pr(None, 100))
        self.assertEqual(pr("bytes=0-9", 100), (0, 9))
        self.assertEqual(pr("bytes=90-", 100), (90, 99))
        self.assertEqual(pr("bytes=-10", 100), (90, 99))
        self.assertEqual(pr("bytes=50-5000", 100), (50, 99))
        for bad in ("bytes=100-", "bytes=60-50", "bytes=-0"):
            self.assertIs(pr(bad, 100), False)
        for odd in ("items=1-2", "bytes=0-1,5-6", "bytes=-", "garbage"):
            self.assertIsNone(pr(odd, 100))


# -- the whole stack: server + worker + client -----------------------------------------------------
@NEEDS_SANDBOX
class FullStackTest(unittest.TestCase):
    def up(self, tokens=None, **cfg):
        rig = Rig(self, **cfg)
        rig.svc.start()
        self.rig, self.svc = rig, rig.svc
        self.httpd = server.make_server(rig.svc, "127.0.0.1", 0, tokens or [])
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def submit(self, *a, **kw):
        out = []
        with contextlib.redirect_stdout(io.StringIO()):
            rc = runner_client.submit(*a, say=out.append, **kw)
        return rc, "\n".join(out)

    def test_submit_the_starter_wait_and_download_the_result_and_the_video(self):
        self.up()
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out, True)
        rc, text = self.submit(STARTER, self.url, None, wait_for=True, out=out)
        self.assertEqual(rc, runner_client.EXIT_INCOMPLETE if "TIME-CAPPED" in text else 0, text)
        res = json.load(open(os.path.join(out, "result.json")))
        self.assertEqual(res["format"], arena.RESULT_FORMAT)
        self.assertTrue(res["hosted"]["video"])
        self.assertEqual(res["competitors"]["a"]["name"], "bot_starter")
        self.assertEqual(open(os.path.join(out, "video.mp4"), "rb").read(), VIDEO)
        self.assertIn("game 1:", text)
        self.assertIn("games: you 0", text)
        self.assertIn("video: " + os.path.join(out, "video.mp4"), text)
        self.assertIn("dev feedback only", text)
        self.assertIn("policy faults: 0", text)
        self.assertEqual(sorted(os.listdir(out)), ["result.json", "submit.log", "video.mp4"])
        # the same zip again is the same job (and a cached result), not a second match
        rc2, text2 = self.submit(STARTER, self.url, None, wait_for=True, out=out)
        self.assertIn("already submitted", text2)
        self.assertEqual(len(self.rig.games), 1)

    def test_a_zip_is_sent_as_it_is_and_the_cli_reads_the_environment(self):
        self.up(tokens=[TOKEN_A])
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        z = starter_zip(d)
        out = os.path.join(d, "dl")
        env = {"SSBU_RUNNER_URL": self.url, "SSBU_RUNNER_TOKEN": TOKEN_A}
        buf = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(buf):
            rc = arena.main(["submit", z, "--wait", "--out", out])
        self.assertIn(rc, (0, 3), buf.getvalue())
        self.assertTrue(os.path.isfile(os.path.join(out, "result.json")))
        self.assertTrue(os.path.isfile(os.path.join(out, "video.mp4")))

    def test_the_video_supports_range_requests(self):
        self.up()
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out, True)
        self.submit(STARTER, self.url, None, wait_for=True, out=out)
        job = next(iter(self.svc._jobs))
        path = f"/jobs/{job}/video.mp4"
        port = self.httpd.server_address[1]

        def get(rng=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("GET", path, headers={"Range": rng} if rng else {})
            r = c.getresponse()
            return r.status, r.headers, r.read()
        status, h, body = get()
        self.assertEqual((status, h["Content-Type"], h["Accept-Ranges"], body), (200, "video/mp4", "bytes", VIDEO))
        self.assertEqual(h.get_all("Cache-Control"), ["private, max-age=3600"])
        self.assertEqual(h["Content-Disposition"], f'inline; filename="{job}.mp4"')
        self.assertEqual(h["Content-Length"], str(len(VIDEO)))
        status, h, body = get("bytes=10-19")
        self.assertEqual((status, body, h["Content-Range"]), (206, VIDEO[10:20], f"bytes 10-19/{len(VIDEO)}"))
        status, h, body = get(f"bytes={len(VIDEO) - 5}-")
        self.assertEqual((status, body), (206, VIDEO[-5:]))
        status, h, body = get("bytes=-7")
        self.assertEqual((status, body), (206, VIDEO[-7:]))
        status, h, _ = get(f"bytes={len(VIDEO)}-")
        self.assertEqual((status, h["Content-Range"]), (416, f"bytes */{len(VIDEO)}"))
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", f"/jobs/{job}/result.json")
        r = c.getresponse()
        self.assertEqual((r.status, r.headers["Content-Type"]), (200, "application/json"))
        json.loads(r.read())

    def test_an_invalid_bot_is_stopped_on_the_contestants_machine_first(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        shutil.copytree(STARTER, os.path.join(d, "bad"), ignore=shutil.ignore_patterns("__pycache__"))
        open(os.path.join(d, "bad", "policy.py"), "w").write("import torch\n")
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = runner_client.submit(os.path.join(d, "bad"), "http://127.0.0.1:1", None, say=lambda m: None)
        self.assertEqual(rc, runner_client.EXIT_BAD_SUBMISSION)       # never even tried to connect
        self.assertIn("ERROR", buf.getvalue())

    def test_a_bot_the_server_rejects_is_reported_with_its_reason(self):
        self.up()
        with mock.patch.object(participant, "check", return_value=True):     # skip the local check
            d = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, d, True)
            z = os.path.join(d, "bad.zip")
            open(z, "wb").write(policy_zip("import torch\nclass Policy:\n    def reset(self): pass\n"
                                           "    def act(self, s): return Z\n"))
            rc, text = self.submit(z, self.url, None, wait_for=True, out=d)
        self.assertEqual(rc, runner_client.EXIT_BAD_SUBMISSION)
        self.assertIn("torch", text)

    def test_client_errors_are_one_clear_line(self):
        self.up(tokens=[TOKEN_A], max_upload_bytes=100)
        rc, text = self.submit(STARTER, self.url, None)
        self.assertEqual(rc, runner_client.EXIT_BAD_SETUP)
        self.assertIn("401", text)
        self.assertIn("token", text)
        rc, text = self.submit(STARTER, self.url, "wrong-token-wrong-token")
        self.assertIn("401", text)
        rc, text = self.submit(STARTER, self.url, TOKEN_A)
        self.assertIn("413", text)
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        rc, text = self.submit(STARTER, f"http://127.0.0.1:{port}", None)
        self.assertEqual(rc, runner_client.EXIT_BAD_SETUP)
        self.assertIn("connection refused", text)
        rc, text = self.submit(STARTER, "ftp://nope", None)
        self.assertIn("--server must look like", text)
        rc, text = self.submit("/no/such/thing", self.url, None)
        self.assertIn("no such folder or zip", text)

    def test_a_second_bot_while_one_is_queued_gets_429_in_plain_words(self):
        self.up()
        self.rig.svc.stop()                                      # no worker: the first job stays queued
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        rc, _ = self.submit(STARTER, self.url, None)
        self.assertEqual(rc, 0)
        other = os.path.join(d, "other")
        shutil.copytree(STARTER, other, ignore=shutil.ignore_patterns("__pycache__"))
        manifest = json.load(open(os.path.join(other, "submission.json")))
        manifest["version"] = "9.9.9"
        json.dump(manifest, open(os.path.join(other, "submission.json"), "w"))
        rc, text = self.submit(other, self.url, None)
        self.assertEqual(rc, runner_client.EXIT_BAD_SETUP)
        self.assertIn("429", text)
        self.assertIn("already have a job", text)

    def test_waiting_has_a_client_side_timeout_and_backs_off(self):
        self.up()
        self.rig.svc.stop()
        job, _ = self.rig.post(policy_zip("x=1"), "ip:127.0.0.1")
        clock, sleeps, said = FakeClock(), [], []

        def sleep(s):
            sleeps.append(s)
            clock.t += s
        with self.assertRaises(runner_client.ClientError) as cm:
            runner_client.wait(self.url, job.id, None, timeout=60, say=said.append, sleep=sleep, clock=clock)
        self.assertIn("gave up waiting", str(cm.exception))
        self.assertEqual(sleeps[:4], [2.0, 3.0, 4.5, 6.75])
        self.assertLessEqual(max(sleeps), 10.0)
        self.assertEqual(len(said), 1)                             # an unchanged status is not repeated


if __name__ == "__main__":
    unittest.main()
