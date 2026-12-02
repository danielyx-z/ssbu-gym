# Training a bot on your own machine

For serious reinforcement learning you run the game yourself: `ssbu-gym` gives you a Gymnasium environment on the
real game, you train with whatever you like (torch, jax, ...), and you submit a **numpy** version of the result. The
tournament never runs torch; it runs your exported weights with numpy.

## 1. What you need

* Linux, a display, and the game built from **your own dump** with the RL runtime patches (the `rl-runtime` branch of the
  `ssbu-recomp` runtime: control block, lockstep gate, fast reset, two virtual pads). No game files are distributed.
  Setup and `ssbu-arena doctor`: `docs/ENVIRONMENT.md`.
* One game runs about 60 to 90 decisions per second at speed 4 (measured on one machine), so a full 5400-decision game takes roughly 100 to 150 seconds. Plan your
  training around that; the game is the bottleneck, not the network. Shorter `max_steps` values are fine for training (the tournament uses 5400).

## 2. The environment

```python
from ssbu_gym import launch

with launch.Game(launch.SOLO_MATCH, speed=4) as game:       # you (player 1) against a level-7 CPU
    env = game.make_env(max_steps=5400)                      # a gymnasium.Env
    obs, info = env.reset(seed=0)
    obs, reward, terminated, truncated, info = env.step(env.action_space.sample())
```

Both fighters default to Donkey Kong; `launch.solo_match(level, "samus", "mario")` picks another fighter for either side.

* `obs`: 112 floats, **your fighter first, then the opponent**, raw physical values (damage in percent, positions in world
  units). The `state["obs"]` your bot receives at tournament time is built the same way, so a model trained on these
  observations sees the same inputs once submitted. **Keep the defaults** (`normalize_obs=False`): normalise inside your
  model and ship the mean/std with the weights (below). Names of the 112 values: `ssbu_gym.env.gym_obs.FEATURE_NAMES`.
* action: `Dict(buttons=MultiBinary(12), stick=Box(2), cstick=Box(2))`; one `step` is 2 game frames. Button order:
  `A B X Y L R ZL ZR PLUS MINUS DPAD_L DPAD_R` (L/R are grab, ZL/ZR shield, PLUS is ignored).
* `reward_mode="combat"` (default in `make_env`) pays damage dealt/taken and KOs (its weights are not necessarily the tournament's).
  Shape it as you like; a game is won on **stocks** first (3 each), then lower damage, so reward survival and stock-taking, not just damage.
  The tiebreak score is `dealt - taken + 500 x (kos - deaths)`.
* Episodes end at `max_steps` (5400 in the tournament = the 3-minute clock), or earlier when a fighter loses its 3rd stock. `state["self"]["stocks_left"]` and `state["time_left"]` are available. The CPU keeps some of its own state between episodes, so two
  episodes with the same seed are not identical. Train on many episodes, do not rely on exact replays.
* **Long training runs must restart the game now and then.** Each launch gives a fighter about 100 deaths (the game's
  own wide stock count, which an in-fight reset does not refill); then the game ends its fight and every reset fails.
  Between episodes: `if game.worn_out(): env.close(); game.restart(); env = game.make_env()` (about 40 s).
  `make_env` / `make_duel` do the restart themselves when called on a worn-out game.
* Against another policy (self-play): `game.make_duel((policy_a, policy_b))` with `launch.DUEL_MATCH`; see
  `examples/run_local.py`.

## 3. Export, then submit

```python
from ssbu_gym import nn

# your torch model: self.net = nn.Sequential(nn.Linear(112, 256), nn.ReLU(), ..., nn.Linear(256, 16))
nn.export(model, "mybot/weights.npz", obs_mean=obs_mean, obs_std=obs_std)
```

`ssbu-arena init mybot --template net` makes a `policy.py` that loads `weights.npz` and runs it
(`out = nn.mlp(w, "net", (obs - mean) / std)`; 12 button logits, 2 stick, 2 c-stick). For a different model, edit
`act()`; `ssbu_gym.nn` has `mlp`, `gru_step`, `gru_last`, `softmax` and `categorical`, and they reproduce torch's
`nn.Linear`/`nn.Sequential`/`nn.GRU` to about 1e-7. `examples/dk_bc/policy.py` is a complete recurrent example.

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
* **Speed:** 250 ms per decision is the limit; a small network takes under a millisecond.
* **Parity check:** run the exported bot and your torch model on the same observations and compare outputs before you
  submit. `nn.mlp` and `nn.gru_last` follow torch exactly; a custom layer you wrote yourself is the usual source of a mismatch.
