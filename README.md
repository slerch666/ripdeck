# AnimeMKV Studio

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![PySide6](https://img.shields.io/badge/GUI-PySide6%20(Qt%206)-41CD52?logo=qt&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)
![Media Servers](https://img.shields.io/badge/Naming-Plex%20%7C%20Jellyfin-E5A00D)

**AnimeMKV Studio** is a dark-mode Windows desktop GUI that unifies **MakeMKV** disc ripping, **FFmpeg** lossless PCM-to-FLAC conversion, **MKVToolNix** smart track triage & chapter splitting, and **TMDB / TVDB / IMDb** episode & movie naming into a single multi-drive workflow.

Instead of babysitting one disc at a time and running FileBot afterward, scan a disc, queue the rip, and immediately swap or scan your next optical drive while finished titles are triaged, split, and muxed directly to your media library in parallel.

---

## Pipeline Architecture

```mermaid
flowchart LR
    D0["Optical Drive 0..N<br/>(MakeMKV Parallel Rip + Auto-Eject)"] --> ST["Local SSD Staging<br/>(Fast Temp Rip)"]
    ST --> Q["Sequential Post-Processing Queue"]
    MB["Existing .mkv<br/>(Isolated Mode B)"] --> Q
    Q --> INSP["Inspect & Triage<br/>(mkvmerge -J + mkvextract)"]
    INSP -->|Multi-Ep / Drift / Manual| REV["Review Queue<br/>(Apply to Rest of Disc)"]
    INSP -->|Clean Match| FLAC["Optional PCM -> FLAC<br/>(ffmpeg audio-only)"]
    REV --> FLAC
    FLAC --> MUX["Direct-to-Destination Mux & Split<br/>(MPLS / DP Best-Fit / Pattern)"]
    MUX --> LIB["Plex / Jellyfin Library<br/>(Series - SxxExx - Title.mkv)"]
```

---

## Single-Drive Quick Start

1. **Install prerequisites:** [MakeMKV](https://www.makemkv.com/) (`makemkvcon64.exe`), [MKVToolNix](https://mkvtoolnix.download/) (`mkvmerge.exe` + `mkvextract.exe`), Python 3.10+, and optionally [FFmpeg](https://ffmpeg.org/) (`ffmpeg.exe`).
2. **Launch:** Double-click `Run.bat` — it creates `.venv`, installs `PySide6`, and launches the **First-Run Setup Wizard**.
3. **Pick your starter style** (Subbed, Dubbed, or Dual Audio) and confirm your local `Videos\Anime` and `Videos\Movies` folders.
4. **Rip & Mux:** On **Tab 1 (`1. Rip Optical Disc`)**, click **Detect Drives** → **Scan Disc** → verify title & **Start Ep #** → **Queue Rip**.

---

## Built-In Profiles at a Glance

| Profile | Best For *(examples)* | Disc Layout | Default Audio | Subtitle Handling | Review Pause |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **General TV — Dual Audio** | Mixed / Starter Default | 18–35 min episodes | ENG (Default) + JPN (Lossless) | Full Dialogue (Default) + Signs (Forced) | Multi-Ep & Drift |
| **Play-All / Multi-Episode** | Discotek, Aniplex | Single >60 min play-all | JPN only (Lossless) | Full Dialogue (Default) + Signs (Forced) | Multi-Ep & Drift |
| **Individual Episodes — Standard** | Crunchyroll, Funimation | 18–35 min episodes | JPN only (Lossless) | Full Dialogue (Default) + Signs (Forced) | Drift |
| **Individual Episodes — Drop CC** | Sentai | 18–35 min episodes | JPN only (Lossless) | Sentai 3-Stream: Signs, Full, **Drop CC** | Drift |
| **Feature Film / Movie** | Movies | Longest feature title | ENG (Default) + JPN (Lossless) | ENG Forced + Full & **all JPN (non-forced)** | Drift |
| **Manual (Full Review)** | Unusual / Commentary Discs | 18–35 min episodes | JPN only (Lossless) | Full Dialogue + Signs | **Always Pause** |

> Built-in profiles are read-only templates. Click **Profiles...** to clone & customize any profile into `profiles.json` or share via JSON Import/Export.

---

## Screenshots

- *Tab 1 — Multi-Drive Ripper & Per-Drive Scan Cache:* `<!-- docs/images/tab1_rip_discs.png -->`
- *Tab 2 — Review Queue & SD-on-BD Chapter Pattern Generator:* `<!-- docs/images/tab2_review_queue.png -->`
- *Tab 3 — Isolated Existing MKV (Mode B) & Profile Builder:* `<!-- docs/images/tab3_mode_b.png -->`

---

## Documentation Guides

- **[Setup & First-Run Guide](docs/SETUP.md)** — Prerequisites, First-Run Wizard, Settings, and free TMDB / TVDB / TVMaze / Jikan metadata setup.
- **[Usage & Workflow Guide](docs/USAGE.md)** — Multi-drive parallel ripping, per-drive scan cache, Track Triage, "Apply to rest of disc", SD-on-BD Chapter Pattern Generator, and Mode B.
- **[Profiles & Profile Builder Guide](docs/PROFILES.md)** — Layman's guide to built-in profiles, ISO-639-2 language codes, cloning, Save to Profile, and JSON Import/Export.
- **[Homelab, NAS & Docker Guide](docs/HOMELAB_DOCKER.md)** — Windows network drive mapping (`net use`), Samba `._*` veto avoidance, and 3-drive Linux/Docker/noVNC deployment.

---

## Running Unit Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Attribution

This product uses the TMDB API but is not endorsed or certified by TMDB.
