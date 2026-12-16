#!/usr/bin/env bash
set -euo pipefail

# Runtime user/group/umask configuration (prevents root-owned files on Linux/unRAID shares)
PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
UMASK="${UMASK:-002}"

if ! [[ "${PUID}" =~ ^[0-9]+$ ]]; then
  echo "[entrypoint] ERROR: PUID must be a non-negative integer (got '${PUID}')" >&2
  exit 1
fi
if ! [[ "${PGID}" =~ ^[0-9]+$ ]]; then
  echo "[entrypoint] ERROR: PGID must be a non-negative integer (got '${PGID}')" >&2
  exit 1
fi
if ! [[ "${UMASK}" =~ ^[0-7]{3,4}$ ]]; then
  echo "[entrypoint] ERROR: UMASK must be a 3- or 4-digit octal mask like 002 or 000 (got '${UMASK}')" >&2
  exit 1
fi

umask "${UMASK}"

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

# Optional MakeMKV license/beta key injection
if [ -n "${MAKEMKV_KEY:-}" ]; then
  if [ ! -f /root/.MakeMKV/settings.conf ] || ! grep -q "app_Key" /root/.MakeMKV/settings.conf; then
    echo "app_Key = \"${MAKEMKV_KEY}\"" >> /root/.MakeMKV/settings.conf
  fi
fi

TARGET_USER="root"
RUN_HOME="/root"

if [ "${PUID}" != "0" ]; then
  # Resolve or create group matching PGID (handles Ubuntu 24.04 pre-existing GID 1000 / unRAID GID 100)
  TARGET_GROUP="$(getent group "${PGID}" | cut -d: -f1 || true)"
  if [ -z "${TARGET_GROUP}" ]; then
    if getent group ripdeck >/dev/null 2>&1; then
      groupmod -g "${PGID}" ripdeck
    else
      groupadd -g "${PGID}" ripdeck
    fi
    TARGET_GROUP="ripdeck"
  fi

  # Resolve or create user matching PUID
  TARGET_USER="$(getent passwd "${PUID}" | cut -d: -f1 || true)"
  if [ -z "${TARGET_USER}" ]; then
    if id -u ripdeck >/dev/null 2>&1; then
      usermod -u "${PUID}" -g "${PGID}" ripdeck
    else
      useradd -m -u "${PUID}" -g "${PGID}" -s /bin/bash ripdeck
    fi
    TARGET_USER="ripdeck"
  else
    CURRENT_GID="$(id -g "${TARGET_USER}")"
    if [ "${CURRENT_GID}" != "${PGID}" ]; then
      usermod -g "${PGID}" "${TARGET_USER}"
    fi
  fi

  # Ensure a real, writable home directory and bridge /root/.MakeMKV for backwards compatibility
  RUN_HOME="$(getent passwd "${TARGET_USER}" | cut -d: -f6 || true)"
  if [ -z "${RUN_HOME}" ] || [ "${RUN_HOME}" = "/nonexistent" ] || [ "${RUN_HOME}" = "/" ]; then
    RUN_HOME="/home/ripdeck"
    usermod -d "${RUN_HOME}" "${TARGET_USER}" 2>/dev/null || true
  fi
  mkdir -p "${RUN_HOME}"
  chown "${PUID}:${PGID}" "${RUN_HOME}"

  chmod a+x /root
  chown -R "${PUID}:${PGID}" /root/.MakeMKV 2>/dev/null || true
  if [ "${RUN_HOME}" != "/root" ]; then
    rm -rf "${RUN_HOME}/.MakeMKV"
    ln -sfn /root/.MakeMKV "${RUN_HOME}/.MakeMKV"
  fi

  # Grant optical drive (/dev/sr*, /dev/sg*) and GPU (/dev/dri/*) access to the non-root user
  for dev in /dev/sr* /dev/sg* /dev/dri/render* /dev/dri/card*; do
    [ -e "${dev}" ] || continue
    dev_gid="$(stat -c '%g' "${dev}" 2>/dev/null || echo 0)"
    if [ "${dev_gid}" != "0" ]; then
      dev_grp="$(getent group "${dev_gid}" | cut -d: -f1 || true)"
      if [ -z "${dev_grp}" ]; then
        dev_grp="hwdev_${dev_gid}"
        groupadd -g "${dev_gid}" "${dev_grp}"
      fi
      usermod -aG "${dev_grp}" "${TARGET_USER}"
      chmod g+rw "${dev}" 2>/dev/null || true
    else
      chgrp "${PGID}" "${dev}" 2>/dev/null || true
      chmod g+rw "${dev}" 2>/dev/null || true
    fi
  done

  # Align ownership on app-managed dirs only (never recursively chown /media/* NAS shares)
  chown -R "${PUID}:${PGID}" /app/config /app/staging 2>/dev/null || true
fi

export HOME="${RUN_HOME}"
export USER="${TARGET_USER}"
export XDG_RUNTIME_DIR="/tmp/runtime-${PUID}"
mkdir -p "${XDG_RUNTIME_DIR}" /tmp/.X11-unix
chmod 700 "${XDG_RUNTIME_DIR}"
chmod 1777 /tmp/.X11-unix
if [ "${PUID}" != "0" ]; then
  chown "${PUID}:${PGID}" "${XDG_RUNTIME_DIR}"
fi

run_as_user() {
  if [ "${PUID}" = "0" ]; then
    "$@"
  else
    gosu "${TARGET_USER}" "$@"
  fi
}

echo "[entrypoint] Running RipDeck as ${TARGET_USER} (uid=${PUID} gid=${PGID} umask=${UMASK} home=${HOME})"

# Optional unattended config bootstrap (set RIPDECK_AUTO_INIT=true to skip First-Run Wizard)
if [ "${RIPDECK_AUTO_INIT:-false}" = "true" ] && [ ! -f /app/config/config.json ]; then
  run_as_user /app/.venv/bin/python - <<'PY'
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
fi

# Start TigerVNC X11+VNC server, window manager, and noVNC web UI on port 5800
WIDTH="${DISPLAY_WIDTH:-1920}"
HEIGHT="${DISPLAY_HEIGHT:-1080}"
rm -f /tmp/.X0-lock /tmp/.X11-unix/X0
run_as_user Xvnc :0 -geometry "${WIDTH}x${HEIGHT}" -depth 24 -rfbport 5900 -SecurityTypes None -interface 127.0.0.1 -AlwaysShared &

# Wait for X11 socket to be ready before starting Openbox and RipDeck
for _ in $(seq 1 30); do
  if [ -S /tmp/.X11-unix/X0 ]; then
    break
  fi
  sleep 0.2
done

run_as_user openbox &
run_as_user websockify --web=/usr/share/novnc/ 5800 127.0.0.1:5900 &

if [ "${PUID}" = "0" ]; then
  exec /app/.venv/bin/python /app/main.py "$@"
else
  exec gosu "${TARGET_USER}" /app/.venv/bin/python /app/main.py "$@"
fi
