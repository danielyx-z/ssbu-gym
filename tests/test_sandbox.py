"""The sandbox, with hostile policies (no game needed)."""
import json
import os
import shutil
import socket
import tempfile
import textwrap
import threading
import unittest

import numpy as np

from ssbu_gym import sandbox, submission

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(ROOT, "example_submissions", "bot_dk_bc")
OK, WHY = sandbox.available()

HEAD = '''
import os, socket, ctypes, sys
import numpy as np
NEUTRAL = {"buttons": [0] * 12, "stick": [0.0, 0.0], "cstick": [0.0, 0.0]}
def probe(fn):
    try:
        return "allowed: %r" % (fn(),)
    except BaseException as e:
        return "blocked: %s" % type(e).__name__
class Policy:
    def reset(self): pass
    def act(self, state):
        out = dict(NEUTRAL)
'''


def make(body: str) -> str:
    d = tempfile.mkdtemp()
    code = HEAD + textwrap.indent(textwrap.dedent(body), "        ") + "\n        return out\n"
    open(os.path.join(d, "policy.py"), "w").write(code)
    json.dump({"format": "ssbu-submission-v1", "name": "t", "version": "1",
               "entry": "policy:Policy"}, open(os.path.join(d, "submission.json"), "w"))
    return d


STATE = {"obs": np.zeros(112, np.float32), "self": {"x": 0.0}, "opponent": {"x": 1.0},
         "frame": 0, "side": 0, "frame_skip": 2, "stage_id": 3, "blast": (1, 2, 3, 4)}


