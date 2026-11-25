# The environment

How the pieces fit, how to develop without the game, and how to play a policy
against the CPU or another policy on a live game.

## 1. What runs where

```
 your policy ──act(state)──┐
                           ▼
   ssbu_gym.Duel ── pads ──► SSBU recomp (the game, lockstep) ──► state block
        ▲                                                          │
        └───────────── ssbu_gym reader ◄───────────────────────────┘
```

* **The game** is the open-source SSBU recomp (`OpenSmash-Ultimate/ssbu-recomp`)
  built from **your own** game dump, plus a small set of RL patches (the
  `rl-runtime` branch; see `docs/RL_RUNTIME.md` in that repo). No game files are
  distributed.
* **Lockstep:** the game stops after every decision and runs exactly 2 frames
  when told to. Results do not depend on how fast your policy or the machine is.
* **State** is read from shared memory (`/dev/shm/ssbu_state.bin`), written by a
  reader process that follows the game.
* **Input** goes to two virtual pads (`/dev/shm/ssbu_pads.bin`): player 1 and
  player 2. A CPU opponent has no pad.

## 2. Three ways to work

| Tier | You need | You can |
|---|---|---|
| 1. No game | Python, numpy | write a policy, run `python -m ssbu_gym.submission`, test the plumbing on the mock env, train offline on your own data |
| 2. Live | the game dump, the runtime branch, Linux, a GPU if you train | play your policy against the CPU or another policy, train with RL |
| 3. Hosted | nothing | *(planned)* submit to a runner and get a result |

Tier 1 is enough to enter. Tier 2 is how a policy gets good.

## 3. The mock env (no game)

`ssbu_gym.env.gym_env.ShmFixture` writes the same shared-memory block the game
does, so the whole stack can run without one:

```python
from ssbu_gym.env import gym_env as ge
fix = ge.ShmFixture()
fix.set_fighters([ge.make_fighter(x=-30), ge.make_fighter(x=30, damage=40)])
fix.start_publisher(hz=500)
env = ge.SSBUGymEnv(shm_path=fix.path, reset_fn=lambda: None,
                    spawn_stable_frames=1, input_adapter=ge.NoopInputAdapter())
obs, info = env.reset()
```

The fighters do not move; it exists to test code, not to measure play. The test
suite (`tests/`) is built on it.

## 4. One policy on a live game (single agent)

`SSBUGymEnv` is a Gymnasium environment (`reset`, `step`, `observation_space`,
`action_space`); the opponent is the CPU.

* observation: 112 floats (you first, then the opponent)
* action: `Dict(buttons=MultiBinary(12), stick=Box(2), cstick=Box(2))`
* one `step` = 2 game frames in lockstep (`env.enable_lockstep()`)
* reward: `reward_mode="combat"` pays damage dealt/taken, KO and stock terms and
  optional recovery shaping, all weights in `gym_reward.RewardConfig`;
  `"none"` gives 0 if you compute your own
* episode ends when the match ends (`fight_on` drops), on a stock loss when the
  match has few stocks, or at `max_steps` (truncation)

## 5. Policy against policy, or against the CPU

`ssbu_gym.duel.Duel` drives both players:

```python
from ssbu_gym import duel, match, submission
from ssbu_gym.env.gym_env import SSBUGymEnv

def make_duel(players):                  # players = (player0, player1)
    env = SSBUGymEnv(max_steps=1800, reward_mode="none",
                     **duel.duel_env_kwargs())      # the Duel writes the pads
    env.enable_lockstep(seed=0)
    return duel.Duel(env, players, decision_timeout=0.25)

a = submission.load_policy("my_submission")
b = submission.load_policy("examples/dk_ppo_v21")   # or duel.CPU(7)
result = match.play_match(a, b, make_duel, episodes=10, seed=0)
print(result.summary())
```

* A competitor is a policy or `duel.CPU(level)`; either can be on either side.
* `play_match` alternates sides every episode and gives each seed to both sides.
* Each decision, both policies are called with their own ego-relative state, both
  actions are written, then the game advances 2 frames. They act on the same
  frame.
* A decision slower than `decision_timeout` becomes a neutral action and is
  counted in `duel.late_decisions`.
* Scores: `duel.ScoreKeeper` (damage dealt/taken from the game's damage values,
  a death is a transition into a KO status).

`make_duel` above builds a new environment per episode only for clarity; a real
runner keeps one game and one env and re-uses them, which `Duel.reset()` supports.

## 6. Starting the game

The runtime reads these variables (full list in the runtime's
`docs/RL_RUNTIME.md`):

| Variable | |
|---|---|
| `SSBU_RL=1` | publish the control block, accept resets |
| `SSBU_RL_MODE=1` | reset by calling the game's own rematch (about 1 s) |
| `SSBU_GATE=1`, `SSBU_SPEED=4` | lockstep, 4× display speed |
| `SSBU_PAD_FROM_CTL=1` | pads come from `ssbu_pads.bin` |
| `SSBU_INPUT_NO_FOCUS=1` | keep input live when the window is not focused |

The game must reach a fight with a match configured as in section 6 of
`SUBMISSION.md` (`ssbu_gym.utils.match_config.MatchSpec` builds the match
configuration the runtime reads). Walking
the menus is done by a small input macro; **that helper is not in this package
yet**, so a live start is not turnkey. About one launch in three under heavy CPU
load lands on the wrong screen; the fix is to restart the game and walk again.

## 7. Status

| Part | State |
|---|---|
| Env core, reader, lockstep gate, reset, pads, extra block | ported from the training repo; unit tests pass without a game |
| Duel, ego state, scoring, match runner | new; **tested on the mock env only** |
| Submission format, loader, `validate`, sample | done; sample matches its source model |
| Two players on one live game | **never run yet** |
| Menu walk / game launcher | not in this package yet |
| Sandboxed policy process, arena CLI, `doctor`, hosted runner | not built |
| Public runtime fork | prepared locally, not published; one commit on upstream `main`, compiles, **not yet run** |
| Character rule (Donkey Kong mirror) | assumed, not confirmed |

Run the tests with `pip install -e ".[dev]" && pytest`.
