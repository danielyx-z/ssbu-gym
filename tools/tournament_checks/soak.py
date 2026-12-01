"""Soak: hundreds of short episodes on one game, looking for leaks and hangs. Run inside the game lock.

N episodes through ``Game.make_duel`` (a scripted policy vs CPU 7), measured in-process every 20 episodes:
python RSS, open fds, threads, game RSS, game fds/threads, seconds per episode, episodes that did not end on the
clock (STEPS decisions, or on stocks), lockstep steps that were not exactly 2 frames. Writes ``$OUT_DIR/soak.json`` (default /tmp/sg_logs).

usage: python soak.py [episodes=200] [steps=60]
"""
import json, os, sys, time, traceback
import numpy as np
from ssbu_gym import launch, duel, rules
from ssbu_gym.launch import game_pids

N = int(sys.argv[1]) if len(sys.argv) > 1 else 200
STEPS = int(sys.argv[2]) if len(sys.argv) > 2 else 60
OUT_DIR = os.environ.get("OUT_DIR", "/tmp/sg_logs")


def status(pid="self", key="VmRSS"):
    try:
        for l in open(f"/proc/{pid}/status"):
            if l.startswith(key + ":"):
                return int(l.split()[1])
    except OSError:
        return -1


def nfds(pid="self"):
    try:
        return len(os.listdir(f"/proc/{pid}/fd"))
    except OSError:
        return -1


def _children():
    try:
        return len(open(f"/proc/self/task/{os.getpid()}/children").read().split())
    except OSError:
        return -1


class Scripted:
    def __init__(self): self.n = 0
    def reset(self): self.n = 0
    def act(self, st):
        self.n += 1
        b = np.zeros(12, np.float32); b[0] = (self.n // 3) % 2
        return {"buttons": b, "stick": (1.0 if st["self"]["dx"] > 0 else -1.0, 0.0), "cstick": (0.0, 0.0)}


t0 = time.time()
game = launch.Game(launch.SOLO_MATCH, speed=4).start(attempts=4)
gpid = game.pid()
print(f"launched in {time.time() - t0:.0f}s; game pid {gpid}", flush=True)
samples, bad, fr_bad, times, restarts = [], [], [], [], 0
deaths = 0
pol = Scripted()
try:
    def sample(ep):
        g = game_pids()
        gp = game.pid() if g else None
        s = {"episode": ep, "t": round(time.time() - t0, 1), "py_rss_mb": status() / 1024, "py_fds": nfds(),
             "py_threads": status(key="Threads"), "game_pid": gp,
             "game_rss_mb": status(gp) / 1024 if gp else -1, "game_fds": nfds(gp) if gp else -1,
             "game_threads": status(gp, "Threads") if gp else -1,
             "children": _children()}
        samples.append(s)
        print("  " + " ".join(f"{k}={v:.0f}" if isinstance(v, float) else f"{k}={v}" for k, v in s.items()), flush=True)
    sample(0)
    for ep in range(N):
        t = time.time()
        d = game.make_duel((pol, duel.CPU(7)), max_steps=STEPS)
        try:
            d.reset(seed=1000 + ep)
            gf = int(d._snap.game_frame); n = 0
            while True:
                r = d.step(); n += 1
                if int(r.frame) - gf != 2: fr_bad.append((ep, n, int(r.frame) - gf))
                gf = int(r.frame)
                if r.terminated or r.truncated: break
            deaths += d.scores[0].deaths + d.scores[1].deaths
            if not ((n == STEPS and r.end_reason == rules.END_TIME) or r.end_reason == rules.END_STOCKS):
                bad.append((ep, f"n={n} end={r.end_reason}"))
        except Exception as e:
            bad.append((ep, f"{type(e).__name__}: {e}"[:200]))
            if not game_pids():          # the game died: restart it so the soak can go on, but count it
                restarts += 1
                game.start(attempts=4)
        finally:
            d.close()
        times.append(time.time() - t)
        if (ep + 1) % 20 == 0:
            sample(ep + 1)
    a, z = samples[1] if len(samples) > 1 else samples[0], samples[-1]   # compare against episode 20 (warm)
    res = {
        "episodes": N, "steps": STEPS, "bad": bad[:20], "n_bad": len(bad), "lockstep_not_2": len(fr_bad),
        "game_restarts": restarts, "deaths_total": deaths,
        "sec_per_episode_mean": float(np.mean(times)), "sec_per_episode_max": float(np.max(times)),
        "sec_first20": float(np.mean(times[:20])), "sec_last20": float(np.mean(times[-20:])),
        "py_rss_growth_mb_after_warmup": z["py_rss_mb"] - a["py_rss_mb"], "py_fd_growth": z["py_fds"] - samples[0]["py_fds"],
        "game_rss_growth_mb_after_warmup": z["game_rss_mb"] - a["game_rss_mb"], "game_fd_growth": z["game_fds"] - samples[0]["game_fds"],
        "total_s": round(time.time() - t0), "samples": samples,
    }
    ok = (not bad and not fr_bad and restarts == 0 and res["py_fd_growth"] <= 3 and res["game_fd_growth"] <= 3
          and res["py_rss_growth_mb_after_warmup"] < 100 and res["game_rss_growth_mb_after_warmup"] < 500)
    res["pass"] = bool(ok)
    os.makedirs(OUT_DIR, exist_ok=True)
    print(json.dumps({k: v for k, v in res.items() if k != "samples"}, indent=1))
    print("SOAK:", "PASS" if ok else "FAIL")
    json.dump(res, open(os.path.join(OUT_DIR, "soak.json"), "w"), indent=1)
except Exception:
    traceback.print_exc()
    raise
finally:
    game.stop()
