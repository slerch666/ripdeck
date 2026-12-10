#!/usr/bin/env bash
set -euo pipefail

mkdir -p /app/config/backups /app/config/logs /app/staging /root/.MakeMKV

# Persist backups and logs inside /app/config
for item in backups logs; do
  rm -rf "/app/${item}"
  ln -sfn "/app/config/${item}" "/app/${item}"
done

# Persist config.json and profiles.json inside /app/config
# Always create the symlinks (even before first-run creates the target files) so
# ConfigManager.save() and ProfileManager.save() write directly to /app/config/.
for file in config.json profiles.json; do
  if [ -f "/app/${file}" ] && [ ! -L "/app/${file}" ] && [ ! -f "/app/config/${file}" ]; then
    mv "/app/${file}" "/app/config/${file}"
  else
    rm -f "/app/${file}"
  fi
  ln -sfn "/app/config/${file}" "/app/${file}"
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

# Start TigerVNC X11+VNC server, window manager, and noVNC web UI on port 5800
WIDTH="${DISPLAY_WIDTH:-1920}"
HEIGHT="${DISPLAY_HEIGHT:-1080}"
rm -f /tmp/.X0-lock /tmp/.X11-unix/X0
Xvnc :0 -geometry "${WIDTH}x${HEIGHT}" -depth 24 -rfbport 5900 -SecurityTypes None -interface 127.0.0.1 -AlwaysShared &

# Wait for X11 socket to be ready before starting Openbox and RipDeck
for _ in $(seq 1 30); do
  if [ -S /tmp/.X11-unix/X0 ]; then
    break
  fi
  sleep 0.2
done

openbox &
websockify --web=/usr/share/novnc/ 5800 127.0.0.1:5900 &

exec /app/.venv/bin/python /app/main.py "$@"
