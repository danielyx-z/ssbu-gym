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
  series in `runtime/`; `ssbu-arena runtime apply` puts them on a branch `rl-runtime`, `runtime build` relinks the
  host binary in seconds; see `runtime/README.md`). No game files are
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
| 3. Hosted | nothing | submit to a runner and get a result (`docs/HOSTED.md`) |

## 3. Start the game and play the CPU

```python
from ssbu_gym import duel, launch, match, submission

with launch.Game(launch.SOLO_MATCH, speed=4) as game:   # game + reader + menus, fight is on
    policy = submission.load_policy("examples/dk_bc")
    d = game.make_duel((policy, duel.CPU(7)))       # one game: 3 stocks, 3 minutes
    d.reset(seed=0)
    while True:
        r = d.step()
        if r.terminated or r.truncated:
            break
    print(r.end_reason, d.outcome(), [s.as_dict() for s in d.scores])
    d.close()
```

* `launch.Game` starts the game and the reader, walks the menus with the pads
  block, and restarts the game if the walk lands on the wrong screen (about one
  launch in three under CPU load). It needs `SSBU_RECOMP_DIR` (or a
  `ssbu-recomp` checkout beside this repository). Logs go to `~/.cache/ssbu_gym/`.
  A launch takes about 30 to 40 seconds. Set `SSBU_SAVE_BACKUP=<a known-good system_data.bin>` and every launch first copies it over the game's save (target: `SSBU_SAVE_TARGET`, default the userdata `save/save_data/system_data.bin`; a game started with its own `userdata=` folder is only restored when `SSBU_SAVE_TARGET` is set): each game session rewrites that file, and a drifted copy parks the menu walk on the rule-set picker. `SSBU_MENU_TIMEOUT=60` shortens the time one menu walk gets before the game is restarted (default 120 s; a failed walk costs the whole timeout). Use `speed=4`: lockstep needs a speed other than 1, and the menu walk's timing is only tuned for 4.
* `SOLO_MATCH` is you against a level-7 CPU on Final
  Destination, items and hazards off; both default to Donkey Kong (`launch.solo_match(level, p1, p2)` picks other fighters). The tournament rule is 3 stocks and 3 minutes, enforced by the arena; the
  match string carries the game's wide internal rule (`rules.MATCH_RULES`, 255 stocks / 999 minutes) so the game
  never ends the fight itself and the in-fight reset between games keeps working (the HUD therefore shows 255).
  Change the level
  with `duel.CPU(level)` and `cpu=` in the match string.
* One launch gives a fighter about 100 deaths: the game's wide stock count runs down across resets, and at 0 the
  game ends its fight and refuses every further reset. `make_duel` / `make_env` restart a worn-out game before making
  the next one; code that keeps one env or `Duel` for many games checks `game.worn_out()` between them and calls
  `game.restart()` after closing it.
* `game.make_duel(players)` gives a lockstep `Duel`. It checks the players
  against the match: a game started against the CPU takes `(policy, CPU(n))`.
* `match.play_match(a, b, make, episodes=N)` runs a series of games and decides the match (game points, then the tiebreak score).
  `make` is called once per episode with the pair of players:
  `lambda players: game.make_duel(players, max_steps=5400)`.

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

`launch.Game.make_env()` gives this env ready to use against the CPU (you are player 1; actions go to pad 0;
`reward_mode="combat"`):

```python
with launch.Game(launch.SOLO_MATCH, speed=4) as game:
    env = game.make_env(max_steps=5400)
    obs, info = env.reset(seed=0)
    obs, reward, terminated, truncated, info = env.step(env.action_space.sample())
    env.close()
```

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
SSBU_LIVE=1 pytest tests/test_live_game.py   # starts the game; several minutes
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
| Hosted runner, runtime manifest with checksums | **works** (runner: `docs/HOSTED.md`; manifest: `ssbu-arena manifest`) |
| Public runtime fork | the patch series is in `runtime/` (apply with `ssbu-arena runtime apply`; applies cleanly, compiles); not published as a repository; the live runs above used the private build, not yet one built from this series |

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
* **Reproducibility (measured 2026-12-01 on the author's machine).** With `SSBU_RL_DETERMINISTIC_RESET` on (the default in
  the patched runtime), two human-controlled fighters given the same seed and inputs start bit-identical at every reset
  (8 of 8; before 0 of 15). Causes fixed: the game's other random generators were not re-seeded, one of them is drawn from
  by a thread that races the game thread (now re-seeded every frame), the synthetic pad was cached once per millisecond,
  the observed vx/vy were wall-clock derivatives, each fighter's match history (damage totals, the attack record ring
  behind move staling) survived the rematch, a fighter left in the air by the last game, and the game picks the spawn
  side at random per launch (player 1 is now always on +x). Result: dk_bc against starter, 2 games x 1500 decisions with
  seats alternating, in 5 separate launches: 4 identical decision for decision (states and actions); the first launch
  after a rebuild (cold shader cache) deviated by one frame at decision 499 to 705. A different seed plays differently
  after the first hit. Not solved: that timing-dependent deviation, and the CPU, which keeps AI state across rematches
  (its state is not in any region I could dump) and is not reproducible.
