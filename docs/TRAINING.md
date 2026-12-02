# Training on your own machine

For reinforcement learning you run the game yourself: `ssbu-gym` gives you a Gymnasium environment on the real game, you
train with whatever you like (torch, jax, ...), and you submit a **numpy** version of the result. The tournament never runs
torch; it runs your exported weights with numpy.

## 1. What you need

* Linux, a display, and the game built from **your own dump** with the RL runtime patches. Setup and `ssbu-arena doctor`:
  [`docs/ENVIRONMENT.md`](ENVIRONMENT.md). No game files are distributed.
* One game per machine. `launch.Game` stops any host game it finds and uses fixed files in `/dev/shm`; do not run two
  training jobs at once.
* At speed 4 the game is the bottleneck, not the network. A full 5400-decision game takes on the order of a minute or two,
  depending on the machine and policy. Shorter `max_steps` values are fine for training (the tournament uses 5400).

## 2. Train with `make_train_env`

```python
from ssbu_gym import launch

with launch.Game(launch.SOLO_MATCH, speed=4) as game:       # you (player 1) against a level-7 CPU
    env = game.make_train_env(max_steps=5400)                # a gymnasium.Env
    obs, info = env.reset(seed=0)
    while True:
        action = env.action_space.sample()                   # replace with your policy
        obs, reward, terminated, truncated, info = env.step(action)
        if terminated or truncated:
            break
    env.close()
```

`tools/train_loop.py` is this loop with a few episodes.

`make_train_env` is the environment to use for the tournament. `info["state"]` is exactly the dict a submission's
`act(state)` receives at the next decision (`self`/`opponent`, `projectiles`, `score`, `time_left`, ...); `obs` is
`state["obs"]`, the 112-float vector. One `step` is one decision (2 game frames). `reset()` returns `(obs, info)` with
`info["state"]`. `env.close()` closes the Duel, not the game: the game keeps running for another `reset()` or env.

## 3. Reward

The default reward is the change in the learner's `state["score"]["score"]` from one decision to the next. That score is
the tournament tiebreak `dealt − taken + 500 × (their deaths − yours)`. Pass `reward=callable(previous_state, state)` for
your own. A game is won on stocks first, then lower damage, so reward survival and stock-taking, not only damage.

## 4. Set state

Start an episode from a situation you pick, to drill recovery, edgeguarding or kill setups:

```python
# you are off stage and low; the opponent waits near the ledge at 60 %
obs, info = env.reset(options={"set_state": {
    "self":     {"x": 120, "y": -10, "damage": 80},
    "opponent": {"x": 70, "damage": 60, "facing": "right"},
}})
```

| Key | Meaning | Default | Range |
|---|---|---|---|
| `x`, `y` | position; Final Destination's ledges are at x = ±83.6, the floor at y = 0 | your spawn (x = ±36, y = 0) | x ±200, y -80 to 150 |
| `damage` | percent | 0 | 0 to 999 |
| `vx`, `vy` | speed in units per frame, airborne only; not hitstun, you can still act | 0 | ±10 |
| `helpless` | start in the helpless fall (no jump or special left to recover with) | False | |
| `facing` | `"left"` or `"right"` | towards the centre | |

* A fighter you leave out starts as usual. It applies to that one reset only.
* A fighter above the floor or past a ledge starts in the air. `y` below 0 is only allowed past a ledge.
* The first observation is a few frames after placement, so a falling or moving fighter has already moved a little.
* Not settable: stocks, shield, jumps used, resources and the current move.
* With `Duel` directly, the keys are the sides: `duel.reset(options={"set_state": {0: {...}, 1: {...}}})`.
* The tournament always starts from the normal spawns.
* Needs a runtime with the set-state patch: run `ssbu-arena runtime apply` and `runtime build`. If it is missing,
  `reset()` raises an error saying so.

## 5. Restart a worn-out game

