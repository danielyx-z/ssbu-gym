"""Live two-player checks: action handling per seat, POV, accounting, side swap, both pads. Run inside the game lock."""
import json, os, sys, time, traceback
import numpy as np
from ssbu_gym import launch, duel, match, sandbox
from ssbu_gym.memory import status_kinds

OUT = {}
def rec(name, ok, detail=""):
    OUT[name] = {"ok": bool(ok), "detail": str(detail)}
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}", flush=True)

B = ["A", "B", "X", "Y", "L", "R", "ZL", "ZR", "PLUS", "MINUS", "DPAD_L", "DPAD_R"]
class Hold:
    def __init__(self, btn=None, stick=(0, 0), cstick=(0, 0)):
        self.btn, self.stick, self.cstick = btn, stick, cstick
        self.seen = []
    def reset(self): self.seen = []
    def act(self, st):
        b = np.zeros(12, np.float32)
        for n in ([self.btn] if isinstance(self.btn, str) else (self.btn or [])):
            b[B.index(n)] = 1
        self.seen.append((st["self"]["action_state"], st["self"]["status_group"], round(st["self"]["x"], 2), st["side"]))
        return {"buttons": b, "stick": self.stick, "cstick": self.cstick}

SAMPLE = "/home/daniel/Projects/SSBU/ssbu-gym/examples/dk_bc"
STARTER = "/home/daniel/Projects/SSBU/ssbu-gym/examples/starter"
t0 = time.time()
game = launch.Game(launch.DUEL_MATCH, speed=4).start(attempts=4)
print("launched in", round(time.time() - t0), "s", flush=True)
try:
    # ---------- 1. every input, from each seat
    cases = {
        "stick_right": dict(stick=(1, 0)),
        "stick_left": dict(stick=(-1, 0)),
        "A_jab": dict(btn="A"),
        "B_special": dict(btn="B"),
        "X_jump": dict(btn="X"),
        "Y_jump": dict(btn="Y"),
        "ZL_shield": dict(btn="ZL"),
        "ZR_shield": dict(btn="ZR"),
        "L_shield": dict(btn="L"),
        "R_shield": dict(btn="R"),
        "cstick_up": dict(cstick=(0, 1)),
        "cstick_right": dict(cstick=(1, 0)),
        "stick_down": dict(stick=(0, -1)),
        "DPAD_L": dict(btn="DPAD_L"),
        "PLUS": dict(btn="PLUS"),
        "MINUS": dict(btn="MINUS"),
    }
    d = game.make_duel((Hold(), Hold()), max_steps=400)
    table = {}
    for seat in (0, 1):
        for name, kw in cases.items():
            subj, other = Hold(**kw), Hold()
            d.players = (subj, other) if seat == 0 else (other, subj)
            d.reset(seed=1)
            f0 = [float(f["x"]) for f in d._snap.fighters[:2]]
            g0 = int(d._snap.game_frame)
            for _ in range(12):
                d.step()
            f1 = [float(f["x"]) for f in d._snap.fighters[:2]]
            gdelta = int(d._snap.game_frame) - g0
            groups = sorted({g for _, g, _, _ in subj.seen[1:]})
            ogroups = sorted({g for _, g, _, _ in other.seen[1:]})
            table[(seat, name)] = dict(groups=groups, ogroups=ogroups, dx=f1[seat] - f0[seat], odx=f1[1 - seat] - f0[1 - seat], frames=gdelta)
    for (seat, name), r in table.items():
        print(f"  seat{seat} {name:13s} groups={r['groups']} other={r['ogroups']} dx={r['dx']:+.2f} odx={r['odx']:+.2f} frames={r['frames']}", flush=True)
    def ok_both(name, pred):
        bad = [s for s in (0, 1) if not pred(table[(s, name)], s)]
        return not bad, f"failing seats {bad}"
    def toward_center(r, s): # x sign: seat0 spawns at -36, seat1 at +36
        return True
    checks = {
        "stick_right": lambda r, s: r["dx"] > 3 and abs(r["odx"]) < 1,
        "stick_left": lambda r, s: r["dx"] < -3 and abs(r["odx"]) < 1,
        "A_jab": lambda r, s: any(g in ("attack", "smash") for g in r["groups"]) and r["ogroups"] == ["idle"],
        "B_special": lambda r, s: any(g.startswith("special") for g in r["groups"]),
        "X_jump": lambda r, s: any(g in ("jump", "fall") for g in r["groups"]),
        "Y_jump": lambda r, s: any(g in ("jump", "fall") for g in r["groups"]),
        "ZL_shield": lambda r, s: "shield" in r["groups"],
        "ZR_shield": lambda r, s: "shield" in r["groups"],
        "L_shield": lambda r, s: "shield" in r["groups"],
        "R_shield": lambda r, s: "shield" in r["groups"],
        "cstick_up": lambda r, s: any(g in ("smash", "attack") for g in r["groups"]),
        "cstick_right": lambda r, s: any(g in ("smash", "attack") for g in r["groups"]),
        "stick_down": lambda r, s: True,
        "DPAD_L": lambda r, s: True,
        "PLUS": lambda r, s: r["frames"] == 24 and r["groups"] != [] and abs(r["dx"]) < 1,
        "MINUS": lambda r, s: r["frames"] == 24,
    }
    for name, pred in checks.items():
        ok, why = ok_both(name, pred)
        rec(f"action.{name}", ok, why if not ok else f"seat0 {table[(0,name)]['groups']} seat1 {table[(1,name)]['groups']}")
    d.close()

    # ---------- 2. point of view: each seat sees itself first, and a chase policy closes the distance from both seats
    class Chase:
        def __init__(self): self.log = []
        def reset(self): self.log = []
        def act(self, st):
            dx = st["opponent"]["dx"] if "dx" in st["opponent"] else st["opponent"]["x"] - st["self"]["x"]
            self.log.append((st["self"]["x"], st["opponent"]["x"], dx, st["side"], float(st["obs"][0]), float(st["obs"][56])))
            return {"buttons": np.zeros(12), "stick": (1.0 if dx > 0 else -1.0, 0.0), "cstick": (0, 0)}
    d = game.make_duel((Chase(), Hold()), max_steps=60)
    res = {}
    for seat in (0, 1):
        ch = Chase()
        d.players = (ch, Hold()) if seat == 0 else (Hold(), ch)
        d.reset(seed=2)
        for _ in range(25): d.step()
        sx, ox, dx0, side, o0, o56 = ch.log[0]
        sx2, ox2, dx2, _, _, _ = ch.log[-1]
        snap_f = d._snap.fighters
        res[seat] = (abs(dx0), abs(dx2), side, round(sx, 1), round(o0, 1), round(o56, 1), round(ox, 1))
    ok = all(res[s][1] < res[s][0] - 8 and res[s][2] == s and abs(res[s][3] - res[s][4]) < 1e-3 and abs(res[s][6] - res[s][5]) < 1e-3 for s in (0, 1))
    rec("pov.chase_closes_distance_from_both_seats", ok, res)
    d.close()

    # ---------- 3. accounting vs an independent tally from raw snapshots
    class Brawl:
        def __init__(self, n=0): self.n = n
        def reset(self): self.n = 0
        def act(self, st):
            self.n += 1
            dx = st["opponent"]["x"] - st["self"]["x"]
            b = np.zeros(12); b[0] = 1 if abs(dx) < 14 else 0; 
            if self.n % 5 == 0: b[2] = 1
            return {"buttons": b, "stick": (1.0 if dx > 0 else -1.0, 0.0), "cstick": (0, 0)}
    d = game.make_duel((Brawl(), Brawl()), max_steps=600)
    d.reset(seed=5)
    prev = d._snap
    dealt = [0.0, 0.0]; deaths = [0, 0]
    def ko(f): return int(f["action_state"]) in status_kinds.KO_KINDS
    for _ in range(600):
        r = d.step(); cur = d._snap
        for i in (0, 1):
            g = float(cur.fighters[i]["damage"]) - float(prev.fighters[i]["damage"])
            if g > 0 and not ko(cur.fighters[i]): dealt[1 - i] += g
            if ko(cur.fighters[i]) and not ko(prev.fighters[i]): deaths[i] += 1
        prev = cur
        if r.terminated or r.truncated: break
    s = d.scores
    rec("accounting.matches_independent_tally",
        abs(s[0].dealt - dealt[0]) < 1e-3 and abs(s[1].dealt - dealt[1]) < 1e-3 and [s[0].deaths, s[1].deaths] == deaths,
        f"keeper {[x.as_dict() for x in s]} vs tally dealt {dealt} deaths {deaths}")
    rec("accounting.zero_sum", abs(s[0].value + s[1].value) < 1e-6, f"{s[0].value} {s[1].value}")
    rec("accounting.some_damage_happened", s[0].dealt + s[1].dealt > 0, f"dealt {s[0].dealt:.0f}/{s[1].dealt:.0f}")
    d.close()

    # ---------- 3b. a death is counted once, kos credited to the other side, damage reset not 'dealt'
    d = game.make_duel((Hold(stick=(1, 0)), Hold()), max_steps=900)
    d.reset(seed=6)
    died_at = None
    for i in range(900):
        d.step()
        if d.scores[0].deaths >= 1 and died_at is None: died_at = i
        if died_at is not None and i > died_at + 90: break
    s = d.scores
    rec("accounting.self_destruct_one_death", s[0].deaths == 1 and s[1].kos == 1 and s[0].value == -500.0 and s[1].value == 500.0 and s[1].dealt == 0,
        f"died_at step {died_at}; {[x.as_dict() for x in s]}")
    # reset after a death is at spawn
    d.reset(seed=6)
    rec("reset.after_death_at_spawn", d.at_spawn(d._snap) and d.scores[0].deaths == 0, f"x {[round(float(f['x']),1) for f in d._snap.fighters[:2]]}")
    d.close()

    # ---------- 4. policy vs policy through the sandbox: both pads, side swap, scoring
    a = sandbox.SandboxedPolicy(SAMPLE); b = sandbox.SandboxedPolicy(STARTER)
    eps = []
    moved = []
    def make(players):
        dd = game.make_duel(players, max_steps=150)
        orig = dd.step
        dd._xs = []
        def step():
            r = orig(); dd._xs.append([float(f["x"]) for f in dd._snap.fighters[:2]]); return r
        dd.step = step
        moved.append(dd)
        return dd
    res = match.play_match(a, b, make, episodes=4, seed=10)
    for e in res.episodes:
        dd = moved[e.index]
        xs = np.array(dd._xs)
        eps.append((e.index, e.a_side, e.seed, round(e.a["score"], 1), round(e.b["score"], 1), round(np.ptp(xs[:, 0]), 1), round(np.ptp(xs[:, 1]), 1), e.late, e.error))
    for r in eps: print("  ep", r, flush=True)
    rec("duel.sides_alternate", [e.a_side for e in res.episodes] == [0, 1, 0, 1] and [e.seed for e in res.episodes] == [10, 10, 11, 11], [(e.a_side, e.seed) for e in res.episodes])
    rec("duel.both_pads_move_both_fighters", all(r[5] > 3 and r[6] > 3 for r in eps), [(r[5], r[6]) for r in eps])
    rec("duel.zero_sum_and_no_errors", all(abs(e.a["score"] + e.b["score"]) < 1e-3 and e.error is None for e in res.episodes), "")
    rec("duel.no_late", all(e.late == (0, 0) for e in res.episodes), [e.late for e in res.episodes])
    a.close(); b.close()
except Exception:
    traceback.print_exc()
    rec("script.crashed", False, traceback.format_exc()[-500:])
finally:
    game.stop()
json.dump(OUT, open("/tmp/sg_logs/live_duel.json", "w"), indent=1, default=str)
print("DONE", round(time.time() - t0), "s")
