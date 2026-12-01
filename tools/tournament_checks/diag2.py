import warnings, traceback
from ssbu_gym import launch
from gymnasium.utils.env_checker import check_env
game = launch.Game(launch.SOLO_MATCH, speed=4).start(attempts=4)
try:
    env = game.make_env(max_steps=50)
    try:
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            try:
                check_env(env, skip_render_check=True)
                print("gymnasium check_env: PASS")
            except Exception as e:
                print("gymnasium check_env: FAIL", type(e).__name__, str(e)[:600])
            for x in w[:10]: print("  warning:", str(x.message)[:200])
    finally:
        env.close()
except Exception:
    traceback.print_exc()
finally:
    game.stop()
