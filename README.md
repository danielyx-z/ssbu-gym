# ssbu-gym

Make a bot that plays Super Smash Bros. Ultimate. Your bot is a small Python file: it sees the game state and presses
buttons. It runs on [ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp), and only on Linux.

## Quickstart

You don't need the game for this part.

**1. Get the code**

```bash
git clone https://github.com/danielyx-z/ssbu-gym.git
cd ssbu-gym
./setup.sh
. .venv/bin/activate
```

**2. Make a bot**

```bash
ssbu-arena init mybot --author "Your Name"
```

This creates a new folder called `mybot/`. That folder is your bot (name it whatever you like):

```
mybot/
  policy.py         your code: it gets the game state and returns the buttons to press
  submission.json   your name, the bot's name and which fighter it plays
```

It already plays as it is. Edit `policy.py` to make it better. It plays Donkey Kong unless you add `--character`, for
example `--character mario`.

**3. Try it**

```bash
ssbu-arena check mybot     # tells you if anything is broken
ssbu-arena submit mybot    # plays one game on our server and saves the video in results/
```

**4. Send it in**

```bash
ssbu-arena pack mybot      # makes your zip file
```

Post that zip in the tournament Discord channel before the deadline. You hand in **one final bot**. Test it as often as
you like before that.

### Options for `submit`

```bash
ssbu-arena submit mybot --opponent cpu:9:pikachu --seconds 30 --hd
```

* `--opponent cpu:LEVEL:FIGHTER`: LEVEL is 1 to 9. The default is a level 7 Donkey Kong.
* `--seconds`: a shorter game, 5 to 300. The default is the full 5 minutes.
* `--hd`: 1280x720 video instead of 960x540.

The server is for testing. Games there don't count for ranking.

## Fighters

Any fighter that isn't DLC, except Ice Climbers, Pokémon Trainer and the Mii Fighters. Use the name in `code style` for
`--character` and `--opponent`.

| | | |
|---|---|---|
| Bayonetta `bayonetta` | Bowser `koopa` | Bowser Jr. `koopajr` |
| Captain Falcon `captain` | Chrom `chrom` | Cloud `cloud` |
| Corrin `kamui` | Daisy `daisy` | Dark Pit `pitb` |
| Dark Samus `samusd` | Diddy Kong `diddy` | Donkey Kong `donkey` |
| Dr. Mario `mariod` | Duck Hunt `duckhunt` | Falco `falco` |
| Fox `fox` | Ganondorf `ganon` | Greninja `gekkouga` |
| Ike `ike` | Incineroar `gaogaen` | Inkling `inkling` |
| Isabelle `shizue` | Jigglypuff `purin` | Ken `ken` |
| King Dedede `dedede` | King K. Rool `krool` | Kirby `kirby` |
| Link `link` | Little Mac `littlemac` | Lucario `lucario` |
| Lucas `lucas` | Lucina `lucina` | Luigi `luigi` |
| Mario `mario` | Marth `marth` | Mega Man `rockman` |
| Meta Knight `metaknight` | Mewtwo `mewtwo` | Mr. Game & Watch `gamewatch` |
| Ness `ness` | Olimar `pikmin` | Pac-Man `pacman` |
| Palutena `palutena` | Peach `peach` | Pichu `pichu` |
| Pikachu `pikachu` | Pit `pit` | R.O.B. `robot` |
| Richter `richter` | Ridley `ridley` | Robin `reflet` |
| Rosalina & Luma `rosetta` | Roy `roy` | Ryu `ryu` |
| Samus `samus` | Sheik `sheik` | Shulk `shulk` |
| Simon `simon` | Snake `snake` | Sonic `sonic` |
| Toon Link `toonlink` | Villager `murabito` | Wario `wario` |
| Wii Fit Trainer `wiifit` | Wolf `wolf` | Yoshi `yoshi` |
| Young Link `younglink` | Zelda `zelda` | Zero Suit Samus `szerosuit` |

## Rules

* Any fighter from the list above
* Final Destination, no items
* 3 stocks or 5 minutes
* Your bot has 250 ms to answer each time
* Your bot can only use numpy (and Python's standard library). Train with whatever you like, then export the weights to
  numpy: [how](docs/TRAINING.md)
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
4. Play your bot, or train one ([`docs/TRAINING.md`](docs/TRAINING.md), which also covers starting a game from any
   position and damage):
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
| `docs/` | [quickstart](docs/QUICKSTART.md), [submissions](docs/SUBMISSION.md), [training](docs/TRAINING.md), [how it works and troubleshooting](docs/ENVIRONMENT.md), [the server](docs/HOSTED.md), [Docker](docs/DOCKER.md), [running a tournament](docs/TOURNAMENT.md) |

## Licence

MIT, except the patches in `runtime/patches/`, which are GPL v3 like ssbu-recomp ([`runtime/LICENSE`](runtime/LICENSE)).
