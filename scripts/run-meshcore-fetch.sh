#!/bin/bash
# Periodically refresh MeshCore nodes for the static map.
# No API key. Run this on the host, writing into the directory nginx serves
# (the same tree as nodes.json). meshobserv does not need to be involved.
#
#   ./scripts/run-meshcore-fetch.sh
#   ./scripts/run-meshcore-fetch.sh /data/meshmap.net/website/meshcore_nodes.json
#   MESHCORE_FETCH_INTERVAL=600 MESHCORE_MAX_AGE_DAYS=90 ./scripts/run-meshcore-fetch.sh
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$ROOT/website/meshcore_nodes.json}"
INTERVAL="${MESHCORE_FETCH_INTERVAL:-600}"
MAX_AGE="${MESHCORE_MAX_AGE_DAYS:-90}"

while true; do
  if ! python3 "$ROOT/scripts/fetch-meshcore-nodes.py" -o "$OUT" --max-age-days "$MAX_AGE"; then
    echo "meshcore fetch failed; keeping the previous file" >&2
  fi
  sleep "$INTERVAL"
done
