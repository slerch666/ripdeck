"""Pure-Python HandBrakeCLI backend for video compression presets, JSON import, progress parsing, and safe execution."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from typing import Callable, Optional

from makemkv_backend import _windows_creation_flags, terminate_process_tree
from mkvmerge_backend import _resolve_unique_target


@dataclass(frozen=True)
class CompressionPreset:
    """User-friendly compression preset mapped to HandBrakeCLI flags."""

    key: str
    label: str
    description: str
    extra_args: tuple[str, ...]


BUILTIN_COMPRESSION_PRESETS: tuple[CompressionPreset, ...] = (
    CompressionPreset(
        key="balanced_1080p_hevc",
        label="Balanced 1080p — Small & Sharp (H.265, Recommended)",
        description="Great balance of file size and crisp quality (H.265 RF 20, medium speed, up to 1080p).",
        extra_args=("-f", "av_mkv", "-e", "x265", "--encoder-preset", "medium", "-q", "20", "--maxWidth", "1920", "--maxHeight", "1080"),
    ),
    CompressionPreset(
        key="high_quality_1080p_hevc",
        label="High Quality 1080p — Archival (H.265 10-bit)",
        description="Near-transparent archival encode (10-bit H.265 RF 18, slower for clean gradients, up to 1080p).",
        extra_args=("-f", "av_mkv", "-e", "x265_10bit", "--encoder-preset", "slow", "-q", "18", "--maxWidth", "1920", "--maxHeight", "1080"),
    ),
    CompressionPreset(
        key="compact_extras_1080p",
        label="Compact Bonus / Extras — Maximum Savings (H.265)",
        description="Fast, tight compression ideal for bonus features, trailers, and interviews (H.265 RF 24, fast).",
        extra_args=("-f", "av_mkv", "-e", "x265", "--encoder-preset", "fast", "-q", "24", "--maxWidth", "1920", "--maxHeight", "1080"),
    ),
    CompressionPreset(
        key="compatible_1080p_h264",
        label="Max Compatibility 1080p — Plays Everywhere (H.264)",
        description="Universal H.264 compatibility for older TVs, browsers, and streaming sticks (RF 20, up to 1080p).",
        extra_args=("-f", "av_mkv", "-e", "x264", "--encoder-preset", "medium", "-q", "20", "--maxWidth", "1920", "--maxHeight", "1080"),
    ),
    CompressionPreset(
        key="compact_720p",
        label="Small 720p — Portable / Mobile Friendly (H.265)",
        description="Downscales cleanly to 720p for phones, tablets, and travel libraries (H.265 RF 22).",
        extra_args=("-f", "av_mkv", "-e", "x265", "--encoder-preset", "medium", "-q", "22", "--maxWidth", "1280", "--maxHeight", "720"),
    ),
)

CUSTOM_JSON_PRESET_KEY = "custom_json"
CUSTOM_JSON_PRESET_LABEL = "Custom HandBrake Preset (.json file)..."

COMPRESSION_AUDIO_MODES: tuple[tuple[str, str], ...] = (
    ("copy_all", "Keep Original Audio (Copy All Tracks — Lossless)"),
    ("flac_all", "Compress Audio to Lossless FLAC (Smaller PCM/Lossless)"),
    ("aac_small", "Shrink Audio to High-Quality AAC 256k (Smallest Size)"),
    ("preset_default", "Use Preset's Built-In Audio Settings"),
)

COMPRESSION_ENCODERS: tuple[tuple[str, str], ...] = (
    ("", "Preset Default (Software CPU)"),
    ("vce_h265", "AMD GPU (Windows) — H.265 (VCE, Very Fast)"),
    ("vce_h265_10bit", "AMD GPU (Windows) — H.265 10-bit (VCE)"),
    ("vaapi_h265", "AMD / Intel GPU (Linux) — H.265 (VAAPI, Very Fast)"),
    ("vaapi_h265_10bit", "AMD / Intel GPU (Linux) — H.265 10-bit (VAAPI)"),
    ("nvenc_h265", "NVIDIA GPU — H.265 (NVENC, Very Fast)"),
    ("qsv_h265", "Intel GPU — H.265 (QuickSync, Very Fast)"),
    ("x265", "Software CPU — H.265 (Smallest Size)"),
    ("x265_10bit", "Software CPU — H.265 10-bit (Archival)"),
    ("x264", "Software CPU — H.264 (Max Compatibility)"),
)


def resolve_encoder_for_platform(encoder: str, platform_name: Optional[str] = None) -> str:
    """Normalize hardware encoder names across Windows (VCE) and Linux (VAAPI)."""
    enc = (encoder or "").strip()
    plat = (platform_name or sys.platform).lower()
    if plat.startswith("linux"):
        if enc == "vce_h265":
            return "vaapi_h265"
        if enc == "vce_h265_10bit":
            return "vaapi_h265_10bit"
    elif plat == "win32":
        if enc == "vaapi_h265":
            return "vce_h265"
        if enc == "vaapi_h265_10bit":
            return "vce_h265_10bit"
    return enc


def detect_available_hw_encoders(handbrake_exe: str = "") -> list[str]:
    """Probe HandBrakeCLI --help (and /dev/dri on Linux) for available GPU hardware encoders."""
    exe = (handbrake_exe or "").strip()
    if not exe or not Path(exe).is_file():
        return []
    try:
        proc = subprocess.run(
            [exe, "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
            creationflags=_windows_creation_flags(),
        )
        help_txt = (proc.stdout or "") + "\n" + (proc.stderr or "")
    except Exception:
        return []

    candidates = ("vaapi_h265", "vaapi_h265_10bit", "vce_h265", "vce_h265_10bit", "nvenc_h265", "qsv_h265")
    found: list[str] = []
    has_dri = (sys.platform != "linux") or Path("/dev/dri").exists()
    for enc in candidates:
        if re.search(rf"(?<![\w-]){re.escape(enc)}(?![\w-])", help_txt):
            if enc.startswith("vaapi_") and not has_dri:
                continue
            found.append(enc)
    return found


def detect_handbrake_gui_presets_json() -> Optional[Path]:
    """Return HandBrake GUI's saved custom presets.json path if present (%APPDATA%\\HandBrake\\presets.json)."""
    candidates: list[Path] = []
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        candidates.append(Path(appdata) / "HandBrake" / "presets.json")
    candidates.append(Path.home() / "AppData" / "Roaming" / "HandBrake" / "presets.json")
    candidates.append(Path.home() / "Library" / "Application Support" / "HandBrake" / "presets.json")
    candidates.append(Path.home() / ".config" / "ghb" / "presets.json")
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def get_compression_preset(key: str) -> CompressionPreset:
    """Return the matching built-in CompressionPreset or fallback to balanced_1080p_hevc."""
    cleaned = (key or "").strip()
    for preset in BUILTIN_COMPRESSION_PRESETS:
        if preset.key == cleaned:
            return preset
    return BUILTIN_COMPRESSION_PRESETS[0]


