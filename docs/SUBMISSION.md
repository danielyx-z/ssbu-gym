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
| `author` | no | who you are: any plain text on one line, at most 100 characters (a name, a handle, a team). Shown in `result.json`; not checked |
| `linkedin` | no | optional, `https://www.linkedin.com/in/...`; shown in `result.json` |
| `description` | no | free text |
| `character` | no | fighter to play (default `"donkey"`): `donkey`, `mario`, `link`, `samus`, `pikachu`, `robot`, `cloud`, `ganon`, `roy`, `fox`, `sheik`, `rockman`, `snake`, `peach`, `diddy`, `toonlink`, `murabito`, `falco`. `ssbu-arena init NAME --character X` sets it |
| `requires` | no | packages you import, **pinned** (`"numpy==2.1.3"`): it is the record of what your bot ran on, for the host to reproduce. `numpy`, `ssbu-gym` are always there |

Zip files may hold the files at the top level or inside one folder. Unsafe paths
(`../x`) are refused. A submission may be at most 200 MB unpacked and 5000 files (a zip that declares more
is refused before it is unpacked).

## 2. The policy interface

```python
class Policy:
    def __init__(self):            # no arguments; load files relative to this file
        ...
    def reset(self):               # start of every game (episode): clear all memory
        ...
    def act(self, state: dict):    # once per decision; return an action
        ...
```

