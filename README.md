# AnimeMKV Studio

A clean, dark-mode Windows desktop GUI application built with Python and PySide6 that unifies Blu-ray/DVD disc ripping (`makemkvcon64.exe`), lossless PCM-to-FLAC audio conversion (`ffmpeg.exe`), and smart track triage / chapter-to-episode splitting (`mkvmerge.exe` / `mkvextract.exe`) into a single multi-drive workflow.

## Features

- **3-Tab Decluttered Interface**
  - **1. Rip Discs (Mode A):** `Detect Drives`, `Scan Disc`, and `Queue Rip` side by side, duplicate-scan confirmation guard, smart disc volume parsing (`S2D2` -> Series + Season + Disc badge), and auto-continue episode detection.
  - **2. Review Queue:** Dedicated Track Triage & Chapter-to-Episode Mapper with Blu-ray `.mpls` PlayItem split detection, global best-fit episode splitter, and an **SD-on-BD Chapter Pattern Generator** (`Start Ch` + `Every N` + two-way synced split list).
  - **3. Existing MKV (Mode B):** Fully isolated workspace with its own naming, metadata, Track Triage, and Chapter Mapper so you can split existing MKVs without interfering with active disc rips.
- **Multi-Drive Parallel Ripping + Sequential Post-Processing Queue**
  - Rip from multiple optical drives simultaneously with automatic drive-busy lockout and optional Windows auto-eject after rip.
  - Writes muxed splits directly to the destination folder and renames atomically (`_animemkv_tmp_` -> final filename) to minimize local SSD writes.
- **Publisher & Movie Profiles**
  - **Anime TV (`Discotek / Aniplex`, `Sentai`, `Crunchyroll / Funimation`)**: Japanese lossless/PCM audio preference, automatic Full Dialogue vs. Signs & Songs subtitle triage, Sentai 3-stream `[Signs, Full Dialogue, CC]` auto-drop, and Smart Drift Pause.
  - **Movie (`Movie (Standard)`)**: English lossless audio + Japanese audio (when present), English Forced & Full subtitles + all Japanese subtitles (non-forced).
  - **Manual (Full Review)**: Always pauses for interactive track and chapter review.
- **Plex & Jellyfin Naming, Extras & Metadata Lookup**
  - Supports Plex (`{imdb-ttXXXXXXX}`) and Jellyfin (`[imdbid-ttXXXXXXX]`) naming, default TV/Movie roots (`Z:\` / `Y:\`), and local Extras subfolders (`Featurettes`, `Trailers`, `Interviews`, etc.).
  - Built-in TV episode title lookup (**TMDB** with Episode Groups fallback, **TheTVDB v4**, **TVMaze**, **Jikan**) and Movie IMDb lookup.
  - Built-in **Network Share Mapper & Linux/Docker CIFS Mount Helper** in Settings.
- **Lossless PCM/LPCM -> FLAC Conversion**
  - Optional audio-only conversion via `ffmpeg.exe` preserving source bit depth and sample rate in both Mode A and Mode B.

## Documentation

- [Setup & Deployment Guide (DOCX)](docs/AnimeMKV_Studio_Setup_Guide.docx) — Prerequisites, Settings, Network Share Mapping, Metadata APIs, and 3-Drive Linux/Docker deployment.
- [Usage Guide (DOCX)](docs/AnimeMKV_Studio_Usage_Guide.docx) — Multi-drive ripping, Publisher Profiles, Extras, Chapter Pattern Generator, Mode B, and Session Reports.

## Getting Started

1. Double-click `Run.bat` (creates a local `.venv`, installs `PySide6`, and launches the app).
2. Open **Settings...** to verify tool paths, default library roots, media server format, and optional metadata API keys.

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Attribution

This product uses the TMDB API but is not endorsed or certified by TMDB.