* The CPU keeps its own state across rematches, so it can start an episode in
  the middle of an action. Our fighter always starts at rest.
* A fighter that is about to respawn at the moment of a reset is handled by the
  repeated reset above.


## The game save

The menu walk needs a known-good `system_data.bin` with the saved rulesets, the saved CPU panel and the characters it
has unlocked. Every game session rewrites that file, and a drifted copy parks the menu walk on the rule-set picker.

`SSBU_SAVE_BACKUP` names the known-good file; before each launch it is copied over `SSBU_SAVE_TARGET`, which defaults
to `~/.local/share/ssbu-recomp/userdata/save/save_data/system_data.bin` (or
`<userdata>/save/save_data/system_data.bin` for a game started with its own `userdata=`). A game started with its own
`userdata=` folder is left alone unless `SSBU_SAVE_TARGET` is set: the backup is the default folder's save, and copying
it over another one would destroy it.

The other files of the save folder are not needed; the game makes its own. In Docker the known-good file is mounted as
`/seed/system_data.bin` (`docs/DOCKER.md`). How to prepare that save in-game is not documented in this repository: the
organiser must supply the known-good `system_data.bin`.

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

**Projectiles and items.** `state["projectiles"]` lists every weapon, item and stage object on the stage, nearest
to you first (at most 32):

```
{"pool": 1, "category": "weapon"|"item"|"enemy"|"stage", "kind": 21, "name": "mario_fireball",
 "owner": "self"|"opponent"|"none", "owner_source": "game"|"character"|"nearest"|"none",
 "x", "y", "dx", "dy" (relative to your fighter), "vx", "vy" (per game frame, from the last decision),
 "age" (frames since first seen), "status", "hitboxes": [...]}
```