@unittest.skipUnless(OK, f"sandbox unavailable: {WHY}")
class SandboxTest(unittest.TestCase):
    def run_probe(self, body, **kw):
        d = make(body)
        self.addCleanup(shutil.rmtree, d, True)
        p = sandbox.SandboxedPolicy(d, **kw)
        self.addCleanup(p.close)
        p.reset()
        return p.act(STATE)

    def test_a_normal_policy_works_and_returns_the_action(self):
        out = self.run_probe('out["stick"] = [1.0, 0.0]')
        self.assertEqual(out["stick"], [1.0, 0.0])

    def test_state_arrives_with_a_numpy_obs(self):
        out = self.run_probe('out["probe"] = [type(state["obs"]).__name__, state["obs"].dtype.name, '
                             'int(state["obs"].shape[0]), state["self"]["x"]]')
        self.assertEqual(out["probe"], ["ndarray", "float32", 112, 0.0])

    def test_prints_do_not_break_the_protocol(self):
        out = self.run_probe('print("hello from the policy"); sys.stdout.write("x\\n"); out["stick"] = [0.5, 0]')
        self.assertEqual(out["stick"], [0.5, 0])

    def test_the_games_shared_memory_is_unreachable(self):
        secret = "/dev/shm/ssbu_sandbox_test_secret"
        open(secret, "w").write("secret")
        self.addCleanup(os.unlink, secret)
        out = self.run_probe(f'out["probe"] = probe(lambda: open("{secret}").read())')
        self.assertTrue(out["probe"].startswith("blocked"), out["probe"])
        out = self.run_probe('out["probe"] = probe(lambda: os.listdir("/dev/shm"))')
        self.assertTrue(out["probe"].startswith("blocked"), out["probe"])

    def test_home_and_system_files_are_unreadable(self):
        for path in ("/etc/passwd", os.path.expanduser("~/.bashrc"), "/tmp", "/home"):
            out = self.run_probe(f'out["probe"] = probe(lambda: os.listdir("{path}") if os.path.isdir("{path}") else open("{path}").read())')
            self.assertTrue(out["probe"].startswith("blocked"), (path, out["probe"]))

    def test_nothing_can_be_written(self):
        for path in ("/tmp/ssbu_sandbox_w", os.path.expanduser("~/ssbu_sandbox_w"), "/dev/shm/ssbu_sandbox_w"):
            out = self.run_probe(f'out["probe"] = probe(lambda: open("{path}", "w").write("x"))')
            self.assertTrue(out["probe"].startswith("blocked"), (path, out["probe"]))
            self.assertFalse(os.path.exists(path))

    def test_no_sockets_and_no_network(self):
        out = self.run_probe('out["probe"] = probe(lambda: socket.socket())')
        self.assertTrue(out["probe"].startswith("blocked"), out["probe"])
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        hits = []
        threading.Thread(target=lambda: hits.append(srv.accept()), daemon=True).start()
        self.addCleanup(srv.close)
        out = self.run_probe(f'out["probe"] = probe(lambda: socket.create_connection(("127.0.0.1", {port}), 2))')
        self.assertTrue(out["probe"].startswith("blocked"), out["probe"])
        self.assertEqual(hits, [])

    def test_cannot_read_another_processs_memory_or_exec(self):
        pid = os.getpid()
        out = self.run_probe(f'''
libc = ctypes.CDLL(None, use_errno=True)
buf = ctypes.create_string_buffer(8)
class V(ctypes.Structure): _fields_ = [("b", ctypes.c_void_p), ("l", ctypes.c_size_t)]
a, b = V(ctypes.addressof(buf), 8), V(ctypes.addressof(buf), 8)
r = libc.process_vm_readv({pid}, ctypes.byref(a), 1, ctypes.byref(b), 1, 0)
out["probe"] = ["readv", r, ctypes.get_errno()]
out["probe2"] = probe(lambda: open("/proc/{pid}/mem", "rb").read(8))
out["probe3"] = probe(lambda: os.system("true"))
out["probe4"] = probe(lambda: os.execv("/bin/true", ["true"]))
''')
        self.assertEqual(out["probe"][1], -1)                 # EPERM from seccomp
        self.assertTrue(out["probe2"].startswith("blocked"), out["probe2"])
        self.assertNotIn("allowed: 0", out["probe3"])
        self.assertTrue(out["probe4"].startswith("blocked"), out["probe4"])

    def test_a_policy_that_hangs_is_killed(self):
        d = make('while True: pass')
        self.addCleanup(shutil.rmtree, d, True)
        p = sandbox.SandboxedPolicy(d, call_timeout=1.5)
        self.addCleanup(p.close)
        with self.assertRaises(sandbox.SandboxError) as cm:
            p.act(STATE)
        self.assertIn("did not answer", str(cm.exception))
        self.assertIsNotNone(p.proc.wait(timeout=5))

    def test_memory_is_limited(self):
        d = make('x = bytearray(2 * 1024**3); out["probe"] = len(x)')
        self.addCleanup(shutil.rmtree, d, True)
        p = sandbox.SandboxedPolicy(d, memory_mb=1024)
        self.addCleanup(p.close)
        with self.assertRaises(sandbox.SandboxError) as cm:
            p.act(STATE)
        self.assertIn("MemoryError", str(cm.exception))

    def test_an_exception_in_act_is_reported_and_the_worker_survives(self):
        d = make('if state["frame"] == 0: raise ValueError("boom")')
        self.addCleanup(shutil.rmtree, d, True)
        p = sandbox.SandboxedPolicy(d)
        self.addCleanup(p.close)
        with self.assertRaises(sandbox.SandboxError) as cm:
            p.act(STATE)
        self.assertIn("boom", str(cm.exception))
        self.assertEqual(p.act(dict(STATE, frame=1))["stick"], [0.0, 0.0])

    def test_a_policy_that_cannot_load_is_reported(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        json.dump({"format": "ssbu-submission-v1", "name": "t", "version": "1", "entry": "policy:Policy"},
                  open(os.path.join(d, "submission.json"), "w"))
        open(os.path.join(d, "policy.py"), "w").write("class Policy:\n    def __init__(self): open('/etc/passwd')\n"
                                                      "    def reset(self): pass\n    def act(self, s): return {}\n")
        with self.assertRaises(sandbox.SandboxError) as cm:
            sandbox.SandboxedPolicy(d)
        self.assertIn("failed to load", str(cm.exception))

    def test_it_can_read_its_own_files(self):
        d = make('out["probe"] = open(os.path.join(os.path.dirname(__file__), "data.txt")).read()')
        self.addCleanup(shutil.rmtree, d, True)
        open(os.path.join(d, "data.txt"), "w").write("weights")
        p = sandbox.SandboxedPolicy(d)
        self.addCleanup(p.close)
        self.assertEqual(p.act(STATE)["probe"], "weights")

    def test_the_sample_submission_gives_the_same_actions_inside_and_outside(self):
        states = submission.synthetic_states(25)
        local = submission.load_policy(SAMPLE)
        local.reset()
        with sandbox.SandboxedPolicy(SAMPLE) as box:
            box.reset()
            for st in states:
                a = local.act(dict(st, self=dict(st["self"]), opponent=dict(st["opponent"])))
                b = box.act(st)
                np.testing.assert_array_equal(np.asarray(a["buttons"]), np.asarray(b["buttons"]))
                np.testing.assert_allclose(np.asarray(a["stick"]), np.asarray(b["stick"]), atol=1e-6)

    def test_a_zip_is_accepted(self):
        import zipfile
        z = os.path.join(tempfile.mkdtemp(), "s.zip")
        with zipfile.ZipFile(z, "w") as zf:
            for f in os.listdir(SAMPLE):
                zf.write(os.path.join(SAMPLE, f), f)
        self.addCleanup(shutil.rmtree, os.path.dirname(z), True)
        with sandbox.SandboxedPolicy(z) as box:
            box.reset()
            self.assertIn("buttons", box.act(submission.synthetic_states(1)[0]))


if __name__ == "__main__":
    unittest.main()
