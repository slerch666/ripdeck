# RipDeck — Easy Mac Setup Guide

> **Tip:** Double-click **`START_HERE.html`** in this same folder to read this guide in Safari with one-click **Copy** buttons!

No coding or Terminal experience needed. Just follow these 5 one-time steps (~10 minutes total) — after that, you just double-click **`Run_Mac.command`** to open RipDeck.

---

## Step 1: Move the RipDeck Folder Somewhere Permanent

Drag this unzipped **RipDeck** folder out of your Downloads folder and put it somewhere you won't accidentally delete it — for example, inside your **Applications** folder or your Home folder.

---

## Step 2: Install Homebrew (Mac's Free Tool Installer)

RipDeck relies on two free disc tools (**MakeMKV** and **MKVToolNix**) plus **Python**. The easiest way to install them cleanly on a Mac is through **Homebrew**, a trusted Mac package installer.

1. Open the **Terminal** app: open **Finder → Applications → Utilities → Terminal** (or press `Cmd + Space`, type `Terminal.app`, and click the black `>_` icon).
2. Copy-paste this line into Terminal (`Cmd + V`) and press **Return**:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

**Three totally normal things that will happen here (don't panic!):**
- **Password looks invisible:** Terminal will ask for your Mac login password. *Nothing will appear on screen while you type* (not even dots or stars) — that's normal on Mac. Just type your password and press **Return**.
- **"Press RETURN/ENTER to continue":** Press **Return** when it asks. If Apple pops up a box to install *Command Line Tools*, click **Install** and give it a few minutes.
- **Important for M1 / M2 / M3 / M4 Macs:** When it finishes, copy-paste this line and press **Return** so your Mac knows where Homebrew lives:

```bash
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile && eval "$(/opt/homebrew/bin/brew shellenv)"
```
*(If you have an older Intel Mac and that line says "No such file or directory", you can safely ignore it.)*

---

## Step 3: Install the Disc Tools (One Copy-Paste)

Still in Terminal, paste this line and press **Return** (installs Python, MKVToolNix, and MakeMKV):

```bash
brew install python@3.12 mkvtoolnix && brew install --cask makemkv
```

**Optional:** If you also want RipDeck to compress videos smaller (HandBrake) or convert uncompressed PCM audio to FLAC (FFmpeg), run this too:

```bash
brew install ffmpeg handbrake
```

When that finishes, you can close Terminal!

---

## Step 4: Open & Activate MakeMKV Once

1. Open your **Applications** folder and double-click **MakeMKV**.
2. If macOS says *"MakeMKV cannot be opened because it is from an unidentified developer"*, open **System Settings → Privacy & Security**, scroll down, and click **Open Anyway**.
3. MakeMKV requires either a paid license or the free monthly beta key from the official forum (`https://forum.makemkv.com` → search *"MakeMKV is free while in beta"*).
4. In MakeMKV's top menu bar, click **Help → Register**, paste the key, click **OK**, and quit MakeMKV.

---

## Step 5: Launch RipDeck!

1. Go back to your **RipDeck** folder and double-click **`Run_Mac.command`**.
2. **First-time Mac security check:** If macOS blocks `Run_Mac.command` because it came from a zip file, **Right-Click (or Control-Click) `Run_Mac.command` → Open → Open**.
3. On the very first launch, a Terminal window will spend ~30 seconds downloading the UI library (`PySide6`) into a private folder, and then **RipDeck will open automatically**. Every launch after that takes just a couple of seconds.

**Inside RipDeck's First-Run Wizard:**
- **Language:** Pick **English** or **Danish (`dan`)** — both are built in.
- **Output Folders:** Defaults to `~/Movies/Anime`, `~/Movies/TV Shows`, and `~/Movies/Movies` (or pick any external drive / NAS).
- **Verify Tools:** Click **Settings...** (top-right) and make sure **MakeMKV** and **MKVToolNix** show green **Found** badges. If not, click **Auto-Detect Tools** and then **Save**.

---

## Good-to-Know Mac Tips

- **Automatic Episode & Movie Names (Optional, Free):** Create a free account at [themoviedb.org](https://www.themoviedb.org/) → **Settings → API**, then paste your key into RipDeck's **Settings... → TMDB API Key**. *(TVMaze and MyAnimeList/Jikan work out of the box with no key.)*
- **Saving to a NAS:** Connect to your NAS in Finder (`Cmd + K` → `smb://server/share`), then pick `/Volumes/YourShare` as your library folder in RipDeck. Keep *Local Staging Folder* on your Mac's internal SSD for speed.
- **USB Blu-ray Drives:** Blu-ray drives use a lot of power. Plug the drive directly into your Mac (or a powered USB hub) instead of an unpowered dongle if it ever disconnects mid-rip.
- **Video Compression (Tab 3):** Stick to the **Software CPU (`x265`, `x265_10bit`, `x264`)** options (the AMD/NVIDIA/Intel GPU entries are for Windows/Linux).
