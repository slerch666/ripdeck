FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    RIPDECK_CONFIG_DIR=/app/config \
    DISPLAY=:0 \
    QT_QPA_PLATFORM=xcb

# Leave empty to auto-detect the latest MakeMKV release during build, or pass e.g. --build-arg MAKEMKV_VERSION=1.18.1
ARG MAKEMKV_VERSION=""
ARG MAKEMKV_BIN_VERSION=""

# 1. Install runtime tools (MKVToolNix, FFmpeg, HandBrakeCLI, eject),
#    Qt6/X11 libraries, noVNC/Xvfb GUI stack, and MakeMKV build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl wget gnupg gosu \
    python3 python3-venv python3-pip \
    mkvtoolnix \
    ffmpeg \
    handbrake-cli \
    mesa-va-drivers libva-drm2 vainfo \
    eject \
    xvfb tigervnc-standalone-server openbox novnc websockify \
    libgl1 libegl1 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 \
    libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 \
    libxcb-shape0 libxcb-xinerama0 libxcb-xfixes0 libdbus-1-3 \
    libfontconfig1 libnss3 libasound2t64 \
    fonts-noto-core fonts-noto-cjk \
    build-essential pkg-config libc6-dev libssl-dev libexpat1-dev \
    libavcodec-dev libgl1-mesa-dev qtbase5-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

# 2. Build & install MakeMKV (makemkvcon) from source
#    Resolve latest version from the MakeMKV Linux forum post, falling back to makemkv.com/download/,
#    then download tarballs + SHA256 manifest from download.makemkv.com/download/.
WORKDIR /tmp/makemkv-build
RUN set -eux; \
    UA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"; \
    fetch_file() { \
        fname="$1"; \
        for base in \
            "https://www.makemkv.com/download" \
            "https://download.makemkv.com/download" \
            "https://www.makemkv.com/download/old" \
            "https://download.makemkv.com/download/old"; do \
            if curl -fsSL -A "${UA}" -e "https://www.makemkv.com/download/" --retry 3 --retry-delay 2 "${base}/${fname}" -o "${fname}"; then \
                return 0; \
            fi; \
            rm -f "${fname}"; \
        done; \
        echo "ERROR: Failed to download ${fname} from all MakeMKV mirrors" >&2; \
        return 1; \
    }; \
    verify_sha() { \
        sha_ver="$1"; \
        target_file="$2"; \
        sha_file="makemkv-sha-${sha_ver}.txt"; \
        if [ ! -f "${sha_file}" ]; then \
            fetch_file "${sha_file}" || return 0; \
        fi; \
        if tr -d '\r' < "${sha_file}" | grep -F " ${target_file}" | grep -E "^[0-9a-fA-F]{64}[[:space:]]" > "${target_file}.sha"; then \
            sha256sum -c "${target_file}.sha"; \
        fi; \
    }; \
    OSS_VER="${MAKEMKV_VERSION}"; \
    BIN_VER="${MAKEMKV_BIN_VERSION:-${MAKEMKV_VERSION}}"; \
    if [ -z "${OSS_VER}" ] || [ -z "${BIN_VER}" ]; then \
        if curl -fsSL -A "${UA}" "https://forum.makemkv.com/forum/viewtopic.php?f=3&t=224" -o forum.html; then \
            if [ -z "${OSS_VER}" ]; then \
                OSS_VER="$(grep -oE 'makemkv-oss-[0-9]+\.[0-9]+\.[0-9]+\.tar\.gz' forum.html | head -n1 | sed -E 's/makemkv-oss-(.*)\.tar\.gz/\1/' || true)"; \
            fi; \
            if [ -z "${BIN_VER}" ]; then \
                BIN_VER="$(grep -oE 'makemkv-bin-[0-9]+\.[0-9]+\.[0-9]+\.tar\.gz' forum.html | head -n1 | sed -E 's/makemkv-bin-(.*)\.tar\.gz/\1/' || true)"; \
            fi; \
        fi; \
    fi; \
    if [ -z "${OSS_VER}" ] || [ -z "${BIN_VER}" ]; then \
        FALLBACK_VER="$(curl -fsSL -A "${UA}" "https://www.makemkv.com/download/" \
            | grep -oE 'Setup_MakeMKV_v[0-9]+\.[0-9]+\.[0-9]+\.exe' \
            | head -n1 \
            | sed -E 's/Setup_MakeMKV_v(.*)\.exe/\1/' || true)"; \
        OSS_VER="${OSS_VER:-${FALLBACK_VER}}"; \
        BIN_VER="${BIN_VER:-${FALLBACK_VER}}"; \
    fi; \
    BIN_VER="${BIN_VER:-${OSS_VER}}"; \
    test -n "${OSS_VER}"; \
    test -n "${BIN_VER}"; \
    echo "Building MakeMKV (oss=${OSS_VER}, bin=${BIN_VER})"; \
    fetch_file "makemkv-oss-${OSS_VER}.tar.gz"; \
    fetch_file "makemkv-bin-${BIN_VER}.tar.gz"; \
    verify_sha "${OSS_VER}" "makemkv-oss-${OSS_VER}.tar.gz"; \
    verify_sha "${BIN_VER}" "makemkv-bin-${BIN_VER}.tar.gz"; \
    tar -xzf "makemkv-oss-${OSS_VER}.tar.gz"; \
    tar -xzf "makemkv-bin-${BIN_VER}.tar.gz"; \
    cd "makemkv-oss-${OSS_VER}"; \
    ./configure --disable-gui; \
    make -j"$(nproc)"; \
    make install; \
    cd "../makemkv-bin-${BIN_VER}"; \
    mkdir -p tmp; \
    touch tmp/eula_accepted; \
    make -j"$(nproc)"; \
    make install; \
    ldconfig; \
    rm -rf /tmp/makemkv-build

# 3. Install RipDeck Python dependencies into /app/.venv
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN python3 -m venv /app/.venv \
    && /app/.venv/bin/pip install --no-cache-dir -r /app/requirements.txt

# 4. Copy application source & normalize entrypoint line endings for Windows checkouts
COPY . /app
RUN sed -i 's/\r$//' /app/entrypoint.sh && chmod +x /app/entrypoint.sh

EXPOSE 5800
ENTRYPOINT ["/app/entrypoint.sh"]
