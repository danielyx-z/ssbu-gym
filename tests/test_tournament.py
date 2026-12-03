"""The tournament format: groups, ranking, the bracket and a run without the game.

``play_game`` is a fake, so these tests exercise the real format code and the result bookkeeping
(no game, no ffmpeg, no display).
"""
import json
import os
import tempfile
import unittest

from ssbu_gym import arena, tournament


def entrant(name, sha=None):
    return tournament.Entrant(id=name, name=name, author="", version="1", character="donkey",
                              sha256=sha if sha is not None else f"sha-{name}")


def game(a, b, winner, stocks=(3, 3), score=(0.0, 0.0)):
    """One recorded group game in the shape :func:`tournament.rank_group` reads (``winner``: a player's name)."""
    return {"a": a, "b": b, "winner": "a" if winner == a else "b" if winner == b else None,
            "stocks": {"a": stocks[0], "b": stocks[1]},
            "score": {"a": score[0], "b": score[1]}}


def outcome(winner, **extra):
    out = {"winner": winner, "decided_by": "stocks" if winner else "draw", "void": False,
           "stocks": {"a": 3, "b": 0} if winner == "a" else {"a": 0, "b": 3} if winner == "b"
           else {"a": 1, "b": 1},
           "percent": {"a": 0.0, "b": 0.0}, "score": {"a": 0.0, "b": 0.0}}
    out.update(extra)
    return out


