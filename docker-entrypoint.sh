#!/usr/bin/env bash
set -euo pipefail

export DISPLAY="${DISPLAY:-:99}"
export XVFB_WHD="${XVFB_WHD:-1920x1080x24}"

cd "${APP_WORKDIR:-/app}"

Xvfb "${DISPLAY}" -screen 0 "${XVFB_WHD}" -ac +extension RANDR -nolisten tcp &
XVFB_PID=$!

cleanup() {
  kill "${XVFB_PID}" >/dev/null 2>&1 || true
  wait "${XVFB_PID}" >/dev/null 2>&1 || true
}

trap cleanup EXIT

for _ in $(seq 1 100); do
  if xdpyinfo -display "${DISPLAY}" >/dev/null 2>&1; then
    break
  fi
  sleep 0.1
done

"$@"
