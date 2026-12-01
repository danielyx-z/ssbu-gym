# Writing a submission

A submission is a **policy**: a small Python object that is shown the game state
every decision and answers with controller input. The tournament runs it against
the CPU or against another submission, on the same game, with the same rules.

`examples/dk_bc/` is a complete working submission (a recurrent network,
numpy only). Read it next to this page.

## 1. The format

A directory (or a zip of one) containing:

```
my_submission/
  submission.json     manifest (required)
  policy.py           defines the entry class (name set in the manifest)
  weights.npz ...     any files the policy loads, relative to itself
```

`submission.json`:

| key | required | meaning |
|---|---|---|
| `format` | yes | exactly `"ssbu-submission-v1"` |
| `name` | yes | short name, shown in results |
| `version` | yes | your version string |
| `entry` | yes | `"module:Class"`, e.g. `"policy:Policy"` |
| `author`, `description` | no | free text |
| `character` | no | `"donkey"` for the tournament (section 6). The engine can run other fighters, but the event's rules decide |
| `requires` | no | packages you import, for the host to check (`numpy`, `ssbu-gym` are always there) |

Zip files may hold the files at the top level or inside one folder. Unsafe paths
(`../x`) are refused. A submission may be at most 200 MB unpacked and 5000 files (a zip that declares more
is refused before it is unpacked).

## 2. The policy interface

```python
class Policy:
    def __init__(self):            # no arguments; load files relative to this file
        ...
    def reset(self):               # start of every episode: clear all memory
        ...
    def act(self, state: dict):    # once per decision; return an action
        ...
```

* `Policy()` is built once per match. Load weights in `__init__`, not in `act`.
* `reset()` is called before every episode. Anything that carries over (a
  recurrent state, "last action", counters) **must be cleared here**.
* `act()` is called once per decision. A decision is **2 game frames (30 per
  second of game time)**. The game waits for you, so a slow policy does not make
  the game lag, but each decision has a wall-clock budget (section 5).
* The same class plays player 1 or player 2. You never need to know which: the
  state is always from your point of view.

If you want randomness, seed it in `reset()` (`np.random.default_rng(seed)`).
`python -m ssbu_gym.submission` warns when two runs after `reset()` differ.

## 3. The state

`act` receives a dict. Fighter values are plain numbers.

| key | meaning |
|---|---|
| `obs` | flat `float32` vector, 112 values: your fighter first, then the opponent (raw physical values, damage in percent). A ready input for a network; see `ssbu_gym.env.gym_obs.FEATURE_NAMES`. |
| `self`, `opponent` | the two fighters as dicts (fields below). Copies: changing them has no effect. |
| `frame` | game frame counter |
| `stage_id`, `stage`, `blast` | stage id; `stage` = name, `floor_y`, `ledge_x`, `ledge_y`, `spawn_x`, `platforms`, `hazards` (`stages.py`); blast zone `(left, right, top, bottom)` |
| `side` | 0 or 1: which player you are. Do not rely on it for the map: the stage is symmetric, positions are world `x`, and `dx`/`facing_rel` are already relative. |
| `frame_skip` | game frames per decision (2) |
| `projectiles` | weapons, items and stage objects, nearest first (max 32): `pool`, `category` (`weapon`/`item`/`enemy`/`stage`), `kind`, `name` (the game's: `samus_cshot`, `linkbomb`...), `owner` (`self`/`opponent`/`none`), `owner_source`, `x`, `y`, `dx`, `dy`, `vx`, `vy`, `age`, `status`, and `hitboxes` (live ones: `id`, `x`, `y`, `damage`, `size`, `angle`, `kbg`, `fkb`, `bkb`). See `docs/ENVIRONMENT.md`. |
| `score` | this episode from your side: `dealt`, `taken`, `kos`, `deaths`, `score` |
| `step`, `max_steps` | decisions taken so far, and the episode length |

The whole shape is defined in `ssbu_gym/state_schema.py` (`python -m ssbu_gym.state_schema` prints it;
`check_state(state)` verifies a state, and the live tests run it on real game states).

Fighter fields (`state["self"]["x"]`):

| field | meaning |
|---|---|
| `x`, `y` | world position. The main stage ledge is at `x = ±83.6`, `y = -27.4` |
| `vx`, `vy` | velocity, derived from position |
| `facing` | +1 right, -1 left |
| `damage` | percent shown on the HUD |
| `action_state` | the game's status id. Below 480 the same for every character (idle 0, jump squat 10, guard 27/28, jab 39, hitstun 71–75, helpless fall 16, ledge 117–125, up special 478, KO 181/470, ...); 480 and up are the character's own. |
| `status_name`, `status_group` | the game's name of the state for this character, and a character-independent group (`special_hi`, `shield`, `ledge`, `hitstun`, ...; `ssbu_gym.kinds.STATUS_GROUPS`) |
| `hitboxes` | the fighter's own live attack hitboxes (`id`, `x`, `y` world centre, `damage`, `size`, `angle`, `kbg`, `fkb`, `bkb`); empty when not attacking |
| `hitlag` | freeze frames left after a hit |
| `motion`, `motion_frame`, `motion_end` | the animation (`attack_11`...; uncommon ones as a Hash40 in hex), its frame and its last frame |
| `action_frame` | frames into the current action |
| `on_ground`, `jumps_left`, `is_actionable` | movement state |
| `shield`, `hitstun` | derived from the status id |
| `dx`, `dy`, `facing_rel` | opponent minus self; `facing_rel` +1 when the opponent is in front |
| `dist_to_blast` | distance to the nearest blast zone |
| `is_on_rebirth` | on the revival platform |
| `buttons`, `stick_x`, `stick_y`, `cstick_x`, `cstick_y`, `trigger` | the fighter's current controller input (yours **and** the opponent's) |
| `stock` | **unreliable**: it often reads -1. Count deaths from `action_state` 181/470 instead. |

