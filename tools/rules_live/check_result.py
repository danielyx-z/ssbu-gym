"""Check an ``ssbu-arena run --out`` file against the rules and the observer's tally.

    python check_result.py RESULT.json RUN.out [OBSERVED.json]

Recomputes every game's winner and the match totals here (not with ssbu_gym.rules / match), checks the end of each
game (3rd stock or 9000 decisions), the printed per-game lines, and the deaths per player slot against the game's
own stock field.  Exit 0 only if everything agrees.
"""
import json
import sys

r = json.load(open(sys.argv[1]))
text = open(sys.argv[2]).read()
obs = json.load(open(sys.argv[3])) if len(sys.argv) > 3 else None
problems = []


def need(ok, what):
    if not ok:
        problems.append(what)


need(r["format"] == "ssbu-arena-result-v2", f"format {r['format']}")
need(r["complete"] and not r["fatal"] and not r["infra_errors"], f"complete={r['complete']} fatal={r['fatal']} infra={r['infra_errors']}")
need(r["rules"]["standard"] and r["steps_per_episode"] == 9000, "not the standard rules")
need(len(r["episodes"]) == r["episodes_requested"], "games missing")
wins = {"a": 0, "b": 0, "draw": 0}
total = {"a": 0.0, "b": 0.0}
slot_deaths = [0, 0]
for e in r["episodes"]:
    a, b, k = e["a"], e["b"], f"game {e['index'] + 1}"
    for who, x, o in (("a", a, b), ("b", b, a)):
        need(x["stocks_left"] == max(0, 3 - x["deaths"]), f"{k} {who}: stocks_left {x['stocks_left']} deaths {x['deaths']}")
        need(x["kos"] == o["deaths"], f"{k} {who}: kos {x['kos']} != opponent deaths {o['deaths']}")
        want = x["dealt"] - x["taken"] + 500 * (x["kos"] - x["deaths"]) - x.get("fault_penalty", 0)
        need(abs(want - x["score"]) < 1e-6, f"{k} {who}: tiebreak {x['score']} != {want}")
        total[who] += x["score"]
    if e["end_reason"] == "stocks":
        need(0 in (a["stocks_left"], b["stocks_left"]) and e["steps"] <= 9000, f"{k}: stocks end with {a['stocks_left']}/{b['stocks_left']}")
    elif e["end_reason"] == "time":
        need(e["steps"] == 9000 and a["stocks_left"] > 0 and b["stocks_left"] > 0, f"{k}: time end at {e['steps']}")
    else:
        need(False, f"{k}: end_reason {e['end_reason']}")
    if a["stocks_left"] != b["stocks_left"]:
        want = ("a" if a["stocks_left"] > b["stocks_left"] else "b", "stocks")
    elif a["stocks_left"] and round(a["percent"], 1) != round(b["percent"], 1):
        want = ("a" if a["percent"] < b["percent"] else "b", "damage")
    else:
        want = ("draw", "draw")
    need((e["result"], e["decided_by"]) == want, f"{k}: result {e['result']}/{e['decided_by']} != {want}")
    wins[want[0]] += 1
    slot_deaths[e["a_side"]] += a["deaths"]
    slot_deaths[1 - e["a_side"]] += b["deaths"]
    line = next((l for l in text.splitlines() if l.startswith(f"episode {e['index'] + 1}:")), "")
    shown = {"a": "A wins", "b": "B wins", "draw": "draw"}[e["result"]]
    need(shown in line and f"stocks A {a['stocks_left']} B {b['stocks_left']}" in line
         and f"{e['steps']} decisions" in line, f"{k}: printed line disagrees: {line[:160]}")
    print(f"{k}: side {e['a_side'] + 1} seed {e['seed']} {e['end_reason']} {e['steps']} stocks {a['stocks_left']}-{b['stocks_left']} "
          f"%{a['percent']:.1f}-{b['percent']:.1f} -> {e['result']} ({e['decided_by']}) late {e['late']}")
s = r["summary"]
need(s["games"] == {"a": wins["a"], "b": wins["b"], "draws": wins["draw"]}, f"summary games {s['games']} != {wins}")
pa, pb = wins["a"] + 0.5 * wins["draw"], wins["b"] + 0.5 * wins["draw"]
need((s["a"]["points"], s["b"]["points"]) == (pa, pb), f"points {s['a']['points']}/{s['b']['points']} != {pa}/{pb}")
if pa != pb:
    want = ("a" if pa > pb else "b", "games")
elif total["a"] != total["b"]:
    want = ("a" if total["a"] > total["b"] else "b", "tiebreak")
else:
    want = (None, None)
need((s["winner"], s["decided_by"]) == want, f"match winner {s['winner']}/{s['decided_by']} != {want}")
need(abs(s["a"]["score"] - total["a"]) < 1e-6 and abs(s["b"]["score"] - total["b"]) < 1e-6, "tiebreak totals")
if obs is not None:
    need(obs["deaths_by_slot"] == slot_deaths, f"deaths by slot: result {slot_deaths}, game's stock field {obs['deaths_by_slot']}")
    print(f"deaths by player slot: result {slot_deaths}, observer {obs['deaths_by_slot']} ({obs['reads']} reads)")
print(f"match: {wins} winner {s['winner']} ({s['decided_by']})")
print("CHECK:", "PASS" if not problems else "FAIL " + "; ".join(problems))
sys.exit(1 if problems else 0)
