"""Pure-Python backend for interacting with MakeMKV (makemkvcon64.exe)."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
import re
import struct
import subprocess
import sys
import threading
import time
from typing import Callable, Optional


# MakeMKV TINFO/SINFO/CINFO attribute IDs
CINFO_VOLUME_NAME = 2
CINFO_DISC_NAME = 32

TINFO_NAME = 2
TINFO_CHAPTER_COUNT = 8
TINFO_DURATION = 9
TINFO_SIZE_STR = 10
TINFO_SIZE_BYTES = 11
TINFO_SOURCE_FILE = 16
TINFO_OUTPUT_FILENAME = 27

SINFO_TYPE = 1
SINFO_LANG_CODE = 3
SINFO_LANG_NAME = 4
SINFO_CODEC_ID = 5
SINFO_CODEC_SHORT = 6
SINFO_CHANNELS = 14
SINFO_STREAM_FLAGS = 22
SINFO_STREAM_NAME = 30

EPISODE_MIN_SECONDS = 18 * 60
EPISODE_MAX_SECONDS = 35 * 60
MEGA_TITLE_MIN_SECONDS = 60 * 60


def _short_drive_model(drive_name: str) -> str:
    """Trim verbose optical drive prefixes and firmware/serial tails for scannable dropdowns."""
    text = " ".join((drive_name or "").split())
    if not text:
        return ""
    prefixes = ("BD-RE ", "BD-ROM ", "DVD-ROM ", "DVD+RW ", "HL-DT-ST ", "ASUS ", "PIONEER ", "LG ")
    changed = True
    while changed and text:
        changed = False
        for prefix in prefixes:
            if text.upper().startswith(prefix):
                text = text[len(prefix):].strip()
                changed = True
    tokens = text.split()
    model = tokens[0] if tokens else text
    return model[:22]


@dataclass
class OpticalDrive:
    """Represents an optical drive reported by makemkvcon64 -r info disc:9999."""

    index: int
    visible: int
    flags: int
    drive_name: str
    disc_name: str
    device_path: str

    @property
    def has_disc(self) -> bool:
        return self.visible == 2

    @property
    def spec(self) -> str:
        return f"disc:{self.index}"

    @property
    def display_label(self) -> str:
        status = self.disc_name if self.disc_name else ("Disc Ready" if self.has_disc else "Empty")
        dev = f" ({self.device_path})" if self.device_path else ""
        model = _short_drive_model(self.drive_name)
        tail = f"  •  {model}" if model else ""
        return f"disc:{self.index}{dev} — [{status}]{tail}"


@dataclass
class MakeMKVStream:
    """Represents a track stream inside a MakeMKV title."""

    stream_id: int
    stream_type: str = ""  # "Video", "Audio", "Subtitles"
    lang_code: str = ""
    lang_name: str = ""
    codec_id: str = ""
    codec_short: str = ""
    channels: str = ""
    stream_name: str = ""
    is_forced: bool = False


@dataclass
class DiscTitle:
    """Represents a title discovered on a disc."""

    title_id: int
    name: str = ""
    chapter_count: int = 0
    duration_str: str = "0:00:00"
    duration_seconds: int = 0
    size_str: str = ""
    size_bytes: int = 0
    source_file: str = ""
    output_filename: str = ""
    streams: dict[int, MakeMKVStream] = field(default_factory=dict)

    @property
    def size_gb(self) -> float:
        if self.size_bytes <= 0:
            return 0.0
        return self.size_bytes / (1024 ** 3)

    def audio_summary(self) -> str:
        audio_streams = [
            s for _, s in sorted(self.streams.items())
            if s.stream_type.lower() == "audio"
        ]
        if not audio_streams:
            return "None"
        parts: list[str] = []
        for s in audio_streams:
            lang = (s.lang_code or s.lang_name or "und").upper()
            codec = s.codec_short or s.codec_id or "Audio"
            ch = f" {s.channels}ch" if s.channels else ""
            parts.append(f"{lang} {codec}{ch}".strip())
        return ", ".join(parts)

    def subtitle_summary(self) -> str:
        sub_streams = [
            s for _, s in sorted(self.streams.items())
            if s.stream_type.lower().startswith("sub")
        ]
        if not sub_streams:
            return "None"
        non_forced = [s for s in sub_streams if not s.is_forced]
        pool = non_forced if non_forced else sub_streams
        counts: dict[str, int] = {}
        for s in pool:
            lang = (s.lang_code or s.lang_name or "und").upper()
            counts[lang] = counts.get(lang, 0) + 1
        return ", ".join(f"{lang} x{cnt}" for lang, cnt in counts.items())


def _parse_csv_fields(payload: str) -> list[str]:
    return next(csv.reader([payload], delimiter=",", quotechar='"'))


def parse_duration_seconds(duration_str: str) -> int:
    """Parse MakeMKV H:MM:SS or MM:SS duration string into seconds."""
    text = duration_str.strip()
    if not text:
        return 0
    parts = text.split(":")
    try:
        nums = [int(float(p)) for p in parts]
    except ValueError:
        return 0
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    if len(nums) == 1:
        return nums[0]
    return 0


def parse_drives(output: str) -> list[OpticalDrive]:
    """Parse DRV: lines from makemkvcon64 -r info disc:9999."""
    drives: list[OpticalDrive] = []
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line.startswith("DRV:"):
            continue
        payload = line[4:]
        try:
            fields = _parse_csv_fields(payload)
        except Exception:
            continue
        if len(fields) < 7:
            continue
        try:
            idx = int(fields[0])
            visible = int(fields[1])
            flags = int(fields[2])
        except ValueError:
            continue
        # visible == 256 indicates an unused virtual slot in MakeMKV
        if visible == 256:
            continue
        drives.append(
            OpticalDrive(
                index=idx,
                visible=visible,
                flags=flags,
                drive_name=fields[4].strip(),
                disc_name=fields[5].strip(),
                device_path=fields[6].strip(),
            )
        )
    return drives


def parse_disc_info(output: str) -> tuple[str, list[DiscTitle]]:
    """Parse CINFO, TINFO, and SINFO lines from makemkvcon64 -r info disc:<N>."""
    disc_name = ""
    titles: dict[int, DiscTitle] = {}

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith("CINFO:"):
            try:
                fields = _parse_csv_fields(line[6:])
                attr_id = int(fields[0])
                value = fields[2]
            except (ValueError, IndexError, csv.Error):
                continue
            if attr_id == CINFO_DISC_NAME and value:
                disc_name = value
            elif attr_id == CINFO_VOLUME_NAME and value and not disc_name:
                disc_name = value

        elif line.startswith("TINFO:"):
            try:
                fields = _parse_csv_fields(line[6:])
                title_id = int(fields[0])
                attr_id = int(fields[1])
                value = fields[3]
            except (ValueError, IndexError, csv.Error):
                continue

            title = titles.setdefault(title_id, DiscTitle(title_id=title_id))
            if attr_id == TINFO_NAME:
                title.name = value
            elif attr_id == TINFO_CHAPTER_COUNT:
                try:
                    title.chapter_count = int(value)
                except ValueError:
                    pass
            elif attr_id == TINFO_DURATION:
                title.duration_str = value
                title.duration_seconds = parse_duration_seconds(value)
            elif attr_id == TINFO_SIZE_STR:
                title.size_str = value
            elif attr_id == TINFO_SIZE_BYTES:
                try:
                    title.size_bytes = int(value)
                except ValueError:
                    pass
            elif attr_id == TINFO_SOURCE_FILE:
                title.source_file = value
            elif attr_id == TINFO_OUTPUT_FILENAME:
                title.output_filename = value

        elif line.startswith("SINFO:"):
            try:
                fields = _parse_csv_fields(line[6:])
                title_id = int(fields[0])
                stream_id = int(fields[1])
                attr_id = int(fields[2])
                value = fields[4]
            except (ValueError, IndexError, csv.Error):
                continue

            title = titles.setdefault(title_id, DiscTitle(title_id=title_id))
            stream = title.streams.setdefault(stream_id, MakeMKVStream(stream_id=stream_id))
            if attr_id == SINFO_TYPE:
                stream.stream_type = value
            elif attr_id == SINFO_LANG_CODE:
                stream.lang_code = value
            elif attr_id == SINFO_LANG_NAME:
                stream.lang_name = value
            elif attr_id == SINFO_CODEC_ID:
                stream.codec_id = value
            elif attr_id == SINFO_CODEC_SHORT:
                stream.codec_short = value
            elif attr_id == SINFO_CHANNELS:
                stream.channels = value
            elif attr_id == SINFO_STREAM_FLAGS:
                try:
                    if int(value) & 0x200:
                        stream.is_forced = True
                except ValueError:
                    pass
            elif attr_id == SINFO_STREAM_NAME:
                stream.stream_name = value
                if re.search(r"(?<!non[- ])\bforced\b", value, re.IGNORECASE):
                    stream.is_forced = True

    ordered = [titles[tid] for tid in sorted(titles)]
    return disc_name, ordered


def parse_progress_line(line: str) -> Optional[tuple[int, int, int]]:
    """Parse PRGV:<current>,<total>,<max> line."""
    text = line.strip()
    if not text.startswith("PRGV:"):
        return None
    parts = text[5:].split(",")
    if len(parts) < 3:
        return None
    try:
        return int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None


def parse_status_line(line: str) -> Optional[str]:
    """Parse PRGC: or PRGT: message text."""
    text = line.strip()
    if not (text.startswith("PRGC:") or text.startswith("PRGT:")):
        return None
    try:
        fields = _parse_csv_fields(text[5:])
    except csv.Error:
        return None
    if len(fields) >= 3:
        return fields[2].strip()
    return None


def _deduplicate_titles(titles: list[DiscTitle]) -> list[DiscTitle]:
    """Keep first occurrence when multiple playlists mirror the exact same source/content."""
    seen_sources: set[str] = set()
    seen_signatures: set[tuple[int, int, int]] = set()
    unique: list[DiscTitle] = []
    for t in titles:
        src = t.source_file.strip().lower()
        sig = (t.duration_seconds, t.chapter_count, t.size_bytes)
        if src and src in seen_sources:
            continue
        if t.duration_seconds > 0 and sig in seen_signatures:
            continue
        if src:
            seen_sources.add(src)
        if t.duration_seconds > 0:
            seen_signatures.add(sig)
        unique.append(t)
    return unique


def select_recommended_titles(
    titles: list[DiscTitle],
    strategy: str = "mega_preferred",
) -> tuple[list[int], bool]:
    """Return (selected_title_ids, should_pause_for_chapters) for the given strategy."""
    if not titles:
        return [], False

    unique = _deduplicate_titles(titles)
    mega_titles = [t for t in unique if t.duration_seconds > MEGA_TITLE_MIN_SECONDS]
    episode_titles = [
        t for t in unique
        if EPISODE_MIN_SECONDS <= t.duration_seconds <= EPISODE_MAX_SECONDS
    ]

    if strategy == "feature_preferred":
        if mega_titles:
            longest = max(mega_titles, key=lambda t: (t.duration_seconds, t.size_bytes))
            return [longest.title_id], False
        nontrivial = [t for t in unique if t.duration_seconds >= 300]
        if nontrivial:
            longest = max(nontrivial, key=lambda t: (t.duration_seconds, t.size_bytes))
            return [longest.title_id], False
        return [], False

    if strategy == "mega_preferred":
        if len(mega_titles) == 1:
            return [mega_titles[0].title_id], True
        if episode_titles:
            return [t.title_id for t in episode_titles], False
        if len(mega_titles) > 1:
            longest = max(mega_titles, key=lambda t: (t.duration_seconds, t.size_bytes))
            return [longest.title_id], True
    else:
        # "episodes_preferred" (Sentai, Crunchyroll / Funimation, Manual)
        if episode_titles:
            return [t.title_id for t in episode_titles], False
        if len(mega_titles) == 1:
            return [mega_titles[0].title_id], True
        if len(mega_titles) > 1:
            longest = max(mega_titles, key=lambda t: (t.duration_seconds, t.size_bytes))
            return [longest.title_id], True

    # Fallback: pick longest non-trivial title (>5 min) if nothing matched standard buckets
    nontrivial = [t for t in unique if t.duration_seconds >= 300]
    if nontrivial:
        longest = max(nontrivial, key=lambda t: (t.duration_seconds, t.size_bytes))
        return [longest.title_id], longest.duration_seconds > MEGA_TITLE_MIN_SECONDS

    return [], False


def build_scan_drives_cmd(makemkv_exe: str, noscan: bool = False) -> list[str]:
    cmd = [makemkv_exe, "-r"]
    if noscan:
        cmd.append("--noscan")
    cmd.extend(["info", "disc:9999"])
    return cmd


def build_scan_disc_cmd(makemkv_exe: str, disc_spec: str, directio: bool = False) -> list[str]:
    cmd = [makemkv_exe, "-r", "--noscan"]
    if directio:
        cmd.append("--directio=true")
    cmd.extend(["--progress=-same", "info", disc_spec])
    return cmd


def build_auto_makemkv_profile_xml() -> str:
    """Build a MakeMKV .mmcp.xml profile keeping all audio & non-forced subtitle tracks across all languages."""
    sel = "+sel:all,-sel:mvcvideo,-sel:forced,=100:all"
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<profile>\n"
        '    <name lang="eng">RipDeck All Non-Forced</name>\n'
        "    <mkvSettings\n"
        '        ignoreForcedSubtitlesFlag="true"\n'
        '        useISO639Type2T="false"\n'
        '        setFirstAudioTrackAsDefault="true"\n'
        '        setFirstSubtitleTrackAsDefault="false"\n'
        '        setFirstForcedSubtitleTrackAsDefault="false"\n'
        '        insertFirstChapter00IfMissing="true"\n'
        "    />\n"
        f'    <profileSettings app_DefaultSelectionString="{sel}" />\n'
        '    <outputSettings name="copy" outputFormat="directCopy">\n'
        '        <description lang="eng">Copy track as is</description>\n'
        "    </outputSettings>\n"
        '    <outputSettings name="lpcm" outputFormat="LPCM-raw">\n'
        '        <description lang="eng">Save as raw LPCM</description>\n'
        "    </outputSettings>\n"
        '    <outputSettings name="wavex" outputFormat="LPCM-wavex">\n'
        '        <description lang="eng">Save as LPCM in WAV container</description>\n'
        "    </outputSettings>\n"
        '    <trackSettings input="default">\n'
        f'        <output outputSettingsName="copy" defaultSelection="{sel}" />\n'
        "    </trackSettings>\n"
        '    <trackSettings input="LPCM-stereo">\n'
        f'        <output outputSettingsName="lpcm" defaultSelection="{sel}" />\n'
        "    </trackSettings>\n"
        '    <trackSettings input="LPCM-multi">\n'
        f'        <output outputSettingsName="wavex" defaultSelection="{sel}" />\n'
        "    </trackSettings>\n"
        "</profile>\n"
    )


def write_auto_makemkv_profile(dest_path: str | Path) -> Path:
    """Write the auto-generated MakeMKV .mmcp.xml profile to disk and return its Path."""
    p = Path(dest_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(build_auto_makemkv_profile_xml(), encoding="utf-8")
    return p


def build_rip_cmd(
    makemkv_exe: str,
    disc_spec: str,
    title_id: int,
    output_dir: str | Path,
    profile_path: str = "",
    directio: bool = False,
) -> list[str]:
    cmd = [makemkv_exe, "-r", "--noscan"]
    if directio:
        cmd.append("--directio=true")
    cmd.append("--progress=-same")
    if profile_path and profile_path.strip():
        cmd.append(f"--profile={profile_path.strip()}")
    cmd.extend(["mkv", disc_spec, str(title_id), str(output_dir)])
    return cmd


def _windows_creation_flags() -> int:
    if sys.platform == "win32":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    return 0


def terminate_process_tree(proc: Optional[subprocess.Popen[str]]) -> None:
    """Force-terminate a subprocess tree and close its stdout pipe so readers unblock immediately."""
    if proc is None:
        return
    if proc.poll() is None:
        if sys.platform == "win32":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    timeout=4,
                    creationflags=_windows_creation_flags(),
                )
            except Exception:
                pass
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
    try:
        if proc.stdout is not None:
            proc.stdout.close()
    except Exception:
        pass


def _is_verbose_makemkv_dump_line(line: str) -> bool:
    """Return True for raw per-title/per-stream metadata dump lines that bloat the UI log."""
    return line.startswith(("SINFO:", "TINFO:", "CINFO:"))


def has_on_the_fly_decryption_warning(output: str) -> bool:
    """Return True if MakeMKV reported MSG:3334 (3rd-party on-the-fly decryption such as Xreveal/AnyDVD)."""
    if not output:
        return False
    return "MSG:3334," in output or "on-the-fly decryption" in output.lower()


def extract_makemkv_failure_summary(output: str) -> str:
    """Extract a concise human-readable failure reason from MakeMKV MSG: lines when no MKV was saved."""
    if not output:
        return ""
    first_2003 = ""
    first_scsi_2003 = ""
    first_5003 = ""
    first_summary = ""
    first_1002 = ""

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line.startswith("MSG:"):
            continue
        try:
            fields = _parse_csv_fields(line[4:])
        except Exception:
            continue
        if len(fields) < 4:
            continue
        msg_id = fields[0].strip()
        msg_text = " ".join(fields[3].strip().split())
        if not msg_text:
            continue
        if msg_id == "2003":
            if not first_2003:
                first_2003 = msg_text
            if not first_scsi_2003 and "scsi error" in msg_text.lower():
                first_scsi_2003 = msg_text
        elif msg_id == "5003" and not first_5003:
            first_5003 = msg_text
        elif msg_id in ("5004", "5037") and not first_summary:
            first_summary = msg_text
        elif msg_id == "1002" and not first_1002:
            first_1002 = msg_text

    best_2003 = first_scsi_2003 or first_2003
    if best_2003:
        return f"MakeMKV failed to save title — {best_2003}"
    if first_5003:
        return first_5003
    if first_summary:
        return first_summary
    if first_1002:
        return first_1002
    return ""


def normalize_device_path(device_path: str) -> str:
    """Normalize an optical device path for reliable identity comparisons across Windows and macOS."""
    cleaned = (device_path or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) >= 2 and cleaned[1] == ":" and cleaned[0].isalpha():
        return f"{cleaned[0].lower()}:"
    return cleaned.rstrip("/\\")


def _parse_disc_spec_index(disc_spec: str) -> Optional[int]:
    spec = (disc_spec or "").strip().lower()
    if not spec.startswith("disc:"):
        return None
    try:
        return int(spec.split(":", 1)[1])
    except ValueError:
        return None


def detect_drive_identity_mismatch(
    line: str,
    expected_disc_spec: str,
    expected_device_path: str,
) -> Optional[str]:
    """Return an error reason if a MakeMKV DRV: line shows disc:<N> now points to a different drive."""
    if not line or not line.startswith("DRV:"):
        return None
    expected_idx = _parse_disc_spec_index(expected_disc_spec)
    expected_norm = normalize_device_path(expected_device_path)
    if expected_idx is None or not expected_norm:
        return None
    drives = parse_drives(line)
    for drv in drives:
        if drv.index != expected_idx:
            continue
        actual_norm = normalize_device_path(drv.device_path)
        if actual_norm and actual_norm != expected_norm:
            model = _short_drive_model(drv.drive_name) or drv.drive_name or "unknown drive"
            return (
                f"Drive index {expected_disc_spec} switched from {expected_device_path} to "
                f"{drv.device_path} ({model}) after a USB/drive reconnect — aborted to prevent ripping the wrong disc. "
                f"Click Refresh Drives before retrying."
            )
    return None


def classify_makemkv_hardware_error(line: str) -> Optional[str]:
    """Classify fatal optical drive SCSI timeout or OS disconnect lines emitted by MakeMKV."""
    if not line:
        return None
    low = line.lower()
    if (
        "status_device_not_connected" in low
        or "this device does not exist" in low
        or "a device which does not exist was specified" in low
    ):
        return "disconnect"
    if (
        "timeout on logical unit" in low
        or "hardware error:timeout" in low
        or "scsi error - hardware error" in low
    ):
        return "timeout"
    return None


MAKEMKV_STARTUP_LOCK = threading.Lock()


def find_drive_spec_for_device(
    drives: list[OpticalDrive],
    expected_device_path: str,
) -> Optional[str]:
    """Return the MakeMKV disc:<N> spec matching expected_device_path, or None."""
    expected_norm = normalize_device_path(expected_device_path)
    if not expected_norm:
        return None
    for drv in drives:
        if normalize_device_path(drv.device_path) == expected_norm:
            return drv.spec
    return None


def resolve_drive_spec_by_device_path(
    makemkv_exe: str,
    expected_device_path: str,
    fallback_disc_spec: str = "",
    log_callback: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    process_callback: Optional[Callable[[Optional[subprocess.Popen[str]]], None]] = None,
    startup_lock: Optional[threading.Lock] = None,
) -> tuple[str, list[OpticalDrive]]:
    """Run a quick --noscan probe to map an OS device path (e.g. 'B:') to its current disc:<N> index."""
    cmd = build_scan_drives_cmd(makemkv_exe, noscan=True)
    _rc, out = run_makemkv_command(
        cmd,
        log_callback=log_callback,
        cancel_event=cancel_event,
        process_callback=process_callback,
        stall_timeout_seconds=25.0,
        startup_lock=startup_lock,
    )
    drives = parse_drives(out)
    matched = find_drive_spec_for_device(drives, expected_device_path)
    return (matched or fallback_disc_spec), drives


def _terminate_process(proc: subprocess.Popen[str]) -> None:
    terminate_process_tree(proc)


def run_makemkv_command(
    cmd: list[str],
    log_callback: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[[int, int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    process_callback: Optional[Callable[[Optional[subprocess.Popen[str]]], None]] = None,
    expected_disc_spec: str = "",
    expected_device_path: str = "",
    stall_timeout_seconds: float = 0.0,
    max_scsi_timeouts: int = 3,
    max_disconnect_errors: int = 2,
    abort_reason_out: Optional[list[str]] = None,
    startup_lock: Optional[threading.Lock] = None,
    startup_lock_timeout_seconds: float = 35.0,
    decryption_warning_callback: Optional[Callable[[], None]] = None,
) -> tuple[int, str]:
    """Execute a makemkvcon64 command synchronously, streaming logs, PRGV progress, and safety guards."""
    lock_held = False
    lock_release_guard = threading.Lock()

    def _release_startup_lock() -> None:
        nonlocal lock_held
        if startup_lock is None:
            return
        with lock_release_guard:
            if lock_held:
                lock_held = False
                startup_lock.release()

    if startup_lock is not None:
        while True:
            if cancel_event and cancel_event.is_set():
                return -1, ""
            if startup_lock.acquire(timeout=0.2):
                lock_held = True
                break

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=_windows_creation_flags(),
        )
    except Exception:
        _release_startup_lock()
        raise

    if process_callback:
        process_callback(proc)

    lines: list[str] = []
    status_text = ""
    cancelled = False
    guard_reason: Optional[str] = None
    scsi_timeout_count = 0
    disconnect_count = 0
    last_prgv: Optional[tuple[int, int]] = None
    decryption_warned = False

    state_lock = threading.Lock()
    start_time = time.monotonic()
    last_activity = start_time
    done_event = threading.Event()

    def _trigger_guard(reason: str) -> None:
        nonlocal guard_reason
        with state_lock:
            if guard_reason is None:
                guard_reason = reason
        _terminate_process(proc)

    watchdog_thread: Optional[threading.Thread] = None
    need_stall_wd = bool(stall_timeout_seconds and stall_timeout_seconds > 0)
    need_lock_wd = bool(startup_lock is not None and startup_lock_timeout_seconds and startup_lock_timeout_seconds > 0)
    if need_stall_wd or need_lock_wd:
        intervals: list[float] = []
        if need_stall_wd:
            intervals.append(min(2.0, max(0.05, float(stall_timeout_seconds) / 4.0)))
        if need_lock_wd:
            intervals.append(min(2.0, max(0.05, float(startup_lock_timeout_seconds) / 4.0)))
        poll_interval = min(intervals)

        def _watchdog() -> None:
            while not done_event.wait(timeout=poll_interval):
                now = time.monotonic()
                if need_lock_wd and (now - start_time) >= startup_lock_timeout_seconds:
                    _release_startup_lock()
                if cancel_event and cancel_event.is_set():
                    return
                if not need_stall_wd:
                    if not lock_held:
                        return
                    continue
                with state_lock:
                    if guard_reason is not None:
                        return
                    elapsed = now - last_activity
                    cur_status = status_text or "disc access"
                if elapsed >= stall_timeout_seconds:
                    _trigger_guard(
                        f"MakeMKV stalled for {int(stall_timeout_seconds)}s with no progress during "
                        f"'{cur_status}' (optical drive not responding) — aborted."
                    )
                    return

        watchdog_thread = threading.Thread(target=_watchdog, daemon=True)
        watchdog_thread.start()

    try:
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                if cancel_event and cancel_event.is_set():
                    cancelled = True
                    _terminate_process(proc)
                    break
                with state_lock:
                    if guard_reason is not None:
                        break

                line = raw_line.rstrip("\r\n")
                lines.append(line)

                if lock_held and (
                    line.startswith("PRGC:5017,")
                    or line.startswith("PRGT:5024,")
                    or "Saving to MKV file" in line
                    or line.startswith("TCOUNT:")
                    or line.startswith("MSG:5011,")
                ):
                    _release_startup_lock()

                if (
                    not decryption_warned
                    and decryption_warning_callback is not None
                    and has_on_the_fly_decryption_warning(line)
                ):
                    decryption_warned = True
                    try:
                        decryption_warning_callback()
                    except Exception:
                        pass

                status = parse_status_line(line)
                if status:
                    with state_lock:
                        status_text = status
                        last_activity = time.monotonic()

                prgv = parse_progress_line(line)
                if prgv:
                    pair = (prgv[0], prgv[1])
                    if last_prgv is None or pair != last_prgv:
                        last_prgv = pair
                        with state_lock:
                            last_activity = time.monotonic()
                    if progress_callback:
                        progress_callback(prgv[0], prgv[1], prgv[2], status_text)
                    continue

                if log_callback and line and not _is_verbose_makemkv_dump_line(line):
                    log_callback(line)

                # Guard 1: verify disc:<N> still points to the expected drive letter / device path
                if expected_disc_spec and expected_device_path:
                    mismatch = detect_drive_identity_mismatch(line, expected_disc_spec, expected_device_path)
                    if mismatch:
                        _trigger_guard(mismatch)
                        break

                # Guard 2: abort quickly on repeated SCSI hardware timeouts or USB disconnects
                hw_err = classify_makemkv_hardware_error(line)
                if hw_err == "disconnect":
                    disconnect_count += 1
                    if max_disconnect_errors > 0 and disconnect_count >= max_disconnect_errors:
                        _trigger_guard(
                            f"Optical drive disconnected during rip ({expected_device_path or expected_disc_spec or 'drive'}: "
                            f"OS device not connected) — aborted remaining titles. Check USB cable/power and click Refresh Drives."
                        )
                        break
                elif hw_err == "timeout":
                    scsi_timeout_count += 1
                    if max_scsi_timeouts > 0 and scsi_timeout_count >= max_scsi_timeouts:
                        _trigger_guard(
                            f"Optical drive wedged with {scsi_timeout_count} consecutive SCSI hardware timeouts "
                            f"({expected_device_path or expected_disc_spec or 'drive'}) — aborted remaining titles. "
                            f"Power-cycle the drive and wipe the disc before retrying."
                        )
                        break
                elif line:
                    with state_lock:
                        last_activity = time.monotonic()
        except (ValueError, OSError):
            if cancel_event and cancel_event.is_set():
                cancelled = True

        if cancel_event and cancel_event.is_set() and not cancelled and guard_reason is None:
            cancelled = True
            _terminate_process(proc)

        return_code = proc.wait()
        with state_lock:
            triggered_reason = guard_reason
        if triggered_reason:
            if abort_reason_out is not None:
                abort_reason_out.append(triggered_reason)
            return -2, "\n".join(lines)
        if cancelled:
            return -1, "\n".join(lines)
        return return_code, "\n".join(lines)
    finally:
        _release_startup_lock()
        done_event.set()
        if watchdog_thread is not None:
            watchdog_thread.join(timeout=1.0)
        if process_callback:
            process_callback(None)


def _win32_ioctl_eject(drive_letter: str) -> bool:
    """Unlock and eject a Windows optical drive via IOCTL_STORAGE_EJECT_MEDIA."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.DeviceIoControl.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    GENERIC_READ = 0x80000000
    FILE_SHARE_RW = 0x00000003
    OPEN_EXISTING = 3
    INVALID_HANDLE = wintypes.HANDLE(-1).value
    IOCTL_STORAGE_MEDIA_REMOVAL = 0x002D4804
    IOCTL_STORAGE_EJECT_MEDIA = 0x002D4808

    handle = kernel32.CreateFileW(
        f"\\\\.\\{drive_letter}",
        GENERIC_READ,
        FILE_SHARE_RW,
        None,
        OPEN_EXISTING,
        0,
        None,
    )
    if not handle or handle == INVALID_HANDLE:
        return False
    try:
        bytes_ret = wintypes.DWORD(0)
        unlock_flag = ctypes.c_byte(0)
        kernel32.DeviceIoControl(
            handle,
            IOCTL_STORAGE_MEDIA_REMOVAL,
            ctypes.byref(unlock_flag),
            1,
            None,
            0,
            ctypes.byref(bytes_ret),
            None,
        )
        ok = bool(
            kernel32.DeviceIoControl(
                handle,
                IOCTL_STORAGE_EJECT_MEDIA,
                None,
                0,
                None,
                0,
                ctypes.byref(bytes_ret),
                None,
            )
        )
        return ok
    finally:
        kernel32.CloseHandle(handle)


