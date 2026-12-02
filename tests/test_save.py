import os
import tempfile
import unittest
from unittest import mock

from ssbu_gym import launch


class SaveRestoreTest(unittest.TestCase):
    def restore(self, target, env):
        game = launch.Game.__new__(launch.Game)
        game.userdata, game.log = None, print
        with mock.patch.dict(os.environ, dict(env, SSBU_SAVE_TARGET=target)):
            if "SSBU_SAVE_BACKUP" not in env:
                os.environ.pop("SSBU_SAVE_BACKUP", None)
            game._restore_save()

    def test_the_shipped_save_is_the_default_and_the_old_one_is_kept_once(self):
        shipped = open(launch.BUNDLED_SAVE, "rb").read()
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "save", "system_data.bin")
            self.restore(target, {})
            self.assertEqual(open(target, "rb").read(), shipped)
            self.assertFalse(os.path.exists(target + ".before-ssbu-gym"))
            for mine in (b"mine", b"rewritten by a session"):
                open(target, "wb").write(mine)
                self.restore(target, {})
            self.assertEqual(open(target + ".before-ssbu-gym", "rb").read(), b"mine")
            self.assertEqual(open(target, "rb").read(), shipped)

    def test_an_empty_variable_leaves_the_save_alone(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "system_data.bin")
            open(target, "wb").write(b"mine")
            self.restore(target, {"SSBU_SAVE_BACKUP": ""})
            self.assertEqual(open(target, "rb").read(), b"mine")


class RefuseSecondGameTest(unittest.TestCase):
    def test_start_refuses_while_another_game_runs(self):
        game = launch.Game.__new__(launch.Game)
        game._game = None
        with mock.patch.object(launch, "game_pids", return_value=[4242]):
            with self.assertRaises(launch.LaunchError) as cm:
                game.start()
        self.assertIn("already running", str(cm.exception))
