#!/usr/bin/env bash
# End-to-end test of the hosted runner in Docker with the REAL game, through `docker compose`.
#
# No host game lock is needed: the container has its own /dev/shm, PID namespace and Xvfb display and writes only
# to its own volumes, so it can run while a game is running on the host.  It uses its own compose project
# (ssbu-test-compose: containers and volumes all start with that), submits examples/starter with
# `ssbu-arena submit --wait`, checks the video (ffprobe, luma, a frame) and takes the containers down.
# The volumes are kept (the seeded shader cache) unless CLEAN=1.
#
#   bash tools/docker_live/run.sh                          # from ssbu-gym; JOBS=2 submits two jobs to one container
#   SERVE_ARGS= bash tools/docker_live/run.sh              # the compose defaults: 2 games of 9000 decisions
#   SUBMISSION=examples/starter PORT=18080 KEEP=1 ...      # KEEP=1 leaves the runner up
set -uo pipefail
G=$(cd "$(dirname "$0")/../.." && pwd)
export RECOMP=${RECOMP:-/home/daniel/Projects/SSBU/ssbu-recomp}
export DUMP=${DUMP:-/home/daniel/Projects/SSBU/dump}
export SAVE=${SAVE:-/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin}
export SSBU_PORT=${PORT:-18080}
# SSBU_UID=12345 runs the runner as a user of its own: then a `pkill ssbu_native` on the host cannot stop its game
export SSBU_UID=${SSBU_UID:-$(id -u)} SSBU_GID=${SSBU_GID:-$(id -g)}
export SSBU_SERVE_ARGS=${SERVE_ARGS-"--episodes 1 --steps 900"}
export SSBU_IMAGE=ssbu-gym-runner:test
JOBS=${JOBS:-1}
OUT=${OUT:-/tmp/sg_logs/docker_job}
SUBMISSION=${SUBMISSION:-$G/examples/starter}
ARENA=${ARENA:-$(command -v ssbu-arena || echo /tmp/ssbu_gym_venv/bin/ssbu-arena)}
URL=http://127.0.0.1:$SSBU_PORT
PROJECT=ssbu-test-compose
compose() { docker compose -p "$PROJECT" -f "$G/docker/docker-compose.yml" "$@"; }

say() { echo "$(date +%T) $*"; }
# the host's own game(s): processes of a nested PID namespace (this or another container's) are not counted
host_game() { for p in $(pgrep -x ssbu_native); do awk -v p="$p" '/^NSpid:/ && NF==2 {printf "%s ", p}' "/proc/$p/status" 2>/dev/null; done; }

mkdir -p "$OUT"
TOKENS=$(mktemp /tmp/ssbu-test-tok.XXXXXX); export TOKENS      # mktemp: mode 0600, ours
python3 -c 'import secrets; print(secrets.token_urlsafe(24))' > "$TOKENS"
[ "$SSBU_UID" = "$(id -u)" ] || chmod 644 "$TOKENS"             # another uid must be able to read this test token

MON=
cleanup() {
  [ -z "$MON" ] || kill "$MON" 2>/dev/null
  compose logs --no-color > "$OUT/compose.log" 2>&1
  if [ "${KEEP:-0}" != 1 ]; then
    if [ "${CLEAN:-0}" = 1 ]; then compose down -v >/dev/null 2>&1; else compose down >/dev/null 2>&1; fi
    rm -f "$TOKENS"
  else
    say "left running: $URL, token file $TOKENS"
  fi
  say "host game after: $(host_game)"
}
trap cleanup EXIT

say "host game before: $(host_game)"
T0=$(date +%s)
compose up --build -d --quiet-pull 2>&1 | tail -8
for _ in $(seq 1 120); do curl -sf -m 2 "$URL/healthz" >/dev/null && break; sleep 1; done
curl -sf -m 5 "$URL/healthz" || { say "no /healthz"; compose logs --no-color | tail -30; exit 1; }
echo
say "up in $(($(date +%s) - T0)) s (build + volume seed + start)"