* `Policy()` is built once per match. Load weights in `__init__`, not in `act`.
* `reset()` is called before every game (one game is one episode). Anything that carries over (a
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
| `score` | this game from your side: `dealt`, `taken`, `kos` (opponent stocks taken), `deaths` (your stocks lost), `score` (the tiebreak, section 6), `stocks_left`, `percent` (your damage now) |
| `step`, `max_steps`, `time_left` | decisions taken so far in this game, the game clock (5400 = 3 minutes), and the decisions left on it (`max_steps - step`) |

The whole shape is defined in `ssbu_gym/state_schema.py` (`python -m ssbu_gym.state_schema` prints it;
`check_state(state)` verifies a state, and the live tests run it on real game states). The generated full
reference is [`docs/STATES.md`](STATES.md).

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
| `shield_hp`, `shield_max` | shield health now and when full (50) |
| `hitstun_frames` | frames of hitstun left after being hit |
| `hit_status` | 0 normal, 1 invincible, 2 intangible (dodge, ledge), 3 off (KO) |
| `ledge_grabs` | ledge grabs since last on the ground |
| `resources` | the character's stored resources: Donkey Kong `punch_charge` (0..110), Samus `charge_shot` (0..112), Sheik `needles` (0..6), R.O.B. `laser_energy` and `booster_fuel`, Cloud `limit_gauge`; empty for the others |
| `motion`, `motion_frame`, `motion_end` | the animation (`attack_11`...; uncommon ones as a Hash40 in hex), its frame and its last frame |
| `action_frame` | frames into the current action |
| `on_ground`, `jumps_left`, `is_actionable` | movement state |
| `shield`, `hitstun` | derived from the status id |
| `dx`, `dy`, `facing_rel` | opponent minus self; `facing_rel` +1 when the opponent is in front |
| `dist_to_blast` | distance to the nearest blast zone |
| `is_on_rebirth` | on the revival platform (after losing a stock) |
| `stocks_left` | stocks this fighter has left in the game: 3 at the start, one less after each death; the game ends when one reaches 0. Counted by the arena (section 6), so it is exact. |
| `buttons`, `stick_x`, `stick_y`, `cstick_x`, `cstick_y`, `trigger` | your fighter's current controller input (only in `state["self"]`; the opponent has no input fields) |
| `stock` | the game's raw field: **not a count** (it reads -1, 0 or 3 whatever happened). Use `stocks_left`. |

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
| Decision budget | 250 ms per `act()`. A decision that is late is replaced by a neutral action and counted. More than 10% of a game's clock (900 of 5400 decisions) late is a fault (below). |
| Game length | at most 5400 decisions (the 3-minute clock); less when a fighter loses its 3rd stock. `ssbu-arena run --steps` changes the clock for testing (the result then says `"standard": false`); the tournament manifest pins 5400. A full game takes about 100 s of wall clock at speed 4 with a fast policy. |
| Size | 200 MB |
| Dependencies | numpy and ssbu-gym are present. Anything else must be in your zip. `requires` is informational for now: nothing installs packages for you. |
| Network and files | The tournament runs your policy in a separate sandboxed process (`ssbu_gym.sandbox`: Landlock + seccomp, Linux 6.7+). It can read only its own submission folder and Python's libraries; it cannot write files, open sockets, read `/dev/shm` or other processes' memory, or exec. Memory is capped (4 GB) and each call has a hard 10 s limit. Write your policy so it only reads files in its own submission folder. |

`validate` (below) measures your decision time. Aim for under 10 ms.

## 6. How a match is scored

**Reading `result.json`:** a match is several games (`summary.episodes`; the hosted runner plays one by default). `episodes[i]` is one game: its
`kos` and `deaths` are at most 3 each (a game ends at 3 stocks lost). `summary.a` / `summary.b` are **totals over all those
games**, so `kos: 6` after two games is 3 + 3, and `deaths` is the other side's `kos`. `stocks_left` and `percent` exist only per game.

The rules are in one place, `ssbu_gym/rules.py`; this section is its prose version.

* **Set-up:** each side plays its own fighter (`character` in `submission.json`, default Donkey Kong) on Final
  Destination (`stage=end`), items and hazards off, **3 stocks, 3 minutes**. The game's own rule is left
  wide (`stock=255,time=999`) and the arena enforces the 3-stock / 3-minute rule in Python: with the real rule in the
  game, its results screen ends the fight and the in-fight reset between games is refused. The HUD shows 255 stocks;
  the score and `stocks_left` / `time_left` are the tournament's.
* **A game** (one episode) starts with both fighters at their spawn points with 3 stocks and 0 %. It ends at the
  first of:
  * a fighter loses its **3rd stock** (`end_reason: "stocks"`), on the decision it dies;
  * the **3-minute clock** runs out: 5400 decisions after the start (`"time"`);
  * the game ends the fight by itself (`"game_end"`). With the game's own rule set wide this means something broke:
    a match does not score it, it restarts the game and replays the game with the same seed (void after repeated
    failures).

  Stocks are counted by the arena: a death is your fighter entering a KO status (181 or 470), so
  `stocks_left = 3 - deaths`. The game's own `stock` field is not used (it is not a count).
* **Who wins a game:** more stocks left wins. With equal stocks (the clock ran out) the lower damage percent wins
  (compared to 0.1 %). Still equal, or both fighters lost their last stock on the same decision: a draw. This is
  Smash's own timed stock rule, without sudden death.
* **A match** is several games. Each game gives points: **win 1, draw ½, loss 0**. More points wins the match. With
  equal points the **tiebreak** decides: the sum over the games of
  `damage dealt − damage taken + 500 × (opponent deaths − your deaths)` (minus 500 per fault, below). Equal
  tiebreak too: a draw. The tiebreak score is also reported per game as a diagnostic (`score`).
* Between two policies **sides alternate** every game and each seed is played on both sides, so a policy that only
  works on one side or one seed gains nothing. (Against the CPU you are always player 1.)
* **A policy fault loses the game.** A fault is: `act()` or `reset()` raises, the sandbox process dies,
  a call takes over 10 s, the action is invalid (wrong shape, NaN or infinite values), or more than 10% of
  the game's clock is late decisions. The game ends there, is recorded with the error and who faulted, and is a
  **win for the opponent** whatever the stocks were (`decided_by: "fault"`). The faulting side also loses 500
  tiebreak points (one stock) and the opponent's tiebreak is not credited (it stays as it stood), so crashing on
  purpose never beats playing on. The next game starts with a fresh policy process.
* **A game failure is not your fault.** If the game dies or a reset is refused, the arena restarts the game
  and replays the same game (same seed, up to 2 times). A game that still cannot be played is *void*:
  not scored, and the whole result is marked `complete: false` and must not be used for ranking.
* Playing against the CPU uses level 7 unless the event says otherwise.
* Results are mostly repeatable on the live game. Two bots with the same seed, same seats, play the same game decision
  for decision in most launches (4 of 5 measured, 1500 decisions each); a launch right after a rebuild, with a cold
  shader cache, deviated by a frame. A different seed plays differently after the first hit, by design. The CPU
  opponent is not reproducible. That is one more reason a match is several games.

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
                              lambda players: game.make_duel(players),   # 3 stocks, 5400 decisions
                              episodes=4, seed=0)
    print(result.summary())          # games won, points, winner, tiebreak totals
```

Against another policy, either side is a policy or `duel.CPU(level)`:

```python
with launch.Game(launch.DUEL_MATCH, speed=4) as game:      # two human fighters
    a = submission.load_policy("my_submission")
    b = submission.load_policy("examples/dk_bc")
    result = match.play_match(a, b, lambda players: game.make_duel(players),
                              episodes=4, seed=0)
```

Sides alternate every game with the same seeds. Use `SOLO_MATCH` for the CPU. For a quick test pass
`max_steps=900` (30 s on the clock) to `make_duel`; the tournament plays the full 5400.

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
