#!/usr/bin/env bash
set -u

cd "$(dirname "$0")" || exit 1

# Ensure Homebrew paths (Apple Silicon + Intel) are on PATH when launched from Finder
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

VENV_DIR="$PWD/.venv"
VENV_PYTHON="$VENV_DIR/bin/python"

pause_on_error() {
    echo ""
    read -r -p "Press Enter to close this window..."
}

find_python() {
    for candidate in python3.12 python3.11 python3.13 python3.10 python3; do
        if command -v "$candidate" >/dev/null 2>&1; then
            if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
                command -v "$candidate"
                return 0
            fi
        fi
    done
    return 1
}

if [ ! -x "$VENV_PYTHON" ]; then
    PYTHON_BIN="$(find_python || true)"
    if [ -z "$PYTHON_BIN" ]; then
        echo "[ERROR] Python 3.10+ was not found."
        echo "Install it via Homebrew:  brew install python@3.12"
        echo "See MAC_SETUP.md for the full setup guide."
        pause_on_error
        exit 1
    fi

    echo "[RipDeck] Creating local Python virtual environment with $PYTHON_BIN..."
    if ! "$PYTHON_BIN" -m venv "$VENV_DIR"; then
        echo "[ERROR] Failed to create .venv."
        pause_on_error
        exit 1
    fi

    echo "[RipDeck] Installing PySide6 dependencies from requirements.txt..."
    if ! "$VENV_PYTHON" -m pip install --upgrade pip; then
        echo "[ERROR] Failed to upgrade pip."
        pause_on_error
        exit 1
    fi
    if ! "$VENV_PYTHON" -m pip install -r "$PWD/requirements.txt"; then
        echo "[ERROR] Failed to install dependencies from requirements.txt."
        pause_on_error
        exit 1
    fi
fi

echo "[RipDeck] Launching RipDeck..."
"$VENV_PYTHON" "$PWD/main.py" "$@"
EXIT_CODE=$?
if [ "$EXIT_CODE" -ne 0 ]; then
    echo ""
    echo "[ERROR] RipDeck exited with code $EXIT_CODE."
    pause_on_error
fi
exit "$EXIT_CODE"