Also in each fighter dict: `character`, the internal name (`state["opponent"]["character"]`
is the opponent's). Not in the state: intangibility as a flag (the state name tells a dodge
or a ledge action), shield health, hurtboxes, and the stage geometry beyond what `stage`
lists (only the `end` stage is used).

## 4. The action

Return a dict:

```python
{"buttons": [12 values, 0 or 1],   # A B X Y L R ZL ZR PLUS MINUS DPAD_L DPAD_R
 "stick":   (x, y),                # -1..1, left stick
 "cstick":  (x, y)}                # -1..1, right stick
```

A flat vector of 16 numbers (12 buttons, stick, cstick) is also accepted. Values
are clipped to range. The action is held for the whole decision (2 frames).

* **Shield** is `ZL` or `ZR` (checked on the game), **attack** `A`, **special** `B`, **jump** `X`/`Y`.
  `L` and `R` are **grab** here, not shield.
* `ZL` and `ZR` are sent as a full left trigger.
* `PLUS` is ignored (it would pause the game); the arena never sends it to the pad.

## 5. Limits and timing

These are the current defaults; the host may change them and says so in the
event rules.

| | |
|---|---|
| Decision budget | 250 ms per `act()`. A decision that is late is replaced by a neutral action and counted. More than 10% of an episode's decisions late is a fault (below). |
| Episode length | 900 decisions (30 s of game time) by default (`ssbu-arena run --steps`; pinned in the tournament manifest) |
| Size | 200 MB |
| Dependencies | numpy and ssbu-gym are present. Anything else must be in your zip. `requires` is informational for now: nothing installs packages for you. |
| Network and files | The tournament runs your policy in a separate sandboxed process (`ssbu_gym.sandbox`: Landlock + seccomp, Linux 6.7+). It can read only its own submission folder and Python's libraries; it cannot write files, open sockets, read `/dev/shm` or other processes' memory, or exec. Memory is capped (4 GB) and each call has a hard 10 s limit. Write your policy so it only reads files in its own submission folder. |

`validate` (below) measures your decision time. Aim for under 10 ms.

## 6. How a match is scored

* **Character:** both players are Donkey Kong on Final Destination (`stage=end`),
  items and hazards off, 255 stocks and a 999-minute timer, so the episode length
  is what ends a match. *(The mirror rule is the current plan, not yet confirmed.)*
* **Per episode** from your side:
  `score = damage dealt − damage taken + 500 × (opponent deaths − your deaths)`
