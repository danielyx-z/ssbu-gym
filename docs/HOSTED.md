# Hosted runner: send a bot, get a match and a video

For people without the game: `ssbu-arena submit` uploads a bot to a machine that has it, which plays one short match
against the CPU and sends back `result.json` and a video. It is **dev feedback only**: a hosted run is never rankable
(`"rankable": false` in the result). Contestants who train locally keep using `ssbu-arena run`.

## Contestant

```bash
export SSBU_RUNNER_URL=http://host:8080 SSBU_RUNNER_TOKEN=...     # or --server / --token-file
ssbu-arena submit mybot --wait --out results/                    # a folder is checked and packed; a zip is sent as is
```

`submit` runs `ssbu-arena check` locally first, so a broken bot never leaves your machine. With `--wait` it polls
(backing off, 30 min client timeout by default), then downloads `result.json` and `video.mp4` and prints per-episode
scores, faults, late decisions and whether the match was time-capped. Exit codes: 0 complete, 1 bad bot, 2 setup/network
error, 3 incomplete or time-capped. Sending the same zip twice returns the same job.

## Host

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(24))' >> tokens.txt     # one token per contestant
ssbu-arena serve --spool /var/lib/ssbu-runner --host 127.0.0.1 --port 8080 \
    [--token-file tokens.txt --allow-public] [--opponent cpu:7 --episodes 6 --steps 900] \
    [--max-match-seconds 180 --max-video-seconds 60 --max-spool-gb 5 --keep 48]
```

Flags also read `SSBU_RUNNER_SPOOL`, `_LOCK`, `_HOST`, `_PORT`, `_TOKEN_FILE`. Logs go to stderr. `DISPLAY` (default
`:0`) must show the game window; the game needs the usual setup (`ssbu-arena doctor`). Run it as an unprivileged user on a
machine with no secrets. The service **refuses to start** without the sandbox (Landlock ABI 4+), and refuses a non-loopback
address without both `--allow-public` and a token file.

### Endpoints

| | |
|---|---|
| `POST /submit` | body = the zip, `Content-Length` required |
| `GET /jobs/<id>` | `queued\|validating\|running\|done\|failed\|rejected`, queue position, timestamps, a short message |
| `GET /jobs/<id>/result.json`, `/video.mp4` | the result; the video (Range supported, `Cache-Control: private, max-age=3600`, `Content-Disposition: inline; filename="<id>.mp4"`) |
| `GET /healthz` | liveness, no token needed |

### Limits (defaults)

Upload 50 MB, declared unpacked size 200 MB, 5000 entries; 1 queued+running job per client (token, else IP), 20 in the queue,
20 submissions per client per hour, 10 failed tokens per minute per address, 64 open connections. Match: wall-clock cap 180 s
(game start-up excluded: 150 s of its own; whole job hard cap 8 min). Video: the **first 60 s** of the match, at most 50 MB;
the match continues after the video ends. Retention: finished jobs deleted after 48 h and, when the spool is over
`--max-spool-gb`, oldest finished jobs first (never queued or running ones).

### The match cap

Episodes (default 6 x 900 steps vs `cpu:7`) are played until 180 s are used. No episode starts if the longest finished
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
* Jobs are visible only to the token (or IP) that made them; unknown, foreign and malformed ids all give the same 404.
* Tokens are bearer secrets over plain HTTP: put TLS in front of any public use. Without a token file, per-client limits are
  by IP, which a proxy hides: the proxy must not collapse everyone into one address.
* Not protected: a contestant with a valid token can still use the queue (one job at a time); the game is shared with
  whatever else holds `/tmp/ssbu_game.lock` (the worker waits for it and reports "queued (waiting for the game)").

## Serving videos from your own machine

The server speaks **plain HTTP**; TLS has to come from whatever sits in front of it. Videos are small (60 s of H.264, a few
MB), so bandwidth is modest. Options, none of them verified here:

* **Direct, with Caddy and a domain**: Caddy as reverse proxy to `127.0.0.1:8080` with automatic certificates; needs a
  forwarded port and a reachable address.
* **A small VPS as reverse proxy**, reaching the home machine over a WireGuard or SSH tunnel, so the home address stays hidden.
* **Tailscale**: only people on your tailnet (or shared nodes) can reach it; fine for a small group, not for the public.

Cloudflare's free CDN/tunnel terms are said to restrict serving video; this is being checked and is not settled, so do not
rely on it before reading their current terms.

## systemd (text only, not tested)

```ini
[Unit]
Description=ssbu-gym hosted runner
[Service]
User=ssbu-runner
Environment=DISPLAY=:0 SSBU_RECOMP_DIR=/opt/ssbu-recomp SSBU_RUNNER_SPOOL=/var/lib/ssbu-runner
ExecStart=/opt/ssbu-venv/bin/ssbu-arena serve --token-file /etc/ssbu-runner/tokens --max-spool-gb 5
Restart=on-failure
NoNewPrivileges=yes
[Install]
WantedBy=multi-user.target
```

## What is and is not verified

Verified offline (`tests/test_runner.py`, `test_record.py`, `test_match_deadline.py`): every limit and hostile input above,
the worker with fake game/recorder/clock and real sandboxed bots, the recorder against a fake `ffmpeg`, the full
server + worker + `submit` loop on 127.0.0.1. **Not verified:** the real game under the runner, real `x11grab` capture,
real `h264_nvenc`/`libx264` output, window location with `xdotool`, the 150 s start-up timeout against a real hung game,
behaviour behind a proxy or in a container, and anything about a public deployment.

## Recommended deployment: Docker + a free VPS as the public front door

On one machine, run the runner in the container from `docs/DOCKER.md` (private `/dev/shm`, so it cannot collide with a game
you run yourself). Do not open a port at home. Instead your machine makes an outbound tunnel to a small free VPS that
terminates TLS:

```
contestant --HTTPS--> VPS (Caddy) <--reverse SSH / WireGuard tunnel-- your machine (runner on 127.0.0.1:8080)
```

On the VPS, a `Caddyfile` such as:

```
bots.example.org {
    request_body { max_size 50MB }
    reverse_proxy 127.0.0.1:18080
}
```

and from your machine (keeps retrying; use a key that can only open this port):

```bash
autossh -M 0 -N -R 127.0.0.1:18080:127.0.0.1:8080 tunnel@vps.example.org
```

Caddy gets its certificate automatically. Add per-IP rate limiting with a Caddy rate-limit plugin if you expect abuse.
Not verified: this exact setup, and the current terms of any free VPS or tunnel provider; check them before relying on one.
Cloudflare's free CDN/Tunnel terms restrict serving video, so do not route the match videos through it.
