#!/usr/bin/env python3
"""Unit tests for the SSBU gym environment (no game, no locks, no sudo).

Run with either of::

    .venv/bin/python tools/mem/test_gym_env.py -v
    .venv/bin/python -m unittest discover -s tools/mem -p 'test_gym_env.py' -v

Everything runs against :class:`gym_env.ShmFixture`, an in-process mock of
``/dev/shm/ssbu_state.bin`` that speaks the same v7 layout and odd/even seq
protocol.  ``gym_input``/``gym_reset`` are injected with a recorder and a no-op
so the tests never touch uinput, the game, or the real reset control block.
"""

from __future__ import annotations

import os
import sys
import time
import types
import unittest
import warnings
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import numpy as np
from gymnasium.envs.registration import EnvSpec
from gymnasium.utils.env_checker import check_env

from ssbu_gym.env import gym_action
from ssbu_gym.env import gym_env as ge
from ssbu_gym.env import gym_obs
from ssbu_gym.env import gym_reward


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
class RecordingAdapter:
    """Captures the canonical action dicts the env would send to gym_input."""

    name = "recording"

    def __init__(self):
        self.calls: list[dict] = []

    def apply(self, action: dict) -> None:
        snapshot = dict(action)
        for key in ("buttons", "stick", "cstick"):
            snapshot[key] = np.array(action[key], copy=True)
        self.calls.append(snapshot)

    def close(self) -> None:
        self.closed = True


def noop_reset() -> None:
    return None


def fighter(**kw):
    """Minimal fighter dict for reward tests (raw_flags marks it readable)."""
    base = {"stock": 1, "damage": 0.0, "raw_flags": 0xFFFFFFFF}
    base.update(kw)
    return base


def snap(fighters, fight_on=1):
    return SimpleNamespace(fighters=list(fighters), fight_on=fight_on)




# --------------------------------------------------------------------------
# layout
# --------------------------------------------------------------------------
class TestLayout(unittest.TestCase):
    def test_sizes_match_contract(self):
        self.assertEqual(ge.HEADER_SIZE, 80)
        self.assertEqual(ge.FIGHTER_SIZE, 128)
        self.assertEqual(ge.BLOCK_SIZE, 336)
        self.assertEqual(ge.MAX_FIGHTERS, 2)
        self.assertEqual(ge._HEADER.size, 80)
        self.assertEqual(ge._FIGHTER.size, 128)
        self.assertEqual(len(ge.HEADER_FIELDS), 19)
        self.assertEqual(len(ge.FIGHTER_FIELDS), 32)
        self.assertEqual(len(ge.FIGHTER_NAMES), 32)
        # seq sits where reader.py/contract says it does
        self.assertEqual(ge.SEQ_OFFSET, 12)
        self.assertEqual(ge.HEADER_FMT, "<4sIIIQfIIIffffiIIIII")
        self.assertEqual(ge.FIGHTER_NAMES[30], "raw_flags")
        self.assertEqual(ge.FIGHTER_NAMES[24], "buttons")

    def test_header_field_order(self):
        names = [n for n, _f in ge.HEADER_FIELDS]
        self.assertEqual(names[:10], [
            "magic", "version", "n_fighters", "seq", "ts_ns", "fps",
            "reader_pid", "fight_on", "match_state", "blast_left"])
        self.assertEqual(names[-6:], ["stage_id", "game_frame", "flags",
                                      "pad0", "pad1", "pad2"])
        self.assertEqual([n for n, _f in ge.FIGHTER_FIELDS[24:31]], [
            "buttons", "stick_x", "stick_y", "trigger", "cstick_x",
            "cstick_y", "raw_flags"])

    def test_obs_profile_constants(self):
        self.assertEqual(gym_obs.PER_FIGHTER_SIZE,
                         len(gym_obs.SCALAR_FIELDS) + gym_obs.ACTION_ONEHOT_SIZE
                         + len(gym_obs.RELATIVE_FIELDS) + len(gym_obs.FAMILY_FLAGS))
        self.assertEqual(gym_obs.PER_FIGHTER_SIZE, 56)
        self.assertEqual(gym_obs.OBS_SIZE, 112)
        self.assertEqual(len(gym_obs.FEATURE_NAMES), 112)
        self.assertEqual(gym_obs.FEATURE_NAMES[0], "p1_x")
        self.assertEqual(gym_obs.FEATURE_NAMES[-1], "p2_is_guard")
        self.assertEqual(len(gym_obs.FAMILY_FLAGS), 6)
        self.assertEqual(gym_obs.ACTION_ONEHOT_SIZE, 32)
        self.assertEqual(len(gym_obs.CURATED_ACTION_STATES), 31)
        self.assertEqual(len(set(gym_obs.ACTION_STATE_ONEHOT.values())), 31)


