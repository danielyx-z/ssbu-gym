"""``ssbu-arena serve`` (host the runner) and ``ssbu-arena submit`` (send a bot to one).

    ssbu-arena serve --spool DIR --host 127.0.0.1 --port 8080 [--allow-public] [--token-file F]
                     [--opponent cpu:7 --episodes 2 --steps 5400 --max-match-seconds 300]
    ssbu-arena submit SUBMISSION [--server URL] [--opponent cpu:9:robot] [--no-wait] [--out DIR]

``arena.py`` calls :func:`add_parsers` and :func:`dispatch`; the heavy modules load only when used.
"""
from __future__ import annotations

import argparse
import os
import sys

from ssbu_gym.runner_client import DEFAULT_SERVER, EXIT_BAD_SETUP, EXIT_OK


def add_parsers(sub) -> None:
    from ssbu_gym import runner
    d = runner.Config
    s = sub.add_parser("serve", help="host the runner: others send a bot and get a match and a video back")
    env = os.environ.get
    s.add_argument("--spool", default=env("SSBU_RUNNER_SPOOL", runner.DEFAULT_SPOOL),
                   help="where jobs are stored (env SSBU_RUNNER_SPOOL)")
    s.add_argument("--host", default=env("SSBU_RUNNER_HOST", "127.0.0.1"), help="env SSBU_RUNNER_HOST")
    s.add_argument("--port", type=int, default=int(env("SSBU_RUNNER_PORT") or 8080), help="env SSBU_RUNNER_PORT")
    s.add_argument("--token-file", default=env("SSBU_RUNNER_TOKEN_FILE"),
                   help="optional: require a bearer token (one per line; env SSBU_RUNNER_TOKEN_FILE).  Default: open, limits per address")
    s.add_argument("--allow-public", action="store_true", help="listen on a non-loopback address")
    s.add_argument("--trusted-proxy", action="append", default=[],
                   help="network of a reverse proxy whose X-Forwarded-For is believed (repeatable; env "
                        "SSBU_RUNNER_TRUSTED_PROXIES, comma separated); without it per-address limits see the proxy")
    s.add_argument("--opponent", default=d.opponent, help="cpu:<1-9>[:character]")
    s.add_argument("--episodes", type=int, default=d.episodes, help="games per match (3 stocks, 3 minutes each)")
    s.add_argument("--steps", type=int, default=d.steps, help="decisions on a game's clock (5400 = 3 minutes)")
    s.add_argument("--max-match-seconds", type=float, default=d.max_match_seconds)
    s.add_argument("--startup-timeout", type=float, default=d.startup_timeout, help="seconds the game gets to start")
    s.add_argument("--job-timeout", type=float, default=d.job_timeout, help="hard cap per job, from game start")
    s.add_argument("--max-upload-mb", type=float, default=d.max_upload_bytes / (1 << 20))
    s.add_argument("--keep", type=float, default=d.keep_hours, help="hours to keep finished jobs")
    s.add_argument("--max-queue", type=int, default=d.max_queue)
    s.add_argument("--lock", default=env("SSBU_RUNNER_LOCK", d.lock_path), help="the game lock file (env SSBU_RUNNER_LOCK)")
    s.add_argument("--max-video-seconds", type=float, default=d.max_video_seconds,
                   help="the video is the first N seconds of the match (the match goes on)")
    s.add_argument("--max-spool-gb", type=float, default=d.max_spool_bytes / (1 << 30),
                   help="delete the oldest finished jobs when the spool is bigger")
    s.add_argument("--window", help="game window size, e.g. 1280x720")
    s.add_argument("--no-video", action="store_true")
    u = sub.add_parser("submit", help="send a bot to a hosted runner (no game needed on your machine)")
    u.add_argument("submission", help="submission folder or zip")
    u.add_argument("--server", default=os.environ.get("SSBU_RUNNER_URL") or DEFAULT_SERVER,
                   help=f"the runner (default {DEFAULT_SERVER}, or SSBU_RUNNER_URL)")
    u.add_argument("--opponent", help="the CPU to play against: cpu:<level 1-9>[:<character>], e.g. cpu:5:mario "
                                      "(default: the server's)")
    u.add_argument("--seconds", type=int, help="a shorter game: 5 to 180 seconds of game time (default: the full 3-minute game)")
    u.add_argument("--hd", action="store_true", help="a 1280x720 video (about 25 MB a minute; the default is a small 640x360 one). Slower to make")
    u.add_argument("--wait", dest="wait", action="store_true", default=True, help=argparse.SUPPRESS)
    u.add_argument("--no-wait", dest="wait", action="store_false",
                   help="just upload and print the job id (default: wait, then download result.json and video.mp4)")
    u.add_argument("--out", help="folder for the downloads (default results/<bot>_v_<opponent>, e.g. results/mybot_v_cpu9-robot)")
    u.add_argument("--timeout", type=float, default=1800.0, help="give up waiting after this many seconds")


def dispatch(args) -> int:
    return serve(args) if args.cmd == "serve" else submit(args)


def submit(args) -> int:
    from ssbu_gym import runner_client
    # a host that locks its runner with --token-file gives its users the token out of band: SSBU_RUNNER_TOKEN
    return runner_client.submit(args.submission, args.server, os.environ.get("SSBU_RUNNER_TOKEN"), wait_for=args.wait,
                                out=args.out, timeout=args.timeout, opponent=args.opponent, seconds=args.seconds, hd=args.hd)


def serve(args) -> int:
    import logging
    from ssbu_gym import launch, runner, server
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(name)s %(message)s")
    try:
        tokens = server.load_tokens(args.token_file) if args.token_file else []
        server.check_bind(args.host, args.allow_public, tokens)
        window = tuple(int(v) for v in args.window.split("x")) if args.window else None
        cfg = runner.Config(spool=args.spool, opponent=args.opponent, episodes=args.episodes, steps=args.steps,
                            max_match_seconds=args.max_match_seconds, startup_timeout=args.startup_timeout,
                            job_timeout=args.job_timeout, max_upload_bytes=int(args.max_upload_mb * (1 << 20)),
                            keep_hours=args.keep, max_queue=args.max_queue, lock_path=args.lock, window=window,
                            record_video=not args.no_video, max_video_seconds=args.max_video_seconds,
                            max_spool_bytes=int(args.max_spool_gb * (1 << 30)))
        launch.find_recomp()
        service = runner.Service(cfg)
        httpd = server.make_server(service, args.host, args.port, tokens, allow_public=args.allow_public,
                                   trusted_proxies=args.trusted_proxy + [x for x in os.environ.get("SSBU_RUNNER_TRUSTED_PROXIES", "").split(",") if x.strip()])
    except (runner.RunnerError, launch.LaunchError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BAD_SETUP
    import shutil
    if cfg.record_video and shutil.which("ffmpeg") is None:
        print("warning: ffmpeg not found: matches will run without a video", file=sys.stderr)
    service.start()
    print(f"runner listening on http://{args.host}:{httpd.server_address[1]}  spool {cfg.spool}  "
          f"{cfg.episodes} games ({cfg.steps} decisions on the clock) vs {cfg.opponent}, match capped at "
          f"{cfg.max_match_seconds:.0f} s, video {cfg.max_video_seconds:.0f} s, "
          f"{'token required' if tokens else 'open (per-address limits)'}", file=sys.stderr, flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("stopping", file=sys.stderr)
    finally:
        httpd.server_close()
        service.stop()
    return EXIT_OK
