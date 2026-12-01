# SSBU Gym Environment / Tournament SDK — Plan

_Last updated: 2026-11-24_

Status: **scaffolded locally** (2026-11-24): `ssbu-gym/` beside this file holds the env core,
tests (196 pass with only numpy + gymnasium + pytest), no remote.  The arena harness, the
policy-vs-policy env and the live checks are not done yet.  Decisions below.
`ssbu-rl` training work is separate; this document is the reference for the
future standalone environment/competition kit.


---

## 0. Decisions (2026-11-24) -- these override later sections where they differ

| Topic | Decision |
|---|---|
| Opponent | **Any policy or the CPU.** A policy is the standard submitted object (`reset()` + `act(state)`); `opponent=CPU(level)` or `opponent=<Policy>`. Policy-vs-policy is part of the env, not an add-on. |
| Player 2 input | The **control-block pads block** (`/dev/shm/ssbu_pads.bin`), not a uinput device: no extra permissions, easy to sandbox. |
| State view | **Ego-relative** (`self` / `opponent`), so one policy plays either side. |
| Fairness | Alternate sides across episodes, same seeds, per-decision timeout for each policy. |
| Character | DK mirror match (**assumed, not confirmed**). |
| Score | `damage_dealt - damage_taken + 500 * (opponent deaths - own deaths)`, from P1's view; winner = higher score. No winner field in the bridge. **Superseded**: a game is 3 stocks / 5 minutes and this score is only the tiebreak (`src/ssbu_gym/rules.py`, docs/SUBMISSION.md section 6). |
| Solo mode | Fixed CPU level 7. |
| Extra block | In the tournament state. |
| Timing | **Lockstep** (frame gate): every decision is exactly 2 frames (30 Hz) whatever the policy's speed; a slow policy is only measured against a wall-clock decision budget. |
| Runtime source | **Public fork** of `ssbu-recomp` with the RL patches (no game files), branch `rl-runtime` (prepared locally, not pushed). Contestants who train live need it plus their own game dump; the tournament uses the same commit. |
| Public runtime has | control block, fast in-fight reset, lockstep gate, seeding, turbo speed, control-block pads (two players), input without window focus, frame-locked clock, `VirtualQuery` fix. |
| Not public | DAgger handover, drill / launch commands, `VirtualQuery` debug switch, hash dump tools. |
| Hash verification | **Dropped**: the state hash is not reproducible across rematches (the CPU opponent keeps state). Verify with logged inputs and scores. |
| Sandbox | Policy in its own process, no network, no `/dev/shm` or game `/proc`, read-only dir, time limits. Check `bwrap`/`unshare` before promising more. |
| Repo | New `ssbu-gym` repo, MIT, package `ssbu_gym`; GitHub repo not created yet. |
| Startup | The arena runner must restart the game and retry when the first menu walk fails (about 1 in 3 under CPU load). |

Contestant tiers: (1) no game: dataset of recorded states and actions + mock env + validator;
(2) live RL: own game dump + the public runtime fork; (3) optional hosted dev runner (one game is
~60 decisions/s, so only for tests).  One game: a 10-episode x 1,800-decision submission is
~5 min plus startup.

---

## 1. Goal

Create a standalone package/repo that exposes the live SSBU recomp as a
**Gymnasium environment plus a competition kit**, with no RL and no behavioral
cloning.

The SDK owns the memory bridge, input, reset, timing, and episode plumbing.
Contestants own feature selection, model architecture, and training.

The tournament shape is:

```text
contestant: writes policy.py, tests against SDK/replay, submits zip
organizer:  runs the zip on one pinned build, records score
```

The SDK must expose **all mapped game state**, not a fixed observation vector.

---

## 2. Key decisions

