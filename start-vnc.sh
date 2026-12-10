#!/bin/sh
set -eu

if [ -z "${VNC_PASSWORD:-}" ]; then
  echo "VNC_PASSWORD must be set" >&2
  exit 1
fi

x11vnc -storepasswd "$VNC_PASSWORD" /tmp/vncpasswd >/dev/null
exec x11vnc -display "$DISPLAY" -rfbauth /tmp/vncpasswd -rfbport 5900 -localhost -forever -shared -quiet
