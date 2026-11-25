"""Starter submission: a hand-written policy in ~30 lines.  Copy this folder and edit.

The environment calls ``reset()`` at the start of each episode and ``act(state)``
once per decision (every 2 game frames).  ``state["self"]`` and
``state["opponent"]`` are dicts (x, y, damage, facing, action_state, ...) and are
relative to *you* whichever side you are on.  Return buttons, stick, cstick.
"""
import numpy as np

STAGE_EDGE = 75.0        # x beyond this is near the ledge
A, B, Y = 0, 1, 3        # button indices: A B X Y L R ZL ZR PLUS MINUS DPAD_L DPAD_R


class Policy:
    def reset(self):
        self.t = 0

    def act(self, state):
        me, foe = state["self"], state["opponent"]
        self.t += 1
        buttons = np.zeros(12, np.float32)
        stick = [0.0, 0.0]
        dx = foe["x"] - me["x"]
        if abs(me["x"]) > STAGE_EDGE or me["y"] < -10:      # off the stage: head back, up-special
            stick = [-float(np.sign(me["x"])), 1.0 if me["y"] < -10 else 0.0]
            buttons[B] = 1.0 if me["y"] < -10 and self.t % 2 else 0.0
        elif abs(dx) > 14:                                   # far: walk toward the opponent
            stick = [float(np.sign(dx)), 0.0]
        else:                                                # close: attack, alternating so it re-triggers
            stick = [float(np.sign(dx)) * 0.3, 0.0]
            buttons[A] = float(self.t % 2)
        return {"buttons": buttons, "stick": stick, "cstick": [0.0, 0.0]}
