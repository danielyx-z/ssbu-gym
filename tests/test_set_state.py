import struct
import unittest

from ssbu_gym import set_state
from ssbu_gym.input import control_block as cb
from ssbu_gym.train import TrainEnv


class _Control:
    def __init__(self):
        self.sent = []

    def send_command(self, cmd, arg0=0, arg1=0, arg2=0, arg3=0):
        self.sent.append((cmd, arg0, arg1, arg2, arg3))


def _f(bits):
    return struct.unpack("<f", struct.pack("<I", bits))[0]


class SetStateTest(unittest.TestCase):
    def test_commands(self):
        c = _Control()
        set_state.send(c, set_state.parse({1: {"x": 120, "y": -10, "damage": 80, "vx": 2, "facing": "right"}}))
        self.assertEqual([s[0] for s in c.sent], [cb.CMD_CLEAR_PLACE, cb.CMD_PLACE, cb.CMD_PLACE_SPEED])
        _, x, y, d, flags = c.sent[1]
        self.assertEqual((_f(x), _f(y), _f(d)), (120.0, -10.0, 80.0))
        self.assertEqual(flags, set_state.SLOT1 | set_state.AIRBORNE | set_state.FACING | set_state.RIGHT)
        self.assertEqual((_f(c.sent[2][1]), c.sent[2][4]), (2.0, 1))

    def test_defaults_are_the_spawn(self):
        s = set_state.parse({0: {"damage": 50}, 1: None})
        self.assertEqual(list(s), [0])
        self.assertEqual((s[0]["x"], s[0]["y"], s[0]["airborne"]), (36.0, 0.0, False))

    def test_bad_specs(self):
        for spec in ({"z": 1}, {"x": 999}, {"y": -5}, {"vx": 1}, {"facing": "up"}, {"damage": float("nan")}):
            with self.assertRaises(ValueError, msg=spec):
                set_state.parse({0: spec})
        with self.assertRaises(ValueError):
            set_state.parse({})
        with self.assertRaises(ValueError):
            set_state.parse({2: {}})

    def test_train_env_names(self):
        self.assertEqual(TrainEnv._duel_options(None), {})
        self.assertEqual(TrainEnv._duel_options({"set_state": {"opponent": {"damage": 1}}}),
                         {"options": {"set_state": {1: {"damage": 1}}}})
        with self.assertRaises(ValueError):
            TrainEnv._duel_options({"set_state": {"p1": {}}})
