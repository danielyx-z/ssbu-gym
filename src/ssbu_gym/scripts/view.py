"""SSBU arena view: a debugging HUD for a running match.

    python -m ssbu_gym.scripts.view                  # next to the game window
    python -m ssbu_gym.scripts.view --compact        # narrow, to sit beside the game while recording
    python -m ssbu_gym.scripts.view --mock           # animated fake match, no game needed

What it shows, and why:

* **Map**: the stage (ledges marked), both fighters as capsules in their colours with facing, velocity
  arrows, fading trails, the distance between them, shield bubbles, hit flashes (+damage), and every
  projectile with its owner's colour, a ring of its live hitbox radius, its velocity and its
  ``damage/radius`` label.  The view zooms out by itself when something leaves the stage.
* **Fighter cards**: damage, state (name, id, frame), what condition they are in (air/ground, hitstun,
  shield, actionable, helpless, ledge), jumps left, position/velocity, and a controller overlay (both
  sticks, face buttons, shoulders) of what the pad is sending right now: the quickest way to see that a
  policy's action reaches the game.
* **Episode strip** (when an ``ssbu_gym`` run publishes its status): step / max steps, running score, time
  the policy took per decision against its budget, late decisions, reset retries.
* **Damage graph** and an **event log** (hits with the damage dealt, KOs, projectile spawns, optionally
  every state change).
* **Freshness**: LIVE (new frames), LOCKSTEP (the game waits for the policy between decisions, so the
  frame does not advance; the run is healthy), STALE (nothing for seconds) or NO GAME.

Keys: space pause, T trails, V verbose log, + / - zoom, F follow the fighters, Q quit.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from ssbu_gym import kinds, stages
from ssbu_gym.memory import schema
from ssbu_gym.scripts import live_view as lv

# ---------------------------------------------------------------------------
# palette
# ---------------------------------------------------------------------------
BG0, BG1 = "#0b0f16", "#131b29"          # map background, top to bottom
PANEL = "#111722"
CARD = "#182030"
CARD_EDGE = "#243049"
FG = "#e8eef7"
DIM = "#8794a8"
FAINT = "#4a566b"
GOOD, WARN, BAD = "#4ade80", "#fbbf24", "#f87171"
P_COL = ("#4da3ff", "#ff9a3c")           # player 1 blue, player 2 orange
P_DIM = ("#1d3f66", "#66401a")
NEUTRAL_OBJ = "#b794f4"
FONT = "DejaVu Sans"
MONO = "DejaVu Sans Mono"

KO_STATES = (181, 470)
NOTABLE = ("ATTACK", "SPECIAL", "GUARD", "DAMAGE", "CLIFF", "LEDGE", "CATCH", "THROW", "ESCAPE", "DEAD", "REBIRTH")



def damage_color(dmg: float) -> str:
    """White-green at 0 through yellow to red at 150+."""
    x = max(0.0, min(1.0, dmg / 150.0))
    stops = [(0.0, (232, 238, 247)), (0.35, (250, 204, 21)), (0.7, (251, 113, 60)), (1.0, (239, 68, 68))]
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        if x <= b:
            f = (x - a) / (b - a)
            return "#%02x%02x%02x" % tuple(int(ca[i] + (cb[i] - ca[i]) * f) for i in range(3))
    return "#ef4444"


def character(f: dict, status: dict | None, slot: int) -> str | None:
    """Internal name: the run's status if it says, else the game's fighter kind."""
    if status and status.get("characters") and status["characters"][slot]:
        return str(status["characters"][slot])
    return kinds.fighter_name(int(f.get("kind", -1)))


def fighter_name(f: dict, status: dict | None, slot: int) -> str:
    return (character(f, status, slot) or f"kind {int(f.get('kind', -1))}").upper()


def state_label(f: dict, status: dict | None, slot: int) -> str:
    """``SPECIAL_HI2 (special_hi)``: the game's name of the state and its common group."""
    st = int(f.get("action_state", 0) or 0)
    ch = character(f, status, slot)
    return kinds.status_name(st, ch).upper()


def conditions(f: dict) -> list[tuple[str, str]]:
    """(label, colour) chips for a fighter's current condition."""
    st = int(f.get("action_state", 0) or 0)
    out = [("AIR" if not int(f.get("on_ground", 1)) else "GROUND", DIM)]
    if int(f.get("hitstun", 0)):
        out.append(("HITSTUN", BAD))
    if int(f.get("shield", 0)):
        out.append(("SHIELD", "#60a5fa"))
    if st == 16:
        out.append(("HELPLESS", WARN))
    if 117 <= st <= 124:
        out.append(("LEDGE", "#c084fc"))
    if st in KO_STATES:
        out.append(("KO", BAD))
    if int(f.get("is_on_rebirth", 0)):
        out.append(("REBIRTH", "#c084fc"))
    out.append(("ACTIONABLE", GOOD) if int(f.get("is_actionable", 0)) else ("BUSY", FAINT))
    return out


# ---------------------------------------------------------------------------
# what happened: pure logic, no Tk (tested without a display)
# ---------------------------------------------------------------------------
@dataclass
class Flash:
    slot: int
    amount: float
    born: float