| Topic | Decision |
|---|---|
| Package name | `ssbu_gym` (not `rl`) |
| Staging | orphan branch `gym-env` in `ssbu-rl`, then split to its own repo |
| Public repo | `ssbu-gym` (env + arena spec/harness) |
| Training repo | `ssbu-rl` depends on pinned `ssbu-gym`; one-way dependency |
| Observation | full state schema (header + fighters + objects + extra) |
| `gym_obs.py` | optional convenience encoder, not the interface |
| Model contract | `reset()` + `act(state) -> action` |
| Standardized parts | state schema, action schema, rules, timing, scoring |
| Free parts | features, model, training, history, normalization |
| Game files | **do not redistribute**; organizer runs the official build |
| Local build | optional; contestants should not have to build the recomp |
| Dependencies | `numpy` + `gymnasium` only (pytest for dev) |

---

## 3. Architecture

```text
ssbu-gym  (public SDK + arena spec)
   ├── ssbu_gym/        env, memory bridge, input/reset, state schema
   ├── ssbu_arena/      policy protocol, loader, runner, scoring, CLI
   ├── spec/            rules, match config, JSON schemas
   ├── templates/       submission template + baselines
   └── examples/

        ▲ pinned dependency
        │
ssbu-rl (private training repo)      organizer runner / CI
```

`ssbu_gym` must never import `ssbu_rl`, PPO, BC, torch, or checkpoints.

---

## 4. Current code to extract

All of this currently lives in `ssbu-rl/src/rl/`.

### Keep

| Path | Purpose |
|---|---|
| `env/gym_env.py` | `SSBUGymEnv`, `RawSnapshotReader`, `ShmFixture` |
| `env/gym_obs.py` | observation profile v1 (optional encoder) |
| `env/gym_action.py` | canonical action dict and spaces |
| `env/gym_reward.py` | optional combat reward |
| `memory/reader.py` | game memory -> `/dev/shm/ssbu_state.bin` |
| `memory/schema.py` | v7 shared-memory layout |
| `memory/gamestate.py` | live address resolution and field reads |
| `memory/memapi.py` | ptrace/process memory |
| `memory/elfsym.py` | ELF symbol offsets |
| `memory/probe.py` | field/address inspection |
| `memory/memmap.json` | address map |
| `input/control_block.py` | `/dev/shm/ssbu_control.bin` |
| `input/gym_reset.py` | fast in-fight reset client |
| `input/gym_input.py` | virtual pad / uinput |
| `input/pads_block.py` | synthetic P2 pads |
| `utils/locks.py` | pad/game locks |
| `utils/match_config.py` | `SSBU_DEBUG_MATCH` parsing |
| `extra/extra_state.py` | extra block publisher/reader |
| `extra/extra_map.json` | extra record definitions |
| `scripts/live_view.py` | debug HUD |
| `scripts/wait_live.py` | wait for a live match |
| `scripts/verify_live_state.py` | field sanity checks |
| `scripts/focus_game.sh` | X focus helper |
| `contracts/CONTRACTS.md` | protocol source; rewrite as `docs/PROTOCOL.md` |
| `tests/test_gym_env.py` | env, fixture, reward, reset/termination |
| `tests/test_gym_input.py` | pad + uinput encoding |
| `tests/test_control_block_v2.py` | reset protocol |
| `tests/test_pads_block.py` | synthetic pads |
| `tests/test_match_config.py` | match parsing |
| `tests/test_live_view.py` | HUD parsing |
| `tests/test_extra.py` | extra block format/decoder |

### Drop

| Path | Reason |
|---|---|
| `bc/gym_bc.py`, `bc/gym_eval.py` | BC / eval |
| `rl/ppo.py` | PPO |
| `record/` | dataset collection is an add-on |
| `findings/` | RL experiment notes |
| `scripts/live_rl.sh`, `live_eval.sh` | training-specific |
| `tests/test_gym_bc.py`, `test_ppo.py` | RL/BC tests |
| `data/`, checkpoints, logs | generated artifacts |
| torch dependency | not needed by the env |

Open: keep recording as an optional `examples/record.py`? Recommendation:
exclude from the first cut.

---

## 5. Full state contract

The primary observation is the full mapped state, not a 100-dim vector.

