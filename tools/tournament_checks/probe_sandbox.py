import sys, time, os, traceback
from ssbu_gym import sandbox, submission
name = sys.argv[1]
states = submission.synthetic_states(8)
t0 = time.time()
try:
    p = sandbox.SandboxedPolicy("/tmp/adv/" + name, call_timeout=float(os.environ.get("CT", "10")))
except Exception as e:
    print(f"[{name}] LOAD FAIL {type(e).__name__}: {str(e)[:200]}  ({time.time()-t0:.1f}s)"); sys.exit(0)
try:
    p.reset()
    for i, st in enumerate(states):
        t = time.time()
        a = p.act(st)
        print(f"[{name}] act {i} ok {str(a)[:100]} {1000*(time.time()-t):.1f}ms")
        if i >= 2: break
except Exception as e:
    print(f"[{name}] ERR {type(e).__name__}: {str(e)[:300]}  ({time.time()-t0:.1f}s)")
finally:
    alive = p.proc.poll() is None
    print(f"[{name}] process alive after: {alive}")
    p.close()
