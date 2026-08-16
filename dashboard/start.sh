#!/bin/bash
# PumpDash startup script — launches Python backend + Tauri app
set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$SCRIPT_DIR/backend"
VENV="$BACKEND_DIR/venv/bin/activate"
APP_BUNDLE="$SCRIPT_DIR/src-tauri/target/release/bundle/macos/PumpDash.app"

echo "🩸 Starting PumpDash..."

# Bundled app spawns its own backend sidecar, just launch it
if [ -d "$APP_BUNDLE" ]; then
  echo "  Launching PumpDash app..."
  open "$APP_BUNDLE"
  exit 0
fi

# Dev fallback: start the venv backend, then tauri dev
if [ ! -f "$VENV" ]; then
  echo "  Error: backend venv not found at $VENV"
  echo "  Create it with: python3 -m venv \"$BACKEND_DIR/venv\" and install backend/requirements.txt"
  exit 1
fi

echo "  Starting Python backend on :8765..."
source "$VENV"
cd "$BACKEND_DIR"
python3 -m uvicorn server:app --host 127.0.0.1 --port 8765 &
BACKEND_PID=$!
echo "  Backend PID: $BACKEND_PID"

# Cleanup on exit
cleanup() {
  echo "  Shutting down backend..."
  kill $BACKEND_PID 2>/dev/null
}
trap cleanup EXIT INT TERM

# Wait for backend to be ready
BACKEND_READY=0
for i in {1..10}; do
  if curl -s http://127.0.0.1:8765/health > /dev/null 2>&1; then
    echo "  Backend ready!"
    BACKEND_READY=1
    break
  fi
  sleep 0.5
done

if [ "$BACKEND_READY" -ne 1 ]; then
  echo "  Error: backend never responded on :8765"
  exit 1
fi

echo "  App bundle not found, running dev mode..."
cd "$SCRIPT_DIR"
export PATH="$HOME/.cargo/bin:$PATH"
npx tauri dev
