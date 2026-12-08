# Usage & Workflow Reference

Complete reference for RipDeck's 6-tab interface, multi-drive ripping pipeline, interactive review tools, video compression, existing MKV processing, batch renaming, job management, and customization.

---

## Table of Contents

- [Interface Overview & Progress Footer](#interface-overview--progress-footer)
- [Tab 1 — Rip Optical Disc](#tab-1--rip-optical-disc)
  - [Multi-Drive Scanning & Per-Drive Scan Cache](#multi-drive-scanning--per-drive-scan-cache)
  - [Movie vs. TV Mode, Roles & Smart Disc Parsing](#movie-vs-tv-mode-roles--smart-disc-parsing)
  - [Per-Title Compress Toggles](#per-title-compress-toggles)
  - [Selected Totals & Free-Space Checks](#selected-totals--free-space-checks)
- [Tab 2 — Review Queue](#tab-2--review-queue)
  - [Track Triage](#track-triage)
  - [Chapter Splitting & Pattern Generator](#chapter-splitting--pattern-generator)
  - [Trim End From Ch](#trim-end-from-ch)
  - [Apply to Rest of Disc](#apply-to-rest-of-disc)
- [Tab 3 — Compress Video](#tab-3--compress-video)
  - [Compression Presets & Custom HandBrake JSON](#compression-presets--custom-handbrake-json)
  - [10-Bit CPU vs. GPU Encoders, Quality (RF) & Preserve Film Grain](#10-bit-cpu-vs-gpu-encoders-quality-rf--preserve-film-grain)
  - [Standalone Batch Encoding](#standalone-batch-encoding)
  - [Keep Original If Larger Safety Guard](#keep-original-if-larger-safety-guard)
- [Tab 4 — Process Existing MKV](#tab-4--process-existing-mkv)
- [Tab 5 — Batch Rename](#tab-5--batch-rename)
- [Tab 6 — Jobs & Log](#tab-6--jobs--log)
  - [Active & Queued Work (Rip / Mux / Compress)](#active--queued-work-rip--mux--compress)
  - [Skipping a Single Title Mid-Rip](#skipping-a-single-title-mid-rip)
  - [Cancelling Without Losing Your Disc Scan](#cancelling-without-losing-your-disc-scan)
  - [Completed History & Open Output Folder](#completed-history--open-output-folder)
  - [Filtering the Live Log](#filtering-the-live-log)
- [Customization](#customization)
  - [Building, Importing & Exporting Profiles](#building-importing--exporting-profiles)
  - [Theme & Accent-Tinted Backgrounds](#theme--accent-tinted-backgrounds)
  - [Notification Sounds](#notification-sounds)
  - [Backup & Restore](#backup--restore)

---

## Interface Overview & Progress Footer

RipDeck is organized into six full-height tabs in workflow order (active disc pipeline → standalone existing-file tools → job monitor) above a live **Multi-Stage Progress Footer**:

1. **`1. Rip Optical Disc`** — Multi-drive optical scanning, title/role assignment, metadata lookup, per-title compression toggles, and **Queue Rip**.
2. **`2. Review Queue`** — Interactive Track Triage and Chapter-to-Episode Mapper when a title pauses for confirmation (shows a `(N)` badge when items are waiting).
3. **`3. Compress Video`** — Optional HandBrakeCLI video compression presets, GPU/CPU encoder selection, **Preserve Film Grain**, auto-compress toggles, and standalone batch encoding.
4. **`4. Process Existing MKV`** — Standalone Mode B workspace for inspecting, cleaning, and splitting existing `.mkv` files on disk.
5. **`5. Batch Rename`** — FileBot-style drag-and-drop batch renamer for existing video files using RipDeck's metadata lookup and Plex/Jellyfin naming rules, with full **Undo Last Batch**.
6. **`6. Jobs & Log`** — Unified live view of Rip, Mux, and Compress queues, session history, output folder shortcuts, and a filterable Live Log.

### Progress Footer
- **Active Rips Grid:** Automatically grows into a 2-column grid of per-drive progress cards with individual cancel buttons (`✕`) when ripping multiple optical drives simultaneously.
- **Post-Process Bar:** Tracks the sequential background mux queue (`Inspect → PCM→FLAC → mkvmerge → Rename`) running **in parallel** while your optical drives keep ripping.
- **Auto-Hiding Compress Bar:** Appears automatically whenever HandBrakeCLI is actively encoding or has queued compression jobs, and hides when idle.

---

## Tab 1 — Rip Optical Disc

### Multi-Drive Scanning & Per-Drive Scan Cache

Drive controls sit at the top of Tab 1:

- **Detect Drives:** Refreshes connected optical drives and shows loaded disc labels.
- **Scan Disc:** Scans the currently selected drive via MakeMKV (`--noscan` safe multi-drive locking, optional `--directio=true`).
- **Scan All:** Scans all idle drives with loaded discs in sequence so you can load 2–5 drives at once and queue them back-to-back.
- **Per-Drive Scan Cache:** Switching drives in the dropdown instantly restores that drive's scanned titles, checkboxes, roles, naming, and metadata without rescanning (`[Scanned]` tag).
- **Drive-Busy Lockout:** Once you click **Queue Rip** on a drive (e.g., `disc:0`), that drive is marked `[BUSY: Ripping]` in the dropdown and RipDeck switches focus to your next idle scanned drive automatically.
- **Duplicate Scan Guard:** Clicking **Scan Disc** on a drive that already has a cached scan asks for confirmation before re-running MakeMKV.

### Movie vs. TV Mode, Roles & Smart Disc Parsing

- **Library Selector (`Anime TV`, `TV Shows`, `Movies`, or custom libraries):** Controls whether output uses TV folder/episode naming (`<Series>\Season <XX>\<Series> - SxxExx - <Title>.mkv`) or Movie naming (`<Title> (<Year>) {imdb-ttXXXXXXX}\<Title> (<Year>) {imdb-ttXXXXXXX}.mkv`).
- **Automatic Movie Switching:** Selecting the **`Feature Film / Movie`** profile automatically switches the Library to **Movies**, tags the longest title as **`Feature Film`**, and tags shorter titles (even 20-minute featurettes) as **`Extra`** instead of `Episode`.
- **Smart Disc Parsing & Auto-Continue:** Volume labels like `APOTHECARY_DIARIES_S2D2` automatically populate **Series Title** (`Apothecary Diaries`), **Season #** (`2`), and a `Detected: Season 2 • Disc 2` badge. RipDeck scans the destination season folder (matching `S02E##` and legacy `2x##`) plus already-queued discs to auto-set **Start Ep #**.
- **Title Roles:**
  - **`Episode`** — Standard single-episode title; advances the `SxxExx` counter.
  - **`Multi-Episode`** — Play-all title (`>60 min`); pauses in Tab 2 for chapter splitting when enabled.
  - **`Feature Film`** — Movie title formatted with Year + IMDb ID.
  - **`Extra`** — Non-episode content (`Featurettes`, `Trailers`, `Interviews`, `Behind The Scenes`, `Deleted Scenes`, `Scenes`, `Shorts`, `Other`). Checked extras auto-number cleanly (`Extra 1`, `Extra 2`, …) with no gaps, never affect `SxxExx` numbering, and never trigger 0-subtitle drift warnings.

### Per-Title Compress Toggles

When HandBrakeCLI is configured, you have three ways to control post-rip compression:

- **Per-title `Compress` column:** Check or uncheck the **Compress** box on individual rows in the Titles table (for example, keep main episodes lossless while compressing a 3 GB interview extra).
- **Top-bar `Compress Extras`:** Automatically marks all `Extra` titles for background compression after muxing.
- **Top-bar `Compress All`:** Automatically marks every ripped episode, movie, and extra for background compression after muxing.

Both top-bar checkboxes stay synced with the matching toggles in **Tab 3 (`3. Compress Video`)**.

### Selected Totals & Free-Space Checks

- **Selected Totals Readout:** Below the Titles table, RipDeck continuously displays the checked title count, combined runtime, and total raw disc size (`Selected: ...`) so you can spot duplicate playlists or oversized extras at a glance.
- **Pre-Rip Free-Space Check:** When you click **Queue Rip**, RipDeck checks available free space on both your **Local Staging Folder** and your **Destination Library** drive. If free space looks tight for the selected titles, RipDeck warns you with the exact numbers before starting so you can free space or deselect titles instead of failing mid-rip.

---

## Tab 2 — Review Queue

When a **Multi-Episode** title, **Manual Review** profile, or **Drift** warning pauses a job, Tab 2 badges as **`2. Review Queue (N)`** while your optical drives continue ripping undisturbed.

### Track Triage

- Check/uncheck audio and subtitle tracks to keep or drop.
- Reorder tracks with **Move Track Up** / **Move Track Down**.
- Edit track **Language**, **Name**, **Default**, and **Forced** flags directly in the table.
- Click **Re-Apply Profile Triage** anytime to reset the table back to the active profile's rules.
- Click **Skip This Title** to skip the current item while preserving its staged MKV for later manual inspection in Tab 4.

### Chapter Splitting & Pattern Generator

For Play-All or multi-episode titles, the Chapter Mapper lets you split one long MKV into properly named episodes in a single pass:

- **Suggest Splits (~24 min):** Uses exact **Blu-ray `.mpls` PlayItem durations** from `BDMV\PLAYLIST` when available, or falls back to a **Global Best-Fit DP Optimizer** over chapters (avoiding false splits on ED/preview chapters).
- **SD-on-BD Chapter Pattern Generator:** For discs with dozens or hundreds of chapters, enter **`Pattern Start Ch`** (e.g., `6`) and **`Every`** (e.g., `5`), then click **Apply Pattern** to check `6, 11, 16, 21…` across the entire title.
- **Two-Way `Splits:` Box:** Type or paste comma-separated chapter numbers (e.g., `6, 11, 16, 21`) and click **Apply**.
- **Single Episode / Clear Splits:** Quickly collapse back to a single episode or clear all split markers.

### Trim End From Ch

Check **`Trim End From Ch:`** and pick a chapter number to cleanly cut away trailing chapters (such as a leftover credit bumper, preview reel, or bonus segment tacked onto the end of a Play-All title) without creating an extra garbage episode file.

### Apply to Rest of Disc

On the amber Review Banner, check **`Apply track choices to remaining matching titles on this disc`** before approving. RipDeck reuses your exact track selections, flags, and track names automatically on all remaining titles from the same disc that share the same track layout — no need to approve 6 identical episodes one by one.

---

## Tab 3 — Compress Video

Tab 3 provides optional **HandBrakeCLI** video compression for both automatic post-rip encoding and standalone batch jobs. If `HandBrakeCLI` is not configured yet, a banner at the top links directly to **Settings...**.

### Compression Presets & Custom HandBrake JSON

Choose from 5 built-in presets or import your own HandBrake GUI presets:

| Preset | Default Settings | Best For |
| :--- | :--- | :--- |
| **Balanced 1080p — Small & Sharp (H.265, Recommended)** | `x265`, `medium`, RF 20, max 1080p | Everyday episodes & movies — strong size savings with crisp detail |
| **High Quality 1080p — Archival (H.265 10-bit)** | `x265_10bit`, `slow`, RF 18, max 1080p | Near-transparent archival encodes; 10-bit prevents banding in anime gradients |
| **Compact Bonus / Extras — Maximum Savings (H.265)** | `x265`, `fast`, RF 24, max 1080p | Trailers, interviews, and bonus featurettes |
| **Max Compatibility 1080p — Plays Everywhere (H.264)** | `x264`, `medium`, RF 20, max 1080p | Older TVs, browsers, and streaming sticks without HEVC support |
| **Small 720p — Portable / Mobile Friendly (H.265)** | `x265`, `medium`, RF 22, max 720p | Phones, tablets, and travel libraries |
| **Custom HandBrake Preset (`.json` file)...** | Imports your `.json` preset & name | Auto-detects HandBrake GUI's saved `presets.json` (`%APPDATA%\HandBrake\presets.json` on Windows, `~/.config/ghb/presets.json` on Linux) |

### 10-Bit CPU vs. GPU Encoders, Quality (RF) & Preserve Film Grain

- **Video Encoder:** Override the preset's default encoder without touching JSON:
  - **Software CPU (`x265`, `x265_10bit`, `x264`):** Best compression efficiency and smallest files at a given visual quality. **`x265_10bit`** is especially strong for anime and dark scenes because 10-bit color precision reduces color banding.
  - **Hardware GPU:**
    - **AMD GPU (VCE):** `vce_h265` and `vce_h265_10bit`
    - **NVIDIA GPU (NVENC):** `nvenc_h265`
    - **Intel GPU (QuickSync):** `qsv_h265`
    - GPU encoders run dramatically faster (great for large backlogs or extras) at the trade-off of slightly larger files than software `x265` at the same RF.
- **Quality (`RF` 14–30):** Constant Quality factor — lower numbers mean higher quality and larger files (e.g., `18` archival, `20` balanced, `24` compact).
- **Preserve Film Grain:** Check **`Preserve Film Grain (disable smoothing / no-sao)`** to retain natural 35mm film grain on older movies and film-shot extras without building a custom JSON preset:
  - On software **`x265` / `x265_10bit`**, RipDeck passes `--encopts no-sao=1:strong-intra-smoothing=0:deblock=-1,-1` (disabling the SAO smoothing filter that smears fine grain).
  - On software **`x264`**, RipDeck passes `--encoder-tune film`.
  - Hardware GPU encoders ignore software grain-tuning flags so encodes never fail if you switch to GPU.
- **Audio Handling:**
  - `Keep Original Audio (Copy All Tracks — Lossless)`
  - `Compress Audio to Lossless FLAC (Smaller PCM/Lossless)`
  - `Shrink Audio to High-Quality AAC 256k (Smallest Size)`
  - `Use Preset's Built-In Audio Settings`
- **Subtitles & Chapters:** **`Keep all subtitle tracks & chapters (recommended)`** is enabled by default so your triaged subtitles and chapter markers survive compression intact.

### Standalone Batch Encoding

1. Drag and drop `.mkv` files or entire folders onto the **Files to Compress (Standalone Batch)** drop zone (or use **Add Files...** / **Add Folder...**).
2. Choose an **Output Folder** (leave blank to save alongside each source as `<Name> [Compressed].mkv`) or check **`Replace original file after verified encode`**.
3. Click **Start Compression**. You can monitor progress, remove queued items (**Remove Queued**), cancel the active encode (**Cancel Current**), or stop the entire queue (**Cancel All**).

### Keep Original If Larger Safety Guard

When **`Replace original file after verified encode`** is enabled (including automatic post-rip compression), RipDeck always encodes to a temporary file first and compares the finished size against the original:

- If the compressed file is **equal to or larger than the original**, RipDeck **deletes the temporary encode, leaves your original file untouched**, logs the size comparison, and marks the job **`Skipped — Kept original`** in the queue and Tab 6 history.
- Only verified, non-empty, smaller encodes replace the source file atomically.

---

## Tab 4 — Process Existing MKV

Tab 4 (**`4. Process Existing MKV`**, also called **Mode B**) is a completely independent workspace for inspecting, triaging, renaming, and chapter-splitting `.mkv` files already on disk:

- Has its own **Library**, **Profile**, Series/Movie fields, **Metadata Lookup**, **Extra** toggle, **Track Triage**, and **Chapter Mapper** (including **Trim End From Ch** and the **Pattern Generator**).
- Runs through the same background post-processing queue without disturbing active optical disc rips.
- **Source `.mkv` files loaded in Tab 4 are never deleted.**
- Any skipped or failed disc rip whose staging MKV was preserved can be sent straight here from **Tab 6 (`Load Staged MKV in Tab 4`)** or the **Session Report** dialog.

---

## Tab 5 — Batch Rename

Tab 5 (**`5. Batch Rename`**) is a FileBot-style drop-and-rename tool for shows or movies you already ripped before using RipDeck:

1. **Drop files or folders:** Drag `.mkv`, `.mp4`, `.m4v`, `.avi`, `.ts`, or `.mov` files (or entire folders) onto the drop zone — or use **Add Files...** / **Add Folder...**.
2. **Auto-detect & Lookup:**
   - RipDeck automatically guesses the **Series Title** and **Season #** from folder names and reads episode numbers (`SxxExx`, `NxNN`, `Ep ##`) when **`Auto-detect Ep # from filename`** is checked (falling back to sequential numbering from **Start Ep**).
   - Click **Lookup Episodes** (or **Custom Search / Paste...**) for TV shows, or switch **Library** to a Movie library and click **Lookup IMDb** for movies.
3. **Preview every file before touching disk:**
   - The live preview table lets you toggle individual files, switch any row to **`Extra`**, or edit episode numbers / extra names inline.
   - Leave **`Move into Library folder`** unchecked to rename safely in place, or check it to organize files straight into `<Library Root>\<Series>\Season <XX>\` or `<Movie> (<Year>) {imdb-tt...}\`.
   - Duplicate targets and already-existing destination files are flagged in red as **`Conflict`** and never overwritten.
4. **Apply & Undo:** Click **`Apply Renames`** to execute all **`Ready`** rows. If you ever want to roll back, click **`Undo Last Batch`** to restore every file to its original filename and location.

---

## Tab 6 — Jobs & Log

Tab 6 (**`6. Jobs & Log`**) gives you a single control center for everything currently running, waiting, or finished.

### Active & Queued Work (Rip / Mux / Compress)

The top table unifies all three pipeline stages (**Rip**, **Mux**, and **Compress**) with columns for `Stage`, `Status`, `Source / Drive`, `Title / Target`, and `Details`.

### Skipping a Single Title Mid-Rip

Select any active or waiting row in **Active & Queued Work** and click **`Remove / Skip Selected`**:
- **Active Rip title:** Cleanly terminates MakeMKV for just that title and moves on to the next queued title on the disc (without aborting the whole disc).
- **Waiting Rip title:** Drops that title from the drive's queue before it starts.
- **Waiting Mux / Compress job:** Removes the queued job before it runs.
- **Active Compress job:** Cancels the active HandBrakeCLI encode.

### Cancelling Without Losing Your Disc Scan

- Clicking the cancel button (`✕`) on an active drive card in the footer cancels the running rip, **but keeps your cached disc scan intact** on Tab 1. You can adjust checkboxes, roles, or metadata and immediately re-queue without waiting for MakeMKV to scan the disc again.
- Only **ejecting** the disc (or manually rescanning) clears that drive's cached title list.

### Completed History & Open Output Folder

The middle pane (**Completed & Session History**) logs every finished, skipped, or failed Rip, Mux, and Compress job with timestamps, size savings, and destinations:
- **`Open Output Folder`:** Opens the selected completed item's destination folder directly in your file manager.
- **`Load Staged MKV in Tab 4`:** Loads a preserved staging `.mkv` (from a skipped or failed job) directly into Tab 4 for manual triage.

### Filtering the Live Log

The bottom pane (**Live Log (All Tabs)**) captures real-time output from every stage. Use the **Filter** dropdown to focus on:
- `All`
- `Important (Done / Warnings / Errors)`
- `Rip (MakeMKV)`
- `Mux (mkvmerge / ffmpeg)`
- `Compress (HandBrake)`

Use **Clear**, **Copy**, or **Open Logs Folder** (which opens the rotating log files in `logs/` for troubleshooting).

---

## Customization

### Building, Importing & Exporting Profiles

Click **`Profiles...`** next to the Profile dropdown to open the **Profile Builder & Manager**. You can duplicate any built-in template, configure ISO-639-2 audio/subtitle rules, save quick tweaks with **Save to Profile**, and share profiles across machines via JSON **Import / Export**.

See the dedicated **[Profiles & Profile Builder Guide](PROFILES.md)** for full details.

### Theme & Accent-Tinted Backgrounds

Click **`Theme...`** in the top-right bar to customize RipDeck's appearance with live preview:
- **Modes:** `System (Follow OS)`, `Dark`, `Light`, `High Contrast Dark`, and `High Contrast Light`.
- **Accents:** 7 built-in presets (**Ocean Blue**, **Indigo**, **Sakura**, **Emerald**, **Amber**, **Teal**, **Crimson**) plus a **Custom** color picker.
- **Accent-Tinted Backgrounds:** In **Dark** and **Light** modes, RipDeck subtly blends your chosen accent color into window backgrounds, panels, headers, borders, and buttons so the entire UI feels cohesive while keeping text contrast WCAG-readable. High Contrast modes keep pure black/white surfaces for maximum legibility.

### Notification Sounds

Enable **`Notification Sounds`** in **Settings...** to hear an audio chime whenever a disc finishes ripping or a title pauses in Tab 2 for manual review — useful when ripping in the background while doing other work.

### Backup & Restore

Open **Settings... → Backup / Restore...** to manage snapshots of your `config.json` and `profiles.json` stored in `backups/`:
- Create a manual snapshot before experimenting with new profiles or library paths.
- RipDeck also creates an automatic **`pre_wizard`** backup whenever you re-run the Guided Setup Wizard.
- Select any snapshot and click **Restore** to roll back cleanly.
