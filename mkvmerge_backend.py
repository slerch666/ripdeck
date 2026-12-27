"""Pure-Python backend for MKV inspection (mkvmerge -J / mkvextract), track triage, chapter splitting, and muxing."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
from typing import Callable, Optional
import xml.etree.ElementTree as ET

from config_manager import PLEX_EXTRA_TYPES, PublisherProfile, find_mkvextract_path, normalize_language_code
from makemkv_backend import terminate_process_tree


LOSSLESS_AUDIO_MARKERS = (
    "PCM",
    "LPCM",
    "FLAC",
    "TRUEHD",
    "DTS-HD",
    "MLP",
    "A_PCM",
    "A_FLAC",
    "A_TRUEHD",
)

COMMENTARY_MARKERS = (
    "commentary",
    "cast",
    "staff",
    "director",
    "actor",
)

CC_MARKERS = (
    "cc",
    "sdh",
    "closed caption",
    "hearing",
)

SIGNS_MARKERS = (
    "sign",
    "song",
    "forced",
)


@dataclass
class TrackInfo:
    """Represents a track inside an MKV container along with user/triage decisions."""

    track_id: int
    track_type: str  # "video", "audio", "subtitles"
    codec: str = ""
    language: str = "und"
    track_name: str = ""
    default_track: bool = False
    forced_track: bool = False
    num_frames: Optional[int] = None
    num_bytes: Optional[int] = None
    keep: bool = True
    role_label: str = ""
    order_priority: int = 50
    source_forced: bool = False
    audio_channels: Optional[int] = None
    audio_sampling_frequency: Optional[int] = None
    pixel_dimensions: str = ""
    codec_id: str = ""

    @property
    def stats_metric(self) -> Optional[int]:
        if self.num_frames is not None:
            return self.num_frames
        if self.num_bytes is not None:
            return self.num_bytes
        return None

    def stats_display(self) -> str:
        frames = f"{self.num_frames:,} f" if self.num_frames is not None else "? f"
        if self.num_bytes is not None:
            if self.num_bytes >= 1024 * 1024:
                bytes_str = f"{self.num_bytes / (1024 * 1024):.1f} MB"
            elif self.num_bytes >= 1024:
                bytes_str = f"{self.num_bytes / 1024:.1f} KB"
            else:
                bytes_str = f"{self.num_bytes} B"
        else:
            bytes_str = "? B"
        return f"{frames} / {bytes_str}"


@dataclass
class ChapterInfo:
    """Represents a chapter entry inside an MKV file."""

    chapter_number: int  # 1-indexed
    start_ns: int
    end_ns: Optional[int] = None
    name: str = ""
    split_before: bool = False

    @property
    def duration_ns(self) -> int:
        if self.end_ns is None or self.end_ns < self.start_ns:
            return 0
        return self.end_ns - self.start_ns


@dataclass
class MkvInspection:
    """Result of inspecting an MKV file with mkvmerge -J (+ mkvextract chapters)."""

    file_path: str
    duration_ns: int = 0
    tracks: list[TrackInfo] = field(default_factory=list)
    chapters: list[ChapterInfo] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    chapters_estimated: bool = False


@dataclass
class JoinTrackPair:
    """Maps one Part 1 track to its matching track IDs in subsequent MKV parts."""

    part1_track: TrackInfo
    part_track_ids: dict[int, Optional[int]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass
class MergedChaptersResult:
    """Merged, trimmed, and sequentially renumbered chapters across joined MKV parts."""

    chapters: list[ChapterInfo] = field(default_factory=list)
    trimmed_notes: list[str] = field(default_factory=list)


@dataclass
class TriageResult:
    """Output of track triage against a PublisherProfile."""

    tracks: list[TrackInfo]
    drift_detected: bool
    drift_reasons: list[str]
    signature: tuple[int, int, tuple[str, ...], tuple[str, ...]]


@dataclass
class ChapterRowPreview:
    """Computed display values for a row in the Chapter-to-Episode table."""

    chapter_number: int
    start_str: str
    duration_str: str
    cumulative_str: str
    episode_label: str
    name: str
    split_before: bool


def format_ns(ns: int, include_ms: bool = False) -> str:
    """Format nanoseconds as H:MM:SS or HH:MM:SS.mmm."""
    if ns < 0:
        ns = 0
    total_ms = ns // 1_000_000
    ms = total_ms % 1000
    total_sec = total_ms // 1000
    hours = total_sec // 3600
    minutes = (total_sec % 3600) // 60
    seconds = total_sec % 60
    if include_ms:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{ms:03d}"
    if hours > 0:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def parse_timestamp_to_ns(ts: str) -> int:
    """Parse HH:MM:SS.nnnnnnnnn / HH:MM:SS.mmm into nanoseconds."""
    text = ts.strip()
    match = re.match(r"^(\d+):(\d{1,2}):(\d{1,2})(?:[.,](\d+))?$", text)
    if not match:
        return 0
    hours = int(match.group(1))
    minutes = int(match.group(2))
    seconds = int(match.group(3))
    frac_str = (match.group(4) or "").ljust(9, "0")[:9]
    frac_ns = int(frac_str) if frac_str else 0
    total_sec = hours * 3600 + minutes * 60 + seconds
    return total_sec * 1_000_000_000 + frac_ns


def _extract_stat_value(props: dict, base_key: str) -> Optional[int]:
    """Read standard or language-suffixed MKV stats tags (e.g., tag_number_of_frames-eng)."""
    if base_key in props and props[base_key] is not None:
        try:
            return int(props[base_key])
        except (TypeError, ValueError):
            pass

    prefix = f"{base_key}-"
    best: Optional[int] = None
    for key, val in props.items():
        if key.startswith(prefix) and val is not None:
            try:
                num = int(val)
                if best is None or num > best:
                    best = num
            except (TypeError, ValueError):
                continue
    return best


def _norm_lang(lang: str) -> str:
    return normalize_language_code(lang)


def _opt_int(val: object) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def parse_mkvmerge_json(raw_json: str, file_path: str = "") -> MkvInspection:
    """Parse mkvmerge -J JSON output into an MkvInspection (tracks + duration + chapter count placeholder)."""
    data = json.loads(raw_json)
    container = data.get("container", {}) or {}
    container_props = container.get("properties", {}) or {}
    duration_ns = int(container_props.get("duration", 0) or 0)

    tracks: list[TrackInfo] = []
    for t in data.get("tracks", []) or []:
        props = t.get("properties", {}) or {}
        track_type = str(t.get("type", "")).lower()
        tracks.append(
            TrackInfo(
                track_id=int(t["id"]),
                track_type=track_type,
                codec=str(t.get("codec", "") or props.get("codec_id", "")),
                language=_norm_lang(str(props.get("language", "und"))),
                track_name=str(props.get("track_name", "") or ""),
                default_track=bool(props.get("default_track", False)),
                forced_track=bool(props.get("forced_track", False)),
                num_frames=_extract_stat_value(props, "tag_number_of_frames"),
                num_bytes=_extract_stat_value(props, "tag_number_of_bytes"),
                keep=True,
                source_forced=bool(props.get("forced_track", False)),
                audio_channels=_opt_int(props.get("audio_channels")),
                audio_sampling_frequency=_opt_int(props.get("audio_sampling_frequency")),
                pixel_dimensions=str(props.get("pixel_dimensions", "") or ""),
                codec_id=str(props.get("codec_id", "") or ""),
            )
        )

    chapters: list[ChapterInfo] = []
    chapters_estimated = False
    raw_chapters = data.get("chapters", []) or []
    if raw_chapters and isinstance(raw_chapters[0], dict) and "num_entries" in raw_chapters[0]:
        num_entries = int(raw_chapters[0].get("num_entries", 0) or 0)
        if num_entries > 0 and duration_ns > 0:
            # Placeholder timestamps when mkvextract wasn't available; replaced when mkvextract succeeds.
            chapters_estimated = True
            step = duration_ns // num_entries
            for i in range(num_entries):
                start = i * step
                end = (i + 1) * step if i < num_entries - 1 else duration_ns
                chapters.append(
                    ChapterInfo(
                        chapter_number=i + 1,
                        start_ns=start,
                        end_ns=end,
                        name=f"Chapter {i + 1:02d}",
                    )
                )

    return MkvInspection(
        file_path=file_path,
        duration_ns=duration_ns,
        tracks=tracks,
        chapters=chapters,
        chapters_estimated=chapters_estimated,
    )


def _finalize_chapter_ends(chapters: list[ChapterInfo], duration_ns: int) -> list[ChapterInfo]:
    if not chapters:
        return []
    chapters.sort(key=lambda c: (c.start_ns, c.chapter_number))
    for i, ch in enumerate(chapters):
        ch.chapter_number = i + 1
        if i + 1 < len(chapters):
            ch.end_ns = chapters[i + 1].start_ns
        else:
            ch.end_ns = max(ch.start_ns, duration_ns) if duration_ns > 0 else ch.end_ns
    return chapters


def parse_chapters_simple(ogm_text: str, duration_ns: int = 0) -> list[ChapterInfo]:
    """Parse mkvextract <file> chapters -s (OGM simple chapter format)."""
    entries: dict[str, tuple[Optional[int], str]] = {}
    order: list[str] = []

    for raw_line in ogm_text.splitlines():
        line = raw_line.strip()
        if not line or "=" not in line:
            continue
        key, value = line.split("=", 1)
        m = re.match(r"^CHAPTER(\d+)(NAME)?$", key.strip(), re.IGNORECASE)
        if not m:
            continue
        idx = m.group(1)
        is_name = bool(m.group(2))
        if idx not in entries:
            entries[idx] = (None, "")
            order.append(idx)
        start_ns, name = entries[idx]
        if is_name:
            entries[idx] = (start_ns, value.strip())
        else:
            entries[idx] = (parse_timestamp_to_ns(value), name)

    chapters: list[ChapterInfo] = []
    for num, idx in enumerate(order, start=1):
        start_ns, name = entries[idx]
        if start_ns is None:
            continue
        chapters.append(
            ChapterInfo(
                chapter_number=num,
                start_ns=start_ns,
                name=name or f"Chapter {num:02d}",
            )
        )
    return _finalize_chapter_ends(chapters, duration_ns)


def parse_chapters_xml(xml_text: str, duration_ns: int = 0) -> list[ChapterInfo]:
    """Parse mkvextract <file> chapters (Matroska XML format)."""
    if not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    chapters: list[ChapterInfo] = []
    for idx, atom in enumerate(root.findall(".//ChapterAtom"), start=1):
        start_el = atom.find("ChapterTimeStart")
        if start_el is None or not (start_el.text or "").strip():
            continue
        start_ns = parse_timestamp_to_ns(start_el.text or "")
        end_el = atom.find("ChapterTimeEnd")
        end_ns = parse_timestamp_to_ns(end_el.text or "") if (end_el is not None and end_el.text) else None
        name_el = atom.find(".//ChapterDisplay/ChapterString")
        name = (name_el.text or "").strip() if name_el is not None else ""
        chapters.append(
            ChapterInfo(
                chapter_number=idx,
                start_ns=start_ns,
                end_ns=end_ns,
                name=name or f"Chapter {idx:02d}",
            )
        )
    return _finalize_chapter_ends(chapters, duration_ns)


def _windows_creation_flags() -> int:
    if sys.platform == "win32":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    return 0


def inspect_mkv(mkvmerge_exe: str, mkv_path: str | Path) -> MkvInspection:
    """Inspect an MKV file using mkvmerge -J and sibling mkvextract for chapter timestamps."""
    mkv_str = str(mkv_path)
    proc = subprocess.run(
        [mkvmerge_exe, "-J", mkv_str],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_windows_creation_flags(),
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"mkvmerge -J failed (exit {proc.returncode}): {proc.stderr or proc.stdout}")

    inspection = parse_mkvmerge_json(proc.stdout, file_path=mkv_str)

    # mkvmerge -J only gives num_entries for chapters; fetch exact timestamps via mkvextract.
    mkvextract_exe = find_mkvextract_path(mkvmerge_exe)
    if mkvextract_exe:
        ch_proc = subprocess.run(
            [mkvextract_exe, mkv_str, "chapters", "-s"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_windows_creation_flags(),
        )
        if ch_proc.returncode == 0 and ch_proc.stdout.strip():
            parsed = parse_chapters_simple(ch_proc.stdout, inspection.duration_ns)
            if parsed:
                inspection.chapters = parsed
                inspection.chapters_estimated = False
                return inspection

        xml_proc = subprocess.run(
            [mkvextract_exe, mkv_str, "chapters"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_windows_creation_flags(),
        )
        if xml_proc.returncode == 0 and xml_proc.stdout.strip():
            parsed_xml = parse_chapters_xml(xml_proc.stdout, inspection.duration_ns)
            if parsed_xml:
                inspection.chapters = parsed_xml
                inspection.chapters_estimated = False
                return inspection

        if inspection.chapters:
            inspection.warnings.append(
                "mkvextract returned no chapter timestamps; chapter durations are estimated evenly."
            )
    elif inspection.chapters:
        inspection.warnings.append(
            "mkvextract.exe was not found next to mkvmerge.exe; chapter durations are estimated evenly."
        )

    return inspection


def _is_lossless_audio(track: TrackInfo) -> bool:
    codec_up = track.codec.upper()
    return any(marker in codec_up for marker in LOSSLESS_AUDIO_MARKERS)


def _pick_by_quality(candidates: list[TrackInfo], quality: str) -> Optional[TrackInfo]:
    if not candidates:
        return None
    if quality == "lossy":
        lossy = [t for t in candidates if not _is_lossless_audio(t)]
        return lossy[0] if lossy else candidates[0]
    lossless = [t for t in candidates if _is_lossless_audio(t)]
    return lossless[0] if lossless else candidates[0]


def is_pcm_audio(track: TrackInfo) -> bool:
    """Return True if track is an uncompressed PCM/LPCM audio track."""
    if track.track_type != "audio":
        return False
    codec_up = track.codec.upper()
    return "PCM" in codec_up


def has_kept_pcm_audio(tracks: list[TrackInfo]) -> bool:
    """Return True if any kept track is a PCM/LPCM audio track."""
    return any(t.keep and is_pcm_audio(t) for t in tracks)


def get_audio_ordinal(all_tracks: list[TrackInfo], target_track_id: int) -> int:
    """Return 0-based audio stream index (for ffmpeg -map 0:a:<ord>) in container track_id order."""
    audio_ids = sorted(t.track_id for t in all_tracks if t.track_type == "audio")
    try:
        return audio_ids.index(target_track_id)
    except ValueError as exc:
        raise ValueError(f"Audio track_id {target_track_id} not found in container tracks {audio_ids}") from exc


_CC_NAME_RE = re.compile(r"\b(sdh|cc|hoh)\b|closed\s*caption|hearing\s*impaired", re.IGNORECASE)
_FORCED_SUB_NAME_RE = re.compile(r"(?<!non[- ])\bforced\b", re.IGNORECASE)


def _is_source_forced_subtitle(track: TrackInfo) -> bool:
    """Return True if an MKV subtitle track originated as a forced-only/forced-flagged track."""
    return bool(track.source_forced or _FORCED_SUB_NAME_RE.search(track.track_name or ""))


def _has_commentary_hint(track: TrackInfo) -> bool:
    name_low = track.track_name.lower()
    return any(marker in name_low for marker in COMMENTARY_MARKERS)


def _is_cc_or_sdh_track(track: TrackInfo) -> bool:
    """Return True if track name explicitly indicates Closed Captions or SDH/HOH."""
    return bool(_CC_NAME_RE.search(track.track_name or ""))


def _is_english_lang(lang: str) -> bool:
    return lang in ("eng", "en")


def _compute_signature(tracks: list[TrackInfo]) -> tuple[int, int, tuple[str, ...], tuple[str, ...]]:
    audio = [t for t in tracks if t.track_type == "audio"]
    subs = [t for t in tracks if t.track_type == "subtitles"]
    return (
        len(audio),
        len(subs),
        tuple(t.language for t in audio),
        tuple(t.language for t in subs),
    )


def triage_tracks(
    tracks: list[TrackInfo],
    profile: PublisherProfile,
    keep_signs_and_songs: bool,
    baseline_signature: Optional[tuple[int, int, tuple[str, ...], tuple[str, ...]]] = None,
    is_extra: bool = False,
) -> TriageResult:
    """Apply publisher-aware audio/subtitle selection, flags, ordering, and drift detection."""
    # Deep copy TrackInfo objects so caller originals aren't mutated unexpectedly
    cloned = [
        TrackInfo(
            track_id=t.track_id,
            track_type=t.track_type,
            codec=t.codec,
            language=t.language,
            track_name=t.track_name,
            default_track=False,
            forced_track=False,
            num_frames=t.num_frames,
            num_bytes=t.num_bytes,
            keep=False,
            role_label="",
            order_priority=50,
            source_forced=bool(t.source_forced or t.forced_track),
            audio_channels=t.audio_channels,
            audio_sampling_frequency=t.audio_sampling_frequency,
            pixel_dimensions=t.pixel_dimensions,
            codec_id=t.codec_id,
        )
        for t in tracks
    ]

    drift_reasons: list[str] = []
    signature = _compute_signature(cloned)

    video_tracks = [t for t in cloned if t.track_type == "video"]
    audio_tracks = [t for t in cloned if t.track_type == "audio"]
    sub_tracks = [t for t in cloned if t.track_type == "subtitles"]

    # 1. Video
    for idx, vt in enumerate(video_tracks):
        vt.keep = idx == 0
        vt.default_track = idx == 0
        vt.role_label = "Main Video" if idx == 0 else "Secondary Video"
        vt.order_priority = idx

    # 2. Audio
    p_lang = (profile.audio_primary_lang or "jpn").lower()
    s_lang = (profile.audio_secondary_lang or "").lower()
    audio_pool = [
        t for t in audio_tracks
        if not (profile.exclude_commentary and _has_commentary_hint(t))
    ]
    if not audio_pool and audio_tracks:
        audio_pool = list(audio_tracks)

    if profile.audio_mode == "primary_only" and any(_has_commentary_hint(t) for t in audio_tracks):
        drift_reasons.append("Commentary/cast/staff audio track hint detected — verify audio selection.")

    if profile.audio_mode == "all_non_commentary":
        if profile.audio_default_lang == "":
            default_audio = None
        else:
            target_def = normalize_language_code(profile.audio_default_lang) if profile.audio_default_lang else p_lang
            p_cands = [t for t in audio_pool if t.language == target_def]
            default_audio = _pick_by_quality(p_cands, profile.audio_quality) or (audio_pool[0] if audio_pool else None)
        if not audio_pool:
            drift_reasons.append("No audio track found.")
        for idx, at in enumerate(audio_tracks):
            if at in audio_pool:
                is_def = default_audio is not None and at.track_id == default_audio.track_id
                at.keep = True
                at.default_track = is_def
                at.role_label = f"Default Audio ({at.language.upper()})" if is_def else f"Audio ({at.language.upper()})"
                at.order_priority = 0 if is_def else (1 + idx)
            else:
                at.keep = False
                at.default_track = False
                at.role_label = "Commentary (Dropped)"
                at.order_priority = 50 + idx

    elif profile.audio_mode == "custom_langs":
        allowed = tuple(
            dict.fromkeys(normalize_language_code(c) for c in profile.audio_keep_languages if c and c != "*")
        )
        chosen_by_id: dict[int, tuple[int, TrackInfo]] = {}
        chosen_ordered: list[TrackInfo] = []
        if not allowed:
            drift_reasons.append("No audio languages selected — verify audio selection.")
        for order_idx, lang in enumerate(allowed):
            cands = [t for t in audio_pool if _norm_lang(t.language) == lang]
            if not cands:
                if not is_extra:
                    drift_reasons.append(f"Requested {lang.upper()} audio track not found on disc.")
                continue
            preferred = [
                t for t in cands
                if (_is_lossless_audio(t) if profile.audio_quality == "lossless" else not _is_lossless_audio(t))
            ]
            if len(preferred) > 1:
                drift_reasons.append(
                    f"Found {len(preferred)} {lang.upper()} {profile.audio_quality} audio tracks — verify which is main vs commentary."
                )
            picked = _pick_by_quality(cands, profile.audio_quality)
            if picked is not None and picked.track_id not in chosen_by_id:
                chosen_by_id[picked.track_id] = (order_idx, picked)
                chosen_ordered.append(picked)

        if profile.audio_default_lang == "":
            default_audio = None
        elif profile.audio_default_lang:
            target_def = normalize_language_code(profile.audio_default_lang)
            default_audio = next((t for t in chosen_ordered if _norm_lang(t.language) == target_def), None)
            if default_audio is None and chosen_ordered:
                default_audio = chosen_ordered[0]
        else:
            default_audio = chosen_ordered[0] if chosen_ordered else None

        for idx, at in enumerate(audio_tracks):
            if at.track_id in chosen_by_id:
                order_idx, _ = chosen_by_id[at.track_id]
                is_def = default_audio is not None and at.track_id == default_audio.track_id
                qual_tag = " Lossless" if _is_lossless_audio(at) else ""
                at.keep = True
                at.default_track = is_def
                at.role_label = (
                    f"Main Audio ({at.language.upper()}{qual_tag})"
                    if is_def
                    else f"Audio ({at.language.upper()}{qual_tag})"
                )
                at.order_priority = 0 if is_def else (1 + order_idx)
            else:
                at.keep = False
                at.default_track = False
                at.role_label = "Commentary (Dropped)" if _has_commentary_hint(at) else f"Audio ({at.language.upper()})"
                at.order_priority = 50 + idx

    elif profile.audio_mode == "dual":
        p_cands = [t for t in audio_pool if t.language == p_lang]
        s_all = [t for t in audio_pool if s_lang and t.language == s_lang]
        chosen_primary = _pick_by_quality(p_cands, profile.audio_quality)
        chosen_secondary: Optional[TrackInfo] = None

        if chosen_primary is not None:
            s_cands = [t for t in s_all if t.track_id != chosen_primary.track_id]
            chosen_secondary = _pick_by_quality(s_cands, profile.audio_quality)
        elif s_all:
            # Primary language absent, but configured secondary language (e.g. JPN on a JP-only BD) is present:
            # cleanly promote the best secondary-language track to primary without false drift or duplicate pick.
            chosen_primary = _pick_by_quality(s_all, profile.audio_quality)
        elif audio_pool:
            chosen_primary = _pick_by_quality(audio_pool, profile.audio_quality)
            expected_langs = f"{p_lang.upper()}/{s_lang.upper()}" if s_lang else p_lang.upper()
            drift_reasons.append(f"No {expected_langs} audio track found — verify primary audio selection.")

        if chosen_primary is None and chosen_secondary is None:
            drift_reasons.append("No audio track found.")

        for idx, at in enumerate(audio_tracks):
            if chosen_primary is not None and at.track_id == chosen_primary.track_id:
                at.keep = True
                at.default_track = True
                qual_tag = " Lossless" if _is_lossless_audio(at) else ""
                at.role_label = f"Main Audio ({at.language.upper()}{qual_tag})"
                at.order_priority = 0
            elif chosen_secondary is not None and at.track_id == chosen_secondary.track_id:
                at.keep = True
                at.default_track = False
                qual_tag = " Lossless" if _is_lossless_audio(at) else ""
                at.role_label = f"Secondary Audio ({at.language.upper()}{qual_tag})"
                at.order_priority = 1
            else:
                at.keep = False
                at.default_track = False
                at.role_label = "Commentary (Dropped)" if _has_commentary_hint(at) else f"Audio ({at.language.upper()})"
                at.order_priority = 10 + idx

    else:
        # "primary_only"
        p_cands = [t for t in audio_pool if t.language == p_lang]
        preferred_cands = [
            t for t in p_cands
            if (_is_lossless_audio(t) if profile.audio_quality == "lossless" else not _is_lossless_audio(t))
        ]
        chosen_audio: Optional[TrackInfo] = None
        if len(preferred_cands) == 1:
            chosen_audio = preferred_cands[0]
        elif len(preferred_cands) > 1:
            chosen_audio = preferred_cands[0]
            drift_reasons.append(
                f"Found {len(preferred_cands)} {p_lang.upper()} {profile.audio_quality} audio tracks — verify which is main vs commentary."
            )
        elif len(p_cands) == 1:
            chosen_audio = p_cands[0]
            drift_reasons.append(
                f"No {profile.audio_quality} {p_lang.upper()} audio detected (found {chosen_audio.codec}); selected available {p_lang.upper()} track."
            )
        elif len(p_cands) > 1:
            chosen_audio = p_cands[0]
            drift_reasons.append(f"Multiple {p_lang.upper()} audio tracks found — verify main audio track.")
        else:
            if audio_pool:
                chosen_audio = audio_pool[0]
            drift_reasons.append(f"No {p_lang.upper()} audio track found — manual audio selection required.")

        for idx, at in enumerate(audio_tracks):
            if chosen_audio is not None and at.track_id == chosen_audio.track_id:
                at.keep = True
                at.default_track = True
                qual_tag = " Lossless" if _is_lossless_audio(at) else ""
                at.role_label = f"Main Audio ({at.language.upper()}{qual_tag})"
                at.order_priority = 0
            else:
                at.keep = False
                at.default_track = False
                at.role_label = "Commentary (Dropped)" if _has_commentary_hint(at) else f"Audio ({at.language.upper()})"
                at.order_priority = 10 + idx

    # 3. Subtitles
    sub_p = (profile.subtitle_primary_lang or "eng").lower()
    sub_s = (profile.subtitle_secondary_lang or "").lower()

    if profile.subtitle_mode == "custom_langs":
        keep_all_langs = profile.subtitle_keep_languages == ("*",)
        allowed_subs = () if keep_all_langs else tuple(
            dict.fromkeys(normalize_language_code(c) for c in profile.subtitle_keep_languages if c and c != "*")
        )
        sub_default = "" if not profile.subtitle_default_lang else normalize_language_code(profile.subtitle_default_lang)
        keep_forced = bool(profile.include_forced_subs)
        keep_cc = bool(profile.include_closed_captions)
        lang_rank_map = {code: i for i, code in enumerate(allowed_subs)}

        kept_subs: list[tuple[int, TrackInfo]] = []
        kept_by_lang: dict[str, int] = {}
        for src_idx, st in enumerate(sub_tracks):
            st_lang = _norm_lang(st.language)
            st.keep = False
            st.default_track = False
            st.forced_track = False
            if not keep_all_langs and st_lang not in lang_rank_map:
                st.role_label = f"Sub ({st.language.upper()})"
                st.order_priority = 90 + src_idx
                continue
            if _is_source_forced_subtitle(st):
                if keep_forced:
                    st.keep = True
                    st.forced_track = True
                    st.role_label = f"{st.language.upper()} Forced"
                    st.order_priority = 20 + src_idx
                    kept_subs.append((src_idx, st))
                    kept_by_lang[st_lang] = kept_by_lang.get(st_lang, 0) + 1
                else:
                    st.role_label = f"Forced Sub (Excluded — {st.language.upper()})"
                    st.order_priority = 95 + src_idx
                continue
            if _is_cc_or_sdh_track(st):
                if keep_cc:
                    st.keep = True
                    st.role_label = f"{st.language.upper()} CC / SDH"
                    st.order_priority = 25 + src_idx
                    kept_subs.append((src_idx, st))
                    kept_by_lang[st_lang] = kept_by_lang.get(st_lang, 0) + 1
                else:
                    st.role_label = f"{st.language.upper()} CC (Dropped)"
                    st.order_priority = 94 + src_idx
                continue
            st.keep = True
            st.role_label = f"{st.language.upper()} Subtitles"
            st.order_priority = 15 + src_idx
            kept_subs.append((src_idx, st))
            kept_by_lang[st_lang] = kept_by_lang.get(st_lang, 0) + 1

        default_sub_track: Optional[TrackInfo] = None
        if sub_default:
            default_sub_track = next(
                (st for _, st in kept_subs if _norm_lang(st.language) == sub_default and not st.forced_track and not _is_cc_or_sdh_track(st)),
                None,
            )
            if default_sub_track is None:
                default_sub_track = next((st for _, st in kept_subs if _norm_lang(st.language) == sub_default), None)
            if default_sub_track is not None:
                default_sub_track.default_track = True
                default_sub_track.role_label = f"{default_sub_track.role_label} (Default)"

        ordered_kept = sorted(
            kept_subs,
            key=lambda pair: (
                0 if (default_sub_track is not None and pair[1].track_id == default_sub_track.track_id) else 1,
                0 if keep_all_langs else lang_rank_map.get(_norm_lang(pair[1].language), 99),
                pair[0],
            ),
        )
        for rank_idx, (_, st) in enumerate(ordered_kept):
            st.order_priority = 10 + rank_idx

        if not is_extra:
            if keep_all_langs:
                if sub_tracks and not kept_subs:
                    drift_reasons.append("No matching subtitle tracks kept.")
            elif allowed_subs:
                for lang in allowed_subs:
                    if kept_by_lang.get(lang, 0) == 0:
                        drift_reasons.append(f"Requested {lang.upper()} subtitle track not found on disc.")

    elif profile.subtitle_mode == "movie_standard":
        prim_subs = [t for t in sub_tracks if t.language == sub_p]
        sec_subs = [t for t in sub_tracks if profile.keep_secondary_subs_non_forced and sub_s and t.language == sub_s and t.language != sub_p]

        for st in sub_tracks:
            st.keep = False
            st.default_track = False
            st.forced_track = False
            st.role_label = f"Sub ({st.language.upper()})"
            st.order_priority = 90

        named_cc = [t for t in prim_subs if _is_cc_or_sdh_track(t)]
        non_cc = [t for t in prim_subs if t not in named_cc]
        work_prim = non_cc if non_cc else prim_subs

        if len(work_prim) == 1:
            work_prim[0].keep = True
            work_prim[0].role_label = f"{sub_p.upper()} Full"
            work_prim[0].order_priority = 15
            if not work_prim[0].track_name:
                work_prim[0].track_name = sub_p.upper()
        elif len(work_prim) >= 2:
            if all(s.stats_metric is not None for s in work_prim):
                by_size = sorted(work_prim, key=lambda s: s.stats_metric or 0)
                forced_t = by_size[0]
                full_t = by_size[-1]
                forced_t.keep = True
                forced_t.forced_track = True
                forced_t.role_label = f"{sub_p.upper()} Forced"
                forced_t.order_priority = 10
                if not forced_t.track_name:
                    forced_t.track_name = f"{sub_p.upper()} (Forced)"

                full_t.keep = True
                full_t.forced_track = False
                full_t.role_label = f"{sub_p.upper()} Full"
                full_t.order_priority = 15
                if not full_t.track_name:
                    full_t.track_name = sub_p.upper()
            else:
                drift_reasons.append(f"Movie {sub_p.upper()} subtitles missing stats tags — verify Forced vs Full.")
                work_prim[0].keep = True
                work_prim[0].role_label = f"{sub_p.upper()} Sub (Review)"
                work_prim[0].order_priority = 10

        if non_cc:
            for c_idx, ct in enumerate(named_cc):
                ct.keep = bool(profile.include_closed_captions)
                ct.default_track = False
                ct.forced_track = False
                ct.role_label = "Closed Captions (CC)" if profile.include_closed_captions else "Closed Captions (Dropped)"
                ct.order_priority = (22 + c_idx) if profile.include_closed_captions else 95

        for j_idx, jt in enumerate(sec_subs):
            jt.keep = True
            jt.default_track = False
            jt.forced_track = False
            jt.role_label = f"{sub_s.upper()} Subtitles"
            jt.order_priority = 30 + j_idx
            if not jt.track_name:
                jt.track_name = sub_s.upper()

    elif profile.subtitle_mode == "cc_only":
        prim_subs = [t for t in sub_tracks if t.language == sub_p]
        sec_subs = [t for t in sub_tracks if profile.keep_secondary_subs_non_forced and sub_s and t.language == sub_s and t.language != sub_p]
        for st in sub_tracks:
            st.keep = False
            st.default_track = False
            st.forced_track = False
            st.role_label = f"Sub ({st.language.upper()})"
            st.order_priority = 90

        cc_cands = [t for t in prim_subs if _is_cc_or_sdh_track(t)]
        if cc_cands:
            for idx, ct in enumerate(cc_cands):
                ct.keep = True
                ct.default_track = idx == 0
                ct.forced_track = False
                ct.role_label = "Closed Captions (CC)"
                ct.order_priority = 10 + idx
        elif prim_subs:
            largest = max(prim_subs, key=lambda s: s.stats_metric or 0)
            largest.keep = True
            largest.default_track = True
            largest.forced_track = False
            largest.role_label = "Sub (CC Unlabeled — Verify)"
            largest.order_priority = 10
            drift_reasons.append(
                f"No explicitly labeled CC/SDH track found for {sub_p.upper()} — kept largest subtitle; verify in Review Queue."
            )
        elif not is_extra:
            drift_reasons.append(f"No {sub_p.upper()} subtitle tracks found.")

        for j_idx, jt in enumerate(sec_subs):
            jt.keep = True
            jt.default_track = False
            jt.forced_track = False
            jt.role_label = f"{sub_s.upper()} Subtitles"
            jt.order_priority = 30 + j_idx
            if not jt.track_name:
                jt.track_name = sub_s.upper()

    elif profile.subtitle_mode == "keep_all":
        non_forced = [t for t in sub_tracks if not _is_source_forced_subtitle(t)]
        for st in sub_tracks:
            st.keep = False
            st.default_track = False
            st.forced_track = False
            if _is_source_forced_subtitle(st):
                st.role_label = f"Forced Sub (Excluded — {st.language.upper()})"
                st.order_priority = 95

        def _lang_rank(tr: TrackInfo) -> int:
            if sub_p and tr.language == sub_p:
                return 0
            if sub_s and tr.language == sub_s:
                return 1
            return 2

        sub_def = "" if profile.subtitle_default_lang == "" else (
            normalize_language_code(profile.subtitle_default_lang) if profile.subtitle_default_lang else sub_p
        )
        ordered_non_forced = sorted(
            enumerate(non_forced),
            key=lambda pair: (_lang_rank(pair[1]), pair[0]),
        )
        default_assigned = False
        for out_idx, (_, st) in enumerate(ordered_non_forced):
            st.keep = True
            st.forced_track = False
            is_def = (not default_assigned) and bool(sub_def) and st.language == sub_def
            if is_def:
                default_assigned = True
            st.default_track = is_def
            st.role_label = f"{st.language.upper()} Sub (Default)" if is_def else f"{st.language.upper()} Sub"
            st.order_priority = 10 + out_idx
        if not non_forced and not is_extra:
            drift_reasons.append("No non-forced subtitle tracks found.")

    elif profile.subtitle_mode == "keep_all_matching":
        prim_subs = [t for t in sub_tracks if t.language == sub_p and not _is_source_forced_subtitle(t)]
        sec_subs = [
            t for t in sub_tracks
            if profile.keep_secondary_subs_non_forced
            and sub_s
            and t.language == sub_s
            and t.language != sub_p
            and not _is_source_forced_subtitle(t)
        ]
        for st in sub_tracks:
            st.keep = False
            st.default_track = False
            st.forced_track = False
            if _is_source_forced_subtitle(st):
                st.role_label = f"Forced Sub (Excluded — {st.language.upper()})"
                st.order_priority = 95
            else:
                st.role_label = f"Non-{sub_p.upper()} ({st.language.upper()})"
                st.order_priority = 90
        for idx, pt in enumerate(prim_subs):
            pt.keep = True
            pt.default_track = idx == 0
            pt.forced_track = False
            pt.role_label = f"{sub_p.upper()} Sub #{idx + 1}"
            pt.order_priority = 10 + idx
        for idx, st in enumerate(sec_subs):
            st.keep = True
            st.default_track = False
            st.forced_track = False
            st.role_label = f"{sub_s.upper()} Sub #{idx + 1}"
            st.order_priority = 30 + idx
        if not prim_subs and not sec_subs and not is_extra:
            drift_reasons.append(f"No {sub_p.upper()} non-forced subtitle tracks found.")

    else:
        # "anime_subbed" | "anime_dubbed" | "sentai_three_stream"
        prim_subs = [t for t in sub_tracks if t.language == sub_p]
        if not prim_subs:
            und_subs = [t for t in sub_tracks if t.language == "und"]
            if und_subs:
                prim_subs = und_subs
                drift_reasons.append(f"Subtitle language marked 'und' (no '{sub_p}') — verify subtitle tracks.")

        sec_subs = [
            t for t in sub_tracks
            if profile.keep_secondary_subs_non_forced and sub_s and t.language == sub_s and t not in prim_subs
        ]
        for st in sub_tracks:
            if st in sec_subs:
                st.keep = True
                st.default_track = False
                st.forced_track = False
                st.role_label = f"{sub_s.upper()} Subtitles"
                st.order_priority = 80
            elif st not in prim_subs:
                st.keep = False
                st.role_label = f"Non-{sub_p.upper()} ({st.language.upper()})"
                st.order_priority = 90

        is_dubbed = profile.subtitle_mode == "anime_dubbed"
        named_cc_tracks: list[TrackInfo] = []
        work_prim = prim_subs
        if not (len(prim_subs) == 3 and profile.subtitle_mode == "sentai_three_stream"):
            named_cc = [t for t in prim_subs if _is_cc_or_sdh_track(t)]
            non_cc = [t for t in prim_subs if t not in named_cc]
            if named_cc and non_cc:
                named_cc_tracks = named_cc
                work_prim = non_cc

        if not prim_subs:
            if not is_extra:
                drift_reasons.append(f"No {sub_p.upper()} subtitle tracks found.")
        elif len(work_prim) == 1 and not (len(prim_subs) == 3 and profile.subtitle_mode == "sentai_three_stream"):
            only = work_prim[0]
            only.keep = True
            only.default_track = True
            only.forced_track = is_dubbed
            only.role_label = "Signs & Songs (Dub)" if is_dubbed else "Full Dialogue"
            only.order_priority = 10
            if not only.track_name:
                only.track_name = "Signs & Songs" if is_dubbed else "Full Dialogue"
        elif len(work_prim) == 2 and not (len(prim_subs) == 3 and profile.subtitle_mode == "sentai_three_stream"):
            metrics = [s.stats_metric for s in work_prim]
            if any(m is None for m in metrics):
                drift_reasons.append(
                    f"Missing MKV frame/byte statistics on 2 {sub_p.upper()} subtitle tracks — cannot safely auto-detect Full vs Signs."
                )
                full_t, signs_t = work_prim[0], work_prim[1]
            else:
                sorted_by_size = sorted(work_prim, key=lambda s: s.stats_metric or 0, reverse=True)
                full_t, signs_t = sorted_by_size[0], sorted_by_size[1]
                full_m = full_t.stats_metric or 0
                signs_m = signs_t.stats_metric or 0
                if full_m > 0 and signs_m / full_m >= 0.95:
                    drift_reasons.append(
                        f"Two {sub_p.upper()} subtitle tracks have nearly identical sizes (possible Full + CC/SDH instead of Signs) — review required."
                    )

            if is_dubbed:
                signs_t.keep = True
                signs_t.default_track = True
                signs_t.forced_track = True
                signs_t.role_label = "Signs & Songs (Dub)"
                signs_t.order_priority = 10
                if not signs_t.track_name:
                    signs_t.track_name = "Signs & Songs"

                full_t.keep = True
                full_t.default_track = False
                full_t.forced_track = False
                full_t.role_label = "Full Dialogue (Alt)"
                full_t.order_priority = 20
                if not full_t.track_name:
                    full_t.track_name = "Full Dialogue"
            else:
                full_t.keep = True
                full_t.default_track = True
                full_t.forced_track = False
                full_t.role_label = "Full Dialogue"
                full_t.order_priority = 10
                if not full_t.track_name:
                    full_t.track_name = "Full Dialogue"

                signs_t.keep = keep_signs_and_songs
                signs_t.default_track = False
                signs_t.forced_track = True
                signs_t.role_label = "Signs & Songs" if keep_signs_and_songs else "Signs & Songs (Skipped)"
                signs_t.order_priority = 20
                if not signs_t.track_name:
                    signs_t.track_name = "Signs & Songs"
        elif len(prim_subs) == 3 and profile.subtitle_mode == "sentai_three_stream":
            metrics = [s.stats_metric for s in prim_subs]
            if any(m is None for m in metrics):
                drift_reasons.append(
                    "Sentai 3-stream subtitles missing MKV frame/byte statistics — cannot verify [Signs, Full, CC] order."
                )
                signs_t, full_t, cc_t = prim_subs[0], prim_subs[1], prim_subs[2]
            else:
                m0, m1, m2 = metrics[0] or 0, metrics[1] or 0, metrics[2] or 0
                if m1 > 0 and m2 > 0 and m0 < 0.65 * min(m1, m2):
                    signs_t, full_t, cc_t = prim_subs[0], prim_subs[1], prim_subs[2]
                else:
                    drift_reasons.append(
                        "Sentai 3-stream subtitle sizes do not match [Signs < Full & CC] pattern — manual verification needed."
                    )
                    sorted_subs = sorted(prim_subs, key=lambda s: s.stats_metric or 0)
                    signs_t, full_t, cc_t = sorted_subs[0], sorted_subs[2], sorted_subs[1]

            full_t.keep = True
            full_t.default_track = True
            full_t.forced_track = False
            full_t.role_label = "Full Dialogue"
            full_t.order_priority = 10
            if not full_t.track_name:
                full_t.track_name = "Full Dialogue"

            signs_t.keep = keep_signs_and_songs
            signs_t.default_track = False
            signs_t.forced_track = True
            signs_t.role_label = "Signs & Songs" if keep_signs_and_songs else "Signs & Songs (Skipped)"
            signs_t.order_priority = 20
            if not signs_t.track_name:
                signs_t.track_name = "Signs & Songs"

            cc_t.keep = bool(profile.include_closed_captions)
            cc_t.default_track = False
            cc_t.forced_track = False
            cc_t.role_label = "Closed Captions (CC)" if profile.include_closed_captions else "CC / SDH (Dropped)"
            cc_t.order_priority = 25 if profile.include_closed_captions else 30
        else:
            drift_reasons.append(
                f"Unexpected number of {sub_p.upper()} subtitle tracks ({len(work_prim)}) for {profile.name} — manual selection needed."
            )
            if all(s.stats_metric is not None for s in work_prim):
                sorted_subs = sorted(work_prim, key=lambda s: s.stats_metric or 0, reverse=True)
                full_t = sorted_subs[0]
                signs_t = sorted_subs[-1]
                others = sorted_subs[1:-1]
            else:
                full_t = work_prim[0]
                signs_t = work_prim[1]
                others = work_prim[2:]

            full_t.keep = True
            full_t.default_track = not is_dubbed
            full_t.forced_track = False
            full_t.role_label = "Full Dialogue"
            full_t.order_priority = 20 if is_dubbed else 10

            signs_t.keep = True if is_dubbed else keep_signs_and_songs
            signs_t.default_track = is_dubbed
            signs_t.forced_track = True
            signs_t.role_label = "Signs & Songs" if signs_t.keep else "Signs & Songs (Skipped)"
            signs_t.order_priority = 10 if is_dubbed else 20

            for idx, ot in enumerate(others):
                ot.keep = False
                ot.role_label = "Extra Sub (Review)"
                ot.order_priority = 40 + idx

        for idx, cc_t in enumerate(named_cc_tracks):
            cc_t.keep = bool(profile.include_closed_captions)
            cc_t.default_track = False
            cc_t.forced_track = False
            cc_t.role_label = "Closed Captions (CC)" if profile.include_closed_captions else "Closed Captions (Dropped)"
            cc_t.order_priority = (25 + idx) if profile.include_closed_captions else 95

    # 4. Batch baseline drift check (skip for Extra-role titles whose track layout naturally differs)
    if not is_extra and baseline_signature is not None and signature != baseline_signature:
        drift_reasons.append(
            "Track layout differs from Episode 1 baseline "
            f"(expected {baseline_signature[0]} audio / {baseline_signature[1]} subs, "
            f"got {signature[0]} audio / {signature[1]} subs)."
        )

    # Order tracks: Video -> Audio -> Subtitles
    ordered = (
        sorted(video_tracks, key=lambda t: (t.order_priority, t.track_id))
        + sorted(audio_tracks, key=lambda t: (t.order_priority, t.track_id))
        + sorted(sub_tracks, key=lambda t: (t.order_priority, t.track_id))
    )

    return TriageResult(
        tracks=ordered,
        drift_detected=bool(drift_reasons),
        drift_reasons=drift_reasons,
        signature=signature,
    )


def build_track_override_template(
    container_tracks: list[TrackInfo],
    approved_tracks: list[TrackInfo],
) -> list[dict]:
    """Capture user's approved track selections, flags, names, and order keyed by (track_type, idx_in_type)."""
    pos_by_id: dict[int, tuple[str, int]] = {}
    type_counts: dict[str, int] = {}
    for tr in sorted(container_tracks, key=lambda t: t.track_id):
        idx = type_counts.get(tr.track_type, 0)
        type_counts[tr.track_type] = idx + 1
        pos_by_id[tr.track_id] = (tr.track_type, idx)

    template: list[dict] = []
    for ap in approved_tracks:
        pos = pos_by_id.get(ap.track_id)
        if pos is None:
            continue
        template.append(
            {
                "pos": pos,
                "keep": ap.keep,
                "default_track": ap.default_track,
                "forced_track": ap.forced_track,
                "track_name": ap.track_name,
                "role_label": ap.role_label,
            }
        )
    return template