def eject_optical_drive(device_path: str) -> bool:
    """Eject an optical drive (Win32 DeviceIoControl/WinMM on Windows, diskutil/drutil on macOS, eject on Linux)."""
    cleaned = (device_path or "").strip()
    if sys.platform == "darwin":
        try:
            if cleaned.startswith("/dev/"):
                disk_dev = cleaned.replace("/dev/rdisk", "/dev/disk", 1)
                proc = subprocess.run(["diskutil", "eject", disk_dev], capture_output=True, timeout=10)
                if proc.returncode == 0:
                    return True
            proc = subprocess.run(["drutil", "eject"], capture_output=True, timeout=10)
            return proc.returncode == 0
        except Exception:
            return False
    if sys.platform.startswith("linux"):
        try:
            cmd = ["eject", cleaned] if cleaned.startswith("/dev/") else ["eject"]
            proc = subprocess.run(cmd, capture_output=True, timeout=10)
            return proc.returncode == 0
        except Exception:
            return False
    if sys.platform != "win32":
        return False
    if not cleaned:
        return False
    # Extract single drive letter (e.g. "A:" or "D:" from "D:\\")
    drive_letter = ""
    if len(cleaned) >= 2 and cleaned[0].isalpha() and cleaned[1] == ":":
        drive_letter = f"{cleaned[0].upper()}:"
    if not drive_letter:
        return False

    try:
        if _win32_ioctl_eject(drive_letter):
            return True
        time.sleep(1.2)
        if _win32_ioctl_eject(drive_letter):
            return True
    except Exception:
        pass

    try:
        import ctypes

        winmm = ctypes.windll.winmm
        alias = f"animemkv_eject_{drive_letter[0]}"
        winmm.mciSendStringW(f"open {drive_letter} type cdaudio alias {alias}", None, 0, None)
        rc = winmm.mciSendStringW(f"set {alias} door open", None, 0, None)
        winmm.mciSendStringW(f"close {alias}", None, 0, None)
        return rc == 0
    except Exception:
        return False


