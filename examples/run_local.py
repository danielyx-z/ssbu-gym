"""Run a submission folder on the real game, the way the tournament does.

    python examples/run_local.py examples/starter            # against the level-7 CPU
    python examples/run_local.py examples/starter examples/dk_ppo_v21   # against another policy

Needs the game built (see README, `ssbu-arena doctor`).  This is the loop that
``ssbu-arena run`` wraps; read it to see how the env, your policy and the score fit.
"""
import sys

from ssbu_gym import duel, launch, submission

mine = submission.load_policy(sys.argv[1])
other = submission.load_policy(sys.argv[2]) if len(sys.argv) > 2 else duel.CPU(7)
match = launch.DUEL_MATCH if len(sys.argv) > 2 else launch.SOLO_MATCH

with launch.Game(match, speed=4) as game:
    d = game.make_duel((mine, other), max_steps=600)
    state, info = d.reset(seed=0)          # states of both sides (ego-relative)
    for _ in range(600):
        r = d.step()                        # asks each policy for act(state), steps 2 game frames
        if r.terminated or r.truncated:
            break
    for name, s in zip(("you", "opponent"), d.scores):
        print(f"{name}: score {s.value:+.1f}  dealt {s.dealt:.0f}  taken {s.taken:.0f}  KOs {s.kos}")