def apply_learned_track_override(
    container_tracks: list[TrackInfo],
    template: list[dict],
) -> list[TrackInfo]:
    """Apply a previously approved track template onto a new MKV with matching track signature."""
    by_pos: dict[tuple[str, int], TrackInfo] = {}
    type_counts: dict[str, int] = {}
    for tr in sorted(container_tracks, key=lambda t: t.track_id):
        idx = type_counts.get(tr.track_type, 0)
        type_counts[tr.track_type] = idx + 1
        by_pos[(tr.track_type, idx)] = tr

    ordered: list[TrackInfo] = []
    used_ids: set[int] = set()
    for entry in template:
        pos = tuple(entry["pos"])
        src = by_pos.get(pos)
        if src is None:
            continue
        used_ids.add(src.track_id)
        ordered.append(
            TrackInfo(
                track_id=src.track_id,
                track_type=src.track_type,
                codec=src.codec,
                language=src.language,
                track_name=str(entry.get("track_name", src.track_name)),
                default_track=bool(entry.get("default_track", False)),
                forced_track=bool(entry.get("forced_track", False)),
                num_frames=src.num_frames,
                num_bytes=src.num_bytes,
                keep=bool(entry.get("keep", False)),
                role_label=str(entry.get("role_label", "")),
                order_priority=len(ordered),
                source_forced=src.source_forced,
                audio_channels=src.audio_channels,
                audio_sampling_frequency=src.audio_sampling_frequency,
                pixel_dimensions=src.pixel_dimensions,
                codec_id=src.codec_id,
            )
        )

    for tr in sorted(container_tracks, key=lambda t: t.track_id):
        if tr.track_id not in used_ids:
            ordered.append(
                TrackInfo(
                    track_id=tr.track_id,
                    track_type=tr.track_type,
                    codec=tr.codec,
                    language=tr.language,
                    track_name=tr.track_name,
                    default_track=False,
                    forced_track=False,
                    num_frames=tr.num_frames,
                    num_bytes=tr.num_bytes,
                    keep=False,
                    role_label=tr.role_label,
                    order_priority=len(ordered),
                    source_forced=tr.source_forced,
                    audio_channels=tr.audio_channels,
                    audio_sampling_frequency=tr.audio_sampling_frequency,
                    pixel_dimensions=tr.pixel_dimensions,
                    codec_id=tr.codec_id,
                )
            )
    return ordered


