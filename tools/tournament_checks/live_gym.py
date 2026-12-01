"""Live Gym API / determinism / reset-soak / lockstep checks against the CPU. Run inside the game lock."""
import json, os, sys, time, traceback
import numpy as np
from ssbu_gym import launch, duel, match
from ssbu_gym.env import gym_obs
from ssbu_gym.launch import game_pids

OUT = {}
def rec(name, ok, detail=""):
    OUT[name] = {"ok": bool(ok), "detail": str(detail)}
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}", flush=True)

def rss_mb(pid=None):
    try:
        for l in open(f"/proc/{pid or 'self'}/status"):
            if l.startswith("VmRSS"):
                return int(l.split()[1]) / 1024
    except OSError:
        return -1
def nfds():
    return len(os.listdir("/proc/self/fd"))

t0 = time.time()
game = launch.Game(launch.SOLO_MATCH, speed=4).start(attempts=4)
print("launched in", round(time.time() - t0), "s", flush=True)
gpid = game_pids()[0]
try:
    # ---------------- A: gym API conformance
    env = game.make_env(max_steps=120, seed=0)
    try:
        obs, info = env.reset(seed=1)
        rec("gym.reset.obs", obs.shape == (112,) and obs.dtype == np.float32 and env.observation_space.contains(obs),
            f"shape {obs.shape} dtype {obs.dtype} in-space {env.observation_space.contains(obs)}")
        need = {"phase", "step", "episode", "game_frame", "fight_on", "lockstep"}
        rec("gym.reset.info", need <= set(info), f"missing {need - set(info)}")
        rec("gym.spaces", str(env.action_space)[:60] + " | " + str(env.observation_space)[:50], True)
        bad = []
        frames = []
        steps = 0
        trunc_at = None
        gf_prev = int(env.last_snapshot.game_frame)
        for i in range(130):
            a = env.action_space.sample()
            o, r, term, trunc, inf = env.step(a)
            steps += 1
            if o.shape != (112,) or o.dtype != np.float32 or not env.observation_space.contains(o):
                bad.append(("obs", i))
            if not isinstance(r, float) or not isinstance(term, bool) or not isinstance(trunc, bool):
                bad.append(("types", i, type(r), type(term), type(trunc)))
            gf = int(env.last_snapshot.game_frame)
            frames.append(gf - gf_prev); gf_prev = gf
            if not np.all(np.isfinite(o)):
                bad.append(("nonfinite", i))
            if term or trunc:
                trunc_at = (i + 1, term, trunc, inf["end_reason"])
                break
        rec("gym.step.types", not bad, bad[:3])
        rec("gym.lockstep.exact_2_frames", set(frames) == {2}, f"frame deltas {sorted(set(frames))} over {len(frames)} steps")
        rec("gym.truncation", trunc_at == (120, False, True, "max_steps"), trunc_at)
        # info keys on a step
        rec("gym.step.info", {"action", "reward", "end_reason", "frames_advanced", "terminated", "truncated"} <= set(inf), sorted(inf)[:12])
        # obs matches the snapshot: ego (P1) first, opponent second
        snap = env.last_snapshot
        f0, f1 = snap.fighters[0], snap.fighters[1]
        rec("gym.obs.matches_snapshot", abs(o[0] - float(f0["x"])) < 1e-3 and abs(o[56] - float(f1["x"])) < 1e-3
            and abs(o[4] - float(f0["damage"])) < 1e-3 and abs(o[60] - float(f1["damage"])) < 1e-3,
            f"obs x {o[0]:.2f}/{o[56]:.2f} snap x {float(f0['x']):.2f}/{float(f1['x']):.2f}; damage {o[4]:.1f}/{o[60]:.1f} vs {float(f0['damage']):.1f}/{float(f1['damage']):.1f}")
    finally:
        env.close()

    # ---------------- B: determinism (vs CPU, seeded reset)
    def traj(seed, n=80):
        env = game.make_env(max_steps=n + 5, seed=0)
        try:
            o, _ = env.reset(seed=seed)
            first = o.copy()
            a = {"buttons": np.zeros(12, np.int8), "stick": np.array([0.0, 0.0], np.float32), "cstick": np.zeros(2, np.float32)}
            obs = [first]
            for i in range(n):
                act = dict(a)
                if i % 7 < 3:
                    b = a["buttons"].copy(); b[0] = 1; act["buttons"] = b
                if i % 11 < 5:
                    act["stick"] = np.array([1.0 if (i // 11) % 2 == 0 else -1.0, 0.0], np.float32)
                o, r, te, tr, inf = env.step(act)
                obs.append(o.copy())
            return np.array(obs)
        finally:
            env.close()
    t1 = traj(3); t2 = traj(3); t3 = traj(4)
    rec("determinism.first_obs_same_seed", np.array_equal(t1[0], t2[0]), "")
    ndiff = int(np.sum(np.any(t1 != t2, axis=1)))
    first_div = int(np.argmax(np.any(t1 != t2, axis=1))) if ndiff else None
    rec("determinism.trajectory_same_seed", ndiff == 0, f"{ndiff}/{len(t1)} steps differ (first at {first_div}); max abs diff {np.abs(t1 - t2).max():.4g}")
    nd2 = int(np.sum(np.any(t1 != t3, axis=1)))
    rec("determinism.different_seed_differs", nd2 > 0, f"seed 3 vs 4: {nd2}/{len(t1)} steps differ")

    # ---------------- C/D: reset soak: 35 episodes via Duel, scripted attacker, with leak tracking
    class Scripted:
        def __init__(self, stick=(0.0, 0.0), btn=None): self.stick, self.btn, self.resets = stick, btn, 0
        def reset(self): self.resets += 1
        def act(self, st):
            b = np.zeros(12, np.float32)
            if self.btn is not None: b[self.btn] = 1
            return {"buttons": b, "stick": self.stick, "cstick": (0.0, 0.0)}
    pol = Scripted((1.0, 0.0), 0)
    rss0, fd0, grss0 = rss_mb(), nfds(), rss_mb(gpid)
    resets, bad_resets, fr_bad, times = 0, [], [], []
    ts = time.time()
    for ep in range(35):
        d = game.make_duel((pol, duel.CPU(7)), max_steps=60)
        t = time.time()
        try:
            _, info = d.reset(seed=100 + ep)
            rt = time.time() - t
            if not d.at_spawn(d._snap) and info["reset_at_spawn"] is False:
                bad_resets.append((ep, "not at spawn"))
            gf = int(d._snap.game_frame)
            n = 0
            while True:
                r = d.step(); n += 1
                g2 = int(r.frame)
                if g2 - gf != 2: fr_bad.append((ep, n, g2 - gf))
                gf = g2
                if r.terminated or r.truncated: break
            if n != 60 or r.end_reason != "max_steps": bad_resets.append((ep, f"n={n} end={r.end_reason}"))
            times.append(time.time() - t)
        except Exception as e:
            bad_resets.append((ep, f"{type(e).__name__}: {e}"[:200]))
        finally:
            d.close()
        if ep % 5 == 4:
            print(f"  soak ep {ep+1}/35 ok-so-far={not bad_resets} t/ep={np.mean(times):.1f}s rss={rss_mb():.0f}MB game_rss={rss_mb(gpid):.0f}MB fds={nfds()} retries?", flush=True)
    rec("soak.35_episodes", not bad_resets, f"{bad_resets[:5]}; mean {np.mean(times):.1f}s/episode (60 steps); total {time.time()-ts:.0f}s; policy.reset calls {pol.resets}")
    rec("soak.lockstep_exact", not fr_bad, f"{len(fr_bad)} steps not exactly 2 frames {fr_bad[:3]}")
    rec("soak.no_leaks", (rss_mb() - rss0 < 150) and (nfds() - fd0 <= 5) and (rss_mb(gpid) - grss0 < 1500),
        f"py rss {rss0:.0f}->{rss_mb():.0f} MB, fds {fd0}->{nfds()}, game rss {grss0:.0f}->{rss_mb(gpid):.0f} MB; game alive {gpid in game_pids()}")

    # ---------------- H: full 900-step episode length + wall time
    d = game.make_duel((Scripted((0.0, 0.0)), duel.CPU(7)), max_steps=900)
    d.reset(seed=7); g0 = int(d._snap.game_frame); n = 0; tt = time.time()
    while True:
        r = d.step(); n += 1
        if r.terminated or r.truncated: break
    rec("episode.length_900", n == 900 and r.end_reason == "max_steps" and int(r.frame) - g0 == 1800,
        f"{n} steps, {int(r.frame)-g0} frames, end={r.end_reason}, {time.time()-tt:.0f}s wall, scores {[s.as_dict() for s in d.scores]}")
    d.close()
except Exception:
    traceback.print_exc()
    rec("script.crashed", False, traceback.format_exc()[-400:])
finally:
    game.stop()
json.dump(OUT, open("/tmp/sg_logs/live_gym.json", "w"), indent=1)
print("DONE", round(time.time() - t0), "s")
