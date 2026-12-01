"""Compare the trials of probe_reset.py: per phase, the first frame and fields that differ between any trial and
trial 0 (raw fighter fields, then the status / motion module words).

    python analyse_probe.py /tmp/det_logs/p1/duel_m7.pkl
"""
from __future__ import annotations

import pickle
import sys

import numpy as np

from ssbu_gym.memory import schema

NAMES = schema.FIELD_NAMES
KEEP = [j for j, n in enumerate(NAMES) if n not in ("raw_flags", "pad", "entry_id", "kind", "stock")]


def first_diff(x, y):
    n = min(len(x), len(y))
    for t in range(n):
        a, b = x[t]["raw"][:, KEEP], y[t]["raw"][:, KEEP]
        d = (a != b) & ~(np.isnan(a) & np.isnan(b))
        if d.any():
            return t, [f"P{i + 1}.{NAMES[KEEP[j]]}={a[i, j]:.6g}/{b[i, j]:.6g}" for i, j in zip(*np.nonzero(d))]
    return None


def main() -> None:
    doc = pickle.load(open(sys.argv[1], "rb"))
    trials = doc["trials"]
    ai, af, st = NAMES.index("action_state"), NAMES.index("action_frame"), NAMES.index("on_ground")
    for ph in ("a", "b"):
        print(f"== phase {ph}")
        for k, tr in enumerate(trials):
            rec = tr[ph]
            # status timeline: (frame index, status P1, status P2) at every change
            tl, last = [], None
            for t, r in enumerate(rec[:101]):
                s = (int(r["raw"][0, ai]), int(r["raw"][1, ai]))
                if s != last:
                    tl.append((t,) + s)
                    last = s
            fd = first_diff(trials[0][ph], rec) if k else None
            print(f" trial {k}: af0=({rec[0]['raw'][0, af]:g},{rec[0]['raw'][1, af]:g}) status {tl[:8]}")
            if k:
                print(f"    vs trial 0: " + ("IDENTICAL (raw fields)" if fd is None else f"frame {fd[0]} {fd[1][:8]}"))
        for mod in ("status", "motion"):
            for i in (0, 1):
                for t in (0, 10, min(len(trials[0][ph]) - 1, 100)):
                    w = np.stack([np.frombuffer(tr[ph][t]["mod"][i][mod], "<u4") for tr in trials])
                    off = np.nonzero((w != w[0]).any(axis=0))[0]
                    print(f" {mod} P{i + 1} frame {t}: {len(off)} words differ: "
                          + " ".join(f"{o * 4:x}" for o in off[:24]))


if __name__ == "__main__":
    main()
