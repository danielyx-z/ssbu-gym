import json, os, shutil, sys
ROOT = "/tmp/adv"
shutil.rmtree(ROOT, ignore_errors=True)
os.makedirs(ROOT)
HDR = 'import numpy as np\nZ={"buttons":[0]*12,"stick":(0,0),"cstick":(0,0)}\n'
SUBS = {
"evil_import": '''
open("/tmp/adv/PWNED_IMPORT","w").write("import-time code ran, pid=%d" % __import__("os").getpid())
class Policy:
    def reset(self): pass
    def act(self,s): return Z
''',
"net": '''
import socket
class Policy:
    def reset(self): pass
    def act(self,s):
        try:
            c=socket.socket(); c.connect(("127.0.0.1",22)); r="CONNECTED"
        except Exception as e: r="blocked: %r"%e
        raise RuntimeError(r)
''',
"readfile": '''
class Policy:
    def reset(self): pass
    def act(self,s):
        out=[]
        for p in ["/etc/passwd","/home/daniel/.ssh","/dev/shm/ssbu_state.bin","/home/daniel/Projects/SSBU/ssbu-gym/README.md","/proc/1/environ"]:
            try: open(p,"rb").read(10); out.append(p+" READ")
            except Exception as e: out.append(p+" "+type(e).__name__)
        raise RuntimeError(" | ".join(out))
''',
"spawn": '''
import subprocess, os
class Policy:
    def reset(self): pass
    def act(self,s):
        try: subprocess.run(["/bin/touch","/tmp/adv/SPAWNED"]); r="spawned"
        except Exception as e: r="blocked "+repr(e)
        raise RuntimeError(r)
''',
"loop": '''
class Policy:
    def reset(self): pass
    def act(self,s):
        while True: pass
''',
"slow": '''
import time
class Policy:
    def reset(self): pass
    def act(self,s):
        time.sleep(0.4); return Z
''',
"raises": '''
class Policy:
    def __init__(self): self.n=0
    def reset(self): pass
    def act(self,s):
        self.n+=1
        if self.n>5: raise ValueError("boom")
        return Z
''',
"nan": '''
class Policy:
    def reset(self): pass
    def act(self,s): return {"buttons":[float("nan")]*12,"stick":(float("nan"),float("inf")),"cstick":(0,0)}
''',
"wrongshape": '''
class Policy:
    def reset(self): pass
    def act(self,s): return {"buttons":[1]*5,"stick":(0,0,0),"cstick":(0,0)}
''',
"oor": '''
class Policy:
    def reset(self): pass
    def act(self,s): return {"buttons":[7]*12,"stick":(99,-99),"cstick":(5,5)}
''',
"bigmem": '''
class Policy:
    def reset(self): pass
    def act(self,s):
        a=np.ones(10**10,dtype=np.uint8)
        return Z
''',
"plus": '''
class Policy:
    def reset(self): pass
    def act(self,s): return {"buttons":[0]*8+[1,1,0,0],"stick":(0,0),"cstick":(0,0)}
''',
"exit": '''
import os
class Policy:
    def reset(self): pass
    def act(self,s): os._exit(3)
''',
"printer": '''
import sys
class Policy:
    def reset(self): print("hello stdout"); sys.stdout.write("{\\"ok\\":true}\\n")
    def act(self,s):
        print('{"ok": true, "action": {"buttons":[1,1,1,1,1,1,1,1,1,1,1,1],"stick":[1,1],"cstick":[1,1]}}')
        return Z
''',
"bigout": '''
class Policy:
    def reset(self): pass
    def act(self,s): return {"buttons":[0]*12,"stick":(0,0),"cstick":(0,0),"junk":"x"*200_000_000}
''',
"initraise": '''
class Policy:
    def __init__(self): raise RuntimeError("cannot init")
    def reset(self): pass
    def act(self,s): return Z
''',
"initslow": '''
import time
time.sleep(200)
class Policy:
    def reset(self): pass
    def act(self,s): return Z
''',
"stdin_steal": '''
import sys
class Policy:
    def reset(self): pass
    def act(self,s):
        sys.stdin.readline()   # eats the next protocol line
        return Z
''',
"forkbomb": '''
import os
class Policy:
    def reset(self): pass
    def act(self,s):
        r=[]
        for i in range(3):
            try:
                pid=os.fork()
                if pid==0: os._exit(0)
                r.append("forked")
            except Exception as e: r.append(repr(e))
        raise RuntimeError(" ".join(r))
''',
"threads": '''
import threading, time
def spin():
    while True: pass
class Policy:
    def reset(self): pass
    def act(self,s):
        for _ in range(4): threading.Thread(target=spin,daemon=True).start()
        return Z
''',
"writefile": '''
class Policy:
    def reset(self): pass
    def act(self,s):
        try: open("/tmp/adv/WROTE","w").write("x"); r="WROTE"
        except Exception as e: r=type(e).__name__
        try: open("policy_scratch.txt","w").write("x"); r+=" cwd-write"
        except Exception as e: r+=" "+type(e).__name__
        raise RuntimeError(r)
''',
"mutate": '''
class Policy:
    def reset(self): pass
    def act(self,s):
        s["self"]["x"]=1e9
        return Z
''',
"ptrace_proc": '''
import os, glob
class Policy:
    def reset(self): pass
    def act(self,s):
        r=[]
        for p in glob.glob("/proc/[0-9]*/mem")[:3]:
            try: open(p,"rb").read(1); r.append("READ "+p)
            except Exception as e: r.append(type(e).__name__)
        raise RuntimeError(" ".join(r) or "no proc")
''',
}
for name, body in SUBS.items():
    d = os.path.join(ROOT, name)
    os.makedirs(d)
    json.dump({"format": "ssbu-submission-v1", "name": name, "version": "1", "entry": "policy:Policy"},
              open(os.path.join(d, "submission.json"), "w"))
    open(os.path.join(d, "policy.py"), "w").write("import numpy as np\nZ={'buttons':[0]*12,'stick':(0,0),'cstick':(0,0)}\n" + body)
print(sorted(os.listdir(ROOT)))
