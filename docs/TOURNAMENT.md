# Running a tournament

`ssbu-arena tournament` plays a folder of submissions through a group stage and a single-elimination
bracket on your machine. The game rules are the same as everywhere else: 3 stocks, 5 minutes
(9000 decisions) per game, and one game per pairing.

## Organiser

Put the submissions (folders or zips) in one folder and run:

```bash
mkdir entries
cp -r mybot otherbot entries/            # folders and/or .zip files
ssbu-arena tournament entries --out tournament-2026 --plan   # show entrants, groups and format
ssbu-arena tournament entries --out tournament-2026
```

Every entry is checked with `ssbu-arena check` before the first game. `--no-sandbox` runs the
policies inside this process; `--window 1280x720` sets the game window; `--seed` changes the draw;
`--no-video` skips the recordings. `--steps` is for experiments only (the default, 9000, is the
tournament rule).

## Clean videos (recommended for the real thing)

Run directly on your desktop, the video is a grab of the screen, so anything covering the game ends up in it. Inside
the [Docker setup](DOCKER.md) the game has a private screen:

```bash
docker build -t ssbu-gym-runner:dev -f docker/Dockerfile .
tools/tournament_docker.sh entries tournament-2026
```

It takes the same options and resumes the same way. Videos are 960x540. The game is slower in the container, so allow
about 5 minutes for a game that goes the full time. Stop the hosted test server first
(`docker compose -p ssbu stop runner`): they share the GPU.

## Format

* **Groups.** With `n` entrants there are `max(1, (n + 2) // 4)` groups, as equal in size as
  possible. With two entrants there is no group stage: they go straight to the final.
* **Group games.** Each group plays a round robin once. A win is 1 point, a draw 0.5, a loss 0.
* **Group ranking.** Points first; then the points in the games among the tied players; then stock
  difference; then the tiebreak score (the same score as `ssbu-arena run`); if everything is equal,
  a seeded draw breaks it.
* **Advancing.** The lowest-ranked player in each group is eliminated. The rest are seeded by
  finishing position, then by their per-game record.
* **Knockout.** Single elimination with standard bracket seeding, and byes for the best seeds. A
  first-round pair of two players from the same group is swapped with a player of the same finishing
  position where possible.
* **Draws in the knockout.** A drawn game is replayed, up to twice, with a new seed and the sides
  swapped. If the third game is also drawn, the higher seed advances.

## Resuming

`OUT/tournament.json` is written atomically after every game, so rerunning the same command with the
same entries, `--seed` and `--steps` resumes where it stopped. A different seed, step count or
changed entry is refused; use a new `--out` for a different tournament. An incomplete tournament
exits with status 3.

## Results

* `OUT/tournament.json` — the format, seed, entrants and every finished game.
* `OUT/standings.md` — the group tables, the knockout rounds and the champion.
* `OUT/games/<NN>-<a>-vs-<b>/result.json` — one game's score, stocks, damage and ending.
* `OUT/games/<NN>-<a>-vs-<b>/video.mp4` — that game's recording (unless `--no-video`).
