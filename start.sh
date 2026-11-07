#!/bin/sh
# Transcride Panel — local launcher.
#
# Usage:
#   ./start.sh [install|build|run|stop]
#
#   install   Create the Python venv and install backend deps (pip -e .).
#   build     Build the frontend (npm install + vite build) into frontend/dist.
#   run       Start the backend (which also serves the built frontend).
#             Requires MongoDB to be running (see docker-compose.yml or local mongod).
#   stop      Stop a previously started backend (and any local mongod).
#
# The panel is disk-free: uploads are held in memory, results live in MongoDB.
# There is no userdata/ directory of any kind.
set -eu

PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
VENV_DIR="$PROJECT_DIR/.venv"
LOGS_DIR="$PROJECT_DIR/.logs"
PIDFILE="$LOGS_DIR/server.pid"
MONGO_LOG="$LOGS_DIR/mongod.log"
MONGO_PID="$LOGS_DIR/mongod.pid"

log() { printf '[start] %s\n' "$*"; }

have() { command -v "$1" >/dev/null 2>&1; }

install_app() {
    have python3 || { echo 'Python 3.12+ is required.' >&2; exit 1; }
    [ -x "$VENV_DIR/bin/python" ] || python3 -m venv "$VENV_DIR"
    "$VENV_DIR/bin/python" -m pip install --upgrade pip >/dev/null
    "$VENV_DIR/bin/python" -m pip install -e "$PROJECT_DIR"
    log 'backend dependencies installed.'
}

build_frontend() {
    have node || { echo 'Node 20+ is required for the frontend (brew install node).' >&2; exit 1; }
    have npm || { echo 'npm is required for the frontend.' >&2; exit 1; }
    log 'building frontend (npm install + vite build)…'
    ( cd "$PROJECT_DIR/frontend" && npm install --no-fund --no-audit && npm run build )
    log 'frontend built into frontend/dist.'
}

stop_backend() {
    if [ ! -f "$PIDFILE" ]; then log 'backend is not running.'; return 0; fi
    app_pid=$(cat "$PIDFILE")
    case "$app_pid" in ''|*[!0-9]*) log 'invalid PID file.'; rm -f "$PIDFILE"; return 0 ;; esac
    app_command=$(ps -p "$app_pid" -o command= 2>/dev/null || :)
    case "$app_command" in
        *transcride*) kill -TERM "$app_pid" 2>/dev/null || true; log "stopped backend (pid $app_pid)." ;;
        *) log 'no matching transcride process found.' ;;
    esac
    rm -f "$PIDFILE"
}

stop_mongo() {
    if [ -f "$MONGO_PID" ]; then
        mp=$(cat "$MONGO_PID")
        case "$mp" in ''|*[!0-9]*) : ;; *)
            ps -p "$mp" -o command= 2>/dev/null | grep -q mongod && { kill -TERM "$mp" 2>/dev/null || true; log "stopped local mongod (pid $mp)."; }
            ;;
        esac
        rm -f "$MONGO_PID"
    fi
}

# Ensure MongoDB is reachable. Tries Docker first, then falls back to a local mongod binary.
ensure_mongo() {
    # Already reachable?
    if "$VENV_DIR/bin/python" - <<'PY' 2>/dev/null
import sys
try:
    from pymongo import MongoClient
    c = MongoClient(serverSelectionTimeoutMS=800)
    c.admin.command('ping')
except Exception:
    sys.exit(1)
PY
    then
        log 'mongo already reachable.'
        return 0
    fi

    if have docker && docker info >/dev/null 2>&1; then
        log 'starting MongoDB via Docker…'
        ( cd "$PROJECT_DIR" && docker compose up -d mongo ) || true
        sleep 2
        return 0
    fi

    if have mongod; then
        log 'Docker unavailable; booting a local mongod…'
        mkdir -p "$LOGS_DIR"
        local dbdir="$PROJECT_DIR/.mongo-data"
        mkdir -p "$dbdir"
        nohup mongod --dbpath "$dbdir" --bind_ip 127.0.0.1 --port 27017 \
            >"$MONGO_LOG" 2>&1 &
        echo $! >"$MONGO_PID"
        # Wait until it accepts connections.
        i=0
        until "$VENV_DIR/bin/python" - <<'PY' 2>/dev/null
from pymongo import MongoClient
c = MongoClient(serverSelectionTimeoutMS=500)
c.admin.command('ping')
PY
        do
            i=$((i + 1))
            [ "$i" -ge 40 ] && { log "mongod failed to start; see $MONGO_LOG"; exit 1; }
            sleep 0.5
        done
        log "local mongod running (pid $(cat "$MONGO_PID"))."
        return 0
    fi

    log 'ERROR: MongoDB is required but neither Docker nor mongod is available.' >&2
    log '       Start Docker (docker compose up -d mongo), or: brew install mongodb-community' >&2
    exit 1
}

case "${1:-run}" in
    install) install_app ;;
    build) build_frontend ;;
    stop)
        stop_backend
        stop_mongo
        ;;
    run|start)
        have ffmpeg || { echo 'Install ffmpeg first: brew install ffmpeg' >&2; exit 1; }
        [ -x "$VENV_DIR/bin/python" ] || install_app
        # Always make sure the frontend bundle is present so the backend can serve it.
        [ -f "$PROJECT_DIR/frontend/dist/index.html" ] || build_frontend
        if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
            log 'backend is already running. Use ./start.sh stop.' >&2
            exit 1
        fi
        ensure_mongo
        mkdir -p "$LOGS_DIR"
        log "starting Transcride Panel → ${TRANSCRIDE_HOST:-127.0.0.1}:${TRANSCRIDE_PORT:-8787}"
        # Run in the background so we can record the PID for `stop`.
        "$VENV_DIR/bin/python" -m transcride >/dev/null 2>&1 &
        echo $! >"$PIDFILE"
        sleep 1
        if kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
            log "backend started (pid $(cat "$PIDFILE")). Stop with ./start.sh stop or Ctrl+C."
            # Follow the process so Ctrl+C stops it too.
            trap 'stop_backend; stop_mongo' INT TERM
            wait "$(cat "$PIDFILE")"
        else
            log 'backend failed to start; check the output above.' >&2
            exit 1
        fi
        ;;
    *) echo "Usage: $0 [install|build|run|stop]" >&2; exit 2 ;;
esac