def find_mpls_split_chapters(
    chapters: list[ChapterInfo],
    playitem_durations_ns: list[int],
    tolerance_sec: float = 4.0,
) -> list[int]:
    """Match Blu-ray .mpls PlayItem episode boundaries to chapter start timestamps."""
    result = analyze_playlist_splits(
        chapters,
        playitem_durations_ns=playitem_durations_ns,
        is_multi_title=True,
        tolerance_sec=tolerance_sec,
    )
    return result.splits


@dataclass
class PlaylistSplitResult:
    """Result of playlist-only BD split analysis with explicit ambiguity audit notes."""

    splits: list[int] = field(default_factory=list)
    audit_reasons: list[str] = field(default_factory=list)
    used_mpls: bool = False


def analyze_playlist_splits(
    chapters: list[ChapterInfo],
    playitem_durations_ns: Optional[list[int]] = None,
    is_multi_title: bool = True,
    tolerance_sec: float = 4.0,
) -> PlaylistSplitResult:
    """Split strictly by Blu-ray .mpls PlayItem boundaries; flag ambiguous playlists for Review Queue audit.

    Never estimates episode splits by duration. If the title is multi-episode and the
    playlist is missing, single-PlayItem, or does not cleanly align with MKV chapters,
    returns empty splits with an explanatory audit reason.
    """
    durations = list(playitem_durations_ns or [])
    ep_min_ns = 10 * 60 * 1_000_000_000
    ep_max_ns = 150 * 60 * 1_000_000_000
    ep_items = [d for d in durations if ep_min_ns <= d <= ep_max_ns]

    if not is_multi_title and len(ep_items) < 2:
        return PlaylistSplitResult(splits=[], audit_reasons=[], used_mpls=False)

    if not durations:
        return PlaylistSplitResult(
            splits=[],
            audit_reasons=[
                "Audit: No BD .mpls playlist data available (non-BD source or single-file MKV) — manual chapter split required."
            ],
            used_mpls=False,
        )

    if len(durations) < 2 or len(ep_items) < 2:
        return PlaylistSplitResult(
            splits=[],
            audit_reasons=[
                f"Audit: BD playlist has {len(durations)} PlayItem(s) ({len(ep_items)} episode-length >=10m) — ambiguous boundaries; manual chapter split required."
            ],
            used_mpls=False,
        )

    if len(chapters) < 2:
        return PlaylistSplitResult(
            splits=[],
            audit_reasons=[
                "Audit: MKV has fewer than 2 chapters, so BD .mpls PlayItem boundaries cannot be mapped to chapters."
            ],
            used_mpls=False,
        )

    tolerance_ns = int(tolerance_sec * 1_000_000_000)
    boundaries_ns: list[int] = []
    cum_ns = 0
    for dur in durations[:-1]:
        cum_ns += dur
        if dur >= ep_min_ns:
            boundaries_ns.append(cum_ns)

    if not boundaries_ns:
        return PlaylistSplitResult(
            splits=[],
            audit_reasons=[
                "Audit: BD playlist contains no episode-length PlayItem boundaries before the final item — manual chapter split required."
            ],
            used_mpls=False,
        )

    matched: list[int] = []
    unmatched_count = 0
    for target_ns in boundaries_ns:
        best_ch = min(chapters[1:], key=lambda c: abs(c.start_ns - target_ns))
        if abs(best_ch.start_ns - target_ns) <= tolerance_ns and (not matched or best_ch.chapter_number > matched[-1]):
            matched.append(best_ch.chapter_number)
        else:
            unmatched_count += 1

    if unmatched_count > 0 or len(matched) != len(boundaries_ns):
        return PlaylistSplitResult(
            splits=[],
            audit_reasons=[
                f"Audit: BD .mpls playlist has {len(boundaries_ns) + 1} episode PlayItems, but only "
                f"{len(matched)}/{len(boundaries_ns)} boundaries aligned with MKV chapters within "
                f"{tolerance_sec:.0f}s — manual chapter split required."
            ],
            used_mpls=False,
        )

    return PlaylistSplitResult(splits=matched, audit_reasons=[], used_mpls=True)


