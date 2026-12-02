# ssbu-gym

A Gymnasium environment and a small competition kit for Super Smash Bros. Ultimate running on the
[ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp) runtime. You write a **policy**; it plays your fighter against
the game's CPU or against someone else's policy. Linux only; MIT licence; no game files are in this repository.

## Three ways to use it

| | needs the game | what you get |
|---|---|---|
| **Make and check a bot** | no | `ssbu-arena init / check / pack`: a bot folder, plain-words checks, the zip to send in |
| **Test it on a hosted runner** | no | `ssbu-arena submit mybot`: one real game against the CPU, a result and a video. A **test service**: not rankable, no account, no token |
| **Run your own copy** (the real way to compete) | yes | train, evaluate and compare bots locally with `ssbu-arena run`, against the CPU or another bot |

### Make a bot (five minutes, no game)

```bash
pip install -e ".[dev]"
ssbu-arena init mybot --author "Your Name"    # a bot that already plays; add --linkedin https://www.linkedin.com/in/you (optional)
ssbu-arena check mybot                        # tells you in plain words what to fix
ssbu-arena submit mybot                       # one game on the organiser's runner; results/mybot_v_cpu7/ has result.json and video.mp4
ssbu-arena pack mybot                         # mybot-0.1.0.zip: the file you send in
```

`ssbu-arena submit mybot --opponent cpu:9:robot` picks the CPU's level (1 to 9) and fighter. More: [`docs/QUICKSTART.md`](docs/QUICKSTART.md),
[`docs/HOSTED.md`](docs/HOSTED.md).

### Run your own copy

1. Build the game from your own dump with ssbu-recomp (`docs/ENVIRONMENT.md`).
2. Apply this project's runtime patches (`ssbu-arena runtime status | apply | build`, `runtime/README.md`).
3. Pin to the tournament manifest so your results mean what everyone's do: `ssbu-arena manifest check tournament.json` (errors on a
   different game or runtime; warns on a different Python, numpy or gymnasium).
4. Pin your bot's packages in `submission.json` (`"requires": ["numpy==2.1.3"]`, `docs/SUBMISSION.md`).

```bash
ssbu-arena doctor
ssbu-arena run mybot --opponent cpu:7 --episodes 4        # or --opponent other_bot.zip
ssbu-watch mybot                                          # the same, with a live view beside the game (ssbu-view to attach)
```

## A policy is this

```python
class Policy:
    def __init__(self): ...                # load your files, relative to this file
    def reset(self): ...                   # start of every game
    def act(self, state):                  # every 2 game frames
        # state["self"], state["opponent"], state["obs"], state["time_left"] ... from your point of view
        return {"buttons": [0] * 12,       # A B X Y L R ZL ZR PLUS MINUS DPAD_L DPAD_R  (ZL/ZR shield, L/R grab)
                "stick": (1.0, 0.0),       # run right
                "cstick": (0.0, 0.0)}
```

`ssbu_gym.helpers.Action().move(1, 0).press("A")` builds the same dict with names. A folder with a `submission.json` and the policy is
a submission. Whose bot it is: `"author"` (any plain text) and an optional `"linkedin"` in `submission.json`.

## The rules (tournament defaults)

| | |
|---|---|
| Character, stage | **any fighter** in `rules.CHARACTERS` (`"character"` in `submission.json`; default Donkey Kong), **Final Destination only**, items and hazards off |
| Game | **3 stocks, 3 minutes**, whichever comes first (5400 decisions; a decision is 2 game frames; the game waits for your bot) |
| Who wins a game | more stocks left; equal stocks at the clock: lower damage %; still equal: a draw |
| Match | several games; a win is 1 point, a draw ½; equal points: the higher tiebreak `damage dealt − taken + 500 × (their deaths − yours)` |
| Opponent | the level-7 CPU, or another submission (sides alternate and every seed is played on both) |
| Limits | 250 ms per decision (over 10 % late is a fault); 10 s hard limit per call; 200 MB, 5000 files; 4 GB memory |
| Sandbox | numpy and `ssbu_gym` only; no network, no file writes, no new processes |
| Faults | a crash, a bad action, a hang or too many late decisions loses the game (and 500 tiebreak points) |
| Not exact | two bots playing each other repeat decision for decision in most launches; the **CPU is not reproducible**, so CPU results are samples |

The rules live in `ssbu_gym/rules.py`. The game's own stock/time rule is left wide (255 / 999, so the HUD shows 255) on purpose: with the
real rule the game ends the fight itself and the reset between games is refused. The arena enforces 3 stocks / 3 minutes.
Details: [`docs/SUBMISSION.md`](docs/SUBMISSION.md).

## Documents

| | |
|---|---|
| [`docs/QUICKSTART.md`](docs/QUICKSTART.md) | first submission: `init`, `check`, `submit`, `pack` |
| [`docs/SUBMISSION.md`](docs/SUBMISSION.md) | the format, state and action reference, limits, scoring, testing |
| [`docs/STATES.md`](docs/STATES.md) | the generated full state reference: every key and field |
| [`docs/TRAINING.md`](docs/TRAINING.md) | train on your own machine, export to numpy |
| [`docs/ENVIRONMENT.md`](docs/ENVIRONMENT.md) | how the game, the state and the pads connect; launching; status and known issues |
| [`docs/HOSTED.md`](docs/HOSTED.md), [`docs/DOCKER.md`](docs/DOCKER.md) | the hosted runner: using it, hosting it (Docker, Cloudflare tunnel) |

## Examples

* `examples/starter/`: a 30-line hand-written bot. Copy it and edit.
* `examples/dk_bc/`: a behaviour-cloned recurrent policy (numpy only), a modest baseline.
* `examples/dk_rl_ppo_b1/`: the strongest: PPO fine-tuned, +75 damage per game against CPU 7.
* `examples/run_local.py <bot> [other bot]`: one game on the real game. `examples/probe_objects.py <character>`: projectile kinds.

## Layout

```
src/ssbu_gym/  env/ (Gymnasium env)  memory/ (state block)  input/ (reset, lockstep gate, pads)  launch.py  rules.py  duel.py  match.py
               submission.py participant.py (init/check/pack)  runner*.py server.py (hosted runner)  helpers.py  nn.py (numpy nets)
runtime/       the patches that add the RL hooks to ssbu-recomp      docker/  the hosted runner image and compose file
examples/  tests/ (pure tests; live ones with SSBU_LIVE=1)           tools/  gen_kinds.py, docker_live/speed.py
```

Requirements: Linux (Landlock + seccomp need kernel 6.7+, `/dev/shm`, X11), Python 3.10+, numpy, gymnasium. Playing live also needs the
game built from your own dump with the runtime patches and a display. macOS and Windows are not supported.