def resolve_bdmv_playlist_dir(device_path: str) -> Optional[Path]:
    """Resolve the BDMV/PLAYLIST directory for a mounted Blu-ray optical drive or folder."""
    cleaned = (device_path or "").strip()
    if not cleaned:
        return None
    if len(cleaned) >= 2 and cleaned[1] == ":" and cleaned[0].isalpha():
        root = Path(f"{cleaned[0].upper()}:\\")
    else:
        root = Path(cleaned)
    playlist_dir = root / "BDMV" / "PLAYLIST"
    try:
        if playlist_dir.is_dir():
            return playlist_dir
    except OSError:
        return None
    return None


@dataclass
class MplsPlayItem:
    """Single PlayItem clip segment inside a Blu-ray .mpls playlist."""

    clip_name: str
    in_time_45k: int
    out_time_45k: int
    duration_ns: int


@dataclass
class MplsChapterMark:
    """Single entry-mark (chapter) inside a Blu-ray .mpls playlist."""

    mark_index: int
    play_item_id: int
    timestamp_45k: int
    timeline_ns: int


@dataclass
class MplsPlaylistInfo:
    """Parsed PlayItem and PlayListMark metadata from a Blu-ray .mpls file."""

    source_file: str
    play_items: list[MplsPlayItem] = field(default_factory=list)
    chapter_marks: list[MplsChapterMark] = field(default_factory=list)
    total_duration_ns: int = 0


