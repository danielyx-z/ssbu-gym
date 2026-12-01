#!/bin/sh
# One-shot, as root, no network: hand the named volumes to the runner's user ($OWNER = uid:gid) and copy the host's
# shader cache (/seed-cache, read-only) into the container's cache volume the first time.
set -eu
: "${OWNER:?}"
marker=/v/cache/.ssbu_seeded
if [ ! -e "$marker" ]; then
    echo "seeding the shader cache from the host's build (once, a few GB)"
    cp -a /seed-cache/. /v/cache/
    : > "$marker"
fi
# -h: never follow a symlink out of a volume
for d in /v/cache /v/logs /v/home /v/spool; do
    chown -Rh "$OWNER" "$d"
done
echo "volumes ready for $OWNER"
