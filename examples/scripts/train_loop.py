"""A minimal training loop: random actions against the CPU on the real game.

    python examples/scripts/train_loop.py

Needs the game built (see docs/TRAINING.md).  ``info["state"]`` is the same dict a
submission's ``act(state)`` gets in the tournament, so a policy can be written against
it directly; here the action is just sampled.  A full game is 5400 decisions; this
example uses 600 so an episode finishes quickly.
"""
from ssbu_gym import launch

EPISODES = 3
STEPS = 600

with launch.Game(launch.SOLO_MATCH, speed=4) as game:
    env = game.make_train_env(max_steps=STEPS)
    for episode in range(EPISODES):
        obs, info = env.reset(seed=episode)
        total, done = 0.0, False
        while not done:
            obs, reward, terminated, truncated, info = env.step(env.action_space.sample())
            total += reward
            done = terminated or truncated
        state = info["state"]
        print(f"episode {episode}: reward {total:+.1f}  steps {state['step']}  "
              f"stocks {state['self']['stocks_left']}-{state['opponent']['stocks_left']}  "
              f"end {info.get('end_reason')}")
    env.close()
