# Running the hosted runner in Docker (one machine)

Why: the game and the gym share hardcoded files in `/dev/shm` (`ssbu_state.bin`, `ssbu_control.bin`, `ssbu_pads.bin`,
`ssbu_gate.bin`), the launcher stops any game it finds, and there is one display. In a container the runner's game has
its own `/dev/shm`, process namespace and X display (Xvfb), it writes only to Docker volumes, and submitted code (already
sandboxed with Landlock + seccomp) is one more layer away from your files.

The image contains no game files. You mount the `ssbu-recomp` checkout you built from your own dump.

## Requirements

* Docker with Compose (tried: Engine 29.8.2, Compose 5.6.0) and the NVIDIA container toolkit (`docker run --gpus all`
  works). Tried only on an RTX 3070; other GPUs and drivers are unverified.
* About **8.5 GB of free RAM** for the game (container peak seen: 7.8 GiB), 1 GB of GPU memory, 6 GB of disk (image
  1.2 GB, shader cache copy 4 GB, videos).
* `ssbu-recomp` built from your dump, with the RL patches (`ssbu-arena runtime status` says "ready"), and **already run on
  this machine** so that `build-linux/cache` holds the prepared shaders.
* The dump that `build-linux/state.json` points at.
* A known-good save, the single file `system_data.bin` (restored before every launch; the other files of the save folder
  are not needed: the game made its own).
* The host's SDL3 (`/usr/local/lib/libSDL3.so.0`, or set `SDL3_LIB`): Ubuntu 24.04 has no package for it.
* A token file, one bearer token (16+ characters) per line, **readable by `SSBU_UID`**.

## Start (bash or zsh)

```bash
cd ssbu-gym
python3 -c 'import secrets; print(secrets.token_urlsafe(24))' > tokens.txt && chmod 600 tokens.txt
export RECOMP=/path/to/ssbu-recomp DUMP=/path/to/dump TOKENS="$PWD/tokens.txt"
export SAVE=/path/to/backup/save/save_data/system_data.bin
export SSBU_UID="$(id -u)" SSBU_GID="$(id -g)"
docker compose -f docker/docker-compose.yml up --build -d
docker compose -f docker/docker-compose.yml logs -f runner      # the runner logs to stderr
curl http://127.0.0.1:8080/healthz
docker compose -f docker/docker-compose.yml exec runner ssbu-arena doctor
ssbu-arena submit examples/starter --server http://127.0.0.1:8080 --token-file tokens.txt --wait --out results/
```

All paths must be absolute. `RECOMP`, `DUMP`, `SAVE` and `TOKENS` are required for every compose command (`logs` and
`down` too). The names are `SSBU_UID`/`SSBU_GID` on purpose: bash's `UID` is read-only and not exported, and `GID` is
usually unset. Stop with `... down` (add `-v` to also delete the volumes: jobs, videos, the cache copy).

| optional | default | |
|---|---|---|
| `SSBU_PORT` | `8080` | published on `127.0.0.1` only |
| `SSBU_SERVE_ARGS` | empty | extra `ssbu-arena serve` flags, e.g. `--episodes 1` (a later flag wins) |
| `SSBU_WINDOW`, `SSBU_MENU_SPEED`, `SSBU_MENU_EXTRA_A` | `640x360`, `2.5`, `2` | see "Speed" |
| `SSBU_MEM_LIMIT` | `12g` | container memory limit |
| `SDL3_LIB` | `/usr/local/lib/libSDL3.so.0` | |
| `SSBU_IMAGE` | `ssbu-gym-runner:dev` | image name |

The image holds a copy of the `ssbu-gym` sources: after changing them, `up --build -d` again.

## What is mounted, and what the container can write

| host | in the container | |
|---|---|---|
| `$RECOMP` | same path | **read-only** (`state.json` holds absolute paths) |
| `$DUMP` | same path | read-only |
| `$SAVE`, `$TOKENS`, SDL3 | `/seed/system_data.bin`, `/run/tokens.txt`, ... | read-only |
| volume `runner_cache` | `$RECOMP/build-linux/cache` | the container's own shader cache |
| volume `runner_logs` | `$RECOMP/build-linux/logs` | |
| volume `runner_home` | `/home/runner` | the game's userdata, gym logs, driver caches |
| volume `runner_spool` | `/spool` | jobs, results, videos (`--max-spool-gb 5`) |