# --------------------------------------------------------------------------
# raw snapshot reader
# --------------------------------------------------------------------------


# --------------------------------------------------------------------------
# observation profile
# --------------------------------------------------------------------------


# --------------------------------------------------------------------------
# action space
# --------------------------------------------------------------------------
class TestAction(unittest.TestCase):
    def test_space_types(self):
        space = gym_action.make_action_space()
        self.assertIsInstance(space, __import__("gymnasium").spaces.Dict)
        self.assertEqual(set(space.spaces), {"buttons", "stick", "cstick"})
        self.assertEqual(space["buttons"].n, 12)
        self.assertEqual(space["stick"].shape, (2,))
        self.assertEqual(space["cstick"].shape, (2,))
        self.assertEqual(float(space["stick"].low[0]), -1.0)
        self.assertEqual(float(space["stick"].high[0]), 1.0)
        self.assertEqual(gym_action.BUTTONS[0], "A")
        self.assertEqual(gym_action.BUTTONS[-1], "DPAD_R")
        self.assertEqual(len(gym_action.BUTTONS), 12)
        macro = gym_action.make_action_space(macro=True)
        self.assertIsInstance(macro, __import__("gymnasium").spaces.Discrete)
        self.assertEqual(int(macro.n), len(gym_action.MACROS))

    def test_roundtrip(self):
        space = gym_action.make_action_space()
        space.seed(7)
        for _ in range(20):
            native = space.sample()
            can = gym_action.decode_action(native)
            self.assertEqual(can["buttons"].shape, (12,))
            self.assertEqual(can["buttons"].dtype, np.int8)
            self.assertEqual(can["stick"].shape, (2,))
            self.assertEqual(can["cstick"].shape, (2,))
            self.assertEqual(can["trigger"], 0.0)
            self.assertEqual(can["buttons_mask"],
                             gym_action.buttons_mask(native["buttons"]))
            native2 = gym_action.encode_action(can)
            can2 = gym_action.decode_action(native2)
            np.testing.assert_array_equal(can["buttons"], can2["buttons"])
            np.testing.assert_allclose(can["stick"], can2["stick"])
            np.testing.assert_allclose(can["cstick"], can2["cstick"])
            self.assertEqual(can["button_names"], can2["button_names"])

    def test_button_order_and_mask(self):
        can = gym_action.decode_action({
            "buttons": np.array([1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1], np.int8),
            "stick": np.zeros(2, np.float32),
            "cstick": np.zeros(2, np.float32),
        })
        self.assertEqual(can["button_names"], ("A", "DPAD_R"))
        self.assertEqual(can["buttons_mask"], (1 << 0) | (1 << 11))
        self.assertEqual(can["buttons"].tolist(), [1, 0, 0, 0, 0, 0, 0, 0,
                                                  0, 0, 0, 1])

    def test_stick_clamping_and_validation(self):
        can = gym_action.decode_action({
            "buttons": np.zeros(12, np.int8),
            "stick": np.array([2.0, -3.0], np.float32),
            "cstick": np.array([-0.5, 0.5], np.float32),
        })
        np.testing.assert_allclose(can["stick"], [1.0, -1.0])
        np.testing.assert_allclose(can["cstick"], [-0.5, 0.5])
        with self.assertRaises(ValueError):
            gym_action.decode_action({
                "buttons": np.zeros(12, np.int8),
                "stick": np.array([np.inf, 0.0], np.float32),
                "cstick": np.zeros(2, np.float32),
            })
        with self.assertRaises(ValueError):
            gym_action.decode_action({"buttons": np.zeros(12, np.int8)})
        with self.assertRaises(ValueError):
            gym_action.decode_action({"buttons": np.zeros(5), "stick": [0, 0],
                                      "cstick": [0, 0]})

    def test_flat_vector(self):
        vec = np.zeros(16, dtype=np.float32)
        vec[0] = 1.0
        vec[12] = 0.25
        vec[13] = -0.25
        can = gym_action.decode_action(vec)
        self.assertEqual(can["button_names"], ("A",))
        np.testing.assert_allclose(can["stick"], [0.25, -0.25])
        with self.assertRaises(ValueError):
            gym_action.decode_action(np.zeros(7, dtype=np.float32))

    def test_macros(self):
        for index, macro in enumerate(gym_action.MACROS):
            can = gym_action.decode_action(index, macro=True)
            self.assertEqual(can["macro"], macro.name)
            self.assertEqual(can["button_names"], macro.buttons)
            np.testing.assert_allclose(can["stick"], macro.stick)
            np.testing.assert_allclose(can["cstick"], macro.cstick)
        noop = gym_action.decode_action(0, macro=True)
        self.assertEqual(noop["buttons_mask"], 0)
        np.testing.assert_array_equal(noop["stick"], [0.0, 0.0])
        smash = gym_action.decode_action(
            gym_action.MACRO_INDEX["SMASH_RIGHT"], macro=True)
        self.assertIn("A", smash["button_names"])
        np.testing.assert_allclose(smash["stick"], [1.0, 0.0])
        with self.assertRaises(ValueError):
            gym_action.decode_action(len(gym_action.MACROS), macro=True)
        with self.assertRaises(ValueError):
            gym_action.decode_action(-1, macro=True)


