#!/bin/sh
# Usage: ./start.sh [run|install|stop]
set -eu

PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
VENV_DIR="$PROJECT_DIR/.venv"
APP_HOME="${TRANSCRIDE_HOME:-$PROJECT_DIR}"
PIDFILE="$APP_HOME/runtime/server.pid"

install_app() {
    command -v python3 >/dev/null || { echo 'Python 3.12+ is required.' >&2; exit 1; }
    [ -x "$VENV_DIR/bin/python" ] || python3 -m venv "$VENV_DIR"
    "$VENV_DIR/bin/python" -m pip install -e "$PROJECT_DIR"
}

case "${1:-run}" in
    install) install_app ;;
    stop)
        if [ ! -f "$PIDFILE" ]; then echo 'Transcride Panel is not running.'; exit 0; fi
        app_pid=$(cat "$PIDFILE")
        case "$app_pid" in ''|*[!0-9]*) echo 'Invalid PID file.' >&2; exit 1 ;; esac
        app_command=$(ps -p "$app_pid" -o command= 2>/dev/null || :)
        case "$app_command" in
            *transcride_panel*|*transcride-panel*) kill -TERM "$app_pid" ;;
            *) echo 'No matching Transcride Panel process.' ;;
        esac
        rm -f "$PIDFILE"
        ;;
    run|start)
        command -v ffmpeg >/dev/null || { echo 'Install ffmpeg first: brew install ffmpeg' >&2; exit 1; }
        [ -x "$VENV_DIR/bin/python" ] || install_app
        if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
            echo 'Transcride Panel is already running. Use ./start.sh stop.' >&2
            exit 1
        fi
        export TRANSCRIDE_HOME="$APP_HOME"
        export PYTHONPATH="$PROJECT_DIR/src${PYTHONPATH:+:$PYTHONPATH}"
        exec "$VENV_DIR/bin/python" -m transcride_panel
        ;;
    *) echo "Usage: $0 [run|install|stop]" >&2; exit 2 ;;
esac