@dataclass
class Analyzer:
    """Turns a stream of frames into events, trails, damage history and counters."""

    trail_len: int = 24
    verbose: bool = False
    log: deque = field(default_factory=lambda: deque(maxlen=14))
    trails: list = field(default_factory=lambda: [deque(maxlen=24), deque(maxlen=24)])
    damage_hist: list = field(default_factory=lambda: [deque(maxlen=900), deque(maxlen=900)])
    flashes: list = field(default_factory=list)
    kos: list = field(default_factory=lambda: [0, 0])
    _last: dict = field(default_factory=dict)
    _seen_obj: set = field(default_factory=set)
    t0: float = field(default_factory=time.monotonic)

    def _say(self, now: float, who: int | None, text: str) -> None:
        self.log.append((now - self.t0, who, text))

    def update(self, model: lv.FrameModel, status: dict | None, now: float) -> None:
        for i, f in enumerate(model.fighters[:2]):
            name = fighter_name(f, status, i)
            dmg = float(f.get("damage", 0) or 0)
            st = int(f.get("action_state", 0) or 0)
            prev_d, prev_st = self._last.get(("d", i)), self._last.get(("st", i))
            if prev_d is not None and dmg - prev_d >= 0.5 and st not in KO_STATES:
                self.flashes.append(Flash(i, dmg - prev_d, now))
                self._say(now, i, f"P{i + 1} {name.title()} takes {dmg - prev_d:.1f}%  ->  {dmg:.1f}%")
            if prev_d is not None and dmg < prev_d - 0.5:
                self._say(now, i, f"P{i + 1} damage reset ({prev_d:.0f}% -> {dmg:.0f}%)")
            if prev_st is not None and prev_st != st:
                ch = character(f, status, i)
                label = kinds.status_name(st, ch).upper()
                if st in KO_STATES and prev_st not in KO_STATES:
                    self.kos[i] += 1
                    self._say(now, i, f"P{i + 1} {name.title()} is KO'd  (deaths {self.kos[i]})")
                elif self.verbose or label.startswith(NOTABLE):
                    self._say(now, i, f"P{i + 1} {kinds.status_name(prev_st, ch).upper()} -> {label}")
            self._last[("d", i)], self._last[("st", i)] = dmg, st
            self.damage_hist[i].append(dmg)
            tr = self.trails[i]
            if not tr or math.hypot(tr[-1][0] - f["x"], tr[-1][1] - f["y"]) > 0.3:
                tr.append((f["x"], f["y"]))
        live = set()
        for o in model.objects:
            if not o.name:
                continue
            key = o.key
            live.add(key)
            if key not in self._seen_obj and (o.hitboxes or True):
                who = o.owner if o.owner in (0, 1) else None
                tip = " ".join(f"{h['damage']:.1f}%/r{h['size']:.1f}" for h in o.hitboxes) or "no hitbox yet"
                self._say(now, who, f"{'P%d' % (o.owner + 1) if who is not None else 'item'} spawns {o.name}  {tip}")
        self._seen_obj = live
        self.flashes = [fl for fl in self.flashes if now - fl.born < 0.9]


# ---------------------------------------------------------------------------
# layout
# ---------------------------------------------------------------------------
def layout(w: int, h: int) -> dict:
    """Rectangles (x0, y0, x1, y1) for the header, map, cards, strip, graph, log, footer."""
    head, foot = 36, 22
    body = (0, head, w, h - foot)
    r: dict = {"header": (0, 0, w, head), "footer": (0, h - foot, w, h), "wide": w >= 1000}
    if r["wide"]:
        side = max(400, min(460, int(w * 0.34)))
        r["map"] = (0, head, w - side, h - foot)
        x0, x1 = w - side + 8, w - 8
        cw = (x1 - x0 - 8) // 2
        y = head + 8
        r["card0"] = (x0, y, x0 + cw, y + 306)
        r["card1"] = (x0 + cw + 8, y, x1, y + 306)
        y += 314
        r["strip"] = (x0, y, x1, y + 64)
        y += 72
        r["graph"] = (x0, y, x1, y + 84)
        y += 92
        r["log"] = (x0, y, x1, h - foot - 8)
    else:                                   # narrow: map on top, cards under it, small log at the bottom
        map_h = max(int((h - head - foot) * 0.36), h - head - foot - 378)   # the map takes what the panels leave
        r["map"] = (0, head, w, head + map_h)
        cw = (w - 24) // 2
        y = head + map_h + 8
        r["card0"] = (8, y, 8 + cw, y + 250)
        r["card1"] = (16 + cw, y, w - 8, y + 250)
        y += 258
        r["strip"] = (8, y, w - 8, y + 54)
        y += 60
        r["graph"] = (8, y, w - 8, y + 46)
        y += 52
        r["log"] = (8, y, w - 8, max(y, h - foot - 6))
    return r


# ---------------------------------------------------------------------------
# status file
# ---------------------------------------------------------------------------
def read_status(path: str, now: float | None = None) -> dict | None:
    """The episode status a run publishes, with ``age`` (seconds since written); None if absent."""
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    doc["age"] = max(0.0, (now if now is not None else time.time()) - float(doc.get("written", 0)))
    return doc


def freshness(model_age_ms: float | None, status: dict | None, ever: bool, seq_changed_ago: float) -> tuple[str, str]:
    """(label, colour): LIVE / LOCKSTEP / STALE / NO GAME."""
    if not ever:
        return "NO GAME", BAD
    if seq_changed_ago < 0.5:
        return "LIVE", GOOD
    if status is not None and status["age"] < 2.0:
        return "LOCKSTEP", WARN
    if seq_changed_ago < 3.0:
        return "IDLE", WARN
    return "STALE", BAD


