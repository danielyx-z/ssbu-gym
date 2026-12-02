# Hosted runner: send a bot, get a match and a video

For people without the game: `ssbu-arena submit` uploads a bot to a machine that has it, which plays one short match
against the CPU and sends back `result.json` and a video. It is a **test service, not the way to compete**: a hosted run is
never rankable (`"rankable": false` in the result), and the CPU opponent is not reproducible. Use it to check that your bot loads
and plays on the real game and to get a video. To train and evaluate for real, **run your own copy** of the game
([ssbu-recomp](https://github.com/OpenSmash-Ultimate/ssbu-recomp) + this project's runtime patches, `docs/ENVIRONMENT.md`) and pin
it to the tournament manifest (`ssbu-arena manifest check tournament.json`); keep using `ssbu-arena run` there.

**No token, no account.** You do not log in. Put your name in `submission.json` (`"author"`: any plain text, at most 100
characters; `"linkedin"`: an optional `https://www.linkedin.com/...` address). They appear in `result.json` and are not verified.
The runner tells people apart by two things the client sends, because many people can share one address (a school's wifi):
the **author** (spelling and case aside; the same name with a different LinkedIn address is someone else) and the **computer**
(a salted hash of `/etc/machine-id`; the id itself never leaves your machine). You get **one queued or running job per author and
one per computer**, so you cannot queue a second bot until your first has finished, and changing the name does not help unless you
also change computers. Behind that sits a looser limit per network address (5 at a time), 20 queued in all and 20 submissions per
author per hour. A bot with no author, or a client with no machine id, falls back to what it has (ultimately the address).

## Contestant

```bash
ssbu-arena submit mybot                          # a folder is checked and packed; a zip is sent as is
ssbu-arena submit mybot --opponent cpu:9:robot
ssbu-arena submit mybot --seconds 30            # a shorter game: 5 to 180 seconds of game time
```

That is all: the server defaults to the organiser's (`--server` or `SSBU_RUNNER_URL` change it), and `submit` waits for the match
(`--no-wait` to only upload). Results go to `results/<bot>_v_<opponent>/` (`results/dk-rl-ppo-b1_v_cpu9-robot/`, with
`result.json` and `video.mp4`; a second run gets `_2`); `--out DIR` picks a folder. If a host locks its runner with a token file it
tells you the token; set `SSBU_RUNNER_TOKEN`.

`submit` runs `ssbu-arena check` locally first, so a broken bot never leaves your machine. With `--wait` it polls
(backing off, 30 min client timeout by default), then downloads `result.json` and `video.mp4` and prints per-episode
scores, faults, late decisions and whether the match was time-capped. Exit codes: 0 complete, 1 bad bot, 2 setup/network
error, 3 incomplete or time-capped. Sending the same zip twice (with the same opponent) returns the same job.

**Choosing the opponent.** The hosted runner only plays the game's own CPU (no other bots; for that run `ssbu-arena run
mybot --opponent other.zip` on your own machine). Pick its level and fighter per submission:

```bash
ssbu-arena submit mybot --opponent cpu:9            # level 9 Donkey Kong
ssbu-arena submit mybot --opponent cpu:5:mario      # level 5 Mario (any of rules.CHARACTERS)
```

`cpu:<level 1-9>[:<fighter>]`; the fighters are the 18 in `ssbu_gym.rules.CHARACTERS`. A bad level or name is refused with a 400
before the upload is read. Your own fighter is `character` in your `submission.json`. Without `--opponent` the server's default
(`ssbu-arena serve --opponent`, `cpu:7`) is used. The CPU opponent is not reproducible between games (it keeps AI state across
rematches), so a hosted result is a sample, not a ranking.

**Load.** The default is one game of 3 stocks / 3 minutes (a game that ends on stocks takes 1 to 3 minutes of wall clock, a full 3 minutes about 2 to 3, plus start-up), one match
at a time, 20 queued. That is fine for an occasional burst; a long queue just waits. Raise `--max-queue` and `--keep` only if you
have the disk (5 GB spool by default).

## Host

```bash
ssbu-arena serve --spool /var/lib/ssbu-runner --host 127.0.0.1 --port 8080 \
    [--allow-public] [--token-file tokens.txt] [--opponent cpu:7 --episodes 1 --steps 5400] \
    [--max-match-seconds 300 --max-video-seconds 60 --max-spool-gb 5 --keep 48]
```

Flags also read `SSBU_RUNNER_SPOOL`, `_LOCK`, `_HOST`, `_PORT`, `_TOKEN_FILE`. Logs go to stderr. `DISPLAY` (default
`:0`) must show the game window; the game needs the usual setup (`ssbu-arena doctor`). Run it as an unprivileged user on a
machine with no secrets. The service **refuses to start** without the sandbox (Landlock ABI 4+), and refuses a non-loopback
address without `--allow-public`. A token file is an optional lock (one token per line, `--token-file`; clients then set
`SSBU_RUNNER_TOKEN`); by default the runner is open and limits per address.

### Endpoints

| | |
|---|---|
| `POST /submit` | body = the zip, `Content-Length` required |
| `GET /jobs/<id>` | `queued\|validating\|running\|done\|failed\|rejected`, queue position, timestamps, a short message |
| `GET /jobs/<id>/result.json`, `/video.mp4` | the result; the video (Range supported, `Cache-Control: private, max-age=3600`, `Content-Disposition: inline; filename="<id>.mp4"`) |
| `GET /healthz` | liveness, no token needed |

### Limits (defaults)

Upload 50 MB, declared unpacked size 200 MB, 5000 entries; 1 queued+running job per author (or per token if the host set a token file) and per computer, and 5 per network address, 20 in the queue, 20 submissions per author per hour, 10 failed tokens per minute per address, 64 open connections. Match: wall-clock cap 300 s
(game start-up excluded: 150 s of its own; whole job hard cap 10 min; the Docker compose file uses 600 s and 15 min,
because the game is slower in the container). Video: the whole game, up to 180 s (H.264, constant quality 32 under 1.2 Mbit/s, so about 5 MB a minute and 15 MB for a full
game; at most 50 MB). Retention: finished jobs deleted after 48 h and, when the spool is over
`--max-spool-gb`, oldest finished jobs first (never queued or running ones).

### The match cap

Games (default 1 x 5400 decisions vs `cpu:7`, each ending at 3 stocks or the 3-minute clock) are played until the match cap is reached. No episode starts if the longest finished
one says it cannot finish; the running one is stopped at the deadline. Those episodes are `time_capped`: not a policy fault,
not void, the bot is not blamed. The result then has `complete: false, time_capped: true` and says "not rankable, dev
feedback only". `hosted` holds `job`, `sha256`, `time_capped`, `video`, `video_reason`, `video_seconds`, `video_truncated`.
A failed or missing video never fails the job.

## Threat model (honest version)

* The HTTP process never imports or runs submitted code. Validation and the match run the bot in the existing sandbox
  (Landlock + seccomp + rlimits). It is a deny-list plus Landlock, **not** a defence against a kernel bug: hence the
  unprivileged user and a machine with nothing secret on it.
* Uploads are size-checked before reading, read with a deadline, spooled under random ids; no client-provided name is used.
  Zips are checked from the central directory (size, entries, path traversal) before anything is extracted.
* A job is reached by its 128-bit random id (the capability), and malformed or unknown ids give the same 404. On a token-locked runner
  only the token that made the job can read it.
* **The default deployment is open (no token).** Anyone who can reach the address can queue a bot, which then runs in the sandbox
  on your machine. Author and computer id are self-declared (a modified client can send random ones), so a determined person gets around the
  one-job rules; the per-address limit (5 at a time) and the queue cap (20) still apply, so a few addresses can fill the queue. If that happens: stop the tunnel (`docker compose -p ssbu stop tunnel`), or lock it with `--token-file` /
  Cloudflare Access. Behind a proxy, per-address limits only work if the runner believes the proxy's `X-Forwarded-For` (below).
* Not protected: anyone can use the queue (one job at a time per author); the game is shared with
  whatever else holds `/tmp/ssbu_game.lock` (the worker waits for it and reports "queued (waiting for the game)").

## Putting it on the internet from your own PC (no VPS)

The runner runs in Docker on your PC (`docs/DOCKER.md`) and listens on `127.0.0.1:8080` only. It speaks plain HTTP; something
in front of it adds https. Two ways, both are optional services in `docker/docker-compose.yml` that are off unless you ask:

1. **Cloudflare tunnel (recommended, no router changes).** The PC dials out to Cloudflare; no port is opened, your home address
   stays hidden, https comes with it.
   * Try it, no account: `docker compose -f docker/docker-compose.yml --profile quick up -d`, then
     `docker compose -f docker/docker-compose.yml --profile quick logs tunnel-quick | grep trycloudflare` prints a random
     `https://....trycloudflare.com` address (new at every start; fine for an evening).
   * A fixed address: a free Cloudflare account and a domain on it, a named tunnel pointing at `http://runner:8080`, then
     put `TUNNEL_TOKEN=...` in `docker/.env` (git-ignored), then `docker compose -f docker/docker-compose.yml --profile tunnel up -d`.
   * Cloudflare's terms limit big video through its CDN. The API calls and the clips (about 5 MB a minute) are small, so this is
     fine for a tournament-sized group; read their current terms if you expect heavy use.
2. **Caddy on your PC with your own domain** (a free DuckDNS name works): forward ports 80 and 443 on your router to this PC, point
   the name at your home address, `SSBU_DOMAIN=bots.example.org docker compose -f docker/docker-compose.yml --profile caddy up -d`.
   Caddy gets the certificate itself (`docker/Caddyfile.pc`). This publishes your home address and two ports.

Either way the compose file tells the runner to believe the `X-Forwarded-For` of the proxy (see below), so per-address limits see the
real client. Tell people the address (it is the default of `ssbu-arena submit` if you change `DEFAULT_SERVER` in `runner_client.py`, or they set `SSBU_RUNNER_URL`); they run `ssbu-arena submit mybot`.

Verified (2026-12-01, this machine): the quick tunnel in front of the real runner container and the real game: `/healthz`
over https, the runner logging the caller's real public address, then
`ssbu-arena submit examples/starter --opponent cpu:3:pikachu --wait` through the public address returned `result.json` and a
5 MB video. Not verified: the named tunnel and Caddy with a real domain (they need your account / domain), running for days.

Only the machine is exposed: nothing secret should live on it (see the threat model), and the PC has to be on and the stack
up while contestants submit. Docker's own per-container isolation plus the bot sandbox are the layers between a submission and
your files.

## Optional: a VPS in front instead

Only if you do not want your PC reachable even through a tunnel, or want a stable name without a Cloudflare account.
Videos are small (640x360, about 5 MB a minute; the encoder is capped at 1.2 Mbit/s).

### VPS as the public front door (untested: no VPS was set up)

```
contestant --HTTPS--> VPS: Caddy :443 --> VPS 127.0.0.1:18080 ==SSH tunnel (opened from home)==> home 127.0.0.1:8080 (container)
```

1. Home: start the runner as in `docs/DOCKER.md` (it listens on `127.0.0.1:8080` only).
2. VPS: point a DNS name at it, open ports 80 and 443 (and SSH), install Caddy, copy `docker/Caddyfile.example` to
   `/etc/caddy/Caddyfile` and set the name (edit it, or `SSBU_DOMAIN` in Caddy's environment); `systemctl reload caddy`.
3. VPS: `useradd -m -s /usr/sbin/nologin tunnel`, and put the home machine's public key in its `authorized_keys` with the
   restrictions written in `docker/ssbu-tunnel.service.example` (that key can only open that one port).
4. Home: copy `docker/ssbu-tunnel.service.example` to `/etc/systemd/system/ssbu-tunnel.service`, change the `CHANGEME`s
   and the VPS name, `systemctl enable --now ssbu-tunnel`.
5. Check from outside: `curl https://bots.example.org/healthz`, then `ssbu-arena submit mybot --server https://bots.example.org`.

Behind the proxy the runner sees
Caddy's address, so it must be told to believe the `X-Forwarded-For` header Caddy sets (`--trusted-proxy NET`, repeatable,
or `SSBU_RUNNER_TRUSTED_PROXIES`; `docker-compose.yml` sets it for the Docker bridge and loopback). Without it, every
contestant shares the proxy's address and so one job slot. Only list networks that really are your proxy: a client's own
header is believed from them.
Caddy has no rate limiting built in; add a plugin or the VPS firewall if you expect abuse.

## Without Docker: systemd (not tested)

```ini
[Unit]
Description=ssbu-gym hosted runner
[Service]
User=ssbu-runner
Environment=DISPLAY=:0 SSBU_RECOMP_DIR=/opt/ssbu-recomp SSBU_RUNNER_SPOOL=/var/lib/ssbu-runner
ExecStart=/opt/ssbu-venv/bin/ssbu-arena serve --host 127.0.0.1 --max-spool-gb 5
Restart=on-failure
NoNewPrivileges=yes
[Install]
WantedBy=multi-user.target
```

## What is and is not verified (2026-12-01)

* Offline tests (`tests/test_runner.py`, `test_record.py`, `test_match_deadline.py`, `test_docker_*.py`): the limits and
  hostile inputs above, the worker with fake game/recorder/clock and real sandboxed bots, the recorder against a fake
  `ffmpeg`, the server + worker + `submit` loop on 127.0.0.1.
* With the real game, in Docker (`docs/DOCKER.md`): `submit --wait` end to end, `x11grab` capture, `h264_nvenc`, window
  location with `xdotool`, two jobs in one container, kill and restart during a job.
* `docker/Caddyfile.example`: `caddy validate` and `caddy fmt` clean (Caddy 2.11.9). Its proxy block, served as plain HTTP
  on loopback in front of the real container: `/healthz`, a video download (identical bytes), a Range request, and an
  upload over the size limit being refused.
* Caddy in front of the real runner container (2026-12-01, both on this machine, plain HTTP): `/healthz` 200, no token
  401, a 60 MB body 413 (Caddy's `request_body`), 12 bad tokens give nine 401 then 429, a valid token still works, and a
  client-supplied `X-Forwarded-For` does not reset the limit. `tests/test_runner.py` covers the proxy logic.
* The tunnel unit: `systemd-analyze verify` printed nothing about it. **Never connected.**
* **Not verified:** the real game under a bare-metal (non-Docker) runner, `libx264` fallback with the real game, the
  start-up timeout against a really hung game, HTTPS/certificates, the SSH tunnel and its key restrictions, any VPS,
  load from several contestants, running for days.
