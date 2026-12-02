# Quickstart: your first submission in five minutes

You write a **bot** (a `policy`): every 2 game frames it is shown the state of the fight and answers with
controller input. You do not need the game to get started.

```bash
pip install -e .                 # from this repository; Python 3.10+, Linux
ssbu-arena init mybot            # makes mybot/ : the project's behaviour-cloned Donkey Kong bot, ready to submit
ssbu-arena check mybot           # no game needed; tells you in plain words what to fix
# ... edit mybot/policy.py ...
ssbu-arena pack mybot            # check again, then builds mybot-0.1.0.zip: send this file in
```

That is the whole loop. `check` takes a few seconds and runs your bot in the same sandbox as the tournament.
`init` starts from Donkey Kong; `ssbu-arena init mybot --character samus` (any of `ssbu_gym.rules.CHARACTERS`)
makes a bot for another fighter, from the short `rushdown` template (the cloned and example networks are Donkey Kong).

## Where you start

`init` gives you the project's first **behavioural clone** of recorded Donkey Kong play (`examples/dk_bc`): a small
recurrent network that runs in numpy. It moves, attacks and recovers like the recordings, and loses to the level-7 CPU
more often than not. It is a baseline to beat. You can submit it as it is (`pack`), change what it does in
`policy.py`, or replace its weights with a network you trained (`docs/TRAINING.md`).

Prefer to start from nothing? `ssbu-arena init mybot --template rushdown` is a 20-line hand-written bot, and
`--template net` is a skeleton that loads your own numpy network. The rest of this page uses the short one, because it
shows the whole interface:

`policy.py`:

```python
from ssbu_gym.helpers import Action, toward, distance

class Policy:
    def reset(self):                 # start of every episode: clear anything you remember
        self.t = 0

    def act(self, state):            # every decision (2 game frames)
        self.t += 1
        a = Action()
        if distance(state) > 14:
            a.move(toward(state))    # run at the opponent
        elif self.t % 2:
            a.press("A")             # attack (alternate, so it re-triggers)
        return a
```

* `state["self"]` and `state["opponent"]` are the two fighters, **from your point of view whichever side you are**
  (`x`, `y`, `damage`, `facing`, `action_state`, `status_group`, `hitboxes`...). The whole list:
  `python -m ssbu_gym.state_schema`.
* `Action()` builds the answer: `.move(x, y)` is the left stick, `.smash(x, y)` the c-stick, `.press("A", "B", "shield", "jump", "grab")`
  the buttons. (You can also return a plain dict; see `docs/SUBMISSION.md`.)
* Only **numpy** and `ssbu_gym` exist when the tournament runs your bot. Anything else must be inside your folder.

## Mistakes `check` catches for you

| | |
|---|---|
| `import torch` (or any other package) | not available in the tournament: export your weights, see below |
| `state["opponent"]["dx"]` | that is the *opponent's* view of you: its sign is reversed. Use `state["self"]["dx"]` or `toward(state)` |
| `state["self"]["stock"]` | often reads -1; use `state["score"]` |
| slow `act()` | the budget is 250 ms; load files in `__init__`, not in `act` |
| memory kept between episodes | clear it in `reset()` |

Other facts that are easy to trip on: **L and R are grab, not shield** (shield is ZL/ZR); PLUS is ignored; your
fighter is the one in `submission.json` (default Donkey Kong) on Final Destination; a decision is 2 frames, 30 per game second.

## Do I need the game?

| You want to | Need the game? |
|---|---|
| write a bot, check it, send it in | **No.** `init`, `check`, `pack` need nothing but Python. |
| see it play | Not on your machine: the organiser runs matches; the hosted runner sends back the result and a video (`docs/HOSTED.md`). |
| train with RL on your own machine | **Yes, once.** You build the game from your own dump (a local compile of about 1.5 hours; nothing is downloaded, and prebuilt binaries cannot be shared because they are derived from the game). After that, changing the runtime patches rebuilds in seconds (`ssbu-arena runtime build`). Setup: `docs/ENVIRONMENT.md` and `runtime/README.md`; `ssbu-arena doctor` and `ssbu-arena runtime status` tell you early what is missing. |

## Trying it on the real game

`check` proves your bot runs, not that it plays well. To watch it fight you need the game:

```bash
ssbu-arena run mybot --opponent cpu:7 --episodes 5
ssbu-arena run mybot --opponent other_bot.zip --episodes 6     # against another bot
```

This needs the game built from **your own** dump and the runtime with the RL patches: see `docs/ENVIRONMENT.md`.
No game? `ssbu-arena submit mybot` (no account, no token) sends the bot to the organiser's hosted runner
and brings back `result.json` and the video. That is a **test service** (not rankable; see `docs/HOSTED.md`). You are encouraged to
run your own copy of the game instead (`docs/ENVIRONMENT.md`, [ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp)) and to
check it against the tournament manifest: `ssbu-arena manifest check tournament.json`. Send your zip to the organiser when it is ready.

## Training a network (reinforcement learning, behaviour cloning ...)

Train on your own machine with whatever you like, then export to numpy: `docs/TRAINING.md`.
`ssbu-arena init mybot --template net` gives you a bot that already loads and runs a numpy network.

## Scoring

Per episode: `damage dealt - damage taken + 500 x (opponent deaths - your deaths)`. A match is several episodes with sides
alternating on the same seeds. Details, limits and what counts as a fault: `docs/SUBMISSION.md`. Results from live
play are only partly repeatable (see "Other known behaviour" in `docs/ENVIRONMENT.md`); totals over a match are what count.