# --------------------------------------------------------------------------
# reward
# --------------------------------------------------------------------------
class _DrillFakeEnv:
    """Scripted env: on stage, then offstage, then recover or die."""

    max_steps = 60
    ego_slot = 0

    def __init__(self, outcome: str = "recover"):
        self.outcome = outcome
        self.i = 0
        self.action_space = gymnasium_spaces_box()

    def reset(self, seed=None):
        self.i = 0
        return np.zeros(8, np.float32), self._info(on_ground=1, y=0.0)

    def _info(self, on_ground=0, y=-20.0, rebirth=0, x=-110.0):
        return {"raw_fighters": [
            {"x": x, "y": y, "on_ground": on_ground,
             "is_on_rebirth": rebirth, "damage": 0.0},
            {"x": 20.0, "y": 0.0, "on_ground": 1,
             "is_on_rebirth": 0, "damage": 0.0},
        ]}

    def step(self, action):
        self.i += 1
        if self.i <= 2:
            info = self._info(on_ground=1, y=0.0)
        elif self.i <= 3:
            info = self._info()
        elif self.outcome == "death":
            info = self._info(y=-90.0, rebirth=1)
        else:
            info = self._info(on_ground=1, y=0.0, x=-90.0)
        return (np.zeros(8, np.float32), -5.0 if self.outcome == "death"
                and self.i > 3 else 0.0, False, False, info)




class _LedgeCatchEnv:
    """Running off the edge catches the ledge; stick-down drops from it."""

    max_steps = 60
    ego_slot = 0

    def __init__(self):
        self.mode = "stage"
        self.hang_steps = 0
        self.fall_steps = 0
        self.action_space = gymnasium_spaces_box()

    def _info(self):
        f = {"stage": dict(x=-60.0, y=0.0, on_ground=1, action_state=0),
             "ledge": dict(x=-83.6, y=-27.4, on_ground=0, action_state=119),
             "fall": dict(x=-86.0, y=-12.0 - 6.0 * self.fall_steps, on_ground=0,
                          action_state=14)}
        ego = dict(f[self.mode], is_on_rebirth=0, damage=0.0)
        return {"raw_fighters": [ego, {"x": 20.0, "y": 0.0, "on_ground": 1,
                                       "is_on_rebirth": 0, "damage": 0.0}]}

    def reset(self, seed=None):
        self.mode, self.hang_steps, self.fall_steps = "stage", 0, 0
        return np.zeros(8, np.float32), self._info()

    def step(self, action):
        sx, sy = float(action["stick"][0]), float(action["stick"][1])
        if self.mode == "stage" and sx < -0.5:
            self.mode = "ledge"            # runs off and grabs the ledge
        elif self.mode == "ledge":
            self.hang_steps += 1
            if sy < -0.5:
                self.mode = "fall"         # only stick-down drops
        elif self.mode == "fall":
            self.fall_steps += 1
        return np.zeros(8, np.float32), 0.0, False, False, self._info()


