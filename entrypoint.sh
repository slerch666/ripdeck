#!/usr/bin/env bash
set -euo pipefail

mkdir -p /app/config/backups /app/config/logs /app/staging /root/.MakeMKV

# Persist backups and logs inside /app/config
for item in backups logs; do
  rm -rf "/app/${item}"
  ln -sfn "/app/config/${item}" "/app/${item}"
done

# Persist config.json and profiles.json inside /app/config
for file in config.json profiles.json; do
  if [ -f "/app/config/${file}" ]; then
    ln -sf "/app/config/${file}" "/app/${file}"
  elif [ -f "/app/${file}" ] && [ ! -L "/app/${file}" ]; then
    mv "/app/${file}" "/app/config/${file}"
    ln -sf "/app/config/${file}" "/app/${file}"
  fi
done

# Optional unattended config bootstrap (set RIPDECK_AUTO_INIT=true to skip First-Run Wizard)
if [ "${RIPDECK_AUTO_INIT:-false}" = "true" ] && [ ! -f /app/config/config.json ]; then
  /app/.venv/bin/python - <<'PY'
import os
from pathlib import Path
from config_manager import ConfigManager, LibraryDestination, ProfileManager

pm = ProfileManager(Path("/app/config/profiles.json"))
cm = ConfigManager(Path("/app/config/config.json"), profile_manager=pm)
cfg = cm.load()
cfg.first_run_completed = True
cfg.staging_dir = os.environ.get("RIPDECK_STAGING_DIR", "/app/staging")
cfg.anime_root_dir = os.environ.get("RIPDECK_ANIME_DIR", "/media/anime")
cfg.movie_root_dir = os.environ.get("RIPDECK_MOVIE_DIR", "/media/movies")
cfg.tmdb_api_key = os.environ.get("TMDB_API_KEY", "")
cfg.omdb_api_key = os.environ.get("OMDB_API_KEY", "")
cfg.libraries = [
    LibraryDestination(name="Anime TV", kind="TV", root_dir=cfg.anime_root_dir),
    LibraryDestination(name="TV Shows", kind="TV", root_dir=os.environ.get("RIPDECK_TV_DIR", "/media/tv")),
    LibraryDestination(name="Movies", kind="Movie", root_dir=cfg.movie_root_dir),
]
cm.save(cfg)
PY
  ln -sf /app/config/config.json /app/config.json
  if [ -f /app/config/profiles.json ]; then
    ln -sf /app/config/profiles.json /app/profiles.json
  fi
fi

# Optional MakeMKV license/beta key injection
if [ -n "${MAKEMKV_KEY:-}" ]; then
  if [ ! -f /root/.MakeMKV/settings.conf ] || ! grep -q "app_Key" /root/.MakeMKV/settings.conf; then
    echo "app_Key = \"${MAKEMKV_KEY}\"" >> /root/.MakeMKV/settings.conf
  fi
fi

# Start virtual X11 display, window manager, VNC, and noVNC web UI on port 5800
WIDTH="${DISPLAY_WIDTH:-1920}"
HEIGHT="${DISPLAY_HEIGHT:-1080}"
rm -f /tmp/.X0-lock /tmp/.X11-unix/X0
Xvfb :0 -screen 0 "${WIDTH}x${HEIGHT}x24" -nolisten tcp &

# Wait for Xvfb socket to be ready before starting Openbox and x11vnc
for _ in $(seq 1 30); do
  if [ -S /tmp/.X11-unix/X0 ]; then
    break
  fi
  sleep 0.2
done

openbox &
x11vnc -display :0 -forever -shared -nopw -rfbport 5900 -listen 127.0.0.1 -noxdamage &
websockify --web=/usr/share/novnc/ 5800 127.0.0.1:5900 &

exec /app/.venv/bin/python /app/main.py "$@"
