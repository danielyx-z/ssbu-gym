"""The Docker deployment of the hosted runner, offline: what compose may mount and expose, the seccomp profile, the
menu-walk setting the container needs, the video bit-rate ceiling and the clean-up after a killed runner.  No game, no
container is started (``docker compose config`` only renders the file; skipped without the docker CLI)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from ssbu_gym import rules, launch, record, runner

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCKER = os.path.join(ROOT, "docker")


class SeccompTest(unittest.TestCase):
    def test_userfaultfd_is_allowed_only_in_user_mode(self):
        with open(os.path.join(DOCKER, "seccomp.json")) as f:
            profile = json.load(f)
        self.assertEqual(profile["defaultAction"], "SCMP_ACT_ERRNO")
        rules = [r for r in profile["syscalls"] if "userfaultfd" in r["names"]]
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["names"], ["userfaultfd"])
        self.assertEqual(rules[0]["args"], [{"index": 0, "value": 1, "valueTwo": 1, "op": "SCMP_CMP_MASKED_EQ"}])


@unittest.skipUnless(shutil.which("docker"), "no docker CLI")
class ComposeTest(unittest.TestCase):
    def config(self, **extra):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", d), "RECOMP": "/x/recomp", "DUMP": "/x/dump",
               "SAVE": "/x/system_data.bin", **extra}
        empty = os.path.join(d, "empty.env")                 # the host's own docker/.env must not leak into the test
        open(empty, "w").close()
        r = subprocess.run(["docker", "compose", "--env-file", empty, "-f", os.path.join(DOCKER, "docker-compose.yml"), "config",
                            "--format", "json"], capture_output=True, text=True, env=env, timeout=60)
        if r.returncode and "not a docker command" in r.stderr:
            self.skipTest("no compose plugin")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_host_files_are_read_only_and_nothing_of_the_host_s_state_is_mounted(self):
        services = self.config()["services"]
        for name, service in services.items():
            for v in service["volumes"]:
                if v["type"] != "bind":
                    continue
                self.assertTrue(v.get("read_only"), f"{name}: {v['source']} is writable")
                for forbidden in ("/dev/shm", "/.local/share", "/tmp/.X11-unix"):
                    self.assertNotIn(forbidden, v["source"])

    def test_the_game_writes_its_cache_and_logs_into_volumes(self):
        mounts = {v["target"]: v for v in self.config()["services"]["runner"]["volumes"]}
        for sub in ("cache", "logs"):
            self.assertEqual(mounts[f"/x/recomp/build-linux/{sub}"]["type"], "volume")

    def test_isolation_and_localhost_only(self):
        runner_ = self.config()["services"]["runner"]
        self.assertEqual([p["host_ip"] for p in runner_["ports"]], ["127.0.0.1"])
        self.assertEqual(runner_["cap_drop"], ["ALL"])
        self.assertEqual(runner_["ipc"], "private")
        self.assertTrue(runner_["init"])
        self.assertIn("no-new-privileges:true", runner_["security_opt"])
        self.assertNotIn("privileged", runner_)
        self.assertNotIn("pid", runner_)

    def test_user_id_and_serve_flags_come_from_the_environment(self):
        plain = self.config()["services"]["runner"]
        self.assertEqual(plain["user"], "1000:1000")
        self.assertNotIn("", plain["command"])              # an empty SSBU_SERVE_ARGS adds no argument
        other = self.config(SSBU_UID="1234", SSBU_GID="55", SSBU_SERVE_ARGS="--episodes 1")["services"]["runner"]
        self.assertEqual(other["user"], "1234:55")
        self.assertEqual(other["command"][-2:], ["--episodes", "1"])

    def test_the_serve_command_parses(self):
        import argparse
        from ssbu_gym import runner_cli
        parser = argparse.ArgumentParser()
        runner_cli.add_parsers(parser.add_subparsers(dest="cmd"))
        command = self.config()["services"]["runner"]["command"]
        self.assertEqual(command[0], "ssbu-arena")
        args = parser.parse_args(command[1:])
        self.assertTrue(args.allow_public)
        self.assertEqual(args.window, "960x540")


class MenuWalkTest(unittest.TestCase):
    def walk(self, extra_a):
        """The presses of a walk whose log shows the select marker at once; the fight starts at the first start."""
        sent = []
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "game.log")
            with open(log, "w") as f:
                f.write(launch.SELECT_MARKER + "\n" + launch.READY_GO_MARKER + "\n")
            steps = len(launch._select_steps(1))
            with mock.patch.object(launch, "_tap", lambda pads, who, keys, hold: sent.append(keys)), \
                    mock.patch.object(launch, "fight_is_on", lambda reader, *a: len(sent) >= extra_a + steps), \
                    mock.patch.object(launch.time, "sleep", lambda s: None):
                self.assertTrue(launch.walk_menus(None, None, game_log=log, extra_a=extra_a, log=lambda m: None))
        return sent

    def test_default_goes_straight_to_the_character_select(self):
        self.assertEqual(self.walk(0), [k for _, k, _, _ in launch._select_steps(1)])

    def test_extra_presses_come_before_any_stick_move(self):
        self.assertEqual(self.walk(2), ["A", "A"] + [k for _, k, _, _ in launch._select_steps(1)])


class VideoCeilingTest(unittest.TestCase):
    def test_a_full_game_at_the_ceiling_fits_under_the_size_limit(self):
        for args in (record.X264, record.NVENC):
            kbit = lambda v: int(v[:-1])                         # "1200k" -> 1200
            rate, buffered = kbit(args[args.index("-maxrate") + 1]), kbit(args[args.index("-bufsize") + 1])
            self.assertEqual(args[args.index("-maxrate") + 1][-1], "k")
            worst = (rate * (record.MAX_SECONDS + record.SAFETY_SECONDS) + buffered) * 1000 / 8
            self.assertLess(worst, record.MAX_BYTES)
        self.assertGreaterEqual(record.MAX_SECONDS, rules.GAME_STEPS // 30)     # the video can hold a whole game


class KilledRunnerTest(unittest.TestCase):
    def test_restart_fails_the_job_and_removes_its_leftovers(self):
        with tempfile.TemporaryDirectory() as spool:
            job_id = "A" * 22
            d = os.path.join(spool, "jobs", job_id)
            os.makedirs(os.path.join(d, "src"))
            for name in ("video.mp4.part", "video.mp4.ffmpeg.log", "result.json.tmp"):
                open(os.path.join(d, name), "w").close()
            job = runner.Job(id=job_id, client="t:x", sha256="0" * 64, size=1, created=1.0, status="running")
            with open(os.path.join(d, "job.json"), "w") as f:
                json.dump(runner.asdict(job), f)
            service = runner.Service(runner.Config(spool=spool), require_sandbox=False)
            self.assertEqual(service.get(job_id, "t:x").status, "failed")
            self.assertEqual(os.listdir(d), ["job.json"])


if __name__ == "__main__":
    unittest.main()
