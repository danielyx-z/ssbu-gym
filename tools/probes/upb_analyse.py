"""List the 32-bit words (per pointed-to array) that differ between before-Up-Special, during/after it in the air, and after landing.

    python upb_analyse.py OUT.pkl
"""
import pickle
import sys

import numpy as np

rows = pickle.load(open(sys.argv[1], "rb"))
UPB, HELPLESS = 478, 16
air_used = [i for i, r in enumerate(rows) if r["state"] in (UPB, HELPLESS) and not r["ground"]]
print("rows", len(rows), "up-special/helpless rows", len(air_used))
if not air_used:
    sys.exit("no up special seen; states: %s" % sorted({r["state"] for r in rows}))
first = air_used[0]
land = next((i for i in range(first, len(rows)) if rows[i]["ground"]), None)
print("first up special at", first, "lands at", land)
# "before": airborne rows before the up special; "used": rows after it still in the air; "after": grounded rows after landing
before = [i for i in range(first) if not rows[i]["ground"] and rows[i]["state"] not in (UPB, HELPLESS)]
used = [i for i in air_used]
after = [i for i in range(land, min(land + 8, len(rows)))] if land else []
print("before", len(before), "used", len(used), "after", len(after))
keys = [k for k in rows[0]["mem"] if rows[first]["mem"] and k in rows[first]["mem"]]
for k in keys:
    def W(i):
        b = rows[i]["mem"].get(k)
        return np.frombuffer(b[:len(b) // 4 * 4], "<u4") if b else None
    B = [W(i) for i in before]; U = [W(i) for i in used]; A = [W(i) for i in after]
    n = min(len(x) for x in B + U + A if x is not None)
    B = np.stack([x[:n] for x in B]); U = np.stack([x[:n] for x in U]); A = np.stack([x[:n] for x in A])
    # a word is a candidate if it is constant before, constant while used, differs between them, and returns after landing
    hits = []
    for w in range(n):
        bv, uv, av = set(B[:, w]), set(U[:, w]), set(A[:, w])
        if len(bv) == 1 and len(uv) == 1 and bv != uv and av == bv:
            hits.append((w * 4, int(next(iter(bv))), int(next(iter(uv)))))
    print(k, "words", n, "candidates", len(hits), [(hex(o), b, u) for o, b, u in hits[:12]])
