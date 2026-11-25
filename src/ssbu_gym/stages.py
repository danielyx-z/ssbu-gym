"""What is known about the stage a match is played on.

Only ``end`` (the Final Destination layout, no platforms) is used by the launcher.
Numbers are world coordinates, the same as the fighters' ``x`` / ``y``.  The ledge
position is where a fighter hangs (measured live: x = +-83.6, y = -27.44); the
blast zones come from the game each frame (``state["blast"]``).
"""
from __future__ import annotations

STAGES: dict[str, dict] = {
    "end": {
        "name": "end",
        "floor_y": 0.0,
        "ledge_x": 83.6,            # a fighter hanging from the left ledge is at -83.6, the right at +83.6
        "ledge_y": -27.44,
        "spawn_x": 36.0,            # the two fighters start at +-36
        "platforms": [],            # no platforms on this stage
        "hazards": False,
    },
}


def stage_info(name: str | None) -> dict:
    """A copy of the stage description, or ``{"name": name}`` when it is not known."""
    s = STAGES.get(name or "")
    return dict(s, platforms=list(s["platforms"])) if s else {"name": name}
