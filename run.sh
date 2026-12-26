#!/bin/bash
# Quentra Startup Script
# Runs the unified FastAPI server on 127.0.0.1:8080 (backend APIs, Binance WebSocket, and React frontend).
# Set HOST or PORT to change it. HOST=0.0.0.0 exposes the server to the network without HTTPS.

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8080}"

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR/backend" || exit 1

echo "=========================================================="
echo "    QUENTRA - ALGO STRATEGY HUB & REAL-TIME ANALYTICS"
echo "=========================================================="
echo "Starting Backend & Binance WebSocket on http://$HOST:$PORT..."

exec python3 -m uvicorn main:app --host "$HOST" --port "$PORT"