The one-shot `init-volumes` service (root, no network) gives the volumes to `SSBU_UID` and, the first time, copies the
host's `build-linux/cache` into `runner_cache` (3.7 GB here). Without that copy the game would prepare every shader on
the first job, which takes longer than the start-up timeout. After a new GPU driver or a rebuild of the game the
container's game updates its own cache; if jobs then fail at start-up, delete the `runner_cache` volume to seed it again
(after running the game once on the host).

The game also tries to write a few diagnostic files next to its binary (`build-linux/work`: boot trace, input recording,
crash and freeze reports). Read-only, so those files are not written; the game's console output, including the freeze
watchdog's report, is still in `/home/runner/.cache/ssbu_gym/game.log` (overwritten at each launch).

The container runs **the host's build** (`build-linux/work/ssbu_native`). Rebuilding it while the runner works changes
what the next job runs.

Security settings: `cap_drop: ALL`, `no-new-privileges`, private IPC, `docker/seccomp.json` (Docker's default profile from
`github.com/moby/profiles`, plus `userfaultfd` with `UFFD_USER_MODE_ONLY` only). The game uses userfaultfd to track
memory writes; without it, it re-does work every frame. The bot sandbox does not itself deny `userfaultfd`.

## Sharing the machine with your own game

* The container cannot see host processes (checked with `ps` inside it).
* **The host can see the container's game**: a PID namespace only hides in one direction. `ssbu_gym.launch.game_pids()`
  skips games in containers, but `pkill ssbu_native`, `pgrep -x ssbu_native`, `killall` and tools that look the game up by
  name still find it, and a `pkill` as your user (or root) kills the runner's game in mid-job.
* Both games need about 8.5 GB of RAM each. The runner has `oom_score_adj: 500`, so it is the first to be killed if the
  machine runs out. On the 31 GB test machine, with one host game running, free memory fell to about 1 GB.
* The runner's game lock is inside the container: it does not wait for your host game.

**If you also play or train on the host, give the runner a user id of its own**, so that your `pkill` cannot signal its
game. The recomp checkout and the dump must be readable by "others", and the token file by that id:

```bash
export SSBU_UID=12345 SSBU_GID=12345                 # any id you do not use
chmod 640 tokens.txt && sudo chgrp 12345 tokens.txt
```

(`pgrep` and tools that look the game up by name still see it.)

## Speed

The game presents into Xvfb in software, so the frame rate depends on the window size, not on the GPU. Measured on an RTX
3070 (8-core machine) with a host game also running:

| window | fps in a fight | decisions per second |
|---|---|---|
| 1280x720 | ~43 | ~21 |
| 960x540 | ~61 | ~31 |
| **640x360** (default) | 90-115 | 45-55 |

(A game on the host's real display ran at about 175 fps.) At the default, a 9000-decision game takes about 3 minutes, so
the compose file raises the match cap to 600 s and the job cap to 900 s. The video has the window's size.

`SSBU_MENU_SPEED` and `SSBU_MENU_EXTRA_A` belong to the menu walk: its stick holds must match the real menu frame rate
(about 150 fps here: 2.5), and its "character select is up" log line appears here while the rules screen is still loading
(two more A presses). If you change the window size or use a much slower or faster machine, jobs may fail with "the game
did not start"; change `SSBU_MENU_SPEED` (about menu fps / 60; the `speed:` lines in `game.log` give the fps).

## Verified (2026-12-01, one machine), with `tools/docker_live/run.sh`

* `up --build -d` to a healthy `/healthz`: 6-8 s with the image built and the volumes seeded.
* Real jobs through `submit --wait`: game start about 40-45 s; two 900-decision jobs in the same container (67 s and 77 s;
  videos 19.5 s and 20.2 s, about 6 MB); the default match of two 9000-decision games (ended on stocks after 7419 and 5319
  decisions, 293 s in all, not time-capped; video 61.1 s, 17.7 MB, 640x360 H.264 by `h264_nvenc`). Frames show the fight.
* `docker kill` during a job, then start: the job is `failed` ("please submit again"), and the same zip runs again.
  `docker stop` ends with exit code 0.
* Another uid (12345): two real jobs while a host tool was starting and `pkill`ing its own games; both completed. (The
  same test under the host user's own uid had just failed: the host's `pkill -x ssbu_native` stopped the container's game,
  and the host also rebuilt the binary in mid-run.) An unreadable token file: the runner restarts in a loop with "cannot
  read the token file".

**Not verified:** a cold seed on another machine, a host reboot, running for days, many queued jobs, other GPUs, drivers
or CPUs, the start-up timeout against a hung game, a run without a host game beside it.

`tools/docker_live/run.sh` repeats the test in its own compose project (`ssbu-test-compose`);
`tools/docker_live/speed.py` measures decisions per second inside the container.