```python
state = {
    "header": {
        "seq", "game_frame", "fps", "fight_on", "match_state",
        "stage_id", "blast_left", "blast_right",
        "blast_top", "blast_bottom", "flags", "n_fighters",
    },
    "fighters": ndarray(2, 32),   # every v7 field
    "objects": [BattleObject, ...],  # projectiles/items/stage objects
    "extra": { ... },             # shield/damage/kinetic/motion/work/...
    "raw": ndarray(2, 32),
}
```

Per-fighter fields available in the core v7 block:

```text
entry_id, kind, stock, damage, x, y, facing,
action_state, action_frame, on_ground, is_actionable,
jumps_left, vx, vy, dist_to_blast, dx, dy, facing_rel,
is_cpu, is_on_rebirth, shield, shield_size, is_cancel,
hitstun, buttons, stick_x, stick_y, trigger,
cstick_x, cstick_y, raw_flags, pad
```

Extra groups from `extra_map.json`:

```text
g.*           match/rule/stage/RNG/camera/BattleObjectManager
f.info.*      stock, dead count, rebirth, category, CPU flag, ...
f.shield.*    shield parts/nodes/center/likely proxy
f.damage.*    damage/power/reaction/lock/paralyze/critical
f.stop.*      hit-stop state and real hitlag frame
f.ground.*    offsets, touch/attach/cliff flags, shape, floor
f.kinetic.*   velocities and kinetic entries
f.motion.*    frame, kind, loop/end/blend/flags, rate
f.work.*      transition terms, flags, int/float arrays
bom.obj.*     battle objects (projectiles/items/stage)
```

Field reliability and units must be documented. Stock is unreliable under the
saved 0-stock debug rule; deaths are detected from `is_on_rebirth` 0 -> 1.

Optional helpers live in `ssbu_gym/features/`:

```python
fighter(state, slot)
distance(a, b)
below_stage(state, slot)
blast_zones(state)
nearest_projectile(state, slot)
```

They are conveniences, not requirements.

---

## 6. Projectiles and other objects

The extra block already enumerates the five `BattleObjectManager` pools in
`extra_state.read_battle_objects()`:

```text
bom.obj.pool
bom.obj.id
bom.obj.entry
bom.obj.category
bom.obj.status_3a
bom.obj.accessor
bom.obj.pos          # world x,y,z
bom.obj.status_kind
bom.obj.motion_kind
bom.obj.raw0x60
```

Cap: 64 live objects, up to 128 slots per pool; free/poison slots skipped.

### Planned `BattleObject`

```python
@dataclass(frozen=True)
class BattleObject:
    slot: int
    pool: int
    object_id: int
    category: int
    entry: int | None
    owner_slot: int | None
    x: float
    y: float
    z: float
    vx: float | None
    vy: float | None
    vz: float | None
    status_kind: int | None
    motion_kind: int | None
    active: bool
```

Expose:

```python
state.objects          # all active objects
state.projectiles      # non-fighter, non-stage objects
state.items            # if items are on
state.stage_objects
```

### Remaining work

1. Read projectile velocity from the object's kinetic module
   (`ACC_KINETIC`, same path as fighters).
2. Decode owner/entry where possible; otherwise `None`.
3. Build `object_map.json`: object id -> kind/character, with `verified` flag.
4. Pair core and extra frames by `seq`/`ts_ns`; reject stale extra frames.
5. Stable ordering (pool, then slot) and a documented truncation flag.
6. No raw pointers or raw memory in the public state; numeric fields only.

Object identity, hitboxes, and lifetime are only partially decoded. A policy
can still use object id/category/position/velocity/status without identity.

---

## 7. Model contract and submissions

```python
# submission/policy.py
class MyPolicy:
    def reset(self) -> None:
        ...

    def act(self, state) -> dict:
        return {
            "buttons": ...,   # 12 values in {0,1}
            "stick": ...,     # 2 values in [-1,1]
            "cstick": ...,    # 2 values in [-1,1]
            "trigger": ...,   # float in [0,1]
        }

def load() -> MyPolicy:
    return MyPolicy(...)
```

Submission format:

```text
submission.zip
  policy.py            # must define load() -> Policy
  weights.pt / *.npz
  requirements.txt     # optional, approved for the runner image
  metadata.json        # name, author, sdk_version, notes
```