class FormatTests(unittest.TestCase):
    def test_group_sizes_for_two_to_twenty(self):
        for n in range(2, 21):
            sizes = tournament.group_sizes(n)
            self.assertEqual(sum(sizes), n, n)
            self.assertEqual(len(sizes), max(1, (n + 2) // 4), n)
            self.assertLessEqual(max(sizes) - min(sizes), 1, n)
            self.assertTrue(all(size > 0 for size in sizes), n)

    def test_deal_groups_has_everyone_once_and_skips_two(self):
        players = [entrant(f"p{i}") for i in range(6)]
        self.assertEqual(tournament.deal_groups(players[:2], seed=0), [])
        groups = tournament.deal_groups(players, seed=0)
        self.assertEqual([len(g) for g in groups], [3, 3])
        self.assertEqual(sorted(e.id for g in groups for e in g), [e.id for e in players])
        self.assertEqual([[e.id for e in g] for g in tournament.deal_groups(players, seed=0)],
                         [[e.id for e in g] for g in groups])

    def test_group_ranking_head_to_head_beats_stock_difference(self):
        players = [entrant("a"), entrant("b"), entrant("c"), entrant("d")]
        games = [
            game("a", "b", "a", stocks=(1, 0)),      # a beat b, the two end level on points
            game("c", "a", "c", stocks=(1, 0)),
            game("d", "a", "d", stocks=(1, 0)),
            game("b", "c", "b", stocks=(3, 0)),      # b's stock difference is much better
            game("d", "b", "d", stocks=(1, 0)),
            game("c", "d", "c", stocks=(1, 0)),
        ]
        order = [s.entrant.id for s in tournament.rank_group(players, games)]
        self.assertEqual(order, ["c", "d", "a", "b"])
        self.assertLess(order.index("a"), order.index("b"))

    def test_group_ranking_uses_stock_difference_then_score(self):
        players = [entrant("a"), entrant("b"), entrant("c")]
        # a beats b, b beats c, c beats a: head-to-head cannot separate them, so stock
        # difference decides (a +1, b 0, c -1)
        games = [
            game("a", "b", "a", stocks=(3, 1), score=(30, 0)),
            game("b", "c", "b", stocks=(3, 1), score=(20, 0)),
            game("c", "a", "c", stocks=(2, 1), score=(10, 0)),
        ]
        order = [s.entrant.id for s in tournament.rank_group(players, games)]
        self.assertEqual(order, ["a", "b", "c"])

        # equal stock difference (every player is +2 then -2): the accumulated score decides
        games = [
            game("a", "b", "a", stocks=(3, 1), score=(30, 0)),
            game("b", "c", "b", stocks=(3, 1), score=(20, 0)),
            game("c", "a", "c", stocks=(3, 1), score=(10, 0)),
        ]
        order = [s.entrant.id for s in tournament.rank_group(players, games)]
        self.assertEqual(order, ["a", "b", "c"])

    def test_bracket_byes_go_to_the_top_seeds(self):
        for n in range(2, 14):
            players = [entrant(f"p{i}") for i in range(1, n + 1)]
            slots = tournament.build_bracket(players)
            size = len(slots)
            self.assertEqual(size & (size - 1), 0)          # a power of two
            self.assertGreaterEqual(size, n)
            self.assertLess(size, 2 * n)
            self.assertEqual(sum(1 for s in slots if s is None), size - n)
            self.assertEqual(sorted(s.id for s in slots if s is not None),
                             sorted(p.id for p in players))

        players = [entrant(f"p{i}") for i in range(1, 6)]
        slots = tournament.build_bracket(players)
        bye_partners = set()
        for a, b in tournament.bracket_pairs(slots):
            if (a is None) != (b is None):
                bye_partners.add((a or b).id)
        self.assertEqual(bye_partners, {"p1", "p2", "p3"})

    def test_a_first_round_pair_from_one_group_is_separated(self):
        seeded = [tournament.Standing(entrant=entrant("g0w"), rank=1, group=0),
                  tournament.Standing(entrant=entrant("g1w"), rank=1, group=1),
                  tournament.Standing(entrant=entrant("g1r"), rank=2, group=1),
                  tournament.Standing(entrant=entrant("g0r"), rank=2, group=0)]
        slots = tournament.build_bracket(seeded)
        group = {s.entrant.id: s.group for s in seeded}
        first_round = [(a, b) for a, b in tournament.bracket_pairs(slots) if a and b]
        self.assertEqual(len(first_round), 2)
        for a, b in first_round:
            self.assertNotEqual(group[a.id], group[b.id])

    def test_plan_names_the_groups(self):
        lines = []
        tournament.print_plan([entrant("a"), entrant("b"), entrant("c")],
                              seed=0, steps=9000, say=lines.append)
        text = "\n".join(lines)
        self.assertIn("groups: 1", text)
        self.assertIn("group 1:", text)
        for name in ("a", "b", "c"):
            self.assertIn(name, text)
        lines = []
        tournament.print_plan([entrant("a"), entrant("b")], seed=0, steps=9000, say=lines.append)
        self.assertIn("straight final", "\n".join(lines))


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "tournament")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_group_stage_and_a_final_are_recorded(self):
        players = [entrant("a"), entrant("b"), entrant("c")]
        calls = []

        def play(spec):
            calls.append(spec.key)
            return outcome("a")

        result = tournament.run_tournament(players, self.out, seed=0, play_game=play,
                                           say=lambda line: None)
        self.assertTrue(result["complete"])
        self.assertEqual(result["games"], 4)
        self.assertEqual(calls, ["g0-m0", "g0-m1", "g0-m2", "ko-r0-m0-t0"])
        with open(os.path.join(self.out, "tournament.json")) as handle:
            doc = json.load(handle)
        self.assertTrue(doc["complete"])
        self.assertIn(doc["champion"], {"a", "b", "c"})
        self.assertEqual(len(doc["games"]), 4)
        with open(os.path.join(self.out, "standings.md")) as handle:
            standings = handle.read()
        self.assertIn("## Group 1", standings)
        self.assertIn("## Champion", standings)
        self.assertIn(f"**{result['champion']}**", standings)
        games = os.path.join(self.out, "games")
        self.assertEqual(len(os.listdir(games)), 4)
        self.assertTrue(any(name.startswith("04-") for name in os.listdir(games)))

    def test_a_knockout_draw_is_replayed_with_new_seeds_and_sides(self):
        players = [entrant("a"), entrant("b")]
        calls = []

        def play(spec):
            calls.append((spec.key, spec.seed, spec.a_side))
            return outcome(None if len(calls) <= 2 else "a")

        result = tournament.run_tournament(players, self.out, seed=3, play_game=play,
                                           say=lambda line: None)
        self.assertTrue(result["complete"])
        self.assertEqual(result["champion"], "a")
        self.assertEqual([c[0] for c in calls], ["ko-r0-m0-t0", "ko-r0-m0-t1", "ko-r0-m0-t2"])
        self.assertEqual(len({c[1] for c in calls}), 3)
        self.assertEqual({c[2] for c in calls}, {0, 1})

    def test_three_draws_let_the_higher_seed_advance(self):
        players = [entrant("a"), entrant("b")]
        calls = []

        def play(spec):
            calls.append(spec.key)
            return outcome(None)

        result = tournament.run_tournament(players, self.out, play_game=play, say=lambda line: None)
        self.assertTrue(result["complete"])
        self.assertEqual(result["champion"], "a")
        self.assertEqual(len(calls), 3)
        with open(os.path.join(self.out, "standings.md")) as handle:
            self.assertIn("higher seed", handle.read())

    def test_a_void_game_stops_the_run_and_is_not_recorded(self):
        players = [entrant("a"), entrant("b")]

        def play(spec):
            return {"void": True, "error": "the game did not start"}

        result = tournament.run_tournament(players, self.out, play_game=play, say=lambda line: None)
        self.assertFalse(result["complete"])
        self.assertTrue(result["stopped"])
        self.assertEqual(result["games"], 0)
        self.assertIsNone(result["champion"])
        with open(os.path.join(self.out, "tournament.json")) as handle:
            doc = json.load(handle)
        self.assertEqual(doc["games"], [])
        self.assertFalse(os.path.exists(os.path.join(self.out, "games")))

    def test_rerunning_resumes_without_replaying_finished_games(self):
        players = [entrant("a"), entrant("b"), entrant("c")]
        first, second = [], []

        def stop_third(spec):
            first.append(spec.key)
            return {"void": True, "error": "boom"} if len(first) == 3 else outcome("a")

        result = tournament.run_tournament(players, self.out, seed=0, play_game=stop_third,
                                           say=lambda line: None)
        self.assertTrue(result["stopped"])
        self.assertEqual(result["games"], 2)
        self.assertEqual(first, ["g0-m0", "g0-m1", "g0-m2"])

        def finish(spec):
            second.append(spec.key)
            return outcome("a")

        result = tournament.run_tournament(players, self.out, seed=0, play_game=finish,
                                           say=lambda line: None)
        self.assertTrue(result["complete"])
        self.assertEqual(second, ["g0-m2", "ko-r0-m0-t0"])
        self.assertEqual(result["games"], 4)

    def test_a_changed_entry_is_refused(self):
        players = [entrant("a"), entrant("b")]
        tournament.run_tournament(players, self.out, play_game=lambda spec: outcome("a"),
                                  say=lambda line: None)
        changed = [entrant("a"), entrant("b", sha="different")]
        with self.assertRaises(tournament.TournamentError):
            tournament.run_tournament(changed, self.out, play_game=lambda spec: outcome("a"),
                                      say=lambda line: None)

    def test_a_different_seed_is_refused(self):
        players = [entrant("a"), entrant("b")]
        tournament.run_tournament(players, self.out, seed=0, play_game=lambda spec: outcome("a"),
                                  say=lambda line: None)
        with self.assertRaises(tournament.TournamentError):
            tournament.run_tournament(players, self.out, seed=1, play_game=lambda spec: outcome("a"),
                                      say=lambda line: None)


class CliTests(unittest.TestCase):
    def test_arena_accepts_the_tournament_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = arena.main(["tournament", os.path.join(tmp, "missing"), "--out",
                               os.path.join(tmp, "out")])
        self.assertEqual(code, arena.EXIT_BAD_SETUP)


class GroupTableTests(unittest.TestCase):
    def test_knockout_games_never_count_in_a_group_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            players = [entrant(f"p{i}") for i in range(4)]
            done = tournament.run_tournament(players, tmp, play_game=lambda spec: outcome("a"), say=lambda *_: None)
            self.assertTrue(done["complete"])
            with open(os.path.join(tmp, "tournament.json")) as f:
                games = json.load(f)["games"]
            self.assertGreater(len(games), 6)
            for row in tournament.rank_group(players, games):
                self.assertEqual(row.played, 3)
            played = []
            again = tournament.run_tournament(players, tmp, play_game=lambda spec: played.append(spec),
                                              say=lambda *_: None)
            self.assertEqual((played, again["champion"]), ([], done["champion"]))


if __name__ == "__main__":
    unittest.main()
