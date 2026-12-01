"""Live check of Game.restart: one Game object restarted RESTARTS times in one process, a self-destruct game before
and after each (as after a worn-out game, see launch.Game.worn_out)."""
import sys
import time

from verify_stocks import Idle, SelfDestruct, play_game

from ssbu_gym import launch

N = int(sys.argv[1]) if len(sys.argv) > 1 else 3
game = launch.Game(launch.DUEL_MATCH, speed=4)
ok = True
try:
    game.start()
    for k in range(N + 1):
        if k:
            t = time.monotonic()
            game.restart()
            print(f"restart {k}: {time.monotonic() - t:.0f} s", flush=True)
        d = game.make_duel((SelfDestruct(), Idle()))
        g = play_game(d, seed=k + 1, limit_s=200, label=str(k), log=lambda m: None)
        d.close()
        print(f"game after restart {k}: {g.get('end_reason')} {g.get('steps')} stocks {g.get('end_stocks')} "
              f"raw {g.get('raw_stock_start')} {g['problems'] or 'ok'}", flush=True)
        ok = ok and not g["problems"]
finally:
    game.stop()
print("RESTART:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
