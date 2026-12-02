# ssbu-gym

A Gymnasium environment and a small competition kit for Super Smash Bros.
Ultimate running on the [ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp)
runtime. You write a **policy**; it plays Donkey Kong against the CPU or against
someone else's policy.

> **Status: work in progress, local only.** Playing a policy against the CPU and
> against another policy both work on the real game (launch, menus, lockstep,
> reset, scoring, match runner, sample submission; 13 live tests). The sandbox
> and the `ssbu-arena` CLI (`validate`, `doctor`, `run`) work; the hosted runner (a test service, `docs/HOSTED.md`) is live and was tested end to end through a public tunnel. See "Status" in `docs/ENVIRONMENT.md`.

## Run your own copy (the real way to compete)

The hosted runner at the organiser's address is a **test service**: one match against the game's CPU, a result and a video, never
rankable. Real work (training, evaluating, comparing bots) happens on **your own machine** with your own build of the game:

1. Build the game from your own dump with [ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp) (`docs/ENVIRONMENT.md`).
2. Apply this project's runtime patches (`ssbu-arena runtime status | apply | build`, `runtime/README.md`).
3. Pin everything to the tournament manifest, so your results mean the same thing as everyone's:
   `ssbu-arena manifest check tournament.json` (game version, `main.elf` hash, ssbu-recomp commit and `runtime/` hash, match
   settings, plus Python / numpy / gymnasium versions as warnings). The organiser publishes `tournament.json`; it errors on a
   different game or runtime and warns on a different Python or numpy.
4. Pin your own bot's packages in `submission.json` (`"requires": ["numpy==2.1.3"]`, `docs/SUBMISSION.md`).

## Make a submission in five minutes (no game needed)

```bash
pip install -e ".[dev]"
ssbu-arena init mybot       # a folder with a bot that already plays; edit mybot/policy.py
ssbu-arena check mybot      # tells you in plain words what to fix
ssbu-arena pack mybot       # mybot-0.1.0.zip: the file you send in
```

Start with [`docs/QUICKSTART.md`](docs/QUICKSTART.md). Training a network on your own machine (and exporting it to
numpy): [`docs/TRAINING.md`](docs/TRAINING.md). The tournament's own check is also
`python -m ssbu_gym.submission examples/dk_bc` (`OK` and a mean decision time well under a millisecond).

## Play it on the game

Needs the game built from your own dump (`SSBU_RECOMP_DIR`, see
`docs/ENVIRONMENT.md`) with the RL patches (`ssbu-arena runtime status | apply | build`, see `runtime/README.md`):

```bash
SSBU_LIVE=1 pytest tests/test_live_game.py            # starts the game, several minutes
```

## A policy is this

```python
import numpy as np

class Policy:
    def reset(self):                       # start of every episode
        ...
    def act(self, state):                  # every 2 game frames
        # state["self"], state["opponent"], state["obs"] ... from your point of view
        return {"buttons": np.zeros(12),   # A B X Y L R ZL ZR PLUS MINUS DPAD_L DPAD_R  (ZL/ZR shield, L/R grab)
                "stick": (1.0, 0.0),       # run right
                "cstick": (0.0, 0.0)}
```

Put it in a folder with a `submission.json`, and that folder is a submission.

## The rules (tournament defaults)

