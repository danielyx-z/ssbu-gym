# The environment

How the pieces fit, and how to play a policy against the CPU on a live game.
There is no simulator or mock: everything runs on the real game.

## 1. What runs where

```
 your policy ──act(state)──┐
                           ▼
   ssbu_gym.Duel ── pads ──► SSBU recomp (the game, lockstep) ──► state block
        ▲                                                          │
        └───────────────── ssbu_gym reader ◄───────────────────────┘
```

* **The game** is the open-source SSBU recomp (`OpenSmash-Ultimate/ssbu-recomp`)
  built from **your own** game dump, plus a small set of RL patches (the
  `rl-runtime` branch; see `docs/RL_RUNTIME.md` in that repo). No game files are
  distributed.
* **Lockstep:** the game stops after every decision and runs exactly 2 frames
  when told to. Results do not depend on how fast your policy or the machine is.
* **State** is read from shared memory (`/dev/shm/ssbu_state.bin`), written by a
  reader process that follows the game.
* **Input** goes to two virtual pads (`/dev/shm/ssbu_pads.bin`), menus included.
  No uinput device and no window focus are needed.

## 2. Tiers

| Tier | You need | You can |
|---|---|---|
| 1. No game | Python, numpy | write a policy and check it with `python -m ssbu_gym.submission` (format, speed, action shape) |
| 2. Live | the game dump, the runtime branch, Linux, a display | play against the CPU, train with RL, run the live tests |
| 3. Hosted | nothing | *(planned)* submit to a runner and get a result |

## 3. Start the game and play the CPU

```python
from ssbu_gym import duel, launch, match, submission

with launch.Game(launch.SOLO_MATCH, speed=4) as game:   # game + reader + menus, fight is on
    policy = submission.load_policy("examples/dk_bc")
    d = game.make_duel((policy, duel.CPU(7)), max_steps=1800)
    d.reset(seed=0)
    for _ in range(1800):
        r = d.step()
        if r.terminated or r.truncated:
            break
    print([s.as_dict() for s in d.scores])
    d.close()
```

* `launch.Game` starts the game and the reader, walks the menus with the pads
  block, and restarts the game if the walk lands on the wrong screen (about one
  launch in three under CPU load). It needs `SSBU_RECOMP_DIR` (or a
  `ssbu-recomp` checkout beside this repository). Logs go to `~/.cache/ssbu_gym/`.
  A launch takes about 40 seconds. Use `speed=4`: lockstep needs a speed other than 1, and the menu walk's timing is only tuned for 4.
* `SOLO_MATCH` is Donkey Kong (you) against a level-7 CPU Donkey Kong on Final
  Destination, 255 stocks, 999 minutes, items and hazards off. Change the level
  with `duel.CPU(level)` and `cpu=` in the match string.
* `game.make_duel(players)` gives a lockstep `Duel`. It checks the players
  against the match: a game started against the CPU takes `(policy, CPU(n))`.
* `match.play_match(a, b, make, episodes=N)` runs a series and totals the scores.
  `make` is called once per episode with the pair of players:
  `lambda players: game.make_duel(players, max_steps=900)`.

What a `Duel` does each decision: build your ego-relative state, call
`policy.act`, write the action to your pad, advance the game exactly 2 frames,
update the score. A decision slower than `decision_timeout` (0.25 s by default)
is replaced by a neutral action and counted in `d.late_decisions`.

Between two policies `Duel.reset()` also waits (up to 12 neutral decisions, not counted) until both fighters stand still, because a reset keeps the last run's momentum for a few frames. Against the CPU this is skipped, as it attacks at once.

`Duel.reset()` returns both fighters to their spawn points (x = ±36, on the
ground). A reset right after a death hands back a respawning fighter, so the
reset is repeated, up to 3 times, until both fighters are at the spawn.

## 4. One policy as a Gymnasium environment

`ssbu_gym.env.gym_env.SSBUGymEnv` is a Gymnasium environment (`reset`, `step`,
`observation_space`, `action_space`), used by `Duel` underneath:

