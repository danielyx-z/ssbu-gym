# ssbu-gym

Write a bot for Super Smash Bros. Ultimate, test it on a hosted game, then train it for real on your own copy. It runs on the
open-source [ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp) runtime. Linux only, MIT licence, no game files
included.

## Quickstart (no game needed)

```bash
git clone <this repo> && cd ssbu-gym
./setup.sh                                   # once: makes .venv with numpy and gymnasium
. .venv/bin/activate

ssbu-arena init mybot --author "Your Name"   # a bot that already plays (--character samus for another fighter)
ssbu-arena check mybot                       # loads it in the tournament sandbox and tells you what to fix
ssbu-arena submit mybot                      # one real game on the organiser's runner: result.json + video
ssbu-arena pack mybot                        # mybot-0.1.0.zip, the file you send in
```

`submit` options: `--opponent cpu:9:robot` (CPU level 1 to 9 and fighter), `--seconds 30` (a shorter game), `--hd` (a
1280x720 video; the default is a small 640x360 one). Results land in `results/<bot>_v_<opponent>/`. A hosted run is a test,
not a ranking. Details: [`docs/QUICKSTART.md`](docs/QUICKSTART.md), [`docs/HOSTED.md`](docs/HOSTED.md).

## Train on your own game

Real training and evaluation need the game on your machine, built from **your own** dump with ssbu-recomp. No game files are
shared; the save the menus need is included.

1. Build [ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp) from your dump (its `BUILDING_LINUX.md`; one-off, about
   1.5 hours).
2. Add this project's runtime patches (seconds, no full rebuild):
   ```bash
   export SSBU_RECOMP_DIR=/path/to/ssbu-recomp
   ssbu-arena runtime apply && ssbu-arena runtime build
   ```
3. Check it: `ssbu-arena doctor`, then `ssbu-arena selfcheck` (one scripted game, verifies every memory read), then
   `ssbu-arena manifest check runtime/tournament.json` (same game and runtime as the tournament).
4. Train with `game.make_train_env()` ([`docs/TRAINING.md`](docs/TRAINING.md)), play your bot with
   `ssbu-arena run mybot --opponent cpu:7 --episodes 4`, and send in the zip from `pack`.

## Rules in one line

Any of 18 fighters, Final Destination, items off, 3 stocks or 3 minutes, 250 ms per decision, the opponent's controller
inputs are hidden. Full rules and the state your bot sees: [`docs/SUBMISSION.md`](docs/SUBMISSION.md),
[`docs/STATES.md`](docs/STATES.md).

## Documents

| | |
|---|---|
| [`docs/QUICKSTART.md`](docs/QUICKSTART.md) | first submission |
| [`docs/SUBMISSION.md`](docs/SUBMISSION.md) | format, state and action, limits, scoring |
| [`docs/STATES.md`](docs/STATES.md) | every state field (generated) |
| [`docs/TRAINING.md`](docs/TRAINING.md) | training and exporting to numpy |
| [`docs/ENVIRONMENT.md`](docs/ENVIRONMENT.md) | how the game connects, settings, save, troubleshooting |
| [`docs/HOSTED.md`](docs/HOSTED.md), [`docs/DOCKER.md`](docs/DOCKER.md) | using and hosting the test runner |

## Layout

```
src/ssbu_gym/         the package (launch, duel, rules, train, runner, ...)
example_submissions/  bot_starter, bot_dk_bc
tools/                run_local.py, train_loop.py, probe_objects.py, gen_*.py, docker_speed.py
runtime/              patches for ssbu-recomp, the save, tournament.json
docker/  tests/  docs/
```

Needs Linux (kernel 6.7+ for the sandbox, `/dev/shm`, X11) and Python 3.10+.