def parse_handbrake_preset_json(json_path: str | Path) -> list[str]:
    """Extract ordered, unique preset names from a HandBrake exported .json file."""
    path = Path(json_path)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    names: list[str] = []
    seen: set[str] = set()

    def _walk(node: object) -> None:
        if isinstance(node, list):
            for entry in node:
                _walk(entry)
            return
        if not isinstance(node, dict):
            return
        children = node.get("ChildrenArray")
        if isinstance(children, list) and children:
            for child in children:
                _walk(child)
        preset_name = str(node.get("PresetName") or "").strip()
        if preset_name and not node.get("Folder", False) and preset_name not in seen:
            seen.add(preset_name)
            names.append(preset_name)

    if isinstance(raw, dict):
        if isinstance(raw.get("PresetList"), list):
            _walk(raw["PresetList"])
        else:
            _walk(raw)
    elif isinstance(raw, list):
        _walk(raw)
    return names


def _map_vce_encoder_preset(preset_name: str) -> str:
    """Translate software preset names to valid AMD VCE presets (speed, balanced, quality)."""
    cleaned = (preset_name or "").strip().lower()
    if cleaned in {"ultrafast", "superfast", "veryfast", "faster", "fast", "speed"}:
        return "speed"
    if cleaned in {"slow", "slower", "veryslow", "placebo", "quality"}:
        return "quality"
    return "balanced"


