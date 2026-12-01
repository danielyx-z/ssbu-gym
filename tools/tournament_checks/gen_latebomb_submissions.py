import json, os, shutil
ROOT="/tmp/adv2"; shutil.rmtree(ROOT, ignore_errors=True); os.makedirs(ROOT)
# bombs that only go off in a real match (step >= 60; the arena validates 50 decisions)
BODY = {
 "raise":  "raise RuntimeError('late bomb')",
 "exit":   "import os; os._exit(7)",
 "hang":   "while True: pass",
 "nan":    "return {'buttons':[float('nan')]*12,'stick':(0,0),'cstick':(0,0)}",
 "shape":  "return {'buttons':[1]*5,'stick':(0,0),'cstick':(0,0)}",
 "slow":   "import time; time.sleep(0.35); return Z",
 "oom":    "x=np.ones(10**10,dtype=np.uint8); return Z",
 "huge":   "return dict(Z, junk='x'*50_000_000)",
 "plus":   "return {'buttons':[0]*8+[1,1,0,0],'stick':(1,0),'cstick':(0,0)}",
}
for name, body in BODY.items():
    d=os.path.join(ROOT,name); os.makedirs(d)
    json.dump({"format":"ssbu-submission-v1","name":"bomb_"+name,"version":"1","entry":"policy:Policy"}, open(d+"/submission.json","w"))
    open(d+"/policy.py","w").write(f'''import numpy as np
Z={{'buttons':[0]*12,'stick':(1,0),'cstick':(0,0)}}
class Policy:
    def reset(self): pass
    def act(self, s):
        if s["step"] >= 60:
            {body}
        return Z
''')
print(sorted(os.listdir(ROOT)))
