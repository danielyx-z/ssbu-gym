import os, time, numpy as np, traceback
from ssbu_gym import launch, duel
from ssbu_gym.env import gym_obs

def fds():
    out = {}
    for f in os.listdir("/proc/self/fd"):
        try: out[f] = os.readlink(f"/proc/self/fd/{f}")
        except OSError: pass
    return out

game = launch.Game(launch.SOLO_MATCH, speed=4).start(attempts=4)
try:
    names = list(gym_obs.FEATURE_NAMES)
    def first(seed, idle=True, n=0):
        env = game.make_env(max_steps=200, seed=0)
        try:
            o, info = env.reset(seed=seed)
            snap = env.last_snapshot
            return o.copy(), int(snap.game_frame), [dict(f) for f in snap.fighters[:2]], info.get("reset_frames_advanced")
        finally:
            env.close()
    runs = [first(3), first(3), first(3), first(4)]
    for i in (1, 2, 3):
        a, b = runs[0], runs[i]
        diff = np.nonzero(a[0] != b[0])[0]
        print(f"run0 vs run{i}: frame {a[1]} vs {b[1]}; advanced {a[3]} vs {b[3]}; {len(diff)} features differ:")
        for k in diff[:14]:
            print(f"    {names[k]}: {a[0][k]:.4f} vs {b[0][k]:.4f}")
        for s in (0, 1):
            fa, fb = a[2][s], b[2][s]
            d = {k: (fa[k], fb[k]) for k in fa if k in fb and fa[k] != fb[k] and not isinstance(fa[k], (list, dict))}
            print(f"    fighter{s} raw diffs:", {k: v for k, v in list(d.items())[:12]})
    # after-step divergence for the same seed: idle ego, 60 steps
    def trace(seed):
        env = game.make_env(max_steps=100, seed=0)
        try:
            env.reset(seed=seed)
            tr = []
            z = {"buttons": np.zeros(12, np.int8), "stick": np.zeros(2, np.float32), "cstick": np.zeros(2, np.float32)}
            for _ in range(60):
                o, *_ = env.step(z)
                f = env.last_snapshot.fighters
                tr.append((round(float(f[0]["x"]), 3), round(float(f[1]["x"]), 3), int(f[1]["action_state"])))
            return tr
        finally:
            env.close()
    t = [trace(3), trace(3), trace(4)]
    print("idle trace same seed equal:", t[0] == t[1], "| diff seed equal:", t[0] == t[2])
    if t[0] != t[1]:
        i = next(k for k in range(60) if t[0][k] != t[1][k]); print("first divergence at step", i, t[0][i], t[1][i])
    print("cpu x trace sample", t[0][::10], t[2][::10])

    # ---- fd leak: which fd is new after N duel episodes?
    class Idle:
        def reset(self): pass
        def act(self, s): return {"buttons": [0] * 12, "stick": (0, 0), "cstick": (0, 0)}
    before = fds()
    for ep in range(5):
        d = game.make_duel((Idle(), duel.CPU(7)), max_steps=20)
        d.reset(seed=ep)
        for _ in range(5): d.step()
        d.close()
    after = fds()
    new = {k: v for k, v in after.items() if k not in before}
    print("fds before/after 5 duel episodes:", len(before), len(after))
    for k, v in sorted(new.items(), key=lambda kv: int(kv[0])): print("   new fd", k, v)
    before = fds()
    for ep in range(5):
        env = game.make_env(max_steps=20)
        env.reset(seed=ep)
        env.step(env.action_space.sample())
        env.close()
    after = fds()
    new = {k: v for k, v in after.items() if k not in before}
    print("fds before/after 5 make_env episodes:", len(before), len(after))
    for k, v in sorted(new.items(), key=lambda kv: int(kv[0])): print("   new fd", k, v)
except Exception:
    traceback.print_exc()
finally:
    game.stop()