def _apply_encoder_and_rf(
    base_args: tuple[str, ...],
    encoder_override: str = "",
    quality_rf: Optional[int] = None,
    preserve_grain: bool = False,
) -> list[str]:
    args = list(base_args)
    enc = resolve_encoder_for_platform(encoder_override)
    is_hw = enc.startswith(("vce_", "nvenc_", "qsv_", "vaapi_"))
    if enc:
        if "-e" in args:
            idx = args.index("-e")
            if idx + 1 < len(args):
                args[idx + 1] = enc
        else:
            args.extend(["-e", enc])
        if enc.startswith("vce_"):
            if "--encoder-preset" in args:
                idx = args.index("--encoder-preset")
                if idx + 1 < len(args):
                    args[idx + 1] = _map_vce_encoder_preset(args[idx + 1])
            else:
                args.extend(["--encoder-preset", "balanced"])
        elif is_hw and "--encoder-preset" in args:
            idx = args.index("--encoder-preset")
            del args[idx : idx + 2]
    if quality_rf is not None and 0 <= int(quality_rf) <= 51:
        rf_str = str(int(quality_rf))
        if "-q" in args:
            idx = args.index("-q")
            if idx + 1 < len(args):
                args[idx + 1] = rf_str
        else:
            args.extend(["-q", rf_str])
    if preserve_grain:
        active_enc = ""
        if "-e" in args:
            idx = args.index("-e")
            if idx + 1 < len(args):
                active_enc = args[idx + 1].strip().lower()
        if active_enc in ("x265", "x265_10bit"):
            grain_opts = "no-sao=1:strong-intra-smoothing=0:deblock=-1,-1"
            if "--encopts" in args:
                idx = args.index("--encopts")
                if idx + 1 < len(args):
                    existing = args[idx + 1].strip()
                    args[idx + 1] = f"{existing}:{grain_opts}" if existing else grain_opts
            else:
                args.extend(["--encopts", grain_opts])
        elif active_enc in ("x264", "x264_10bit"):
            if "--encoder-tune" not in args:
                args.extend(["--encoder-tune", "film"])
    return args


def build_handbrake_cmd(
    handbrake_exe: str,
    input_path: str | Path,
    output_path: str | Path,
    preset_key: str = "balanced_1080p_hevc",
    audio_mode: str = "copy_all",
    keep_all_subtitles: bool = True,
    custom_json_path: str = "",
    custom_preset_name: str = "",
    encoder_override: str = "",
    quality_rf: Optional[int] = None,
    preserve_grain: bool = False,
) -> list[str]:
    """Build a complete HandBrakeCLI command honoring preset, GPU encoder, RF, grain retention, audio mode, subtitles, and chapters."""
    cmd: list[str] = [handbrake_exe, "-i", str(input_path), "-o", str(output_path)]

    if preset_key == CUSTOM_JSON_PRESET_KEY and custom_json_path.strip():
        cmd.extend(["--preset-import-file", custom_json_path.strip()])
        if custom_preset_name.strip():
            cmd.extend(["-Z", custom_preset_name.strip()])
    else:
        preset = get_compression_preset(preset_key)
        cmd.extend(
            _apply_encoder_and_rf(
                preset.extra_args,
                encoder_override=encoder_override,
                quality_rf=quality_rf,
                preserve_grain=preserve_grain,
            )
        )
        cmd.append("--markers")

    if audio_mode == "copy_all":
        cmd.extend(["--all-audio", "-E", "copy"])
    elif audio_mode == "flac_all":
        cmd.extend(["--all-audio", "-E", "flac24"])
    elif audio_mode == "aac_small":
        cmd.extend(["--all-audio", "-E", "av_aac", "-B", "256"])

    if keep_all_subtitles:
        cmd.append("--all-subtitles")

    return cmd


_HB_PROGRESS_RE = re.compile(
    r"Encoding:\s*task\s+\d+\s+of\s+\d+,\s*(\d+(?:\.\d+)?)\s*%(?:\s*\(([^)]+)\))?",
    re.IGNORECASE,
)


def parse_handbrake_progress(line: str) -> Optional[tuple[int, str]]:
    """Parse HandBrakeCLI Encoding progress lines into (percent_int, concise_detail)."""
    m = _HB_PROGRESS_RE.search(line or "")
    if not m:
        return None
    pct = max(0, min(100, int(float(m.group(1)))))
    extra = (m.group(2) or "").strip()
    if not extra:
        return pct, f"{pct}%"

    parts: list[str] = [f"{pct}%"]
    fps_m = re.search(r"(\d+(?:\.\d+)?)\s*fps", extra, re.IGNORECASE)
    if fps_m:
        parts.append(f"{float(fps_m.group(1)):.1f} fps")
    eta_m = re.search(r"ETA\s*([0-9hms:]+)", extra, re.IGNORECASE)
    if eta_m:
        parts.append(f"ETA {eta_m.group(1)}")
    return pct, " • ".join(parts)


