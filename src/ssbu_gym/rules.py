"""The tournament rules, in one place: what a game is, how it ends, who wins it, how a match is ranked.

Everything else (``duel``, ``match``, ``arena``, ``runner``, ``manifest``, the docs) takes its numbers and its
decision from here.  ``docs/SUBMISSION.md`` section 6 is the prose version of this module.

**A game** (one episode) is a 3-stock, 5-minute fight on Final Destination, items and hazards off.  The
two contestants may pick any of :data:`CHARACTERS`, so a game can be a mirror or two different fighters.  A
decision is 2 game frames (30 per second), so the 5-minute clock is ``GAME_STEPS`` = 9000 decisions.  The
game ends at whichever comes first:

* a fighter loses its 3rd stock (``END_STOCKS``);
* the clock runs out: 9000 decisions after the reset (``END_TIME``);
* the game ends the fight by itself (``END_GAME``; its own timer or stock count got there first).  With the wide
  rule below this should not happen: ``match.play_match`` treats it as a game failure (restart and replay, void
  if it keeps happening), never as a result.  A ``Duel`` used directly reports it as it stands.

Stocks are counted by the arena, not read from the game: a death is a transition into a KO status
(``status_kinds.KO_KINDS``), the same signal the score has always used, because the game's ``stock`` field is
not a reliable count (it reads -1, 0 or the configured count whatever happened).  ``stocks left = STOCKS -
deaths``.

**Who wins a game** (:func:`decide`), as in Smash's own timed stock rule: more stocks left wins; equal stocks:
the lower damage percent wins; still equal (or both lost their last stock on the same decision): a draw.
A policy fault (see ``match``) loses the game whatever the stocks say.

**A match** is several games.  Game points: win 1, draw 0.5, loss 0.  More points wins the match; equal points:
the higher tiebreak total wins; still equal: a draw.  The tiebreak (and diagnostic) score of a game is the old
development score, ``dealt - taken + 500 * (kos - deaths)``, minus ``FAULT_PENALTY`` for a fault.
"""
from __future__ import annotations

#: Stocks each fighter starts a game with.
STOCKS = 3
#: The game clock, in minutes of game time.
MATCH_MINUTES = 5
#: Game frames per second and per decision.
GAME_FPS = 60
FRAME_SKIP = 2
DECISIONS_PER_SECOND = GAME_FPS // FRAME_SKIP                      # 30
#: Decisions in a full game: the 5-minute clock (9000).
GAME_STEPS = MATCH_MINUTES * 60 * DECISIONS_PER_SECOND
#: Game frames in a full game (18000).
GAME_FRAMES = GAME_STEPS * FRAME_SKIP

#: Internal names of the fighters a contestant may name in ``submission.json`` ("character"); the two players may
#: differ.  ``launch.solo_match`` takes the same names.  Every fighter that is not DLC, except Ice Climbers, Pokemon
#: Trainer and the Mii Fighters (more than one body, or set up per player).
CHARACTERS = tuple((
    "mario donkey link samus samusd yoshi kirby fox pikachu luigi ness captain purin peach daisy koopa "
    "sheik zelda mariod pichu falco marth lucina younglink ganon mewtwo roy chrom gamewatch metaknight "
    "pit pitb szerosuit wario snake ike diddy lucas sonic dedede pikmin lucario robot toonlink wolf "
    "murabito rockman wiifit rosetta littlemac gekkouga palutena pacman reflet shulk koopajr duckhunt ryu "
    "ken cloud kamui bayonetta inkling ridley simon richter krool shizue gaogaen"
).split())

#: Tiebreak score: points per stock taken / lost.
DEATH_WEIGHT = 500.0
#: Tiebreak points a faulting policy loses in the game it faulted in (one stock).
FAULT_PENALTY = DEATH_WEIGHT

#: Match points per game.
WIN_POINTS, DRAW_POINTS, LOSS_POINTS = 1.0, 0.5, 0.0

