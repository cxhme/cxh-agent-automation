#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"
PROJECT_DIR="$(pwd)"

echo "========================================"
echo "  Doubao Image Optimizer"
echo "========================================"
echo ""

# Detect Python
PYTHON=""
for cmd in python3 python; do
  if command -v "$cmd" &>/dev/null; then
    PYTHON="$cmd"
    break
  fi
done

if [ -z "$PYTHON" ]; then
  echo "[ERROR] Python not found. Please install Python 3.9+"
  echo "        https://www.python.org/downloads/"
  exit 1
fi

# Check Python version >= 3.9
PYVER=$($PYTHON -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
echo "Python $PYVER"

if [ "$(echo "$PYVER < 3.9" | bc 2>/dev/null || echo 1)" = "1" ]; then
  if ! $PYTHON -c "import sys; exit(0 if sys.version_info >= (3,9) else 1)" 2>/dev/null; then
    echo "[ERROR] Python 3.9+ required (found $PYVER)"
    exit 1
  fi
fi

# Virtual environment
VENV_DIR="$PROJECT_DIR/.venv"
if [ ! -d "$VENV_DIR" ]; then
  echo "Creating virtual environment..."
  $PYTHON -m venv "$VENV_DIR"
fi

# Activate (quietly)
source "$VENV_DIR/bin/activate" 2>/dev/null || true

# Install dependencies
echo "Installing dependencies..."
pip install -q -r "$PROJECT_DIR/requirements.txt" 2>/dev/null || {
  pip install -r "$PROJECT_DIR/requirements.txt"
}

echo ""
echo "Starting server..."
echo "Open http://localhost:8080 in your browser"
echo ""

# Auto-open browser
if command -v xdg-open &>/dev/null; then
  xdg-open http://localhost:8080 2>/dev/null &
elif command -v open &>/dev/null; then
  open http://localhost:8080 2>/dev/null &
fi

cd "$PROJECT_DIR"
$PYTHON -m uvicorn app:app --host 0.0.0.0 --port 8080 --log-level info

echo ""
echo "Server stopped."
