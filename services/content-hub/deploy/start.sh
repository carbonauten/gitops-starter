#!/bin/sh
set -eu

PORT="${PORT:-8080}"
export PORT

health_check() {
  python -c "
import urllib.request
import sys
try:
    urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2)
except Exception:
    sys.exit(1)
" 2>/dev/null
}

mkdir -p /tmp/client_temp /tmp/proxy_temp /tmp/fastcgi_temp /tmp/uwsgi_temp /tmp/scgi_temp

envsubst '${PORT}' < /etc/nginx/nginx.conf.template > /etc/nginx/nginx.conf
nginx -t

# The supervisor subshell owns uvicorn, so `wait` can actually wait on its own
# child. (Previously `wait` ran in a subshell for a process started by the
# parent shell, returned immediately, and relaunched uvicorn every ~4s while the
# original was still running -> "[Errno 98] address already in use".)
(
  while true; do
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 &
    wait "$!" || true
    echo "uvicorn exited, restarting in 2s..." >&2
    sleep 2
  done
) &
SUPERVISOR_PID=$!

ready=0
for _ in $(seq 1 45); do
  if health_check; then
    ready=1
    break
  fi
  sleep 2
done

if [ "$ready" -ne 1 ]; then
  echo "uvicorn did not become ready in time" >&2
  kill "$SUPERVISOR_PID" 2>/dev/null || true
  exit 1
fi

exec nginx -g 'daemon off;'