#: How a game ended (``Episode.end_reason``).
END_STOCKS = "stocks"           # a fighter lost its last stock
END_TIME = "time"               # the 5-minute clock ran out
END_GAME = "game_end"           # the game ended the fight itself (a match replays it)

#: How a game was decided (``Episode.decided_by``).
BY_STOCKS, BY_DAMAGE, BY_DRAW, BY_FAULT = "stocks", "damage", "draw", "fault"

#: The game's own match rule, deliberately wide.  It is NOT the tournament rule: the arena ends the game in
#: Python at 3 stocks or 9000 decisions (:data:`STOCKS`, :data:`GAME_STEPS`).  With ``stock=3,time=5`` the game
#: ends the fight itself (results screen) at the 3rd stock or its own timer, and the in-fight rematch the
#: lockstep reset uses is then refused ("no live fight"), so the next game cannot start.  Measured on the real
#: game 2026-12-01 with a 5-minute game timer: it fired at 8998 decisions and the following reset was refused.
#: (That is a historical measurement, not the arena's rule: the arena now ends a game at 9000 decisions.)  The
#: HUD therefore shows 255 stocks / 999 minutes; the arena's own score and ``time_left`` are the tournament's.
GAME_RULE_STOCK, GAME_RULE_MINUTES = 255, 999
MATCH_RULES = f"stock={GAME_RULE_STOCK},time={GAME_RULE_MINUTES}"

SCORE_FORMULA = (f"game: more stocks left (of {STOCKS}) wins, then lower damage %, else draw; a policy fault loses "
                 f"the game. match: game points (win 1, draw 0.5), then the tiebreak total of "
                 f"dealt - taken + {DEATH_WEIGHT:.0f} * (kos - deaths) - {FAULT_PENALTY:.0f} per fault")

#: For results and the manifest.
RULES = {"stocks": STOCKS, "minutes": MATCH_MINUTES, "frame_skip": FRAME_SKIP,
         "decisions_per_second": DECISIONS_PER_SECOND, "game_steps": GAME_STEPS,
         "death_weight": DEATH_WEIGHT, "fault_penalty": FAULT_PENALTY,
         "points": {"win": WIN_POINTS, "draw": DRAW_POINTS, "loss": LOSS_POINTS}}


def stocks_left(deaths: int, stocks: int = STOCKS) -> int:
    return max(0, int(stocks) - int(deaths))


def steps_for(minutes: float, frame_skip: int = FRAME_SKIP) -> int:
    """Decisions in ``minutes`` of game time."""
    return int(round(float(minutes) * 60 * GAME_FPS / int(frame_skip)))


def _stocks(score: dict) -> int:
    if "stocks_left" in score:
        return int(score["stocks_left"])
    return stocks_left(int(score.get("deaths", 0)))


def decide(a: dict, b: dict) -> tuple:
    """``(winner, decided_by)`` of one game from both sides' score dicts (``duel.Score.as_dict()``).

    ``winner`` is ``"a"``, ``"b"`` or ``None`` (a draw).  More stocks left wins; equal stocks: lower
    ``percent`` (damage at the end, to 0.1 %) wins; else a draw.  Both out of stocks (they lost their
    last stock on the same decision) is a draw."""
    sa, sb = _stocks(a), _stocks(b)
    if sa != sb:
        return ("a" if sa > sb else "b"), BY_STOCKS
    if sa == 0:
        return None, BY_DRAW
    pa, pb = round(float(a.get("percent", 0.0)), 1), round(float(b.get("percent", 0.0)), 1)
    if pa != pb:
        return ("a" if pa < pb else "b"), BY_DAMAGE
    return None, BY_DRAW


def points(result: str | None, who: str) -> float:
    """Match points ``who`` ("a"/"b") gets for a game whose winner is ``result``."""
    if result is None:
        return DRAW_POINTS
    return WIN_POINTS if result == who else LOSS_POINTS
