import numpy as np, traceback
from ssbu_gym import launch
game = launch.Game(launch.DUEL_MATCH, speed=4).start(attempts=4)
try:
    class Pattern:
        def __init__(self, k): self.k = k
        def reset(self): self.n = 0
        def act(self, s):
            self.n += 1
            b = np.zeros(12); b[0] = (self.n // 4) % 2; b[2] = (self.n % 13) == 0
            return {"buttons": b, "stick": (np.sin(self.n / (7 + self.k)), 0.0), "cstick": (0, 0)}
    def run(seed, n=200):
        d = game.make_duel((Pattern(0), Pattern(1)), max_steps=n)
        try:
            _, info = d.reset(seed=seed)
            g0 = int(d._snap.game_frame)
            f = lambda: [(float(x["x"]), float(x["y"]), float(x["damage"]), int(x["action_state"]), float(x["action_frame"])) for x in d._snap.fighters[:2]]
            tr = [f()]
            for _ in range(n): d.step(); tr.append(f())
            return np.array(tr), g0, info.get("reset_attempts"), info.get("reset_settle_steps")
        finally: d.close()
    runs = [run(9) for _ in range(4)]
    for i in range(1, 4):
        a, b = runs[0][0], runs[i][0]
        diff = np.abs(a - b)                           # steps x 2 fighters x 5 features
        pos = diff[:, :, :2].max(axis=(1, 2))
        st = (a[:, :, 3] != b[:, :, 3]).any(axis=1)
        first_pos = next((k for k in range(len(pos)) if pos[k] > 1e-3), None)
        first_st = next((k for k in range(len(st)) if st[k]), None)
        print(f"run0 vs run{i}: game frame {runs[0][1]} vs {runs[i][1]} (parity {runs[0][1]%2} vs {runs[i][1]%2}); settle {runs[0][3]} vs {runs[i][3]}; "
              f"step0 max pos diff {pos[0]:.2e}; max pos diff over episode {pos.max():.2e}; first >1e-3 at step {first_pos}; first status diff at step {first_st}; max |action_frame diff| {diff[:,:,4].max():.3f}")
    print("pos diff over time (every 20 steps), run0 vs run1:", [f"{v:.1e}" for v in np.abs(runs[0][0]-runs[1][0])[:, :, :2].max(axis=(1, 2))[::20]])
except Exception:
    traceback.print_exc()
finally:
    game.stop()
