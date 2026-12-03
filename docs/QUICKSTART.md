# Quickstart: your first submission

You write a **bot** (a policy): every 2 game frames it sees the state of the fight and answers with controller input. You do
not need the game to get started.

```bash
./setup.sh                          # once, in the cloned folder: makes .venv (nothing else to install)
. .venv/bin/activate
ssbu-arena init mybot
ssbu-arena check mybot
# ... edit mybot/policy.py ...
ssbu-arena pack mybot
```

That is the loop. `check` runs your bot in the same sandbox as the tournament. `pack` checks again and builds
`mybot-0.1.0.zip`: send that file in.

`init` starts from the project's behavioural-cloned Donkey Kong bot (`example_submissions/bot_dk_bc`). For another fighter,
`ssbu-arena init mybot --character samus` uses the short `rushdown` template (the clone is Donkey Kong only). Prefer to
start from nothing? `--template rushdown` is a 20-line hand-written bot to edit; `--template net` is a skeleton that loads
your own numpy network.

## Where you start

The default bot is a small recurrent network that runs in numpy. It moves, attacks and recovers; it is a baseline to beat.
You can submit it as it is (`pack`), edit `policy.py`, or replace its weights with a network you trained
([`docs/TRAINING.md`](TRAINING.md)).

`policy.py` from the short template:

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
  `python -m ssbu_gym.state_schema` and [`docs/STATES.md`](STATES.md).
* `Action()` builds the answer: `.move(x, y)` is the left stick, `.smash(x, y)` the c-stick,
  `.press("A", "B", "shield", "jump", "grab")` the buttons. You can also return a plain dict; see
  [`docs/SUBMISSION.md`](SUBMISSION.md).
* Only **numpy** and `ssbu_gym` exist when the tournament runs your bot. Anything else must be inside your folder.

## Mistakes `check` catches for you

| | |
|---|---|
| `import torch` (or any other package) | not available in the tournament: export your weights to `.npz` (see [`docs/TRAINING.md`](TRAINING.md)) |
| `state["opponent"]["dx"]` | that is the *opponent's* view of you: its sign is reversed. Use `state["self"]["dx"]` or `toward(state)` |
| `state["self"]["stock"]` | the game's raw field, not a count. Use `state["score"]["stocks_left"]` |
| slow `act()` | the budget is 250 ms; load files in `__init__`, not in `act` |
| memory kept between episodes | clear it in `reset()` |

Other facts that are easy to trip on: **L and R are grab, not shield** (shield is ZL/ZR); PLUS is ignored; your fighter is
the one in `submission.json` (default Donkey Kong) on Final Destination; a decision is 2 frames, 30 per game second.

## Do I need the game?

| You want to | Need the game? |
|---|---|
| write a bot, check it, send it in | **No.** `init`, `check`, `pack` need nothing but Python. |
| see it play | Not on your machine: the organiser runs matches; the hosted runner sends back the result and a video ([`docs/HOSTED.md`](HOSTED.md)). |
| train with RL on your own machine | **Yes, once.** Build the game from your own dump (a local compile of about 1.5 hours; nothing is downloaded, and prebuilt binaries cannot be shared because they are derived from the game). After that, changing the runtime patches rebuilds in seconds (`ssbu-arena runtime build`). Setup: [`docs/ENVIRONMENT.md`](ENVIRONMENT.md) and `runtime/README.md`; `ssbu-arena doctor` and `ssbu-arena runtime status` tell you early what is missing. |

## Trying it on the real game

`check` proves your bot runs, not that it plays well. To watch it fight you need the game:

```bash
ssbu-arena run mybot --opponent cpu:7 --episodes 5
ssbu-arena run mybot --opponent other_bot.zip --episodes 6     # against another bot
```

This needs the game built from **your own** dump and the runtime with the RL patches: see
[`docs/ENVIRONMENT.md`](ENVIRONMENT.md). No game? `ssbu-arena submit mybot` (no account, no token) sends the bot to the
organiser's hosted runner and brings back `result.json` and the video. That is a **test service** (not rankable; see
[`docs/HOSTED.md`](HOSTED.md)). You are encouraged to run your own copy of the game instead and to check it against the
tournament manifest: `ssbu-arena manifest check runtime/tournament.json`. Post your final zip in the tournament Discord channel before the deadline (one final bot per entry).

## Training a network

Train on your own machine with whatever you like, then export to numpy: [`docs/TRAINING.md`](TRAINING.md).
`ssbu-arena init mybot --template net` gives you a bot that already loads and runs a numpy network.

## Scoring

A game is won on stocks first, then lower damage. A match is several games: a win is 1 point, a draw ½; equal points are
split by the tiebreak `damage dealt − damage taken + 500 × (their deaths − yours)`. Details, limits and what counts as a
fault: [`docs/SUBMISSION.md`](SUBMISSION.md).
