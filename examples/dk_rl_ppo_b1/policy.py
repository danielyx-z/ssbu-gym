"""Sample submission: Donkey Kong recurrent policy (behaviour cloning), numpy only.

The weights are the project's first behavioural clone of recorded Donkey Kong play
(no reinforcement learning on top), so it is a modest player: it moves, attacks and
recovers like the recordings, and loses to the level-7 CPU more often than not.  It is
a starting point to beat, not a strong opponent.  It is a small GRU over the last 8
decisions plus the previous action, with one softmax over 136 observed action
combinations and a "repeat the previous action" token.

This file is also the reference for the policy interface:

* ``Policy()`` takes no arguments and loads its files relative to itself;
* ``reset()`` is called at the start of every episode;
* ``act(state)`` is called once per decision (every 2 game frames) and returns
  ``{"buttons": 12 x 0/1, "stick": (x, y), "cstick": (x, y)}``.

Nothing here needs torch.
"""
from __future__ import annotations

import os
from collections import deque

import numpy as np

from ssbu_gym.env.gym_obs import PolicyObservation

_HERE = os.path.dirname(os.path.abspath(__file__))

#: test-time sampling temperature (0 = greedy)
TEMPERATURE = 1.0

# Action vocabulary: one integer per action = buttons | dir << 12 | mag << 16 |
# trigger << 19.  Token 0 means "repeat the previous action".
_DIR_VEC = np.array([[0.0, 0.0], [1.0, 0.0], [0.7071, 0.7071], [0.0, 1.0],
                     [-0.7071, 0.7071], [-1.0, 0.0], [-0.7071, -0.7071],
                     [0.0, -1.0], [0.7071, -0.7071]], np.float32)
_MAG = np.array([0.0, 0.5, 1.0], np.float32)
N_BUTTONS = 12

# Status ids used by the "Up Special already used" memory feature.
_UP_SPECIAL, _HELPLESS = 478, 16
_LEDGE = range(117, 125)
_KO, _REBIRTH = (181, 470), (182,)


def _gru_last_state(x_seq, w_ih, w_hh, b_ih, b_hh):
    """PyTorch ``nn.GRU`` (1 layer, h0 = 0); returns the last hidden state."""
    hid = w_hh.shape[1]
    h = np.zeros(hid, np.float32)
    for x in x_seq:
        gi = w_ih @ x + b_ih
        gh = w_hh @ h + b_hh
        r = 1.0 / (1.0 + np.exp(-(gi[:hid] + gh[:hid])))
        z = 1.0 / (1.0 + np.exp(-(gi[hid:2 * hid] + gh[hid:2 * hid])))
        n = np.tanh(gi[2 * hid:] + r * gh[2 * hid:])
        h = ((1.0 - z) * n + z * h).astype(np.float32)
    return h


class Network:
    """The forward pass, kept apart from the policy so it can be tested."""

    def __init__(self, path: str):
        w = np.load(path)
        self.w = {k: w[k] for k in w.files}
        (self.obs_dim, self.window, self.horizon, self.hidden,
         self.vocab_size, self.prev_dim) = (int(v) for v in self.w["config"])
        self.mean, self.std = self.w["norm_mean"], self.w["norm_std"]
        self.keys = self.w["vocab_keys"]

    def logits(self, windows: np.ndarray, prev: np.ndarray) -> np.ndarray:
        """``windows`` (T, obs_dim) raw observations, ``prev`` (prev_dim,)."""
        w = self.w
        x = ((windows - self.mean) / self.std).astype(np.float32)
        h = _gru_last_state(x, w["encoder__weight_ih_l0"],
                              w["encoder__weight_hh_l0"],
                              w["encoder__bias_ih_l0"], w["encoder__bias_hh_l0"])
        z = np.concatenate([h, prev.astype(np.float32)])
        z = np.maximum(w["trunk__0__weight"] @ z + w["trunk__0__bias"], 0.0)
        z = np.maximum(w["trunk__3__weight"] @ z + w["trunk__3__bias"], 0.0)
        out = w["action_head__weight"] @ z + w["action_head__bias"]
        return out[:self.vocab_size]                  # the first of the H plans


class Policy:
    def __init__(self, seed: int = 0):
        self.net = Network(os.path.join(_HERE, "weights.npz"))
        self.builder = PolicyObservation(normalize=False, damage_mode="bucket")
        self.seed = int(seed)
        self.reset()

    def reset(self) -> None:
        self.hist: deque = deque(maxlen=self.net.window)
        self.prev = np.zeros(self.net.prev_dim, np.float32)
        self.upb_used = False
        self.rng = np.random.default_rng(self.seed)

    # -- the one feature the game state does not carry -------------------
    def _track_up_special(self, me: dict) -> None:
        status = int(me.get("action_state", -1))
        if status in (_UP_SPECIAL, _HELPLESS):
            self.upb_used = True
        elif (int(me.get("on_ground", 0)) == 1 or int(me.get("is_on_rebirth", 0)) == 1
              or status in _LEDGE or status in _KO or status in _REBIRTH):
            self.upb_used = False

    def _observation(self, state: dict) -> np.ndarray:
        self._track_up_special(state["self"])
        base = self.builder.build([state["self"], state["opponent"]])
        if self.net.obs_dim == len(base):              # a network without the memory feature
            return base.astype(np.float32)
        return np.concatenate([base, [1.0 if self.upb_used else 0.0]]
                              ).astype(np.float32)

    def _decode(self, token: int) -> tuple[np.ndarray, np.ndarray, float]:
        if token == 0:                                   # repeat previous
            return ((self.prev[:N_BUTTONS] >= 0.5).astype(np.float32),
                    self.prev[N_BUTTONS:N_BUTTONS + 2].copy(),
                    float(self.prev[N_BUTTONS + 2]))
        key = int(self.net.keys[token - 1])
        buttons = np.array([(key >> i) & 1 for i in range(N_BUTTONS)], np.float32)
        stick = _DIR_VEC[(key >> 12) & 0xF] * _MAG[(key >> 16) & 0x3]
        return buttons, stick.astype(np.float32), float((key >> 19) & 1)

    def act(self, state: dict) -> dict:
        self.hist.append(self._observation(state))
        items = list(self.hist)
        while len(items) < self.net.window:              # pad the start with the first frame
            items.insert(0, items[0])
        logits = self.net.logits(np.stack(items), self.prev)
        if TEMPERATURE <= 0.0:                           # greedy
            token = int(np.argmax(logits))
        else:                                            # tempered sampling
            z = (logits - logits.max()) / TEMPERATURE
            p = np.exp(z)
            token = int(self.rng.choice(len(p), p=p / p.sum()))
        buttons, stick, trigger = self._decode(token)
        self.prev = np.concatenate([buttons, stick, [trigger]]).astype(np.float32)
        return {"buttons": buttons, "stick": stick, "cstick": np.zeros(2, np.float32)}
