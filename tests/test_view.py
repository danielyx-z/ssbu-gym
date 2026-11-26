"""The arena view: its logic without a display, plus a Tk smoke test when a display exists."""
import json
import os
import tempfile
import time
import unittest

from ssbu_gym.scripts import live_view as lv
from ssbu_gym.scripts import view


def frame(d0=0.0, d1=0.0, st0=0, st1=0, objects=()):
    f = lambda i, d, st: {"entry_id": i, "kind": i, "x": -36.0 + 72 * i, "y": 0.0, "facing": 1.0, "damage": d,
                          "action_state": st, "action_frame": 0.0, "on_ground": 1, "is_actionable": 1,
                          "hitstun": 0, "shield": 0, "jumps_left": 2, "is_on_rebirth": 0, "buttons": 0,
                          "stick_x": 0.0, "stick_y": 0.0, "cstick_x": 0.0, "cstick_y": 0.0, "trigger": 0.0}
    return lv.FrameModel(header={"seq": 1, "fight_on": 1, "match_state": 1, "stage_id": 3, "game_frame": 1,
                                 "blast": (-240, 240, 180, -140)},
                         fighters=[f(0, d0, st0), f(1, d1, st1)], objects=list(objects))


class AnalyzerTest(unittest.TestCase):
    def test_a_hit_is_logged_with_its_damage_and_flashes(self):
        a = view.Analyzer()
        a.update(frame(), None, 0.0)
        a.update(frame(d1=6.3), None, 1.0)
        self.assertIn("takes 6.3%", a.log[-1][2])
        self.assertEqual(a.log[-1][1], 1)
        self.assertEqual(len(a.flashes), 1)
        a.update(frame(d1=6.3), None, 2.5)
        self.assertEqual(a.flashes, [])                      # a flash lasts under a second

    def test_a_ko_is_counted_once(self):
        a = view.Analyzer()
        a.update(frame(), None, 0.0)
        for t in (1.0, 1.1, 1.2):
            a.update(frame(st0=181), None, t)
        self.assertEqual(a.kos, [1, 0])

    def test_projectile_spawn_is_logged_once(self):
        o = lv.BattleObject(pool=1, oid=1, x=0, y=0, name="mario_fireball", owner=0,
                            hitboxes=[{"damage": 5.0, "size": 2.4, "angle": 361, "kbg": 20, "fkb": 0, "bkb": 35}])
        a = view.Analyzer()
        for t in (0.0, 0.1, 0.2):
            a.update(frame(objects=[o]), None, t)
        spawns = [e for e in a.log if "spawns" in e[2]]
        self.assertEqual(len(spawns), 1)
        self.assertIn("5.0%/r2.4", spawns[0][2])

    def test_only_notable_state_changes_are_logged_unless_verbose(self):
        a = view.Analyzer()
        a.update(frame(st0=0), None, 0.0)
        a.update(frame(st0=10), None, 0.1)               # a jump squat: quiet
        quiet = len(a.log)
        a.verbose = True
        a.update(frame(st0=0), None, 0.2)
        self.assertGreater(len(a.log), quiet)


class HelperTest(unittest.TestCase):
    def test_damage_colour_runs_from_white_to_red(self):
        self.assertEqual(view.damage_color(0), "#e8eef7")
        self.assertEqual(view.damage_color(500), "#ef4444")

    def test_layout_wide_and_narrow_fit_inside_the_window(self):
        for w, h in ((1280, 760), (620, 720), (1920, 1000)):
            L = view.layout(w, h)
            for k, v in L.items():
                if k == "wide":
                    continue
                self.assertTrue(0 <= v[0] <= v[2] <= w and 0 <= v[1] <= v[3] <= h + 60, (w, h, k, v))
            self.assertEqual(L["wide"], w >= 1000)

    def test_freshness_labels(self):
        st = {"age": 0.3}
        self.assertEqual(view.freshness(0, None, False, 0)[0], "NO GAME")
        self.assertEqual(view.freshness(0, None, True, 0.1)[0], "LIVE")
        self.assertEqual(view.freshness(0, st, True, 5.0)[0], "LOCKSTEP")
        self.assertEqual(view.freshness(0, None, True, 5.0)[0], "STALE")

    def test_status_file_round_trip_and_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            self.assertIsNone(view.read_status(p))
            json.dump({"written": time.time() - 2, "step": 5}, open(p, "w"))
            s = view.read_status(p)
            self.assertEqual(s["step"], 5)
            self.assertGreaterEqual(s["age"], 1.9)
            open(p, "w").write("{not json")
            self.assertIsNone(view.read_status(p))

    def test_conditions_chips(self):
        f = frame(st0=16).fighters[0]
        f["on_ground"] = 0
        labels = [c[0] for c in view.conditions(f)]
        self.assertEqual(labels[0], "AIR")
        self.assertIn("HELPLESS", labels)


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a display")
class TkSmokeTest(unittest.TestCase):
    def test_draws_wide_and_narrow_from_the_mock(self):
        import tkinter as tk
        for compact in (False, True):
            root = tk.Tk()
            try:
                with tempfile.TemporaryDirectory() as d:
                    ms = view.MockStatus(os.path.join(d, "s.json"))
                    ms.write()
                    v = view.View(root, lv.MockSource(hz=60.0), status_path=ms.path, width=620 if compact else 1280,
                                  height=720, compact=compact, place_adjacent=False, topmost=False)
                    root.update_idletasks()                  # (update() would chase the redraw timer forever)
                    for _ in range(5):
                        v.tick()
                    root.update_idletasks()
                    self.assertTrue(v.ever)
                    self.assertGreater(len(v.c.find_all()), 100)
            finally:
                root.destroy()


if __name__ == "__main__":
    unittest.main()
