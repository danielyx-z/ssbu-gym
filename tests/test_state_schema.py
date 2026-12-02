import unittest

from ssbu_gym import state_schema, submission


class StateSchemaTest(unittest.TestCase):
    def test_synthetic_states_match_the_documented_shape(self):
        states = submission.synthetic_states(12)
        for st in states:
            state_schema.check_state(st)
        self.assertTrue(any(st["projectiles"] for st in states))

    def test_a_missing_or_undocumented_key_is_reported(self):
        st = submission.synthetic_states(1)[0]
        bad = dict(st)
        del bad["stage"]
        with self.assertRaises(state_schema.StateError):
            state_schema.check_state(bad)
        bad = dict(st, surprise=1)
        with self.assertRaises(state_schema.StateError):
            state_schema.check_state(bad)

    def test_every_documented_fighter_field_is_in_the_game_schema(self):
        from ssbu_gym.memory import schema
        for name in state_schema.FIGHTER:
            added = {"character", "status_name", "status_group", "hitboxes", "hitlag", "motion", "motion_frame",
                     "motion_end", "stocks_left",
                     "shield_hp", "shield_max", "hitstun_frames", "hit_status", "ledge_grabs", "resources"}
            self.assertTrue(name in added or name in schema.FIELD_NAMES, name)

    def test_describe_lists_everything(self):
        text = state_schema.describe()
        for k in list(state_schema.STATE) + ["hitboxes", "kbg", "status_group", "owner_source", "category"]:
            self.assertIn(k, text)

    def test_describe_says_the_controller_fields_are_self_only(self):
        text = state_schema.describe()
        self.assertIn("self-only", text)
        self.assertIn("buttons", text)

    def test_the_opponent_must_not_carry_controller_fields(self):
        st = submission.synthetic_states(1)[0]
        state_schema.check_state(st)                         # self has them, the opponent has not
        bad = dict(st, opponent=dict(st["opponent"], buttons=1))
        with self.assertRaises(state_schema.StateError) as cm:
            state_schema.check_state(bad)
        self.assertIn("controller input", str(cm.exception))
        bad = dict(st, self={k: v for k, v in st["self"].items() if k != "buttons"})
        with self.assertRaises(state_schema.StateError):
            state_schema.check_state(bad)                   # self still requires them


    def test_a_fighter_hitbox_must_have_its_position(self):
        st = next(s for s in submission.synthetic_states(8) if s["self"]["hitboxes"])
        state_schema.check_state(st)
        bad = dict(st, self=dict(st["self"], hitboxes=[{k: v for k, v in st["self"]["hitboxes"][0].items() if k != "x"}]))
        with self.assertRaises(state_schema.StateError):
            state_schema.check_state(bad)


if __name__ == "__main__":
    unittest.main()
