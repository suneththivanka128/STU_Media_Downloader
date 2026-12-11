#!/usr/bin/env bash
# STU Media Downloader — Linux/macOS Launcher
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

echo "=================================================="
echo "⚡ STU Media Downloader"
echo "=================================================="

# Check for a usable virtual environment. Virtual environments are not portable
# between machines, so recreate one whose interpreter cannot run here.
VENV_PYTHON="backend/venv/bin/python"
if [ ! -x "$VENV_PYTHON" ] || ! "$VENV_PYTHON" -c "import sys" >/dev/null 2>&1; then
    if [ -e "backend/venv" ]; then
        rm -rf "backend/venv"
    fi
    echo "📦 Creating virtual environment and installing dependencies..."
    python3 -m venv backend/venv
    ./backend/venv/bin/pip install --upgrade pip
    ./backend/venv/bin/pip install -r backend/requirements.txt
fi

# Check if port 5000 is already running
if command -v lsof >/dev/null 2>&1; then
    if lsof -Pi :5000 -sTCP:LISTEN -t >/dev/null ; then
        echo "⚠️ Port 5000 is in use. The STU backend will select another available port if needed."
    fi
fi

# Check optional acceleration & conversion tools
if ! command -v ffmpeg >/dev/null 2>&1; then
    echo "💡 [Tip] ffmpeg is recommended for video merging and audio conversion (sudo apt install ffmpeg)"
fi
if ! command -v aria2c >/dev/null 2>&1; then
    echo "💡 [Tip] aria2 is recommended for multi-connection download boost (sudo apt install aria2)"
fi

# Check and update yt-dlp
echo "🔍 Checking for yt-dlp updates (yt-dlp -U)..."
./backend/venv/bin/yt-dlp -U 2>/dev/null || true

echo "🚀 Starting backend server on http://127.0.0.1:5000 ..."

# Mode switch: Run with --dev for development mode, otherwise defaults to Production Mode
MODE_FLAG="--prod"
if [ "$1" = "--dev" ]; then
    MODE_FLAG=""
    echo "⚙️ Launching in Development Mode (debug=True)..."
fi

# [Default] Production Mode — Fast, multi-threaded WSGI server via Waitress (No dev warnings)
./backend/venv/bin/python3 backend/app.py $MODE_FLAG

# [Optional] Development Mode (Auto-reloads on file save)
# ./backend/venv/bin/python3 backend/app.py