Read from the game's `BattleObjectManager` pools (`ssbu_gym/objects.py` has the layout): pool 1 weapons, 2 enemies,
3 stage objects, 4 items. **Names** are the game's own, for all 614 weapon kinds and 438 item kinds
(`ssbu_gym.kinds`, a table generated from skyline-smash's `lua_const.rs` by `tools/gen_kinds.py`): `samus_cshot`,
`link_bowarrow`, `robot_gyro`, `snake_trenchmortar_bullet`, `linkbomb`, `diddypeanuts`... Some weapons are props a
fighter holds (`ganon_sword`, `link_bow`, `mario_pump`, `fox_blaster`): they show up while the move is out and
have no hitbox of their own. **Owner:** a weapon names its player in its own slot (`owner_source: "game"`); an item
does not, so the env gives it to the one player whose character makes that item (`"character"`, e.g. `linkbomb`
→ Link), or in a mirror match, or for an item no single character makes (`explosionbomb`), to the fighter nearest
to where it appeared (`"nearest"`; env matches play with items off, so every item comes from a fighter). Stage
objects have no owner.

Checked on the real game, 18 characters, every move of each (B, side-B, down-B, up-B, jab, tilts, smashes, grab):
Mario, Link, Samus, Pikachu, R.O.B., Cloud, Ganondorf, Roy, Fox, Sheik, Mega Man, Snake, Peach, Diddy Kong,
Toon Link, Villager, Donkey Kong, Falco. Every object had its game name and the right owner, no read errors:

| character | what the env saw |
|---|---|
| Mario | mario_fireball, mario_mantle (cape), mario_pump / mario_pump_water |
| Link | link_bowarrow, link_boomerang, link_bow, linkbomb (item) |
| Samus | samus_cshot, samus_bomb, samus_supermissile, samus_gbeam (grapple) |
| Pikachu | pikachu_dengeki (jolt), pikachu_kaminari (thunder), pikachu_cloud |
| R.O.B. | robot_gyro, robot_gyro_holder |
| Ganondorf | ganon_sword (a held prop, no hitbox) |
| Fox / Falco | fox_blaster, fox_blaster_bullet, fox_illusion; falco_* the same |
| Sheik | sheik_needle, sheik_needlehave, sheik_fusin, explosionbomb (item) |
| Mega Man | rockman_rockbuster, rockman_chargeshot, rockman_crashbomb, rockman_leafshield, metalblade (item) |
| Snake | snake_c4, snake_cypher, snake_nikita, snake_rpg7, snake_trenchmortar(_bullet), snakegrenade (item) |
| Peach / Diddy | peach_kassar, peach_kinopio, peachdaikon (item); diddy_gun, diddypeanuts (item) |
| Toon Link | toonlink_bowarrow, toonlink_boomerang, toonlink_hookshot(_hand), toonlinkbomb (item) |
| Villager | murabito_clayrocket, murabito_firework, murabito_bowling_ball, murabito_balloon, murabito_umbrella... |

**Hitboxes.** Each projectile, and each fighter (`state["self"]["hitboxes"]`, `state["opponent"]["hitboxes"]`: the
fighter's own attacks), carries `hitboxes`: the live hitboxes right now, each
`{"id", "x", "y", "damage", "size", "angle", "kbg", "fkb", "bkb"}` (`x`, `y` the centre in world coordinates; size is
the radius in world units; angle 361 is the game's "Sakurai" angle). The centre is the live hitbox object's
(AttackData + 0x100, + 0x10): Mario's jab reads -30 / -27 / -24 with Mario at -36; Mega Man's leaf shield circles
him about 13 away; a fireball's centre is the fireball. They come from the object's AttackModule (accessor + 0xA0; module + 0x68 is an array of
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

**One command:** `ssbu-watch mybot [--opponent cpu:7|other_bot.zip] [--episodes 3]` runs the match (every `ssbu-arena run` option works)
and opens this view beside the game for its length; `--no-view` turns it off, `--view-full` / `--view-focus N` change it. Without a
display or tkinter the match still runs and it says why there is no view.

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

The map also draws each fighter's own live hitboxes (red discs ringed in the player's colour, with the strongest
damage over them), and each card shows the game's state name, its group, the animation with its frame / last frame,
and hitlag. Fighter and state names come from the game's tables for every character.

The older `live_view` (field table, training stats strip) is kept.

## Fighter states: the same ids for every character

`state["self"]["action_state"]` is the game's status kind. Ids below 480 mean the same thing for every fighter,
so a policy trained on one character reads another's states unchanged: 0 `wait`, 11 `jump`, 16 `fall_special`
(helpless), 27/28 `guard_on`/`guard` (shield), 31-33 `escape` (spot dodge, rolls), 39 `attack` (jab), 45-53 the
smashes, 54 `attack_air`, 55 `catch`, 71-79 `damage*` (hitstun, tumble), 117-125 `cliff_*` (ledge), 181 `dead`,
476-479 `special_n`/`special_s`/`special_hi`/`special_lw`. Up-B starts as 478 for everyone (checked live for
Link, Sheik, Peach, Diddy, Toon Link, Villager, Donkey Kong, Falco, Snake, Ganondorf). Ids from 480 up are each
fighter's own follow-ups (Cloud's 483 `special_hi2`, Ganondorf's 486 `special_hi_cling`, DK's 481
`super_lift_wait`), different per character. So the state also carries:

* `status_name`: the game's name of the state for this character (`special_hi_rush` for Falco's 482);
* `status_group`: a character-independent group (`ssbu_gym.kinds.STATUS_GROUPS`): `idle`, `move`, `jump`, `fall`,
  `helpless`, `landing`, `shield`, `shield_break`, `dodge`, `air_dodge`, `attack`, `smash`, `attack_air`,
  `special_n`, `special_s`, `special_hi`, `special_lw`, `special`, `final`, `grab`, `throw`, `grabbed`, `hitstun`,
  `tumble`, `down`, `tech`, `ledge`, `ko`, `taunt`, `other`. Every follow-up state of an up-B is `special_hi`
  whoever does it; use this when one policy should work across characters.
* `motion`: the animation (`attack_11`, `attack_s4_s`, `special_hi`...; uncommon ones as their Hash40 in hex),
  `motion_frame` and `motion_end` (its last frame; `motion_end - motion_frame` is what is left of the move);
* `hitlag`: freeze frames left after a hit (StopModule);
* `hitboxes`: the fighter's own live attack hitboxes, as above.

`ssbu_gym.kinds` has the lookups: `status_name(id, character)`, `status_group(id, character)`,
`weapon_name`, `item_name`, `fighter_name`, `motion_name`, `hash40`. Fighters without a status table of their own
use the one they are built on (Toon Link → Link, Daisy → Peach, Lucina → Marth...). The old name table in
`memory/schema.py` came from another numbering and was wrong for nearly every id; it is now the game's table.

Shield health, hitstun frames left, invincibility / intangibility, ledge grabs and the stored resources of Donkey Kong,
Samus, Sheik, R.O.B. and Cloud are in the fighter state (`shield_hp`, `hitstun_frames`, `hit_status`, `ledge_grabs`,
`resources`); they are not part of the 112-value `obs`. Not available yet: hurtboxes, move staling, grab escape progress,
and the stored resources of other fighters.