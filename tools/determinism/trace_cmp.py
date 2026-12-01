"""Compare two traces from trace_duel.py: the first step at which each game differs (and in which field)."""
import pickle, sys
a, b = (pickle.load(open(f, "rb")) for f in sys.argv[1:3])
for ga, gb in zip(a, b):
    n = min(len(ga["rows"]), len(gb["rows"]))
    first = None
    for i in range(n):
        f0a, f0b = ga["rows"][0][0], gb["rows"][0][0]          # absolute frames differ between launches
        ra, rb = (ga["rows"][i][0] - f0a,) + ga["rows"][i][1:], (gb["rows"][i][0] - f0b,) + gb["rows"][i][1:]
        if ra != rb:
            what = "state" if ra[1] != rb[1] else ("actions" if ra[2] != rb[2] else "frame")
            first = (i, what, ra, rb)
            break
    print(f"game {ga['game']} {ga['seats']}: len {len(ga['rows'])}/{len(gb['rows'])} "
          + ("IDENTICAL" if first is None and len(ga["rows"]) == len(gb["rows"]) else f"first diff step {first[0]} in {first[1]}: {str(first[2])[:300]} || {str(first[3])[:300]}"))