@dataclass
class DiscPlaylistDiscovery:
    """Disc-level Blu-ray playlist split discovery result persisted as a sidecar beside MKVs."""

    source_playlist: str = ""
    discovery_method: str = ""  # "mpls_playitems" | "sibling_episode_playlists" | "mpls_single" | ""
    playitem_durations_ns: list[int] = field(default_factory=list)
    mark_boundary_chapters: list[int] = field(default_factory=list)
    sibling_playlists: list[str] = field(default_factory=list)
    notes: str = ""


def parse_mpls_details(mpls_path: str | Path) -> Optional[MplsPlaylistInfo]:
    """Parse Blu-ray .mpls PlayItems and PlayListMark chapter marks (45 kHz clock)."""
    path = Path(mpls_path)
    try:
        data = path.read_bytes()
    except OSError:
        return None

    if len(data) < 20:
        return None
    header = data[:8]
    if header not in (b"MPLS0100", b"MPLS0200", b"MPLS0300"):
        return None

    try:
        playlist_start, mark_start = struct.unpack_from(">II", data, 8)
        if playlist_start + 10 > len(data):
            return None
        num_play_items = struct.unpack_from(">H", data, playlist_start + 6)[0]
        offset = playlist_start + 10
        play_items: list[MplsPlayItem] = []
        cum_before_ns: list[int] = []
        total_ns = 0
        for _ in range(num_play_items):
            if offset + 22 > len(data):
                break
            (item_len,) = struct.unpack_from(">H", data, offset)
            if item_len < 20 or offset + 2 + item_len > len(data):
                break
            clip_name = data[offset + 2 : offset + 7].decode("ascii", errors="ignore").strip("\x00 ")
            in_time, out_time = struct.unpack_from(">II", data, offset + 14)
            dur_ns = ((out_time - in_time) * 1_000_000_000) // 45_000 if out_time > in_time else 0
            cum_before_ns.append(total_ns)
            total_ns += dur_ns
            play_items.append(
                MplsPlayItem(
                    clip_name=clip_name,
                    in_time_45k=in_time,
                    out_time_45k=out_time,
                    duration_ns=dur_ns,
                )
            )
            offset += 2 + item_len

        chapter_marks: list[MplsChapterMark] = []
        if 0 < mark_start and mark_start + 6 <= len(data):
            num_marks = struct.unpack_from(">H", data, mark_start + 4)[0]
            m_off = mark_start + 6
            entry_idx = 0
            for _ in range(num_marks):
                if m_off + 14 > len(data):
                    break
                mark_type = data[m_off + 1]
                play_item_id = struct.unpack_from(">H", data, m_off + 2)[0]
                mark_ts = struct.unpack_from(">I", data, m_off + 4)[0]
                if mark_type == 1 and 0 <= play_item_id < len(play_items):
                    entry_idx += 1
                    pi = play_items[play_item_id]
                    rel_ticks = max(0, mark_ts - pi.in_time_45k)
                    timeline_ns = cum_before_ns[play_item_id] + (rel_ticks * 1_000_000_000) // 45_000
                    chapter_marks.append(
                        MplsChapterMark(
                            mark_index=entry_idx,
                            play_item_id=play_item_id,
                            timestamp_45k=mark_ts,
                            timeline_ns=timeline_ns,
                        )
                    )
                m_off += 14

        return MplsPlaylistInfo(
            source_file=path.name,
            play_items=play_items,
            chapter_marks=chapter_marks,
            total_duration_ns=total_ns,
        )
    except struct.error:
        return None


