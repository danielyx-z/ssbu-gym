"""Compare the resets recorded by measure.py: which fields differ between resets with the same seed, from which
frame, by how much; and which memory words differ at the first observation.

    python analyse.py /tmp/det_logs/m1/duel.pkl [--mem]
"""
from __future__ import annotations

import pickle
import struct
import sys
from collections import defaultdict

import numpy as np

from ssbu_gym.memory import schema

NAMES = schema.FIELD_NAMES
SKIP = {"raw_flags", "pad", "entry_id", "kind", "stock"}     # stock: not a count on this build, and not in the observation


def _compare(ref, other):
    """Per (fighter, field): first differing frame and max |diff| (NaN-safe), over the common length."""
    n = min(len(ref), len(other))
    a, b = ref[:n], other[:n]
    out = {}
    for i in range(a.shape[1]):
        for j, name in enumerate(NAMES):
            if name in SKIP:
                continue
            d = np.abs(a[:, i, j] - b[:, i, j])
            d[np.isnan(d)] = np.inf
            nz = np.nonzero(d)[0]
            if len(nz):
                out[(i, name)] = (int(nz[0]), float(d.max()), float(d[0]))
    return out


def analyse(path: str, mem: bool = True, max_words: int = 60) -> str:
    doc = pickle.load(open(path, "rb"))
    res = doc["results"]
    lines = [f"== {path}: {len(res)} recorded resets, args {doc['args']}"]
    by_seed = defaultdict(list)
    for k, r in res.items():
        by_seed[r["seed"]].append(k)
    for seed, keys in by_seed.items():
        keys0 = [k for k in keys if res[k]["launch"] == 0]
        keys1 = [k for k in keys if res[k]["launch"] != 0]
        if len(keys) < 2:
            continue
        ref = keys0[1] if len(keys0) > 1 else keys[0]      # R0 is the first reset after the menu walk: compare to R1
        lines.append(f"-- seed {seed}: reference {ref}; {len(keys0)} resets in launch 0, {len(keys1)} in later launches")
        agg = defaultdict(list)
        identical = []
        first_any = []
        for k in keys:
            if k == ref:
                continue
            c = _compare(res[ref]["raw"], res[k]["raw"])
            if not c:
                identical.append(k)
                first_any.append(None)
                continue
            first_any.append(min(v[0] for v in c.values()))
            for key, v in c.items():
                agg[key].append((k,) + v)
        lines.append(f"   bit-identical trajectories vs {ref}: {len(identical)}/{len(keys) - 1} {identical}")
        lines.append(f"   first differing frame per reset: {dict(zip([k for k in keys if k != ref], first_any))}")
        h = {k: res[k]["hash"][0][1] for k in keys}
        lines.append(f"   state hash at the first obs: {len(set(h.values()))} distinct over {len(h)} resets")
        adv = {k: res[k]["advanced"] for k in keys}
        lines.append(f"   frames advanced inside reset: {sorted(set(adv.values()), key=str)}")
        if agg:
            lines.append("   fighter field              n_resets  earliest  median_first  max|d|      max|d| at frame 0")
            for (i, name), lst in sorted(agg.items(), key=lambda kv: (min(x[1] for x in kv[1]), kv[0])):
                firsts = [x[1] for x in lst]
                lines.append(f"   P{i + 1} {name:22s} {len(lst):8d} {min(firsts):9d} {int(np.median(firsts)):13d}  "
                             f"{max(x[2] for x in lst):10.3g}  {max(x[3] for x in lst):10.3g}")
        if mem:
            lines += _mem_diff(res, keys0 if len(keys0) > 2 else keys, max_words)
    # different seeds: does the CPU behave differently?
    seeds = list(by_seed)
    if len(seeds) > 1:
        a, b = by_seed[seeds[0]][1], by_seed[seeds[1]][0]
        c = _compare(res[a]["raw"], res[b]["raw"])
        firsts = sorted({v[0] for v in c.values()}) if c else []
        lines.append(f"-- seed {seeds[0]} ({a}) vs seed {seeds[1]} ({b}): "
                     f"{'identical' if not c else 'differ from frame %d; fields %s' % (firsts[0], sorted({f'P{k[0]+1}.{k[1]}' for k in c}))}")
    return "\n".join(lines)


def _mem_diff(res, keys, max_words):
    """Words that differ at the first observation between resets of the same seed (same launch)."""
    out = []
    dumps = [res[k]["dumps"][0] for k in keys if res[k]["dumps"]]
    if len(dumps) < 2:
        return out
    for idx in range(len(res[keys[0]]["dumps"])):
        ds = [res[k]["dumps"][idx] for k in keys if len(res[k]["dumps"]) > idx]
        common = set(ds[0]["data"])
        for d in ds[1:]:
            common &= set(d["data"])
        moved = [n for n in common if len({d["addr"][n] for d in ds}) > 1]
        rows = []
        for name in sorted(common):
            if name in moved:
                continue
            arrs = [d["data"][name] for d in ds]
            n = min(len(a) for a in arrs) // 4 * 4
            words = np.stack([np.frombuffer(a[:n], "<u4") for a in arrs])
            diff = np.nonzero((words != words[0]).any(axis=0))[0]
            for w in diff:
                vals = words[:, w]
                fl = [struct.unpack("<f", struct.pack("<I", int(v)))[0] for v in vals[:4]]
                rows.append((name, int(w) * 4, len(set(vals.tolist())), [f"{int(v):08x}" for v in vals[:4]],
                             [f"{x:.4g}" for x in fl]))
        out.append(f"   memory, dump #{idx} ({len(ds)} resets): {len(common)} regions, {len(moved)} moved between resets, "
                   f"{len(rows)} differing words in {len({r[0] for r in rows})} regions")
        per_region = defaultdict(int)
        for r in rows:
            per_region[r[0]] += 1
        top = sorted(per_region.items(), key=lambda kv: -kv[1])[:40]
        out.append("     regions (differing words): " + ", ".join(f"{n}:{c}" for n, c in top))
        for r in rows[:max_words]:
            out.append(f"     {r[0]:28s} +{r[1]:04x}  {r[2]} values  {' '.join(r[3])}  as f32 {' '.join(r[4])}")
        if len(rows) > max_words:
            out.append(f"     ... {len(rows) - max_words} more")
        if moved:
            out.append(f"     moved regions (other address per reset): {sorted(moved)[:30]}")
    return out


if __name__ == "__main__":
    print(analyse(sys.argv[1], mem="--no-mem" not in sys.argv, max_words=int(dict(
        a.split("=") for a in sys.argv[2:] if a.startswith("--words=")).get("--words", 60))))
