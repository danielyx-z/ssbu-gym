"""The three things a contestant does: start a submission, check it, pack it.

    ssbu-arena init mybot            # a folder that already runs and plays
    ssbu-arena check mybot           # no game needed; says what to fix in plain words
    ssbu-arena pack mybot            # mybot-0.1.0.zip, checked again, with its hash

``check`` is :func:`ssbu_gym.submission.validate` (the tournament's own check, in the same sandbox) plus
a lint that explains the mistakes people actually make.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile

from ssbu_gym import manifest as versions_manifest, rules, state_schema, submission

NAME_RE = re.compile(r"[a-z][a-z0-9_-]{1,31}")
TEMPLATES = ("bc", "rushdown", "net")
DEFAULT_TEMPLATE = "bc"
#: the repository's example_submissions/ folder (run from a clone: ./ssbu-arena)
EXAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "example_submissions")
BC_FILES = ("policy.py", "weights.npz")                 # example_submissions/bot_dk_bc; its test reference is tests/fixtures/dk_bc_golden.npz

# ---------------------------------------------------------------------------
# templates
# ---------------------------------------------------------------------------
RUSHDOWN = '''"""My SSBU bot.  Edit act(); run `ssbu-arena check .` after every change.

act() is called every 2 game frames (30 times per game second) with the state seen from YOUR side,
whichever player you are.  Return an Action.  Read the state reference:  python -m ssbu_gym.state_schema
"""
from ssbu_gym.helpers import Action, toward, toward_stage, distance, offstage


class Policy:
    def reset(self):
        # Called at the start of every episode.  Anything you remember between decisions
        # (counters, "last action", a recurrent state) must be cleared here.
        self.t = 0

    def act(self, state):
        me, foe = state["self"], state["opponent"]
        self.t += 1
        a = Action()

        if offstage(state):                       # past the ledge or below the stage: get back
            a.move(toward_stage(state), 1.0)
            if me["y"] < -10 and self.t % 2:      # up special, tapped every other decision
                a.press("B")
        elif distance(state) > 14:                # far away: run at the opponent
            a.move(toward(state))
        else:                                     # close: attack.  A button held for two decisions in a row
            a.move(toward(state) * 0.3)           # is one press, so alternate to attack again and again.
            if self.t % 2:
                a.press("A")
        return a

        # Ideas: shield (a.press("shield")) when foe["status_group"] == "attack" and distance(state) < 20;
        # grab (a.press("grab")); a.smash(x, y) is the c-stick; state["projectiles"] lists projectiles.
'''

NET = '''"""My SSBU bot: a neural network run with numpy.

weights.npz holds the network.  The one made by `ssbu-arena init` is a RANDOM placeholder so the folder runs;
replace it with your trained model (on your training machine, with torch):

    from ssbu_gym import nn
    nn.export(model, "weights.npz", obs_mean=mean, obs_std=std)

The model is expected to be  model.net = nn.Sequential(nn.Linear(112, ...), nn.ReLU(), ..., nn.Linear(..., 16))
taking state["obs"] (112 numbers) and giving 16: 12 button logits, 2 left-stick, 2 c-stick values.
Different shape or a GRU?  Edit act(); ssbu_gym.nn has mlp(), gru_last(), softmax(), categorical().
"""
import os

import numpy as np

from ssbu_gym import nn
from ssbu_gym.helpers import Action


class Policy:
    def __init__(self):
        self.w = nn.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "weights.npz"))
        self.mean = self.w.get("obs_mean", np.zeros(112, np.float32))
        self.std = self.w.get("obs_std", np.ones(112, np.float32))

    def reset(self):
        pass                                       # a recurrent model would clear its hidden state here

    def act(self, state):
        x = (np.asarray(state["obs"], np.float32) - self.mean) / np.maximum(self.std, 1e-6)
        out = nn.mlp(self.w, "net", x)
        a = Action()
        for i, name in enumerate(("A", "B", "X", "Y", "L", "R", "ZL", "ZR", "PLUS", "MINUS", "DPAD_L", "DPAD_R")):
            if out[i] > 0:
                a.press(name)
        return a.move(np.tanh(out[12]), np.tanh(out[13])).smash(np.tanh(out[14]), np.tanh(out[15]))
'''

BC_NOTE = """
This folder started as the project's first behavioural clone of recorded Donkey Kong play (`example_submissions/bot_dk_bc`): a
small recurrent network, numpy only. It moves, attacks and recovers like the recordings and loses to the level-7 CPU
more often than not. It is a **baseline to beat**, not a strong player. Ways to beat it: change `act()` in `policy.py`
(wrap the network and override it where you know it plays badly), or train your own network and replace
`weights.npz` (see `docs/TRAINING.md`; `--template net` shows a smaller network skeleton).
"""

README = """# {name}