say "processes visible inside the container (the host's games must not be among them)"
compose exec -T runner ps -eo pid,comm
if compose exec -T runner pgrep -x ssbu_native >/dev/null; then say "FAIL: the container sees a game process"; exit 1; fi

say "doctor"
compose exec -T runner ssbu-arena doctor 2>&1 | tail -25

# peak memory of the container and the lowest MemAvailable of the machine, once per 5 s
( while sleep 5; do
    m=$(docker stats --no-stream --format '{{.MemUsage}}' "$PROJECT-runner-1" 2>/dev/null | cut -d/ -f1)
    g=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader 2>/dev/null)
    echo "$(date +%T) container=$m MemAvailable=$(awk '/MemAvailable/{printf "%.1fGiB", $2/1048576}' /proc/meminfo) gpu=$g"
  done ) > "$OUT/mem.txt" &
MON=$!

RC=0
for n in $(seq 1 "$JOBS"); do
  D=$OUT/job$n; rm -rf "$D"; mkdir -p "$D"
  say "job $n: submitting $SUBMISSION"
  T0=$(date +%s)
  # a different seed file per job, so that the second one is not answered with the first one's result (same sha256)
  S=$SUBMISSION
  if [ "$n" -gt 1 ]; then S=$(mktemp -d /tmp/ssbu-test-sub.XXXXXX); cp -r "$SUBMISSION/." "$S"; echo "# job $n $RANDOM" >> "$S/policy.py"; fi
  "$ARENA" submit "$S" --server "$URL" --token-file "$TOKENS" --wait --timeout 1800 --out "$D" ${SUBMIT_ARGS:-}
  r=$?; [ $r -eq 0 ] || RC=$r
  [ "$S" = "$SUBMISSION" ] || rm -rf "$S"
  say "job $n: submit rc=$r after $(($(date +%s) - T0)) s"
  compose exec -T runner sh -c 'cp ~/.cache/ssbu_gym/game.log /spool/last_game.log; cp ~/.cache/ssbu_gym/status.json /spool/last_status.json' 2>/dev/null
  compose cp runner:/spool/last_game.log "$D/game.log" >/dev/null 2>&1
  compose cp runner:/spool/last_status.json "$D/status.json" >/dev/null 2>&1
  compose exec -T runner sh -c 'rm -f /spool/last_game.log /spool/last_status.json' 2>/dev/null
  if [ -f "$D/video.mp4" ]; then
    ffprobe -v error -show_entries format=duration,size -show_entries stream=codec_name,width,height,nb_frames \
      -of default=noprint_wrappers=1 "$D/video.mp4"
    ffmpeg -v error -i "$D/video.mp4" -vf "signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=$D/luma.txt" -f null -
    awk -F= '/YAVG/{s+=$2;n++} END{printf "mean luma over %d frames: %.1f (black is ~16)\n", n, s/n}' "$D/luma.txt"
    DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$D/video.mp4")
    ffmpeg -v error -ss "$(awk -v d="$DUR" 'BEGIN{print d/2}')" -i "$D/video.mp4" -frames:v 1 -y "$D/frame.png" && say "frame: $D/frame.png"
  else
    say "job $n: NO video"; RC=1
  fi
  say "game log: $(grep -c 'no userfaultfd' "$D/game.log" 2>/dev/null) x 'no userfaultfd'; $(grep -ho 'frames [0-9.]*: [0-9.]* fps' "$D/game.log" 2>/dev/null | tail -3 | tr '\n' ';')"
done

say "memory (peak container / lowest available / peak GPU, sampled): see $OUT/mem.txt"
sort -t= -k2 -h -r "$OUT/mem.txt" | head -1; sort -t' ' -k3 -V "$OUT/mem.txt" | head -1

say "runner log"
compose logs --no-color runner 2>&1 | grep -v " GET /jobs/" | tail -40
exit $RC
