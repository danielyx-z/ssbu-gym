"""Train with torch (or anything), submit with numpy.

The tournament sandbox has numpy and nothing else, so a network trained in torch has to be
exported to a ``.npz`` file and run with numpy.  This module does both halves.

On your training machine::

    from ssbu_gym import nn
    nn.export(model, "my_submission/weights.npz")                  # a torch module or a state_dict
    nn.export(model, "my_submission/weights.npz", obs_mean=mean, obs_std=std)   # extra arrays are kept

In ``policy.py`` (no torch)::

    from ssbu_gym import nn
    w = nn.load(os.path.join(os.path.dirname(__file__), "weights.npz"))
    logits = nn.mlp(w, "net", x)                                   # Linear/ReLU stack saved as net.0, net.2, ...
    h = nn.gru_last(w, "encoder", sequence)                        # torch.nn.GRU (1 layer), last hidden state

Layer names: torch's ``"net.0.weight"`` is stored as ``"net__0__weight"`` (``.`` is not allowed in an
npz key on some tools).  ``load`` gives you a plain dict of float32 arrays.

These forward passes follow torch's definitions and are checked against hand-written reference
code in ``tests/test_participant.py``.  Run ``ssbu-arena check`` and play a few episodes to be sure
a conversion of your own model behaves like the original.
"""
from __future__ import annotations

import numpy as np

_SEP = "__"


def export(model, path: str, **extra) -> str:
    """Save a torch module (or its ``state_dict``) and any extra arrays to ``path`` (.npz).

    Float tensors become float32.  Torch is imported only here, never by a policy."""
    state = model.state_dict() if hasattr(model, "state_dict") else dict(model)
    arrays = {}
    for name, tensor in state.items():
        arr = tensor.detach().cpu().numpy() if hasattr(tensor, "detach") else np.asarray(tensor)
        if np.issubdtype(arr.dtype, np.floating):
            arr = arr.astype(np.float32)
        arrays[name.replace(".", _SEP)] = arr
    for name, value in extra.items():
        if _SEP in name or "." in name:
            raise ValueError(f"extra array name {name!r} must not contain '.' or '__'")
        if name in arrays:
            raise ValueError(f"extra array {name!r} has the same name as a model weight")
        arrays[name] = np.asarray(value)
    if not path.endswith(".npz"):
        raise ValueError("path must end with .npz")
    np.savez(path, **arrays)
    return path


def load(path: str) -> dict:
    """Read an ``.npz`` written by :func:`export` into a dict of arrays (float32 stays float32)."""
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


# ---------------------------------------------------------------------------
# layers
# ---------------------------------------------------------------------------
def relu(x):
    return np.maximum(x, 0.0)


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def softmax(x):
    e = np.exp(x - np.max(x))
    return e / e.sum()


def linear(w: dict, prefix: str, x):
    """``torch.nn.Linear``: ``x @ weight.T + bias`` for a vector ``x`` (or the last axis of a batch)."""
    out = x @ w[f"{prefix}{_SEP}weight"].T
    bias = w.get(f"{prefix}{_SEP}bias")
    return out + bias if bias is not None else out


def mlp(w: dict, prefix: str, x, activation=relu):
    """A ``torch.nn.Sequential`` of Linear layers with ``activation`` between them (none after the last).

    ``prefix`` is the Sequential's name in your model (``"net"`` for ``self.net = nn.Sequential(...)``); the
    Linear layers are the ones saved as ``net.0``, ``net.2`` ...; activation modules have no weights and
    are skipped."""
    ids = sorted({int(k[len(prefix) + len(_SEP):].split(_SEP)[0])
                  for k in w if k.startswith(prefix + _SEP) and k.endswith(_SEP + "weight")
                  and k[len(prefix) + len(_SEP):].split(_SEP)[0].isdigit()})
    if not ids:
        raise KeyError(f"no Linear layers named {prefix}.<n>.weight in the weights; names are "
                       f"{sorted(k.replace(_SEP, '.') for k in w)[:8]} ...")
    x = np.asarray(x, np.float32)
    for n, i in enumerate(ids):
        x = linear(w, f"{prefix}{_SEP}{i}", x)
        if n < len(ids) - 1:
            x = activation(x)
    return x


def gru_step(w: dict, prefix: str, x, h, layer: int = 0):
    """One step of ``torch.nn.GRU`` (gate order r, z, n as in torch).  ``h`` is the previous hidden state."""
    p = f"{prefix}{_SEP}"
    gi = w[f"{p}weight_ih_l{layer}"] @ x + w[f"{p}bias_ih_l{layer}"]
    gh = w[f"{p}weight_hh_l{layer}"] @ h + w[f"{p}bias_hh_l{layer}"]
    hid = h.shape[0]
    r = sigmoid(gi[:hid] + gh[:hid])
    z = sigmoid(gi[hid:2 * hid] + gh[hid:2 * hid])
    n = np.tanh(gi[2 * hid:] + r * gh[2 * hid:])
    return ((1.0 - z) * n + z * h).astype(np.float32)


def gru_last(w: dict, prefix: str, sequence, h0=None):
    """A one-layer ``torch.nn.GRU`` over ``sequence`` (T, input); returns the last hidden state."""
    hid = w[f"{prefix}{_SEP}weight_hh_l0"].shape[1]
    h = np.zeros(hid, np.float32) if h0 is None else np.asarray(h0, np.float32)
    for x in sequence:
        h = gru_step(w, prefix, np.asarray(x, np.float32), h)
    return h


def categorical(logits, rng: np.random.Generator | None = None, temperature: float = 1.0) -> int:
    """Sample an index from logits (``temperature`` 0 = argmax).  Pass a seeded ``rng`` made in ``reset()``
    so a run is repeatable."""
    logits = np.asarray(logits, np.float64)
    if temperature <= 0:
        return int(np.argmax(logits))
    p = softmax(logits / temperature)
    rng = rng or np.random.default_rng()
    return int(rng.choice(len(p), p=p))
