"""Lockstep stepping: gate client, reader sampling and the env, against a fake
runtime that follows the C gate semantics (no game needed)."""
from __future__ import annotations

import os
import struct
import tempfile
import threading
import time
import unittest

import numpy as np

from ssbu_gym.env import gym_env
from ssbu_gym.input import gate as gate_mod
from ssbu_gym.input.gate import FrameGate, GateError, NOT_BLOCKED
from ssbu_gym.memory.reader import gated_sample

FRAME_OFF, BLOCKED_OFF = 24, 32


def _new_gate_file():
    fd, path = tempfile.mkstemp(prefix="ssbu_gate_", suffix=".bin")
    os.write(fd, struct.pack("<4sIIIQQQII", b"SGAT", 1, 0, 4242, 0, 0,
                             NOT_BLOCKED, 0, 0))
    os.close(fd)
    return path








class ReaderSamplingTest(unittest.TestCase):
    def test_one_tagged_publish_per_parked_frame_and_race_is_retried(self):
        path = _new_gate_file()
        try:
            gate = FrameGate(path).open()
            mm = gate._mm
            state, out = {}, []

            def park(frame):
                struct.pack_into("<I", mm, 8, 1)
                struct.pack_into("<Q", mm, 16, frame)
                struct.pack_into("<Q", mm, 32, frame)

            park(10)
            for _ in range(3):      # polled repeatedly: published only once
                gated_sample(gate, state, lambda: "data", lambda t, d: out.append(t))
            self.assertEqual(out, [10])
            park(12)
            gated_sample(gate, state, lambda: "data", lambda t, d: out.append(t))
            self.assertEqual(out, [10, 12])

            # the game moves on while the memory is being read: no publish
            def racing_read():
                struct.pack_into("<Q", mm, 32, NOT_BLOCKED)
                return "torn"
            park(14)
            gated_sample(gate, state, racing_read, lambda t, d: out.append(t))
            self.assertEqual(out, [10, 12])
            # gate off: the caller runs the timer path
            struct.pack_into("<I", mm, 8, 0)
            self.assertFalse(gated_sample(gate, state, lambda: 1, lambda t, d: 1))
            gate.close()
        finally:
            os.unlink(path)




if __name__ == "__main__":
    unittest.main()


