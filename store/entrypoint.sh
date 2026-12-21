#!/bin/sh
# The storage service needs write access to its data disk. Render mounts disks owned by root, so this script fixes the
# ownership once as root and then drops to an unprivileged user before starting the server.
set -eu
DIR="$(dirname "${STORE_DB:-/data/dfot.sqlite3}")"
mkdir -p "$DIR"
RUN="gunicorn --bind 0.0.0.0:${PORT:-8001} --workers 1 --threads 32 --timeout 30 --access-logfile - dfot_store:create_app()"
if [ "$(id -u)" = "0" ]; then
  chown -R 10001:0 "$DIR" && chmod 0770 "$DIR"
  exec setpriv --reuid=10001 --regid=0 --clear-groups -- $RUN
fi
exec $RUN