def gymnasium_spaces_box():
    from gymnasium import spaces
    return spaces.Box(-1.0, 1.0, (17,), np.float32)


class _HangEnv:
    """Stays on the ledge until it is given a stick-up (getup)."""
    max_steps = 500
    ego_slot = 0

    def __init__(self):
        self.on_ledge = True
        self.actions = []

    def reset(self, seed=None):
        self.on_ledge = True
        return np.zeros(8, np.float32), self._info()

    def _info(self):
        st = 119 if self.on_ledge else 0
        return {"raw_fighters": [{"action_state": st}, {"action_state": 0}]}

    def step(self, action):
        self.actions.append(float(action["stick"][1]))
        if float(action["stick"][1]) > 0.5:
            self.on_ledge = False
        return np.zeros(8, np.float32), 0.0, False, False, self._info()






class TestReward(unittest.TestCase):
    def test_damage_deltas(self):
        prev = snap([fighter(damage=10.0), fighter(damage=20.0)])
        curr = snap([fighter(damage=15.0), fighter(damage=30.0)])
        r = gym_reward.compute_reward(prev, curr)
        self.assertAlmostEqual(r, 0.01 * (10.0 - 5.0))

    def test_ko_and_win(self):
        prev = snap([fighter(stock=1, damage=20.0),
                     fighter(stock=1, damage=60.0)])
        curr = snap([fighter(stock=1, damage=20.0),
                     fighter(stock=0, damage=0.0)])
        r = gym_reward.compute_reward(prev, curr)
        self.assertAlmostEqual(r, 1.0 + 1.0)   # KO bonus + win, no heal penalty

    def test_fight_off_win(self):
        prev = snap([fighter(stock=1), fighter(stock=1)], fight_on=1)
        curr = snap([fighter(stock=1), fighter(stock=0)], fight_on=0)
        self.assertAlmostEqual(gym_reward.compute_reward(prev, curr), 2.0)

    def test_stock_loss(self):
        prev = snap([fighter(stock=1), fighter(stock=1)])
        curr = snap([fighter(stock=0), fighter(stock=1)])
        self.assertAlmostEqual(gym_reward.compute_reward(prev, curr), -2.0)

    def test_double_ko_is_draw(self):
        # ko_bonus (+1) and stock_loss (-1) cancel; draw_reward is 0 by default
        prev = snap([fighter(stock=1), fighter(stock=1)])
        curr = snap([fighter(stock=0), fighter(stock=0)])
        self.assertAlmostEqual(gym_reward.compute_reward(prev, curr), 0.0)
        cfg = gym_reward.RewardConfig(draw_reward=0.5)
        self.assertAlmostEqual(gym_reward.compute_reward(prev, curr, cfg), 0.5)

    def test_offstage_penalty(self):
        cfg = gym_reward.RewardConfig(
            damage_scale=0.0, ko_bonus=0.0, stock_loss=0.0,
            win_bonus=0.0, loss_penalty=0.0, offstage_penalty=0.05)
        prev = snap([fighter(x=0.0, y=0.0, on_ground=1),
                     fighter(x=0.0, y=0.0, on_ground=1)])
        off = snap([fighter(x=130.0, y=-60.0, on_ground=0),
                    fighter(x=0.0, y=0.0, on_ground=1)])
        self.assertAlmostEqual(gym_reward.compute_reward(prev, off, cfg), -0.05)
        on = snap([fighter(x=0.0, y=0.0, on_ground=1),
                   fighter(x=0.0, y=0.0, on_ground=1)])
        self.assertAlmostEqual(gym_reward.compute_reward(prev, on, cfg), 0.0)
        # Horizontal edge play is legitimate: x=130 but y=50 is not penalized.
        side = snap([fighter(x=130.0, y=50.0, on_ground=0),
                     fighter(x=0.0, y=0.0, on_ground=1)])
        self.assertAlmostEqual(gym_reward.compute_reward(prev, side, cfg), 0.0)
        # Just below the surface ramps in gradually: y=-20 -> danger 0.25.
        shallow = snap([fighter(x=130.0, y=-20.0, on_ground=0),
                        fighter(x=0.0, y=0.0, on_ground=1)])
        self.assertAlmostEqual(
            gym_reward.compute_reward(prev, shallow, cfg), -0.0125)
        # A fighter on the revival platform is not penalized.
        rebirth = snap([fighter(x=130.0, y=-60.0, on_ground=0,
                                is_on_rebirth=1),
                        fighter(x=0.0, y=0.0, on_ground=1)])
        self.assertAlmostEqual(
            gym_reward.compute_reward(prev, rebirth, cfg), 0.0)

    def test_opponent_offstage_reward(self):
        cfg = gym_reward.RewardConfig(
            damage_scale=0.0, ko_bonus=0.0, stock_loss=0.0,
            win_bonus=0.0, loss_penalty=0.0,
            opponent_offstage_reward=0.05)
        prev = snap([fighter(x=0.0, y=0.0, on_ground=1),
                     fighter(x=0.0, y=0.0, on_ground=1)])
        # P2 below the stage: the ego is paid for edgeguarding.
        off = snap([fighter(x=0.0, y=0.0, on_ground=1),
                    fighter(x=130.0, y=-60.0, on_ground=0)])
        self.assertAlmostEqual(gym_reward.compute_reward(prev, off, cfg), 0.05)
        # Horizontal side play is not rewarded.
        side = snap([fighter(x=0.0, y=0.0, on_ground=1),
                     fighter(x=130.0, y=50.0, on_ground=0)])
        self.assertAlmostEqual(gym_reward.compute_reward(prev, side, cfg), 0.0)
        # The same gradual ramp as the ego offstage penalty.
        shallow = snap([fighter(x=0.0, y=0.0, on_ground=1),
                        fighter(x=130.0, y=-20.0, on_ground=0)])
        self.assertAlmostEqual(
            gym_reward.compute_reward(prev, shallow, cfg), 0.0125)
        # No reward while P2 is on the revival platform.
        rebirth = snap([fighter(x=0.0, y=0.0, on_ground=1),
                        fighter(x=130.0, y=-60.0, on_ground=0,
                                is_on_rebirth=1)])
        self.assertAlmostEqual(
            gym_reward.compute_reward(prev, rebirth, cfg), 0.0)
        # Ego offstage and opponent offstage are independent terms.
        both = snap([fighter(x=130.0, y=-60.0, on_ground=0),
                     fighter(x=130.0, y=-60.0, on_ground=0)])
        cfg2 = gym_reward.RewardConfig(
            damage_scale=0.0, ko_bonus=0.0, stock_loss=0.0,
            win_bonus=0.0, loss_penalty=0.0, offstage_penalty=0.05,
            opponent_offstage_reward=0.05)
        self.assertAlmostEqual(gym_reward.compute_reward(prev, both, cfg2), 0.0)

    def test_opponent_offstage_potential(self):
        cfg = gym_reward.RewardConfig(
            damage_scale=0.0, ko_bonus=0.0, stock_loss=0.0,
            win_bonus=0.0, loss_penalty=0.0,
            opponent_offstage_potential=0.1)
        on = snap([fighter(x=0.0, y=0.0, on_ground=1),
                   fighter(x=0.0, y=0.0, on_ground=1)])
        deep = snap([fighter(x=0.0, y=0.0, on_ground=1),
                     fighter(x=130.0, y=-60.0, on_ground=0)])
        shallow = snap([fighter(x=0.0, y=0.0, on_ground=1),
                        fighter(x=130.0, y=-20.0, on_ground=0)])
        # Pushing P2 below the stage pays once.
        self.assertAlmostEqual(gym_reward.compute_reward(on, deep, cfg), 0.1)
        self.assertAlmostEqual(gym_reward.compute_reward(on, shallow, cfg),
                               0.025)
        # Staying below pays nothing further.
        self.assertAlmostEqual(gym_reward.compute_reward(deep, deep, cfg), 0.0)
        # Letting P2 recover is charged.
        self.assertAlmostEqual(gym_reward.compute_reward(deep, on, cfg), -0.1)
        # Horizontal side play is not part of the potential.
        side = snap([fighter(x=0.0, y=0.0, on_ground=1),
                     fighter(x=130.0, y=50.0, on_ground=0)])
        self.assertAlmostEqual(gym_reward.compute_reward(on, side, cfg), 0.0)
        # Rebirth clears the danger potential.
        rebirth = snap([fighter(x=0.0, y=0.0, on_ground=1),
                        fighter(x=130.0, y=-60.0, on_ground=0,
                                is_on_rebirth=1)])
        self.assertAlmostEqual(
            gym_reward.compute_reward(deep, rebirth, cfg), -0.1)

    def test_recovery_rewards_climbing_back(self):
        cfg = gym_reward.RewardConfig(
            damage_scale=0.0, ko_bonus=0.0, stock_loss=0.0,
            win_bonus=0.0, loss_penalty=0.0, recovery_weight=0.1)
        deep = snap([fighter(x=130.0, y=-50.0, on_ground=0),
                     fighter(x=0.0, y=0.0, on_ground=1)])
        higher = snap([fighter(x=130.0, y=-30.0, on_ground=0),
                       fighter(x=0.0, y=0.0, on_ground=1)])
        self.assertAlmostEqual(
            gym_reward.compute_reward(deep, higher, cfg), 2.0)
        self.assertAlmostEqual(
            gym_reward.compute_reward(higher, deep, cfg), -2.0)
        side = snap([fighter(x=130.0, y=50.0, on_ground=0),
                     fighter(x=0.0, y=0.0, on_ground=1)])
        self.assertAlmostEqual(
            gym_reward.compute_reward(deep, side, cfg), 4.0)
        rebirth = snap([fighter(x=0.0, y=0.0, on_ground=0,
                                is_on_rebirth=1),
                        fighter(x=0.0, y=0.0, on_ground=1)])
        self.assertAlmostEqual(
            gym_reward.compute_reward(deep, rebirth, cfg), 0.0)

    def test_recovery_ledge_potential_uses_two_dimensional_distance(self):
        cfg = gym_reward.RewardConfig(
            damage_scale=0.0, ko_bonus=0.0, stock_loss=0.0,
            win_bonus=0.0, loss_penalty=0.0, recovery_weight=0.1,
            recovery_ledge=True, stage_half_width=100.0, stage_top=0.0,
            ledge_y=0.0)
        deep = snap([fighter(x=130.0, y=-40.0, on_ground=0),
                     fighter(x=0.0, y=0.0, on_ground=1)])
        closer = snap([fighter(x=120.0, y=-30.0, on_ground=0),
                       fighter(x=0.0, y=0.0, on_ground=1)])
        expected = 0.1 * (float(np.hypot(30.0, 40.0))
                          - float(np.hypot(20.0, 30.0)))
        self.assertAlmostEqual(
            gym_reward.compute_reward(deep, closer, cfg), expected)
        # Above the stage the potential is 0, so moving there from on stage
        # pays nothing (climbing out of a deep fall does pay).
        on = snap([fighter(x=0.0, y=0.0, on_ground=1),
                   fighter(x=0.0, y=0.0, on_ground=1)])
        side = snap([fighter(x=130.0, y=50.0, on_ground=0),
                     fighter(x=0.0, y=0.0, on_ground=1)])
        self.assertAlmostEqual(
            gym_reward.compute_reward(on, side, cfg), 0.0)

    def test_doomed_penalty_ramps_toward_the_blast_zone(self):
        cfg = gym_reward.RewardConfig(
            damage_scale=0.0, ko_bonus=0.0, stock_loss=0.0,
            win_bonus=0.0, loss_penalty=0.0, doomed_penalty=0.1,
            stage_top=0.0)
        on = snap([fighter(x=0.0, y=0.0, on_ground=1),
                   fighter(x=0.0, y=0.0, on_ground=1)])

        def below(**kw):
            base = dict(x=0.0, y=-60.0, on_ground=0, vy=-2.0, jumps_left=0)
            base.update(kw)
            return snap([fighter(**base), fighter(x=0.0, y=0.0, on_ground=1)])

        # 16 = helpless fall after Up-B (verified): the ramp is (60-10)/100.
        self.assertAlmostEqual(
            gym_reward.compute_reward(on, below(action_state=16), cfg), -0.05)
        # A normal fall with no jumps (14) still has Up-B available.
        self.assertAlmostEqual(
            gym_reward.compute_reward(on, below(action_state=14), cfg), 0.0)
        # Currently in Up-B (478) is not helpless yet.
        self.assertAlmostEqual(
            gym_reward.compute_reward(on, below(action_state=478), cfg), 0.0)
        # The old, wrong ids (20/21) never trigger it.
        self.assertAlmostEqual(
            gym_reward.compute_reward(on, below(action_state=20), cfg), 0.0)
        # Upward motion disables it; so does the ledge (hang = 119).
        self.assertAlmostEqual(gym_reward.compute_reward(
            on, below(action_state=16, vy=1.0), cfg), 0.0)
        self.assertAlmostEqual(gym_reward.compute_reward(
            on, below(action_state=119, y=-27.4), cfg), 0.0)
        self.assertAlmostEqual(gym_reward.compute_reward(on, on, cfg), 0.0)

    def test_ledge_hang_is_safe_not_offstage(self):
        cfg = gym_reward.RewardConfig(
            damage_scale=0.0, ko_bonus=0.0, stock_loss=0.0,
            win_bonus=0.0, loss_penalty=0.0, offstage_penalty=0.1,
            recovery_weight=0.1, recovery_ledge=True)
        on = snap([fighter(x=0.0, y=0.0, on_ground=1),
                   fighter(x=0.0, y=0.0, on_ground=1)])
        deep = snap([fighter(x=83.6, y=-60.0, on_ground=0, action_state=14),
                     fighter(x=0.0, y=0.0, on_ground=1)])
        hang = snap([fighter(x=83.6, y=-27.44, on_ground=0, action_state=119),
                     fighter(x=0.0, y=0.0, on_ground=1)])
        # hanging at the ledge costs nothing ...
        self.assertAlmostEqual(gym_reward.compute_reward(on, hang, cfg), 0.0)
        # ... and reaching it from below pays the full remaining distance.
        self.assertAlmostEqual(gym_reward.compute_reward(deep, hang, cfg),
                               0.1 * (60.0 - 27.44) - 0.0, places=4)

    def test_rebirth_detects_stock_loss_when_stock_unreadable(self):
        cfg = gym_reward.RewardConfig(ko_bonus=1.0, stock_loss=-1.0,
                                      win_bonus=0.0, loss_penalty=0.0)
        prev = snap([fighter(stock=0, damage=10.0, is_on_rebirth=0),
                     fighter(stock=0, damage=50.0, is_on_rebirth=0)])
        opp_died = snap([fighter(stock=0, damage=0.0, is_on_rebirth=0),
                         fighter(stock=0, damage=0.0, is_on_rebirth=1)])
        self.assertAlmostEqual(
            gym_reward.compute_reward(prev, opp_died, cfg), 1.0)
        ego_died = snap([fighter(stock=0, damage=0.0, is_on_rebirth=1),
                         fighter(stock=0, damage=0.0, is_on_rebirth=0)])
        self.assertAlmostEqual(
            gym_reward.compute_reward(prev, ego_died, cfg), -1.0)
        # The stock value is exactly the configured term, even when the live
        # stock field reads 0: a CPU5 run can use stock_loss=-2.0.
        expensive = gym_reward.RewardConfig(
            ko_bonus=2.0, stock_loss=-2.0, win_bonus=0.0,
            loss_penalty=0.0)
        self.assertAlmostEqual(
            gym_reward.compute_reward(prev, ego_died, expensive), -2.0)
        self.assertAlmostEqual(
            gym_reward.compute_reward(prev, opp_died, expensive), 2.0)

    def test_ego_slot_swap(self):
        prev = snap([fighter(damage=0.0), fighter(damage=0.0)])
        curr = snap([fighter(damage=10.0), fighter(damage=40.0)])
        r0 = gym_reward.compute_reward(prev, curr, ego_slot=0)
        r1 = gym_reward.compute_reward(prev, curr, ego_slot=1)
        self.assertAlmostEqual(r0, 0.01 * (40.0 - 10.0))
        self.assertAlmostEqual(r1, 0.01 * (10.0 - 40.0))

    def test_custom_config(self):
        cfg = gym_reward.RewardConfig(damage_scale=0.1, damage_dealt=2.0,
                                      damage_taken=0.5, ko_bonus=5.0,
                                      stock_loss=-5.0, win_bonus=10.0,
                                      loss_penalty=-10.0)
        prev = snap([fighter(stock=1, damage=0.0),
                     fighter(stock=1, damage=0.0)])
        curr = snap([fighter(stock=1, damage=10.0),
                     fighter(stock=0, damage=100.0)])
        r = gym_reward.compute_reward(prev, curr, cfg)
        # damage: 0.1 * (2*100 - 0.5*10) = 19.5, plus KO 5 + win 10
        self.assertAlmostEqual(r, 19.5 + 5.0 + 10.0)

    def test_invalid_inputs_are_zero(self):
        empty = SimpleNamespace(fighters=[], fight_on=1)
        self.assertEqual(gym_reward.compute_reward(None, empty), 0.0)
        self.assertEqual(gym_reward.compute_reward(empty, empty), 0.0)
        blank = snap([{}, {}])
        self.assertEqual(gym_reward.compute_reward(blank, blank), 0.0)
        cfg = gym_reward.RewardConfig()
        self.assertIn("damage_scale", cfg.as_dict())
        with self.assertRaises(ValueError):
            gym_reward.compute_reward(blank, blank, ego_slot=2)


