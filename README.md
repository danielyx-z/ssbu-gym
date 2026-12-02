# ssbu-gym

A Gymnasium environment and a small competition kit for Super Smash Bros. Ultimate running on the
[ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp) runtime. You write a **policy**; it plays your fighter against
the game's CPU or against someone else's policy. Linux only; MIT licence; no game files are in this repository (only the save file the launcher uses).

## Three ways to use it

| | needs the game | what you get |
|---|---|---|
| **Make and check a bot** | no | `ssbu-arena init / check / pack`: a bot folder, plain-words checks, the zip to send in |
| **Test it on a hosted runner** | no | `ssbu-arena submit mybot`: one real game against the CPU, a result and a video. A **test service**: not rankable, no account, no token |
| **Run your own copy** | yes | train, evaluate and compare bots locally with `ssbu-arena run`, against the CPU or another bot |

### Make a bot (no game)

```bash
./setup.sh                          # once, in the cloned folder: makes .venv (nothing else to install)
. .venv/bin/activate
ssbu-arena init mybot --author "Your Name"
ssbu-arena check mybot
ssbu-arena submit mybot
ssbu-arena pack mybot
```

`init` makes a bot that already plays; add `--linkedin https://www.linkedin.com/in/you` (optional). `submit` is the hosted
test; `pack` builds `mybot-0.1.0.zip`, the file you send in. `--opponent cpu:9:robot` picks the CPU's level (1 to 9) and
fighter. More: [`docs/QUICKSTART.md`](docs/QUICKSTART.md), [`docs/HOSTED.md`](docs/HOSTED.md).

### Run your own copy (the real way to compete)

1. **Build the game** from your own dump with ssbu-recomp. The one-off full build takes about 1.5 hours; no game files are
   downloaded or shared. See [`docs/ENVIRONMENT.md`](docs/ENVIRONMENT.md) and ssbu-recomp's `BUILDING_LINUX.md`.
2. **Apply the runtime patches and rebuild the host binary:**
   ```bash
   export SSBU_RECOMP_DIR=/path/to/ssbu-recomp
   ssbu-arena runtime apply --check   # optional: try in a throw-away clone
   ssbu-arena runtime apply
   ssbu-arena runtime build
   ```
3. **The save is included** (`runtime/save/system_data.bin`: all fighters and the menu settings the launcher expects).
   Every launch copies it into the game; your own save is kept once as `system_data.bin.before-ssbu-gym`.
4. **`ssbu-arena doctor`** — must print `ready`.
5. **`ssbu-arena selfcheck`** — one scripted game on the built game, 11 memory checks, a couple of minutes. Run it from the
   cloned folder.
6. **`ssbu-arena manifest check runtime/tournament.json`** — errors if the game version, `main.elf`, runtime tree or match
   settings differ; warns on Python, numpy and gymnasium.
7. **Train** with `game.make_train_env(...)` ([`docs/TRAINING.md`](docs/TRAINING.md)).
8. **`ssbu-arena check mybot`** — loads in the tournament sandbox and answers in time.
9. **`ssbu-arena run mybot --opponent cpu:7 --episodes 4`** — real games; `--opponent other_bot.zip` plays another bot.
   `ssbu-watch mybot` adds a live view.
10. **`ssbu-arena pack mybot`** and send the zip in; `ssbu-arena submit mybot` gives a hosted test instead.

## A policy is this

```python
class Policy:
    def __init__(self): ...                # load your files, relative to this file
    def reset(self): ...                   # start of every game: clear all memory
    def act(self, state):                  # every 2 game frames
        # state["self"], state["opponent"], state["obs"], state["time_left"] ... from your point of view
        return {"buttons": [0] * 12,       # A B X Y L R ZL ZR PLUS MINUS DPAD_L DPAD_R  (ZL/ZR shield, L/R grab)
                "stick": (1.0, 0.0),       # run right
                "cstick": (0.0, 0.0)}
```

`ssbu_gym.helpers.Action().move(1, 0).press("A")` builds the same dict with names. A folder with a `submission.json` and the
policy is a submission. Whose bot it is: `"author"` (any plain text) and an optional `"linkedin"` in `submission.json`.

## The rules (tournament defaults)