def parse_mpls_playitem_durations_ns(mpls_path: str | Path) -> list[int]:
    """Parse Blu-ray .mpls PlayItem durations (45 kHz clock) into nanoseconds. Returns [] on failure."""
    info = parse_mpls_details(mpls_path)
    if info is None:
        return []
    return [pi.duration_ns for pi in info.play_items if pi.duration_ns > 0]


def discover_disc_playlist_splits(
    playlist_dir: str | Path,
    target_source_file: str,
) -> DiscPlaylistDiscovery:
    """Discover episode split boundaries from a Blu-ray playlist or sibling episode playlists.

    Case A: Target .mpls directly lists >= 2 episode-length PlayItems (10-150 min each).
    Case B: Target is a single-PlayItem Play-All .mpls (or .m2ts clip), and sibling *.mpls
            files in BDMV/PLAYLIST reference non-overlapping episode sub-ranges of the same clip.
    """
    p_dir = Path(playlist_dir)
    src_name = Path(target_source_file).name if target_source_file else ""
    if not src_name or not p_dir.is_dir():
        return DiscPlaylistDiscovery()

    ep_min_ns = 10 * 60 * 1_000_000_000
    ep_max_ns = 150 * 60 * 1_000_000_000

    target_info: Optional[MplsPlaylistInfo] = None
    if src_name.lower().endswith(".mpls"):
        target_info = parse_mpls_details(p_dir / src_name)
        if target_info is not None:
            valid_durs = [pi.duration_ns for pi in target_info.play_items if pi.duration_ns > 0]
            ep_durs = [d for d in valid_durs if ep_min_ns <= d <= ep_max_ns]
            if len(valid_durs) >= 2 and len(ep_durs) >= 2:
                mark_chapters: list[int] = []
                if target_info.chapter_marks:
                    prev_pid = target_info.chapter_marks[0].play_item_id
                    for mk in target_info.chapter_marks[1:]:
                        if mk.play_item_id != prev_pid:
                            if 0 <= prev_pid < len(target_info.play_items):
                                if target_info.play_items[prev_pid].duration_ns >= ep_min_ns:
                                    mark_chapters.append(mk.mark_index)
                            prev_pid = mk.play_item_id
                return DiscPlaylistDiscovery(
                    source_playlist=target_info.source_file,
                    discovery_method="mpls_playitems",
                    playitem_durations_ns=valid_durs,
                    mark_boundary_chapters=mark_chapters,
                    notes=f"Discovered {len(ep_durs)} episode PlayItems in {target_info.source_file}.",
                )

    # Case B: Single-PlayItem Play-All .mpls or raw .m2ts clip -> inspect sibling *.mpls
    target_clip = ""
    t_in = 0
    t_out = 0
    t_dur_ns = 0
    if target_info is not None and len(target_info.play_items) == 1:
        pi0 = target_info.play_items[0]
        target_clip = pi0.clip_name
        t_in = pi0.in_time_45k
        t_out = pi0.out_time_45k
        t_dur_ns = pi0.duration_ns
    elif src_name.lower().endswith(".m2ts"):
        target_clip = Path(src_name).stem

    if target_clip:
        tol_45k = 90_000  # 2 seconds
        candidates: list[tuple[str, MplsPlayItem]] = []
        seen_ranges: list[tuple[int, int]] = []
        for cand_path in sorted(p_dir.glob("*.mpls")):
            if cand_path.name.lower() == src_name.lower():
                continue
            cand_info = parse_mpls_details(cand_path)
            if cand_info is None or len(cand_info.play_items) != 1:
                continue
            cpi = cand_info.play_items[0]
            if cpi.clip_name != target_clip:
                continue
            if not (ep_min_ns <= cpi.duration_ns <= ep_max_ns):
                continue
            if t_dur_ns > 0 and cpi.duration_ns >= int(t_dur_ns * 0.90):
                continue
            if t_out > t_in and (cpi.in_time_45k < t_in - tol_45k or cpi.out_time_45k > t_out + tol_45k):
                continue
            # Deduplicate mirror playlists pointing at the exact same time window
            if any(abs(cpi.in_time_45k - si) <= tol_45k and abs(cpi.out_time_45k - so) <= tol_45k for si, so in seen_ranges):
                continue
            seen_ranges.append((cpi.in_time_45k, cpi.out_time_45k))
            candidates.append((cand_path.name, cpi))

        candidates.sort(key=lambda pair: (pair[1].in_time_45k, pair[0]))
        selected: list[tuple[str, MplsPlayItem]] = []
        for cname, cpi in candidates:
            if not selected or cpi.in_time_45k >= selected[-1][1].out_time_45k - tol_45k:
                selected.append((cname, cpi))

        if len(selected) >= 2:
            covered_ns = sum(cpi.duration_ns for _, cpi in selected)
            if t_dur_ns <= 0 or covered_ns >= int(t_dur_ns * 0.65):
                base_in = t_in if t_out > t_in else selected[0][1].in_time_45k
                ep_durations_ns: list[int] = []
                for idx, (_, cpi) in enumerate(selected):
                    if idx + 1 < len(selected):
                        start_t = base_in if idx == 0 else cpi.in_time_45k
                        next_t = selected[idx + 1][1].in_time_45k
                        seg_ns = ((next_t - start_t) * 1_000_000_000) // 45_000 if next_t > start_t else cpi.duration_ns
                        ep_durations_ns.append(seg_ns)
                    else:
                        last_ns = ((t_out - cpi.in_time_45k) * 1_000_000_000) // 45_000 if t_out > cpi.in_time_45k else cpi.duration_ns
                        ep_durations_ns.append(last_ns)
                sib_names = [cname for cname, _ in selected]
                return DiscPlaylistDiscovery(
                    source_playlist=src_name,
                    discovery_method="sibling_episode_playlists",
                    playitem_durations_ns=ep_durations_ns,
                    sibling_playlists=sib_names,
                    notes=f"Discovered {len(selected)} sibling episode playlists ({', '.join(sib_names)}) for clip {target_clip}.",
                )

    if target_info is not None:
        valid_durs = [pi.duration_ns for pi in target_info.play_items if pi.duration_ns > 0]
        return DiscPlaylistDiscovery(
            source_playlist=target_info.source_file,
            discovery_method="mpls_single",
            playitem_durations_ns=valid_durs,
            notes=f"Single-item playlist {target_info.source_file} ({len(valid_durs)} PlayItem).",
        )

    return DiscPlaylistDiscovery()
