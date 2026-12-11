#!/usr/bin/env bash
# Check the concept pages in a browser: axe at 390 and 1280 px in light and dark, no sideways
# scroll, the skip link, and the language switch. Screenshots go to the output directory.
# The real site needs `just rdf site` first; a fixture site, built here from the golden graph
# plus one Dutch label, covers a deprecated concept and the switch.
# Usage: scripts/site-check.sh [site-dir] [output-dir]
set -euo pipefail
cd "$(dirname "$0")/.."
site=$(realpath "${1:-dist/site}")
out=$(realpath -m "${2:-dist/site-check}")
mkdir -p "$out/fixture-dist" "$out/shots"
cp tests/fixtures/golden/expected.ttl "$out/fixture-dist/r9lab-vocabulary.ttl"
printf '<https://w3id.org/r9lab/vocabulary/tools/t02> <http://www.w3.org/2004/02/skos/core#altLabel> "schroevendraaier"@nl .\n' \
  >>"$out/fixture-dist/r9lab-vocabulary.ttl"
uv run --extra site r9lab-vocabulary site --dist "$out/fixture-dist" >/dev/null
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD/scripts:/scripts:ro" -v "$site:/site:ro" -v "$out:/out" \
  mcr.microsoft.com/playwright:v1.65.1-noble bash -c '
    npm i --silent --prefix /tmp/axe @axe-core/playwright@4.14.1 playwright@1.65.1 >/dev/null &&
    cp /scripts/site-check.mjs /tmp/axe/ && node /tmp/axe/site-check.mjs /site /out/fixture-dist/site /out/shots
  '
