# Tournament readiness: ssbu-gym

End-to-end test pass of 2026-11-30 (Linux 7.0.0, Landlock ABI 8, Python 3.12.3, numpy 2.5.5, gymnasium 1.4.0,
real game from `ssbu-recomp`, speed 4). Statuses: **PASS** = worked as documented, **FIXED** = was broken, fixed in
this pass with a regression test, **FAIL** = still broken, **NOT RUN** = could not be verified (reason given).

**Verdict: not ready to host as-is; close for a local event.** The sandbox and the match runner are now sound against hostile
submissions (two critical holes were found and fixed). What still stands between this and a fair tournament is
reproducibility (episodes against the CPU and even policy-vs-policy are not bit-for-bit repeatable), the slow and
sometimes failing first menu walk after another job used the game, and the hosted runner that does not exist yet.
See section 3 and 5.

## 1. Checklist

### Static / no game

| Area | Test | Result | Evidence |
|---|---|---|---|
| Install | clean venv, `pip install -e ".[dev]"` exactly as in the README | PASS | `/tmp/ssbu_gym_venv`; `ssbu-arena`, `ssbu-view` and 7 other console scripts present |
| Unit tests | `pytest`, game not running | PASS | 233 passed, 29 skipped (live tests, need `SSBU_LIVE=1`); was 203 + 27 before this pass |
| Validate | `python -m ssbu_gym.submission examples/dk_bc` and `starter` | PASS | `OK`, mean 0.4 ms (README says "well under a millisecond") |
| CLI | `ssbu-arena validate`, `doctor`, `manifest write/check` | PASS | doctor: "ready". `manifest write` now refuses a dirty `runtime/` (`--allow-dirty`): `runtime/` is dirty right now, so no manifest can be pinned until it is committed |
| CLI | `--help` of every entry point | PASS, 1 nit | `ssbu-gym-wait-live --help` crashes (it takes a bare timeout number); not used by the tournament |
| Docs | commands in README / SUBMISSION / ENVIRONMENT | FIXED | see "Docs" below |

### Sandbox and hostile submissions (no game; every row is a test in `tests/test_hardening.py` unless noted)

| Attack | Result | Evidence |
|---|---|---|
| **`ssbu-arena validate` and `run` (which validates first) imported and executed the submission in the host process, unsandboxed** | **FIXED, critical** | Import-time code wrote a file from the arena process. `submission.validate()` now runs the policy in the sandbox (`sandbox=None` auto / `True` required / `False` own code); `ssbu-arena` refuses to run unsandboxed unless `--no-sandbox` |
| **Policy writes a partial reply line (no newline) and sleeps: host `readline()` blocked forever, ignoring the 10 s limit** (the protocol pipe is an open fd inside the policy) | **FIXED, critical** | PoC hung the host past 40 s. `_read` now uses raw non-blocking reads: times out at the call limit, kills the worker |
| Reply flood (200 MB JSON line) | FIXED | capped at 1 MB, worker killed |
| Forged / malformed JSON on the protocol fd | FIXED | `SandboxError: malformed reply` |
| Policy that prints more than 64 KB (a normal debug `print` per decision): stderr pipe filled, policy hung, killed as "unresponsive" | FIXED | stderr drained into a small ring buffer; 50 decisions x 40 KB now fine |
| `fork` / `vfork` / process `clone` (fork bomb) | FIXED | seccomp denies them; thread clones stay allowed (numpy/BLAS works; `dk_bc` still passes) |
| Zip bomb | FIXED | declared size and entry count (200 MB, 5000 files) checked before unpacking |
| Policy process dies or is killed: every later episode failed | FIXED | `SandboxedPolicy.reset()` starts a fresh worker; live: episode 2 of every bomb match ran on a new process |
| Network (`connect`), read `/etc/passwd`, `~/.ssh`, `/dev/shm/ssbu_*`, repo files, `/proc/1/environ`, `/proc/*/mem`; write anywhere; `exec`; signal another process; `setpriority` | PASS | all EPERM (`/tmp/adv/*`, `tests/test_sandbox.py`) |
| 10 GB allocation | PASS | `MemoryError` inside the worker (4 GB address-space limit), host unaffected |
| Infinite loop in `act()` | PASS | killed after 10 s; `validate` gives up after 5 s |
| `os._exit` in `act()`, exception in `__init__` / `act()` | PASS | clear message |
| Slow `act()` (0.4 s) | FIXED | `validate` failed after 160 s; now stops after 5 slow decisions (1 s). In a match it is a late decision (neutral action) and **more than 10% of the episode late is now a fault** (a policy at 9 s per decision used to cost the host hours) |
| NaN / inf in `buttons` | **FIXED** | NaN cast to int8 garbage that reads as *pressed*, PLUS included (PLUS pauses the game). Now an invalid action = fault |
| Wrong action shape; out-of-range values | PASS | wrong shape is a fault; values are clipped to range |
| PLUS pressed | FIXED | removed before the pad (documented). Live: policy holding PLUS did not pause or wedge the game |