# --------------------------------------------------------------------------
# environment (mock shm + publisher)
# --------------------------------------------------------------------------


if __name__ == "__main__":
    unittest.main(verbosity=2)


class _DeadPadEnv(_LedgeCatchEnv):
    """P1 never moves: the stage never ends and no stick has any effect."""

    def step(self, action):
        return np.zeros(8, np.float32), 0.0, False, False, self._info()




class _PausableEnv:
    """Frozen (identical frames) until PLUS is pressed an odd number of times."""

    max_steps = 1000
    ego_slot = 0

    def __init__(self, paused=True):
        self.paused = paused
        self.t = 0
        self.plus = 0

    def reset(self, seed=None):
        return np.zeros(8, np.float32), self._info()

    def _info(self):
        fr = 0 if self.paused else self.t
        return {"fight_on": 1, "raw_fighters": [
            {"action_state": 0, "action_frame": float(fr), "x": 1.0,
             "y": 0.0, "damage": 0.0},
            {"action_state": 0, "action_frame": float(fr), "x": -1.0,
             "y": 0.0, "damage": 0.0}]}

    def step(self, action):
        if float(action["buttons"][8]) > 0.5:
            self.plus += 1
            self.paused = not self.paused
        if not self.paused:
            self.t += 1
        return np.zeros(8, np.float32), 0.0, False, False, self._info()






