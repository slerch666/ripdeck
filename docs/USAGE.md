# Usage & Workflow Guide

## 1. The 3-Tab Interface

AnimeMKV Studio is organized into three full-height tabs above a **Dual Progress Footer**:

1. **`1. Rip Optical Disc`** — Multi-drive optical scanning (with `--noscan` safe multi-drive locking & optional `--directio=true`), title/role assignment, naming/metadata lookup, and **Queue Rip** beside the live filename preview.
2. **`2. Review Queue`** — Interactive Track Triage and Chapter-to-Episode Mapper whenever a title pauses for review (`(1)` badge alerts when active).
3. **`3. Process Existing MKV`** — Completely independent Mode B workspace for inspecting, cleaning, and splitting existing `.mkv` files on disk without disturbing active disc rips.

### Dual Progress Footer & Multi-Drive Grid
- **Active Rips Grid:** Automatically grows into a 2-column grid of per-drive progress cards with individual cancel buttons (`✕`) when ripping 2 to 5+ optical drives simultaneously.
- **Post-Process bar:** Tracks the sequential background queue (`Inspect → PCM→FLAC → mkvmerge → Rename`) running **in parallel** while your optical drives continue ripping the next episode or disc.
- **Theme Engine (`Theme...`):** Supports **System (Follow OS)**, **Dark**, **Light**, **High Contrast Dark**, and **High Contrast Light** with 7 accent presets (**Ocean Blue**, **Indigo**, **Sakura**, **Emerald**, **Amber**, **Teal**, **Crimson**) plus a custom color picker.

---

## 2. Tab 1 — Multi-Drive Disc Ripping

### Detect → Scan → Queue Rip
All three drive buttons sit side by side at the top of Tab 1:
- **Drive-Busy Lockout:** Once you click **Queue Rip** on `disc:0`, that drive is disabled in the dropdown (`[BUSY: Ripping]`) so you cannot accidentally scan or interfere with a running rip.
- **Per-Drive Scan Cache:** Scanning `disc:0`, switching to `disc:1`, scanning `disc:1`, and switching back to `disc:0` **instantly restores** `disc:0`'s scanned titles, checkboxes, roles, and naming without rescanning. Once a drive finishes ripping, its cache clears automatically for the next disc.
- **Duplicate Scan Guard:** Clicking **Scan Disc** on a drive that already has a cached scan asks for confirmation before re-running MakeMKV.

### Smart Disc Parsing & Auto-Continue
Volume labels like `APOTHECARY_DIARIES_S2D2` automatically:
- Strip season/disc tokens into **Series Title** (`Apothecary Diaries`) and **Season #** (`2`).
- Display a `Detected: Season 2 • Disc 2` badge.
- Scan the destination season folder (matching both `S02E##` and legacy `2x##` names) plus already-queued discs to auto-set **Start Ep #** (e.g., `E07`).
- Auto-clear stale episode titles and Output Overrides whenever a new disc is scanned.

### Roles & Plex/Jellyfin Local Extras
In the Titles table, each row has a **Role**:
- **`Episode`** — Standard single-episode title; advances the `SxxExx` counter.
- **`Multi-Episode`** — Play-all title (`>60 min`); pauses for chapter review when enabled.
- **`Feature Film`** — Movie title formatted with Year + IMDb ID.
- **`Extra`** — Non-episode content (Clean OP/ED, PVs, Live Events). **Extra Type** (`Featurettes`, `Trailers`, `Interviews`, `Behind The Scenes`, `Deleted Scenes`, `Scenes`, `Shorts`, `Other`) and **Extra Name** stay blank for non-Extras. Extras never touch `SxxExx` numbering and do not trigger 0-subtitle drift warnings.

---

## 3. Tab 2 — Review Queue & Chapter Splitting

When a **Multi-Episode** title, **Manual Review**, or **Drift** detection pauses a job, Tab 2 badges as `2. Review Queue (1)` while your optical drives keep ripping undisturbed.

- **Apply to Rest of Disc:** Check **"Apply track choices to remaining matching titles on this disc"** on the amber Review Banner to reuse your exact track picks, flags, and names on all subsequent episodes on that disc with the same track layout.
- **Smart Episode Split Suggestion:**
  - Uses exact **Blu-ray `.mpls` PlayItem durations** from `BDMV\PLAYLIST` when available.
  - Falls back to a **Global Best-Fit DP Optimizer** over chapters (preventing ED/preview chapters from landing at the start of the wrong episode).
- **SD-on-BD Chapter Pattern Generator:**
  - For discs with hundreds of chapters, enter **`Pattern Start Ch`** (e.g. `6`) and **`Every`** (e.g. `5`), then click **Apply Pattern** to check `6, 11, 16, 21...` across the whole disc.
  - Or type/paste comma-separated chapter numbers in the two-way synced **`Splits:`** box and press **Apply**.

---

## 4. Tab 3 — Existing MKV (Mode B) & Session Report

- **Mode B** has its own Library/Profile selectors, Series/Movie fields, Metadata Lookup, Extra toggle, Track Triage, and Chapter Mapper. Source `.mkv` files loaded in Mode B are **never deleted**.
- Click **Session Report (N)** in the footer to inspect any failed or skipped title and click **Load Selected Staging MKV into Mode B** to finish triaging it manually.