# ---------------------------------------------------------------------------
# the Tk view
# ---------------------------------------------------------------------------
class View:
    def __init__(self, root, source, *, status_path: str, width: int, height: int,
                 compact: bool = False, fps: float = 30.0, place_adjacent: bool = True, topmost: bool = True,
                 focus: float = 0.0):
        import tkinter as tk
        import tkinter.font as tkfont
        self.tk, self.root, self.source = tk, root, source
        self.status_path = status_path
        self.fps = fps
        self.paused = False
        self.trails_on = True
        self.focus_fixed = float(focus)             # 0 = follow the action
        self.zoom = 1.0
        self.an = lv_analyzer()
        self.model: lv.FrameModel | None = None
        self.status: dict | None = None
        self.status_next = 0.0
        self.ever = False
        self.last_seq, self.seq_changed = None, time.monotonic()
        self.fps_hist: deque = deque(maxlen=30)
        fams = set(tkfont.families())
        self.f_ui = FONT if FONT in fams else "TkDefaultFont"
        self.f_mono = MONO if MONO in fams else "TkFixedFont"
        x = y = None
        if place_adjacent:
            width, height, x, y = lv.adjacent_geometry(root, width, height, 8, min_width=560 if not compact else 480)
        root.title("SSBU arena view")
        geo = f"{int(width)}x{int(height)}" + (f"+{int(x)}+{int(y)}" if x is not None else "")
        root.geometry(geo)
        root.configure(bg=PANEL)
        if topmost:
            try:
                root.attributes("-topmost", True)
            except tk.TclError:
                pass
        self.c = tk.Canvas(root, bg=PANEL, highlightthickness=0)
        self.c.pack(fill="both", expand=True)
        for key, fn in (("<space>", self.toggle_pause), ("t", self.toggle_trails), ("v", self.toggle_verbose),
                        ("plus", lambda e: self.set_zoom(1.25)), ("equal", lambda e: self.set_zoom(1.25)),
                        ("minus", lambda e: self.set_zoom(0.8)), ("f", self.toggle_follow),
                        ("q", lambda e: self.quit()), ("<Escape>", lambda e: self.quit())):
            root.bind(key, fn)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        root.after(50, self.tick)

    # -- input ---------------------------------------------------------
    def toggle_pause(self, _e=None): self.paused = not self.paused
    def toggle_trails(self, _e=None): self.trails_on = not self.trails_on
    def toggle_verbose(self, _e=None): self.an.verbose = not self.an.verbose
    def toggle_follow(self, _e=None): self.focus_fixed = 0.0 if self.focus_fixed else 130.0
    def set_zoom(self, f): self.zoom = max(0.4, min(4.0, self.zoom * f))

    def quit(self, _e=None):
        try:
            self.source.close()
        finally:
            self.root.destroy()

    # -- loop ----------------------------------------------------------
    def tick(self) -> None:
        now = time.monotonic()
        if not self.paused:
            try:
                m = self.source.read()
            except Exception:                                    # noqa: BLE001
                m = None
            if m is not None:
                self.ever = True
                seq = int(m.header.get("seq", -1))
                changed = seq != self.last_seq
                if changed:
                    self.last_seq, self.seq_changed = seq, now
                self.model = m
                if changed or m.objects:
                    self.an.update(m, self.status, now)
            if now >= self.status_next:
                self.status_next = now + 0.1
                self.status = read_status(self.status_path)
            self.draw(now)
        self.root.after(max(1, int(1000 / self.fps)), self.tick)

    # -- primitives ----------------------------------------------------
    def text(self, x, y, s, size=9, colour=FG, anchor="w", bold=False, mono=False):
        self.c.create_text(x, y, text=s, fill=colour, anchor=anchor,
                           font=(self.f_mono if mono else self.f_ui, size, "bold" if bold else "normal"))

    def box(self, r, fill=CARD, edge=CARD_EDGE, radius=8):
        x0, y0, x1, y1 = r
        pts = [x0 + radius, y0, x1 - radius, y0, x1, y0, x1, y0 + radius, x1, y1 - radius, x1, y1,
               x1 - radius, y1, x0 + radius, y1, x0, y1, x0, y1 - radius, x0, y0 + radius, x0, y0]
        self.c.create_polygon(pts, smooth=True, fill=fill, outline=edge)

    def chip(self, x, y, label, colour, size=7):
        wd = 7 * len(label) + 10
        self.c.create_rectangle(x, y - 8, x + wd, y + 8, fill="", outline=colour)
        self.text(x + wd / 2, y, label, size, colour, "center", bold=True)
        return x + wd + 5

    # -- drawing -------------------------------------------------------
    def draw(self, now: float) -> None:
        c = self.c
        c.delete("all")
        W, H = max(300, c.winfo_width()), max(300, c.winfo_height())
        L = layout(W, H)
        m = self.model
        self.draw_map(L["map"], m, now)
        # panels are drawn after the map so the map's overflow is covered
        c.create_rectangle(0, 0, W, L["header"][3], fill=PANEL, outline="")
        c.create_rectangle(0, L["footer"][1], W, H, fill=PANEL, outline="")
        if L["wide"]:
            c.create_rectangle(L["map"][2], L["map"][1], W, L["map"][3], fill=PANEL, outline="")
        else:
            c.create_rectangle(0, L["map"][3], W, L["footer"][1], fill=PANEL, outline="")
        self.draw_header(L["header"], m)
        if m is not None:
            for i in (0, 1):
                if i < len(m.fighters):
                    self.draw_card(L[f"card{i}"], i, m.fighters[i])
            self.draw_projectile_list(L, m)
        self.draw_strip(L["strip"])
        if L["graph"][3] <= L["footer"][1]:
            self.draw_graph(L["graph"])
        if L["log"][3] - L["log"][1] > 40:
            self.draw_log(L["log"])
        self.draw_footer(L["footer"])

    def draw_header(self, r, m):
        x0, y0, x1, y1 = r
        cy = (y0 + y1) / 2
        self.text(12, cy, "SSBU", 12, P_COL[0], bold=True)
        self.text(66, cy, "arena view", 12, FG)
        x = 184
        if m is not None:
            h = m.header
            st = {0: "MENU", 1: "IN MATCH", 2: "RESULTS"}.get(int(h.get("match_state", 0) or 0), "?")
            x = self.chip(x, cy, st, GOOD if st == "IN MATCH" else DIM)
            x = self.chip(x, cy, "FD" if int(h.get("stage_id", 0) or 0) == 3 else f"STAGE {h.get('stage_id')}", DIM)
            self.text(x + 4, cy, f"frame {int(h.get('game_frame', 0) or 0)}", 8, DIM, mono=True)
        label, colour = freshness(None if m is None else m.age_ms, self.status, self.ever,
                                  time.monotonic() - self.seq_changed)
        self.c.create_oval(x1 - 98, cy - 5, x1 - 88, cy + 5, fill=colour, outline="")
        self.text(x1 - 82, cy, label, 9, colour, bold=True)
        self.c.create_line(0, y1 - 1, x1, y1 - 1, fill=CARD_EDGE)

    # map ----------------------------------------------------------------
    def world(self, r, m):
        x0, y0, x1, y1 = r
        w, h = x1 - x0, y1 - y0
        half = self.focus_fixed or 130.0
        if m is not None and not self.focus_fixed:
            for f in m.fighters[:2]:
                half = max(half, abs(f["x"]) + 35)
            for o in m.objects:
                if o.name:
                    half = max(half, min(abs(o.x) + 20, 260))
        half = min(260.0, half) / self.zoom
        scale = w / (2 * half)
        cy = 0.22 * h / scale                       # the floor sits about 72% of the way down
        if m is not None:
            hi = max([f["y"] for f in m.fighters[:2]] + [o.y for o in m.objects if o.name] + [0.0])
            cy = max(cy, hi + 28 - 0.5 * h / scale)  # keep the highest thing in view
            lo = min([f["y"] for f in m.fighters[:2]] + [0.0])
            cy = min(cy, lo - 12 + 0.5 * h / scale) if lo < -20 else cy

        def px(x, y):
            return x0 + w / 2 + x * scale, y0 + h / 2 - (y - cy) * scale
        return px, scale

    def draw_map(self, r, m, now):
        c = self.c
        x0, y0, x1, y1 = r
        bands = 28
        for i in range(bands):                                  # vertical gradient
            f = i / (bands - 1)
            col = "#%02x%02x%02x" % tuple(int(int(BG0[k:k + 2], 16) * (1 - f) + int(BG1[k:k + 2], 16) * f)
                                          for k in (1, 3, 5))
            c.create_rectangle(x0, y0 + (y1 - y0) * i / bands, x1, y0 + (y1 - y0) * (i + 1) / bands + 1,
                               fill=col, outline="")
        px, sc = self.world(r, m)
        # grid + x labels
        for gx in range(-300, 301, 50):
            a, b = px(gx, 400), px(gx, -400)
            c.create_line(a[0], a[1], b[0], b[1], fill="#18212f")
            if x0 < a[0] < x1:
                self.text(a[0], y1 - 8, str(gx), 7, FAINT, "center", mono=True)
        for gy in range(-200, 301, 50):
            a, b = px(-400, gy), px(400, gy)
            c.create_line(a[0], a[1], b[0], b[1], fill="#18212f")
        # blast zone
        if m is not None:
            bl = lv.blast_box(m.header)
            a, b = px(bl[0], bl[2]), px(bl[1], bl[3])
            c.create_rectangle(a[0], a[1], b[0], b[1], outline="#7f2d2d", dash=(6, 4))
        # stage
        stg = stages.stage_info("end")
        if m is None or int(m.header.get("stage_id", 3) or 0) == 3:
            lx = stg["ledge_x"]
            top = px(-lx - 2, 0)
            pts = [px(-lx - 2, 0), px(lx + 2, 0), px(lx - 12, -30), px(-lx + 12, -30)]
            c.create_polygon([v for p in pts for v in p], fill="#1b2433", outline="#3b4a63")
            c.create_line(top[0], top[1], px(lx + 2, 0)[0], top[1], fill="#8aa0c0", width=3)
            for sgn in (-1, 1):                                 # ledges (where a fighter hangs)
                lp = px(sgn * lx, stg["ledge_y"])
                c.create_oval(lp[0] - 4, lp[1] - 4, lp[0] + 4, lp[1] + 4, outline="#c084fc")
            self.text((px(-lx, 0)[0] + px(lx, 0)[0]) / 2, px(0, -18)[1], "FINAL DESTINATION", 8, FAINT, "center")
        if m is None:
            self.text((x0 + x1) / 2, (y0 + y1) / 2, "waiting for the game...", 12, DIM, "center")
            return
        fighters = m.fighters[:2]
        # trails
        if self.trails_on:
            for i, tr in enumerate(self.an.trails):
                if len(tr) > 2:
                    pts = [v for p in tr for v in px(p[0], p[1] + 9)]
                    c.create_line(*pts, fill=P_DIM[i], width=2)
        # distance line
        if len(fighters) == 2:
            a, b = fighters
            pa, pb = px(a["x"], a["y"] + 9), px(b["x"], b["y"] + 9)
            c.create_line(pa[0], pa[1], pb[0], pb[1], fill=FAINT, dash=(2, 4))
            mx, my = (pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2
            self.text(mx, my - 8, f"dx {abs(a['x'] - b['x']):.0f}  dy {b['y'] - a['y']:+.0f}", 7, DIM, "center", mono=True)
        for i, f in enumerate(fighters):
            self.draw_fighter(px, sc, i, f, m)
        for i, f in enumerate(fighters):                        # the fighters' own live hitboxes
            for h in f.get("hitboxes") or []:
                hx, hy = px(h["x"], h["y"])
                hr = max(2.0, h["size"] * sc)
                c.create_oval(hx - hr, hy - hr, hx + hr, hy + hr, outline="#ff5d5d", width=2, fill="#ff5d5d",
                              stipple="gray25")
                c.create_oval(hx - hr, hy - hr, hx + hr, hy + hr, outline=P_COL[i], width=1)
            hb = f.get("hitboxes") or []
            if hb:
                top = max(hb, key=lambda h: h["y"])
                tp = px(top["x"], top["y"] + top["size"])
                self.text(tp[0], tp[1] - 8, f"{max(h['damage'] for h in hb):.1f}%", 8, "#ff8a8a", "center", bold=True)
        for o in m.objects:
            self.draw_object(px, sc, o, r)
        for fl in self.an.flashes:                              # hit flashes
            f = fighters[fl.slot]
            age = now - fl.born
            p = px(f["x"], f["y"] + 9)
            rad = (10 + 40 * age) * 1
            c.create_oval(p[0] - rad, p[1] - rad, p[0] + rad, p[1] + rad, outline="#fde68a", width=2)
            self.text(p[0], p[1] - 34 - 30 * age, f"+{fl.amount:.1f}%", 10, "#fde68a", "center", bold=True)
        # corner: zoom
        self.text(x0 + 10, y0 + 12, f"zoom x{self.zoom:.2f}" + ("  (fixed)" if self.focus_fixed else "  (follows)"), 7, FAINT, mono=True)

    def draw_fighter(self, px, sc, i, f, m):
        c = self.c
        x, y = f["x"], f["y"]
        st = int(f.get("action_state", 0) or 0)
        dead = st in KO_STATES
        col = P_COL[i]
        body_w, body_h = 9.0, 17.0
        a, b = px(x - body_w / 2, y + body_h), px(x + body_w / 2, y)
        face = 1 if f.get("facing", 1) >= 0 else -1
        if int(f.get("shield", 0)):
            cx, cy = px(x, y + 9)
            rr = 13 * sc
            c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, outline="#60a5fa", width=2, fill="#16335a", stipple="gray50")
        edge = BAD if int(f.get("hitstun", 0)) else ("#ffffff" if int(f.get("is_actionable", 0)) else FAINT)
        r = max(3, 3 * sc)
        pts = [a[0] + r, a[1], b[0] - r, a[1], b[0], a[1], b[0], a[1] + r, b[0], b[1] - r, b[0], b[1],
               b[0] - r, b[1], a[0] + r, b[1], a[0], b[1], a[0], b[1] - r, a[0], a[1] + r, a[0], a[1]]
        c.create_polygon(pts, smooth=True, fill=col, outline=edge, width=2, stipple="gray50" if dead else "")
        eye = px(x + face * 2.4, y + 13.5)
        c.create_oval(eye[0] - 2, eye[1] - 2, eye[0] + 2, eye[1] + 2, fill="white", outline="")
        nose = px(x + face * body_w / 2, y + 9)
        c.create_polygon(nose[0], nose[1] - 4, nose[0] + face * 7, nose[1], nose[0], nose[1] + 4, fill="white", outline="")
        # velocity arrow
        vx, vy = f.get("vx", 0) / 60.0, f.get("vy", 0) / 60.0   # per second -> per frame (cosmetic scale)
        if math.hypot(vx, vy) > 0.15:
            s0, s1 = px(x, y + 9), px(x + 12 * vx, y + 9 + 12 * vy)
            c.create_line(s0[0], s0[1], s1[0], s1[1], fill=col, arrow="last", width=2)
        # tag
        tag = px(x, y + body_h + 9)
        name = fighter_name(f, self.status, i)
        self.text(tag[0], tag[1] - 18, f"P{i + 1} {name}", 8, col, "center", bold=True)
        self.text(tag[0], tag[1] - 4, f"{float(f.get('damage', 0)):.1f}%", 11, damage_color(float(f.get("damage", 0))), "center", bold=True)
        badge = lv.state_badge(f)
        self.text(tag[0], tag[1] + 9, badge, 7, DIM, "center")

    def draw_object(self, px, sc, o, rect):
        c = self.c
        cx, cy = px(o.x, o.y)
        col = P_COL[o.owner] if o.owner in (0, 1) else NEUTRAL_OBJ
        r = max(3.0, 1.2 * sc)
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=col, outline="white")
        boxes = [h for h in o.hitboxes if h.get("size", 0) > 0]
        for h in boxes:
            hx, hy = px(h.get("x", o.x), h.get("y", o.y))
            hr = max(r + 1, h["size"] * sc)
            c.create_oval(hx - hr, hy - hr, hx + hr, hy + hr, outline=col, width=2, dash=(5, 3))
        if abs(o.vx) + abs(o.vy) > 0.05:
            e = px(o.x + 10 * o.vx, o.y + 10 * o.vy)
            c.create_line(cx, cy, e[0], e[1], fill=col, arrow="last", width=2)
        label = o.label if o.name else f"p{o.pool}"
        left = cx > rect[2] - 150
        self.text(cx + (-1 if left else 1) * (r + 6), cy - 14, label, 8, col if boxes else DIM, "e" if left else "w", mono=True)

    # cards ----------------------------------------------------------------
    def draw_card(self, r, i, f):
        x0, y0, x1, y1 = r
        col = P_COL[i]
        self.box(r)
        self.c.create_rectangle(x0 + 1, y0 + 10, x0 + 5, y0 + 40, fill=col, outline="")
        name = fighter_name(f, self.status, i)
        self.text(x0 + 14, y0 + 16, f"P{i + 1}  {name}", 10, col, bold=True)
        cpu = int(f.get("is_cpu", 0))
        ptype = (self.status or {}).get("players", [None, None])[i] if self.status else None
        self.chip(x1 - 56, y0 + 16, "CPU" if cpu else (ptype.upper()[:6] if ptype and ptype != "cpu" else "HUMAN"), DIM)
        dmg = float(f.get("damage", 0) or 0)
        item = self.c.create_text(x0 + 14, y0 + 46, text=f"{dmg:.1f}", fill=damage_color(dmg), anchor="w",
                                  font=(self.f_ui, 24, "bold"))
        bb = self.c.bbox(item)
        self.text(bb[2] + 3, y0 + 52, "%", 10, DIM)
        # damage bar (0..200)
        bw = x1 - x0 - 28
        self.c.create_rectangle(x0 + 14, y0 + 66, x0 + 14 + bw, y0 + 70, fill="#0b0f16", outline="")
        self.c.create_rectangle(x0 + 14, y0 + 66, x0 + 14 + bw * min(1.0, dmg / 200.0), y0 + 70, fill=damage_color(dmg), outline="")
        stock = int(f.get("stock", -1))
        deaths = self.an.kos[i]
        self.text(x1 - 12, y0 + 44, f"deaths {deaths}", 8, BAD if deaths else DIM, "e", mono=True)
        if 0 <= stock < 20:
            self.text(x1 - 12, y0 + 57, f"stock {stock}", 8, DIM, "e", mono=True)
        st = int(f.get("action_state", 0) or 0)
        ch = character(f, self.status, i)
        nm = kinds.status_name(st, ch).upper()
        self.text(x0 + 14, y0 + 80, nm[:22], 9, FG, bold=True)
        self.text(x1 - 10, y0 + 80, f"#{st}", 8, DIM, "e", mono=True)
        grp = kinds.status_group(st, ch)
        mot, mf, me = f.get("motion", ""), float(f.get("motion_frame", 0) or 0), float(f.get("motion_end", -1) or -1)
        anim = f"{mot} {mf:.0f}/{me:.0f}" if mot and me > 0 else (mot or f"f{float(f.get('action_frame', 0)):.0f}")
        lag = int(f.get("hitlag", 0) or 0)
        self.text(x0 + 14, y0 + 94, f"{grp}  .  {anim}"[:40], 7, DIM, mono=True)
        if lag:
            self.text(x1 - 10, y0 + 94, f"hitlag {lag}", 7, WARN, "e", mono=True)
        # chips
        x, y = x0 + 14, y0 + 110
        for label, colour in conditions(f):
            if x + 7 * len(label) + 12 > x1 - 6:
                x, y = x0 + 14, y + 19
            x = self.chip(x, y, label, colour)
        # jumps + numbers
        y = y0 + 144
        jumps = int(f.get("jumps_left", 0) or 0)
        self.text(x0 + 14, y, "jumps", 7, DIM)
        for k in range(max(2, jumps)):
            self.c.create_oval(x0 + 52 + k * 13, y - 4, x0 + 60 + k * 13, y + 4, fill=col if k < jumps else "", outline=col)
        slim = (y1 - y0) < 280                        # the narrow layout drops the number rows
        if not slim:
            self.text(x0 + 14, y + 16, f"pos  {f['x']:7.1f} {f['y']:7.1f}", 8, DIM, mono=True)
            self.text(x0 + 14, y + 29, f"vel  {f.get('vx', 0) / 60:7.2f} {f.get('vy', 0) / 60:7.2f} /f", 8, DIM, mono=True)
            self.text(x0 + 14, y + 42, f"blast {float(f.get('dist_to_blast', 0)):6.0f}  face {'R' if f.get('facing', 1) >= 0 else 'L'}", 8, DIM, mono=True)
        else:
            self.text(x1 - 12, y, f"({f['x']:.0f}, {f['y']:.0f})", 8, DIM, "e", mono=True)
        self.draw_pad(x0 + 8, y0 + (156 if slim else 192), x1 - 8, y1 - 6, f, col)

    def draw_pad(self, x0, y0, x1, y1, f, col):
        """Controller overlay: shoulders on top; sticks and face buttons below."""
        c = self.c
        mask = int(f.get("buttons", 0) or 0)
        on = set(schema.buttons_pressed(mask))
        trig = float(f.get("trigger", 0) or 0)
        self.text(x0 + 6, y0 + 6, "PAD", 7, DIM, bold=True)
        pw = (x1 - x0 - 40) / 4
        for k, name in enumerate(("L", "R", "ZL", "ZR")):
            lit = name in on or (name in ("ZL", "ZR") and trig > 0.5)
            xx = x0 + 36 + k * pw
            c.create_rectangle(xx, y0, xx + pw - 4, y0 + 13, fill=col if lit else "#0e1420", outline=col if lit else FAINT)
            self.text(xx + (pw - 4) / 2, y0 + 7, name, 7, "#0b0f16" if lit else DIM, "center", bold=True)
        top = y0 + 20
        rad = min(24, (y1 - top) / 2 - 8)
        cy = top + rad + 2
        for k, (sx, sy, tag) in enumerate(((f.get("stick_x", 0), f.get("stick_y", 0), "stick"),
                                           (f.get("cstick_x", 0), f.get("cstick_y", 0), "c-stick"))):
            cx = x0 + rad + 4 + k * (2 * rad + 8)
            c.create_oval(cx - rad, cy - rad, cx + rad, cy + rad, outline=FAINT, fill="#0e1420")
            c.create_line(cx - rad, cy, cx + rad, cy, fill="#1c2638")
            c.create_line(cx, cy - rad, cx, cy + rad, fill="#1c2638")
            dx, dy = cx + sx * rad * 0.85, cy - sy * rad * 0.85
            active = abs(sx) + abs(sy) > 0.05
            c.create_line(cx, cy, dx, dy, fill=col if active else FAINT)
            c.create_oval(dx - 4, dy - 4, dx + 4, dy + 4, fill=col if active else FAINT, outline="")
            self.text(cx, cy + rad + 8, tag, 6, DIM, "center")
        bx = x0 + 4 * rad + 24 + (x1 - x0 - 4 * rad - 24) / 2
        for name, ddx, ddy in (("X", 0, -14), ("A", 14, 0), ("B", 0, 14), ("Y", -14, 0)):
            lit = name in on
            c.create_oval(bx + ddx - 8, cy + ddy - 8, bx + ddx + 8, cy + ddy + 8, fill=col if lit else "#0e1420",
                          outline=col if lit else FAINT)
            self.text(bx + ddx, cy + ddy, name, 7, "#0b0f16" if lit else DIM, "center", bold=True)

    # strip / graph / log ----------------------------------------------------
    def draw_strip(self, r):
        x0, y0, x1, y1 = r
        self.box(r)
        s = self.status
        if not s or s.get("age", 99) > 30:
            self.text(x0 + 12, (y0 + y1) / 2, "no ssbu_gym run publishing its status (episode strip off)", 8, FAINT)
            return
        w = x1 - x0 - 24
        step, mx = int(s.get("step", 0)), s.get("max_steps")
        self.text(x0 + 12, y0 + 14, "EPISODE", 7, DIM, bold=True)
        if mx:
            self.c.create_rectangle(x0 + 70, y0 + 10, x0 + 70 + w - 58, y0 + 18, fill="#0b0f16", outline="")
            self.c.create_rectangle(x0 + 70, y0 + 10, x0 + 70 + (w - 58) * min(1, step / mx), y0 + 18, fill=P_COL[0], outline="")
        self.text(x1 - 12, y0 + 14, f"{step}/{mx or '-'}", 8, FG, "e", mono=True)
        sc = s.get("scores") or [{}, {}]
        a = sc[0]
        self.text(x0 + 12, y0 + 32, f"P1 dealt {a.get('dealt', 0):.0f}  taken {a.get('taken', 0):.0f}  KOs {a.get('kos', 0)}  deaths {a.get('deaths', 0)}"
                  f"   score {a.get('score', 0):+.0f}", 8, FG, mono=True)
        act = s.get("act_ms") or [0, 0]
        bud = s.get("budget_ms")
        late = s.get("late") or [0, 0]
        t = f"policy ms  P1 {act[0]:.1f}  P2 {act[1]:.1f}" + (f"  (budget {bud:.0f})" if bud else "")
        t += f"   late {late[0]}/{late[1]}"
        if s.get("reset_retries"):
            t += f"   reset retries {s['reset_retries']}"
        if s.get("object_errors"):
            t += f"   object errors {s['object_errors']}"
        slow = bud and max(act) > 0.5 * bud
        self.text(x0 + 12, y0 + 48, t, 8, WARN if slow or any(late) else DIM, mono=True)

    def draw_graph(self, r):
        x0, y0, x1, y1 = r
        self.box(r)
        self.text(x0 + 12, y0 + 12, "DAMAGE", 7, DIM, bold=True)
        hist = self.an.damage_hist
        n = max(len(hist[0]), len(hist[1]), 2)
        top = max(60.0, max([max(h) if h else 0 for h in hist]) * 1.1)
        gx0, gx1, gy0, gy1 = x0 + 12, x1 - 12, y0 + 22, y1 - 8
        for i, h in enumerate(hist):
            if len(h) < 2:
                continue
            pts = []
            for k, v in enumerate(h):
                pts += [gx0 + (gx1 - gx0) * k / max(1, n - 1), gy1 - (gy1 - gy0) * v / top]
            self.c.create_line(*pts, fill=P_COL[i], width=2)
            self.text(x1 - 12 - 62 * (1 - i), y0 + 12, f"P{i + 1} {h[-1]:.0f}%", 7, P_COL[i], "e", mono=True)

    def draw_log(self, r):
        x0, y0, x1, y1 = r
        self.box(r)
        self.text(x0 + 12, y0 + 12, "EVENTS" + ("  (verbose)" if self.an.verbose else ""), 7, DIM, bold=True)
        rows = max(1, int((y1 - y0 - 26) / 15))
        for k, (t, who, text) in enumerate(list(self.an.log)[-rows:][::-1]):
            col = P_COL[who] if who in (0, 1) else DIM
            y = y0 + 28 + k * 15
            self.text(x0 + 12, y, f"{t:6.1f}s", 7, FAINT, mono=True)
            self.text(x0 + 62, y, text[:int((x1 - x0 - 70) / 6.2)], 8, col if k == 0 else FG if who is None else col)

    def draw_projectile_list(self, L, m):
        """Projectile details go in the log area header when there are any (name, owner, hitboxes)."""
        objs = [o for o in m.objects if o.name]
        if not objs:
            return
        x0, y0, x1, y1 = L["log"]
        # a compact overlay at the bottom of the map
        mx0, my0, mx1, my1 = L["map"]
        rows = min(4, len(objs))
        h = 18 * rows + 20
        r = (mx0 + 10, my0 + 26, mx0 + 10 + min(340, mx1 - mx0 - 20), my0 + 26 + h)
        self.box(r, fill="#0f1623", edge=CARD_EDGE)
        self.text(r[0] + 10, r[1] + 11, "PROJECTILES", 7, DIM, bold=True)
        for k, o in enumerate(objs[:rows]):
            y = r[1] + 28 + k * 18
            col = P_COL[o.owner] if o.owner in (0, 1) else NEUTRAL_OBJ
            self.c.create_oval(r[0] + 10, y - 4, r[0] + 18, y + 4, fill=col, outline="")
            hb = "  ".join(f"{h['damage']:.1f}%/r{h['size']:.1f} {h['angle']}deg kb{h['bkb']}" for h in o.hitboxes[:2]) or "no live hitbox"
            self.text(r[0] + 26, y, f"{o.name}  v({o.vx:.1f},{o.vy:.1f})  {hb}", 7, FG if o.hitboxes else DIM, mono=True)

    def draw_footer(self, r):
        x0, y0, x1, y1 = r
        self.text(12, (y0 + y1) / 2, "space pause  .  T trails  .  V verbose events  .  + / - zoom  .  F fixed/follow  .  Q quit", 7, FAINT)


