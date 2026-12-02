# The environment

How the pieces fit and how to play a policy on a live game. There is no simulator or mock: everything runs on the real game.

## 1. What runs where

```
 your policy ──act(state)──┐
                           ▼
   ssbu_gym.Duel ── pads ──► SSBU recomp (the game, lockstep) ──► state block
        ▲                                                          │
        └───────────────── ssbu_gym reader ◄───────────────────────┘
```

* **The game** is the open-source SSBU recomp (`OpenSmash-Ultimate/ssbu-recomp`) built from **your own** game dump, plus the
  RL patches in `runtime/`. `ssbu-arena runtime apply` puts them on a branch `rl-runtime`; `runtime build` relinks the host
  binary in seconds. No game files are distributed.
* **Lockstep:** the game stops after every decision and runs exactly 2 frames when told to. Results do not depend on how
  fast your policy or the machine is.
* **State** is read from shared memory (`/dev/shm/ssbu_state.bin`), written by a reader process that follows the game.
* **Input** goes to two virtual pads (`/dev/shm/ssbu_pads.bin`), menus included. No uinput device and no window focus are
  needed.

## 2. Setup

1. **Build the recomp** from your own dump. Follow its `BUILDING_LINUX.md`; the one-off full build takes about 1.5 hours.
2. **Add the runtime patches:**
   ```bash
   export SSBU_RECOMP_DIR=/path/to/ssbu-recomp
   ssbu-arena runtime status
   ssbu-arena runtime apply --check   # optional: try in a throw-away clone
   ssbu-arena runtime apply           # creates branch rl-runtime (git am)
   ssbu-arena runtime build           # relinks the host binary: seconds
   ssbu-arena doctor                  # must print "ready"
   ```
   `apply` needs a clean checkout at or after the `BASE` commit, refuses a dirty tree, and leaves the checkout as it was if
   the patches do not apply. `build` stops while a game is running (the old binary cannot be replaced) and keeps a backup of
   the previous binary in `~/.cache/ssbu_gym/host_backups/`.
3. **Put a known-good save in place:** `export SSBU_SAVE_BACKUP=/path/to/system_data.bin`. See "The game save" below.
4. **`ssbu-arena selfcheck`** plays one scripted game on the already-built game (700 decisions, 11 checks, a couple of
   minutes, no rebuild) and verifies the memory reads. It needs an editable install from a checkout and refuses if a game
   is already running.

## 3. Start the game and play the CPU

```python
from ssbu_gym import duel, launch, submission

with launch.Game(launch.SOLO_MATCH, speed=4) as game:   # game + reader + menus, fight is on
    policy = submission.load_policy("examples/dk_bc")
    d = game.make_duel((policy, duel.CPU(7)))           # one game: 3 stocks, 3 minutes
    d.reset(seed=0)
    while True:
        r = d.step()
        if r.terminated or r.truncated:
            break
    print(r.end_reason, d.outcome(), [s.as_dict() for s in d.scores])
    d.close()
```

* `launch.Game` starts the game and the reader, walks the menus with the pads block, and restarts the game if the walk
  lands on the wrong screen. It needs `SSBU_RECOMP_DIR` (or a `ssbu-recomp` checkout beside this repository). Logs go to
  `~/.cache/ssbu_gym/`. A launch takes about 30 to 40 seconds. `start()` tries 4 times; one menu walk gets 120 seconds by
  default (`SSBU_MENU_TIMEOUT` shortens it).
* `SOLO_MATCH` is you against a level-7 CPU on Final Destination, items and hazards off; both default to Donkey Kong.
  `launch.solo_match(level, p1, p2)` picks other fighters. `launch.DUEL_MATCH` is two policies;
  `launch.duel_match(p1, p2)` picks the fighters.
* The match string carries the game's wide internal rule (`rules.MATCH_RULES`, 255 stocks / 999 minutes) so the game never
  ends the fight itself and the in-fight reset between games keeps working. The HUD therefore shows 255. The arena enforces
  the tournament's 3 stocks / 3 minutes.
* One launch gives a fighter about 100 deaths: the game's wide stock count runs down across resets, and at 0 the game ends
  its fight and refuses every further reset. `make_env` / `make_duel` restart a worn-out game before making the next
  env/Duel; `TrainEnv.reset()` does the same for training. Code that keeps one env or `Duel` for many games checks
  `game.worn_out()` between them and calls `game.restart()` after closing it.
* `game.make_duel(players)` gives a lockstep `Duel` and checks the players against the match: a game started against the
  CPU takes `(policy, CPU(n))`; a two-human game takes two policies.