Each launch gives a fighter about 100 deaths (the game's own wide stock count; an in-fight reset does not refill it). Then
the game ends its fight and every reset fails. `TrainEnv.reset()` checks `game.worn_out()`, closes the Duel, calls
`game.restart()` and makes a new Duel automatically. `game.restart()` takes about 40 s. If you keep your own `Duel` or
`make_env`, check `game.worn_out()` between games and restart after closing.

## 6. No decision timeout

`TrainEnv` passes `decision_timeout=None` to the Duel: a slow learner does not get a neutral action. The tournament's
250 ms budget is still enforced by `ssbu-arena check` and the match; keep `act` fast in the exported bot.

## 7. Other characters

Both fighters default to Donkey Kong. Pick fighters in the match string:

```python
with launch.Game(launch.solo_match(7, "samus", "mario"), speed=4) as game:
    env = game.make_train_env(max_steps=5400)   # you are Samus, the level-7 CPU is Mario
```

`launch.solo_match(level, p1, p2)` and `launch.duel_match(p1, p2)` take any names in `rules.CHARACTERS`. The character is
fixed when the game starts; to change it, restart the game with a different match. `state["obs"]` is built the same way for
every character, and `status_group` is character-independent, so a policy can work across fighters.

## 8. Self-play

Start a two-human game and pass the opponent policy:

```python
with launch.Game(launch.duel_match("donkey", "mario"), speed=4) as game:
    env = game.make_train_env(opponent=my_opponent_policy, max_steps=5400)
```

You are player 1; `opponent` is player 2. The opponent can be any object with `reset()` and `act(state)`. For evaluation
with sides alternating, use `ssbu-arena run mybot --opponent other_bot.zip` or `match.play_match`; `TrainEnv` trains one
side only.

## 9. `make_env` is not the tournament env

`game.make_env()` is the older single-agent env: it needs a game started against the CPU, its `obs` is the 112-float
vector, and its default reward is `reward_mode="combat"` (damage/KO terms, not the tournament score). It does not give you
`info["state"]`. Use `make_train_env` when you want the tournament state and score; use `make_env` only for a simple
fixed-reward loop.

## 10. Extra state features

`obs` is 112 floats, but `info["state"]` has more. Build extra features from:

* `self`/`opponent`: `shield_hp`/`shield_max`, `hitstun_frames`, `hit_status`, `ledge_grabs`,
  `motion`/`motion_frame`/`motion_end`, `action_frame`, `on_ground`, `jumps_left`, `is_actionable`, `dist_to_blast`,
  `is_on_rebirth`, `stocks_left`.
* `resources`: stored character resources for Donkey Kong (`punch_charge`), Samus (`charge_shot`), Sheik (`needles`),
  R.O.B. (`laser_energy`, `booster_fuel`) and Cloud (`limit_gauge`); empty for other fighters. `selfcheck` exercises
  Donkey Kong's punch charge.
* `projectiles`: weapons, items and stage objects, nearest first (max 32), with `kind`, `name`, `owner`, position,
  velocity and live `hitboxes`.
* `self["hitboxes"]` / `opponent["hitboxes"]`: live attack hitboxes.

The full field list is in [`docs/STATES.md`](STATES.md). Not available: hurtboxes, move staling, grab escape progress, and
stored resources of other fighters.

## 11. Export to numpy, then submit

```python
from ssbu_gym import nn

# your torch model: self.net = nn.Sequential(nn.Linear(112, 256), nn.ReLU(), ..., nn.Linear(256, 16))
nn.export(model, "mybot/weights.npz", obs_mean=obs_mean, obs_std=obs_std)
```

`nn.export` imports torch only there; it saves float tensors as float32 and any extra arrays under their names.
`ssbu-arena init mybot --template net` makes a `policy.py` that loads `weights.npz` (`out = nn.mlp(w, "net", (obs - mean) / std)`;
12 button logits, 2 stick, 2 c-stick). `ssbu_gym.nn` has `mlp`, `gru_step`, `gru_last`, `softmax` and `categorical`; they
follow torch's `nn.Linear`/`nn.Sequential`/`nn.GRU` closely. `example_submissions/bot_dk_bc/policy.py` is a complete recurrent example.

Then:

```bash
ssbu-arena check mybot      # loads in the sandbox, answers in time, numpy only
ssbu-arena run mybot --opponent cpu:7 --episodes 5     # does it play like it did in training?
ssbu-arena pack mybot       # mybot-0.1.0.zip
```

Things that go wrong when moving from training to a submission:

* **A policy that samples** must use a seeded generator made in `reset()` (`np.random.default_rng(seed)`), or its results
  cannot be reproduced. `nn.categorical(logits, rng)` takes one.
* **Memory** (a recurrent state, previous action, frame stack) must be cleared in `reset()`: it is called before every
  episode, and your training loop's `env.reset()` is not.
* **Speed:** 250 ms per decision is the limit; a small network takes well under that.
* **Parity check:** run the exported bot and your torch model on the same observations and compare outputs before you
  submit. `nn.mlp` and `nn.gru_last` follow torch to about 1e-7; a custom layer you wrote yourself is the usual source of
  a mismatch.

## 12. One game per machine

`launch.Game` stops any host game it finds and uses fixed `/dev/shm` files (`ssbu_state.bin`, `ssbu_pads.bin`,
`ssbu_control.bin`, `ssbu_gate.bin`). A second launch kills the first game. `game_pids()` ignores games inside containers,
but the launcher still stops any host game.
