"""Frame-by-frame look at what a reset leaves behind (runs the real game: only inside the shared game lock).

Each trial: a disturbance episode (random input, random length), then two raw gate resets with the same seed,
without the env's wait-until-clean loop.  Phase A: the first reset followed by ``--settle`` neutral frames.
Phase B: the second reset followed by ``--frames`` frames of the fixed scripted input of ``measure.py``.

    python probe_reset.py --mode duel --trials 8 --out /tmp/det_logs/p1
"""
from __future__ import annotations

import argparse
import os
import pickle
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import measure                                                       # noqa: E402
from ssbu_gym import launch, duel                                     # noqa: E402
from ssbu_gym.env import gym_action                                   # noqa: E402
from ssbu_gym.env.gym_env import SSBUGymEnv                           # noqa: E402
from ssbu_gym.memory.memapi import ProcessMemory, guest_image_base    # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("duel", "solo"), required=True)
    ap.add_argument("--trials", type=int, default=8)
    ap.add_argument("--settle", type=int, default=100)
    ap.add_argument("--frames", type=int, default=240)
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--tag", default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    tag = args.tag or args.mode
    solo = args.mode == "solo"
    match = launch.solo_match(cpu_level=7) if solo else launch.DUEL_MATCH
    extra = dict(kv.split("=", 1) for kv in args.env)
    game = launch.Game(match, speed=4, log_dir=os.path.join(args.out, f"gamelog_{tag}"), extra_env=extra)
    game.start(attempts=3, menu_timeout=90)
    trials = []
    try:
        env = SSBUGymEnv(max_steps=100_000, reward_mode="none", frame_skip=1, reset_timeout=30.0,
                         **duel.duel_env_kwargs())
        env.enable_lockstep(seed=args.seed)
        pid = launch.game_pids()[0]
        mem = ProcessMemory(pid)
        base = guest_image_base(pid)
        dumper = measure.Dumper(pid, 1 if solo else None)
        pads = game.pads
        human = (0,) if solo else (0, 1)
        neutral = gym_action.neutral_action()

        def release():
            for s in (0, 1):
                pads.neutral(s, connected=(s in human))
            pads.write()

        def act(t, rng=None):
            for s in human:
                a = measure.random_action(rng) if rng is not None else measure.pattern(s, t)
                pads.set(s, **duel.canonical_to_pad(a))
            pads.write()

        def modules():
            mgr = mem.u64(mem.u64(base + measure.FM_INSTANCE) or 0) or 0
            out = []
            for i in (0, 1):
                entry = mem.u64(mgr + 0x20 + 8 * i) or 0
                obj = mem.u64(entry + 0x4160) or 0
                acc = mem.u64(obj + 0x20) or 0
                st = mem.u64(acc + 0x40) or 0
                mo = mem.u64(acc + 0x88) or 0
                out.append({"status": mem.read(st + 0x80, 0x80), "motion": mem.read(mo, 0x180)})
            return out

        def record(snap):
            return {"raw": snap.raw.copy(), "frame": int(snap.game_frame), "mod": modules()}

        def raw_reset():
            gate = env._gate
            release()
            gate.release()
            gate.arm_reset(1, args.seed)
            env._lock_reset.reset(timeout=30.0)
            f = gate.wait_parked(timeout=30.0)
            return env._wait_tagged(f, timeout=30.0)

        def step():
            return env._wait_tagged(env._gate.advance(1), timeout=30.0)

        release()
        env.reset(seed=args.seed)
        for n in range(args.trials):
            rng = np.random.default_rng(4000 + 17 * n)
            release()
            env.reset(seed=7000 + n)
            for t in range(int(rng.integers(20, 200))):
                act(t, rng)
                env.step(neutral)
            phase_a = [record(raw_reset())]
            for t in range(args.settle):
                phase_a.append(record(step()))
            phase_b = [record(raw_reset())]
            dump = dumper.dump()
            for t in range(args.frames):
                act(t)
                phase_b.append(record(step()))
            trials.append({"a": phase_a, "b": phase_b, "dump": dump})
            print(f"{time.strftime('%H:%M:%S')} trial {n} done", flush=True)
        release()
        env.close()
    finally:
        game.stop()
        with open(os.path.join(args.out, f"{tag}.pkl"), "wb") as f:
            pickle.dump({"args": vars(args), "trials": trials}, f, protocol=4)
        print(f"saved {len(trials)} trials", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
