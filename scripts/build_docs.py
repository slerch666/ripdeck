"""Generate Setup & Usage Word (.docx) documentation for AnimeMKV Studio."""

from __future__ import annotations

from pathlib import Path
from docx import Document
from docx.shared import Inches, Pt, RGBColor


def _style_doc(doc: Document, title: str, subtitle: str) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)

    h0 = doc.add_heading(title, level=0)
    h0.runs[0].font.color.rgb = RGBColor(0x1E, 0x3A, 0x8A)

    p = doc.add_paragraph(subtitle)
    p.runs[0].italic = True
    p.runs[0].font.color.rgb = RGBColor(0x4B, 0x55, 0x63)


def _add_bullets(doc: Document, items: list[tuple[str, str]]) -> None:
    for lead, body in items:
        p = doc.add_paragraph(style="List Bullet")
        r1 = p.add_run(lead)
        r1.bold = True
        p.add_run(body)


def _add_code_block(doc: Document, code: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Inches(0.3)
    run = p.add_run(code)
    run.font.name = "Consolas"
    run.font.size = Pt(9.5)


def build_setup_guide(out_path: Path) -> None:
    doc = Document()
    _style_doc(
        doc,
        "AnimeMKV Studio — Setup & Deployment Guide",
        "Installation, tool paths, library roots, metadata providers, Windows drive mapping, and Linux/3-Drive Docker setup.",
    )

    doc.add_heading("1. Prerequisites", level=1)
    _add_bullets(
        doc,
        [
            ("Python 3.10+ (Windows 10/11): ", "Required to run the application and auto-provision the local .venv."),
            ("MakeMKV (makemkvcon64.exe): ", "Default path: C:\\Program Files (x86)\\MakeMKV\\makemkvcon64.exe."),
            ("MKVToolNix (mkvmerge.exe & mkvextract.exe): ", "Default path: C:\\Program Files\\MKVToolNix\\mkvmerge.exe (mkvextract.exe must live in the same folder)."),
            ("FFmpeg (ffmpeg.exe, Optional): ", "Required only if you enable the 'PCM -> FLAC' lossless audio compression toggle."),
        ],
    )

    doc.add_heading("2. First Launch via Run.bat", level=1)
    doc.add_paragraph(
        "Double-click Run.bat in the project root. On first launch, it automatically creates a local .venv, "
        "installs PySide6 from requirements.txt, and launches main.py. All personal settings and API keys are stored "
        "locally in config.json (which is gitignored)."
    )

    doc.add_heading("3. Configuring Settings", level=1)
    doc.add_paragraph("Click Settings... in the top-right corner to verify:")
    _add_bullets(
        doc,
        [
            ("Tool Paths: ", "Click Auto-Detect Tools or Browse... to confirm Found badges for MakeMKV, MKVToolNix, and optional FFmpeg."),
            ("Custom .mmcp.xml Profile (Optional): ", "If you use a custom MakeMKV conversion profile, browse to it here."),
            ("Local Staging Folder: ", "Recommended on a fast local SSD. Rips are staged locally, while muxed splits write directly to the final destination to minimize local SSD writes."),
            ("Default Anime TV Root (Z:\\): ", "Auto-builds Z:\\<Series Title>\\Season <XX>\\ for episodes and Z:\\<Series Title>\\<Extra Type>\\ for extras."),
            ("Default Movie Root (Y:\\): ", "Auto-builds Y:\\<Movie Title> (<Year>) {imdb-tt...}\\ for feature films and extras."),
            ("Media Server Naming: ", "Choose Plex (default: {imdb-ttXXXXXXX}) or Jellyfin ([imdbid-ttXXXXXXX]). Both use 'Series Title - S02E01 - Episode Title.mkv' for TV."),
        ],
    )

    doc.add_heading("4. Metadata Providers (Replacing FileBot)", level=1)
    _add_bullets(
        doc,
        [
            ("TMDB (Recommended — Free): ", "Create a free account at themoviedb.org, request a free API key / Read Access Token, and paste it into 'TMDB API Key'. Supports both standard seasons and TMDB Episode Groups (common for multi-season anime)."),
            ("TheTVDB v4 (Optional Paid/PIN): ", "Enter your TVDB v4 API Key (and Subscriber PIN if required) to use TVDB episode ordering."),
            ("TVMaze & Jikan (No Key Needed): ", "Zero-login public APIs ready out of the box."),
            ("Movie IMDb Lookup: ", "Uses IMDb's free public suggestion endpoint (no key needed) with optional TMDB enrichment."),
        ],
    )

    doc.add_heading("5. Network Share Mapping (Windows & Linux/Docker Helper)", level=1)
    doc.add_paragraph(
        "Inside Settings..., click 'Map Network Share / Linux Mount...'. Paste your UNC or smb:// share path "
        "(e.g. \\\\192.168.1.50\\Anime or smb://nas/Anime), pick a Windows drive letter (such as Z: or Y:), and click "
        "'Map Windows Drive Now' to run net use. Passwords are never saved to config.json."
    )

    doc.add_heading("6. Linux & 3-Drive Docker Deployment Guide", level=1)
    doc.add_paragraph(
        "The backend modules (makemkv_backend.py, mkvmerge_backend.py, metadata_backend.py, network_helper.py) are "
        "pure Python with zero Windows-only UI locks. For a headless Linux ripping server with multiple BD-ROM drives:"
    )
    _add_bullets(
        doc,
        [
            ("Avoid SYS_ADMIN inside Docker: ", "Instead of mounting SMB shares inside the container, use the 'Map Network Share / Linux Mount...' dialog to generate a Docker Compose CIFS volume or /etc/fstab mount on the Linux host."),
            ("Pass Both /dev/srX and /dev/sgX: ", "MakeMKV requires both the block device (/dev/sr0, /dev/sr1, /dev/sr2) and its matching SCSI generic device (/dev/sg0, /dev/sg1, /dev/sg2). Check mappings on the host with 'lsscsi -g'."),
            ("GUI Access via noVNC: ", "Package Python + PySide6 + MakeMKV + MKVToolNix + FFmpeg with Xvfb/noVNC (similar to jlesage/makemkv) and expose port 5800 to control all 3 drives from any browser."),
        ],
    )
    _add_code_block(
        doc,
        "services:\n"
        "  animemkv-studio:\n"
        "    image: animemkv-studio:latest\n"
        "    ports:\n"
        "      - '5800:5800'\n"
        "    devices:\n"
        "      - /dev/sr0:/dev/sr0\n"
        "      - /dev/sg0:/dev/sg0\n"
        "      - /dev/sr1:/dev/sr1\n"
        "      - /dev/sg1:/dev/sg1\n"
        "      - /dev/sr2:/dev/sr2\n"
        "      - /dev/sg2:/dev/sg2\n"
        "    volumes:\n"
        "      - /fast-ssd/staging:/app/staging\n"
        "      - anime_tv:/media/anime\n"
        "      - movies:/media/movies",
    )

    doc.add_heading("7. Troubleshooting", level=1)
    _add_bullets(
        doc,
        [
            ("Samba 'open file error' on NAS: ", "AnimeMKV Studio uses '_animemkv_tmp_' temp prefixes to avoid Samba 'veto files = /._*/' rules. Ensure your user has write permission to the target TV/Movie root."),
            ("Missing Chapter Durations: ", "Verify mkvextract.exe is located in the same folder as mkvmerge.exe."),
            ("TMDB Season 404 on Anime: ", "Multi-season anime on TMDB often place Season 2+ in Episode Groups; AnimeMKV Studio automatically falls back to Episode Groups when /season/N returns 404."),
        ],
    )

    doc.save(out_path)


def build_usage_guide(out_path: Path) -> None:
    doc = Document()
    _style_doc(
        doc,
        "AnimeMKV Studio — Usage Guide",
        "Day-to-day workflows for Multi-Drive Ripping, Publisher Profiles, Plex/Jellyfin Extras, Chapter Pattern Splitting, and Mode B.",
    )

    doc.add_heading("1. Top Control Bar & Publisher Profiles", level=1)
    _add_bullets(
        doc,
        [
            ("Discotek / Aniplex: ", "Auto-selects the single Multi-Episode title (>60 min), enables 'Pause to Review Chapters', keeps Japanese lossless/PCM audio, and pairs Full Dialogue + Signs & Songs subtitles."),
            ("Sentai: ", "Auto-selects 18-35 min episode titles, keeps Japanese lossless audio, and handles Sentai 3-stream English subtitles: Stream 1 = Signs & Songs (Forced), Stream 2 = Full Dialogue (Default), Stream 3 = Closed Captions (auto-dropped after verifying Stream 1 < 65% of Streams 2 & 3)."),
            ("Crunchyroll / Funimation: ", "Auto-selects 18-35 min episode titles, keeps Japanese lossless audio, and sets largest English subtitle as Full Dialogue."),
            ("Movie (Standard): ", "Auto-selects the longest feature film title, keeps English lossless audio (Default) + Japanese audio if present (lossless preferred, else lossy), English Forced & Full subs, and all Japanese subtitles (non-forced)."),
            ("Manual (Full Review): ", "Always pauses in Tab 2 (Review Queue) for full manual selection on commentary-heavy or mislabeled discs."),
            ("Global Toggles: ", "'Keep Signs & Songs', 'PCM -> FLAC' (losslessly converts kept PCM/LPCM tracks via ffmpeg at source bit depth/sample rate), and 'Auto-Eject' (ejects each drive as soon as its rip finishes)."),
        ],
    )

    doc.add_heading("2. Tab 1 — Rip Discs (Multi-Drive Mode A)", level=1)
    _add_bullets(
        doc,
        [
            ("Detect -> Scan -> Queue Rip: ", "All three actions sit side by side at the top of Tab 1. Busy drives are automatically locked out ([BUSY: Ripping]) in the Drive dropdown so you cannot accidentally scan an active drive."),
            ("Duplicate Scan Guard & Auto-Clear: ", "Rescanning an already-scanned drive/disc prompts for confirmation. Each new disc scan clears stale episode titles and Output Overrides from the previous disc."),
            ("Smart Disc Labels & Auto-Continue: ", "Volume labels like APOTHECARY_DIARIES_S2D2 automatically strip season/disc markers, populate Series Title + Season #, show a 'Disc 2' badge, and scan your destination folder for S02E## (and legacy 2x##) files to auto-set Start Ep # (e.g. E07)."),
            ("Titles Table Roles & Extras: ", "Set each title's Role to Episode, Multi-Episode, Feature Film, or Extra. Extra Type (Featurettes, Trailers, Interviews, Behind The Scenes, Deleted Scenes, Scenes, Shorts, Other) and Extra Name remain blank unless Role is Extra. Extras never advance your SxxExx episode counter and skip 0-subtitle drift warnings."),
            ("Fetch Ep Titles / Lookup IMDb: ", "Pull season episode titles before clicking Queue Rip so each queued disc snapshots its own metadata. For movies, use 'Lookup IMDb', click 'Open IMDb', or paste an IMDb URL directly into the IMDb field."),
        ],
    )

    doc.add_heading("3. Tab 2 — Review Queue", level=1)
    doc.add_paragraph(
        "Whenever a Multi-Episode title, Manual Track Review, or Smart Drift detection pauses a ripped file, Tab 2 "
        "updates to '2. Review Queue (1)' and brings up the amber Review Banner while your optical drives continue ripping other discs."
    )
    _add_bullets(
        doc,
        [
            ("Track Triage Table: ", "Check/uncheck tracks, edit Track Names, toggle Default/Forced flags, or reorder tracks with Move Track Up/Down."),
            ("Smart Episode Split Suggestion: ", "Uses Blu-ray .mpls PlayItem boundaries when available from the disc, or a global best-fit optimizer across chapters when working from chapter lengths alone."),
            ("SD-on-BD Chapter Pattern Generator: ", "For discs with hundreds of chapters, set 'Pattern Start Ch' (e.g. 6) and 'Every' (e.g. 5), then click 'Apply Pattern' to check 6, 11, 16, 21... automatically. You can also type or paste comma-separated chapter numbers in the two-way synced 'Splits:' box and click Apply."),
            ("Approve & Continue / Skip: ", "Approving sends the job directly to mkvmerge (writing straight to the final destination). Skipping preserves the staged MKV for later triage."),
        ],
    )

    doc.add_heading("4. Tab 3 — Existing MKV (Isolated Mode B)", level=1)
    doc.add_paragraph(
        "Tab 3 is completely independent from Mode A so you can inspect, triage, and split existing .mkv files "
        "(such as preserved staging rips or previous rips) without affecting active disc scans or queues. "
        "Source files loaded in Mode B are never deleted after muxing."
    )

    doc.add_heading("5. Session Report & Error Triage", level=1)
    doc.add_paragraph(
        "Click 'Session Report (N)' in the bottom bar at any time to review succeeded, skipped, and failed items. "
        "For any failed/skipped title, its staging MKV is preserved — select the row and click "
        "'Load Selected Staging MKV into Mode B' to jump straight to manual triage."
    )

    doc.save(out_path)


def main() -> None:
    docs_dir = Path(__file__).resolve().parent.parent / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    setup_path = docs_dir / "AnimeMKV_Studio_Setup_Guide.docx"
    usage_path = docs_dir / "AnimeMKV_Studio_Usage_Guide.docx"
    build_setup_guide(setup_path)
    build_usage_guide(usage_path)
    print(f"Generated: {setup_path}")
    print(f"Generated: {usage_path}")


if __name__ == "__main__":
    main()
