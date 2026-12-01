# Running the hosted runner in Docker (one machine)

Why: the game and the gym share hardcoded files in `/dev/shm` (`ssbu_state.bin`, `ssbu_control.bin`, `ssbu_pads.bin`,
`ssbu_gate.bin`), the launcher kills any `ssbu_native` it finds, and there is one display. Two games on one host
would overwrite each other, and the runner would kill your own training game. A container with a private IPC and PID
namespace and its own Xvfb display has none of those problems, and it also keeps submitted code (already sandboxed
with Landlock + seccomp) one more layer away from your files.

The image contains no game files. You mount the `ssbu-recomp` checkout you built from your own dump.

## Requirements

* Docker with the NVIDIA container toolkit (`docker info` lists the `nvidia` runtime; `docker run --gpus all` works).
* `ssbu-recomp` built from your dump, with the RL patches (`ssbu-arena runtime status` says "ready"). The container user
  (default uid 1000) must be able to write `build-linux/cache` and `build-linux/logs` in it, so run compose with your own
  `UID`/`GID` (`export UID GID`).
* The host's SDL3 (`/usr/local/lib/libSDL3.so.0`): Ubuntu 24.04 has no package for it, so compose mounts yours.
* A token file, one bearer token per line.

## Start

```bash
cd ssbu-gym
export RECOMP=/path/to/ssbu-recomp TOKENS=/path/to/tokens.txt UID GID
docker compose -f docker/docker-compose.yml up --build -d
docker logs -f ssbu-gym-runner-1          # the runner logs to stderr
curl http://127.0.0.1:8080/healthz
```

It listens on `127.0.0.1:8080` only. Put TLS in front (see `docs/HOSTED.md`): the runner speaks plain HTTP.
Videos and results live in the `runner_spool` volume (capped by `--max-spool-gb`, oldest finished jobs deleted first).

## What is and is not verified

Checked: the compose file parses; the image builds (see below for the result); the runner is started by the entrypoint
after a private Xvfb is up.

**Not checked** (the game was busy with another job): the game itself inside the container. These could each need a
tweak, in this order of likelihood:

1. *Vulkan/GL on the GPU* in the container. If the game fails to open a window, check `docker exec ... vulkaninfo`,
   and that `NVIDIA_DRIVER_CAPABILITIES=all` reached the container.
2. *Landlock under Docker's default seccomp profile.* The sandbox needs the `landlock_*` syscalls. If `ssbu-arena doctor`
   inside the container says the sandbox is unavailable, run with `--security-opt seccomp=<a profile that allows them>`.
   The runner refuses to start without a sandbox, so this fails safe.
3. *Shader cache and first-run time:* the first match on a fresh `build-linux/cache` is slow.
4. *`/proc/<pid>/mem`* reading by the reader is same-user inside one container, which should work (`ptrace_scope` is 0 on
   the host).

First test once the game is free: `docker compose run --rm runner ssbu-arena doctor`, then one `ssbu-arena submit`.
