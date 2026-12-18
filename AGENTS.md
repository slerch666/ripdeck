# RipDeck (`anime-mkv-studio`)

## Stack
- Python 3.12 + PySide6 desktop GUI (`.venv` in repo root, launched via `Run.bat`).
- External CLI tools: `makemkvcon64.exe`, `mkvmerge.exe` (+ `mkvextract.exe`), optional `ffmpeg.exe`, optional `HandBrakeCLI.exe`.

## Run & Test Commands
- Launch app: `Run.bat` or `.venv\Scripts\python.exe main.py`
- Unit tests: `.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v`
- GUI smoke test: `.venv\Scripts\python.exe main.py --smoke-test`

## Key Files
- `main.py` — Entrypoint, FirstRunDialog trigger, and `--smoke-test` GUI regression suite.
- `ui_mainwindow.py` — Main 6-tab PySide6 UI (`1. Rip Optical Disc`, `2. Review Queue`, `3. Compress Video`, `4. Process Existing MKV` [Single + Join Multi-Part Movie], `5. Batch Rename`, `6. Jobs & Log`), Settings, Profile Builder, and Theme dialog.
- `pipeline_worker.py` — `QueueManager`, `DriveRipWorker` (per-title MakeMKV + Direct Rip + mid-rip skip), `PostProcessQueueWorker` (mkvmerge/ffmpeg), and `EncodeQueueWorker` (HandBrakeCLI).
- `makemkv_backend.py` — MakeMKV CLI parsing, title selection, Win32 eject, `terminate_process_tree`, `MSG:3334` detection.
- `mkvmerge_backend.py` — Track triage, chapter splitting, multi-part movie joining, filename sanitization, atomic cross-drive moves.
- `handbrake_backend.py` — Compression presets, GPU/CPU encoders, JSON preset import, progress parsing.
- `metadata_backend.py` — TMDB, OMDb, TVMaze, Jikan, IMDb lookups + pasted episode parser.
- `config_manager.py` — `AppConfig`, `ProfileManager`, built-in/custom profiles, backup/restore, rotating file logger (`logs/animemkv.log`).
- `theme_manager.py` — Dark/Light/High-Contrast themes with accent-tinted backgrounds.
- `network_helper.py` — Win32 `WNetAddConnection2W` SMB drive mapping + Linux/Docker CIFS snippets.

## Known Gotchas
- `QComboBox.currentTextChanged` doesn't fire when re-clicking the already-selected item; keep `activated` connected on profile combos.
- Never cache 0-title MakeMKV scans in `drive_states`; preserve non-empty `drive_states` when a rip is cancelled or aborts on `Failed to open disc` (unless ejected).
- Do not re-add `--directio=true` to the UI; it breaks disc opening on ASUS BW-16D1HT drives.
- HandBrakeCLI AMD VCE (`vce_h265` / `vce_h265_10bit`) segfaults (`0xC0000005`) in `libhb` `apply_vce_preset` if `--encoder-preset` is omitted; always pass a valid VCE preset (`speed`, `balanced`, or `quality`).
