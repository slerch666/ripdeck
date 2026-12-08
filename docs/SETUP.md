# Setup, Configuration & Credits

Complete installation instructions for Windows, macOS, and Linux, plus API keys, Settings reference, Docker status, and third-party tool acknowledgments.

> Just want to rip your first disc in 5 minutes? Start with the **[Quick Start Guide](QUICKSTART.md)**.

---

## Table of Contents

- [1. Prerequisites Overview](#1-prerequisites-overview)
- [2. Platform Installation](#2-platform-installation)
  - [Windows](#windows)
  - [macOS](#macos)
  - [Linux](#linux)
- [3. Launching & Guided Setup Wizard](#3-launching--guided-setup-wizard)
- [4. Settings Reference](#4-settings-reference)
- [5. Metadata API Keys (TMDB & OMDb)](#5-metadata-api-keys-tmdb--omdb)
- [6. NAS & Docker Note](#6-nas--docker-note)
- [7. Third-Party Tools & Acknowledgments](#7-third-party-tools--acknowledgments)

---

## 1. Prerequisites Overview

| Tool | Required? | Purpose | Executable |
| :--- | :--- | :--- | :--- |
| **Python 3.10+** | **Required** | Runs RipDeck and its local `.venv` (`PySide6`) | `python` / `python3` / `py -3` |
| **MakeMKV** | **Required** | Optical drive detection, disc scanning, and ripping | `makemkvcon64.exe` (Win) / `makemkvcon` (macOS/Linux) |
| **MKVToolNix** | **Required** | Track inspection, chapter extraction, remuxing, and splitting | `mkvmerge` + `mkvextract` |
| **FFmpeg** | Optional | Lossless PCM/LPCM → FLAC audio conversion | `ffmpeg` |
| **HandBrakeCLI** | Optional | Video compression in Tab 3 (`3. Compress Video`) and auto-compress | `HandBrakeCLI` |

> **Important:** `mkvextract` must sit in the same directory as `mkvmerge` (the default for every standard MKVToolNix install) so RipDeck can read exact chapter timestamps during inspection.

---

## 2. Platform Installation

### Windows

1. **Python 3.10+:** Install from [python.org](https://www.python.org/downloads/) (check **Add python.exe to PATH**) or via winget:
   ```powershell
   winget install Python.Python.3.12
   ```
2. **Required tools:**
   - **MakeMKV:** Download and install from [makemkv.com](https://www.makemkv.com/). Default path: `C:\Program Files (x86)\MakeMKV\makemkvcon64.exe`.
   - **MKVToolNix:** Install from [mkvtoolnix.download](https://mkvtoolnix.download/) or via winget:
     ```powershell
     winget install MoritzBunkus.MKVToolNix
     ```
     Default path: `C:\Program Files\MKVToolNix\mkvmerge.exe`.
3. **Optional tools:**
   - **FFmpeg:**
     ```powershell
     winget install Gyan.FFmpeg
     ```
   - **HandBrakeCLI:** Download the Command Line Version from [handbrake.fr/downloads2.php](https://handbrake.fr/downloads2.php) and extract `HandBrakeCLI.exe` (for example to `C:\Program Files\HandBrake\HandBrakeCLI.exe` or anywhere on `PATH`).
4. **Launch:** Double-click **`Run.bat`** in the repository root. It creates `.venv`, installs `PySide6` from `requirements.txt`, and starts RipDeck.
   - Or manually from PowerShell:
     ```powershell
     py -3 -m venv .venv
     .\.venv\Scripts\pip install -r requirements.txt
     .\.venv\Scripts\python main.py
     ```

---

### macOS

1. **Python 3.10+ & Homebrew tools:**
   ```bash
   brew install python@3.12 mkvtoolnix
   brew install --cask makemkv
   ```
   - MakeMKV's CLI binary lives inside the app bundle at `/Applications/MakeMKV.app/Contents/MacOS/makemkvcon`.
2. **Optional tools:**
   ```bash
   brew install ffmpeg handbrake
   ```
   *(Homebrew's `handbrake` formula installs `HandBrakeCLI`.)*
3. **Create `.venv` and launch:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   python main.py
   ```
4. If MakeMKV isn't auto-detected on first launch, open **Settings...** and point **MakeMKV** to `/Applications/MakeMKV.app/Contents/MacOS/makemkvcon`.

---

### Linux

1. **Python 3.10+ & Qt/MKVToolNix packages:**
   - **Debian / Ubuntu:**
     ```bash
     sudo apt update
     sudo apt install python3 python3-venv python3-pip mkvtoolnix
     ```
   - **Fedora:**
     ```bash
     sudo dnf install python3 python3-pip mkvtoolnix
     ```
   - **Arch Linux:**
     ```bash
     sudo pacman -S python mkvtoolnix-cli
     ```
2. **MakeMKV:** Install `makemkvcon` via your distro's MakeMKV package, Flatpak/PPA, or the official [MakeMKV Linux build instructions](https://forum.makemkv.com/forum/viewtopic.php?f=3&t=224).
   - Ensure your user has read/write access to optical drives (typically the `cdrom` or `optical` group, e.g., `sudo usermod -aG cdrom $USER`).
3. **Optional tools:**
   - **Debian / Ubuntu:** `sudo apt install ffmpeg handbrake-cli`
   - **Fedora:** `sudo dnf install ffmpeg HandBrake-cli` *(via RPM Fusion)*
   - **Arch Linux:** `sudo pacman -S ffmpeg handbrake-cli`
4. **Create `.venv` and launch:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   python main.py
   ```

---

## 3. Launching & Guided Setup Wizard

All personal settings (`config.json`) and custom profiles (`profiles.json`) are stored locally in the project folder and excluded from Git via `.gitignore`.

On a fresh install (when `config.json` does not exist yet), the **3-step Guided Setup Wizard** opens automatically:

1. **Step 1 — Language, Folders & Starter Templates:** Confirms your OS-detected default language (or lets you override it), sets your **Anime TV**, **TV Shows**, and **Movies** folders, and lets you choose whether to keep the 6 built-in profiles visible in main dropdowns.
2. **Step 2 — Media Preferences:** Multi-select the disc types you rip (**Episodic Anime**, **Regular TV Shows**, **Movies**) and set your preferred audio and subtitle styles.
3. **Step 3 — Review & Startup Default:** Previews the custom profile(s) RipDeck will generate and lets you pick your **Default Startup Profile**.

You can re-run the wizard anytime via **Settings... → Run Setup Wizard...** (with an automatic backup snapshot saved beforehand).

---

## 4. Settings Reference

Click **Settings...** in the top-right bar to configure:

- **Tool Paths:** Verify green `Found` badges for **MakeMKV**, **MKVToolNix**, **FFmpeg (optional)**, and **HandBrakeCLI (optional)**. Click **Auto-Detect Tools** or **Browse...** to set custom paths. Also supports a custom MakeMKV `.mmcp.xml` conversion profile if needed.
- **Local Staging Folder:** Keep this on a fast local SSD. Rips write temporarily to staging, while final muxed/split files write **directly to your destination library** to halve SSD writes.
- **Library Destinations (`Add Library...` / `Edit...` / `Remove`):**
  - Manage **Anime TV**, **TV Shows**, **Movies**, or any number of custom libraries (e.g., `4K Movies`, `Documentaries`).
  - TV libraries write episodes to `<Root>\<Series Title>\Season <XX>\` and extras to `<Root>\<Series Title>\<Extra Type>\`.
  - Movie libraries write to `<Root>\<Title> (<Year>) {imdb-ttXXXXXXX}\` (or `[imdbid-ttXXXXXXX]` for Jellyfin).
  - Each library can optionally bind its own default profile.
- **Media Server Naming:** Choose **Plex** (`{imdb-ttXXXXXXX}`, default) or **Jellyfin** (`[imdbid-ttXXXXXXX]`).
- **Notification Sounds:** Play a notification chime when a disc finishes ripping or pauses for manual review.
- **Backup / Restore...:** Create or restore timestamped snapshots of `config.json` and `profiles.json` stored in `backups/`.
- **Map Network Share / Linux Mount...:** Map a Windows SMB share (`net use`) or copy CIFS/fstab mount snippets for Linux/NAS setups.

---

## 5. Metadata API Keys (TMDB & OMDb)

RipDeck includes built-in episode and movie metadata lookup so you don't need an external renamer:

- **TMDB (Recommended — Free):**
  1. Create a free account at [themoviedb.org](https://www.themoviedb.org/) and request an API key in **Settings → API**.
  2. Paste your **API Key (v3)** or **Read Access Token (v4)** into **Settings... → TMDB API Key**.
  3. Supports TV episodes, movies, and automatic fallback to **TMDB Episode Groups** when multi-season anime return `404` on `/season/2+`.
- **OMDb (Optional — Free Tier):**
  1. Request an API key at [omdbapi.com/apikey.aspx](https://www.omdbapi.com/apikey.aspx).
  2. Paste it into **Settings... → OMDb API Key** to enable OMDb alongside TMDB in **Lookup** and **Custom Search**.
- **No-Key Providers (Ready Out of the Box):**
  - **Jikan (MyAnimeList)** and **TVMaze** work immediately without any API key.
  - **Movie IMDb Lookup** uses IMDb's public suggestion endpoint (no key required) with TMDB fallback.
  - **Paste Episode List** in the Custom Search dialog lets you paste episode numbers and titles directly if a disc isn't listed anywhere.

---

## 6. NAS & Docker Note

- **Network Shares & Mount Snippets:** See **[Homelab, NAS & Docker Guide](HOMELAB_DOCKER.md)** for Windows drive mapping (`net use`), Samba `._*` veto avoidance, and Linux CIFS/fstab mount snippets.
- **Containerized RipDeck Image:** A pre-built, officially supported Docker image for RipDeck is **not yet officially supported (planned)**. The `docker-compose.yml` in `docs/HOMELAB_DOCKER.md` is provided as an experimental reference layout for homelab users until an official container build is packaged and tested.

---

## 7. Third-Party Tools & Acknowledgments

RipDeck is a workflow frontend and pipeline coordinator — all disc decryption/ripping, Matroska muxing, audio transcoding, video encoding, GUI rendering, and metadata lookups are powered by the following independent projects. All credit for those engines belongs to their respective authors and maintainers:

| Project | Role in RipDeck | Official Site | License |
| :--- | :--- | :--- | :--- |
| **MakeMKV** | Optical disc scanning & MKV ripping (`makemkvcon`) | [makemkv.com](https://www.makemkv.com/) | Proprietary / Freeware (beta) & Commercial license; open-source components under LGPL |
| **MKVToolNix** | MKV inspection, chapter extraction, track muxing & splitting (`mkvmerge`, `mkvextract`) | [mkvtoolnix.download](https://mkvtoolnix.download/) | GPL-2.0-only |
| **FFmpeg** | Optional lossless PCM/LPCM → FLAC conversion (`ffmpeg`) | [ffmpeg.org](https://ffmpeg.org/) | LGPL-2.1+ / GPL-2.0+ (build-dependent) |
| **HandBrake / HandBrakeCLI** | Optional video compression & preset encoding (`HandBrakeCLI`) | [handbrake.fr](https://handbrake.fr/) | GPL-2.0-only |
| **PySide6 (Qt for Python)** | Cross-platform desktop GUI framework | [doc.qt.io/qtforpython-6](https://doc.qt.io/qtforpython-6/) | LGPL-3.0 / GPL-2.0 / Commercial |
| **TMDB API** | Optional TV & movie metadata lookup | [themoviedb.org](https://www.themoviedb.org/) | TMDB API Terms of Use *(This product uses the TMDB API but is not endorsed or certified by TMDB.)* |
| **OMDb API** | Optional TV & movie metadata lookup | [omdbapi.com](https://www.omdbapi.com/) | OMDb API Terms / CC BY-NC 4.0 |
| **Jikan API** | Unofficial MyAnimeList REST API (no key required) | [jikan.moe](https://jikan.moe/) | MIT License |
| **TVMaze API** | TV show & episode metadata API (no key required) | [tvmaze.com/api](https://www.tvmaze.com/api) | CC BY-SA 4.0 |
