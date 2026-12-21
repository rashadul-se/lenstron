#!/bin/bash
# Starts store (127.0.0.1:8001), core (127.0.0.1:8002) and web (0.0.0.0:$PORT) in one container.
# Only web is reachable from outside. If any process dies, the whole container exits so Render restarts it.
set -eu

: "${APP_SECRET:?Set APP_SECRET in the Render Environment tab (32+ random characters)}"
if [ "${#APP_SECRET}" -lt 32 ]; then echo "APP_SECRET must be at least 32 characters" >&2; exit 1; fi

# One master secret in, four independent secrets out (HMAC-SHA256 with a different label each). Set any of the four
# yourself to override.
derive() {
  python3 -c 'import base64,hashlib,hmac,sys; print(base64.urlsafe_b64encode(hmac.new(sys.argv[1].encode(), sys.argv[2].encode(), hashlib.sha256).digest()).decode().rstrip("="))' "$APP_SECRET" "$1"
}
for pair in SERVICE_SECRET:service STORE_KEY:store-key SESSION_SECRET:session WEB_SECRET:web; do
  name="${pair%%:*}"; label="${pair##*:}"
  if [ -z "${!name:-}" ]; then value="$(derive "$label")"; export "$name=$value"; fi
done

export STORE_DB="${STORE_DB:-/app/data/dfot.sqlite3}"
export STORE_HOSTPORT=127.0.0.1:8001 CORE_HOSTPORT=127.0.0.1:8002
export NEWSROOM_TZ="${NEWSROOM_TZ:-Asia/Dhaka}" SITE_NAME="${SITE_NAME:-Daily Flaws of Tomorrow}"
mkdir -p "$(dirname "$STORE_DB")"

PORT="${PORT:-10000}"
PIDS=""
stop_all() { for p in $PIDS; do kill "$p" 2>/dev/null || true; done; wait 2>/dev/null || true; }
trap 'stop_all; exit 0' TERM INT

ready() {   # ready NAME PORT: wait up to 60 s for /healthz
  for _ in $(seq 1 60); do
    if python3 -c 'import sys,urllib.request; urllib.request.urlopen("http://127.0.0.1:%s/healthz" % sys.argv[1], timeout=2)' "$2" 2>/dev/null; then
      echo "$1 is ready"; return 0
    fi
    sleep 1
  done
  echo "$1 did not become ready" >&2; stop_all; exit 1
}

# Small thread pools keep three Python processes inside the free plan's 512 MB.
gunicorn --bind 127.0.0.1:8001 --workers 1 --threads 16 --timeout 30 --access-logfile - 'dfot_store:create_app()' & PIDS="$PIDS $!"
ready store 8001
gunicorn --bind 127.0.0.1:8002 --workers 1 --threads 8 --timeout 30 --access-logfile - 'dfot_core:create_app()' & PIDS="$PIDS $!"
ready core 8002
gunicorn --bind "0.0.0.0:${PORT}" --workers 1 --threads 8 --timeout 30 --max-requests 5000 --max-requests-jitter 500 --access-logfile - 'dfot_web:create_app()' & PIDS="$PIDS $!"
ready web "$PORT"

wait -n || true
echo "a service exited; stopping the container so Render restarts it" >&2
stop_all
exit 1
