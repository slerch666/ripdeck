# Setup & First-Run Guide

## 1. Prerequisites

| Tool | Purpose | Default Windows Location |
| :--- | :--- | :--- |
| **Python 3.10+** | Runs AnimeMKV Studio & `.venv` | `python` / `py -3` on PATH |
| **MakeMKV** | Optical drive scanning & ripping (`makemkvcon64.exe`) | `C:\Program Files (x86)\MakeMKV\makemkvcon64.exe` |
| **MKVToolNix** | Inspection (`mkvmerge.exe`) & chapters (`mkvextract.exe`) | `C:\Program Files\MKVToolNix\mkvmerge.exe` |
| **FFmpeg** *(Optional)* | Lossless PCM/LPCM → FLAC conversion (`ffmpeg.exe`) | Auto-detected from PATH or common folders |

> **Note:** `mkvextract.exe` must live alongside `mkvmerge.exe` (standard in MKVToolNix installations) so exact chapter timestamps can be read during inspection.

---

## 2. Launching via `Run.bat`

Double-click `Run.bat` in the project directory:
1. Creates a local `.venv` virtual environment if one does not exist.
2. Installs `PySide6` from `requirements.txt`.
3. Launches `main.py`.

All personal settings (`config.json`) and custom profiles (`profiles.json`) are stored locally in the project folder and excluded from Git via `.gitignore`.

---

## 3. First-Run Setup Wizard

On a fresh install (when `config.json` does not exist yet), the **Welcome to AnimeMKV Studio** wizard opens automatically:
1. **Default Viewing Style:**
   - **Japanese Audio + English Subtitles (Subbed)** — creates a starter profile with `jpn` Default + `eng` secondary audio and English Full Dialogue + Signs subs.
   - **English Audio + Signs & Songs (Dubbed)** — creates a starter profile with `eng` Default + `jpn` secondary audio and Signs & Songs Forced/Default.
   - **General TV Dual Audio (Keep Both, Decide Later)** — uses the neutral `General TV — Dual Audio (Starter)` template (`eng` Default + `jpn` secondary).
2. **Neutral Output Folders:** Pre-filled with `~/Videos/Anime` and `~/Videos/Movies` so single-drive local setups work out of the box without NAS configuration.

---

## 4. Settings Reference

Click **Settings...** in the top-right bar to configure:

- **Tool Paths & Custom `.mmcp.xml`:** Click **Auto-Detect Tools** or **Browse...** to verify green `Found` badges.
- **Local Staging Folder:** Keep this on a fast local SSD. Rips are written to staging, while final muxed/split episodes write **directly to your destination library** to cut SSD writes in half.
- **Default Anime TV Root & Movie Root:**
  - Anime TV writes episodes to `<TV Root>\<Series Title>\Season <XX>\` and extras to `<TV Root>\<Series Title>\<Extra Type>\`.
  - Movies write to `<Movie Root>\<Title> (<Year>) {imdb-ttXXXXXXX}\`.
- **Default Startup Profile:** Choose which profile loads on launch.
- **Media Server Naming:** **Plex** (`{imdb-ttXXXXXXX}`, default) or **Jellyfin** (`[imdbid-ttXXXXXXX]`).

---

## 5. Metadata API Setup (Replacing FileBot)

- **TMDB (Recommended — Free):** Sign up at [themoviedb.org](https://www.themoviedb.org/), generate a free API Key or v4 Read Access Token, and paste it into **Settings... → TMDB API Key**. AnimeMKV Studio automatically falls back to **TMDB Episode Groups** when multi-season anime return `404` on `/season/2+`.
- **TheTVDB v4 (Optional):** Enter your TVDB v4 API Key (and Subscriber PIN if applicable).
- **TVMaze & Jikan (No Key Required):** Zero-login fallback providers ready out of the box.
- **Movie IMDb Lookup:** Uses IMDb's free public suggestion endpoint (no key required) with optional TMDB fallback.
