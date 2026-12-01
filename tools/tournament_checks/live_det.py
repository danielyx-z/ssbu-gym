import numpy as np, traceback, time
from ssbu_gym import launch, duel, match, sandbox
SAMPLE="/home/daniel/Projects/SSBU/ssbu-gym/examples/dk_bc"; STARTER="/home/daniel/Projects/SSBU/ssbu-gym/examples/starter"
game = launch.Game(launch.DUEL_MATCH, speed=4).start(attempts=4)
try:
    def run(a, b, seed, n=150):
        d = game.make_duel((a, b), max_steps=n)
        try:
            d.reset(seed=seed)
            first = [(float(f["x"]), float(f["y"]), int(f["action_state"])) for f in d._snap.fighters[:2]]
            tr = []
            for _ in range(n):
                r = d.step()
                tr.append(tuple((round(float(f["x"]), 4), round(float(f["y"]), 4), round(float(f["damage"]), 3), int(f["action_state"])) for f in d._snap.fighters[:2]))
                if r.terminated or r.truncated: break
            return first, tr, [s.as_dict() for s in d.scores]
        finally:
            d.close()
    # deterministic in-process policies (the sample is deterministic after reset)
    from ssbu_gym import submission
    for label, mk in (("dk_bc vs starter", lambda: (submission.load_policy(SAMPLE), submission.load_policy(STARTER))),):
        res = [run(*mk(), seed=3) for _ in range(3)]
        same_first = res[0][0] == res[1][0] == res[2][0]
        same01 = res[0][1] == res[1][1]; same02 = res[0][1] == res[2][1]
        div = next((i for i in range(len(res[0][1])) if res[0][1][i] != res[1][1][i]), None)
        print(f"[{'PASS' if same_first else 'FAIL'}] duel first obs same seed ({label}): {res[0][0]} {res[1][0]}")
        print(f"[{'PASS' if same01 and same02 else 'FAIL'}] duel trajectory identical x3 ({label}); first divergence run0/run1: {div}; scores {res[0][2]} | {res[1][2]}")
    # seeded RNG policy: same seed -> same; the starter/dk_bc are deterministic so also check the hold pattern
    class Pattern:
        def __init__(self, k): self.k = k
        def reset(self): self.n = 0
        def act(self, s):
            self.n += 1
            b = np.zeros(12); b[0] = (self.n // 4) % 2; b[2] = (self.n % 13) == 0
            return {"buttons": b, "stick": (np.sin(self.n / (7 + self.k)), 0.0), "cstick": (0, 0)}
    res = [run(Pattern(0), Pattern(1), seed=9, n=200) for _ in range(3)]
    print(f"[{'PASS' if res[0][1] == res[1][1] == res[2][1] else 'FAIL'}] duel trajectory identical x3 (scripted patterns, 200 steps); scores {res[0][2]}")
    # across a different intermediate episode (state leakage between episodes)
    _ = run(Pattern(2), Pattern(3), seed=1, n=120)
    r4 = run(Pattern(0), Pattern(1), seed=9, n=200)
    print(f"[{'PASS' if r4[1] == res[0][1] else 'FAIL'}] duel episode replays identically after an unrelated episode (no leakage)")
except Exception:
    traceback.print_exc()
finally:
    game.stop()