| | |
|---|---|
| Character, stage | **any fighter** in `rules.CHARACTERS` (18; `"character"` in `submission.json`, default Donkey Kong), **Final Destination only**, items and hazards off |
| Game | **3 stocks, 3 minutes**, whichever comes first (5400 decisions; a decision is 2 game frames; the game waits for your bot) |
| Who wins a game | more stocks left; equal stocks at the clock: lower damage %; still equal: a draw |
| Match | several games; a win is 1 point, a draw ½; equal points: the higher tiebreak `damage dealt − taken + 500 × (their deaths − yours)` |
| Opponent | the level-7 CPU by default, or another submission; sides alternate and every seed is played on both sides |
| Limits | 250 ms per decision (over 10% late is a fault); 10 s hard limit per call; 200 MB and 5000 files unpacked; 4 GB memory |
| Sandbox | numpy and `ssbu_gym` only; no network, no file writes, no new processes |
| Faults | a crash, a bad action, a hang or too many late decisions loses the game and costs 500 tiebreak points |
| Repeatability | two bots with the same seed and seats usually repeat decision for decision; the **CPU is not reproducible**, so CPU results are samples |

The rules live in `ssbu_gym/rules.py`. The game's own stock/time rule is left wide (255 / 999, so the HUD shows 255) on
purpose: with the real rule the game ends the fight itself and the reset between games is refused. The arena enforces
3 stocks / 3 minutes. Details: [`docs/SUBMISSION.md`](docs/SUBMISSION.md).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `doctor` says `ssbu-recomp checkout` FAIL | Set `SSBU_RECOMP_DIR` to the checkout built from your dump. |
| `doctor` says the runtime patches are missing | `ssbu-arena runtime apply`, then `ssbu-arena runtime build`. |
| A launch fails, or the menu walk stops on the rule-set picker | Check `SSBU_SAVE_BACKUP` is unset (the shipped save is then used); try again. A first launch on a freshly built game can fail while caches are cold; the launcher retries up to 4 times. |
| `selfcheck` says a game is already running | Stop it. One game per machine; `run` and the launcher stop any host game they find. |
| `check` says a package is not available | Only numpy and `ssbu_gym` are in the sandbox. Export weights to `.npz` and keep every other file in your folder. |
| `run` refuses because the sandbox is unavailable | Use Linux 6.7+ with Landlock, or `--no-sandbox` for your own code only. |
| `manifest check` reports a different game or runtime | Use the pinned game version and runtime tree. A different built binary, Python, numpy or gymnasium is only a warning. |
| Hosted `submit` exits 3 | The run was time-capped or incomplete; it is not rankable. Try a shorter `--seconds` or run locally. |

## Documents

| | |
|---|---|
| [`docs/QUICKSTART.md`](docs/QUICKSTART.md) | first submission: `init`, `check`, `submit`, `pack` |
| [`docs/SUBMISSION.md`](docs/SUBMISSION.md) | the format, state and action reference, limits, scoring, testing |
| [`docs/STATES.md`](docs/STATES.md) | the generated full state reference: every key and field |
| [`docs/TRAINING.md`](docs/TRAINING.md) | train on your own machine with `make_train_env`, export to numpy |
| [`docs/ENVIRONMENT.md`](docs/ENVIRONMENT.md) | how the game, the state and the pads connect; setup, switches, save, troubleshooting |
| [`docs/HOSTED.md`](docs/HOSTED.md), [`docs/DOCKER.md`](docs/DOCKER.md) | the hosted runner: using it, hosting it (Docker, Cloudflare tunnel) |

## Examples and tools

* `example_submissions/bot_starter/`: a short hand-written bot. Copy it and edit.
* `example_submissions/bot_dk_bc/`: a behaviour-cloned recurrent policy (numpy only); a baseline to beat.
* `tools/train_loop.py`: a minimal `make_train_env` loop with random actions.
* `tools/run_local.py <bot> [other bot]`: one game on the real game.
* `tools/probe_objects.py <character>`: lists the projectile kinds a character makes.

## Layout

```
src/ssbu_gym/  env/ (Gymnasium env)  memory/ (state block)  input/ (reset, lockstep gate, pads)  launch.py  rules.py  duel.py  match.py
               submission.py participant.py (init/check/pack)  runner*.py server.py (hosted runner)  helpers.py  nn.py (numpy nets)
runtime/       the patches that add the RL hooks to ssbu-recomp      docker/  the hosted runner image and compose file
example_submissions/ bot_starter, bot_dk_bc (submission folders)
tools/          run_local.py, train_loop.py, probe_objects.py, gen_*.py, docker_speed.py
tests/          pure tests; live ones with SSBU_LIVE=1
```

Requirements: Linux (Landlock + seccomp need kernel 6.7+, `/dev/shm`, X11), Python 3.10+, numpy, gymnasium. Playing live also
needs the game built from your own dump with the runtime patches and a display. macOS and Windows are not supported.
