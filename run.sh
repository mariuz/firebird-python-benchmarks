#!/usr/bin/env bash
# Runs everything: starts each Firebird server in Docker, runs the benchmark and the checks against it,
# then writes docs/data/<date>.json and docs/index.html.
#
#   ./run.sh                      all servers
#   SERVERS="5 6-snapshot" ./run.sh
#
# Needs: Docker, Python 3.10 or newer with venv. Linux x86-64 (the client library is taken from the Docker image).
set -euo pipefail
cd "$(dirname "$0")"

SERVERS=${SERVERS:-"3 4 5 6-snapshot"}      # tags of the official image firebirdsql/firebird
PORT=${PORT:-13060}
CLIENT_TAG=${CLIENT_TAG:-5}                  # the image the fbclient library is copied from
PY=.venv/bin/python

if [ ! -x "$PY" ]; then python3 -m venv .venv; fi
$PY -m pip -q install --upgrade pip
$PY -m pip -q install --upgrade -r requirements.txt

# firebird-driver needs the fbclient library: copy it out of the official image
if [ ! -e client/lib/libfbclient.so.2 ]; then
  docker pull -q "firebirdsql/firebird:$CLIENT_TAG" >/dev/null
  cid=$(docker create "firebirdsql/firebird:$CLIENT_TAG")
  mkdir -p client
  docker cp "$cid:/opt/firebird/lib" client/ >/dev/null
  docker cp "$cid:/opt/firebird/firebird.msg" client/ >/dev/null
  docker rm "$cid" >/dev/null
fi
export FIREBIRD="$PWD/client" LD_LIBRARY_PATH="$PWD/client/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
FBCLIENT="$PWD/client/lib/libfbclient.so.2"

rm -rf work; mkdir -p work
for tag in $SERVERS; do
  name="fbpybench-$tag"
  echo "== Firebird $tag"
  docker pull -q "firebirdsql/firebird:$tag" >/dev/null
  docker rm -f "$name" >/dev/null 2>&1 || true
  docker run -d --name "$name" -p "127.0.0.1:$PORT:3050" -e FIREBIRD_ROOT_PASSWORD=masterkey -e FIREBIRD_CONF_WireCrypt=Enabled "firebirdsql/firebird:$tag" >/dev/null
  trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT
  $PY bench.py --port "$PORT" --wait 90 --fbclient "$FBCLIENT" --json "work/bench-$tag.json" ${BENCH_ARGS:-}
  echo "-- without wire encryption"
  $PY bench.py --port "$PORT" --no-crypt --runs 3 --fbclient "$FBCLIENT" --json "work/plain-$tag.json" ${BENCH_ARGS:-}
  $PY tpcc.py --port "$PORT" --fbclient "$FBCLIENT" --json "work/tpcc-$tag.json" ${TPCC_ARGS:-}
  case "$tag" in
    3*) ;;                                   # the checks use Firebird 4 types
    *) $PY checks.py "$PORT" "$FBCLIENT" "work/checks-$tag.json" > "work/checks-$tag.txt" || echo "checks failed to run on $tag"
       tail -2 "work/checks-$tag.txt" ;;
  esac
  docker rm -f "$name" >/dev/null
done
trap - EXIT

$PY render.py --collect work --client-tag "$CLIENT_TAG"
echo "Done: docs/index.html"
