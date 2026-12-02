# The RL runtime patches

**Licence:** the files in `patches/` modify ssbu-recomp, which is GPL version 3, so they are GPL version 3 too
([`LICENSE`](LICENSE)). The rest of ssbu-gym is MIT.

`ssbu-gym` drives the game through hooks that upstream [`ssbu-recomp`](https://github.com/OpenSmash-Ultimate/ssbu-recomp)
does not have. They are in `patches/` as a `git am` series made against the upstream commit in `BASE`. They contain
**no game code or assets**, only changes to the runtime's C sources.

| Hook (all off unless `SSBU_RL=1`) | What it is for |
|---|---|
| control block `/dev/shm/ssbu_control.bin` | game frame, flags, speed; accept resets and commands |
| `SSBU_RL_MODE=1` | in-fight reset through the game's own rematch (about 1 s); fighters back to WAIT, 0 %, spawn, facing the centre |
| `SSBU_GATE=1` | **lockstep**: the game parks on each frame until the client allows N more, so every decision is exactly N frames at any speed |
| `SSBU_SPEED=<n>` | run n times faster (use 4) |
| `SSBU_FIXED_SEED=<n>`, command 1 | seed the match RNG; a reset can re-seed |
| `SSBU_PAD_FROM_CTL=1` | pads come from shared memory (`/dev/shm/ssbu_pads.bin`, two players), not an OS device |
| set state, commands 5, 6, 8 | a reset can place either fighter with a damage and a speed ([`docs/TRAINING.md`](../docs/TRAINING.md)) |
| `SSBU_RL_P2SLOT=1` | a human player 2 gets controller slot 1, so pad 1 drives it alone |
| `SSBU_INPUT_NO_FOCUS=1` | input stays live when the window has no focus |
| `SSBU_RL_DETERMINISTIC_RESET=<mask>` (default 63) | same seed, same episode: seeds every random generator of the game from the episode seed (and re-seeds the one a racing thread uses every frame), restarts the frame clock, forces WAIT and the spawn points one frame after the reset, restores each fighter's match history (the attack record ring behind move staling), and puts player 1 on the +x side |
| `SSBU_GATE_TIMEOUT_S=<n>` | a gate left on by a dead client frees the game after n seconds (default: never) |
| frame-locked clock | the game's tick advances 1/60 s per game frame (decisions do not depend on wall time) |
| `PROCMAP_QUERY` in `VirtualQuery` | `VirtualQuery` was 17 % of the game thread (text-parsing `/proc/self/maps`); the ioctl answered 92 % of calls and gave 10 to 14 % more steps per second in one test on the author's machine |

The full table and every variable: `docs/RL_RUNTIME.md` inside the patched runtime.

Left out on purpose (they are research tooling, not needed to play or train): imitation-learning handover, drill/launch
commands, state-hash dumps.

## Use it

You need a working `ssbu-recomp` checkout built from **your own** game dump (its `BUILDING_LINUX.md`; the one-off full
build takes about 1.5 hours). Then:

```bash
export SSBU_RECOMP_DIR=/path/to/ssbu-recomp
ssbu-arena runtime status          # does the checkout / the game binary have the patches?
ssbu-arena runtime apply --check   # would they apply? tries in a throw-away clone, changes nothing
ssbu-arena runtime apply           # creates branch rl-runtime in your checkout (git am)
ssbu-arena runtime build           # relinks only the host binary: seconds, the game library is untouched
ssbu-arena doctor                  # must say "ready"
```

`apply` needs a clean checkout of upstream at or after the `BASE` commit, refuses a dirty tree, and leaves the checkout as
it was if the patches do not apply. `build` stops while a game is running (the old binary cannot be replaced) and keeps a
backup of the previous binary in `build-linux/host_backups/` of the checkout.

If you build the game after applying (the full `scripts/setup.py` build), the patches are simply part of it.

## Status

* The series applies cleanly to `BASE` with `git am --3way` (tested by `tests/test_runtime.py`, in a clone).
* Every changed C file compiles with clang using the build's own flags.
* The host binary rebuilt from patches 0001 to 0003 passed the 26 live tests run on it (`SSBU_LIVE=1 pytest
  tests/test_live_game.py`), against a game library built before the patches; a from-scratch build on another machine has
  not been tried.
* The hosted runner image uses this series.
* Other machines, GPUs and drivers are not covered here. Run the live tests on your own build and report differences.

## Regenerating the series (maintainers)

```bash
git -C ssbu-recomp format-patch --no-signature -o ssbu-gym/runtime/patches <BASE>..rl-runtime
git -C ssbu-recomp rev-parse <BASE> > ssbu-gym/runtime/BASE
```

Patch headers carry each commit's author name and e-mail; the shipped series uses a placeholder address
(`<name>@users.noreply.invalid`). Replace the `From:` line of each patch before regenerating, if your commits use a real
address.
