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
            self.assertTrue(name == "character" or name in schema.FIELD_NAMES, name)

    def test_describe_lists_everything(self):
        text = state_schema.describe()
        for k in list(state_schema.STATE) + ["hitboxes", "kbg"]:
            self.assertIn(k, text)


if __name__ == "__main__":
    unittest.main()