class StockGarbageRewardTest(unittest.TestCase):
    def _snap(self, stock0, stock1, fight_on=1, rebirth1=0):
        from ssbu_gym.env.gym_env import make_fighter
        f0 = make_fighter(stock=stock0, damage=0.0)
        f1 = make_fighter(stock=stock1, damage=0.0, is_on_rebirth=rebirth1)
        return type("S", (), {"fighters": [f0, f1], "fight_on": fight_on,
                              "blast": None})()

    def test_garbage_stock_never_produces_a_huge_reward(self):
        from ssbu_gym.env import gym_reward
        cfg = gym_reward.RewardConfig()
        for prev, curr in ((160, 3), (3, -1), (-1, 255), (99, 0), (1000, 1)):
            r = gym_reward.compute_reward(self._snap(0, prev),
                                          self._snap(0, curr), cfg, 0)
            self.assertLess(abs(r), 20.0, (prev, curr, r))

    def test_losing_one_stock_pays_once(self):
        from ssbu_gym.env import gym_reward
        cfg = gym_reward.RewardConfig()
        r = gym_reward.compute_reward(self._snap(0, 3), self._snap(0, 2), cfg, 0)
        self.assertAlmostEqual(r, cfg.ko_bonus, places=5)
        r = gym_reward.compute_reward(self._snap(0, 3), self._snap(0, 1), cfg, 0)
        self.assertAlmostEqual(r, cfg.ko_bonus, places=5)     # capped at one