def lv_analyzer() -> Analyzer:
    return Analyzer()


# ---------------------------------------------------------------------------
# mock
# ---------------------------------------------------------------------------
class MockStatus:
    """A fake run status so the strip can be seen without a game."""

    def __init__(self, path: str):
        self.path = path
        self.t0 = time.time()

    def write(self) -> None:
        t = time.time() - self.t0
        doc = {"written": time.time(), "step": int(t * 30) % 900, "max_steps": 900, "frame": int(t * 60),
               "players": ["Policy", "cpu"], "characters": ["mario", "donkey"],
               "scores": [{"dealt": 20 + t, "taken": 12 + t / 2, "kos": 0, "deaths": 0, "score": 8 + t / 2}, {}],
               "late": [0, 0], "act_ms": [0.4 + 0.2 * math.sin(t), 0.0], "budget_ms": 250.0, "reset_retries": 0}
        with open(self.path, "w") as f:
            json.dump(doc, f)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--shm", default=schema.SHM_PATH)
    ap.add_argument("--status", default=os.path.join(os.environ.get("SSBU_LOG_DIR") or "logs", "status.json"))
    ap.add_argument("--mock", action="store_true", help="an animated fake match (no game)")
    ap.add_argument("--compact", action="store_true", help="narrow window (620x720) to sit beside the game")
    ap.add_argument("--width", type=int, default=0)
    ap.add_argument("--height", type=int, default=0)
    ap.add_argument("--focus", type=float, default=0.0, help="fixed half-width of the map in world units (default: follow)")
    ap.add_argument("--fps", type=float, default=30.0)
    ap.add_argument("--no-place-adjacent", action="store_true")
    ap.add_argument("--no-topmost", action="store_true")
    a = ap.parse_args(argv)
    width = a.width or (620 if a.compact else 1280)
    height = a.height or (720 if a.compact else 760)
    status_path = a.status
    mock_status = None
    if a.mock:
        source = lv.MockSource(hz=60.0)
        status_path = "/tmp/ssbu_view_mock_status.json"
        mock_status = MockStatus(status_path)
    else:
        source = lv.ShmSource(a.shm, extra="off", objects="reader")
    import tkinter as tk
    root = tk.Tk()
    view = View(root, source, status_path=status_path, width=width, height=height, compact=a.compact, fps=a.fps,
                place_adjacent=not a.no_place_adjacent, topmost=not a.no_topmost, focus=a.focus)
    if mock_status is not None:
        def pump():
            mock_status.write()
            root.after(100, pump)
        pump()
    try:
        root.mainloop()
    finally:
        try:
            source.close()
        except Exception:                                      # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