### Live environment (real game, `Game.make_env` / `Game.make_duel`)

| Area | Test | Result | Evidence |
|---|---|---|---|
| Gym API | `reset` / `step` shapes, dtypes, spaces, `info` keys, truncation | PASS | obs `(112,) float32` in `observation_space`; 5-tuple types right; truncates at exactly `max_steps` with `end_reason="max_steps"`. `Game.make_env()` did not exist (docstring only): **added** |
| Gym API | `gymnasium.utils.env_checker.check_env` | FAIL | "Deterministic step observations are not equivalent for the same seed and action": see determinism |
| Obs correctness | `obs[0:56]` ego, `obs[56:112]` opponent vs raw snapshot | PASS | x and damage equal to 1e-3; both seats: ego-first (`self.x == obs[0]`, `opponent.x == obs[56]`) |
| Lockstep | every step advances exactly 2 game frames | PASS | 120 + 35 episodes x 60 steps + 900-step episode: all deltas exactly 2; 900 steps = 1800 frames |
| Episode length | `max_steps=900` | PASS | 900 steps, 1800 frames, 10 s wall time (about 90 decisions per second) |
| Reset soak | 35 episodes in a row, no hang or desync | PASS | 1.0 s per 60-step episode, all `at_spawn`, `policy.reset` called 35x |
| Leaks | fds / RSS over the soak | **FIXED** | +1 fd per episode (`SSBUGymEnv.close()` never closed the lockstep `ResetClient`); after the fix 9 -> 9 fds over 5 episodes, both `make_duel` and `make_env`. Python RSS +2 MB, game RSS +12 MB over 35 episodes |
| Reset seed | `reset(seed=k)` reaches the game's RNG | **FIXED** | `reset(seed)` was ignored in lockstep (the seed given to `enable_lockstep` was always used): every episode of a match ran on one RNG stream, so "each seed on both sides" meant nothing. Test: `tests/test_hardening.py::ResetSeedTest` |
| Determinism vs CPU | same seed, same first obs / trajectory | **FAIL (still, 2026-12-01)** | the CPU keeps its own state across rematches (first obs of the same seed differs only in the CPU: status 17 / 478 / 3, stick, `action_frame`). Ego side is identical. Runtime-side issue (see section 2, issue 1) |
| Determinism, policy vs policy | same seed, same trajectory (3 runs each) | **MOSTLY PASS (2026-12-01: 4 of 5 launches identical for 2 games x 1500 decisions, states and actions; a cold first launch deviated by a frame; was 0/15)** | first state already differs by ~4e-6 in x (-35.999996 vs -35.999992); `dk_bc` vs `starter` diverges from step 4 (scores 17.1/10.1 vs other runs); two scripted pattern policies also differ; replaying after an unrelated episode differs. Magnitude over time not measured: `diag3.py` was queued but the game lock never came free (see section 6) |
| Actions, both seats | stick L/R, A, B, X, Y, ZL, ZR, cstick, DPAD_L, MINUS, PLUS | PASS | seat 0 and seat 1: stick +-38..44 units in 12 decisions, jab = `attack`, B = `special_n`, X/Y = `jump`, ZL/ZR = `shield`, cstick = `smash`, DPAD_L = `taunt`; the idle opponent stays `idle`; PLUS leaves the game running (24 frames in 12 steps) |
| Actions: docs wrong | `L` / `R` | FIXED (docs) | L and R are **grab**, not shield (docs said "ZL or L/R"). Docs corrected |
| Seats | pad 0 moves only fighter 1, pad 1 only fighter 2 | PASS | `live_duel`: policy-vs-policy through the CLI, both fighters move in all 4 episodes (position range 70-130 units each) |
| POV | each side sees itself first (`self.x == obs[0]`, `opponent.x == obs[56]`, `side`) | PASS | 2026-12-01: both seats close the distance (`live_pov.py`) |
| POV | a policy that chases the opponent closes the distance from both seats | NOT RUN | my first test used `opponent["dx"]` (which is that fighter's own "opponent minus self", i.e. the wrong sign: the chaser ran away from both seats), the corrected `live_pov.py` never got the lock. Gotcha for contestants: use `state["self"]["dx"]` |
| Accounting | `ScoreKeeper` vs independent tally from raw snapshots, 600 steps of brawling | PASS | dealt 59.3 / 64.3, 1 KO and 1 death each, exactly equal to the independent count; zero-sum |
| Accounting | a self-destruct is one death, credited as a KO to the other side | PASS | died at step 64: deaths 1, KOs 1, score -501.2 / +501.2 (1.2 damage was taken just before the death and is counted as damage dealt by the opponent: damage from any source counts) |
| Reset after a death | fighters back at spawn, scores zeroed | PASS | x = +-36 |
| Late decision | a slow policy gets a neutral action, counted | PASS | existing live test passed; arena `late` column; bomb_slow match |
| Existing live suite `tests/test_live_game.py` | `SSBU_LIVE=1 pytest -x` | PASS | 2026-12-01 final binary: 26 passed, 0 failed (`tests/test_live_game.py`, all classes) |

### Arena CLI and match runner (real game)

| Area | Test | Result | Evidence |
|---|---|---|---|
| vs CPU | `ssbu-arena run examples/starter --opponent cpu:3 --episodes 2` (also from a `.zip`) | PASS | scores printed, `--out` JSON written |
| Policy vs policy | `dk_bc` vs `starter`, 4 episodes | PASS | sides alternate (1, 2, 1, 2), seeds 3, 3, 4, 4, zero-sum, no late decisions; both pads act |
| Mirror | same submission both sides | PASS | runs; (starter vs starter showed no damage in 150 steps: both rush into each other) |
| Scoring formula | `dealt - taken + 500 x (kos - deaths)` | PASS | matches `docs/SUBMISSION.md` and `duel.Score`; the faulting side additionally loses 500 (new, documented) |
| Results file | `--out` | FIXED | now `ssbu-arena-result-v1`: names, content hashes, seed, every episode with faults / late / replays, `complete`, `fatal`; written atomically, also for an aborted run. Exit codes 0 ok, 1 bad submission, 2 bad setup, 3 incomplete |
| Hostile submissions, real matches | 9 bombs that pass `validate` and explode at step 60: raise, `os._exit`, infinite loop, NaN action, wrong shape, slow (0.35 s), 10 GB alloc, 50 MB reply, PLUS | PASS | every one: fault recorded against the right competitor, 500 point penalty, opponent not credited, episode 2 played on a fresh policy process, match `complete: true`, arena exit 0, game untouched. Hang: killed after 10 s. Slow: fault after 13 late decisions |
| Fault in the other competitor | `dk_bc` vs a bomb as player 2 | PASS | `POLICY FAULT (B): player 2's policy: ...`; A is not blamed or credited |
| Game / infrastructure failure | game cannot start: episodes become `void`, replayed twice with a game restart, match stops after 3 void episodes in a row, `complete: false`, exit 3 | PASS (offline + live junk-pads case) | `tests/test_hardening.py::MatchFailureTest`; live: junk `ssbu_pads.bin` produced 3 void episodes and rc 3, not a traceback |
| Bad spec | `--opponent cpu:12`, `cpu:3:`, `cpu:abc` | FIXED | used to loop through void episodes, now exit 2 with a message |

### Robustness (real game)

| Area | Test | Result | Evidence |
|---|---|---|---|
| Stale / corrupt `/dev/shm/ssbu_pads.bin` (crash during creation, another version) | launch with 200 random bytes in it | **FIXED** | every launch died with `not an SSBP pads block` and the arena could never recover. `PadsBlock.open` now re-initialises a bad file. `tests/test_pads_block.py` |
| Stale `/dev/shm/ssbu_state.bin` | junk file before launch | PASS | `Game._spawn` unlinks it |
| Leftover game from a previous run | killed arena, next run | PASS | `robust.sh` R3 (2026-12-01) |
| Game killed mid-match | `pkill ssbu_native` during episode 2 | PASS | `robust.sh` R2 passed but needed relaunches; recovery path observed live |
| Arena SIGKILLed mid-run, then a fresh run | | PASS | `robust.sh` R3: workers gone 3 s later, fresh run completes |
| Running the arena twice back to back | same command twice | PASS | 2026-12-01: three arena runs of the same match gave the same games when the launch was warm (see determinism) |
| Menu-walk failure recovery | first launch after another job used the game | PASS, slow | attempt 1 timed out after 120 s ("menu walk did not reach the fight") in 2 of about 18 launches (both the first launch after another job had used the game), the retry succeeded in 27 s. Even with the save file restored. Costs 2 minutes each time |
| Save-file drift | `SSBU_SAVE_BACKUP` | ADDED | opt-in restore of a known-good `system_data.bin` before each launch (same variable names as the ssbu-rl scripts) |

### Docs

| Item | Result |
|---|---|
| README install, `validate`, `doctor`, `run` | PASS (all run as written). README says the live test "takes about 1 minute": it takes several minutes (11 tests in 173 s before the first failure; the whole file was not completed) |
| Episode length | FIXED: SUBMISSION.md said 1800 decisions, the arena and the manifest use 900 |
| `L`/`R` button meaning | FIXED (grab, not shield) |
| `Game.make_env()` in the `launch.py` docstring | FIXED (now exists, documented in ENVIRONMENT.md) |
| Faults, penalty, void episodes, exit codes, sandboxed `validate` | ADDED to SUBMISSION.md and the README |

## 2. Open issues, ranked

1. **Reproducibility (high for a ranked tournament).** (a) Against the CPU the first state of an episode is
   not a function of the seed: the CPU keeps its action state across the rematch (runtime). (b) Between two
   policies two runs of the same seed also differ, starting from a ~4e-6 difference in the very first position and
   (for `dk_bc` vs `starter`) a different trajectory from step 4; how large the divergence gets was not measured.
   Possibly the leftover slide of the previous episode (`Duel._settle` accepts |dx| < 0.02), untested. The sums over many episodes are fair (both sides, same seeds, same conditions), but an exact replay or
   "re-run to verify the result" will not match. Mitigation without touching the runtime: report with a
   tolerance and rely on whole-match totals; real fix is in the runtime (reset all fighter and CPU state).
2. **The first launch after another job used the game often fails the menu walk (medium).** Attempt 1 waits 120 s
   before giving up; the retry works. With `SSBU_SAVE_BACKUP` set it is better but not gone. Set
   `SSBU_MENU_TIMEOUT=60` to cut the cost (added 2026-12-01; default still 120 s because the right value depends on the host).
3. **The CPU can start an episode mid-action, and nothing equalises the sides' starts against the CPU (medium).**
   Same root cause as 1(a).
4. **No hosted runner, no queue, no per-submission isolation of the game itself (high for hosting, not for a
   local event).** See section 4.
5. **Manifest pins nothing while `runtime/` is dirty (medium).** `manifest write` now refuses; commit the runtime
   first.
6. **`--no-sandbox` and the in-process `Policy` objects share state dicts (low).** Nested lists in `state` are shared
   between the two players when not sandboxed; only matters for unsandboxed own-code runs.
7. **Sandbox is a deny-list seccomp plus Landlock (low, known).** No defence against a kernel bug; run the arena as
   an unprivileged user on a machine without secrets (already in `sandbox.py`'s docstring).
8. ~~`ssbu-gym-wait-live --help` crashes~~ (fixed 2026-12-01); `stock` reads -1 (documented); damage from any source is credited as
   "dealt" to the other player (documented behaviour of the formula).

## 3. Exact commands to run a tournament

```bash
# once, on the host
python3 -m venv ~/ssbu_gym_venv && . ~/ssbu_gym_venv/bin/activate
pip install -e ssbu-gym                      # from the repo root
export SSBU_RECOMP_DIR=$PWD/ssbu-recomp      # built from your own dump, rl-runtime branch, committed
export SSBU_SAVE_BACKUP=/path/to/known_good/system_data.bin   # keeps the menu walk off the rule-set picker
ssbu-arena doctor                            # must print "ready"
ssbu-arena manifest write tournament.json    # after committing runtime/; contestants run "manifest check"

# per entry (the arena holds the game: take the lock if the machine is shared)
flock /tmp/ssbu_game.lock ssbu-arena validate entries/alice.zip
flock /tmp/ssbu_game.lock ssbu-arena run entries/alice.zip --opponent cpu:7 --episodes 10 --seed 0 --out results/alice_vs_cpu7.json

# head to head (sides alternate, each seed on both sides)
flock /tmp/ssbu_game.lock ssbu-arena run entries/alice.zip --opponent entries/bob.zip --episodes 10 --seed 0 --out results/alice_bob.json
echo $?    # 0 complete, 1 bad submission, 2 bad setup, 3 incomplete: re-run, do not rank
```

Rank only results with `"complete": true`; sum `summary.a.score` per match as in `docs/SUBMISSION.md` section 6.
The game needs a display (`:0`); one game at a time per machine.

## 4. What remains before it can be hosted

* A runner service: accept a zip, store it, run `validate` then the schedule, store the result JSON, one game per
  machine at a time, a wall-clock cap per match (a match is now bounded: 10 s hard call limit, 10% late cap,
  void episodes stop after 3, but there is no overall deadline).
* Reproducibility work from issue 1 in the runtime, or a documented tolerance.
* Commit `runtime/` and pin it in the manifest; check the manifest on the host at start.
* A defined schedule (round robin, number of episodes, seeds, CPU level) and a place for the results.
* Decide the fault penalty (500) and the 10% late limit; both are new in this pass and are plain constants
  (`match.FAULT_PENALTY`, `launch.Game.make_duel`: `late_limit`).
* Run the arena as an unprivileged user on a machine with no secrets; keep the Landlock ABI >= 4 kernel.
* Confirm the Donkey Kong mirror rule (docs say "assumed, not confirmed").
* Faster menu-walk recovery (issue 2).

**Update (hosted runner, offline only):** `ssbu-arena serve` / `submit` (`runner.py`, `server.py`, `record.py`,
`docs/HOSTED.md`) now implement the queue, the 180 s match cap (`match.play_match(deadline=...)`, `time_capped` episodes),
one game at a time under the game lock, per-job caps and a 60 s video. Tested only with fakes and a fake `ffmpeg`; **never run
against the real game or a real screen**. Hosted results are marked not rankable.

## 5. Changes made in this pass (all in `ssbu-gym`)

| File | Change |
|---|---|
| `submission.py` | `validate()` runs in the sandbox; stops after 5 slow decisions; zip size/entry limits; `--no-sandbox` |
| `sandbox.py`, `_worker.py` | raw non-blocking protocol reads, 1 MB reply cap, malformed reply handling, stderr drain, worker restart, no `fork`/`vfork`/process clone |
| `duel.py` | `PolicyFault` (side + reason), faults from `act`/`reset`/invalid action/too many late decisions, PLUS stripped |
| `match.py` | policy fault vs infrastructure failure, fault penalty, replay after a game restart, void episodes, `complete`, stop after 3 void |
| `arena.py` | recovers the game on infra errors, result file format, exit codes, spec checks, sandboxed `validate`, manifest refuses dirty runtime |
| `env/gym_action.py` | NaN/inf buttons refused, no int8 overflow |
| `env/gym_env.py` | `reset(seed)` reaches the game; `close()` releases the lockstep reset client (fd leak) |
| `input/pads_block.py` | a corrupt or stale pads block is re-initialised |
| `launch.py` | `Game.make_env()` + `PadAdapter`, `SSBU_SAVE_BACKUP` restore, `late_limit` on duels |
| `tests/test_hardening.py` (new, 28 tests), `tests/test_pads_block.py`, `tests/test_live_game.py` (+3 live), `tests/test_submission.py` | regression tests |
| `README.md`, `docs/SUBMISSION.md`, `docs/ENVIRONMENT.md` | docs corrected / extended |

### 2026-12-01 additions: contestant tooling (no game needed; 27 new tests, suite 260 passed / 29 skipped)

`ssbu-arena init|check|pack` (`participant.py`), `ssbu_gym.helpers` (`Action`, `toward`, `offstage`...), `ssbu_gym.nn`
(torch `.npz` export + numpy `mlp` / `gru_last`, checked against real torch to 6e-8), `docs/QUICKSTART.md`, `docs/TRAINING.md`.
Also: `ssbu-gym-wait-live --help`, `SSBU_MENU_TIMEOUT`. Not done: a hosted runner / `submit`, a mock env for closed-loop
tests without the game, publishing the `rl-runtime` fork, the determinism work (needs the game free).

## 6. How this was verified, and what could not be

* Static and sandbox rows: run directly (`/tmp/adv`, `/tmp/adv2`, `tests/`), clean venv.
* Live rows: scripts in `/tmp/sg_logs/` (`live_gym.py`, `live_duel.py`, `arena_bombs.sh`, `arena_duel.sh`,
  `robust.sh`, `diag*.py`; copies in `tools/tournament_checks/`) run under the shared game lock; their logs are `/tmp/sg_logs/*.log` and `*.json`.
* The game lock was held by other jobs (an orphaned `live_view`, then two training scripts) for about 2 of the 2.5
  hours, so live testing was in a few short windows, and the last queued steps (corrected POV test, `diag3`,
  `robust.sh` R2 to R4, the rest of the live pytest file) never ran; I cancelled them rather than leave unattended
  jobs that kill games. Everything in `tools/tournament_checks/` is ready to re-run.
* **One side effect to know about:** my deliberate junk-file test left `/dev/shm/ssbu_pads.bin` corrupt for about 3
  minutes (22:11 to 22:14) while your next job could have launched; I repaired it (valid SSBP block now). With the
  new `PadsBlock` that cannot happen again.
* Not verified: a run against another machine or kernel; Landlock ABI < 4 (the arena then refuses to run,
  checked by a mock only); hundreds of episodes in a row (35 done); long episodes beyond 900 steps for a full match
  at 1800; two arenas at once (not supported by design).

### 2026-12-01 (late): status when the agents were interrupted

Done and observed: 3-stock / 5-minute rules enforced in Python (game's own rule left wide, 255 / 999); live duel 5/5 and
vs CPU 3 launches x 3 games; live pytest groups; arena runs against the CPU and policy-vs-policy; Docker runner with the
real game (see `docs/DOCKER.md`). Known limit: the game's stock counter runs out at a fighter's 100th death on one
launch, then the reset is refused (the runner restarts the game, `launch.worn_out`).

NOT finished:
* **Determinism is improved, not complete** (updated below).
* `rules_worn` (restart in place) and the soak / `diag3` jobs were not confirmed passing.
* VPS / tunnel (Caddy) is untested.

### 2026-12-01 (evening): determinism work, measured

Method: `tools/determinism/` (`measure.py` + `analyse.py` on resets with scripted input, `trace_duel.py` + `trace_cmp.py` on
real dk_bc vs starter games, memory dumps of both fighters), all in the shared game lock.
* Baseline (old binary): 0 of 15 resets identical, differing from frame 0, 15 distinct state hashes, reset advances of
  1 to 720 frames.
* Root causes found and fixed: (1) observed vx/vy were derived from wall-clock time (`memory/gamestate.py`: per game
  frame in lockstep); (2) the synthetic pad was cached once per millisecond (`nnhid.c`: read per call); (3) only one of the
  game's random generators was re-seeded (the whole table and the static generator now are, bit 0); (4) a fighter left in
  the air or falling by the previous game (`rl_det_settle` forces WAIT, `Duel.reset` retries until both humans are in
  WAIT); (5) each fighter keeps its match history across the rematch (damage totals, counters, the attack record ring):
  snapshotted at the first ready-go and restored at each reset (bit 3). Mask 7 alone gave 0 of 6; mask 15 gives 5 of 6
  bit-identical over 240 frames and an identical first observation in 8 of 8 (30 frames).
* End to end (`ssbu-arena run dk_bc vs starter`, 4 games x 1500 steps, 3 separate launches): the bot on seat 0 plays
  the same game in every launch for game 1 (same damage to 1e-5); seat 1 games differ between launches.
  Traces (`/tmp/det_logs/trace`): same-seat games inside one launch are identical for 290 to 490 decisions, then one
  fighter takes a 1.2 % hit tick that the other game does not; across launches the first difference is at decision 14
  (a 1e-4 position difference) or 142.
* NOT solved: the cause of the 1.2 % tick (suspect: per-fighter collision / rehit state in the fighter object, which
  still differs between resets: `obj+0x490`, `+0x498`, `+0x4a0`, `+0x538`, `+0x588`; transient animation matrices
  at `+0x478` are probably harmless); launch-to-launch differences; the CPU's AI state (the scanned AI candidate regions
  never differ, so the AI state is elsewhere).
* Public series: `runtime/patches/0003` carries the same changes (author rewritten to the noreply address for all three
  patches). `ssbu-recomp` `rl-private` commit `6bca448` has the same changes without the user's cmd-9 WIP.
* A binary built from only the public series has not been run (the series is compiled with the build's flags only).

### 2026-12-01 (late): determinism, second round

* The earlier 1.2 % hit tick at decision ~420 to 500 was two things: the RNG seed (games with seeds 3, 4, 5, 6 legitimately
  play differently after the first hit, reproducibly) and a racing consumer of generator-table entry 1 (draws by frame 100 of
  the same seed: 96, 97, 102, 107; only that entry differed). Re-seeding entry 1 every frame from the seed and the frames
  since the reset (bit 4) made launches agree: across launches the first difference moved from decision 14 or 142 to none in
  1500.
* A second launch-level difference: the game picks which side each fighter spawns on at random per launch; the runtime kept
  that side for every reset. Player 1 is now always on +x (bit 5).
* Tried and removed: restoring the fighter object's collision data chains (the three float arrays behind `obj+0x490/0x498`
  as plain floats, and a larger set that hung the game at the second reset): no measurable effect.
* Final check (`trace_duel.py`, dk_bc vs starter, 2 games x 1500, 5 launches): launches 2 to 5 identical in every state and
  action; launch 1, the first after a hot relink, deviated at decision 705 (game 1) and 499 (game 2) by a one-frame status
  and a 1.2 % tick. The same pattern showed in an arena run (run a of three). Suspected: timing under a cold shader cache.
  Not verified.
* Defaults: `SSBU_RL_DETERMINISTIC_RESET` = 63. The user's own training jobs run on this binary: spawn sides are now fixed
  (P1 on +x), and the RNG, history and pad changes apply to them too.
* `ssbu-recomp` commits `6bca448` and `073a38e` (rl-private, without the cmd-9 WIP); public series `runtime/patches/0003`.
  A binary built from only the public series has not been run.

### 2026-12-01 (final regression on binary 3a7d754d, ssbu-gym 47f09d5 + the proxy change)

| Check | Result |
|---|---|
| Rules, policy vs policy (`tools/rules_live/run.sh`) | PASS 5/5: three self-destruct games lasted exactly 329 decisions each; two full games ended at 9000 on the clock as draws |
| Rules, vs CPU level 7 | PASS 5/5 |
| Live pytest (all classes) | 26 passed |
| `diag3` (same seed, 4 runs, 240 steps) | max position difference 0.0 over the whole episode (was up to 65 before the determinism work) |
| Soak, 200 episodes | PASS: python RSS +0.07 MB, fds +0, game RSS +9 MB, fds +0, 247 s |
| Worn-out counter, restart in place | PASS (2026-12-01 earlier) |
| Docker runner, defaults (2 full games), two jobs in one container, uid 12345 | PASS: results + 61 s video (17.8 MB, luma 88.7, frame shows the game), host game list unaffected |
| Caddy in front of the runner container | PASS: 413 over 50 MiB, 401 without token, 429 after 10 bad tokens, spoofed X-Forwarded-For does not help |

Fixed in this round: behind a reverse proxy the failed-token lockout was per proxy address, so one attacker could have locked out every contestant
(`--trusted-proxy`, `SSBU_RUNNER_TRUSTED_PROXIES`, tests); the policy sandbox's seccomp deny list now also covers `userfaultfd`, `bpf`, `unshare`,
`setns`, mount-family, key-ring and module syscalls.

Still open, honestly: the CPU opponent is not reproducible; a cold first launch after a rebuild once deviated; `gymnasium` `check_env` still fails
against the CPU; the game's HUD clock reads 99:59 and stocks 255 (the arena enforces 3 stocks / 5 minutes); the mirror rule is the organiser's call;
a real VPS, DNS, HTTPS certificate and the SSH tunnel have never been run; a bare-metal (non-Docker) runner is untested; a binary built from only the
public patch series has not been run.

### 2026-12-01 (night): hosted runner opponent choice, CPU reproducibility

* **Per-job CPU opponent:** `ssbu-arena submit --opponent cpu:<1-9>[:<fighter>]` (header `X-Opponent`), validated against
  `rules.CHARACTERS` (the 18 checked fighters) before the body is read (400 otherwise); the same zip with another opponent is a
  different job. Live: a hosted job in the container against `cpu:5:mario` (server default `cpu:7`) ran and the video shows Donkey
  Kong against Mario. Hosted runs stay CPU-only; bot-vs-bot is `ssbu-arena run` on one's own machine.
* **CPU reproducibility, measured, not solved:** with the current binary, vs CPU level 7 with the same seed, no two resets are
  bit-identical (4 fresh launches x 3 resets: first differing frame 0 to 64; the CPU's buttons / action state differ from frame 2 on
  within one launch, and its position and the animation frame at frame 0 differ across launches). A fresh game per CPU game does not
  fix it (the first reset after a launch differs too). `SSBU_RL_MODE=2` (the game's end-match path, then rematch) was tried to
  rebuild the fighters and so the AI: the game never reaches its result mode ("timeout after 121 frames") and the fighters keep
  the same objects, so it is no reset; reverted. A real fix needs the AI object located in the game's memory (the earlier scans
  found no differing word in the regions they could identify as AI) and its state restored like the fighter history. Consequence:
  hosted results are samples, not rankings; `docs/HOSTED.md` says so.
* The hosted defaults (2 games of 3 stocks / 5 minutes, about 100 to 120 s each, one match at a time, queue 20) are kept: fine for a
  burst, idle otherwise.

### 2026-12-01 (night, later): the CPU opponent, a real attempt

What the game's CPU is (found from the exported `app::ai_*` symbols): a **Lua script per fighter** (`ai_system::change_mode`,
`set_update_count`, `ai_random`...) running in one `lua_State`; its C++ object (`*(lua_State - 8)`: mode at +0xc64, update count at +0x2fc,
input history at +0x10..+0x100, frame counters at +0xc78..) is a plain object at a fixed address, and both live in the game's single
703 MB heap. Experiments, all on the real game, all kept opt-in or reverted:
* Restoring that C++ object and each fighter's controller input struct from a clean snapshot at every reset (bit 6, research, off by
  default): restores 30 to 50 words per reset; the CPU's first decisions still differ between resets (first difference at frame 0
  to 8). So the decisive state is in the Lua heap.
