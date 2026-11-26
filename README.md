# ssbu-gym

A Gymnasium environment and a small competition kit for Super Smash Bros.
Ultimate running on the [ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp)
runtime. You write a **policy**; it plays Donkey Kong against the CPU or against
someone else's policy.

> **Status: work in progress, local only.** Playing a policy against the CPU and
> against another policy both work on the real game (launch, menus, lockstep,
> reset, scoring, match runner, sample submission; 13 live tests). The sandbox
> and the `ssbu-arena` CLI (`validate`, `doctor`, `run`) work; the hosted runner is not built. See "Status" in `docs/ENVIRONMENT.md`.

## Check a submission (no game)

```bash
pip install -e ".[dev]"
python -m ssbu_gym.submission examples/dk_bc     # format, speed, action shape
```

Expected: `OK` and a mean decision time well under a millisecond.

## Play it on the game

Needs the game built from your own dump (`SSBU_RECOMP_DIR`, see
`docs/ENVIRONMENT.md`):

```bash
SSBU_LIVE=1 pytest tests/test_live_game.py            # starts the game, about 1 minute
```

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
| [`docs/ENVIRONMENT.md`](docs/ENVIRONMENT.md) | how the game, the state and the pads connect; launching the game; playing the CPU; what works and what does not |
| [`docs/PLAN.md`](docs/PLAN.md) | the design plan and decisions |
| [`examples/dk_bc/`](examples/dk_bc) | a complete working submission: a GRU policy (behaviour cloning only, a modest baseline), numpy only |

## Layout

```
src/ssbu_gym/
  env/        Gymnasium env, observation, action, reward
  memory/     the state block layout and the reader
  input/      reset client, lockstep gate, pads
  launch.py   start the game and reader, walk the menus
  duel.py     two-player play: policies, ego state, scoring
  match.py    a series of episodes
  submission.py  load and validate a submission
examples/     the sample submission
tests/        pure-function tests, and live tests that run the real game
```

## Requirements

Python 3.10+, numpy, gymnasium. Playing live also needs Linux, the game built
from your own dump with the runtime's RL patches, and a display. No game files
are in this repository.

Licence: MIT.

## Arena CLI

```
ssbu-arena validate my_submission
ssbu-arena doctor
ssbu-arena run my_submission --opponent cpu:7 --episodes 10   # or --opponent other_submission
```

Submissions run sandboxed (no network, no writes, no access to the game's memory) unless `--no-sandbox`.

Bigger game window: `launch.Game(..., window=(1600, 900))` or `ssbu-arena run ... --window 1600x900` (writes a private graphics.ini copy; the game's own is untouched; checked live).

Pin a tournament with `ssbu-arena manifest write tournament.json` (game version, runtime commit and tree hash, main.elf hash, match settings; write it from the `rl-runtime` branch) and `ssbu-arena manifest check tournament.json`.

The sample submission `examples/dk_bc` is the project's first behavioural clone of recorded Donkey Kong play (no reinforcement learning), exported to numpy with `ssbu-rl/src/rl/scripts/export_numpy_policy.py`.

## Examples

* `examples/starter/`: a 30-line hand-written submission folder (`submission.json` + `policy.py`). Copy it and edit.
* `examples/dk_bc/`: a behaviour-cloned recurrent policy (numpy only), the full-size example.
* `examples/run_local.py <submission> [other submission]`: plays a submission on the real game against the CPU or another policy and prints the scores.
* `examples/probe_objects.py <character>`: lists the projectile/item kinds a character makes (for mapping new ones).

Other characters and the unlocked save: see "Characters, the unlocked save and projectiles" in `docs/ENVIRONMENT.md`.

Watch a match: `python -m ssbu_gym.scripts.view` (or `ssbu-view`; `--compact` beside the game, `--mock` without one). See "The arena view" in `docs/ENVIRONMENT.md`.
