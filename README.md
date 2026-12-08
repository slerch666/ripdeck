# RipDeck

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![PySide6](https://img.shields.io/badge/GUI-PySide6%20(Qt%206)-41CD52?logo=qt&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-0078D6)
![Media Servers](https://img.shields.io/badge/Naming-Plex%20%7C%20Jellyfin-E5A00D)

**RipDeck** is a desktop GUI that unifies **MakeMKV** multi-drive disc ripping, **MKVToolNix** smart track triage & chapter splitting, optional **FFmpeg** lossless PCM-to-FLAC conversion, optional **HandBrakeCLI** video compression, and **TMDB / OMDb / Jikan / TVMaze** episode & movie naming into a single parallel pipeline.

Scan a disc, queue the rip, and immediately swap or scan your next optical drive while finished titles are triaged, split, muxed, and optionally compressed straight into your Plex or Jellyfin library.

> **New to RipDeck?** Start with the **[5-Minute Quick Start Guide](docs/QUICKSTART.md)**.

---

## Documentation

- **[Quick Start (5-Minute Guide)](docs/QUICKSTART.md)** — Bare-minimum path to rip your first disc: install MakeMKV + MKVToolNix, launch, run the 3-step Setup Wizard, scan, and click **Queue Rip**.
- **[Setup, Configuration & Credits](docs/SETUP.md)** — Windows / macOS / Linux installation, Python `.venv`, optional FFmpeg & HandBrakeCLI, TMDB/OMDb API keys, Docker status note, and full third-party tool acknowledgments.
- **[Usage & Workflow Reference](docs/USAGE.md)** — Full jump-linked guide to all 6 tabs (`Rip Optical Disc`, `Review Queue`, `Compress Video`, `Process Existing MKV`, `Batch Rename`, `Jobs & Log`), themes, notification sounds, and backups.
- **[Profiles & Profile Builder Guide](docs/PROFILES.md)** — Built-in profiles, ISO-639-2 language rules, cloning, **Save to Profile**, and JSON Import/Export.
- **[Homelab, NAS & Docker Guide](docs/HOMELAB_DOCKER.md)** — Windows network drive mapping (`net use`), Samba `._*` veto avoidance, and Linux CIFS/fstab mount snippets *(official Docker image planned)*.

---

## Pipeline Architecture

```mermaid
flowchart LR
    D0["Optical Drives 0..N<br/>(MakeMKV Parallel Rip + Auto-Eject)"] --> ST["Local SSD Staging<br/>(Fast Temp Rip)"]
    ST --> Q["Sequential Post-Processing Queue"]
    MB["Existing .mkv<br/>(Tab 4 Mode B)"] --> Q
    Q --> INSP["Inspect & Triage<br/>(mkvmerge -J + mkvextract)"]
    INSP -->|Multi-Ep / Drift / Manual| REV["Tab 2 Review Queue<br/>(Trim End / Apply to Rest)"]
    INSP -->|Clean Match| FLAC["Optional PCM -> FLAC<br/>(ffmpeg audio-only)"]
    REV --> FLAC
    FLAC --> MUX["Direct-to-Destination Mux & Split<br/>(MPLS / DP Best-Fit / Pattern)"]
    MUX --> LIB["Plex / Jellyfin Library<br/>(Series - SxxExx - Title.mkv)"]
    LIB -.->|Optional Per-Title / Auto| COMP["Tab 3 Compress Video<br/>(HandBrakeCLI CPU/GPU + Film Grain)"]
```

---

## Key Highlights

- **6-Tab Workflow Order:** `1. Rip Optical Disc`, `2. Review Queue`, `3. Compress Video`, `4. Process Existing MKV`, `5. Batch Rename`, and `6. Jobs & Log` with a unified live progress footer.
- **Multi-Drive Parallel Ripping:** Scan all loaded drives, cache per-drive scans, lock busy drives, skip individual titles mid-rip, and cancel a rip without losing your cached scan.
- **Smart Track Triage & Chapter Splitting:** MPLS PlayItem detection, DP best-fit chapter splits, SD-on-BD pattern generator, **Trim End From Ch**, and **Apply to Rest of Disc**.
- **Optional Video Compression (HandBrakeCLI):** 5 built-in presets, custom `.json` preset import, 10-bit CPU (`x265_10bit`) & GPU (AMD VCE / NVIDIA NVENC / Intel QSV) encoders, **Preserve Film Grain** toggle (`no-sao` / `--encoder-tune film`), batch mode, and a **keep original if larger** safety guard.
- **FileBot-Style Batch Rename:** Drop existing video files or folders, auto-detect episode numbers, run TMDB / OMDb / Jikan / TVMaze / IMDb lookups, preview exact Plex/Jellyfin filenames, move into library folders or rename in place, and **Undo Last Batch**.
- **Built-In Customization:** Accent-tinted Dark/Light/High-Contrast themes, custom library destinations, notification sounds, and config/profile backup & restore.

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

## Running Unit Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## Credits & Attribution

RipDeck relies on **MakeMKV**, **MKVToolNix**, **PySide6**, and optionally **FFmpeg** and **HandBrakeCLI** — see **[Third-Party Tools & Acknowledgments](docs/SETUP.md#7-third-party-tools--acknowledgments)** for full project links and licenses.

This product uses the TMDB API but is not endorsed or certified by TMDB.
