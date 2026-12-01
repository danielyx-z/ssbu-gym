"""Does state that survives a rematch (the stale-move queue) get cleared by a KO of both fighters?  (live game)

Each round resets, plays the fixed script of measure.py and logs every damage step.  Rounds are plain resets, then
rounds preceded by a "wipe": both fighters are dropped below the blast zone (control-block commands 5 / 9 of the
private runtime), the env waits for the respawn, and the episode starts with a further reset.

    python probe_stale.py --out /tmp/det_logs/stale
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import measure                                                       # noqa: E402
from ssbu_gym import launch, duel                                     # noqa: E402
from ssbu_gym.env import gym_action                                   # noqa: E402
from ssbu_gym.env.gym_env import SSBUGymEnv                           # noqa: E402
from ssbu_gym.input.control_block import ControlBlock                 # noqa: E402


def f32(v: float) -> int:
    return struct.unpack("<I", struct.pack("<f", v))[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--frames", type=int, default=240)
    ap.add_argument("--plan", default="p,p,p,p,w,p,w,w,p")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    game = launch.Game(launch.DUEL_MATCH, speed=4, log_dir=os.path.join(args.out, "gamelog"))
    game.start(attempts=3, menu_timeout=90)
    try:
        env = SSBUGymEnv(max_steps=100_000, reward_mode="none", frame_skip=1, reset_timeout=30.0,
                         **duel.duel_env_kwargs())
        env.enable_lockstep(seed=5)
        ctl = ControlBlock().open()
        pads = game.pads
        neutral = gym_action.neutral_action()

        def release():
            for s in (0, 1):
                pads.neutral(s, connected=True)
            pads.write()

        for n, kind in enumerate(args.plan.split(",")):
            release()
            t0 = time.time()
            wiped = ""
            if kind == "w":
                env._gate.release()
                ctl.send_command(5, f32(-20.0), f32(-400.0), f32(0.0), 0)
                ctl.send_command(9, f32(20.0), f32(-400.0), f32(0.0), 2)
                env.reset_settle_frames = 0
                _, info = env.reset(seed=5)
                wiped = f"wipe: advanced {info['reset_frames_advanced']}"
            env.reset_settle_frames = 60
            _, info = env.reset(seed=5)
            took = time.time() - t0
            prev = [float(f["damage"]) for f in env.last_snapshot.fighters[:2]]
            hits = []
            for t in range(args.frames):
                for s in (0, 1):
                    pads.set(s, **duel.canonical_to_pad(measure.pattern(s, t)))
                pads.write()
                env.step(neutral)
                for i, f in enumerate(env.last_snapshot.fighters[:2]):
                    d = float(f["damage"])
                    if d != prev[i]:
                        hits.append((t + 1, f"P{i + 1}", round(d - prev[i], 3)))
                        prev[i] = d
            last = env.last_snapshot.fighters
            print(f"round {n} {kind} {wiped} reset {took:.1f}s advanced {info['reset_frames_advanced']} hits {hits[:6]} "
                  f"end x=({last[0]['x']:.4f},{last[1]['x']:.4f})", flush=True)
        release()
        env.close()
    finally:
        game.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
