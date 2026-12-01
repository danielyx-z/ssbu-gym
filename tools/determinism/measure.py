"""Measure how reproducible a lockstep reset is (runs the real game: only inside the shared game lock).

For one match type (``--mode duel``: two human pads, both scripted; ``--mode solo``: pad 1 scripted vs the CPU)
it launches the game, then repeats::

    reset(seed=S)  ->  record F frames with a fixed scripted input  ->  a "disturbance" episode
                                                                        (other seed, random input, random length)

Recorded per reset: the raw snapshot of both fighters (all 32 fields) for every frame (frame_skip 1), the frame
number, the runtime's state hash, and a memory dump (fighter entry, battle object, module accessor, every module
and every object those point to, the fighter record, the RNG table and the static RNG words) at the first
observation.  ``--launches 2`` starts the game a second time and records a few more resets (fresh launch vs
rematch).  Everything goes to ``<out>/<tag>.npz`` (+ a JSON summary); ``analyse.py`` prints the comparison.

    python measure.py --mode duel --resets 20 --frames 120 --out /tmp/det_logs/m1
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import time
import traceback

import numpy as np

from ssbu_gym import launch, duel
from ssbu_gym.env import gym_action
from ssbu_gym.env.gym_env import SSBUGymEnv
from ssbu_gym.memory.memapi import ProcessMemory, guest_image_base

G = 0x7100000000
FM_INSTANCE = 0x52b84f8          # lib::Singleton<app::FighterManager>::instance_
RNG_TABLE_PTR = 0x52c25b0        # ***ptr = the game's table of xorshift128 generators (20 bytes each)
RNG_STATIC = 0x52381a0           # the 4 words rl_set_seed writes (0x52381c0) and their neighbours
MATCH_SEED = 0x530d380
SEED_HOLDER_PTR = 0x52c2760      # **ptr + 248 = the seed the game's table seeding (0x1342830 / 0x13454b0) uses
CTL = "/dev/shm/ssbu_control.bin"


def pattern(side: int, t: int) -> dict:
    """The fixed scripted input for frame t (deterministic; differs between the sides)."""
    b = np.zeros(12, np.int8)
    k = 7 + 3 * side
    b[0] = (t // 8) % 3 == 0 and t > 20             # A, held in bursts
    b[2] = (t % 29) == 0 and t > 0                   # X: jump now and then
    sx = float(np.sin(t / k)) if t > 10 else 0.0
    return {"buttons": b, "stick": (sx, 0.0), "cstick": (0.0, 0.0)}


def random_action(rng) -> dict:
    b = (rng.random(12) < 0.12).astype(np.int8)
    b[8] = 0                                          # never PLUS
    return {"buttons": b, "stick": tuple(rng.uniform(-1, 1, 2)), "cstick": (0.0, 0.0)}


class Dumper:
    """Reads fighter / AI / RNG structures straight out of the parked game."""

    def __init__(self, pid: int, cpu_side: int | None):
        self.mem = ProcessMemory(pid)
        self.base = guest_image_base(pid)
        self.cpu_side = cpu_side

    def ga(self, off: int) -> int:
        return self.base + off

    def _mapped_rw(self, regions, a: int) -> bool:
        if a < 0x10000 or a & 7:
            return False
        for r in regions:
            if r.start <= a < r.end:
                return "rw" in r.perms
        return False

    ai_candidates: list[int] | None = None

    def find_ai(self, log=print) -> list[int]:
        """Scan writable anonymous memory for app::FighterAI objects (layout read off the app::ai_system /
        app::analyst lua bindings, AI = *(lua_State - 8)): +0x160 int32 entry index (0/1), +0x168 / +0x170
        pointers, +0xc64 mode and +0xc68 previous mode (small ints).  Done once per launch."""
        m = self.mem
        m.refresh_maps()
        found = []
        t0 = time.time()
        scanned = 0
        for r in m.regions:
            if "rw" not in r.perms or r.path not in ("", "[heap]") or r.size > (1 << 31) or r.size < 0x1000:
                continue
            step = 64 << 20
            for lo in range(r.start, r.end, step):
                hi = min(r.end, lo + step + 0x1000)
                data = m.read(lo, hi - lo)
                if not data:
                    continue
                scanned += len(data)
                a = np.frombuffer(data[: len(data) // 8 * 8], "<u4")
                n = len(a) - 0xd00 // 4
                if n <= 0:
                    continue
                idx = np.arange(0, n, 2)                           # 8-aligned
                c = (a[idx + 0x160 // 4] <= 1)
                c &= (a[idx + 0xc64 // 4] < 64) & (a[idx + 0xc68 // 4] < 64)
                for off in (0x168, 0x170):
                    lo32, hi32 = a[idx + off // 4], a[idx + off // 4 + 1]
                    c &= (lo32 & 7) == 0
                    c &= (hi32 > 0) & (hi32 < 0x10000)
                f = np.frombuffer(data[: len(data) // 8 * 8], "<f4")
                c &= (np.abs(f[idx + 0xc30 // 4]) <= 1.5) & (np.abs(f[idx + 0xc34 // 4]) <= 1.5)
                for i in idx[c][:20000]:
                    found.append(lo + int(i) * 4)
        found = sorted(set(found))
        # strong filter: app::ai::status_kind returns [AI + 0x168] + 44, the fighter's own status kind
        statuses = set()
        mgr = m.u64(m.u64(self.ga(FM_INSTANCE)) or 0) or 0
        for i in (0, 1):
            entry = m.u64(mgr + 0x20 + 8 * i) if mgr else 0
            obj = m.u64(entry + 0x4160) if entry else 0
            acc = m.u64(obj + 0x20) if obj else 0
            st = m.u64(acc + 0x40) if acc else 0
            if st:
                statuses.add((i, m.i32(st + 0x98)))
        good = []
        for a in found:
            p = m.u64(a + 0x168)
            idx_ = m.i32(a + 0x160)
            sk = m.i32(p + 44) if p else None
            if sk is not None and (idx_, sk) in statuses:
                good.append(a)
        log(f"AI scan: {len(found)} raw candidates, {len(good)} whose [+0x168]+44 is their fighter's status "
            f"{sorted(statuses)}, {scanned / 1e6:.0f} MB in {time.time() - t0:.1f}s: {[hex(g) for g in good[:20]]}")
        self.ai_candidates = good[:50]
        return self.ai_candidates

    def dump(self) -> dict:
        m = self.mem
        m.refresh_maps()
        regions = m.regions
        out: dict[str, bytes] = {}
        ptrs: dict[str, int] = {}
        for k, a in enumerate(self.ai_candidates or []):
            d = m.read(a, 0xd00)
            if d is not None:
                out[f"ai@{a:x}"] = d
                ptrs[f"ai@{a:x}"] = a
                for off in (0x168, 0x170):
                    q = struct.unpack_from("<Q", d, off)[0]
                    dd = m.read(q, 0x400) if q else None
                    if dd is not None:
                        out[f"ai@{a:x}+{off:x}"] = dd
                        ptrs[f"ai@{a:x}+{off:x}"] = q

        def grab(name: str, addr: int, size: int) -> bytes | None:
            data = m.read(addr, size) if addr else None
            if data is not None:
                out[name] = data
                ptrs[name] = addr
            return data

        p = m.u64(self.ga(RNG_TABLE_PTR)) or 0
        p2 = m.u64(p) if p else 0
        tbl = m.u64(p2) if p2 else 0
        grab("rng_table", tbl, 0x100)
        grab("rng_static", self.ga(RNG_STATIC), 0x40)
        grab("match_seed", self.ga(MATCH_SEED), 0x10)
        q = m.u64(self.ga(SEED_HOLDER_PTR)) or 0          # the struct whose +248 seeds the generator table
        grab("seed_holder", m.u64(q) if q else 0, 0x200)
        mgr = m.u64(m.u64(self.ga(FM_INSTANCE)) or 0) or 0
        grab("fm_impl", mgr, 0x200)
        for i in (0, 1):
            entry = m.u64(mgr + 0x20 + 8 * i) if mgr else 0
            if not entry:
                continue
            tops = {}
            tops[f"f{i}.entry"] = (entry, 0x4200)
            obj = m.u64(entry + 0x4160) or 0
            acc = m.u64(obj + 0x20) if obj else 0
            rec = m.u64(entry + 0xf8) or 0
            if obj:
                tops[f"f{i}.obj"] = (obj, 0x1000)
            if acc:
                tops[f"f{i}.acc"] = (acc, 0x200)
            if rec:
                tops[f"f{i}.rec"] = (rec, 0x400)
            seen = set()
            level2 = []
            for name, (addr, size) in tops.items():
                data = grab(name, addr, size)
                if data is None:
                    continue
                seen.add(addr)
                for off in range(0, len(data) - 7, 8):
                    q = struct.unpack_from("<Q", data, off)[0]
                    if q not in seen and self._mapped_rw(regions, q):
                        seen.add(q)
                        level2.append((f"{name}+{off:x}", q))
            level3 = []
            for name, addr in level2[:1500]:
                data = grab(name, addr, 0x400)
                if data is None or i != self.cpu_side and self.cpu_side is not None:
                    continue
                for off in range(0, len(data) - 7, 8):
                    q = struct.unpack_from("<Q", data, off)[0]
                    if q not in seen and self._mapped_rw(regions, q):
                        seen.add(q)
                        level3.append((f"{name}>{off:x}", q))
            for name, addr in level3[:3000]:
                grab(name, addr, 0x200)
        return {"data": out, "addr": ptrs}


def ctl_hash() -> tuple[int, int]:
    try:
        with open(CTL, "rb") as f:
            b = f.read(80)
        return struct.unpack_from("<I", b, 24)[0], struct.unpack_from("<I", b, 28)[0]
    except OSError:
        return -1, -1


def run_launch(args, launch_no: int, results: dict, log) -> None:
    solo = args.mode == "solo"
    match = launch.solo_match(cpu_level=args.cpu) if solo else launch.DUEL_MATCH
    extra = {}
    for kv in args.env:
        k, _, v = kv.partition("=")
        extra[k] = v
    game = launch.Game(match, speed=4, log_dir=os.path.join(args.out, f"gamelog_{args.mode}_{launch_no}"),
                       extra_env=extra)
    game.start(attempts=3, menu_timeout=90)
    try:
        env = SSBUGymEnv(max_steps=10_000, reward_mode="none", frame_skip=1, reset_timeout=30.0,
                         **duel.duel_env_kwargs())
        env.enable_lockstep(seed=args.seed)
        if args.settle is not None:
            env.reset_settle_frames = args.settle
        pid = launch.game_pids()[0]
        dumper = Dumper(pid, 1 if solo else None)
        pads = game.pads
        human = (0,) if solo else (0, 1)
        neutral = gym_action.neutral_action()

        def release():
            for s in (0, 1):
                pads.neutral(s, connected=(s in human))
            pads.write()

        def act(t: int, rng=None):
            for s in human:
                a = random_action(rng) if rng is not None else pattern(s, t)
                pads.set(s, **duel.canonical_to_pad(a))
            pads.write()

        n_rec = args.resets if launch_no == 0 else args.resets_second
        plan = []
        for r in range(n_rec):
            seed = args.seed2 if (args.seed2 is not None and r % 5 == 4) else args.seed
            plan.append(seed)
        for r, seed in enumerate(plan):
            release()
            _, info = env.reset(seed=seed)
            snap = env.last_snapshot
            frames = [snap.raw.copy()]
            gframes = [int(snap.game_frame)]
            hashes = [ctl_hash()]
            if args.dump and dumper.ai_candidates is None:
                try:
                    dumper.find_ai(log)
                except Exception:                       # noqa: BLE001
                    log("AI scan failed:\n" + traceback.format_exc())
                    dumper.ai_candidates = []
            dumps = [dumper.dump()] if args.dump else []
            for t in range(args.frames):
                act(t)
                env.step(neutral)
                snap = env.last_snapshot
                frames.append(snap.raw.copy())
                gframes.append(int(snap.game_frame))
                hashes.append(ctl_hash())
                if args.dump and t + 1 in args.dump_at:
                    dumps.append(dumper.dump())
            key = f"L{launch_no}R{r}"
            results[key] = {"seed": seed, "launch": launch_no, "raw": np.stack(frames), "frames": gframes,
                            "hash": hashes, "advanced": info.get("reset_frames_advanced"), "dumps": dumps}
            log(f"{key} seed {seed}: reset frame {gframes[0]}, advanced {info.get('reset_frames_advanced')}, "
                f"p1 x {frames[0][0][4] if frames[0].shape[1] > 4 else '?'}, hash0 {hashes[0][1]:08x}")
            # disturbance: an unrelated episode of random length with random input
            if args.disturb:
                rng = np.random.default_rng(1000 + 31 * r + launch_no)
                release()
                env.reset(seed=7000 + r)
                for t in range(int(rng.integers(20, 150))):
                    act(t, rng)
                    env.step(neutral)
        release()
        env.close()
    finally:
        game.stop()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("duel", "solo"), required=True)
    ap.add_argument("--resets", type=int, default=20)
    ap.add_argument("--resets-second", type=int, default=4)
    ap.add_argument("--launches", type=int, default=2)
    ap.add_argument("--frames", type=int, default=120)
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--seed2", type=int, default=None, help="every 5th recorded reset uses this seed instead")
    ap.add_argument("--cpu", type=int, default=7)
    ap.add_argument("--no-disturb", dest="disturb", action="store_false")
    ap.add_argument("--no-dump", dest="dump", action="store_false")
    ap.add_argument("--dump-at", type=lambda s: [int(x) for x in s.split(",") if x], default=[1, 30])
    ap.add_argument("--env", action="append", default=[], help="extra game env K=V")
    ap.add_argument("--settle", type=int, default=None, help="env.reset_settle_frames (0 = a single reset)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", default=None)
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    tag = args.tag or args.mode
    logf = open(os.path.join(args.out, f"{tag}.log"), "a")

    def log(msg):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    log(f"measure {vars(args)}")
    results: dict = {}
    rc = 0
    for L in range(args.launches):
        try:
            run_launch(args, L, results, log)
        except Exception:                               # noqa: BLE001
            log("launch %d failed:\n%s" % (L, traceback.format_exc()))
            rc = 1
    # save: raw arrays + dumps (pickled dicts of bytes)
    import pickle
    with open(os.path.join(args.out, f"{tag}.pkl"), "wb") as f:
        pickle.dump({"args": vars(args), "results": results}, f, protocol=4)
    log(f"saved {len(results)} resets to {os.path.join(args.out, tag + '.pkl')}")
    try:
        from analyse import analyse                      # same folder
        print(analyse(os.path.join(args.out, f"{tag}.pkl")))
    except Exception:                                   # noqa: BLE001
        log("analysis failed:\n" + traceback.format_exc())
    return rc


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.exit(main())