Validation:

- import in an isolated process;
- `load()` returns an object with `reset` and `act`;
- actions clipped/validated;
- NaN/out-of-range rejected or neutralized per published rule;
- per-decision timeout (~33 ms at 30 Hz) and total episode timeout.

V1 is code submission. An ONNX/TorchScript track can be added later.

---

## 8. Arena harness

`ssbu_arena` commands:

```text
ssbu-arena validate <submission>
ssbu-arena run <submission>
ssbu-arena report <run-dir>
ssbu-arena doctor            # verify the pinned game/build/shm versions
```

Fixed spec:

```text
game build hash
game version / update / DLC
CPU level or opponent policy
character, stage
items off, hazards off
frame_skip=2 (30 decisions/s)
episode budget (e.g. 60 s = 1800 decisions)
number of episodes
reset policy
reader fps / extra publisher enabled
```

Scorecard:

```json
{
  "sdk": "ssbu-gym==0.1.0",
  "spec": "arena-v1",
  "episodes": 10,
  "damage_dealt": 61.2,
  "damage_taken": 44.7,
  "p1_deaths": 0.3,
  "p2_deaths": 0.8,
  "stock_adjusted": 29.5
}
```

### Winner caveat

The memory bridge exposes `match_state` (`MENU/IN_MATCH/RESULTS`) and
`is_on_rebirth`, but **no winner field**. Stock reads 0 under the current saved
0-stock debug rule. For v1, score a fixed-time episode by:

```text
stock_adjusted = damage_dealt - damage_taken
                 + 100 * stock_value * (p2_deaths - p1_deaths)
```

With `stock_value=5.0`, one death is 500 damage points. A real 3-stock
"last man standing" mode requires validating the stock signal and a results
reader first.

---

## 9. Sandboxing and fairness

```text
harness process: owns SSBUGymEnv, /dev/shm, input, reset, episode loop
policy process:  receives serialized state, returns an action
```

Policy process gets:

- no network;
- no `/dev/shm`;
- no `/proc/<pid>/mem`;
- read-only working directory;
- CPU/GPU and wall-clock limits;
- per-decision and per-episode timeouts.

For a small event, trust-based execution is acceptable; for a public event, use
the process/container boundary.

---

## 10. Build and distribution

### Do not ship game files

`ssbu-recomp` explicitly contains no game code/assets/keys/firmware. The build
outputs are game-derived:

```text
build-linux/binaries/13.0.4/main.elf        83 MB
build-linux/work/ssbu_game_eh_o1.so        554 MB
build-linux/                                12 GB total
```

Do not redistribute these. Contestants must own the game and dump it
themselves.

### Do not make contestants build the recomp

- needs the user's own dump and keys;
- ~80 minutes of compilation, 12 GB output;
- LLVM/toolchain/platform quirks;
- native Linux build still in progress upstream;
- build differences change behavior.

### Tournament model

The organizer runs the official build. Contestants submit policy code.

### Ship instead

- `ssbu-gym` SDK;
- `ssbu-arena` spec/validator/runner;
- submission template + baselines;
- recorded-state replay/mock harness for offline development;
- optionally a hosted dev runner;
- build manifest + `ssbu-arena doctor`.

### Local development options

1. Mock/replay env with recorded full states (fighters + projectiles + extra).
2. Hosted Linux dev runner with the game and SDK.
3. Optional local live install using the contestant's own dump.

If the recomp's deterministic mode works with the memory bridge, record
input + per-frame state hashes for reproducible verification.

### Build manifest

```json
{
  "game_version": "13.0.4",
  "update": "...",
  "dlc": ["..."],
  "runtime_commit": "...",
  "main_elf_sha256": "...",
  "game_so_sha256": "...",
  "sdk": "ssbu-gym==0.1.0",
  "arena_spec": "arena-v1",
  "match": {},
  "reader_fps": 60,
  "frame_skip": 2
}
```

`doctor` refuses to run on a mismatch.

---

## 11. Proposed tree

