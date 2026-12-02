#!/usr/bin/env bash
# One-time setup, safe to rerun: makes .venv here (numpy, gymnasium) and points it at this clone.
# Afterwards: `. .venv/bin/activate` gives you ssbu-arena, ssbu-view, ssbu-watch and `import ssbu_gym` anywhere.
set -e
root="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
venv="$root/.venv"
if [ ! -f "$venv/.ready" ]; then
  echo "setup: creating $venv (downloads numpy and gymnasium once)" >&2
  python3 -m venv "$venv"
  "$venv/bin/python" -m pip install -q numpy gymnasium
  touch "$venv/.ready"
fi
site="$("$venv/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
echo "$root/src" > "$site/ssbu_gym_clone.pth"
for pair in ssbu-arena:arena ssbu-view:scripts.view ssbu-watch:watch; do
  printf '#!/bin/sh\nexec "%s/bin/python" -m ssbu_gym.%s "$@"\n' "$venv" "${pair#*:}" > "$venv/bin/${pair%%:*}"
  chmod +x "$venv/bin/${pair%%:*}"
done
echo "ready: . $venv/bin/activate" >&2