* observation: 112 floats (you first, then the opponent)
* action: `Dict(buttons=MultiBinary(12), stick=Box(2), cstick=Box(2))`
* one `step` = `frame_skip` game frames (`Game.make_duel` uses 2)
* `reward_mode="combat"` pays damage dealt/taken, KO and stock terms and optional
  recovery shaping (`gym_reward.RewardConfig`); `"none"` gives 0
* the episode ends when the match ends, on a stock loss when the match has few
  stocks, or at `max_steps` (truncation)

Pass `input_adapter=NoopInputAdapter()` when something else writes the pads
(`Duel` does). The default adapter is a uinput pad, which needs `/dev/uinput`.

## 5. Runtime switches

The runtime reads these variables (`launch.Game` sets them; full list in the
runtime's `docs/RL_RUNTIME.md`):

| Variable | |
|---|---|
| `SSBU_RL=1` | publish the control block, accept resets |
| `SSBU_RL_MODE=1` | reset by calling the game's own rematch (about 1 s) |
| `SSBU_GATE=1`, `SSBU_SPEED=4` | lockstep, 4× display speed |
| `SSBU_PAD_FROM_CTL=1` | pads come from `ssbu_pads.bin` |
| `SSBU_INPUT_NO_FOCUS=1` | keep input live when the window is not focused |

## 6. Testing

```bash
pip install -e ".[dev]"
pytest                                  # no game: pure functions, formats, the validator
SSBU_LIVE=1 pytest tests/test_live_game.py   # starts the game; about 1 minute
```

The live tests check, on the real game: every decision is exactly 2 frames, our
pad moves our fighter and an idle policy stays put, the CPU plays by itself,
resets return to the spawn (also after a death), a late decision is neutral,
the match runner against the CPU, and the sample submission playing a fight.

## 7. Status and known issues

| Part | State |
|---|---|
| Policy against the CPU: launch, menus, lockstep, pads, reset, scoring, match runner, sample submission | **works on the real game** (10 live tests) |
| Both cases: policy vs CPU, policy vs policy, either side | **13 live tests pass** |
| Policy against policy (two human fighters, one pad each) | **works on the real game** (3 live tests) |
| Menu walk | works; a launch fails and is retried about 1 time in 3 under load |
| Sandboxed policy process (`sandbox.py`, 15 tests with hostile policies), `ssbu-arena validate/doctor/run` | **works** (run checked live, sandboxed, vs CPU and vs a policy) |
| Hosted runner, runtime manifest with checksums | not built |
| Public runtime fork | prepared locally, not published; the live runs above used the private build, not yet the public `rl-runtime` branch |
| Character rule (Donkey Kong mirror) | assumed, not confirmed |

**Two players on one game.** Works. A human player 2 made from the saved CPU panel
has controller slot -1, so the game gave it no pad and it read player 1's. The
runtime now sets slot 1 for it (`SSBU_RL_P2SLOT=1`, set by `launch.Game` when the
match has `p2=human`), and pad 1 of the pads block then drives player 2 alone.
Checked live: pad 0 moves only fighter 1, pad 1 only fighter 2; two scripted
policies and the sample submission against itself play full lockstep matches,
sides alternate, and the scores are zero-sum.

The uinput backend (`backend="uinput"`) is kept but is a dead end for two humans:
the controllers join and both hands work, but no "READY TO FIGHT" banner appears.

**Other known behaviour**
* The CPU keeps its own state across rematches, so it can start an episode in
  the middle of an action. Our fighter always starts at rest.
* A fighter that is about to respawn at the moment of a reset is handled by the
  repeated reset above.


## Characters, the unlocked save and projectiles

**Characters.** Any fighter the save has unlocked can be played: `launch.solo_match(level, p1, p2)` and
`launch.duel_match(p1, p2)` take the internal names (`donkey`, `mario`, `samus`, `pikachu`, `link`, ...). A
submission names its character in `submission.json` (`"character"`), and `ssbu-arena run` launches the game
for it (`cpu:5:samus` makes the CPU opponent Samus). Between two policies of different characters the game has
to restart to swap sides, so the arena plays all episodes of one side first (one restart). A fresh install only
has the default roster unlocked; the 100% save (`Game(..., userdata=...)`, a folder in the `play.sh --userdata`
layout) unlocks the rest. The saved CPU panel and rulesets the menu walk relies on survive in that save
(checked: solo and duel launches reach the fight).

**Fighter kind.** `state["self"]["kind"]` is the fighter id (Mario is 0, Donkey Kong 1). A kind of 0 is a real
fighter; the launcher used to treat it as an empty slot, which hung the menu walk for Mario.

**Projectiles.** `state["projectiles"]` lists the weapons and items on the stage, nearest to you first (at most
16):

```
{"pool": 1, "kind": 21, "name": "mario_fireball", "owner": "self"|"opponent"|"none",
 "x", "y", "dx", "dy" (relative to your fighter), "vx", "vy" (per game frame, from the last decision),
 "age" (frames since first seen), "status"}
```

Read from the game's `BattleObjectManager` pools (`ssbu_gym/objects.py` has the layout). Pool 1 holds weapons
(fireballs, charge shots, arrows; `owner` is the player that made it), pool 4 items and thrown things such as
Link's bombs (no owner), pool 2 enemies and pool 3 stage gimmicks (nothing seen in versus). The flat `obs` vector
is unchanged, so existing policies keep working; use the list. Checked on the real game with Mario's fireball as
either player: owner, position (relative to the fighters, matched against the rendered frames) and speed
(about 1.4 per frame, away from the caster). Kinds seen so far for other characters (Samus, Pikachu, Link) have
stable numbers per character, but only kind 21 (`mario_fireball`) is named; the rest appear as `kind_<n>` until
someone watches them. Hitboxes are in `hitboxes` (see below).

**Hitboxes.** Each projectile carries `hitboxes`: the live hitboxes right now, each
`{"damage", "size", "angle", "kbg", "fkb", "bkb"}` (size is the radius in world units; angle 361 is the
game's "Sakurai" angle). They come from the object's AttackModule (accessor + 0xA0; module + 0x68 is an array of
0x130-byte AttackData, damage at +0x20, size +0x24, angle +0x28, kbg +0x2C, fkb +0x30, bkb +0x34; a hitbox is
live when its pointer at +0x100 is set). An empty list means no hitbox is live (a charging shot, a cape).
Found by dumping the module while Mario's fireball and jab were active, and checked on the real game:

| projectile | live hitboxes (damage / size / angle, kbg, bkb) | notes |
|---|---|---|
| Mario fireball (kind 21) | 5.0 / 2.4 / 361, 20, 35, then 5.0 / 2.2 / 361, 15, 28, then 4.0 / 2.0 / 361, 10, 22 | weakens as it travels (the game's own fireball falloff) |
| Pikachu thunder jolt (kind 77) | 6.0 / 3.0 and 5.0 / 1.8, later 5.0 / 3.0 and 4.0 / 1.8 | two hitboxes |
| Link's kind 31 | 4.0 / 1.35 / 361, 71, 10 | |
| Samus charge shot (kind 37), full charge | 28.0 / 8.0 / angle 40, 50, 46 | seen once |

`damage` is the base value in the hitbox, not what the opponent will lose: the game multiplies it (the first
fireball hit took 5.04 off Donkey Kong, a thunder jolt 6.30). The position of a hitbox is the projectile's own
`x`, `y` (plus a per-hitbox offset the game keeps elsewhere, not read yet); fighters' own attack hitboxes are in
the same module but need the bone positions to place them, which is not done. Objects without an AttackModule
return none (values outside damage 0 to 200, size 0 to 100, angle -1 to 361 are dropped as garbage).

Caveats: velocity comes from consecutive decisions, so when a slot is reused by a new projectile within 40 units
the first reading can show a false speed (a Pikachu jolt read 13 per frame once); trust `age >= 2` values.
`examples/probe_objects.py <character>` lists the kinds a character makes and how they move.

## Launch and reset safety nets

Two intermittent failures were seen on the real game (about one launch or reset in thirty, not reproduced on
demand; the cause is not found): a reset the runtime reports as an error, and a launch where a pad does not move
its fighter. They are handled, not explained:

* `Game.start` checks every human pad after the fight starts (pushes it towards the centre, watches the fighter
  move) and restarts the game if one does not respond (an `attempt N failed: pad 2 does not move its fighter`
  line, a copy of the log in `~/.cache/ssbu_gym/dead_pad_<time>.log`).
* `Duel.reset` retries a refused reset (4 retries, 1 to 4 s apart, counted in `duel.reset_retries`). If it still
  fails, the error carries the last `debug reset:` lines of the game log and a copy of the log
  (`~/.cache/ssbu_gym/reset_failure_<time>.log`).

## Seeing projectiles: the live view

`python -m ssbu_gym.scripts.live_view` draws the match from the game's memory. Weapons and items come from the
object reader (`--objects reader`, the default; `--objects extra` uses the old extra block, which has no hitboxes).
Each projectile is a dot in its owner's colour (player 1 blue, player 2 orange, purple/teal when it has no owner),
with a dashed ring of the live hitbox radius, an arrow for ten frames of travel, and a label such as
`kind_37 17.3%/r5.2` (damage and radius). The field table lists them with their knockback numbers.
`--focus 120` zooms the map on the stage and `--no-panel` hides the table, for a narrow window next to the game.
While the game is paused (lockstep) the view keeps refreshing the projectiles.

Checked against a ranged CPU (Samus and Link at level 7, `tests/test_live_game.py::RangedCpuLiveTest`): the CPU's
charge shots, missiles, boomerang, arrows and bombs arrive as the opponent's with live hitboxes (a fully charged
Samus shot 28.0 / r8.0, Link's boomerang 8.0 / r4.0 falling to 3.0 / r3.6, a Link bomb explosion 7.0 / r14.0).

## The arena view (a nicer, debugging-first HUD)

`python -m ssbu_gym.scripts.view` (or `ssbu-view`) is the viewer to use while building a policy. Open it next to
a running game: it finds the game window and sits beside it; `--compact` makes a narrow 620x720 version that fits
beside a 1280x720 game window, `--mock` shows an animated fake match without a game.

* **Map:** the stage with its ledges, both fighters as capsules in their colours (blue player 1, orange player 2)
  with facing, velocity arrows, trails, the distance between them, shield bubbles, hit flashes with the damage dealt,
  and every projectile with its owner's colour, a ring of its live hitbox radius, its velocity and a
  `damage/radius` label. It zooms out on its own when something leaves the stage (`F` fixes the zoom, `+`/`-` change it).
* **Fighter cards:** damage with a bar, state name/id/frame, condition chips (air or ground, hitstun, shield,
  helpless, ledge, KO, actionable or busy), jumps left, position and velocity, and a controller overlay (both sticks,
  face buttons, shoulders) of what the pad is sending right now. The quickest way to see whether an action reaches
  the game.
* **Episode strip:** step / max steps, the running score, how long the policy took per decision against its budget
  (turns amber when over half), late decisions, reset retries and object-read errors. A run publishes this through
  `~/.cache/ssbu_gym/status.json` (`Duel.write_status`, on by default for `Game.make_duel`; `--status` points the view
  elsewhere). Without a run the strip says so.
* **Damage graph** of both fighters and an **event log**: hits with the damage taken, KOs, projectile spawns with
  their hitbox numbers; `V` adds every state change.
* **Freshness:** LIVE (new frames), LOCKSTEP (the game waits for the policy between decisions, so the frame does not
  advance and that is healthy), IDLE, STALE or NO GAME.

The older `live_view` (field table, training stats strip) is kept. Fighter names come from the run's status when it is
there; otherwise only Mario, Donkey Kong and Samus are known by kind id and the rest show as `KIND n`. Action-state
names are the Donkey Kong-centred table, so character-specific states show as `ST<id>`.