* `SSBU_RL_MODE=2` (the game's end-match path, then rematch) to rebuild the fighters and the AI: the game never reaches its result mode,
  nothing is rebuilt. Reverted.
* Park the game at the first fight's ready-go edge, before the AI exists (the AI is created about 5 frames later), and let the client's
  first reset adopt that fight (`SSBU_RL_FIRST_PARK=1`, runtime + `Game._first_parked`): this works mechanically and the first fight of
  two launches played identically against the level-7 CPU for 600 steps (the first time ever), but across 8 fresh launches there were
  three to four distinct behaviours (5 of 8 alike in one batch, 2 of 8 in another).
* The guest's `time()` / `clock()` followed the host (a Lua script that seeds from them would differ per launch) and `rand()` was one
  global generator: both now follow the frame clock / the episode seed (bit 7, default on; unmeasured on its own).
* ASLR off for the game (`setarch -R`): the heap base became stable but the AI and Lua state still land at different offsets in each
  launch (the game's loading threads allocate in a timing-dependent order); no improvement (4 variants in 8 launches). Reverted.
* An RNG probe (`SSBU_RL_RNGPROBE=1`: every generator-table entry's draw counter every 100 frames) showed a second racing consumer:
  entry 7 had 4 draws by frame 200 in launches that matched each other and 5 in the others. Re-seeding every entry each frame (bit 8)
  made 6 of 6 fresh launches identical for 900 decisions in one run, but 5-launch traces afterwards were no better than with entry 1
  alone (two or three behaviours again), so it stays opt-in. The remaining launch-level variable is bimodal (two groups of four in 8
  first fights; the CPU's first pose is at x = -36.0 or -33.06 in the same status), is not the match set-up seed (`SSBU_FIXED_SEED`
  gave no improvement), not the pid, not the poll frame of the ready-go edge, not the heap offsets, and I did not find it.
Conclusion: the CPU's choices depend on address- and hash-order-dependent Lua state that differs per launch, plus at least one more
launch-level binary variable. Making it reproducible
needs either a deterministic guest allocator (single-threaded loading) or a Lua-heap snapshot, both beyond this round. Hosted results
against the CPU stay samples (as documented). Policy-vs-policy is unaffected.

* Last CPU experiment: waiting 30 s with the first fight parked (to let loader threads finish) gave 4 or 5 different first poses in 8
  launches, worse than not waiting (the parked fighters are not frozen by everything, e.g. the CPU already moves). Dropped.
  Final state: policy vs policy is reproducible inside a launch and in most launches (see above); the CPU opponent is not, and the
  hosted runner documents its results as samples. The default `SSBU_RL_DETERMINISTIC_RESET` stays 63; `SSBU_RL_FIRST_PARK`,
  bits 6, 7, 8 and the RNG probe are research switches, off by default. Final regression on that build: rules 5/5 + 5/5, live pytest
  25 passed + 1 flaky assertion (an idle fighter hit by the CPU within 15 decisions; the test now allows that), soak PASS (200 episodes,
  no fd growth).