```text
ssbu-gym/
  README.md
  pyproject.toml
  requirements.txt
  LICENSE
  docs/
    PROTOCOL.md
    ENV_API.md
    TROUBLESHOOTING.md
  examples/
    random_agent.py
    snapshot_dump.py
    live_demo.sh
  src/ssbu_gym/
    __init__.py
    state.py
    env/
      gym_env.py
      gym_obs.py
      gym_action.py
      gym_reward.py
    memory/
      reader.py
      gamestate.py
      memapi.py
      elfsym.py
      schema.py
      probe.py
      memmap.json
    input/
      control_block.py
      gym_reset.py
      gym_input.py
      pads_block.py
    utils/
      locks.py
      match_config.py
    extra/
      extra_state.py
      extra_map.json
    features/
      __init__.py
    scripts/
      live_view.py
      wait_live.py
      verify_live_state.py
      focus_game.sh
  src/ssbu_arena/
    protocol.py
    loader.py
    runner.py
    scoring.py
    cli.py
  spec/
    arena-v1.json
    submission.schema.json
    report.schema.json
  templates/submission/
    policy.py
    metadata.json
  baselines/
    random.py
    neutral.py
  tests/
    test_gym_env.py
    test_gym_input.py
    test_control_block_v2.py
    test_pads_block.py
    test_match_config.py
    test_live_view.py
    test_extra.py
    test_arena_loader.py
    test_arena_scoring.py
    test_state_schema.py
```

---

## 12. Dependencies and packaging

```toml
[project]
name = "ssbu-gym"
requires-python = ">=3.10"
dependencies = ["gymnasium>=1.4", "numpy>=1.24"]

[project.optional-dependencies]
dev = ["pytest"]
```

Console scripts:

```text
ssbu-gym-view       = ssbu_gym.scripts.live_view:main
ssbu-gym-probe      = ssbu_gym.memory.probe:main
ssbu-gym-wait-live  = ssbu_gym.scripts.wait_live:main
ssbu-gym-verify     = ssbu_gym.scripts.verify_live_state:main
ssbu-arena          = ssbu_arena.cli:main
```

`import ssbu_gym` must not import torch.

---

## 13. Tests and acceptance

Port the game-free tests. Add:

- `test_state_schema.py`: every field present, units, missing values;
- `test_arena_loader.py`: valid/invalid submissions, timeouts, bad actions;
- `test_arena_scoring.py`: deaths weigh correctly, tie-breakers;
- `test_imports.py`: no torch, no `ssbu_rl`.

Acceptance gates:

1. `pytest -q` passes with only numpy + gymnasium + pytest.
2. `check_env` passes against `ShmFixture`.
3. Live smoke: game + reader + extra publisher + random agent for one episode.
4. `RawSnapshotReader` usable without the Gym env.
5. `live_view` starts and shows fighter/object fields.
6. No process left running after a run.

---

## 14. Migration checklist

1. Create orphan branch `gym-env` in `ssbu-rl`.
2. Restore only the keep-list from `main`.
3. Move `src/rl/...` -> `src/ssbu_gym/...`.
4. Rewrite imports `rl.` -> `ssbu_gym.`; remove `sys.path` hacks/fallbacks.
5. Rewrite `pyproject.toml`, `requirements.txt`, `.gitignore`.
6. Replace README; add `docs/`, `examples/`, `spec/`, `templates/`.
7. Port tests; add arena/state/import tests.
8. Implement full state + object list + frame pairing.
9. Run the suite and `check_env`.
10. Live smoke from a clean venv.
11. Commit one clean root commit; push `origin gym-env`.
12. Decide whether to split into `ssbu-gym` repo.
13. In `ssbu-rl`, add pinned `ssbu-gym` dependency, update imports, delete
    duplicated env modules, run train/eval smoke.

Do not rewrite `main`; the training work stays there.

---

## 15. `ssbu-rl` integration

Preferred dependency:

```toml
dependencies = [
    "ssbu-gym==0.1.0",
    ...
]
```

No PyPI? Use a pinned Git tag/commit:

```toml
"ssbu-gym @ git+https://github.com/danielyx-z/ssbu-gym.git@<tag-or-commit>"
```

Local development:

