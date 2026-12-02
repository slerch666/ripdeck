# AnimeMKV Studio

A clean, dark-mode Windows desktop GUI application built with Python and PySide6 that unifies Blu-ray/DVD disc ripping (`makemkvcon64.exe`), lossless PCM-to-FLAC audio conversion (`ffmpeg.exe`), and smart track triage / chapter-to-episode splitting (`mkvmerge.exe` / `mkvextract.exe`) into a single multi-drive workflow.

## Features

- **Multi-Drive Parallel Ripping + Sequential Post-Processing Queue**
  - Rip from multiple optical drives concurrently with automatic drive-busy lockout and optional auto-eject after rip.
  - Finished rips enter a sequential post-processing queue so optical drives never stall while muxing or waiting on review.
- **Publisher & Library Profiles**
  - **Anime TV (`Discotek / Aniplex`, `Sentai`, `Crunchyroll / Funimation`)**: Japanese lossless/PCM audio preference, automatic Full Dialogue vs. Signs & Songs subtitle triage, Sentai 3-stream `[Signs, Full Dialogue, CC]` auto-drop with size sanity verification, and Smart Drift Pause for unusual discs/commentary.
  - **Movie (`Movie (Standard)`)**: English lossless audio + Japanese audio (when present), English Forced & Full subtitles + Japanese subtitles (non-forced).
  - **Manual (Full Review)**: Always pauses for interactive track and chapter review.
- **Visual Chapter-to-Episode Mapper & Direct-to-Destination Muxing**
  - Interactive chapter table with ~24-minute episode split suggestions and cumulative episode runtime calculation.
  - Writes muxed splits directly to the destination folder and renames atomically to minimize local SSD writes.
- **Plex & Jellyfin Naming + Metadata Lookup**
  - Supports Plex (`{imdb-ttXXXXXXX}`) and Jellyfin (`[imdbid-ttXXXXXXX]`) naming conventions, TV/Movie library roots, and local Extras subfolders (`Featurettes`, `Trailers`, `Interviews`, etc.).
  - Optional TV episode title lookup (TMDB, TheTVDB v4, TVMaze, Jikan) and Movie IMDb lookup.
- **Lossless PCM/LPCM -> FLAC Conversion**
  - Optional audio-only conversion via `ffmpeg.exe` preserving source bit depth and sample rate in both disc and existing-MKV modes.

## Requirements

- Windows 10/11 with Python 3.10+
- [MakeMKV](https://www.makemkv.com/) (`makemkvcon64.exe`)
- [MKVToolNix](https://mkvtoolnix.download/) (`mkvmerge.exe` and `mkvextract.exe`)
- Optional: [FFmpeg](https://ffmpeg.org/) (`ffmpeg.exe`) for lossless PCM-to-FLAC conversion

## Getting Started

1. Double-click `Run.bat` (creates a local `.venv`, installs `PySide6`, and launches the app).
2. Open **Settings...** to verify tool paths, default library roots, media server format, and optional metadata API keys.

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Attribution

This product uses the TMDB API but is not endorsed or certified by TMDB.