def split_sidecar_path_for_mkv(mkv_path: str | Path) -> Path:
    """Return the companion .ripdeck_splits.json sidecar path adjacent to an MKV file."""
    p = Path(mkv_path)
    return p.with_name(f"{p.stem}.ripdeck_splits.json")


def write_split_sidecar(
    mkv_path: str | Path,
    *,
    source_playlist: str = "",
    discovery_method: str = "",
    playitem_durations_ns: Optional[list[int]] = None,
    suggested_split_chapters: Optional[list[int]] = None,
    sibling_playlists: Optional[list[str]] = None,
    chapter_timestamps_ns: Optional[list[int]] = None,
    notes: str = "",
) -> Optional[Path]:
    """Persist discovered BD playlist timings & chapter splits beside an MKV for Mode B / recovery."""
    sidecar = split_sidecar_path_for_mkv(mkv_path)
    payload = {
        "version": 1,
        "mkv_filename": Path(mkv_path).name,
        "source_playlist": source_playlist,
        "discovery_method": discovery_method,
        "playitem_durations_ns": [int(d) for d in (playitem_durations_ns or []) if int(d) > 0],
        "suggested_split_chapters": [int(c) for c in (suggested_split_chapters or []) if int(c) >= 2],
        "sibling_playlists": list(sibling_playlists or []),
        "chapter_timestamps_ns": [int(t) for t in (chapter_timestamps_ns or []) if int(t) >= 0],
        "notes": notes,
    }
    try:
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return sidecar
    except OSError:
        return None