```text
pip install -e ../ssbu-gym
```

Do not fetch the env at runtime. Install it.

Generic helpers currently in `bc/gym_eval.py` should move to `ssbu_gym`
(`_extract_obs`, `format_action`, `step_env`, `reset_env`, `_split_reset`,
`_result_from_info`, `wait_for_pad`, `drive_menus`, `_fight_on`,
`_state_ready`). Then `ppo.py` and `gym_eval.py` import them from `ssbu_gym`.

Also update lazy imports in `gym_env.py`:

```text
rl.input.gym_input -> ssbu_gym.input.gym_input
rl.input.gym_reset -> ssbu_gym.input.gym_reset
```

Keep `input_adapter=` / `reset_fn=` injection points.

---

## 16. Open decisions

1. Repo/branch names: `gym-env` / `ssbu-gym` / package `ssbu_gym`.
2. Orphan branch vs existing history.
3. Destination: branch on `smash-attention` first, or new repo immediately.
4. Extra block required in the tournament state? (Recommended: yes.)
5. Absolute fighter slots vs ego-relative view for PvP.
6. Timed stock-adjusted score vs validated 3-stock wins.
7. PvP bracket vs fixed CPU opponent.
8. Sandbox level: process/container vs trust-based.
9. Include recording as an optional tool?
10. Include `live_view`/`extra` in the first cut? (Recommended: yes.)
11. License: MIT for the SDK, separate from the GPL-3.0 recomp.
12. Object identity map: how many characters/articles to decode first.

---

## 17. Relevant existing files

```text
ssbu-rl/src/rl/env/gym_env.py
ssbu-rl/src/rl/env/gym_obs.py
ssbu-rl/src/rl/env/gym_action.py
ssbu-rl/src/rl/env/gym_reward.py
ssbu-rl/src/rl/memory/reader.py
ssbu-rl/src/rl/memory/schema.py
ssbu-rl/src/rl/memory/gamestate.py
ssbu-rl/src/rl/memory/memapi.py
ssbu-rl/src/rl/memory/elfsym.py
ssbu-rl/src/rl/memory/memmap.json
ssbu-rl/src/rl/input/control_block.py
ssbu-rl/src/rl/input/gym_reset.py
ssbu-rl/src/rl/input/gym_input.py
ssbu-rl/src/rl/input/pads_block.py
ssbu-rl/src/rl/utils/locks.py
ssbu-rl/src/rl/utils/match_config.py
ssbu-rl/src/rl/extra/extra_state.py
ssbu-rl/src/rl/extra/extra_map.json
ssbu-rl/src/rl/contracts/CONTRACTS.md
ssbu-rl/src/rl/findings/FINDINGS_EXTRA.md
ssbu-rl/src/rl/scripts/live_view.py
ssbu-rl/src/rl/scripts/wait_live.py
ssbu-rl/src/rl/scripts/verify_live_state.py
ssbu-rl/src/rl/tests/test_gym_env.py
ssbu-rl/src/rl/tests/test_gym_input.py
ssbu-rl/src/rl/tests/test_control_block_v2.py
ssbu-rl/src/rl/tests/test_pads_block.py
ssbu-rl/src/rl/tests/test_match_config.py
ssbu-rl/src/rl/tests/test_live_view.py
ssbu-rl/src/rl/tests/test_extra.py
```

External runtime:

```text
ssbu-recomp (OpenSmash-Ultimate)
  README states: no game code/assets/keys/firmware in the repo
  build-linux/ is ~12 GB and game-derived
  play.sh / scripts/run.py start the game
  SSBU_RL=1 enables the state/control blocks
  SSBU_RL_MODE=1 selects the in-fight rematch reset
```

---

## 18. When resuming

Start here:

1. Re-read this document.
2. Confirm the open decisions in section 16.
3. Create the `gym-env` branch/repo from the keep-list.
4. Implement the full state (`state.py`) and object list.
5. Build `ssbu_arena` protocol/runner/scoring.
6. Port tests and run the game-free acceptance suite.
7. Live smoke, then publish the submission template.

Nothing in this plan has been implemented yet.
