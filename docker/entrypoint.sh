#!/bin/sh
# Start a private X server for the game window and the screen recording, then the command (default: the runner).
set -eu
# a killed container keeps /tmp across a restart: drop the old X server's lock, or the new one refuses to start
n=${DISPLAY#:}; n=${n%%.*}
rm -f "/tmp/.X$n-lock" "/tmp/.X11-unix/X$n"
Xvfb "$DISPLAY" -screen 0 "${SSBU_XVFB_SIZE:-1920x1080x24}" -nolisten tcp >/tmp/xvfb.log 2>&1 &
for _ in $(seq 1 50); do xdpyinfo >/dev/null 2>&1 && break; sleep 0.1; done
xdpyinfo >/dev/null 2>&1 || { echo "Xvfb did not start:"; cat /tmp/xvfb.log; exit 1; }
mkdir -p "$SSBU_RUNNER_SPOOL"
exec "$@"
