# ssbu-gym

A Gymnasium environment and a small competition kit for Super Smash Bros.
Ultimate running on the [ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp)
runtime. You write a **policy**; it plays Donkey Kong against the CPU or against
someone else's policy.

> **Status: work in progress, local only.** The environment core, the
> two-player duel, the match runner and the submission tools are written and
> tested without a game. Two policies playing each other on a live game has not
> been run yet. See "Status" in `docs/ENVIRONMENT.md`.

## Try it (no game needed)

```bash
pip install -e ".[dev]"
python -m ssbu_gym.submission examples/dk_ppo_v21     # checks the sample submission
pytest                                                # unit tests, mock game
```

Expected: `OK`, mean decision time well under a millisecond, and the tests passing.

## A policy is this

```python
import numpy as np

class Policy:
    def reset(self):                       # start of every episode
        ...
    def act(self, state):                  # every 2 game frames
        # state["self"], state["opponent"], state["obs"] ... from your point of view
        return {"buttons": np.zeros(12),   # A B X Y L R ZL ZR PLUS MINUS DPAD_L DPAD_R
                "stick": (1.0, 0.0),       # run right
                "cstick": (0.0, 0.0)}
```

Put it in a folder with a `submission.json`, and that folder is a submission.

## Documents

| | |
|---|---|
| [`docs/SUBMISSION.md`](docs/SUBMISSION.md) | the format, the state and action reference, limits, scoring, how to check and test a submission |
| [`docs/ENVIRONMENT.md`](docs/ENVIRONMENT.md) | how the game, the state and the pads connect; mock env; one policy or two on a live game; what is and is not done |
| [`docs/PLAN.md`](docs/PLAN.md) | the design plan and decisions |
| [`examples/dk_ppo_v21/`](examples/dk_ppo_v21) | a complete working submission: a GRU policy (behaviour cloning then PPO), numpy only |

## Layout

```
src/ssbu_gym/
  env/        Gymnasium env, observation, action, reward, mock game
  memory/     the state block layout and the reader
  input/      reset client, lockstep gate, pads
  duel.py     two-player play: policies, ego state, scoring
  match.py    a series of episodes, sides alternating
  submission.py  load and validate a submission
examples/     the sample submission
tests/        unit tests (no game)
```

## Requirements

Python 3.10+, numpy, gymnasium. Playing live also needs Linux, the game built
from your own dump with the runtime's RL patches, and a display. No game files
are in this repository.

Licence: MIT.
