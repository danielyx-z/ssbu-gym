"""The self-check's pure checks (fake records, no game) and its CLI dispatch."""
import unittest
from unittest import mock

from ssbu_gym import arena, selfcheck, submission


def fighter(**kw):
    base = {"x": 0.0, "y": 0.0, "jumps_left": 1, "action_state": 0, "status_name": "wait",
            "status_group": "wait", "shield_hp": 50.0, "shield_max": 50.0, "hit_status": 0,
            "damage": 0.0, "hitstun_frames": 0.0, "hitlag": 0, "motion": "", "hitboxes": [],
            "resources": {"punch_charge": 0.0}}
    base.update(kw)
    return base


def state(me=None, other=None, time_left=700):
    return {"self": fighter(**(me or {})), "opponent": fighter(**(other or {})), "time_left": time_left}


def records(states):
    return selfcheck.Records(list(states), list(states))


class SchemaCheckTest(unittest.TestCase):
    def test_real_shaped_states_pass(self):
        states = submission.synthetic_states(3)
        self.assertTrue(selfcheck.check_state_schema(selfcheck.Records(states, states))[0])

    def test_a_bad_state_fails_with_the_reason(self):
        states = submission.synthetic_states(3)
        bad = dict(states[1], surprise=1)
        ok, detail = selfcheck.check_state_schema(selfcheck.Records([states[0], bad], [states[0]]))
        self.assertFalse(ok)
        self.assertIn("undocumented", detail)


class CheckTest(unittest.TestCase):
    def test_the_walking_player_moves(self):
        moving = [state(other={"x": 30.0 - i * 2.0}) for i in range(40)]
        self.assertTrue(selfcheck.check_positions(records(moving))[0])
        still = [state(other={"x": 30.0}) for _ in range(40)]
        self.assertFalse(selfcheck.check_positions(records(still))[0])

    def test_jumps_left_decreases_after_the_jump(self):
        jumped = [state(other={"jumps_left": 1 if i < 241 else 0}) for i in range(300)]
        self.assertTrue(selfcheck.check_jumps(records(jumped))[0])
        never = [state(other={"jumps_left": 1}) for _ in range(300)]
        self.assertFalse(selfcheck.check_jumps(records(never))[0])

    def test_action_state_and_status_name_change(self):
        changed = [state(me={"action_state": 0, "status_name": "wait"}),
                   state(me={"action_state": 39, "status_name": "attack"})]
        self.assertTrue(selfcheck.check_status_changes(records(changed))[0])
        same = [state(me={"action_state": 0, "status_name": "wait"}) for _ in range(3)]
        self.assertFalse(selfcheck.check_status_changes(records(same))[0])

    def test_shield_starts_full_and_drains(self):
        shielding = [state(me={"status_group": "shield", "shield_hp": 50.0 - i}) for i in range(5)]
        self.assertTrue(selfcheck.check_shield(records(shielding))[0])
        no_shield = [state() for _ in range(3)]
        self.assertFalse(selfcheck.check_shield(records(no_shield))[0])

    def test_hit_status_two_on_the_dodge(self):
        self.assertTrue(selfcheck.check_dodge(records([state(), state(me={"hit_status": 2})]))[0])
        self.assertFalse(selfcheck.check_dodge(records([state(), state()]))[0])

    def test_punch_charge_rose(self):
        charged = [state(me={"resources": {"punch_charge": v}}) for v in (0.0, 1.0, 2.0)]
        self.assertTrue(selfcheck.check_punch_charge(records(charged))[0])
        flat = [state(me={"resources": {"punch_charge": 0.0}}) for _ in range(3)]
        self.assertFalse(selfcheck.check_punch_charge(records(flat))[0])

    def test_damage_hitstun_and_hitlag_after_a_hit(self):
        hit = [state(me={"damage": 0.0}),
               state(me={"damage": 12.0, "hitstun_frames": 8.0, "hitlag": 3})]
        self.assertTrue(selfcheck.check_hit_landed(records(hit))[0])
        untouched = [state() for _ in range(3)]
        self.assertFalse(selfcheck.check_hit_landed(records(untouched))[0])

    def test_attack_hitboxes_seen(self):
        self.assertTrue(selfcheck.check_hitboxes(records([state(), state(other={"hitboxes": [{"x": 1}]})]))[0])
        self.assertFalse(selfcheck.check_hitboxes(records([state(), state()]))[0])

    def test_motion_name_is_non_empty(self):
        self.assertTrue(selfcheck.check_motion(records([state(), state(me={"motion": "attack_11"})]))[0])
        self.assertFalse(selfcheck.check_motion(records([state(), state()]))[0])

    def test_time_left_decreases(self):
        self.assertTrue(selfcheck.check_time_left(records([state(time_left=700), state(time_left=699)]))[0])
        self.assertFalse(selfcheck.check_time_left(records([state(time_left=700), state(time_left=700)]))[0])

    def test_evaluate_reports_failures_and_returns_one(self):
        said = []
        self.assertEqual(selfcheck.evaluate(records([state()]), say=said.append), 1)
        self.assertTrue(any(line.startswith("[FAIL]") for line in said))


class CliTest(unittest.TestCase):
    def test_selfcheck_dispatches_to_run(self):
        for rc in (0, 1, 2):
            with mock.patch.object(selfcheck, "run", return_value=rc) as run:
                self.assertEqual(arena.main(["selfcheck"]), rc)
                run.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