def resolve_compression_output_path(
    source_mkv: Path,
    output_dir: str = "",
    replace_original: bool = False,
) -> tuple[Path, Path]:
    """Return (final_output_path, safe_temp_path) for an encode job."""
    src = Path(source_mkv)
    if replace_original:
        dest_dir = src.parent
        final_path = src
    elif (output_dir or "").strip():
        dest_dir = Path(output_dir.strip())
        final_path = _resolve_unique_target(dest_dir / src.name)
    else:
        dest_dir = src.parent
        final_path = _resolve_unique_target(dest_dir / f"{src.stem} [Compressed].mkv")

    stamp = int(time.time())
    safe_stem = src.stem[:48] or "video"
    temp_path = dest_dir / f"_animemkv_enc_tmp_{safe_stem}_{stamp}.mkv"
    counter = 2
    while temp_path.exists():
        temp_path = dest_dir / f"_animemkv_enc_tmp_{safe_stem}_{stamp}_{counter}.mkv"
        counter += 1
    return final_path, temp_path


def _fmt_size(num_bytes: int) -> str:
    if num_bytes >= 1024 ** 3:
        return f"{num_bytes / (1024 ** 3):.2f} GB"
    return f"{num_bytes / (1024 ** 2):.1f} MB"


def format_size_savings(before_bytes: int, after_bytes: int) -> str:
    """Return human-readable size comparison and percentage saved."""
    b_str = _fmt_size(max(0, before_bytes))
    a_str = _fmt_size(max(0, after_bytes))
    if before_bytes <= 0:
        return f"{b_str} -> {a_str}"
    saved_pct = ((before_bytes - after_bytes) / before_bytes) * 100.0
    if saved_pct >= 0.05:
        return f"{b_str} -> {a_str} ({saved_pct:.1f}% smaller)"
    if saved_pct <= -0.05:
        return f"{b_str} -> {a_str} ({abs(saved_pct):.1f}% larger)"
    return f"{b_str} -> {a_str} (same size)"


def _handbrake_creation_flags(priority: str = "below_normal", platform_name: Optional[str] = None) -> int:
    """Return Windows creationflags combining CREATE_NO_WINDOW with background CPU priority."""
    plat = (platform_name or sys.platform).lower()
    if plat != "win32":
        return 0
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    prio = (priority or "below_normal").strip().lower()
    if prio in ("low", "idle"):
        flags |= getattr(subprocess, "IDLE_PRIORITY_CLASS", 0x00000040)
    elif prio == "below_normal":
        flags |= getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000)
    return flags


def _apply_posix_priority(pid: int, priority: str = "below_normal") -> None:
    """Best-effort lower nice priority on Linux/macOS without fork-unsafe preexec_fn."""
    if sys.platform == "win32":
        return
    prio = (priority or "below_normal").strip().lower()
    nice_val = 15 if prio in ("low", "idle") else (10 if prio == "below_normal" else 0)
    if nice_val <= 0:
        return
    try:
        os.setpriority(os.PRIO_PROCESS, pid, nice_val)
    except (AttributeError, OSError):
        pass


def run_handbrake_command(
    cmd: list[str],
    log_callback: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[[int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    process_callback: Optional[Callable[[Optional[subprocess.Popen[str]]], None]] = None,
    priority: str = "below_normal",
) -> tuple[int, str]:
    """Execute HandBrakeCLI synchronously with carriage-return progress parsing and clean cancellation."""
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=_handbrake_creation_flags(priority),
    )
    _apply_posix_priority(proc.pid, priority)
    if process_callback:
        process_callback(proc)

    lines: list[str] = []
    cancelled = False
    try:
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                if cancel_event and cancel_event.is_set():
                    cancelled = True
                    terminate_process_tree(proc)
                    break

                for segment in raw_line.replace("\r", "\n").splitlines():
                    seg = segment.strip()
                    if not seg:
                        continue
                    prog = parse_handbrake_progress(seg)
                    if prog is not None:
                        if progress_callback:
                            progress_callback(prog[0], prog[1])
                        continue
                    lines.append(seg)
                    if log_callback:
                        log_callback(seg)
        except (ValueError, OSError):
            if cancel_event and cancel_event.is_set():
                cancelled = True

        if cancel_event and cancel_event.is_set() and not cancelled:
            cancelled = True
            terminate_process_tree(proc)

        return_code = proc.wait()
        if cancelled:
            return -1, "\n".join(lines)
        return return_code, "\n".join(lines)
    finally:
        if process_callback:
            process_callback(None)