def read_split_sidecar(path: str | Path) -> Optional[dict]:
    """Load split sidecar JSON directly or look up <stem>.ripdeck_splits.json / job_meta.json beside an MKV."""
    p = Path(path)
    if p.suffix.lower() == ".json":
        candidates = [p]
    else:
        candidates = [
            split_sidecar_path_for_mkv(p),
            p.parent / "job_meta.json",
            p.parent.parent / "job_meta.json",
        ]
    for cand in candidates:
        try:
            if not cand.is_file():
                continue
            raw = json.loads(cand.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                continue
            has_durs = isinstance(raw.get("playitem_durations_ns"), list) and len(raw["playitem_durations_ns"]) > 0
            has_splits = isinstance(raw.get("suggested_split_chapters"), list) and len(raw["suggested_split_chapters"]) > 0
            if has_durs or has_splits or cand.name.endswith(".ripdeck_splits.json"):
                raw["_sidecar_path"] = str(cand)
                return raw
        except (OSError, json.JSONDecodeError):
            continue
    return None


def resolve_splits_from_sidecar(
    chapters: list[ChapterInfo],
    sidecar: dict,
) -> tuple[list[int], str]:
    """Resolve validated split chapters from a split sidecar or job_meta dict against loaded MKV chapters."""
    if len(chapters) < 2 or not isinstance(sidecar, dict):
        return [], "MKV has fewer than 2 chapters or sidecar data is invalid."

    src_label = str(sidecar.get("source_playlist") or Path(str(sidecar.get("_sidecar_path") or "sidecar")).name)
    raw_durs = sidecar.get("playitem_durations_ns")
    if isinstance(raw_durs, list) and len(raw_durs) >= 2:
        durs = [int(d) for d in raw_durs if isinstance(d, (int, float)) and int(d) > 0]
        if len(durs) >= 2:
            res = analyze_playlist_splits(chapters, playitem_durations_ns=durs, is_multi_title=True)
            if res.splits:
                return res.splits, f"{src_label} ({len(durs)} PlayItem timings)"

    raw_splits = sidecar.get("suggested_split_chapters")
    if isinstance(raw_splits, list) and raw_splits:
        total = len(chapters)
        valid = sorted({int(c) for c in raw_splits if isinstance(c, (int, float)) and 2 <= int(c) <= total})
        if valid:
            return valid, f"{src_label} (saved chapters)"

    raw_durs_note = f" ({len(raw_durs)} PlayItem(s))" if isinstance(raw_durs, list) else ""
    return [], f"No multi-episode split boundaries matched from {src_label}{raw_durs_note}."


def _dp_best_fit_splits(
    chapters: list[ChapterInfo],
    target_min: float,
    min_sec: float,
    max_sec: float,
) -> Optional[list[int]]:
    n = len(chapters)
    ch_sec = [ch.duration_ns / 1_000_000_000.0 for ch in chapters]
    pref = [0.0] * (n + 1)
    for i in range(n):
        pref[i + 1] = pref[i] + ch_sec[i]

    total_sec = pref[n]
    k = max(2, round(total_sec / (target_min * 60.0)))
    if k > n:
        return None
    ideal = total_sec / k

    inf = float("inf")
    dp = [[inf] * (n + 1) for _ in range(k + 1)]
    parent = [[-1] * (n + 1) for _ in range(k + 1)]
    dp[0][0] = 0.0

    for ep in range(1, k + 1):
        for j in range(ep, n - (k - ep) + 1):
            best_cost = inf
            best_i = -1
            for i in range(ep - 1, j):
                if dp[ep - 1][i] == inf:
                    continue
                seg = pref[j] - pref[i]
                if seg < min_sec or seg > max_sec:
                    continue
                cost = dp[ep - 1][i] + (seg - ideal) ** 2
                # Penalize leaving a short ED/preview chapter (<= 2.5 min) at the start of the next episode
                # when the current episode would end short.
                if ep < k and j < n and ch_sec[j] <= 150.0 and seg < ideal - 60.0:
                    cost += 180.0 ** 2
                if cost < best_cost:
                    best_cost = cost
                    best_i = i
            dp[ep][j] = best_cost
            parent[ep][j] = best_i

    if dp[k][n] == inf:
        return None

    splits: list[int] = []
    cur = n
    for ep in range(k, 1, -1):
        prev = parent[ep][cur]
        if prev <= 0:
            return None
        splits.append(chapters[prev].chapter_number)
        cur = prev
    splits.reverse()
    return splits


def suggest_episode_splits(
    chapters: list[ChapterInfo],
    target_min: float = 24.0,
    min_min: float = 20.0,
    max_min: float = 27.0,
    playitem_durations_ns: Optional[list[int]] = None,
) -> list[int]:
    """Return 1-indexed chapter numbers (>= 2) where a new episode should begin."""
    if len(chapters) < 2:
        return []

    if playitem_durations_ns:
        mpls_splits = find_mpls_split_chapters(chapters, playitem_durations_ns)
        if mpls_splits:
            return mpls_splits

    target_ns = int(target_min * 60 * 1_000_000_000)
    min_ns = int(min_min * 60 * 1_000_000_000)
    max_ns = int(max_min * 60 * 1_000_000_000)
    min_stub_ns = 5 * 60 * 1_000_000_000

    total_ns = sum(ch.duration_ns for ch in chapters)
    # If the entire file is roughly one episode, don't split
    if total_ns <= max_ns + min_stub_ns:
        return []

    # Global best-fit DP (strict window, then relaxed window)
    dp_strict = _dp_best_fit_splits(chapters, target_min, min_min * 60.0, max_min * 60.0)
    if dp_strict:
        return dp_strict

    dp_relaxed = _dp_best_fit_splits(chapters, target_min, 17.0 * 60.0, 30.0 * 60.0)
    if dp_relaxed:
        return dp_relaxed

    # Greedy fallback
    splits: list[int] = []
    cum_ns = 0
    remaining_ns = total_ns

    for idx, ch in enumerate(chapters):
        cum_ns += ch.duration_ns
        remaining_ns -= ch.duration_ns
        if idx == len(chapters) - 1:
            break

        next_ch = chapters[idx + 1]
        if remaining_ns < min_stub_ns:
            continue

        if min_ns <= cum_ns <= max_ns:
            next_cum = cum_ns + next_ch.duration_ns
            if next_cum > max_ns or abs(cum_ns - target_ns) <= abs(next_cum - target_ns):
                splits.append(next_ch.chapter_number)
                cum_ns = 0
        elif cum_ns > max_ns:
            splits.append(next_ch.chapter_number)
            cum_ns = 0

    return splits


def generate_chapter_split_pattern(total_chapters: int, start_chapter: int, step: int) -> list[int]:
    """Generate 1-indexed split chapter numbers starting at start_chapter every step chapters."""
    if total_chapters < 2 or step < 1:
        return []
    first = max(2, int(start_chapter))
    return list(range(first, total_chapters + 1, int(step)))


def parse_split_chapter_list(text: str, total_chapters: int) -> list[int]:
    """Parse comma/space-separated 1-indexed chapter split numbers in 2..total_chapters."""
    if total_chapters < 2 or not text or not text.strip():
        return []
    nums: set[int] = set()
    for token in re.split(r"[,\s;]+", text.strip()):
        if not token:
            continue
        try:
            val = int(token)
        except ValueError:
            continue
        if 2 <= val <= total_chapters:
            nums.add(val)
    return sorted(nums)


_WIN_RESERVED_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
})


def sanitize_filename(name: str) -> str:
    """Strip Windows-illegal characters, control chars, and reserved device names."""
    cleaned = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "", name or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip().rstrip(".")
    if not cleaned:
        return "Untitled"
    stem_upper = cleaned.split(".", 1)[0].strip().upper()
    if stem_upper in _WIN_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def format_episode_filename(
    series_title: str,
    season: int,
    episode: int,
    episode_title: str = "",
) -> str:
    safe_title = sanitize_filename(series_title)
    ep_code = f"S{season:02d}E{episode:02d}"
    if episode_title and episode_title.strip():
        safe_ep = sanitize_filename(episode_title)
        return f"{safe_title} - {ep_code} - {safe_ep}.mkv"
    return f"{safe_title} - {ep_code}.mkv"


