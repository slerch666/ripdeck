# Profiles & Profile Builder Guide

Profiles control three things automatically: **which disc titles are pre-checked**, **which audio & subtitle tracks are kept/flagged**, and **when the Review Queue pauses for confirmation**.

---

## 1. Built-In Starter & Publisher Profiles

All 6 built-in profiles are read-only templates so you always have reliable baselines:

1. **General TV — Dual Audio (Starter)** *(Default)*
   - Keeps **English (Default) + Japanese** lossless audio and English subtitles on 18–35 min episodes. Safe starting point for mixed collections.
2. **Play-All / Multi-Episode Discs (e.g. Discotek, Aniplex)**
   - Targets single `>60 min` play-all titles, enables **Pause to Review Chapters**, keeps **Japanese lossless/PCM** audio, and orders **Full Dialogue** (`Default`) before **Signs & Songs** (`Forced`).
3. **Individual Episodes — Standard (e.g. Crunchyroll, Funimation)**
   - Targets 18–35 min episode titles, keeps **Japanese lossless** audio, and selects the largest English subtitle track as **Full Dialogue** (+ optional Signs & Songs).
4. **Individual Episodes — Drop CC (e.g. Sentai)**
   - Targets 18–35 min episode titles, keeps **Japanese lossless** audio, and handles Sentai's 3-stream English subtitle layout:
     - Stream 1: **Signs & Songs** (`Forced`, verified `< 65%` of Streams 2 & 3)
     - Stream 2: **Full Dialogue** (`Default`, ordered first)
     - Stream 3: **Closed Captions (CC)** — automatically dropped
5. **Feature Film / Movie**
   - Targets the longest feature title, keeps **English lossless (`Default`) + Japanese audio** (lossless preferred, else lossy), English **Forced & Full** subtitles, **plus all Japanese subtitles (non-forced)**.
6. **Manual (Full Review)**
   - Always pauses in Tab 2 so you can hand-pick tracks on discs with mislabeled commentary or unusual layouts.

---

## 2. Profile Builder (`Profiles...`)

Click **Profiles...** next to the Profile dropdown to open the **Profile Builder & Manager**:

- **Duplicate & Customize:** Select any built-in or custom profile and click **Duplicate & Customize** to create an editable copy stored locally in `profiles.json`.
- **Audio Rules (ISO-639-2):**
  - **Audio Mode:** `Primary Language Only`, `Dual Audio (Primary + Secondary)`, or `Keep All Non-Commentary`.
  - **Languages:** Standard ISO-639-2 codes (`jpn`, `eng`, `spa`, `fre`, `ger`, `ita`, `por`, `kor`, `chi`, `rus`, `und`) recognized by Plex, Jellyfin, VLC, and MPV.
  - **Audio Quality Preference:** `Prefer Lossless` (TrueHD / DTS-HD / FLAC / PCM) or `Prefer Lossy / Smaller Size` (AC3 / AAC / DTS).
  - **Commentary Exclusion:** Automatically drops tracks labeled `commentary`, `cast`, `staff`, `director`, or `actor`.
- **Subtitle Rules:**
  - `Anime Subbed (Full=Default, Signs=Forced)`
  - `Anime Dubbed (Signs=Default+Forced)` — promotes Signs & Songs to Default + Forced while keeping Full Dialogue optional.
  - `Drop Closed Captions (Sentai 3-Stream)`
  - `Movie Standard (Forced + Full + Secondary Non-Forced)`
  - `Keep All Matching Language Subs`
- **Import / Export JSON:** Share custom profiles cleanly across machines or with friends.

---

## 3. Quick "Save to Profile"

If you tweak checkboxes (`Manual Review`, `Pause to Review Chapters`, etc.) in the main bar:
- On a **custom** profile: clicking **Save to Profile** updates `profiles.json` in place.
- On a **built-in** profile: clicking **Save to Profile** prompts for a new custom profile name, saves it, and switches to it automatically.
