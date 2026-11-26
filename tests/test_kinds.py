"""The game's name tables, the character-independent status groups, and object owners."""
import unittest

from ssbu_gym import kinds, objects


class TablesTest(unittest.TestCase):
    def test_every_id_met_on_the_real_game_has_its_name(self):
        seen_weapons = {21: "mario_fireball", 29: "link_boomerang", 31: "link_bowarrow", 37: "samus_cshot",
                        38: "samus_bomb", 43: "samus_supermissile", 77: "pikachu_dengeki", 129: "ganon_sword",
                        183: "robot_gyro", 184: "robot_gyro_holder"}
        for k, n in seen_weapons.items():
            self.assertEqual(kinds.weapon_name(k), n)
        self.assertEqual((kinds.item_name(120), kinds.item_name(156)), ("linkbomb", "linkarrow"))
        for k, n in {0: "mario", 1: "donkey", 3: "samus", 24: "ganon", 26: "roy", 45: "robot", 62: "cloud"}.items():
            self.assertEqual(kinds.fighter_name(k), n)
            self.assertEqual(kinds.fighter_kind(n), k)

    def test_status_ids_met_live(self):
        live = {0: "wait", 16: "fall_special", 27: "guard_on", 28: "guard", 39: "attack", 55: "catch",
                118: "cliff_catch", 181: "dead", 470: "standby", 478: "special_hi"}
        for k, n in live.items():
            self.assertEqual(kinds.status_name(k), n)

    def test_unknown_ids_get_a_numbered_name(self):
        self.assertEqual(kinds.weapon_name(99999), "weapon_99999")
        self.assertEqual(kinds.item_name(99999), "item_99999")
        self.assertEqual(kinds.status_name(481), "status_481")          # a fighter's own id needs the fighter

    def test_hash40(self):
        self.assertEqual(kinds.hash40("wait"), 0x47DEE83E5)
        self.assertEqual(kinds.motion_name(0x99C52257E), "attack_11")  # read live from Mario's jab
        self.assertEqual(kinds.motion_name(0x123), "0x123")


class StatusGroupTest(unittest.TestCase):
    def test_the_common_ids_are_the_same_group_for_every_character(self):
        for ch in ("donkey", "mario", "cloud", "ganon", "robot", "roy", "samus", "link", None):
            self.assertEqual(kinds.status_group(478, ch), "special_hi")
            self.assertEqual(kinds.status_group(28, ch), "shield")
            self.assertEqual(kinds.status_group(118, ch), "ledge")
            self.assertEqual(kinds.status_group(54, ch), "attack_air")
            self.assertEqual(kinds.status_group(181, ch), "ko")

    def test_a_fighters_own_statuses_join_the_matching_group(self):
        self.assertEqual(kinds.status_name(483, "cloud"), "special_hi2")
        self.assertEqual(kinds.status_group(483, "cloud"), "special_hi")
        self.assertEqual(kinds.status_group(486, "ganon"), "special_hi")      # special_hi_cling
        self.assertEqual(kinds.status_group(481, "roy"), "special_n")         # special_n_loop
        self.assertEqual(kinds.status_group(481, "mario"), "special_lw")
        self.assertEqual(kinds.status_group(481, "donkey"), "throw")          # super_lift_wait: cargo carry
        self.assertEqual(kinds.status_group(481, None), "special")
        self.assertEqual(kinds.status_name(483, "toonlink"), "special_hi_end")   # met live; uses Link's table
        self.assertEqual(kinds.status_group(483, "rockman"), "attack")            # rockbuster_shoot_wait

    def test_every_status_of_every_fighter_has_a_known_group(self):
        t = kinds._table()
        for k in t["status_common"]:
            self.assertIn(kinds.status_group(int(k)), kinds.STATUS_GROUPS)
        for f, own in t["status_fighter"].items():
            for k in own:
                self.assertIn(kinds.status_group(int(k), f), kinds.STATUS_GROUPS, (f, k))


def obj(pool, kind, owner=-1, x=0.0, y=0.0):
    return objects.GameObject(pool=pool, id=pool << 28, kind=kind, owner=owner, x=x, y=y, status_kind=0, status_flag=4)


class OwnerTest(unittest.TestCase):
    def test_a_weapon_names_its_own_owner(self):
        self.assertEqual(objects.infer_owner(obj(1, 21, owner=1), None, ("mario", "mario")), (1, "game"))

    def test_an_item_belongs_to_the_one_fighter_who_makes_it(self):
        o = obj(4, 120, x=30.0)
        self.assertEqual(objects.infer_owner(o, [(30, 0), (-30, 0)], ("mario", "link")), (1, "character"))

    def test_in_a_mirror_match_the_nearest_fighter_at_spawn_owns_it(self):
        o = obj(4, 120, x=-28.0, y=5.0)
        self.assertEqual(objects.infer_owner(o, [(30, 0), (-30, 0)], ("link", "link")), (1, "nearest"))

    def test_stage_objects_have_no_owner_and_other_items_go_to_the_nearest_fighter(self):
        self.assertEqual(objects.infer_owner(obj(3, 5), [(0, 0), (1, 0)], ("link", "mario")), (-1, "none"))
        # items are off in env matches, so an explosion item came from a fighter's move
        self.assertEqual(objects.infer_owner(obj(4, 130, x=40.0), [(-30, 0), (35, 0)], ("sheik", "fox")), (1, "nearest"))
        self.assertEqual(objects.infer_owner(obj(4, 130), None, None), (-1, "none"))

    def test_the_owner_is_decided_once_where_the_item_appeared(self):
        tr = objects.ObjectTracker()
        o = obj(4, 120, x=-28.0)
        a = tr.update([o], 10, fighters=[(30, 0), (-30, 0)], characters=("link", "link"))
        o2 = obj(4, 120, x=-20.0)                              # it flies toward the other Link
        b = tr.update([o2], 12, fighters=[(-21, 0), (-60, 0)], characters=("link", "link"))
        self.assertEqual((a[0]["owner"], b[0]["owner"]), (1, 1))
        self.assertEqual((b[0]["name"], b[0]["category"]), ("linkbomb", "item"))

    def test_a_hitbox_without_a_placed_centre_sits_on_its_object(self):
        h = objects.Hitbox(0, 5.0, 2.4, 361, 20, 0, 35)
        self.assertEqual((h.as_dict(3.0, 4.0)["x"], h.as_dict(3.0, 4.0)["y"]), (3.0, 4.0))
        h = objects.Hitbox(0, 5.0, 2.4, 361, 20, 0, 35, 9.0, 1.0)
        self.assertEqual((h.as_dict(3.0, 4.0)["x"], h.as_dict(3.0, 4.0)["y"]), (9.0, 1.0))


if __name__ == "__main__":
    unittest.main()
