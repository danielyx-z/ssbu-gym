"""Read-only observer of the state block while an arena run plays: an independent death tally.

    python observe.py OUT.json        (run inside the game lock, next to ssbu-arena; stop it with SIGTERM)

The arena counts deaths from KO statuses.  This counts them from the game's own ``stock`` field instead (it
drops by one per death; the very first one reads 255 -> 99), per player slot, over the whole run.
"""
import json
import signal
import sys
import time

from ssbu_gym.env.gym_env import RawSnapshotReader
from ssbu_gym.memory import schema

stop = []
signal.signal(signal.SIGTERM, lambda *a: stop.append(1))
reader = RawSnapshotReader(schema.SHM_PATH, timeout=0.2)
deaths, events, changes, prev, pid, reads = [0, 0], [], [], [None, None], None, 0
t0 = time.time()
while not stop:
    try:
        s = reader.read_latest(timeout=0.2)
    except Exception:                                      # noqa: BLE001  (no game yet / between games)
        time.sleep(0.05)
        continue
    reads += 1
    if s.reader_pid != pid:                                # another launch (or a state file left by one): start over
        changes.append({"t": round(time.time() - t0, 2), "new_reader_pid": s.reader_pid, "frame": int(s.game_frame),
                        "stock": [int(f["stock"]) for f in s.fighters[:2]], "fight_on": int(s.fight_on)})
        pid, prev = s.reader_pid, [None, None]
    if s.fight_on:
        for i in (0, 1):
            f = s.fighters[i]
            v = int(f["stock"])
            if prev[i] is not None and v != prev[i]:
                e = {"t": round(time.time() - t0, 2), "reader_pid": s.reader_pid, "slot": i, "frame": int(s.game_frame),
                     "stock": [prev[i], v], "status": int(f["action_state"]), "x": round(float(f["x"]), 1),
                     "y": round(float(f["y"]), 1)}
                changes.append(e)
                if 0 <= v < prev[i]:
                    deaths[i] += 1
                    events.append(e)
            prev[i] = v
    time.sleep(0.001)
json.dump({"deaths_by_slot": deaths, "events": events, "changes": changes, "reads": reads},
          open(sys.argv[1], "w"), indent=1)
