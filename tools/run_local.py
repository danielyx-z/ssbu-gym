"""Run a submission folder on the real game, the way the tournament does: one game of 3 stocks, 5 minutes.

    python tools/run_local.py example_submissions/bot_starter            # against the level-7 CPU
    python tools/run_local.py example_submissions/bot_starter example_submissions/bot_dk_bc   # against another policy

Needs the game built (see README, `ssbu-arena doctor`).  This is the loop that
``ssbu-arena run`` wraps; read it to see how the env, your policy and the score fit.
A full game is 9000 decisions (about 2 minutes at speed 4); it ends sooner when a fighter loses its 3rd stock.
"""
import sys

from ssbu_gym import duel, launch, submission

mine = submission.load_policy(sys.argv[1])
other = submission.load_policy(sys.argv[2]) if len(sys.argv) > 2 else duel.CPU(7)
match = launch.DUEL_MATCH if len(sys.argv) > 2 else launch.SOLO_MATCH

with launch.Game(match, speed=4) as game:
    d = game.make_duel((mine, other))       # 3 stocks each, 9000 decisions on the clock (ssbu_gym.rules)
    state, info = d.reset(seed=0)          # states of both sides (ego-relative)
    while True:
        r = d.step()                        # asks each policy for act(state), steps 2 game frames
        if r.terminated or r.truncated:
            break
    winner, how = d.outcome()               # more stocks left, then lower damage, else a draw
    print(f"game over after {d.steps_taken} decisions ({r.end_reason}): "
          + ("draw" if winner is None else f"{'you' if winner == 0 else 'the opponent'} win(s) on {how}"))
    for name, s in zip(("you", "opponent"), d.scores):
        print(f"{name}: stocks left {s.stocks_left}  damage {s.percent:.0f}%  tiebreak {s.value:+.1f}  "
              f"dealt {s.dealt:.0f}  taken {s.taken:.0f}  KOs {s.kos}")