* `match.play_match(a, b, make, episodes=N)` runs a series and decides the match (game points, then the tiebreak score).
  `make` is called once per episode with the pair of players:
  `lambda players: game.make_duel(players, max_steps=5400)`.

What a `Duel` does each decision: build your ego-relative state, call `policy.act`, write the action to your pad, advance
the game exactly 2 frames, update the score. A decision slower than `decision_timeout` (0.25 s by default) is replaced by a
neutral action and counted in `d.late_decisions`.

Between two policies `Duel.reset()` also waits (up to 12 neutral decisions, not counted) until both fighters stand still,
because a reset keeps the last run's momentum for a few frames. Against the CPU this is skipped, as it attacks at once.
`Duel.reset()` returns both fighters to their spawn points (x = ±36, on the ground). A reset right after a death hands back
a respawning fighter, so the reset is repeated, up to 3 times, until both fighters are at the spawn.

**One game per machine.** `launch.Game` stops any host game it finds and uses fixed `/dev/shm` files. Do not run two games
at once.

## 4. Gymnasium environments

`ssbu_gym.env.gym_env.SSBUGymEnv` is a Gymnasium environment (`reset`, `step`, `observation_space`, `action_space`), used by
`Duel` underneath. Observation: 112 floats (you first, then the opponent). Action:
`Dict(buttons=MultiBinary(12), stick=Box(2), cstick=Box(2))`. One `step` is `frame_skip` game frames (2).

`launch.Game` gives you three wrappers:

* `game.make_env()` — single agent against the CPU. Needs a game started with `SOLO_MATCH`; default reward is
  `reward_mode="combat"`; `info` has snapshot data but not the tournament `state`. See the limitation in
  [`docs/TRAINING.md`](TRAINING.md).
* `game.make_train_env()` — the tournament environment: `info["state"]` is exactly the state `act(state)` receives, `obs`
  is `state["obs"]`, and the default reward is the change in the tournament score. Use this for training.
* `game.make_duel(players)` — two policies (or a policy and `duel.CPU(n)`), with the scoring and fault handling of a match.

```python
with launch.Game(launch.SOLO_MATCH, speed=4) as game:
    env = game.make_env(max_steps=5400)
    obs, info = env.reset(seed=0)
    obs, reward, terminated, truncated, info = env.step(env.action_space.sample())
    env.close()
```

`game.make_env()` already writes the game's pads block (`PadAdapter`). If you build `SSBUGymEnv` directly, its default
adapter is a uinput pad, which needs `/dev/uinput`; pass `input_adapter=NoopInputAdapter()` when something else writes the
pads (`Duel` does).

## 5. Runtime switches

Variables you set:

| Variable | |
|---|---|
| `SSBU_RECOMP_DIR` | the ssbu-recomp checkout built from your dump |
| `SSBU_SAVE_BACKUP` | known-good `system_data.bin` restored before every launch |
| `SSBU_SAVE_TARGET` | the save file to restore; default `~/.local/share/ssbu-recomp/userdata/save/save_data/system_data.bin` |
| `SSBU_MENU_TIMEOUT` | seconds one menu walk gets before the game is restarted (default 120) |
| `SSBU_MENU_SPEED` | menu-walk speed; set it for a slow container (default: the game speed) |
| `SSBU_MENU_EXTRA_A` | extra A presses at the end of the walk (default 0) |
| `DISPLAY` | X display for the game window (default `:0`) |

Hooks `launch.Game` sets (all off unless `SSBU_RL=1`):

| Variable | |
|---|---|
| `SSBU_RL=1` | publish the control block, accept resets |
| `SSBU_RL_MODE=1` | reset by calling the game's own rematch (about 1 s) |
| `SSBU_GATE=1`, `SSBU_SPEED=4` | lockstep, 4× display speed |
| `SSBU_PAD_FROM_CTL=1` | pads come from `ssbu_pads.bin` |
| `SSBU_RL_P2SLOT=1` | a human player 2 gets controller slot 1 |
| `SSBU_INPUT_NO_FOCUS=1` | keep input live when the window is not focused |
| `SSBU_RL_DETERMINISTIC_RESET` | deterministic reset (on by default; mask 63) |
| `SSBU_GATE_TIMEOUT_S` | free a gate left by a dead client after n seconds (default: never) |

The full list is in the runtime's `docs/RL_RUNTIME.md`.

## 6. The game save

The menu walk needs a known-good `system_data.bin` with the saved rulesets, the saved CPU panel and the characters it has
unlocked. Every game session rewrites that file, and a drifted copy parks the menu walk on the rule-set picker.