* A **match** is several episodes. Between two policies **sides alternate** every
  episode and each seed is played on both sides, so a policy that only works on
  one side or one seed gains nothing. (Against the CPU you are always player 1.)
  Your match score is the sum; the higher score wins.
* **A policy fault ends the episode.** A fault is: `act()` or `reset()` raises, the sandbox process dies,
  a call takes over 10 s, the action is invalid (wrong shape, NaN or infinite values), or more than 10% of
  the episode's decisions are late. The episode is recorded with the error and who faulted, the opponent is
  not credited (its score stays as it stood), and the faulting side loses 500 points (one stock), so
  crashing on purpose never beats playing on. The next episode starts with a fresh policy process.
* **A game failure is not your fault.** If the game dies or a reset is refused, the arena restarts the game
  and replays the same episode (same seed, up to 2 times). An episode that still cannot be played is *void*:
  not scored, and the whole result is marked `complete: false` and must not be used for ranking.
* Playing against the CPU uses level 7 unless the event says otherwise.

## 7. Check it without a game

```bash
pip install -e .                               # the ssbu-gym repo
ssbu-arena init my_submission                  # (to start) a folder that already runs
ssbu-arena check my_submission                 # the check below + explanations of common mistakes
ssbu-arena pack my_submission                  # check again, then my_submission-VERSION.zip to send in
python -m ssbu_gym.submission my_submission    # the bare check (or my_submission.zip)
```

`check` also reads your Python for the mistakes people actually make: importing a package that is not in the
sandbox (torch...), using `state["opponent"]["dx"]` (the opponent's view: reversed sign), reading `stock`. `pack` builds a zip whose bytes
depend only on your files (not on timestamps), so its sha256 identifies the entry. `ssbu_gym.helpers` (`Action`, `toward`,
`offstage`...) and `ssbu_gym.nn` (run a torch-trained network with numpy) are optional helpers; `docs/QUICKSTART.md`
and `docs/TRAINING.md` show both.

It builds your policy from the manifest, runs 200 decisions on synthetic states
(both sides, odd statuses), and checks: manifest, import, action shape, NaN,
decision time, and that `reset()` restores the start. Exit code 0 means it
passed. Passing does not mean it plays well, only that it will not fail to run.

The check runs your policy **in the same sandbox as a match** (Landlock + seccomp, when the machine supports it;
otherwise it warns, and `--no-sandbox` runs it inside the checking process: only for your own code), so a
policy that writes a file, opens a socket or starts a process fails here too. `ssbu-arena validate` is the
host's version: it refuses to run unsandboxed unless `--no-sandbox` is given.

## 8. Test on the game

Everything is tested on the real game (see `docs/ENVIRONMENT.md` for setup).
Against the CPU it works today:

```python
from ssbu_gym import duel, launch, match, submission

with launch.Game(launch.SOLO_MATCH, speed=4) as game:
    mine = submission.load_policy("my_submission")
    result = match.play_match(mine, duel.CPU(7),
                              lambda players: game.make_duel(players, max_steps=900),
                              episodes=5, seed=0)
    print(result.summary())
```

Against another policy, either side is a policy or `duel.CPU(level)`:

```python
with launch.Game(launch.DUEL_MATCH, speed=4) as game:      # two human fighters
    a = submission.load_policy("my_submission")
    b = submission.load_policy("examples/dk_bc")
    result = match.play_match(a, b, lambda players: game.make_duel(players, max_steps=900),
                              episodes=6, seed=0)
```

Sides alternate every episode with the same seeds. Use `SOLO_MATCH` for the CPU.

## 9. Using the sample as a base

`examples/dk_bc/policy.py` shows the pieces most policies need:

* building your own observation from `state["self"]` / `state["opponent"]`
  (the sample uses damage buckets and one extra memory feature, "up special
  already used", which it tracks itself because the state has no memory);
* loading weights relative to the file;
* a seeded RNG in `reset()`;
* decoding a model output into `buttons` and `stick`.

It is the first behavioural clone of recorded Donkey Kong play, with no reinforcement
learning on top. It is a baseline to beat, not a strong player. The numpy network
reproduces the torch model's logits to 4e-6 (`tests/test_submission.py`).