| | |
|---|---|
| Character | **Donkey Kong, mirror match** (both sides). This is the current plan and is *not final*; the organiser announces it. The engine can run 18 characters (Mario, Link, Samus, Pikachu, R.O.B., Cloud, Ganondorf, Roy, Fox, Sheik, Mega Man, Snake, Peach, Diddy Kong, Toon Link, Villager, Donkey Kong, Falco, checked on the game), but `submission.json`'s `character` should say `"donkey"` unless the event says otherwise. |
| Stage | **Final Destination only** (`stage=end`): flat, no platforms, ledges at x = ±83.6, no hazards |
| Items, hazards | off |
| Game | **3 stocks, 5 minutes.** One game is one episode. It ends when a fighter loses its 3rd stock or when the 5-minute clock runs out (9000 decisions); a decision is 2 game frames (30 per second); the game waits for your bot |
| Who wins a game | more stocks left; equal stocks (at the clock): lower damage %; still equal: a draw |
| Match | several games; game points win 1, draw ½. More points wins; equal points: the higher tiebreak total `damage dealt − damage taken + 500 × (opponent deaths − your deaths)` |
| Opponent | the level-7 CPU, or another submission. Against another bot, sides alternate and every seed is played on both sides |
| Limits | 250 ms per decision (more than 10 % of a game's decisions late is a fault); 10 s hard limit per call; 200 MB, 5000 files; 4 GB memory |
| Sandbox | numpy and `ssbu_gym` only; no network, no file writes, no new processes |
| Faults | a crash, bad action (NaN, wrong shape), hang or too many late decisions **loses the game** (and costs 500 tiebreak points) |
| Buttons | A B X Y L R ZL ZR PLUS MINUS DPAD_L DPAD_R. **L/R are grab, ZL/ZR shield**, PLUS is ignored |
| Not exact | live results are mostly repeatable between two bots (the same seed and seats gave the same game, decision for decision, in 4 of 5 separate launches; a cold first launch deviated); the CPU keeps AI state between games and is not reproducible. Match results over several games are what count |

Stocks are counted by the arena from deaths (the game's own `stock` field is not a count); a bot reads
`state["self"]["stocks_left"]`, `state["opponent"]["stocks_left"]` and `state["time_left"]`. The rules live in one
module, `ssbu_gym/rules.py`. The match string leaves the game's own rule wide (255 stocks / 999 minutes) on purpose:
with `stock=3,time=5` the game ends the fight itself at the results screen and the in-fight reset between games is
refused. The tournament rule is enforced by the arena, so the HUD showing 255 does not change the score.
Full details: [`docs/SUBMISSION.md`](docs/SUBMISSION.md) sections 3 to 6.

## Documents

| | |
|---|---|
| [`docs/QUICKSTART.md`](docs/QUICKSTART.md) | first submission in five minutes: `init`, `check`, `pack` |
| [`docs/TRAINING.md`](docs/TRAINING.md) | train on your own machine (RL, cloning), export to numpy, submit |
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
  rules.py    the tournament rules in one place: 3 stocks, 5 minutes, who wins a game and a match
  duel.py     two-player play: policies, ego state, stock count, game end
  match.py    a series of episodes
  submission.py  load and validate a submission
  participant.py init / check / pack (what `ssbu-arena init|check|pack` run)
  helpers.py  Action builder and state helpers for writing a policy
  nn.py       export a torch model to .npz and run it with numpy
examples/     the sample submission
tests/        pure-function tests, and live tests that run the real game
```

## Requirements

**Linux only.** The sandbox (Landlock + seccomp, kernel 6.7+), the shared-memory bridge (`/dev/shm`, `/proc`), the
runtime patches, the viewer and the screen recording are Linux and X11. Python 3.10+, numpy and gymnasium. Playing live
also needs the game built from your own dump with the runtime's RL patches, and a display. macOS and Windows are not
supported: the no-game commands (`init`, `check --no-sandbox`, `pack`) use mostly portable code, but they import `fcntl`
and `ctypes` and this is untested; on Windows, WSL2 is also untested. No game files are in this repository.

Licence: MIT.

## Arena CLI

```
ssbu-arena validate my_submission
ssbu-arena doctor
ssbu-arena run my_submission --opponent cpu:7 --episodes 4    # 4 games; or --opponent other_submission
```

Submissions run sandboxed (no network, no writes, no new processes, no access to the game's memory) unless `--no-sandbox`;
this includes `validate`, which used to import the submission in the host process.

`run` exit codes: 0 complete, 1 the submission failed validation, 2 bad setup (bad option, no sandbox, bad spec),
3 incomplete (an episode could not be played even after restarting the game, or the run was interrupted). `--out` writes
a `ssbu-arena-result-v2` JSON: the rules, both competitors' names and content hashes, every game (seed, side, who won
and how, stocks left, damage, tiebreak scores, faults, late decisions, replays), the match summary (games won, points,
winner and whether games or the tiebreak decided it) and `complete`. `arena.read_result` also reads old v1 files
(the development rules: 255 stocks, 900-decision episodes, winner by score). A full game takes about 100 s at speed 4
when it goes the distance, so the default of 4 games is about 7 minutes at most.

Bigger game window: `launch.Game(..., window=(1600, 900))` or `ssbu-arena run ... --window 1600x900` (writes a private graphics.ini copy; the game's own is untouched; checked live).

Pin a tournament with `ssbu-arena manifest write tournament.json` (game version, runtime commit and tree hash, main.elf hash, match settings; write it from the `rl-runtime` branch) and `ssbu-arena manifest check tournament.json`.

The sample submission `examples/dk_bc` is the project's first behavioural clone of recorded Donkey Kong play (no reinforcement learning), exported to numpy with `ssbu-rl/src/rl/scripts/export_numpy_policy.py`.

## Examples

* `examples/starter/`: a 30-line hand-written submission folder (`submission.json` + `policy.py`). Copy it and edit.
* `examples/dk_bc/`: a behaviour-cloned recurrent policy (numpy only), the full-size example.
* `examples/run_local.py <submission> [other submission]`: plays one game of a submission on the real game against the CPU or another policy and prints who won.
* `examples/probe_objects.py <character>`: lists the projectile/item kinds a character makes (for mapping new ones).

Other characters and the unlocked save: see "Characters, the unlocked save and projectiles" in `docs/ENVIRONMENT.md`.

Watch a match: `ssbu-watch mybot` (runs it and opens the view beside the game), or attach to a running game with `ssbu-view` (`--compact` beside the game, `--mock` without one). See "The arena view" in `docs/ENVIRONMENT.md`.
