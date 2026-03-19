#!/bin/bash
# PumpDash startup script — launches Python backend + Tauri app

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$SCRIPT_DIR/backend"
VENV="$BACKEND_DIR/venv/bin/activate"

echo "🩸 Starting PumpDash..."

# Start Python backend
echo "  Starting Python backend on :8765..."
source "$VENV"
cd "$BACKEND_DIR"
python3 -m uvicorn server:app --host 127.0.0.1 --port 8765 &
BACKEND_PID=$!
echo "  Backend PID: $BACKEND_PID"

# Wait for backend to be ready
for i in {1..10}; do
  if curl -s http://127.0.0.1:8765/health > /dev/null 2>&1; then
    echo "  Backend ready!"
    break
  fi
  sleep 0.5
done

# Start Tauri app
echo "  Launching PumpDash app..."
cd "$SCRIPT_DIR"
open "$SCRIPT_DIR/src-tauri/target/release/bundle/macos/PumpDash.app" 2>/dev/null || {
  echo "  App bundle not found, running dev mode..."
  export PATH="$HOME/.cargo/bin:$PATH"
  npx tauri dev &
}

# Cleanup on exit
cleanup() {
  echo "  Shutting down backend..."
  kill $BACKEND_PID 2>/dev/null
}
trap cleanup EXIT

wait