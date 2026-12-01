"""Live check of the restart of a worn-out game (see Game.worn_out): 45 self-destruct games on one Game object,
each with its own Duel from make_duel, as match.play_match makes them.  Without the restart, game 34 ends by
itself and every later reset is refused."""
import sys

from verify_stocks import Idle, SelfDestruct, play_game, raw_stock

from ssbu_gym import launch

game = launch.Game(launch.DUEL_MATCH, speed=4)
restarts, bad, d = [], [], None
logline = game.log
game.log = lambda m: (restarts.append(m) if "restarting the game" in m else None, logline(m))
try:
    game.start()
    for k in range(int(sys.argv[1]) if len(sys.argv) > 1 else 45):
        if d is not None:
            d.close()
        before = len(restarts)
        d = game.make_duel((SelfDestruct(), Idle()))
        g = play_game(d, seed=k + 1, limit_s=420, label=str(k + 1), log=lambda m: None)
        print(f"game {k + 1}: {g.get('end_reason')} {g.get('steps')} stocks {g.get('end_stocks')} raw "
              f"{g.get('raw_stock_start')}->{g.get('raw_stock_end')}{' RESTARTED before it' if len(restarts) > before else ''} "
              f"{g['problems'] or 'ok'}", flush=True)
        if g["problems"]:
            bad.append(k + 1)
        if g["end_reason"] in ("ERROR", "HANG"):
            break
    if d is not None:
        d.close()
finally:
    game.stop()
ok = not bad and len(restarts) == 1
print(f"restarts {len(restarts)}, bad games {bad}")
print("WORN:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
