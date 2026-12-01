import numpy as np, traceback
from ssbu_gym import launch
game = launch.Game(launch.DUEL_MATCH, speed=4).start(attempts=4)
try:
    class Chase:
        def __init__(self): self.log = []
        def reset(self): self.log = []
        def act(self, st):
            dx = st["self"]["dx"]                      # opponent minus self, documented
            self.log.append((st["self"]["x"], st["opponent"]["x"], dx, st["side"], float(st["obs"][0]), float(st["obs"][56]), st["self"]["facing_rel"]))
            return {"buttons": np.zeros(12), "stick": (1.0 if dx > 0 else -1.0, 0.0), "cstick": (0, 0)}
    class Idle:
        def reset(self): pass
        def act(self, st): return {"buttons": np.zeros(12), "stick": (0, 0), "cstick": (0, 0)}
    d = game.make_duel((Idle(), Idle()), max_steps=60)
    ok = True
    for seat in (0, 1):
        ch = Chase()
        d.players = (ch, Idle()) if seat == 0 else (Idle(), ch)
        d.reset(seed=2)
        for _ in range(25): d.step()
        sx, ox, dx0, side, o0, o56, fr = ch.log[0]
        dx2 = ch.log[-1][2]
        good = abs(dx2) < abs(dx0) - 8 and side == seat and abs(sx - o0) < 1e-3 and abs(ox - o56) < 1e-3
        ok &= good
        print(f"seat {seat}: self x {sx:.1f} opp x {ox:.1f} dx {dx0:+.1f} -> {dx2:+.1f}; side {side}; obs ego x {o0:.1f} obs opp x {o56:.1f}; facing_rel {fr}  {'PASS' if good else 'FAIL'}")
    print("POV chase from both seats:", "PASS" if ok else "FAIL")
    d.close()
except Exception:
    traceback.print_exc()
finally:
    game.stop()