def format_movie_folder_and_filename(
    movie_title: str,
    year: str = "",
    imdb_id: str = "",
    media_server: str = "Plex",
) -> tuple[str, str]:
    """Return (folder_name, filename) formatted for Plex ({imdb-tt...}) or Jellyfin ([imdbid-tt...])."""
    safe_title = sanitize_filename(movie_title)
    yr = re.sub(r"[^0-9]", "", (year or "").strip())[:4]
    base = f"{safe_title} ({yr})" if yr else safe_title
    clean_imdb = (imdb_id or "").strip().lower()
    if clean_imdb:
        tag = f"[imdbid-{clean_imdb}]" if media_server == "Jellyfin" else f"{{imdb-{clean_imdb}}}"
        base = f"{base} {tag}"
    return base, f"{base}.mkv"


def resolve_tv_output_dirs(
    anime_tv_root: str,
    series_title: str,
    season: int,
    custom_override: str = "",
) -> tuple[Path, Path]:
    """Return (season_episode_dir, show_extras_root) for Anime TV."""
    override = (custom_override or "").strip()
    if override:
        p = Path(override)
        return p, p
    root = Path(anime_tv_root.strip() or "Z:\\")
    show_root = root / sanitize_filename(series_title)
    season_dir = show_root / f"Season {season:02d}"
    return season_dir, show_root


def resolve_movie_output_dir(
    movie_root: str,
    movie_title: str,
    year: str = "",
    imdb_id: str = "",
    media_server: str = "Plex",
    custom_override: str = "",
) -> Path:
    """Return target movie folder (e.g. Y:\\Title (Year) {imdb-tt...}) or custom override."""
    override = (custom_override or "").strip()
    if override:
        return Path(override)
    root = Path(movie_root.strip() or "Y:\\")
    folder_name, _ = format_movie_folder_and_filename(movie_title, year, imdb_id, media_server)
    return root / folder_name


_AUTO_EXTRA_NAME_RE = re.compile(r"^\s*extra(?:\s+title)?\s+(\d+)\s*$", re.IGNORECASE)
_EXTRA_VIDEO_EXTS: tuple[str, ...] = (".mkv", ".mp4", ".m4v", ".avi", ".ts")
_DISK_EXTRA_NAME_RE = re.compile(
    r"^\s*extra(?:\s+title)?\s+(\d+)(?:\s*(?:\[compressed\]|\(\d+\)|-\s*part\s*\d+|_\d+))*\s*$",
    re.IGNORECASE,
)


def is_auto_extra_name(name: str) -> bool:
    """Return True if an Extra name is blank or an auto-generated placeholder ('Extra N' / 'Extra Title N')."""
    cleaned = (name or "").strip()
    return not cleaned or bool(_AUTO_EXTRA_NAME_RE.match(cleaned))


def detect_existing_extra_numbers(
    extras_root: str | Path,
    extra_type: str,
) -> list[int]:
    """Return sorted existing auto-numbered Extra indices found in '<extras_root>/<Extra Type>/'."""
    folder = extra_type if extra_type in PLEX_EXTRA_TYPES else "Other"
    target_dir = Path(extras_root) / folder
    found: set[int] = set()
    try:
        if target_dir.is_dir():
            with os.scandir(target_dir) as it:
                for p in it:
                    try:
                        if not p.is_file():
                            continue
                    except OSError:
                        continue
                    name = p.name
                    if name.startswith(("._tmp_", "_animemkv_tmp_", "_animemkv_enc_tmp_")):
                        continue
                    dot_idx = name.rfind(".")
                    suffix = name[dot_idx:].lower() if dot_idx > 0 else ""
                    if suffix not in _EXTRA_VIDEO_EXTS:
                        continue
                    stem = name[:dot_idx] if dot_idx > 0 else name
                    m = _DISK_EXTRA_NAME_RE.match(stem)
                    if m:
                        num = int(m.group(1))
                        if num > 0:
                            found.add(num)
    except OSError:
        pass
    return sorted(found)


def detect_next_extra_number(
    extras_root: str | Path,
    extra_type: str,
    queued_max: int = 0,
) -> int:
    """Return the next unused sequential 'Extra N' number for '<extras_root>/<Extra Type>/'."""
    existing = detect_existing_extra_numbers(extras_root, extra_type)
    return max(max(existing, default=0), max(0, int(queued_max or 0))) + 1


def format_extra_relative_path(extra_type: str, extra_name: str) -> Path:
    """Return Plex/Jellyfin-approved relative path '<Extra Type>/<Extra Name>.mkv'."""
    folder = extra_type if extra_type in PLEX_EXTRA_TYPES else "Other"
    safe_name = sanitize_filename(extra_name or "Extra")
    return Path(folder) / f"{safe_name}.mkv"


def compute_chapter_rows(
    chapters: list[ChapterInfo],
    series_title: str,
    season: int,
    start_episode: int,
    trim_end_chapter: Optional[int] = None,
) -> list[ChapterRowPreview]:
    """Compute cumulative episode runtimes and episode labels for UI display."""
    rows: list[ChapterRowPreview] = []
    cum_ns = 0
    ep_num = start_episode
    trim_at = int(trim_end_chapter) if (trim_end_chapter is not None and int(trim_end_chapter) >= 2) else None

    for idx, ch in enumerate(chapters):
        if trim_at is not None and ch.chapter_number >= trim_at:
            rows.append(
                ChapterRowPreview(
                    chapter_number=ch.chapter_number,
                    start_str=format_ns(ch.start_ns),
                    duration_str=format_ns(ch.duration_ns),
                    cumulative_str="—",
                    episode_label="TRIMMED (Discarded)",
                    name=ch.name or f"Chapter {ch.chapter_number:02d}",
                    split_before=False,
                )
            )
            continue

        is_split = bool(ch.split_before) and idx > 0
        if is_split:
            cum_ns = 0
            ep_num += 1
        cum_ns += ch.duration_ns
        rows.append(
            ChapterRowPreview(
                chapter_number=ch.chapter_number,
                start_str=format_ns(ch.start_ns),
                duration_str=format_ns(ch.duration_ns),
                cumulative_str=format_ns(cum_ns),
                episode_label=f"S{season:02d}E{ep_num:02d}",
                name=ch.name or f"Chapter {ch.chapter_number:02d}",
                split_before=is_split,
            )
        )
    return rows


def combine_splits_with_trim(
    split_chapters: Optional[list[int]],
    trim_end_chapter: Optional[int],
) -> tuple[list[int], bool]:
    """Merge user episode split points with an optional Trim-End cutoff chapter >= 2."""
    if trim_end_chapter is not None and int(trim_end_chapter) >= 2:
        cutoff = int(trim_end_chapter)
        merged = sorted({int(c) for c in (split_chapters or []) if 2 <= int(c) < cutoff} | {cutoff})
        return merged, True
    clean = sorted({int(c) for c in (split_chapters or []) if int(c) >= 2})
    return clean, False


def discard_trimmed_tail_part(temp_mux_dir: str | Path, base_stem: str) -> Optional[Path]:
    """Delete the final trailing split MKV produced by a Trim-End chapter split."""
    sources = _find_mux_sources(Path(temp_mux_dir), base_stem)
    if len(sources) < 2:
        return None
    tail = sources[-1]
    try:
        tail.unlink(missing_ok=True)
    except OSError:
        pass
    return tail


def build_mkvmerge_cmd(
    mkvmerge_exe: str,
    input_mkv: str | Path,
    output_mkv: str | Path,
    tracks: list[TrackInfo],
    split_chapters: Optional[list[int]] = None,
    flac_replacements: Optional[dict[int, Path]] = None,
) -> list[str]:
    """Build an mkvmerge command respecting track selection, flags, track order, chapter splits, and optional FLAC replacements."""
    replacements = flac_replacements or {}
    cmd: list[str] = [mkvmerge_exe, "--gui-mode", "-o", str(output_mkv)]

    kept_all = [t for t in tracks if t.keep]
    kept_video = [t for t in kept_all if t.track_type == "video"]
    kept_audio_in0 = [t for t in kept_all if t.track_type == "audio" and t.track_id not in replacements]
    kept_subs = [t for t in kept_all if t.track_type == "subtitles"]

    # Map each replaced track_id to its mkvmerge input file index (1, 2, ...)
    replacement_entries: list[tuple[int, TrackInfo, Path]] = []
    replacement_idx_map: dict[int, int] = {}
    next_input_idx = 1
    for t in kept_all:
        if t.track_id in replacements:
            replacement_entries.append((next_input_idx, t, replacements[t.track_id]))
            replacement_idx_map[t.track_id] = next_input_idx
            next_input_idx += 1

    # Global options: --split and --track-order
    valid_splits = sorted({int(c) for c in (split_chapters or []) if int(c) >= 2})
    if valid_splits:
        cmd.extend(["--split", f"chapters:{','.join(str(c) for c in valid_splits)}"])

    if kept_all:
        order_tokens: list[str] = []
        for t in kept_all:
            if t.track_id in replacement_idx_map:
                order_tokens.append(f"{replacement_idx_map[t.track_id]}:0")
            else:
                order_tokens.append(f"0:{t.track_id}")
        cmd.extend(["--track-order", ",".join(order_tokens)])

    # Input 0 (source MKV) track selection & per-track flags
    if kept_video:
        cmd.extend(["-d", ",".join(str(t.track_id) for t in kept_video)])
    else:
        cmd.append("-D")

    if kept_audio_in0:
        cmd.extend(["-a", ",".join(str(t.track_id) for t in kept_audio_in0)])
    else:
        cmd.append("-A")

    if kept_subs:
        cmd.extend(["-s", ",".join(str(t.track_id) for t in kept_subs)])
    else:
        cmd.append("-S")

    for t in kept_all:
        if t.track_id in replacement_idx_map:
            continue
        if t.track_type in ("audio", "subtitles"):
            cmd.extend(["--default-track-flag", f"{t.track_id}:{'1' if t.default_track else '0'}"])
        if t.track_type == "subtitles":
            cmd.extend(["--forced-display-flag", f"{t.track_id}:{'1' if t.forced_track else '0'}"])
        if t.track_name.strip():
            cmd.extend(["--track-name", f"{t.track_id}:{t.track_name.strip()}"])

    cmd.append(str(input_mkv))

    # Additional inputs for PCM -> FLAC converted audio tracks
    for _in_idx, t, flac_path in replacement_entries:
        cmd.extend(["--language", f"0:{t.language or 'und'}"])
        cmd.extend(["--default-track-flag", f"0:{'1' if t.default_track else '0'}"])
        if t.track_name.strip():
            cmd.extend(["--track-name", f"0:{t.track_name.strip()}"])
        cmd.append(str(flac_path))

    return cmd


_GENERIC_CHAPTER_NAME_RE = re.compile(r"^(?:chapter\s*\d+|ch\.?\s*\d+)$", re.IGNORECASE)


def format_chapter_timestamp_ogm(ns: int) -> str:
    """Format nanoseconds as OGM chapter timestamp HH:MM:SS.mmm."""
    return format_ns(max(0, int(ns)), include_ms=True)


def format_ogm_chapters_text(chapters: list[ChapterInfo]) -> str:
    """Serialize ChapterInfo entries to OGM simple chapter format for mkvmerge --chapters."""
    if not chapters:
        return ""
    pad = 3 if len(chapters) >= 100 else 2
    lines: list[str] = []
    for idx, ch in enumerate(chapters, start=1):
        tag = f"CHAPTER{idx:0{pad}d}"
        lines.append(f"{tag}={format_chapter_timestamp_ogm(ch.start_ns)}")
        lines.append(f"{tag}NAME={ch.name or f'Chapter {idx:0{pad}d}'}")
    return "\n".join(lines) + "\n"


