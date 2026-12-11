#!/usr/bin/env bash
# Load dist/r9lab-vocabulary.ttl into a throwaway PyST with Typesense search, check it comes
# back and is searchable (round_trip.py), then remove the containers. `just pyst-round-trip`
# and the pyst workflow both run this. Usage: tests/pyst/round-trip.sh [port]; needs `just rdf`.
set -euo pipefail
port=${1:-8741}
here=$(dirname "$0")
compose=(docker compose --progress quiet -p "r9lab-pyst-round-trip-$port" -f "$here/compose.yaml" -f "$here/search.yaml")
cleanup() {
	status=$?
	if ((status)); then "${compose[@]}" logs --tail 40 pyst typesense >&2 || true; fi
	"${compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1
}
trap cleanup EXIT
PYST_PORT=$port "${compose[@]}" up --build --detach --wait
uv run python "$here/round_trip.py" dist/r9lab-vocabulary.ttl --url "http://127.0.0.1:$port"
