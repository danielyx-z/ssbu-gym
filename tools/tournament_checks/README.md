# Tournament checks (scripts used for TOURNAMENT_READINESS.md)

Live scripts start the game: run each inside the shared lock, e.g.
`flock /tmp/ssbu_game.lock bash -c '. ~/venv/bin/activate; python tools/tournament_checks/live_gym.py'`.
Paths (`/tmp/adv`, `/tmp/adv2`, `/tmp/sg_logs`, the save backup in `prep.sh`) are hard-coded for the test machine: edit them.

| script | what |
|---|---|
| `gen_hostile_submissions.py` -> `/tmp/adv` | hostile submissions (network, files, spawn, fork, loop, OOM, NaN, partial reply, ...); try them with `probe_sandbox.py NAME` or `ssbu-arena validate /tmp/adv/NAME` |
| `gen_latebomb_submissions.py` -> `/tmp/adv2` | submissions that pass `validate` and fault at step 60 of a real match; used by `arena_bombs.sh` |
| `live_gym.py` | Gym API, lockstep exactness, 35-episode soak, fd leaks, 900-step episode (vs CPU) |
| `live_duel.py` | every input from both seats, accounting vs an independent tally, policy vs policy through the sandbox |
| `live_pov.py`, `live_det.py`, `diag3.py` | point of view from both seats; determinism between two policies (see readiness doc, issue 1) |
| `diag.py`, `diag2.py` | first-observation differences vs the CPU, fd leak finder, `gymnasium` `check_env` |
| `arena_duel.sh`, `arena_bombs.sh`, `robust.sh` | `ssbu-arena run` end to end: policy vs policy, hostile policies, stale shm / game killed / arena killed / back to back |