def build_merged_chapters(
    inspections: list[MkvInspection],
    trim_short_end_chapters: bool = True,
    short_threshold_ns: int = 5_000_000_000,
) -> MergedChaptersResult:
    """Merge chapters across ordered MKV parts, optionally trimming <5s dummy trailing chapters and renumbering."""
    merged: list[ChapterInfo] = []
    trimmed_notes: list[str] = []
    offset_ns = 0
    total_parts = len(inspections)
    total_duration_ns = sum(max(0, int(insp.duration_ns)) for insp in inspections)

    for idx, insp in enumerate(inspections):
        part_chapters = [
            ChapterInfo(
                chapter_number=c.chapter_number,
                start_ns=max(0, int(c.start_ns)),
                end_ns=c.end_ns,
                name=c.name,
            )
            for c in (insp.chapters or [])
        ]
        part_chapters.sort(key=lambda c: (c.start_ns, c.chapter_number))

        if trim_short_end_chapters and idx < total_parts - 1 and len(part_chapters) >= 2:
            last_ch = part_chapters[-1]
            tail_ns = (
                max(0, int(insp.duration_ns) - last_ch.start_ns)
                if insp.duration_ns > 0
                else last_ch.duration_ns
            )
            if tail_ns < short_threshold_ns:
                part_chapters.pop()
                trimmed_notes.append(
                    f"Part {idx + 1} Ch {last_ch.chapter_number} ({tail_ns / 1_000_000_000:.1f}s before end)"
                )

        for ch in part_chapters:
            shifted_start = offset_ns + ch.start_ns
            if merged and abs(shifted_start - merged[-1].start_ns) <= 500_000_000:
                continue
            merged.append(
                ChapterInfo(
                    chapter_number=len(merged) + 1,
                    start_ns=shifted_start,
                    end_ns=None,
                    name=ch.name.strip(),
                )
            )

        offset_ns += max(0, int(insp.duration_ns))

    _finalize_chapter_ends(merged, total_duration_ns)
    pad = 3 if len(merged) >= 100 else 2
    for idx, ch in enumerate(merged, start=1):
        ch.chapter_number = idx
        if not ch.name or _GENERIC_CHAPTER_NAME_RE.match(ch.name):
            ch.name = f"Chapter {idx:0{pad}d}"

    return MergedChaptersResult(chapters=merged, trimmed_notes=trimmed_notes)


def _normalized_codec_key(track: TrackInfo) -> str:
    return (track.codec_id or track.codec).strip().upper()


def tracks_codec_compatible(a: TrackInfo, b: TrackInfo) -> bool:
    if a.track_type != b.track_type:
        return False
    if a.codec_id and b.codec_id:
        return a.codec_id.strip().upper() == b.codec_id.strip().upper()
    if a.codec and b.codec:
        return a.codec.strip().upper() == b.codec.strip().upper()
    return _normalized_codec_key(a) == _normalized_codec_key(b)


_tracks_codec_compatible = tracks_codec_compatible


def _track_group_ordinals(tracks: list[TrackInfo]) -> dict[int, int]:
    counts: dict[tuple[str, str, str], int] = {}
    ordinals: dict[int, int] = {}
    for tr in tracks:
        key = (tr.track_type, _normalized_codec_key(tr), tr.language)
        idx = counts.get(key, 0)
        ordinals[tr.track_id] = idx
        counts[key] = idx + 1
    return ordinals


def auto_match_join_tracks(
    part1_tracks: list[TrackInfo],
    inspections: list[MkvInspection],
) -> list[JoinTrackPair]:
    """Deterministically match Part 1 tracks 1-to-1 against tracks in subsequent MKV parts."""
    pairs = [JoinTrackPair(part1_track=tr) for tr in part1_tracks]
    if len(inspections) < 2:
        return pairs

    p1_ords = _track_group_ordinals(part1_tracks)
    for p_idx in range(1, len(inspections)):
        cand_tracks = list(inspections[p_idx].tracks)
        cand_ords = _track_group_ordinals(cand_tracks)
        scored: list[tuple[int, int, int, int, int]] = []

        for p1_idx, p1_tr in enumerate(part1_tracks):
            p1_name = p1_tr.track_name.strip().lower()
            for c_idx, c_tr in enumerate(cand_tracks):
                if not tracks_codec_compatible(p1_tr, c_tr):
                    continue
                if (
                    p1_tr.audio_channels is not None
                    and c_tr.audio_channels is not None
                    and p1_tr.audio_channels != c_tr.audio_channels
                ):
                    continue
                if (
                    p1_tr.audio_sampling_frequency is not None
                    and c_tr.audio_sampling_frequency is not None
                    and p1_tr.audio_sampling_frequency != c_tr.audio_sampling_frequency
                ):
                    continue
                if (
                    p1_tr.pixel_dimensions
                    and c_tr.pixel_dimensions
                    and p1_tr.pixel_dimensions != c_tr.pixel_dimensions
                ):
                    continue

                score = 0
                if p1_tr.language == c_tr.language:
                    score += 40
                if p1_tr.audio_channels is not None and p1_tr.audio_channels == c_tr.audio_channels:
                    score += 30
                if p1_tr.pixel_dimensions and p1_tr.pixel_dimensions == c_tr.pixel_dimensions:
                    score += 30
                if p1_tr.track_type == "subtitles" and p1_tr.source_forced == c_tr.source_forced:
                    score += 25
                c_name = c_tr.track_name.strip().lower()
                if p1_name and p1_name == c_name:
                    score += 20
                if _has_commentary_hint(p1_tr) == _has_commentary_hint(c_tr) and _is_cc_or_sdh_track(p1_tr) == _is_cc_or_sdh_track(c_tr):
                    score += 15
                if p1_ords.get(p1_tr.track_id) == cand_ords.get(c_tr.track_id):
                    score += 15
                if (
                    p1_tr.audio_sampling_frequency is not None
                    and p1_tr.audio_sampling_frequency == c_tr.audio_sampling_frequency
                ):
                    score += 10
                if p1_tr.track_id == c_tr.track_id:
                    score += 5

                scored.append((1 if p1_tr.keep else 0, score, -abs(p1_idx - c_idx), -p1_idx, -c_idx, p1_idx * 10000 + c_idx))

        scored.sort(reverse=True)
        used_p1: set[int] = set()
        used_c: set[int] = set()
        for _keep_prio, _score, _dist, _neg_p1, _neg_c, packed in scored:
            p1_idx = packed // 10000
            c_idx = packed % 10000
            if p1_idx in used_p1 or c_idx in used_c:
                continue
            used_p1.add(p1_idx)
            used_c.add(c_idx)
            pairs[p1_idx].part_track_ids[p_idx] = cand_tracks[c_idx].track_id

        for p1_idx, pair in enumerate(pairs):
            if p_idx not in pair.part_track_ids:
                pair.part_track_ids[p_idx] = None

    return pairs


def validate_join_mappings(
    inspections: list[MkvInspection],
    pairs: list[JoinTrackPair],
) -> tuple[list[str], list[str]]:
    """Validate paired tracks across MKV parts and return (errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []

    if len(inspections) < 2:
        errors.append("Select at least 2 MKV files to join.")
        return errors, warnings

    kept_pairs = [p for p in pairs if p.part1_track.keep]
    if not kept_pairs:
        errors.append("Keep at least one track from Part 1 before joining.")
        return errors, warnings

    part_track_maps: list[dict[int, TrackInfo]] = [
        {tr.track_id: tr for tr in insp.tracks} for insp in inspections
    ]

    for p_idx in range(1, len(inspections)):
        part_num = p_idx + 1
        seen_tids: dict[int, int] = {}
        paired_count = 0

        for pair in kept_pairs:
            p1_tr = pair.part1_track
            target_tid = pair.part_track_ids.get(p_idx)
            if target_tid is None:
                if p1_tr.track_type == "video":
                    warnings.append(
                        f"Part 1 video track #{p1_tr.track_id} is not paired on Part {part_num} (video will stop after Part {part_num - 1})."
                    )
                else:
                    warnings.append(
                        f"Part 1 {p1_tr.track_type} track #{p1_tr.track_id} ({p1_tr.language}) has no match on Part {part_num} (Part 1 only)."
                    )
                continue

            paired_count += 1
            if target_tid in seen_tids:
                errors.append(
                    f"Part {part_num} track #{target_tid} is mapped to multiple Part 1 tracks (#{seen_tids[target_tid]} and #{p1_tr.track_id})."
                )
            else:
                seen_tids[target_tid] = p1_tr.track_id

            if p_idx > 1 and pair.part_track_ids.get(p_idx - 1) is None:
                errors.append(
                    f"Part 1 track #{p1_tr.track_id} skips Part {part_num - 1} before pairing with Part {part_num} track #{target_tid} (contiguous pairing required)."
                )

            target_tr = part_track_maps[p_idx].get(target_tid)
            if target_tr is None:
                errors.append(
                    f"Part {part_num} track #{target_tid} (mapped from Part 1 #{p1_tr.track_id}) no longer exists in Part {part_num}."
                )
                continue

            if not tracks_codec_compatible(p1_tr, target_tr):
                errors.append(
                    f"Codec mismatch for Part 1 #{p1_tr.track_id} ({p1_tr.codec}) vs Part {part_num} #{target_tid} ({target_tr.codec})."
                )
            elif (
                p1_tr.track_type == "video"
                and p1_tr.pixel_dimensions
                and target_tr.pixel_dimensions
                and p1_tr.pixel_dimensions != target_tr.pixel_dimensions
            ):
                errors.append(
                    f"Video resolution mismatch for Part 1 #{p1_tr.track_id} ({p1_tr.pixel_dimensions}) vs Part {part_num} #{target_tid} ({target_tr.pixel_dimensions})."
                )
            elif (
                p1_tr.track_type == "audio"
                and p1_tr.audio_channels is not None
                and target_tr.audio_channels is not None
                and p1_tr.audio_channels != target_tr.audio_channels
            ):
                errors.append(
                    f"Audio channel count mismatch for Part 1 #{p1_tr.track_id} ({p1_tr.audio_channels}ch) vs Part {part_num} #{target_tid} ({target_tr.audio_channels}ch)."
                )
            elif (
                p1_tr.track_type == "audio"
                and p1_tr.audio_sampling_frequency is not None
                and target_tr.audio_sampling_frequency is not None
                and p1_tr.audio_sampling_frequency != target_tr.audio_sampling_frequency
            ):
                errors.append(
                    f"Audio sample rate mismatch for Part 1 #{p1_tr.track_id} ({p1_tr.audio_sampling_frequency} Hz) vs Part {part_num} #{target_tid} ({target_tr.audio_sampling_frequency} Hz)."
                )
            elif p1_tr.language != target_tr.language:
                warnings.append(
                    f"Language differs on Part 1 #{p1_tr.track_id} ({p1_tr.language}) -> Part {part_num} #{target_tid} ({target_tr.language})."
                )

        if paired_count == 0:
            errors.append(f"Part {part_num} has no tracks paired with Part 1.")

        paired_all_tids = {
            pair.part_track_ids.get(p_idx)
            for pair in pairs
            if pair.part_track_ids.get(p_idx) is not None
        }
        unmatched_part_tracks = [
            tr for tr in inspections[p_idx].tracks if tr.track_id not in paired_all_tids
        ]
        if unmatched_part_tracks:
            summary = ", ".join(
                f"#{tr.track_id} ({tr.track_type}/{tr.language})"
                for tr in unmatched_part_tracks[:4]
            )
            extra = f" (+{len(unmatched_part_tracks) - 4} more)" if len(unmatched_part_tracks) > 4 else ""
            warnings.append(
                f"Part {part_num} has {len(unmatched_part_tracks)} unpaired track(s) that will be omitted: {summary}{extra}."
            )

    return errors, warnings


def build_mkvmerge_join_cmd(
    mkvmerge_exe: str,
    part_paths: list[str | Path],
    output_mkv: str | Path,
    pairs: list[JoinTrackPair],
    chapters_file: Optional[str | Path] = None,
) -> list[str]:
    """Build an mkvmerge append command with explicit --track-order, --append-to, and optional merged chapters."""
    if len(part_paths) < 2:
        raise ValueError("At least two MKV files are required to build a join command.")

    kept_pairs = [p for p in pairs if p.part1_track.keep]
    if not kept_pairs:
        raise ValueError("At least one Part 1 track must be kept to build a join command.")

    cmd: list[str] = [
        mkvmerge_exe,
        "--gui-mode",
        "-o",
        str(output_mkv),
        "--append-mode",
        "file",
    ]

    order_tokens = [f"0:{p.part1_track.track_id}" for p in kept_pairs]
    cmd.extend(["--track-order", ",".join(order_tokens)])

    append_tokens: list[str] = []
    for p in kept_pairs:
        prev_tid: Optional[int] = p.part1_track.track_id
        for p_idx in range(1, len(part_paths)):
            cur_tid = p.part_track_ids.get(p_idx)
            if cur_tid is not None:
                if prev_tid is None:
                    raise ValueError(
                        f"Non-contiguous pairing for Part 1 track #{p.part1_track.track_id} at part {p_idx + 1}."
                    )
                append_tokens.append(f"{p_idx}:{int(cur_tid)}:{p_idx - 1}:{int(prev_tid)}")
            prev_tid = int(cur_tid) if cur_tid is not None else None
    if append_tokens:
        cmd.extend(["--append-to", ",".join(append_tokens)])

    if chapters_file:
        cmd.extend(["--chapters", str(chapters_file)])

    # Input 0 (Part 1) track selection & flags
    if chapters_file:
        cmd.append("--no-chapters")

    p1_kept = [p.part1_track for p in kept_pairs]
    p1_video = [t for t in p1_kept if t.track_type == "video"]
    p1_audio = [t for t in p1_kept if t.track_type == "audio"]
    p1_subs = [t for t in p1_kept if t.track_type == "subtitles"]

    cmd.extend(["-d", ",".join(str(t.track_id) for t in p1_video)] if p1_video else ["-D"])
    cmd.extend(["-a", ",".join(str(t.track_id) for t in p1_audio)] if p1_audio else ["-A"])
    cmd.extend(["-s", ",".join(str(t.track_id) for t in p1_subs)] if p1_subs else ["-S"])

    for t in p1_kept:
        if t.track_type in ("audio", "subtitles"):
            cmd.extend(["--default-track-flag", f"{t.track_id}:{'1' if t.default_track else '0'}"])
        if t.track_type == "subtitles":
            cmd.extend(["--forced-display-flag", f"{t.track_id}:{'1' if t.forced_track else '0'}"])
        if t.track_name.strip():
            cmd.extend(["--track-name", f"{t.track_id}:{t.track_name.strip()}"])

    cmd.extend(["(", str(part_paths[0]), ")"])

    # Inputs 1..N-1 (Part 2+)
    for p_idx in range(1, len(part_paths)):
        cmd.append("+")
        if chapters_file:
            cmd.append("--no-chapters")
        part_pairs = [p for p in kept_pairs if p.part_track_ids.get(p_idx) is not None]
        pv = [int(p.part_track_ids[p_idx]) for p in part_pairs if p.part1_track.track_type == "video"]
        pa = [int(p.part_track_ids[p_idx]) for p in part_pairs if p.part1_track.track_type == "audio"]
        ps = [int(p.part_track_ids[p_idx]) for p in part_pairs if p.part1_track.track_type == "subtitles"]

        cmd.extend(["-d", ",".join(str(tid) for tid in pv)] if pv else ["-D"])
        cmd.extend(["-a", ",".join(str(tid) for tid in pa)] if pa else ["-A"])
        cmd.extend(["-s", ",".join(str(tid) for tid in ps)] if ps else ["-S"])
        cmd.extend(["(", str(part_paths[p_idx]), ")"])

    return cmd


def build_ffmpeg_pcm_to_flac_cmd(
    ffmpeg_exe: str,
    input_mkv: str | Path,
    output_flac: str | Path,
    audio_ordinal: int,
) -> list[str]:
    """Build an audio-only ffmpeg command converting one PCM stream to lossless FLAC at source bit depth & sample rate."""
    return [
        ffmpeg_exe,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-stats",
        "-i",
        str(input_mkv),
        "-vn",
        "-sn",
        "-dn",
        "-map",
        f"0:a:{audio_ordinal}",
        "-c:a",
        "flac",
        "-compression_level",
        "8",
        str(output_flac),
    ]


def build_ffmpeg_remux_pcm_to_flac_cmd(
    ffmpeg_exe: str,
    input_mkv: str | Path,
    output_mkv: str | Path,
    pcm_audio_ordinals: list[int],
) -> list[str]:
    """Remux an already-split MKV copying video/subs/chapters/metadata while converting specific PCM audio tracks to FLAC."""
    cmd: list[str] = [
        ffmpeg_exe,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-stats",
        "-i",
        str(input_mkv),
        "-map",
        "0",
        "-c",
        "copy",
    ]
    for ord_idx in sorted({int(o) for o in pcm_audio_ordinals if int(o) >= 0}):
        cmd.extend([f"-c:a:{ord_idx}", "flac", "-compression_level", "8"])
    cmd.append(str(output_mkv))
    return cmd


def parse_ffmpeg_time_progress(line: str, total_duration_ns: int) -> Optional[int]:
    """Parse ffmpeg stats output 'time=HH:MM:SS.xx' into 0..100 percentage."""
    if total_duration_ns <= 0:
        return None
    m = re.search(r"time=(\d+:\d{2}:\d{2}(?:\.\d+)?)", line)
    if not m:
        return None
    cur_ns = parse_timestamp_to_ns(m.group(1))
    pct = int((cur_ns / total_duration_ns) * 100)
    return max(0, min(100, pct))


def run_ffmpeg_command(
    cmd: list[str],
    total_duration_ns: int = 0,
    log_callback: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[[int], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    process_callback: Optional[Callable[[Optional[subprocess.Popen[str]]], None]] = None,
) -> tuple[int, str]:
    """Execute ffmpeg synchronously with live progress parsing and clean cancellation."""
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
    cancelled = False
    try:
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                if cancel_event and cancel_event.is_set():
                    cancelled = True
                    _terminate_process(proc)
                    break

                # ffmpeg -stats uses \r updates
                for segment in raw_line.replace("\r", "\n").splitlines():
                    seg = segment.strip()
                    if not seg:
                        continue
                    lines.append(seg)
                    pct = parse_ffmpeg_time_progress(seg, total_duration_ns)
                    if pct is not None:
                        if progress_callback:
                            progress_callback(pct)
                        continue
                    if log_callback:
                        log_callback(seg)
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


def parse_mkvmerge_progress(line: str) -> Optional[int]:
    """Parse #GUI#progress 45% or Progress: 45% lines from mkvmerge."""
    text = line.strip()
    m = re.search(r"(?:#GUI#progress|Progress:)\s*(\d+)%", text, re.IGNORECASE)
    if not m:
        return None
    return max(0, min(100, int(m.group(1))))


