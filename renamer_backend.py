"""Pure-Python batch rename engine for RipDeck's FileBot-style Batch Rename tab."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import shutil
from typing import Optional

from config_manager import PLEX_EXTRA_TYPES
from mkvmerge_backend import (
    format_episode_filename,
    format_extra_relative_path,
    format_movie_folder_and_filename,
    resolve_movie_output_dir,
    resolve_tv_output_dirs,
    sanitize_filename,
)


VIDEO_EXTENSIONS: frozenset[str] = frozenset({".mkv", ".mp4", ".m4v", ".avi", ".ts", ".mov"})

_SXXEXX_RE = re.compile(r"(?:^|[\s._\-\[\(])S(\d{1,2})\s*E(\d{1,3})(?:$|[\s._\-\]\)]|E\d)", re.IGNORECASE)
_NXNN_RE = re.compile(r"(?:^|[\s._\-\[\(])(\d{1,2})x(\d{1,3})(?:$|[\s._\-\]\)])", re.IGNORECASE)
_EP_WORD_RE = re.compile(r"(?:^|[\s._\-\[\(])(?:episode|ep\.?)\s*0*(\d{1,3})(?:$|[\s._\-\]\)])", re.IGNORECASE)
_DASH_NUM_RE = re.compile(r"\s-\s0*(\d{1,3})(?:\s|$|[\[\(._-])")
_SEASON_FOLDER_RE = re.compile(r"^season\s*0*(\d{1,2})$", re.IGNORECASE)


def collect_video_files(paths: list[Path]) -> list[Path]:
    """Expand files and directories into an ordered, deduplicated list of video files."""
    found: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        if p.name.startswith("._"):
            return
        if p.suffix.lower() not in VIDEO_EXTENSIONS:
            return
        try:
            key = str(p.resolve()).lower()
        except OSError:
            key = str(p).lower()
        if key not in seen:
            seen.add(key)
            found.append(p)

    for raw in paths:
        p = Path(raw)
        if p.is_file():
            _add(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*"), key=lambda x: str(x).lower()):
                if child.is_file():
                    _add(child)
    return found


def detect_episode_from_filename(filename: str) -> Optional[tuple[Optional[int], int]]:
    """Extract (season_or_None, episode_number) from common TV/anime filenames."""
    stem = Path(filename).stem
    m = _SXXEXX_RE.search(stem)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = _NXNN_RE.search(stem)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = _EP_WORD_RE.search(stem)
    if m:
        return None, int(m.group(1))
    m = _DASH_NUM_RE.search(stem)
    if m:
        num = int(m.group(1))
        if 0 <= num <= 999:
            return None, num
    return None


def guess_series_and_season(paths: list[Path]) -> tuple[str, Optional[int]]:
    """Guess a series title and optional season number from dropped file paths."""
    if not paths:
        return "", None
    first = Path(paths[0])
    parent = first.parent
    season_guess: Optional[int] = None
    series_guess = ""

    m_folder = _SEASON_FOLDER_RE.match(parent.name.strip())
    if m_folder:
        season_guess = int(m_folder.group(1))
        if parent.parent and parent.parent.name:
            series_guess = parent.parent.name.strip()
    elif parent.name:
        series_guess = parent.name.strip()

    # If the filename itself contains SxxExx, prefer its season
    det = detect_episode_from_filename(first.name)
    if det and det[0] is not None:
        season_guess = det[0]

    # Clean common generic folder names so we don't suggest "Downloads" or "Videos"
    if series_guess.lower() in {"downloads", "videos", "desktop", "rips", "staging", "movies", "anime", "tv shows", "new folder"}:
        series_guess = ""

    return series_guess, season_guess


@dataclass
class RenamePlanItem:
    """One row in the Batch Rename preview and execution plan."""

    source_path: Path
    checked: bool = True
    role: str = "Episode"  # "Episode" | "Movie" | "Extra"
    episode_number: int = 1
    episode_title: str = ""
    extra_type: str = "Featurettes"
    extra_name: str = ""
    target_path: Optional[Path] = None
    status: str = "Ready"  # "Ready" | "Unchanged" | "Conflict" | "Disabled" | "Renamed" | "Error"
    status_detail: str = ""


def _with_source_ext(mkv_filename: str, source_suffix: str) -> str:
    ext = source_suffix if source_suffix else ".mkv"
    if mkv_filename.lower().endswith(".mkv"):
        return mkv_filename[:-4] + ext
    return mkv_filename


def compute_rename_plan(
    items: list[RenamePlanItem],
    *,
    is_movie_library: bool,
    library_root: str,
    series_or_movie_title: str,
    season: int = 1,
    movie_year: str = "",
    imdb_id: str = "",
    media_server: str = "Plex",
    move_to_library: bool = False,
) -> list[RenamePlanItem]:
    """Compute target paths and conflict/unchanged status for every RenamePlanItem in place."""
    title = (series_or_movie_title or "").strip()
    seen_targets: dict[str, int] = {}

    for idx, item in enumerate(items):
        src = Path(item.source_path)
        ext = src.suffix or ".mkv"

        if not item.checked:
            item.target_path = None
            item.status = "Disabled"
            item.status_detail = "Unchecked"
            continue

        if not title:
            item.target_path = None
            item.status = "Conflict"
            item.status_detail = "Enter a Series or Movie title first"
            continue

        role = item.role
        if is_movie_library and role == "Episode":
            role = "Movie"

        if role == "Extra":
            ex_type = item.extra_type if item.extra_type in PLEX_EXTRA_TYPES else "Featurettes"
            ex_name = (item.extra_name or "").strip() or src.stem
            if move_to_library:
                if is_movie_library:
                    base_dir = resolve_movie_output_dir(library_root, title, movie_year, imdb_id, media_server)
                else:
                    _, base_dir = resolve_tv_output_dirs(library_root, title, season)
                rel = format_extra_relative_path(ex_type, ex_name)
                target = base_dir / rel.parent / _with_source_ext(rel.name, ext)
            else:
                target = src.parent / f"{sanitize_filename(ex_name)}{ext}"
        elif is_movie_library or role == "Movie":
            _folder, mkv_name = format_movie_folder_and_filename(title, movie_year, imdb_id, media_server)
            fname = _with_source_ext(mkv_name, ext)
            if move_to_library:
                dest_dir = resolve_movie_output_dir(library_root, title, movie_year, imdb_id, media_server)
                target = dest_dir / fname
            else:
                target = src.parent / fname
        else:
            mkv_name = format_episode_filename(title, season, item.episode_number, item.episode_title)
            fname = _with_source_ext(mkv_name, ext)
            if move_to_library:
                season_dir, _ = resolve_tv_output_dirs(library_root, title, season)
                target = season_dir / fname
            else:
                target = src.parent / fname

        item.target_path = target
        try:
            same_file = src.resolve() == target.resolve()
        except OSError:
            same_file = str(src).lower() == str(target).lower()

        if same_file and src.name == target.name:
            item.status = "Unchanged"
            item.status_detail = "Already matches target"
            continue

        norm_target = str(target).lower()
        if norm_target in seen_targets:
            item.status = "Conflict"
            item.status_detail = f"Duplicate target (same as row {seen_targets[norm_target] + 1})"
            continue
        seen_targets[norm_target] = idx

        if target.exists() and not same_file:
            item.status = "Conflict"
            item.status_detail = "Target file already exists"
            continue

        item.status = "Ready"
        item.status_detail = "Move & Rename" if (move_to_library and target.parent != src.parent) else "Rename"

    return items


def execute_rename_plan(items: list[RenamePlanItem]) -> tuple[list[tuple[Path, Path]], list[str]]:
    """Execute all checked 'Ready' renames safely without overwriting existing files."""
    completed: list[tuple[Path, Path]] = []
    errors: list[str] = []

    for item in items:
        if not item.checked or item.status != "Ready" or item.target_path is None:
            continue
        src = Path(item.source_path)
        dst = Path(item.target_path)
        if not src.is_file():
            item.status = "Error"
            item.status_detail = "Source file missing"
            errors.append(f"Missing source: {src}")
            continue
        try:
            same_file = src.resolve() == dst.resolve()
        except OSError:
            same_file = False
        if dst.exists() and not same_file:
            item.status = "Conflict"
            item.status_detail = "Target already exists"
            errors.append(f"Skipped (target exists): {dst}")
            continue

        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if same_file and src.name != dst.name:
                # Case-only rename on Windows needs a two-step hop
                tmp = src.with_name(f"_ripdeck_case_tmp_{src.name}")
                src.rename(tmp)
                tmp.rename(dst)
            else:
                shutil.move(str(src), str(dst))
            completed.append((src, dst))
            item.source_path = dst
            item.status = "Renamed"
            item.status_detail = "Done"
        except Exception as exc:
            item.status = "Error"
            item.status_detail = str(exc)
            errors.append(f"{src.name}: {exc}")

    return completed, errors


def undo_rename_batch(pairs: list[tuple[Path, Path]]) -> tuple[int, list[str]]:
    """Reverse a list of (old_path, new_path) rename operations."""
    reverted = 0
    errors: list[str] = []
    for old_path, new_path in reversed(pairs):
        src = Path(new_path)
        dst = Path(old_path)
        if not src.is_file():
            errors.append(f"Cannot undo (missing): {src}")
            continue
        try:
            same_file = src.resolve() == dst.resolve()
        except OSError:
            same_file = False
        if dst.exists() and not same_file:
            errors.append(f"Cannot undo (destination occupied): {dst}")
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if same_file and src.name != dst.name:
                tmp = src.with_name(f"_ripdeck_undo_tmp_{src.name}")
                src.rename(tmp)
                tmp.rename(dst)
            else:
                shutil.move(str(src), str(dst))
            reverted += 1
        except Exception as exc:
            errors.append(f"Undo failed for {src.name}: {exc}")
    return reverted, errors
