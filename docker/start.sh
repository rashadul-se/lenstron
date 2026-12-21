#!/bin/bash
# One image, four ways to start it, chosen by ROLE:
#   ROLE=all    (default) database + business rules + UI in this one container: Render's free plan
#   ROLE=store  the database tier only      ROLE=core  the business-rules tier only      ROLE=web  the UI tier only
# Secrets: set APP_SECRET (32+ random characters) and the four internal secrets are derived from it, identically in every
# container that shares it. Or set SERVICE_SECRET, STORE_KEY, SESSION_SECRET and WEB_SECRET yourself.
set -eu
ROLE="${ROLE:-all}"

if [ -n "${APP_SECRET:-}" ]; then
  if [ "${#APP_SECRET}" -lt 32 ]; then echo "APP_SECRET must be at least 32 characters" >&2; exit 1; fi
  derive() {
    python3 -c 'import base64,hashlib,hmac,sys; print(base64.urlsafe_b64encode(hmac.new(sys.argv[1].encode(), sys.argv[2].encode(), hashlib.sha256).digest()).decode().rstrip("="))' "$APP_SECRET" "$1"
  }
  for pair in SERVICE_SECRET:service STORE_KEY:store-key SESSION_SECRET:session WEB_SECRET:web; do
    name="${pair%%:*}"; label="${pair##*:}"
    if [ -z "${!name:-}" ]; then value="$(derive "$label")"; export "$name=$value"; fi
  done
elif [ "$ROLE" = "all" ]; then
  echo "Set APP_SECRET (32+ random characters) in the environment" >&2; exit 1
fi

export STORE_DB="${STORE_DB:-/app/data/dfot.sqlite3}"
export NEWSROOM_TZ="${NEWSROOM_TZ:-Asia/Dhaka}" SITE_NAME="${SITE_NAME:-Daily Flaws of Tomorrow}"

case "$ROLE" in
  store)
    mkdir -p "$(dirname "$STORE_DB")"
    exec gunicorn --bind "0.0.0.0:${PORT:-8001}" --workers 1 --threads 32 --timeout 30 --access-logfile - 'dfot_store:create_app()' ;;
  core)
    : "${STORE_HOSTPORT:?ROLE=core needs STORE_HOSTPORT, for example store:8001}"
    exec gunicorn --bind "0.0.0.0:${PORT:-8002}" --workers 2 --threads 16 --timeout 30 --access-logfile - 'dfot_core:create_app()' ;;
  web)
    : "${CORE_HOSTPORT:?ROLE=web needs CORE_HOSTPORT, for example core:8002}"
    exec gunicorn --bind "0.0.0.0:${PORT:-8080}" --workers 2 --threads 16 --timeout 30 --max-requests 5000 --max-requests-jitter 500 --access-logfile - 'dfot_web:create_app()' ;;
  all) ;;
  *) echo "ROLE must be all, store, core or web (got: $ROLE)" >&2; exit 1 ;;
esac

# ---- ROLE=all: three processes in one container; only web is reachable from outside ----
export STORE_HOSTPORT=127.0.0.1:8001 CORE_HOSTPORT=127.0.0.1:8002
mkdir -p "$(dirname "$STORE_DB")"

# Persistence: bring the database back from the bucket BEFORE anything starts. If this fails the container stops, so an
# empty database can never replace a good backup.
python3 /app/persist.py restore

PORT="${PORT:-10000}"
PIDS=""
stop_all() {
  for p in $PIDS; do kill "$p" 2>/dev/null || true; done
  wait 2>/dev/null || true
  python3 /app/persist.py backup --force || echo "final backup failed" >&2   # last copy once the app has stopped writing
}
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

if [ -n "${BACKUP_S3_BUCKET:-}${BACKUP_DIR:-}" ]; then
  ( while true; do sleep "${BACKUP_INTERVAL:-60}"; python3 /app/persist.py backup || echo "backup failed; will retry" >&2; done ) & PIDS="$PIDS $!"
fi

wait -n || true
echo "a service exited; stopping the container so Render restarts it" >&2
stop_all
exit 1