def _terminate_process(proc: subprocess.Popen[str]) -> None:
    terminate_process_tree(proc)


def run_mkvmerge_command(
    cmd: list[str],
    log_callback: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[[int], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    process_callback: Optional[Callable[[Optional[subprocess.Popen[str]]], None]] = None,
) -> tuple[int, str]:
    """Execute mkvmerge synchronously, streaming logs and progress updates."""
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

                pct = parse_mkvmerge_progress(line)
                if pct is not None:
                    if progress_callback:
                        progress_callback(pct)
                    continue

                if line.startswith("#GUI#begin_scanning") or line.startswith("#GUI#warning"):
                    if log_callback:
                        log_callback(line)
                    continue

                if log_callback and line:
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


def cleanup_temp_parts(target_dir: str | Path, base_stem: str) -> None:
    """Remove any leftover temporary mux parts (e.g. _animemkv_tmp_*.mkv) on error or cancel."""
    d = Path(target_dir)
    if not d.is_dir():
        return
    for pattern in (f"{base_stem}.mkv", f"{base_stem}-*.mkv"):
        for p in d.glob(pattern):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass


def move_file_with_progress(
    src: Path,
    dst: Path,
    progress_callback: Optional[Callable[[int, int, int], None]] = None,
) -> None:
    """Instant same-volume atomic rename via os.replace; falls back to chunked copy with progress across drives."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(str(src), str(dst))
        if progress_callback:
            size = dst.stat().st_size if dst.is_file() else 0
            progress_callback(100, size, size)
        return
    except OSError:
        pass

    # Cross-drive fallback: copy to a temporary .part file in dst.parent and atomically os.replace()
    total = src.stat().st_size if src.is_file() else 0
    copied = 0
    chunk_size = 8 * 1024 * 1024
    part_path = dst.parent / f".{dst.name}.part"
    try:
        with src.open("rb") as f_in, part_path.open("wb") as f_out:
            while True:
                buf = f_in.read(chunk_size)
                if not buf:
                    break
                f_out.write(buf)
                copied += len(buf)
                if progress_callback and total > 0:
                    pct = max(0, min(100, int((copied / total) * 100)))
                    progress_callback(pct, copied, total)
        os.replace(str(part_path), str(dst))
    except Exception:
        try:
            part_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    try:
        src.unlink(missing_ok=True)
    except OSError:
        pass


def _resolve_unique_target(target: Path) -> Path:
    if not target.exists():
        return target
    stem = target.stem
    suffix = target.suffix
    counter = 2
    candidate = target.parent / f"{stem} ({counter}){suffix}"
    while candidate.exists():
        counter += 1
        candidate = target.parent / f"{stem} ({counter}){suffix}"
    return candidate


def find_mux_sources(src_dir: Path, base_stem: str) -> list[Path]:
    """Return ordered temp muxed MKV part(s) matching base_stem in src_dir."""
    return _find_mux_sources(src_dir, base_stem)


def _find_mux_sources(src_dir: Path, base_stem: str) -> list[Path]:
    single = src_dir / f"{base_stem}.mkv"
    split_parts = sorted(src_dir.glob(f"{base_stem}-*.mkv"))
    if split_parts:
        return split_parts
    if single.is_file():
        return [single]
    return sorted(
        p for p in src_dir.glob("*.mkv")
        if (not p.name.startswith("._tmp_") and not p.name.startswith("_animemkv_tmp_")) or base_stem in p.name
    )


def collect_and_rename_outputs(
    temp_mux_dir: str | Path,
    base_stem: str,
    output_dir: str | Path,
    series_title: str,
    season: int,
    start_episode: int,
    episode_titles: Optional[dict[int, str]] = None,
    progress_callback: Optional[Callable[[int, int, int], None]] = None,
) -> list[Path]:
    """Rename/move temp muxed files (_animemkv_tmp_*.mkv) to final SxxExx names in output_dir."""
    src_dir = Path(temp_mux_dir)
    dest_dir = Path(output_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    titles_map = episode_titles or {}

    sources = _find_mux_sources(src_dir, base_stem)
    if not sources:
        raise FileNotFoundError(f"No output MKV files produced in {src_dir}")

    final_paths: list[Path] = []
    for idx, src in enumerate(sources):
        ep = start_episode + idx
        ep_title = titles_map.get(ep, "")
        target = _resolve_unique_target(dest_dir / format_episode_filename(series_title, season, ep, ep_title))
        move_file_with_progress(src, target, progress_callback=progress_callback)
        final_paths.append(target)

    return final_paths


def collect_and_rename_movie_output(
    temp_mux_dir: str | Path,
    base_stem: str,
    output_dir: str | Path,
    movie_title: str,
    year: str = "",
    imdb_id: str = "",
    media_server: str = "Plex",
    progress_callback: Optional[Callable[[int, int, int], None]] = None,
) -> list[Path]:
    """Rename/move temp muxed Movie file(s) into Plex/Jellyfin movie naming."""
    src_dir = Path(temp_mux_dir)
    dest_dir = Path(output_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    sources = _find_mux_sources(src_dir, base_stem)
    if not sources:
        raise FileNotFoundError(f"No output MKV files produced in {src_dir}")

    _, movie_filename = format_movie_folder_and_filename(movie_title, year, imdb_id, media_server)
    base_stem_name = Path(movie_filename).stem
    final_paths: list[Path] = []
    for idx, src in enumerate(sources):
        fname = movie_filename if len(sources) == 1 else f"{base_stem_name} - part{idx + 1}.mkv"
        target = _resolve_unique_target(dest_dir / fname)
        move_file_with_progress(src, target, progress_callback=progress_callback)
        final_paths.append(target)
    return final_paths


def collect_and_rename_extra_output(
    temp_mux_dir: str | Path,
    base_stem: str,
    output_dir: str | Path,
    extra_type: str,
    extra_name: str,
    progress_callback: Optional[Callable[[int, int, int], None]] = None,
) -> list[Path]:
    """Rename/move temp muxed Extra file(s) into Plex/Jellyfin subfolder '<output_dir>/<Extra Type>/<Extra Name>.mkv'."""
    src_dir = Path(temp_mux_dir)
    rel_path = format_extra_relative_path(extra_type, extra_name)
    dest_folder = Path(output_dir) / rel_path.parent
    dest_folder.mkdir(parents=True, exist_ok=True)

    sources = _find_mux_sources(src_dir, base_stem)
    if not sources:
        raise FileNotFoundError(f"No output MKV files produced in {src_dir}")

    base_name = rel_path.stem
    final_paths: list[Path] = []
    for idx, src in enumerate(sources):
        filename = f"{base_name}.mkv" if len(sources) == 1 else f"{base_name} - Part {idx + 1}.mkv"
        target = _resolve_unique_target(dest_folder / filename)
        move_file_with_progress(src, target, progress_callback=progress_callback)
        final_paths.append(target)

    return final_paths
