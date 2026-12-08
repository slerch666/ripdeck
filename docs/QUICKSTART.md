# RipDeck Quick Start (5-Minute Guide)

Get from a fresh download to your first ripped, triaged, and named MKV in five minutes.

---

## 1. Install the Two Required Tools

RipDeck orchestrates trusted command-line tools under the hood. Install these two first:

1. **[MakeMKV](https://www.makemkv.com/)** — optical disc scanning and ripping (`makemkvcon64.exe` / `makemkvcon`).
2. **[MKVToolNix](https://mkvtoolnix.download/)** — track inspection, remuxing, and chapter splitting (`mkvmerge` + `mkvextract`).

> **Optional tools (you can add these later):**
> - **[FFmpeg](https://ffmpeg.org/)** — losslessly converts uncompressed PCM/LPCM audio to smaller FLAC tracks.
> - **[HandBrakeCLI](https://handbrake.fr/downloads2.php)** — enables **Tab 3 (`3. Compress Video`)** and automatic post-rip compression.

You also need **Python 3.10+** installed and available on your `PATH`.

---

## 2. Launch RipDeck

- **Windows:** Double-click `Run.bat` in the project folder. It automatically creates a local `.venv`, installs `PySide6`, and launches RipDeck.
- **macOS / Linux:**
  ```bash
  python3 -m venv .venv
  source .venv/bin/activate
  pip install -r requirements.txt
  python main.py
  ```

---

## 3. Complete the 3-Step Guided Setup Wizard

On first launch, the **RipDeck — Guided Setup Wizard** opens automatically:

1. **Step 1 — Language, Folders & Starter Templates:**
   - Confirm your preferred spoken/subtitle language (auto-detected from your OS) and your **Anime TV**, **TV Shows**, and **Movies** library folders.
   - Check the green **Detected Tools** status line at the bottom. If MakeMKV or MKVToolNix was installed to a custom location, you can point to it in **Settings...** right after finishing the wizard.
2. **Step 2 — Media Preferences:**
   - Check the disc types you plan to rip (**Episodic Anime**, **Regular TV Shows**, **Movies**) and pick your audio/subtitle preferences (e.g., Subbed, Dubbed, Dual Audio).
3. **Step 3 — Review & Startup Default:**
   - Review the custom profile(s) generated for you, pick your **Default Startup Profile**, and click **Finish**.

---

## 4. Rip Your First Disc

On **Tab 1 (`1. Rip Optical Disc`)**:

1. Insert a Blu-ray or DVD and click **Detect Drives** (RipDeck also runs this automatically on launch).
2. Click **Scan Disc** (or **Scan All** if you have discs loaded in multiple drives).
3. **Verify three things:**
   - **Title & Metadata:** Confirm the **Series / Movie Title** (and **Season #** / **Start Ep #** for TV). Click **Lookup** to fetch episode titles or the movie year and IMDb ID.
   - **Profile:** Confirm the active **Profile** matches the disc (e.g., an episode profile vs. `Feature Film / Movie`).
   - **Library:** Confirm the destination **Library** (`Anime TV`, `TV Shows`, or `Movies`) and check the live **Output Preview** path.
4. Click **Queue Rip**.

RipDeck rips the checked titles to your local staging folder, triages audio/subtitle tracks, splits chapters if needed, and writes the finished Plex/Jellyfin-ready MKV files straight to your library.

- If a disc needs manual track or chapter confirmation (such as a Play-All disc), **Tab 2 (`2. Review Queue`)** shows a badge while your drive keeps ripping.
- Watch live progress, skip a title, or open finished folders anytime in **Tab 6 (`6. Jobs & Log`)**.

---

## Where to Go Next

- **[Full Setup & Credits](SETUP.md)** — Windows/macOS/Linux tool setup, TMDB/OMDb API keys, Settings reference, and third-party tool acknowledgments.
- **[Usage & Workflow Reference](USAGE.md)** — Deep dive into all 6 tabs, multi-drive ripping, Review Queue, Compression, Batch Rename, Jobs & Log, themes, and backups.
- **[Profiles Guide](PROFILES.md)** — Customizing audio/subtitle rules and importing/exporting profiles.