`SSBU_SAVE_BACKUP` names the known-good file; before each launch it is copied over `SSBU_SAVE_TARGET`, which defaults to
`~/.local/share/ssbu-recomp/userdata/save/save_data/system_data.bin` (or
`<userdata>/save/save_data/system_data.bin` for a game started with its own `userdata=`). A game started with its own
`userdata=` folder is left alone unless `SSBU_SAVE_TARGET` is set: the backup is the default folder's save, and copying it
over another one would destroy it.

The other files of the save folder are not needed; the game makes its own. In Docker the known-good file is mounted as
`/seed/system_data.bin` ([`docs/DOCKER.md`](DOCKER.md)). How to prepare that save in-game is not documented in this
repository: the organiser must supply the known-good `system_data.bin`.

## 7. Troubleshooting

| Symptom | What to do |
|---|---|
| A launch fails, or the menu walk stops on the rule-set picker | Restore a known-good save with `SSBU_SAVE_BACKUP`; try again. A first launch on a freshly built game can fail while caches are cold. The launcher retries up to 4 times; `SSBU_MENU_TIMEOUT=60` makes a failed walk cheaper. |
| `ssbu-recomp not found` | Set `SSBU_RECOMP_DIR` to the checkout built from your dump. |
| `runtime status` says the sources or binary lack the patches | `ssbu-arena runtime apply`, then `ssbu-arena runtime build`. |
| `runtime status` says the binary is older than the sources | `ssbu-arena runtime build`. |
| A pad does not move its fighter | The launcher restarts the game. If it persists, check the save and the display. |
| A reset is refused | `Duel.reset` retries 4 times; if it still fails, close the env/Duel and `game.restart()`. |
| The menu walk times out in a slow container | Set `SSBU_MENU_SPEED` (and sometimes `SSBU_MENU_EXTRA_A`); see [`docs/DOCKER.md`](DOCKER.md). |
| `run` says the sandbox is unavailable | Use Linux 6.7+ with Landlock, or `--no-sandbox` for your own code only. |
| A game is already running | Stop it. One game per machine. |
| `selfcheck` fails a check | Read `~/.cache/ssbu_gym/game.log`; check the save and the runtime patches. |

## 8. Known limitations

* Linux only (Landlock + seccomp need kernel 6.7+, `/dev/shm`, X11). macOS and Windows are not supported.
* One game per machine; the launcher stops any host game it finds.
* The game must be built from your own dump. No game files are distributed.
* The CPU keeps AI state across rematches and is **not reproducible**; CPU results are samples. Two policies with the same
  seed and seats usually repeat decision for decision, but a launch right after a rebuild can deviate by a frame, and a
  different seed plays differently after the first hit.
* The HUD shows the game's wide rule (255 stocks / 999 minutes). The arena enforces 3 stocks / 3 minutes in Python.
* Stored resources are mapped for Donkey Kong, Samus, Sheik, R.O.B. and Cloud; other fighters return an empty dict.
  Hurtboxes, move staling, grab escape progress and the stored resources of other fighters are not available.
* The 112-value `obs` does not include projectiles, hitboxes, shield health or resources; they are in `state` (see
  [`docs/STATES.md`](STATES.md)).
* Projectile and hitbox data are read live. A held prop can have no hitbox, and velocity is derived from consecutive
  decisions, so trust `age >= 2` values.
* How to create the known-good save in-game is not documented; the organiser must supply it.
* The `uinput` backend is experimental: two human players never get a "READY TO FIGHT" banner. The default `pads` backend
  is the supported one.

## 9. Views

`ssbu-watch mybot [--opponent cpu:7|other_bot.zip] [--episodes 3]` runs a match (every `ssbu-arena run` option works) and
opens a live view beside the game; `--no-view` turns it off, `--view-full` / `--view-focus N` change it. Without a display
or tkinter the match still runs and it says why there is no view.

`ssbu-view` (or `python -m ssbu_gym.scripts.view`) attaches to a running game: the stage, both fighters, projectiles with
hitbox rings, fighter cards, the episode strip and an event log. `--compact` fits beside a 1280x720 game window; `--mock`
shows an animated fake match without a game. The older `python -m ssbu_gym.scripts.live_view` keeps the field table and
training stats strip.

## 10. Fighter states

`state["self"]["action_state"]` is the game's status kind. Ids below 480 mean the same thing for every fighter, so a policy
trained on one character reads another's states unchanged. Ids from 480 up are each fighter's own follow-ups.
`status_name` is the game's name of the state for this character; `status_group` is a character-independent group
(`idle`, `move`, `jump`, `shield`, `attack`, `special_hi`, `hitstun`, `ledge`, ...). `ssbu_gym.kinds` has the lookups:
`status_name`, `status_group`, `weapon_name`, `item_name`, `fighter_name`, `motion_name`, `hash40`. The full state
reference is [`docs/STATES.md`](STATES.md).
