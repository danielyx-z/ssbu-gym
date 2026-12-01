"""Live check of the 3-stock / 5-minute rules on the real game (run inside the game lock, see run.sh).

    python verify_stocks.py --mode duel|solo [--match STRING] [--plan sd,idle_sd,full,...] --out DIR

Plays consecutive games with ``launch.Game(...).make_duel`` (one Duel per game, as ``match.play_match`` does) and
checks, per game:

* start: both fighters at their spawn points with 3 stocks each (the states the policies get);
* every death (a KO-status transition) takes exactly one stock from that fighter and none from the other;
* the game ends on the decision of the 3rd death (``end_reason == "stocks"``) or after 9000 decisions on the clock
  (``"time"``); ``"game_end"`` = the game ended the fight itself (its own timer / stock count) and is reported;
* the next reset gives 3 stocks each, at spawn (checked again after the last game);
* no game hangs (each one is limited to ``--game-seconds`` of wall clock).

Policies: ``sd`` runs off the nearest edge and fast-falls (loses 3 stocks in ~25 s of game time), ``idle``
stands still.  Plan entries: ``sd`` (player 1 SDs; player 2 idle or the CPU), ``idle_sd`` (player 2 SDs; duel
only), ``full`` (both idle: the full clock; against the CPU player 1 idles).
It prints a table and writes ``DIR/<mode>.json``.  It never kills anything itself; the Game stops its own game.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sys
import time
import traceback

from ssbu_gym import duel, launch, rules


class Idle:
    def reset(self):
        pass

    def act(self, state):
        return {"buttons": [0] * 12, "stick": (0.0, 0.0), "cstick": (0.0, 0.0)}


class SelfDestruct:
    """Walk off one side and fast-fall when airborne (never jumps or grabs).

    The side is picked once per game, away from the opponent's spawn (which player spawns on which side differs
    between launches, and running into an idle opponent stalls both at the ledge: seen 2026-12-01).  Not picked
    again each step: that makes the policy oscillate at x ~ 0 after a respawn at the stage centre (also seen).
    """

    def reset(self):
        self.side = None

    def act(self, state):
        me = state["self"]
        if self.side is None:
            self.side = -1.0 if state["opponent"]["x"] > me["x"] else 1.0
        if int(me.get("on_ground", 0)) == 1:
            return {"buttons": [0] * 12, "stick": (self.side, 0.0), "cstick": (0.0, 0.0)}
        return {"buttons": [0] * 12, "stick": (0.4 * self.side, -1.0), "cstick": (0.0, 0.0)}


class GameHang(Exception):
    pass


def _alarm(signum, frame):
    raise GameHang("game wall-clock limit reached")


def raw_stock(snap, i):
    try:
        return int(snap.fighters[i].get("stock", -99))
    except Exception:                                      # noqa: BLE001
        return -99


def play_game(d, seed, limit_s, label, log):
    """One game on Duel ``d``; returns a dict of what happened."""
    g = {"label": label, "seed": seed, "deaths": [], "problems": []}
    t0 = time.monotonic()
    signal.alarm(int(limit_s))
    try:
        states, info = d.reset(seed=seed)
        snap = d._snap
        g["reset_at_spawn"] = bool(info.get("reset_at_spawn"))
        g["reset_attempts"] = info.get("reset_attempts")
        g["start_xy"] = [(round(float(f["x"]), 1), round(float(f["y"]), 1)) for f in snap.fighters[:2]]
        g["start_frame"] = int(snap.game_frame)
        g["raw_stock_start"] = [raw_stock(snap, 0), raw_stock(snap, 1)]
        policy_states = [s for s in states if s is not None]
        g["start_stocks"] = [d.scores[0].stocks_left, d.scores[1].stocks_left]
        g["start_state_stocks"] = [(s["self"]["stocks_left"], s["opponent"]["stocks_left"]) for s in policy_states]
        g["start_time_left"] = [s["time_left"] for s in policy_states]
        if g["start_stocks"] != [3, 3] or any(p != (3, 3) for p in g["start_state_stocks"]):
            g["problems"].append(f"start stocks {g['start_stocks']} / states {g['start_state_stocks']}")
        g["start_percent"] = [round(float(f["damage"]), 1) for f in snap.fighters[:2]]
        g["start_state_percent"] = [(s["self"]["damage"], s["opponent"]["damage"], s["score"]["percent"],
                                     s["score"]["deaths"], s["score"]["kos"]) for s in policy_states]
        if any(g["start_percent"]) or any(any(v) for v in g["start_state_percent"]):
            g["problems"].append(f"damage / score not reset: {g['start_percent']} {g['start_state_percent']}")
        if any(t != d.env.max_steps for t in g["start_time_left"]):
            g["problems"].append(f"time_left at start {g['start_time_left']}")
        if not g["reset_at_spawn"]:
            g["problems"].append(f"reset not at spawn: {g['start_xy']}")
        prev = list(g["start_stocks"])
        fight_off_seen = None
        while True:
            r = d.step()
            snap = d._snap
            now = [d.scores[0].stocks_left, d.scores[1].stocks_left]
            if d.steps_taken in (10, 20, 30, 40, 60, 100, 200, 300) or d.steps_taken % 1000 == 0:
                # where the fighters are and which stick the game says they got (evidence if a policy stalls)
                g.setdefault("trace", []).append([d.steps_taken] + [
                    [round(float(f["x"]), 1), round(float(f["y"]), 1), int(f["action_state"]),
                     round(float(f.get("stick_x", 0)), 2), round(float(f.get("stick_y", 0)), 2)]
                    for f in snap.fighters[:2]])
            if now != prev:
                lost = [prev[i] - now[i] for i in (0, 1)]
                ev = {"step": d.steps_taken, "frame": int(snap.game_frame), "stocks": now, "lost": lost,
                      "raw_stock": [raw_stock(snap, 0), raw_stock(snap, 1)],
                      "fight_on": int(getattr(snap, "fight_on", -1)) if hasattr(snap, "fight_on") else None}
                g["deaths"].append(ev)
                if sorted(lost) != [0, 1] and lost != [1, 1]:
                    g["problems"].append(f"stock change {prev} -> {now} at step {d.steps_taken}")
                log(f"  [{label}] step {d.steps_taken}: stocks {prev} -> {now} (raw stock field {ev['raw_stock']})")
                prev = now
            if fight_off_seen is None and hasattr(snap, "fight_on") and int(snap.fight_on) == 0:
                fight_off_seen = d.steps_taken
            if r.terminated or r.truncated:
                g["end_reason"] = r.end_reason
                break
        g["steps"] = d.steps_taken
        end_states = [s for s in d._states() if s is not None]
        g["end_time_left"] = [s["time_left"] for s in end_states]
        g["end_state_stocks"] = [(s["self"]["stocks_left"], s["opponent"]["stocks_left"]) for s in end_states]
        if any(t != d.env.max_steps - d.steps_taken for t in g["end_time_left"]):
            g["problems"].append(f"time_left at the end {g['end_time_left']} after {d.steps_taken} decisions")
        want = [(d.scores[i].stocks_left, d.scores[1 - i].stocks_left) for i in range(2) if d.players[i].__class__ is not duel.CPU]
        if g["end_state_stocks"] != want:
            g["problems"].append(f"state stocks at the end {g['end_state_stocks']} != {want}")
        g["end_frame"] = int(snap.game_frame)
        g["frames_played"] = g["end_frame"] - g["start_frame"]
        g["end_stocks"] = prev
        g["end_percent"] = [round(d.scores[0].percent, 1), round(d.scores[1].percent, 1)]
        g["raw_stock_end"] = [raw_stock(snap, 0), raw_stock(snap, 1)]
        g["fight_off_step"] = fight_off_seen
        w, how = d.outcome()
        g["winner"] = None if w is None else f"P{w + 1}"
        g["decided_by"] = how
        third = [e["step"] for e in g["deaths"] if 0 in e["stocks"]]
        if g["end_reason"] == rules.END_STOCKS:
            if not third or third[0] != g["steps"]:
                g["problems"].append(f"ended on stocks at {g['steps']} but the 3rd death was at {third}")
        elif g["end_reason"] == rules.END_TIME:
            if g["steps"] != d.env.max_steps:
                g["problems"].append(f"clock end at {g['steps']} != {d.env.max_steps}")
        else:
            g["problems"].append(f"ended by {g['end_reason']} at step {g['steps']} (stocks {prev})")
    except GameHang as exc:
        g["end_reason"] = "HANG"
        g["problems"].append(str(exc))
    except Exception as exc:                               # noqa: BLE001
        g["end_reason"] = "ERROR"
        g["problems"].append(f"{type(exc).__name__}: {exc}"[:400])
        g["traceback"] = traceback.format_exc()[-2000:]
    finally:
        signal.alarm(0)
    g["wall_s"] = round(time.monotonic() - t0, 1)
    return g


def final_reset_check(d, limit_s):
    signal.alarm(int(limit_s))
    try:
        states, info = d.reset(seed=99)
        s = [x for x in states if x is not None][0]
        return {"at_spawn": bool(info.get("reset_at_spawn")),
                "stocks": [d.scores[0].stocks_left, d.scores[1].stocks_left],
                "state_stocks": (s["self"]["stocks_left"], s["opponent"]["stocks_left"]),
                "xy": [(round(float(f["x"]), 1), round(float(f["y"]), 1)) for f in d._snap.fighters[:2]]}
    except Exception as exc:                               # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"[:400]}
    finally:
        signal.alarm(0)


def game_log_lines(log_dir):
    try:
        text = open(os.path.join(log_dir, "game.log"), errors="ignore").read()
    except OSError:
        return []
    keep = ("debug match: stock", "debug match: time", "debug match: fight", "debug reset: refused",
            "debug reset: result mode")
    lines = [l[:220] for l in text.splitlines() if l.startswith(keep)]
    return lines[:6] + (["..."] if len(lines) > 12 else []) + lines[-6:] if len(lines) > 12 else lines


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["duel", "solo"], required=True)
    ap.add_argument("--match", help="match string (default launch.DUEL_MATCH / SOLO_MATCH)")
    ap.add_argument("--tag", default="")
    ap.add_argument("--plan", default="sd,idle_sd,sd,full,full")
    ap.add_argument("--max-steps", type=int, default=rules.GAME_STEPS)
    ap.add_argument("--game-seconds", type=float, default=420.0)
    ap.add_argument("--out", default="/tmp/rules_logs")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    tag = a.tag or a.mode
    log_dir = os.path.join(a.out, f"game_{tag}")
    signal.signal(signal.SIGALRM, _alarm)

    def log(msg):
        print(msg, flush=True)

    m = a.match or (launch.DUEL_MATCH if a.mode == "duel" else launch.solo_match(7))
    log(f"== {tag}: {m}  max_steps {a.max_steps}  plan {a.plan}")
    report = {"tag": tag, "mode": a.mode, "match": m, "max_steps": a.max_steps, "games": []}
    game = launch.Game(m, speed=4, log_dir=log_dir, log=log)
    t0 = time.monotonic()
    try:
        game.start()
        report["startup_s"] = round(time.monotonic() - t0, 1)
        sd, idle1, idle2 = SelfDestruct(), Idle(), Idle()
        sd2 = SelfDestruct()
        d = None
        for k, item in enumerate(a.plan.split(",")):
            if a.mode == "solo":
                players = ((sd if item == "sd" else idle1), duel.CPU(7))
            else:
                players = {"sd": (sd, idle2), "idle_sd": (idle1, sd2), "full": (idle1, idle2)}[item]
            if d is not None:
                d.close()
            d = game.make_duel(players, max_steps=a.max_steps)
            g = play_game(d, seed=k + 1, limit_s=a.game_seconds, label=f"{k + 1}:{item}", log=log)
            report["games"].append(g)
            log(f"game {k + 1} ({item}): end {g.get('end_reason')} after {g.get('steps')} decisions "
                f"({g.get('frames_played')} frames, {g['wall_s']} s), stocks {g.get('end_stocks')}, winner "
                f"{g.get('winner')} ({g.get('decided_by')}), problems {g['problems']}")
            if g.get("trace") and item != "full" and (not g["deaths"] or g["deaths"][0]["step"] > 150):
                log(f"  [{g['label']}] SLOW self-destruct; trace [step, p1 x y status stick, p2 ...]: {g['trace'][:10]}")
            if g["end_reason"] in ("HANG", "ERROR"):
                break
        if d is not None:
            report["final_reset"] = final_reset_check(d, a.game_seconds)
            log(f"final reset: {report['final_reset']}")
            d.close()
    except Exception as exc:                               # noqa: BLE001
        report["fatal"] = f"{type(exc).__name__}: {exc}"[:500]
        log("FATAL " + report["fatal"])
        log(traceback.format_exc()[-2000:])
    finally:
        try:
            game.stop()
        except Exception:                                  # noqa: BLE001
            pass
    report["game_log"] = game_log_lines(log_dir)
    json.dump(report, open(os.path.join(a.out, f"{tag}.json"), "w"), indent=1, default=str)

    # the table
    log(f"\n{'game':<12}{'end':<10}{'steps':>6}{'frames':>7}{'wall':>7}  {'start':<7}{'deaths (step:stocks)':<44}"
        f"{'end':<6}{'%':<12}{'winner':<12}{'spawn':<6}{'raw stock s/e':<16}problems")
    for g in report["games"]:
        deaths = " ".join(f"{e['step']}:{e['stocks'][0]}{e['stocks'][1]}" for e in g["deaths"])
        log(f"{g['label']:<12}{str(g.get('end_reason')):<10}{str(g.get('steps')):>6}{str(g.get('frames_played')):>7}"
            f"{g['wall_s']:>7}  {''.join(map(str, g.get('start_stocks', []))):<7}{deaths[:43]:<44}"
            f"{''.join(map(str, g.get('end_stocks', []))):<6}{str(g.get('end_percent')):<12}"
            f"{str(g.get('winner')) + '/' + str(g.get('decided_by')):<12}{str(g.get('reset_at_spawn')):<6}"
            f"{str(g.get('raw_stock_start')) + str(g.get('raw_stock_end')):<16}{'; '.join(g['problems']) or 'ok'}")
    fr = report.get("final_reset", {})
    ok = (not report.get("fatal") and len(report["games"]) == len(a.plan.split(","))
          and all(not g["problems"] for g in report["games"])
          and fr.get("stocks") == [3, 3] and fr.get("at_spawn"))
    log(f"final reset: {fr}")
    for l in report["game_log"]:
        log("game.log| " + l)
    log(f"RESULT {tag}: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
