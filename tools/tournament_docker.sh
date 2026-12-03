#!/bin/sh
# Run the tournament inside the runner's container: it has its own screen, so the videos show only the game,
# whatever your desktop is doing.  Needs docker/.env set up (docs/DOCKER.md).
#   tools/tournament_docker.sh ENTRIES_DIR OUT_DIR [more `ssbu-arena tournament` options]
set -eu
[ $# -ge 2 ] || { echo "usage: $0 ENTRIES_DIR OUT_DIR [options]" >&2; exit 2; }
entries=$(cd "$1" && pwd); mkdir -p "$2"; out=$(cd "$2" && pwd); shift 2
root=$(cd "$(dirname "$0")/.." && pwd)
# the container runs as SSBU_UID (docker/.env), not as you: give it, and you, access to the results folder
uid=$(sed -n 's/^SSBU_UID=//p' "$root/docker/.env"); uid=${uid:-1000}
if [ "$uid" != "$(id -u)" ]; then
    setfacl -m "u:$uid:rwx,d:u:$uid:rwx,d:u:$(id -u):rwx" "$out" ||
        { echo "cannot give user $uid access to $out (install acl, or: chmod 777 $out)" >&2; exit 2; }
fi
exec docker compose -p ssbu -f "$root/docker/docker-compose.yml" run --rm \
    -v "$entries:/entries:ro" -v "$out:/out" runner \
    ssbu-arena tournament /entries --out /out --window "${SSBU_WINDOW:-960x540}" "$@"
