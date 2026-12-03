"""Pure-Python backend for interacting with MakeMKV (makemkvcon64.exe)."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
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
        counts: dict[str, int] = {}
        for s in sub_streams:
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
            elif attr_id == SINFO_STREAM_NAME:
                stream.stream_name = value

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


def _terminate_process(proc: subprocess.Popen[str]) -> None:
    terminate_process_tree(proc)


def run_makemkv_command(
    cmd: list[str],
    log_callback: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[[int, int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    process_callback: Optional[Callable[[Optional[subprocess.Popen[str]]], None]] = None,
) -> tuple[int, str]:
    """Execute a makemkvcon64 command synchronously, streaming logs and PRGV progress."""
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
    if process_callback:
        process_callback(proc)

    lines: list[str] = []
    status_text = ""
    cancelled = False

    try:
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                if cancel_event and cancel_event.is_set():
                    cancelled = True
                    _terminate_process(proc)
                    break

                line = raw_line.rstrip("\r\n")
                lines.append(line)

                status = parse_status_line(line)
                if status:
                    status_text = status

                prgv = parse_progress_line(line)
                if prgv:
                    if progress_callback:
                        progress_callback(prgv[0], prgv[1], prgv[2], status_text)
                    continue

                if log_callback and line and not _is_verbose_makemkv_dump_line(line):
                    log_callback(line)
        except (ValueError, OSError):
            if cancel_event and cancel_event.is_set():
                cancelled = True

        if cancel_event and cancel_event.is_set() and not cancelled:
            cancelled = True
            _terminate_process(proc)

        return_code = proc.wait()
        if cancelled:
            return -1, "\n".join(lines)
        return return_code, "\n".join(lines)
    finally:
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
    """Eject a Windows optical drive via native Win32 DeviceIoControl with WinMM fallback."""
    if sys.platform != "win32":
        return False
    cleaned = (device_path or "").strip()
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


def parse_mpls_playitem_durations_ns(mpls_path: str | Path) -> list[int]:
    """Parse Blu-ray .mpls PlayItem durations (45 kHz clock) into nanoseconds. Returns [] on failure."""
    try:
        data = Path(mpls_path).read_bytes()
    except OSError:
        return []

    if len(data) < 20:
        return []
    header = data[:8]
    if header not in (b"MPLS0100", b"MPLS0200", b"MPLS0300"):
        return []

    try:
        (playlist_start,) = struct.unpack_from(">I", data, 8)
        if playlist_start + 10 > len(data):
            return []
        num_play_items = struct.unpack_from(">H", data, playlist_start + 6)[0]
        offset = playlist_start + 10
        durations_ns: list[int] = []
        for _ in range(num_play_items):
            if offset + 22 > len(data):
                break
            (item_len,) = struct.unpack_from(">H", data, offset)
            if item_len < 20 or offset + 2 + item_len > len(data):
                break
            in_time, out_time = struct.unpack_from(">II", data, offset + 14)
            if out_time > in_time:
                durations_ns.append(((out_time - in_time) * 1_000_000_000) // 45_000)
            offset += 2 + item_len
        return durations_ns
    except struct.error:
        return []