Your SSBU submission.  Three commands:

    ssbu-arena check {folder}      # no game needed: does it load, answer in time, and avoid the common traps?
    ssbu-arena pack {folder}       # builds {name}-{version}.zip: this is the file you send in
    ssbu-arena run {folder}        # needs the game (see docs/ENVIRONMENT.md): plays the level-7 CPU

Files: `policy.py` is your bot, `submission.json` is its name and version (change `version` when you
resubmit).  Only numpy and `ssbu_gym` are available when the tournament runs your bot; anything else
must be inside this folder.
"""


def _write(path: str, text: str) -> None:
    with open(path, "w") as f:
        f.write(text)


def init(name: str, dest: str = ".", template: str | None = None, author: str = "",
         linkedin: str = "", character: str = "donkey", say=print) -> str:
    """Create ``dest/name`` with a manifest and a policy that passes ``check``.  Returns the folder.

    Templates: ``bc`` (default) the behavioural-cloned Donkey Kong policy of ``example_submissions/bot_dk_bc``;
    ``rushdown`` a short hand-written bot; ``net`` a numpy network skeleton with placeholder weights.
    ``character`` is any name in :data:`ssbu_gym.rules.CHARACTERS`.  The ``bc`` network was trained as
    Donkey Kong, so another character with the default template falls back to ``rushdown``; asking for
    ``bc`` explicitly with another character is an error."""
    if character not in rules.CHARACTERS:
        raise ValueError(f"unknown character {character!r}; choose one of {', '.join(rules.CHARACTERS)}")
    if template is None:
        template = DEFAULT_TEMPLATE
        if character != "donkey":
            template = "rushdown"
            say(f"note: the bc template is a Donkey Kong network, so {character} uses the rushdown template "
                f"instead (--template net shows a network skeleton)")
    elif template not in TEMPLATES:
        raise ValueError(f"unknown template {template!r}; choose one of {', '.join(TEMPLATES)}")
    elif template == "bc" and character != "donkey":
        raise ValueError(f"the bc template is a Donkey Kong network and cannot play {character!r}; "
                         "use --template rushdown or --template net")
    folder_name = os.path.basename(os.path.normpath(name))
    if not NAME_RE.fullmatch(folder_name):
        raise ValueError(f"name {name!r}: use 2 to 32 lowercase letters, digits, '-' or '_', starting with a letter")
    folder = os.path.join(dest, folder_name)
    if os.path.exists(folder) and os.listdir(folder):
        raise FileExistsError(f"{folder} already exists and is not empty; pick another name")
    source = os.path.join(EXAMPLES, "bot_dk_bc")
    if template == "bc" and not all(os.path.isfile(os.path.join(source, f)) for f in BC_FILES):
        raise FileNotFoundError(f"the behavioural-clone template is in {source}, which is missing: install from a "
                                "clone of the repository (./ssbu-arena), or use --template rushdown")
    os.makedirs(folder, exist_ok=True)
    manifest = {"format": submission.FORMAT, "name": folder_name, "version": "0.1.0",
                "entry": "policy:Policy", "character": character,
                "requires": ["numpy", "ssbu-gym"], "description": "",
                "built_with": versions_manifest.versions()}
    manifest["author"] = author or "anonymous"          # any plain text; shown in the result
    if linkedin:
        manifest["linkedin"] = linkedin                 # optional
    _write(os.path.join(folder, "submission.json"), json.dumps(manifest, indent=2) + "\n")
    if template == "bc":
        for f in BC_FILES:
            shutil.copyfile(os.path.join(source, f), os.path.join(folder, f))
    else:
        _write(os.path.join(folder, "policy.py"), RUSHDOWN if template == "rushdown" else NET)
    _write(os.path.join(folder, "README.md"),
           README.format(name=folder_name, folder=folder_name, version="0.1.0") + (BC_NOTE if template == "bc" else ""))
    if template == "net":
        import numpy as np
        rng = np.random.default_rng(0)
        np.savez(os.path.join(folder, "weights.npz"),
                 net__0__weight=(rng.normal(0, 0.1, (64, 112))).astype(np.float32),
                 net__0__bias=np.zeros(64, np.float32),
                 net__2__weight=(rng.normal(0, 0.1, (16, 64))).astype(np.float32),
                 net__2__bias=np.zeros(16, np.float32))
    return folder


# ---------------------------------------------------------------------------
# lint: mistakes people make, explained
# ---------------------------------------------------------------------------
_STDLIB = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}
_PROVIDED = {"numpy", "ssbu_gym"}
_OPPONENT_VIEW = {"dx": "dx", "dy": "dy", "facing_rel": "facing_rel"}
_CONTROLLER_FIELDS = frozenset(state_schema.CONTROLLER_FIELDS)


def _sources(directory: str):
    for root, dirs, files in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if d not in ("__pycache__",) and not d.startswith("."))
        for f in sorted(files):
            if f.endswith(".py"):
                yield os.path.join(root, f)


def _local_modules(directory: str) -> set[str]:
    out = set()
    for entry in os.listdir(directory):
        if entry.endswith(".py"):
            out.add(entry[:-3])
        elif os.path.isdir(os.path.join(directory, entry)) and not entry.startswith("."):
            out.add(entry)
    return out


def lint(directory: str) -> tuple[list[str], list[str]]:
    """Static checks of the submission's Python files: ``(errors, warnings)``, each a sentence saying what to do."""
    errors: list[str] = []
    warns: list[str] = []
    local = _local_modules(directory)
    for path in _sources(directory):
        rel = os.path.relpath(path, directory)
        try:
            tree = ast.parse(open(path, encoding="utf-8").read(), rel)
        except (SyntaxError, UnicodeDecodeError) as exc:
            errors.append(f"{rel}: cannot be read as Python: {exc}")
            continue
        opp_names = set()                                   # names bound to state["opponent"]
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and _is_opponent(node.value):
                opp_names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        reported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [(a.name, node.lineno) for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mods = [(node.module, node.lineno)]
            else:
                mods = []
            for mod, line in mods:
                top = mod.split(".")[0]
                if top in _STDLIB or top in _PROVIDED or top in local or top in reported:
                    continue
                reported.add(top)
                hint = ("save the trained weights with ssbu_gym.nn.export(model, 'weights.npz') and run them with "
                        "ssbu_gym.nn (numpy only)" if top in ("torch", "tensorflow", "jax", "onnx", "onnxruntime")
                        else "copy the package into your submission folder, or use numpy")
                errors.append(f"{rel}:{line}: '{top}' is not available when the tournament runs your bot (only "
                              f"numpy and ssbu_gym are): {hint}")
            if isinstance(node, ast.Subscript):
                key = _const_str(node.slice)
                if key in _OPPONENT_VIEW and (_is_opponent(node.value) or
                                              (isinstance(node.value, ast.Name) and node.value.id in opp_names)):
                    warns.append(f"{rel}:{node.lineno}: opponent[\"{key}\"] is the OPPONENT's view of you, so its sign "
                                 f"is reversed. Use state[\"self\"][\"{key}\"], or ssbu_gym.helpers.toward(state).")
                if key in _CONTROLLER_FIELDS and (_is_opponent(node.value) or
                                                  (isinstance(node.value, ast.Name) and node.value.id in opp_names)):
                    warns.append(f"{rel}:{node.lineno}: state[\"opponent\"] has no \"{key}\": the opponent's "
                                 "controller input is hidden and only state[\"self\"] carries it.")
                if key == "stock":
                    warns.append(f"{rel}:{node.lineno}: 'stock' is the game's raw field and not a count (it reads -1, 0 "
                                 "or 3 whatever happened); use state[\"self\"][\"stocks_left\"] / "
                                 "state[\"opponent\"][\"stocks_left\"] (3 at the start of a game) instead.")
    return errors, warns


def _const_str(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _is_opponent(node) -> bool:
    return isinstance(node, ast.Subscript) and _const_str(node.slice) == "opponent"


# ---------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------
_EXPLAIN = (
    ("missing submission.json", "run `ssbu-arena init NAME` to see a working manifest."),
    ("could not build the policy", "the error above was raised by your policy.py (its import or Policy.__init__); "
                                   "a missing file usually means it is not inside the submission folder."),
    ("act() failed on a valid state", "your act() raised on a normal state; the message above names the line's error."),
    ("a decision took", "act() is too slow: load files in __init__, not in act(); avoid big loops."),
    ("reset() then act() failed", "reset() must work when called again; clear your memory there."),
    ("cannot sandbox here", "this machine lacks Landlock (Linux 6.7+); your code is only checked unsandboxed "
                            "with --no-sandbox, but the tournament will sandbox it."),
)


def version_warnings(m: dict) -> list[str]:
    """Where a bot's ``built_with`` differs from this checkout (a warning only: the bot may still be fine)."""
    now, made = versions_manifest.versions(), m.get("built_with")
    if not made:
        return [f"{submission.MANIFEST} has no \"built_with\": add \"built_with\": {json.dumps(now)}"]
    return [f"built with {k} {str(made.get(k))[:12]}, this checkout has {str(v)[:12]}" for k, v in now.items()
            if made.get(k) != v]


def check(path: str, decisions: int = 200, sandbox: bool | None = None, out=print) -> bool:
    """Run the tournament's validation and the lint; print everything with what to do.  True when it can be submitted."""
    rep = submission.validate(path, decisions, sandbox=sandbox)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            directory = submission.extract(path, tmp)
            errors, warns = lint(directory)
            warns += version_warnings(submission.read_manifest(directory))
        except submission.SubmissionError:                  # validate already said why
            errors, warns = [], []
    out("\n".join(rep.lines()))
    if not errors:                                          # a lint error already explains a failed load better
        for e in rep.errors:
            for key, advice in _EXPLAIN:
                if key in e:
                    out(f"  -> {advice}")
                    break
    for w in warns:
        out(f"  warning: {w}")
    for e in errors:
        out(f"  ERROR: {e}")
    ok = rep.ok and not errors
    if ok:
        out("ready to pack: ssbu-arena pack " + path if os.path.isdir(path) else "ready")
    else:
        out("fix the errors above, then run check again")
    return ok


# ---------------------------------------------------------------------------
# pack
# ---------------------------------------------------------------------------
def _skip(name: str) -> bool:
    return name.startswith(".") or name == "__pycache__" or name.endswith((".pyc", ".pyo", ".zip"))


def pack(path: str, out_path: str | None = None, say=print) -> str | None:
    """Check ``path`` (a folder) and build a zip with the files at its top level.  The zip is the same bytes every
    time for the same files, so its hash identifies the entry.  Returns the zip path, or None if the check failed."""
    if not os.path.isdir(path):
        say(f"error: {path} is not a folder (it is already a zip? then send it as it is)")
        return None
    if not check(path, out=say):
        return None
    manifest = submission.read_manifest(path)
    out_path = out_path or f"{manifest['name']}-{manifest['version']}.zip"
    files = []
    for root, dirs, names in os.walk(path):
        dirs[:] = sorted(d for d in dirs if not _skip(d))
        for n in sorted(names):
            if not _skip(n):
                files.append(os.path.join(root, n))
    if len(files) > submission.MAX_FILES:
        say(f"error: {len(files)} files; the limit is {submission.MAX_FILES}")
        return None
    total = sum(os.path.getsize(f) for f in files) / 1e6
    if total > submission.MAX_SIZE_MB:
        say(f"error: {total:.0f} MB; the limit is {submission.MAX_SIZE_MB} MB")
        return None
    tmp = out_path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            info = zipfile.ZipInfo(os.path.relpath(f, path).replace(os.sep, "/"), (1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            with open(f, "rb") as fh:
                z.writestr(info, fh.read())
    os.replace(tmp, out_path)
    rep = submission.validate(out_path, 50)                  # what you send is what gets checked
    if not rep.ok:
        say("error: the zip itself failed the check:\n" + "\n".join(rep.lines()))
        os.remove(out_path)
        return None
    digest = hashlib.sha256(open(out_path, "rb").read()).hexdigest()
    say(f"packed {out_path}: {len(files)} files, {os.path.getsize(out_path) / 1e6:.2f} MB, sha256 {digest[:16]}...")
    say("send this zip to the organiser; resubmitting? change `version` in submission.json first")
    return out_path
