# ssbu-gym

Make a bot that plays Super Smash Bros. Ultimate. Your bot is a small Python file: it sees the game state and presses
buttons. It runs on [ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp), and only on Linux.

## Quickstart

You don't need the game for this part.

```bash
git clone https://github.com/danielyx-z/ssbu-gym.git
cd ssbu-gym
./setup.sh
. .venv/bin/activate

ssbu-arena init mybot --author "Your Name"
ssbu-arena check mybot
ssbu-arena submit mybot
```

* `init` makes a folder with a bot that already plays. Edit `mybot/policy.py`.
* `check` tells you if anything is broken.
* `submit` plays one game on our server and saves the video to `results/`.

When you're happy with it, `ssbu-arena pack mybot` makes the zip you send in.

To play a different fighter, add `--character mario` to `init`.

### Submit options

```bash
ssbu-arena submit mybot --opponent cpu:9:pikachu --seconds 30 --hd
```

* `--opponent cpu:LEVEL:FIGHTER`: LEVEL is 1 to 9. The default opponent is a level 7 Donkey Kong.
* `--seconds`: shorter game, 5 to 180. The default is the full 3 minutes.
* `--hd`: 1280x720 video instead of 960x540.

Fighter names, for `--opponent` and `--character`:

`donkey` `mario` `link` `samus` `pikachu` `robot` `cloud` `ganon` `roy` `fox` `sheik` `rockman` `snake` `peach`
`diddy` `toonlink` `murabito` `falco`

(`robot` is R.O.B., `rockman` is Mega Man, `murabito` is Villager.)

The server is for testing. Games there don't count for ranking.

## Rules

* Any fighter from the list above
* Final Destination, no items
* 3 stocks or 3 minutes
* Your bot has 250 ms to answer each time
* You can't see which buttons your opponent is pressing

More: [`docs/SUBMISSION.md`](docs/SUBMISSION.md). Everything your bot can see: [`docs/STATES.md`](docs/STATES.md).

## Running the game yourself

You need this to train a bot. You have to build the game from your own copy of it; we don't share any game files.

1. Build [ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp) by following its `BUILDING_LINUX.md`. This takes
   about an hour and a half, once.
2. Add our patches. This only takes a few seconds:
   ```bash
   export SSBU_RECOMP_DIR=/path/to/ssbu-recomp
   ssbu-arena runtime apply
   ssbu-arena runtime build
   ```
3. Check that it works:
   ```bash
   ssbu-arena doctor
   ssbu-arena selfcheck
   ssbu-arena manifest check runtime/tournament.json
   ```
4. Play your bot, or train one ([`docs/TRAINING.md`](docs/TRAINING.md)):
   ```bash
   ssbu-arena run mybot --opponent cpu:7
   ```

The save file the game needs is included.

## What's in here

| Folder | |
|---|---|
| `example_submissions/` | two bots to learn from: `bot_starter` (simple) and `bot_dk_bc` (a small neural network) |
| `src/` | the code |
| `runtime/` | patches for ssbu-recomp, the save file, the tournament versions |
| `tools/` | small helper scripts |
| `docs/` | [quickstart](docs/QUICKSTART.md), [submissions](docs/SUBMISSION.md), [training](docs/TRAINING.md), [how it works and troubleshooting](docs/ENVIRONMENT.md), [the server](docs/HOSTED.md), [Docker](docs/DOCKER.md) |

## Licence

MIT, except the patches in `runtime/patches/`, which are GPL v3 like ssbu-recomp ([`runtime/LICENSE`](runtime/LICENSE)).
