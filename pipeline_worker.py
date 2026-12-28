"""Qt background workers for multi-drive parallel ripping, sequential post-processing, scanning, and metadata lookup."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Optional

from PySide6.QtCore import QObject, QThread, Signal

from config_manager import PublisherProfile
from handbrake_backend import (
    build_handbrake_cmd,
    format_size_savings,
    resolve_compression_output_path,
    run_handbrake_command,
)
from makemkv_backend import (
    DiscPlaylistDiscovery,
    DiscTitle,
    MAKEMKV_STARTUP_LOCK,
    MEGA_TITLE_MIN_SECONDS,
    OpticalDrive,
    build_rip_cmd,
    build_scan_disc_cmd,
    build_scan_drives_cmd,
    discover_disc_playlist_splits,
    eject_optical_drive,
    extract_makemkv_failure_summary,
    find_drive_spec_for_device,
    has_on_the_fly_decryption_warning,
    parse_disc_info,
    parse_drives,
    parse_mpls_playitem_durations_ns,
    resolve_bdmv_playlist_dir,
    resolve_drive_spec_by_device_path,
    run_makemkv_command,
    terminate_process_tree,
    write_auto_makemkv_profile,
)
from metadata_backend import (
    fetch_season_episodes,
    fetch_tmdb_movie_imdb_id,
    search_imdb_movies,
    search_omdb_movies,
    search_tmdb_movies,
    search_tv_shows,
)
from mkvmerge_backend import (
    JoinTrackPair,
    MkvInspection,
    TrackInfo,
    analyze_playlist_splits,
    apply_learned_track_override,
    build_ffmpeg_pcm_to_flac_cmd,
    build_ffmpeg_remux_pcm_to_flac_cmd,
    build_merged_chapters,
    build_mkvmerge_cmd,
    build_mkvmerge_join_cmd,
    build_track_override_template,
    cleanup_temp_parts,
    collect_and_rename_extra_output,
    collect_and_rename_movie_output,
    collect_and_rename_outputs,
    combine_splits_with_trim,
    discard_trimmed_tail_part,
    find_mux_sources,
    format_extra_relative_path,
    format_movie_folder_and_filename,
    format_ogm_chapters_text,
    get_audio_ordinal,
    has_kept_pcm_audio,
    inspect_mkv,
    is_pcm_audio,
    move_file_with_progress,
    run_ffmpeg_command,
    run_mkvmerge_command,
    triage_tracks,
    write_split_sidecar,
)


@dataclass
class TitleOutcome:
    """Result record for a single title or file processed in a pipeline run."""

    title_label: str
    intended_episodes: str
    status: str  # "succeeded" | "failed" | "skipped" | "cancelled"
    output_files: list[str] = field(default_factory=list)
    error_message: str = ""
    staging_mkv_path: str = ""
    finished_at: str = ""
    series_title: str = ""
    is_extra: bool = False
    source_mode: str = "disc"
    compress: bool = False
    staged_encode_pairs: list[tuple[str, str]] = field(default_factory=list)
    staging_dir_to_clean: str = ""


@dataclass
class ModeAJob:
    """One selected disc title queued for ripping."""

    title: DiscTitle
    assigned_start_episode: int
    role: str = "Episode"  # "Episode" | "Multi-Episode" | "Feature Film" | "Extra"
    extra_type: str = "Featurettes"
    extra_name: str = ""
    compress: bool = False


@dataclass
class DiscRipBatch:
    """Snapshot of all settings for one disc queued on one optical drive."""

    batch_id: str
    disc_spec: str
    device_path: str
    makemkv_exe: str
    mkvmerge_exe: str
    ffmpeg_exe: str
    makemkv_profile_path: str
    staging_dir: Path
    auto_eject: bool
    library_mode: str
    media_server: str  # "Plex" | "Jellyfin"
    series_title: str
    season: int
    movie_year: str
    imdb_id: str
    episode_titles: dict[int, str]
    main_output_dir: Path
    extras_output_dir: Path
    profile: PublisherProfile
    keep_signs_and_songs: bool
    force_manual_review: bool
    pause_chapters_on_multi: bool
    convert_pcm_to_flac: bool
    jobs: list[ModeAJob]
    makemkv_directio: bool = False
    library_kind: str = ""  # "TV" | "Movie"
    direct_rip: bool = False
    handbrake_exe: str = ""

    @property
    def is_movie_library(self) -> bool:
        if self.library_kind:
            return self.library_kind == "Movie"
        return self.library_mode == "Movie"


def write_staging_job_meta(
    stage_dir: Path,
    batch: DiscRipBatch,
    job: ModeAJob,
    playlist_discovery: Optional[DiscPlaylistDiscovery] = None,
) -> Optional[Path]:
    """Persist original rip job metadata beside a staged MKV so Tab 4 can restore it after failures/restarts."""
    meta_path = Path(stage_dir) / "job_meta.json"
    payload: dict = {
        "library_mode": batch.library_mode,
        "library_kind": batch.library_kind,
        "profile_name": batch.profile.name,
        "series_title": batch.series_title,
        "season": int(batch.season),
        "start_episode": int(job.assigned_start_episode),
        "movie_year": batch.movie_year,
        "imdb_id": batch.imdb_id,
        "role": job.role,
        "extra_type": job.extra_type,
        "extra_name": job.extra_name,
        "compress": bool(job.compress),
        "episode_titles": {str(k): v for k, v in (batch.episode_titles or {}).items()},
    }
    if playlist_discovery is not None and playlist_discovery.playitem_durations_ns:
        payload.update(
            {
                "source_playlist": playlist_discovery.source_playlist,
                "discovery_method": playlist_discovery.discovery_method,
                "playitem_durations_ns": list(playlist_discovery.playitem_durations_ns),
                "sibling_playlists": list(playlist_discovery.sibling_playlists),
            }
        )
    try:
        meta_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return meta_path
    except OSError:
        return None


def read_staging_job_meta(mkv_path: str | Path) -> Optional[dict]:
    """Read job_meta.json from a staged MKV's folder or parent run folder, if present."""
    p = Path(mkv_path)
    for cand in (p.parent / "job_meta.json", p.parent.parent / "job_meta.json"):
        try:
            if cand.is_file():
                raw = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return raw
        except (OSError, json.JSONDecodeError):
            continue
    return None


@dataclass
class PostProcessItem:
    """One MKV file (from a finished disc rip or Mode B) queued for sequential processing."""

    item_id: str
    batch_id: str
    mode: str  # "disc" | "mkv"
    source_mkv: Path
    staging_dir_to_clean: Optional[Path]  # None for Mode B (never delete user's source)
    title_label: str
    role: str  # "Episode" | "Multi-Episode" | "Feature Film" | "Extra"
    extra_type: str
    extra_name: str
    library_mode: str
    media_server: str  # "Plex" | "Jellyfin"
    series_title: str
    season: int
    assigned_start_episode: int
    movie_year: str
    imdb_id: str
    episode_titles: dict[int, str]
    main_output_dir: Path
    extras_output_dir: Path
    profile: PublisherProfile
    keep_signs_and_songs: bool
    force_manual_review: bool
    pause_chapters_on_multi: bool
    convert_pcm_to_flac: bool
    mkvmerge_exe: str
    ffmpeg_exe: str
    # Pre-inspected Mode B fields
    pre_tracks: Optional[list[TrackInfo]] = None
    pre_all_tracks: Optional[list[TrackInfo]] = None
    pre_duration_ns: int = 0
    pre_splits: Optional[list[int]] = None
    playitem_durations_ns: list[int] = field(default_factory=list)
    disc_spec: str = ""
    device_path: str = ""
    library_kind: str = ""  # "TV" | "Movie"
    trim_end_chapter: Optional[int] = None
    compress: bool = False
    handbrake_exe: str = ""
    join_source_mkvs: list[Path] = field(default_factory=list)
    join_track_pairs: list[JoinTrackPair] = field(default_factory=list)
    join_inspections: list[MkvInspection] = field(default_factory=list)
    join_clean_chapters: bool = True
    temp_work_root: Optional[Path] = None

    @property
    def is_movie_library(self) -> bool:
        if self.library_kind:
            return self.library_kind == "Movie"
        return self.library_mode == "Movie"

    @property
    def short_job_tag(self) -> str:
        raw_name = (self.extra_name if self.role == "Extra" else self.series_title) or self.title_label
        short = raw_name.strip()
        if len(short) > 22:
            short = short[:19].rstrip() + "..."
        if len(self.join_source_mkvs) >= 2:
            return f"Join ({len(self.join_source_mkvs)}) | {short}"
        src = self.disc_spec or ("Mode B" if self.mode == "mkv" else "disc")
        return f"{src} | {short}"

    @property
    def target_summary(self) -> str:
        if self.role == "Extra":
            return str(format_extra_relative_path(self.extra_type, self.extra_name))
        if self.is_movie_library or len(self.join_source_mkvs) >= 2:
            _, mf = format_movie_folder_and_filename(
                self.series_title,
                self.movie_year,
                self.imdb_id,
                self.media_server,
            )
            return Path(mf).stem
        base = f"{self.series_title} S{self.season:02d}E{self.assigned_start_episode:02d}"
        if self.role == "Multi-Episode" or (self.pre_splits and len(self.pre_splits) > 0):
            return f"{base}+"
        return base


# ------------------------------------------------------------------ Scan & Lookup Workers


def _terminate_worker_proc(cancel_event: threading.Event, proc: Optional[subprocess.Popen[str]]) -> None:
    """Signal cancellation and force-terminate the active subprocess tree if still running."""
    cancel_event.set()
    terminate_process_tree(proc)


class DriveScanWorker(QThread):
    """Runs makemkvcon64 -r info disc:9999 in the background."""

    drives_found = Signal(list)
    cancelled = Signal()
    log_line = Signal(str)
    error_occurred = Signal(str)

    def __init__(self, makemkv_exe: str, noscan: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.makemkv_exe = makemkv_exe
        self.noscan = noscan
        self.cancel_event = threading.Event()
        self._proc: Optional[subprocess.Popen[str]] = None

    def cancel(self) -> None:
        _terminate_worker_proc(self.cancel_event, self._proc)

    def _set_proc(self, proc: Optional[subprocess.Popen[str]]) -> None:
        self._proc = proc

    def run(self) -> None:
        try:
            cmd = build_scan_drives_cmd(self.makemkv_exe, noscan=self.noscan)
            self.log_line.emit(f"Running: {' '.join(cmd)}")
            abort_reasons: list[str] = []
            rc, out = run_makemkv_command(
                cmd,
                log_callback=self.log_line.emit,
                cancel_event=self.cancel_event,
                process_callback=self._set_proc,
                stall_timeout_seconds=45.0,
                abort_reason_out=abort_reasons,
                startup_lock=MAKEMKV_STARTUP_LOCK,
            )
            if self.cancel_event.is_set() or rc == -1:
                self.cancelled.emit()
                return
            if rc == -2 and abort_reasons:
                self.error_occurred.emit(abort_reasons[0])
                return
            drives: list[OpticalDrive] = parse_drives(out)
            if rc != 0 and not drives:
                self.error_occurred.emit(f"Drive scan exited with code {rc}.")
                return
            self.drives_found.emit(drives)
        except Exception as exc:
            self.error_occurred.emit(str(exc))


class DiscInfoWorker(QThread):
    """Runs makemkvcon64 -r --noscan info disc:<N> in the background."""

    disc_scanned = Signal(str, list)  # disc_name, list[DiscTitle]
    progress_updated = Signal(int, str)
    cancelled = Signal()
    log_line = Signal(str)
    error_occurred = Signal(str)
    decryption_warning_detected = Signal(str)  # disc_spec

    def __init__(
        self,
        makemkv_exe: str,
        disc_spec: str,
        directio: bool = False,
        device_path: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.makemkv_exe = makemkv_exe
        self.disc_spec = disc_spec
        self.directio = directio
        self.device_path = device_path
        self.cancel_event = threading.Event()
        self._proc: Optional[subprocess.Popen[str]] = None

    def cancel(self) -> None:
        _terminate_worker_proc(self.cancel_event, self._proc)

    def _set_proc(self, proc: Optional[subprocess.Popen[str]]) -> None:
        self._proc = proc

    def _on_progress(self, cur: int, tot: int, max_val: int, status: str) -> None:
        pct = int((tot / max_val) * 100) if max_val > 0 else 0
        self.progress_updated.emit(max(0, min(100, pct)), status or "Scanning disc...")

    def run(self) -> None:
        try:
            cmd = build_scan_disc_cmd(self.makemkv_exe, self.disc_spec, directio=self.directio)
            self.log_line.emit(f"Running: {' '.join(cmd)}")
            abort_reasons: list[str] = []
            rc, out = run_makemkv_command(
                cmd,
                log_callback=self.log_line.emit,
                progress_callback=self._on_progress,
                cancel_event=self.cancel_event,
                process_callback=self._set_proc,
                expected_disc_spec=self.disc_spec,
                expected_device_path=self.device_path,
                stall_timeout_seconds=120.0,
                abort_reason_out=abort_reasons,
                startup_lock=MAKEMKV_STARTUP_LOCK,
                decryption_warning_callback=lambda: self.decryption_warning_detected.emit(self.disc_spec),
            )
            if self.cancel_event.is_set() or rc == -1:
                self.cancelled.emit()
                return
            if rc == -2 and abort_reasons:
                self.error_occurred.emit(abort_reasons[0])
                return
            disc_name, titles = parse_disc_info(out)
            if rc != 0 and not titles:
                if has_on_the_fly_decryption_warning(out):
                    self.error_occurred.emit(
                        f"XREVEAL_CONFLICT:MakeMKV detected on-the-fly decryption software (e.g. Xreveal / AnyDVD) "
                        f"and exited with code {rc} while opening the disc."
                    )
                    return
                self.error_occurred.emit(f"Disc scan failed (exit code {rc}). Check log console.")
                return
            self.disc_scanned.emit(disc_name, titles)
        except Exception as exc:
            self.error_occurred.emit(str(exc))


class MkvInspectWorker(QThread):
    """Inspects an existing MKV file using mkvmerge -J + mkvextract chapters."""

    inspected = Signal(object)  # MkvInspection
    error_occurred = Signal(str)

    def __init__(self, mkvmerge_exe: str, mkv_path: str, parent=None) -> None:
        super().__init__(parent)
        self.mkvmerge_exe = mkvmerge_exe
        self.mkv_path = mkv_path
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            if self._cancel_event.is_set():
                return
            info = inspect_mkv(self.mkvmerge_exe, self.mkv_path)
            if self._cancel_event.is_set():
                return
            self.inspected.emit(info)
        except Exception as exc:
            if not self._cancel_event.is_set():
                self.error_occurred.emit(str(exc))


class MultiMkvInspectWorker(QThread):
    """Inspects multiple existing MKV files sequentially for multi-part movie joining."""

    inspected = Signal(list)  # list[MkvInspection]
    progress_text = Signal(str)
    error_occurred = Signal(str)

    def __init__(self, mkvmerge_exe: str, mkv_paths: list[str], parent=None) -> None:
        super().__init__(parent)
        self.mkvmerge_exe = mkvmerge_exe
        self.mkv_paths = list(mkv_paths)
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            results: list[MkvInspection] = []
            total = len(self.mkv_paths)
            for idx, mkv_path in enumerate(self.mkv_paths, start=1):
                if self._cancel_event.is_set():
                    return
                self.progress_text.emit(f"Inspecting part {idx}/{total}: {Path(mkv_path).name}...")
                results.append(inspect_mkv(self.mkvmerge_exe, mkv_path))
            if self._cancel_event.is_set():
                return
            self.inspected.emit(results)
        except Exception as exc:
            if not self._cancel_event.is_set():
                self.error_occurred.emit(str(exc))


class MetadataLookupWorker(QThread):
    """Background worker for TV show search, season episode fetch, and Movie IMDb lookup."""

    shows_found = Signal(list)
    episodes_fetched = Signal(object)
    movies_found = Signal(list)
    error_occurred = Signal(str)

    def __init__(
        self,
        action: str,  # "search_tv" | "fetch_episodes" | "search_movie"
        provider: str,
        query: str = "",
        show_id: str = "",
        season: int = 1,
        tmdb_key: str = "",
        tvdb_key: str = "",
        tvdb_pin: str = "",
        omdb_key: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.action = action
        self.provider = provider
        self.query = query
        self.show_id = show_id
        self.season = season
        self.tmdb_key = tmdb_key
        self.tvdb_key = tvdb_key
        self.tvdb_pin = tvdb_pin
        self.omdb_key = omdb_key

    def run(self) -> None:
        try:
            if self.action == "search_tv":
                res = search_tv_shows(
                    self.provider,
                    self.query,
                    tmdb_api_key=self.tmdb_key,
                    tvdb_api_key=self.tvdb_key,
                    tvdb_pin=self.tvdb_pin,
                    omdb_api_key=self.omdb_key,
                )
                self.shows_found.emit(res)
            elif self.action == "fetch_episodes":
                eps = fetch_season_episodes(
                    self.provider,
                    self.show_id,
                    self.season,
                    tmdb_api_key=self.tmdb_key,
                    tvdb_api_key=self.tvdb_key,
                    tvdb_pin=self.tvdb_pin,
                    omdb_api_key=self.omdb_key,
                )
                self.episodes_fetched.emit(eps)
            elif self.action == "search_movie":
                # Prefer IMDb free suggestion endpoint; enrich/fallback via OMDb or TMDB if configured
                movies = search_imdb_movies(self.query)
                if not movies and self.omdb_key.strip():
                    movies = search_omdb_movies(self.query, self.omdb_key)
                if not movies and self.tmdb_key.strip():
                    tmdb_movies = search_tmdb_movies(self.query, self.tmdb_key)
                    enriched = []
                    for mv in tmdb_movies[:5]:
                        imdb = fetch_tmdb_movie_imdb_id(mv.tmdb_id, self.tmdb_key) if mv.tmdb_id else ""
                        enriched.append(
                            type(mv)(
                                title=mv.title,
                                year=mv.year,
                                imdb_id=imdb,
                                source="TMDB",
                                tmdb_id=mv.tmdb_id,
                            )
                        )
                    movies = enriched
                self.movies_found.emit(movies)
        except Exception as exc:
            self.error_occurred.emit(str(exc))


# ------------------------------------------------------------------ Multi-Drive Rip Worker


class DriveRipWorker(QThread):
    """Rips all queued titles from a single optical drive, handing each finished MKV to the post-processing queue."""

    log_line = Signal(str)
    drive_progress = Signal(str, int, str)  # disc_spec, pct, status_text
    item_ready = Signal(object)  # PostProcessItem
    direct_completed = Signal(object)  # TitleOutcome (for Direct Rip skipping mkvmerge)
    rip_failed = Signal(object)  # TitleOutcome
    drive_finished = Signal(str, bool)  # disc_spec, was_cancelled
    drive_aborted = Signal(str, str)  # disc_spec, error_message
    decryption_warning_detected = Signal(str)  # disc_spec
    drives_remapped = Signal(list)  # list[OpticalDrive]
    queue_changed = Signal()

    def __init__(
        self,
        batch: DiscRipBatch,
        safe_drive_gate: Optional[threading.Lock] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.batch = batch
        self._safe_drive_gate = safe_drive_gate
        self.was_ejected: bool = False
        self.last_abort_error: str = ""
        self.cancel_event = threading.Event()
        self._skip_current_event = threading.Event()
        self._title_stop_event = threading.Event()
        self._proc_lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen[str]] = None
        self._queue_lock = threading.Lock()
        self._pending_jobs: list[ModeAJob] = list(batch.jobs)
        self._active_job: Optional[ModeAJob] = None

    def _set_proc(self, proc: Optional[subprocess.Popen[str]]) -> None:
        with self._proc_lock:
            self._active_proc = proc

    def cancel(self) -> None:
        with self._proc_lock:
            proc = self._active_proc
            self._title_stop_event.set()
        _terminate_worker_proc(self.cancel_event, proc)

    def skip_current_title(self) -> bool:
        """Abort only the currently ripping title and continue with the remaining titles on the disc."""
        with self._queue_lock:
            if self._active_job is None:
                return False
            title_id = self._active_job.title.title_id
        self.log_line.emit(f"[ui] Skipping active rip Title {title_id} on {self.batch.disc_spec}...")
        with self._proc_lock:
            proc = self._active_proc
            self._skip_current_event.set()
            self._title_stop_event.set()
        if proc is not None:
            terminate_process_tree(proc)
        return True

    def skip_pending_title(self, title_id: int) -> bool:
        """Remove a waiting title from this drive's remaining rip batch."""
        removed = False
        with self._queue_lock:
            for idx, job in enumerate(self._pending_jobs):
                if job.title.title_id == title_id:
                    del self._pending_jobs[idx]
                    removed = True
                    break
        if removed:
            self.log_line.emit(f"[ui] Removed waiting Title {title_id} from {self.batch.disc_spec} rip queue.")
            self.queue_changed.emit()
        return removed

    def snapshot_jobs(self) -> tuple[Optional[ModeAJob], list[ModeAJob]]:
        with self._queue_lock:
            return self._active_job, list(self._pending_jobs)

    def run(self) -> None:
        b = self.batch
        succeeded_count = 0
        aborted_disc_error = False
        try:
            succeeded_count, aborted_disc_error = self._run_batch()
        except Exception as exc:
            aborted_disc_error = True
            self.log_line.emit(f"[ERROR:{b.disc_spec}] Rip worker crashed unexpectedly: {exc}")
        finally:
            with self._queue_lock:
                self._active_job = None
                self._pending_jobs.clear()
            self.queue_changed.emit()

            if not self.cancel_event.is_set() and not aborted_disc_error and succeeded_count > 0 and b.auto_eject and b.device_path:
                self.was_ejected = True
                ejected = eject_optical_drive(b.device_path)
                if ejected:
                    self.log_line.emit(f"[eject] Ejected optical drive {b.device_path} ({b.disc_spec}).")
                else:
                    self.log_line.emit(f"[eject] Auto-eject attempted for {b.device_path} ({b.disc_spec}).")
            elif b.auto_eject and not self.cancel_event.is_set() and succeeded_count == 0:
                self.log_line.emit(f"[eject] Skipped auto-eject on {b.disc_spec} because 0 titles succeeded.")

            self.drive_finished.emit(b.disc_spec, self.cancel_event.is_set() or aborted_disc_error)

    def _run_batch(self) -> tuple[int, bool]:
        b = self.batch
        stamp = int(time.time())
        drive_tag = b.disc_spec.replace(":", "_")
        completed_count = 0
        succeeded_count = 0
        aborted_disc_error = False
        effective_disc_spec = b.disc_spec
        gate_held = False

        if self._safe_drive_gate is not None:
            if not self._safe_drive_gate.acquire(blocking=False):
                self.log_line.emit(f"[queue:{b.disc_spec}] Waiting for active drive to finish (Safe Single-Drive Mode)...")
                self.drive_progress.emit(b.disc_spec, 0, "Waiting for other drive (Safe Single-Drive Mode)...")
                while not self._safe_drive_gate.acquire(timeout=0.25):
                    if self.cancel_event.is_set():
                        return 0, False
            gate_held = True

        try:
            while True:
                if self.cancel_event.is_set():
                    break
                with self._queue_lock:
                    if not self._pending_jobs:
                        self._active_job = None
                        break
                    job = self._pending_jobs.pop(0)
                    self._active_job = job
                    remaining_after = len(self._pending_jobs)
                self._skip_current_event.clear()
                self._title_stop_event.clear()
                self.queue_changed.emit()

                completed_count += 1
                total_now = completed_count + remaining_after
                t = job.title
                title_label = f"[{b.disc_spec}] Title {t.title_id} ({t.duration_str})"
                direct_dest = b.extras_output_dir if job.role == "Extra" else b.main_output_dir
                if b.direct_rip:
                    stage_dir = direct_dest / f"_animemkv_direct_{stamp}_{drive_tag}_t{t.title_id}"
                    rip_dir = stage_dir
                else:
                    stage_dir = b.staging_dir / f"run_{stamp}_{drive_tag}_t{t.title_id}"
                    rip_dir = stage_dir / "rip"

                try:
                    rip_dir.mkdir(parents=True, exist_ok=True)
                    write_staging_job_meta(stage_dir, b, job)
                    effective_mmcp = b.makemkv_profile_path.strip()
                    if not effective_mmcp and b.profile.subtitle_mode in ("keep_all", "keep_all_matching"):
                        effective_mmcp = str(write_auto_makemkv_profile(stage_dir / "ripdeck_auto.mmcp.xml"))
                        self.log_line.emit(
                            f"[makemkv:{b.disc_spec}] Using auto MakeMKV profile (all languages, exclude forced-only subtitle tracks)."
                        )

                    def on_prog(cur: int, tot: int, max_val: int, status: str) -> None:
                        pct = int((tot / max_val) * 100) if max_val > 0 else 0
                        msg = f"Ripping {completed_count}/{total_now}: {status or f'Title {t.title_id}'}"
                        self.drive_progress.emit(b.disc_spec, max(0, min(100, pct)), msg)

                    swap_retried = False
                    while True:
                        self.drive_progress.emit(b.disc_spec, 0, f"Ripping {completed_count}/{total_now}: Title {t.title_id}...")
                        cmd = build_rip_cmd(
                            b.makemkv_exe,
                            effective_disc_spec,
                            t.title_id,
                            rip_dir,
                            effective_mmcp,
                            directio=b.makemkv_directio,
                        )
                        self.log_line.emit(f"[makemkv:{b.disc_spec}] {' '.join(cmd)}")

                        abort_reasons: list[str] = []
                        rc, out = run_makemkv_command(
                            cmd,
                            log_callback=self.log_line.emit,
                            progress_callback=on_prog,
                            cancel_event=self._title_stop_event,
                            process_callback=self._set_proc,
                            expected_disc_spec=effective_disc_spec,
                            expected_device_path=b.device_path,
                            stall_timeout_seconds=180.0,
                            abort_reason_out=abort_reasons,
                            startup_lock=MAKEMKV_STARTUP_LOCK,
                            decryption_warning_callback=lambda: self.decryption_warning_detected.emit(b.disc_spec),
                        )

                        if (
                            rc == -2
                            and abort_reasons
                            and "switched from " in abort_reasons[0]
                            and b.device_path
                            and not swap_retried
                            and not self.cancel_event.is_set()
                            and not self._skip_current_event.is_set()
                        ):
                            live_drives = parse_drives(out)
                            new_spec = find_drive_spec_for_device(live_drives, b.device_path)
                            if not new_spec or new_spec == effective_disc_spec:
                                new_spec, live_drives = resolve_drive_spec_by_device_path(
                                    b.makemkv_exe,
                                    b.device_path,
                                    fallback_disc_spec="",
                                    log_callback=self.log_line.emit,
                                    cancel_event=self._title_stop_event,
                                    process_callback=self._set_proc,
                                    startup_lock=MAKEMKV_STARTUP_LOCK,
                                )
                            if new_spec and new_spec != effective_disc_spec:
                                self.log_line.emit(
                                    f"[recover:{b.disc_spec}] Drive {b.device_path} re-enumerated from "
                                    f"{effective_disc_spec} -> {new_spec} after USB reconnect; "
                                    f"retrying Title {t.title_id} on {new_spec}..."
                                )
                                effective_disc_spec = new_spec
                                if live_drives:
                                    self.drives_remapped.emit(live_drives)
                                for leftover in list(rip_dir.glob("*")):
                                    if leftover.is_file():
                                        try:
                                            leftover.unlink(missing_ok=True)
                                        except OSError:
                                            pass
                                swap_retried = True
                                continue
                        break

                    if self._skip_current_event.is_set() and not self.cancel_event.is_set():
                        shutil.rmtree(stage_dir, ignore_errors=True)
                        self.rip_failed.emit(
                            TitleOutcome(
                                title_label=title_label,
                                intended_episodes=job.extra_name if job.role == "Extra" else f"S{b.season:02d}E{job.assigned_start_episode:02d}",
                                status="skipped",
                                error_message="Skipped by user during rip.",
                                finished_at=datetime.now().strftime("%H:%M:%S"),
                                series_title=b.series_title,
                                is_extra=job.role == "Extra",
                                compress=job.compress,
                            )
                        )
                        continue

                    if self.cancel_event.is_set() or rc == -1:
                        self.rip_failed.emit(
                            TitleOutcome(
                                title_label=title_label,
                                intended_episodes=f"S{b.season:02d}E{job.assigned_start_episode:02d}",
                                status="cancelled",
                                error_message="Rip cancelled by user.",
                                finished_at=datetime.now().strftime("%H:%M:%S"),
                                series_title=b.series_title,
                                is_extra=job.role == "Extra",
                                compress=job.compress,
                            )
                        )
                        break

                    if rc == -2 and abort_reasons:
                        shutil.rmtree(stage_dir, ignore_errors=True)
                        err_msg = abort_reasons[0]
                        self.last_abort_error = err_msg
                        self.log_line.emit(f"[ERROR:{b.disc_spec}] {err_msg}")
                        self.drive_progress.emit(b.disc_spec, 0, f"Aborted: {err_msg[:90]}")
                        self.drive_aborted.emit(b.disc_spec, err_msg)
                        self.rip_failed.emit(
                            TitleOutcome(
                                title_label=title_label,
                                intended_episodes=job.extra_name if job.role == "Extra" else f"S{b.season:02d}E{job.assigned_start_episode:02d}",
                                status="failed",
                                error_message=err_msg,
                                finished_at=datetime.now().strftime("%H:%M:%S"),
                                series_title=b.series_title,
                                is_extra=job.role == "Extra",
                                compress=job.compress,
                            )
                        )
                        aborted_disc_error = True
                        break

                    if rc != 0:
                        if has_on_the_fly_decryption_warning(out):
                            shutil.rmtree(stage_dir, ignore_errors=True)
                            err_msg = (
                                f"MakeMKV detected on-the-fly decryption software (e.g. Xreveal / AnyDVD) and crashed "
                                f"(exit code {rc}) — pause Xreveal for {b.disc_spec} and retry."
                            )
                            self.last_abort_error = err_msg
                            self.log_line.emit(f"[ERROR:{b.disc_spec}] {err_msg}")
                            self.drive_aborted.emit(b.disc_spec, err_msg)
                            self.rip_failed.emit(
                                TitleOutcome(
                                    title_label=title_label,
                                    intended_episodes=job.extra_name if job.role == "Extra" else f"S{b.season:02d}E{job.assigned_start_episode:02d}",
                                    status="failed",
                                    error_message=err_msg,
                                    finished_at=datetime.now().strftime("%H:%M:%S"),
                                    series_title=b.series_title,
                                    is_extra=job.role == "Extra",
                                    compress=job.compress,
                                )
                            )
                            aborted_disc_error = True
                            break
                        if "Failed to open disc" in out or "MSG:5010," in out:
                            shutil.rmtree(stage_dir, ignore_errors=True)
                            err_msg = "MakeMKV failed to open disc (drive not ready or disc locked) — aborted remaining titles."
                            self.last_abort_error = err_msg
                            self.log_line.emit(f"[ERROR:{b.disc_spec}] {err_msg}")
                            self.drive_aborted.emit(b.disc_spec, err_msg)
                            self.rip_failed.emit(
                                TitleOutcome(
                                    title_label=title_label,
                                    intended_episodes=job.extra_name if job.role == "Extra" else f"S{b.season:02d}E{job.assigned_start_episode:02d}",
                                    status="failed",
                                    error_message=err_msg,
                                    finished_at=datetime.now().strftime("%H:%M:%S"),
                                    series_title=b.series_title,
                                    is_extra=job.role == "Extra",
                                    compress=job.compress,
                                )
                            )
                            aborted_disc_error = True
                            break
                        raise RuntimeError(f"makemkvcon64 exited with code {rc}.")

                    ripped_files = sorted(rip_dir.glob("*.mkv"))
                    if not ripped_files:
                        detail = (
                            extract_makemkv_failure_summary(out)
                            or f"MakeMKV finished without producing an MKV in {rip_dir}."
                        )
                        shutil.rmtree(stage_dir, ignore_errors=True)
                        self.last_abort_error = detail
                        self.log_line.emit(f"[ERROR:{b.disc_spec}] {title_label} rip failed: {detail}")
                        self.drive_progress.emit(b.disc_spec, 0, f"Failed: {detail[:90]}")
                        self.drive_aborted.emit(b.disc_spec, f"{title_label}: {detail}")
                        self.rip_failed.emit(
                            TitleOutcome(
                                title_label=title_label,
                                intended_episodes=job.extra_name if job.role == "Extra" else f"S{b.season:02d}E{job.assigned_start_episode:02d}",
                                status="failed",
                                error_message=detail,
                                finished_at=datetime.now().strftime("%H:%M:%S"),
                                series_title=b.series_title,
                                is_extra=job.role == "Extra",
                                compress=job.compress,
                            )
                        )
                        if remaining_after == 0 and succeeded_count == 0:
                            aborted_disc_error = True
                        continue
                    ripped_mkv = ripped_files[0]

                    discovery = DiscPlaylistDiscovery()
                    playlist_dir = resolve_bdmv_playlist_dir(b.device_path)
                    if playlist_dir is not None and t.source_file:
                        discovery = discover_disc_playlist_splits(playlist_dir, t.source_file)
                        if discovery.notes:
                            self.log_line.emit(f"[mpls:{b.disc_spec}] {discovery.notes}")
                        elif discovery.playitem_durations_ns:
                            self.log_line.emit(
                                f"[mpls:{b.disc_spec}] Read {len(discovery.playitem_durations_ns)} PlayItem timings from {t.source_file}."
                            )
                    playitem_durs = list(discovery.playitem_durations_ns)

                    if b.direct_rip:
                        is_extra = job.role == "Extra"
                        is_movie = b.is_movie_library and not is_extra
                        if is_extra:
                            produced = collect_and_rename_extra_output(
                                temp_mux_dir=rip_dir,
                                base_stem=ripped_mkv.stem,
                                output_dir=b.extras_output_dir,
                                extra_type=job.extra_type,
                                extra_name=job.extra_name or f"Extra Title {t.title_id}",
                            )
                            intended = str(format_extra_relative_path(job.extra_type, job.extra_name or f"Extra Title {t.title_id}"))
                        elif is_movie or job.role == "Feature Film":
                            produced = collect_and_rename_movie_output(
                                temp_mux_dir=rip_dir,
                                base_stem=ripped_mkv.stem,
                                output_dir=b.main_output_dir,
                                movie_title=b.series_title,
                                year=b.movie_year,
                                imdb_id=b.imdb_id,
                                media_server=b.media_server,
                            )
                            intended = produced[0].stem if produced else b.series_title
                        else:
                            produced = collect_and_rename_outputs(
                                temp_mux_dir=rip_dir,
                                base_stem=ripped_mkv.stem,
                                output_dir=b.main_output_dir,
                                series_title=b.series_title,
                                season=b.season,
                                start_episode=job.assigned_start_episode,
                                episode_titles=b.episode_titles,
                            )
                            intended = f"S{b.season:02d}E{job.assigned_start_episode:02d}"
                        if produced and len(playitem_durs) >= 2:
                            sidecar_p = write_split_sidecar(
                                produced[0],
                                source_playlist=discovery.source_playlist or t.source_file,
                                discovery_method=discovery.discovery_method,
                                playitem_durations_ns=playitem_durs,
                                sibling_playlists=discovery.sibling_playlists,
                                notes=discovery.notes,
                            )
                            if sidecar_p is not None:
                                self.log_line.emit(f"[mpls:{b.disc_spec}] Saved playlist split sidecar -> {sidecar_p.name}")
                        shutil.rmtree(stage_dir, ignore_errors=True)
                        succeeded_count += 1
                        self.drive_progress.emit(b.disc_spec, 100, f"Direct-ripped Title {t.title_id} -> {produced[0].name}")
                        self.direct_completed.emit(
                            TitleOutcome(
                                title_label=title_label,
                                intended_episodes=intended,
                                status="succeeded",
                                output_files=[str(p) for p in produced],
                                finished_at=datetime.now().strftime("%H:%M:%S"),
                                series_title=b.series_title,
                                is_extra=is_extra,
                                source_mode="disc",
                                compress=job.compress,
                            )
                        )
                        continue

                    if playitem_durs:
                        write_staging_job_meta(stage_dir, b, job, playlist_discovery=discovery)
                        write_split_sidecar(
                            ripped_mkv,
                            source_playlist=discovery.source_playlist or t.source_file,
                            discovery_method=discovery.discovery_method,
                            playitem_durations_ns=playitem_durs,
                            sibling_playlists=discovery.sibling_playlists,
                            notes=discovery.notes,
                        )

                    self.drive_progress.emit(b.disc_spec, 100, f"Queued Title {t.title_id} for post-processing.")
                    item = PostProcessItem(
                        item_id=f"{b.batch_id}_t{t.title_id}",
                        batch_id=b.batch_id,
                        mode="disc",
                        source_mkv=ripped_mkv,
                        staging_dir_to_clean=stage_dir,
                        title_label=title_label,
                        role=job.role,
                        extra_type=job.extra_type,
                        extra_name=job.extra_name or f"Extra Title {t.title_id}",
                        library_mode=b.library_mode,
                        media_server=b.media_server,
                        series_title=b.series_title,
                        season=b.season,
                        assigned_start_episode=job.assigned_start_episode,
                        movie_year=b.movie_year,
                        imdb_id=b.imdb_id,
                        episode_titles=dict(b.episode_titles),
                        main_output_dir=b.main_output_dir,
                        extras_output_dir=b.extras_output_dir,
                        profile=b.profile,
                        keep_signs_and_songs=b.keep_signs_and_songs,
                        force_manual_review=b.force_manual_review,
                        pause_chapters_on_multi=b.pause_chapters_on_multi,
                        convert_pcm_to_flac=b.convert_pcm_to_flac,
                        mkvmerge_exe=b.mkvmerge_exe,
                        ffmpeg_exe=b.ffmpeg_exe,
                        playitem_durations_ns=playitem_durs,
                        disc_spec=b.disc_spec,
                        device_path=b.device_path,
                        library_kind=b.library_kind,
                        compress=job.compress,
                        handbrake_exe=b.handbrake_exe,
                    )
                    succeeded_count += 1
                    self.item_ready.emit(item)
                except Exception as exc:
                    self.log_line.emit(f"[ERROR:{b.disc_spec}] {title_label} rip failed: {exc}")
                    self.rip_failed.emit(
                        TitleOutcome(
                            title_label=title_label,
                            intended_episodes=job.extra_name if job.role == "Extra" else f"S{b.season:02d}E{job.assigned_start_episode:02d}",
                            status="failed",
                            error_message=str(exc),
                            finished_at=datetime.now().strftime("%H:%M:%S"),
                            series_title=b.series_title,
                            is_extra=job.role == "Extra",
                            compress=job.compress,
                        )
                    )
                    continue
        finally:
            if gate_held and self._safe_drive_gate is not None:
                self._safe_drive_gate.release()

        return succeeded_count, aborted_disc_error


# ------------------------------------------------------------------ Sequential Post-Processing Queue Worker


class PostProcessQueueWorker(QThread):
    """Single sequential worker processing finished disc rips and Mode B files without stalling optical drives."""

    log_line = Signal(str)
    status_changed = Signal(str)
    progress_changed = Signal(int)
    queue_size_changed = Signal(int)
    jobs_changed = Signal()
    review_requested = Signal(
        object,  # MkvInspection
        object,  # list[TrackInfo]
        list,    # list[int] suggested split chapters
        list,    # list[str] review reasons
        str,     # title label
        int,     # target start episode
        object,  # PostProcessItem context
    )
    item_finished = Signal(object)  # TitleOutcome

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._cond = threading.Condition()
        self._pending: deque[Optional[PostProcessItem]] = deque()
        self._active_item: Optional[PostProcessItem] = None
        self._active_stage: str = ""
        self._stop_event = threading.Event()
        self._cancel_current_event = threading.Event()
        self._proc_lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen[str]] = None

        self._review_event = threading.Event()
        self._review_action: str = "approve"
        self._approved_tracks: list[TrackInfo] = []
        self._approved_splits: list[int] = []
        self._approved_trim_end: Optional[int] = None
        self._apply_review_to_rest: bool = False
        self._approved_series_title: Optional[str] = None
        self._approved_season: Optional[int] = None
        self._approved_start_episode: Optional[int] = None
        self._approved_update_batch_numbering: bool = True

        self._batch_baselines: dict[str, tuple] = {}
        self._batch_ep_cursors: dict[str, int] = {}
        self._batch_naming_overrides: dict[str, tuple[str, int]] = {}
        self._batch_track_overrides: dict[str, tuple[tuple, list[dict]]] = {}

    def _set_active_proc(self, proc: Optional[subprocess.Popen[str]]) -> None:
        with self._proc_lock:
            self._active_proc = proc

    def enqueue(self, item: PostProcessItem) -> None:
        with self._cond:
            self._pending.append(item)
            q_len = sum(1 for x in self._pending if x is not None)
            self._cond.notify_all()
        self.queue_size_changed.emit(q_len)
        self.jobs_changed.emit()

    def pending_count(self) -> int:
        with self._cond:
            return sum(1 for x in self._pending if x is not None)

    def is_busy(self) -> bool:
        with self._cond:
            return (self._active_item is not None) or any(x is not None for x in self._pending)

    def snapshot_queue(self) -> tuple[Optional[PostProcessItem], list[PostProcessItem], str]:
        with self._cond:
            waiting = [x for x in self._pending if x is not None]
            return self._active_item, waiting, self._active_stage

    def remove_pending_item(self, item_id: str) -> bool:
        removed = False
        with self._cond:
            new_q: deque[Optional[PostProcessItem]] = deque()
            for x in self._pending:
                if x is not None and x.item_id == item_id and not removed:
                    removed = True
                    continue
                new_q.append(x)
            self._pending = new_q
            q_len = sum(1 for x in self._pending if x is not None)
        if removed:
            self.queue_size_changed.emit(q_len)
            self.jobs_changed.emit()
        return removed

    def submit_review(
        self,
        tracks: list[TrackInfo],
        split_chapters: list[int],
        apply_to_rest_of_disc: bool = False,
        trim_end_chapter: Optional[int] = None,
        series_title: Optional[str] = None,
        season: Optional[int] = None,
        start_episode: Optional[int] = None,
        update_batch_numbering: bool = True,
    ) -> None:
        self._approved_tracks = tracks
        self._approved_splits = split_chapters
        self._approved_trim_end = trim_end_chapter
        self._apply_review_to_rest = bool(apply_to_rest_of_disc)
        self._approved_series_title = series_title.strip() if series_title and series_title.strip() else None
        self._approved_season = int(season) if season is not None else None
        self._approved_start_episode = int(start_episode) if start_episode is not None else None
        self._approved_update_batch_numbering = bool(update_batch_numbering)
        self._review_action = "approve"
        self._review_event.set()

    def set_batch_episode_cursor(self, batch_id: str, next_episode: int) -> None:
        """Override the next episode number for a running/queued disc batch."""
        with self._cond:
            self._batch_ep_cursors[batch_id] = max(0, int(next_episode))

    def skip_current(self) -> None:
        self._review_action = "skip"
        self._review_event.set()

    def cancel_all(self) -> None:
        """Cancel currently running post-process job and drain queued items."""
        self._cancel_current_event.set()
        self._review_action = "cancel"
        self._review_event.set()
        with self._proc_lock:
            proc = self._active_proc
        terminate_process_tree(proc)
        with self._cond:
            self._pending.clear()
            self._cond.notify_all()
        self.queue_size_changed.emit(0)
        self.jobs_changed.emit()

    def shutdown(self) -> None:
        self._stop_event.set()
        self.cancel_all()
        with self._cond:
            self._pending.append(None)
            self._cond.notify_all()

    def _job_log(self, item: PostProcessItem, line: str) -> None:
        self.log_line.emit(f"[{item.short_job_tag}] {line}")

    def _set_stage(self, item: PostProcessItem, stage_msg: str) -> None:
        with self._cond:
            self._active_stage = stage_msg
        self.status_changed.emit(f"{item.target_summary}: {stage_msg}")

    def _convert_pcm_tracks(
        self,
        item: PostProcessItem,
        all_tracks: list[TrackInfo],
        final_tracks: list[TrackInfo],
        flac_dir: Path,
        duration_ns: int,
    ) -> Optional[dict[int, Path]]:
        if not item.convert_pcm_to_flac or not has_kept_pcm_audio(final_tracks):
            return {}
        if not item.ffmpeg_exe or not Path(item.ffmpeg_exe).is_file():
            raise RuntimeError(
                f"PCM->FLAC enabled, but ffmpeg.exe was not found at: {item.ffmpeg_exe or '(unset)'}"
            )
        flac_dir.mkdir(parents=True, exist_ok=True)
        replacements: dict[int, Path] = {}
        pcm_tracks = [t for t in final_tracks if t.keep and is_pcm_audio(t)]
        for i, tr in enumerate(pcm_tracks, start=1):
            if self._cancel_current_event.is_set():
                return None
            audio_ord = get_audio_ordinal(all_tracks, tr.track_id)
            out_flac = flac_dir / f"track_{tr.track_id}.mka"
            self._set_stage(item, f"Converting PCM track {tr.track_id} -> FLAC ({i}/{len(pcm_tracks)})...")
            self.progress_changed.emit(0)
            ff_cmd = build_ffmpeg_pcm_to_flac_cmd(item.ffmpeg_exe, item.source_mkv, out_flac, audio_ord)
            self._job_log(item, f"[ffmpeg] {' '.join(ff_cmd)}")
            rc, out = run_ffmpeg_command(
                ff_cmd,
                total_duration_ns=duration_ns,
                log_callback=lambda l, it=item: self._job_log(it, l),
                progress_callback=self.progress_changed.emit,
                cancel_event=self._cancel_current_event,
                process_callback=self._set_active_proc,
            )
            if self._cancel_current_event.is_set() or rc == -1:
                return None
            if rc != 0 or not out_flac.is_file():
                raise RuntimeError(f"ffmpeg PCM->FLAC failed on track {tr.track_id} (exit {rc}).\n{out[-300:]}")
            replacements[tr.track_id] = out_flac
        return replacements

    def run(self) -> None:
        while not self._stop_event.is_set():
            with self._cond:
                while not self._pending:
                    self._cond.wait()
                item = self._pending.popleft()
                if item is None:
                    self._active_item = None
                    self._active_stage = ""
                    break
                self._active_item = item
                self._active_stage = "Starting..."
                q_len = sum(1 for x in self._pending if x is not None)

            self._cancel_current_event.clear()
            self.queue_size_changed.emit(q_len)
            self.jobs_changed.emit()
            try:
                outcome = self._process_one(item)
                self.item_finished.emit(outcome)
            except Exception as exc:
                self._job_log(item, f"[ERROR] Unhandled post-process worker error: {exc}")
                self.item_finished.emit(
                    TitleOutcome(
                        title_label=item.title_label,
                        intended_episodes=item.target_summary,
                        status="failed",
                        error_message=str(exc),
                        staging_mkv_path=str(item.source_mkv),
                        finished_at=datetime.now().strftime("%H:%M:%S"),
                        series_title=item.series_title,
                        is_extra=item.role == "Extra",
                        source_mode=item.mode,
                        compress=item.compress,
                    )
                )
            finally:
                with self._cond:
                    self._active_item = None
                    self._active_stage = ""
                    empty_now = not any(x is not None for x in self._pending)
                    q_len_after = sum(1 for x in self._pending if x is not None)
                self.queue_size_changed.emit(q_len_after)
                self.jobs_changed.emit()
                if empty_now:
                    self.status_changed.emit("Post-processing queue idle.")

    def _process_one(self, item: PostProcessItem) -> TitleOutcome:
        is_join = len(item.join_source_mkvs) >= 2
        is_extra = (item.role == "Extra") and not is_join
        is_movie = (item.is_movie_library or is_join) and not is_extra
        with self._cond:
            batch_naming = self._batch_naming_overrides.get(item.batch_id)
            batch_ep_cursor = self._batch_ep_cursors.get(item.batch_id)
        if batch_naming and not is_extra and not is_movie:
            item.series_title, item.season = batch_naming
        ep_start = (
            batch_ep_cursor
            if (not is_extra and not is_movie and batch_ep_cursor is not None)
            else item.assigned_start_episode
        )

        dest_dir: Path = item.main_output_dir
        temp_base_stem = f"_animemkv_tmp_{int(time.time())}"
        ts_ms = int(time.time() * 1000)
        if item.staging_dir_to_clean:
            flac_dir = item.staging_dir_to_clean / "flac"
        elif item.temp_work_root:
            flac_dir = item.temp_work_root / f"_animemkv_tmp_flac_{ts_ms}"
        else:
            flac_dir = Path(tempfile.gettempdir()) / f"_animemkv_tmp_flac_{ts_ms}"
        ep_label = item.extra_name if is_extra else (item.series_title if is_movie else f"S{item.season:02d}E{ep_start:02d}")

        def _done_outcome(
            status: str,
            intended: str = ep_label,
            output_files: Optional[list[str]] = None,
            error_message: str = "",
            staging_mkv_path: str = "",
            staged_encode_pairs: Optional[list[tuple[str, str]]] = None,
            staging_dir_to_clean: str = "",
        ) -> TitleOutcome:
            return TitleOutcome(
                title_label=item.title_label,
                intended_episodes=intended,
                status=status,
                output_files=output_files or [],
                error_message=error_message,
                staging_mkv_path=staging_mkv_path,
                finished_at=datetime.now().strftime("%H:%M:%S"),
                series_title=item.series_title,
                is_extra=is_extra,
                source_mode=item.mode,
                compress=item.compress,
                staged_encode_pairs=staged_encode_pairs or [],
                staging_dir_to_clean=staging_dir_to_clean,
            )

        try:
            self._job_log(item, "[post] Starting post-processing...")
            compress_locally = bool(
                item.compress
                and item.mode == "disc"
                and item.staging_dir_to_clean is not None
                and item.handbrake_exe
                and Path(item.handbrake_exe).is_file()
            )
            local_ready_dir = (item.staging_dir_to_clean / "local_ready") if compress_locally else None
            local_mux_dir = (item.staging_dir_to_clean / "local_mux") if compress_locally else None

            if is_extra:
                ep_label = str(format_extra_relative_path(item.extra_type, item.extra_name))
                final_output_root = item.extras_output_dir
                dest_dir = local_mux_dir if compress_locally else (item.extras_output_dir / format_extra_relative_path(item.extra_type, item.extra_name).parent)
            elif is_movie:
                _, mf = format_movie_folder_and_filename(item.series_title, item.movie_year, item.imdb_id, item.media_server)
                ep_label = mf
                final_output_root = item.main_output_dir
                dest_dir = local_mux_dir if compress_locally else item.main_output_dir
            else:
                ep_label = f"S{item.season:02d}E{ep_start:02d}"
                final_output_root = item.main_output_dir
                dest_dir = local_mux_dir if compress_locally else item.main_output_dir

            dest_dir.mkdir(parents=True, exist_ok=True)
            if local_ready_dir is not None:
                local_ready_dir.mkdir(parents=True, exist_ok=True)

            final_trim_ch: Optional[int] = item.trim_end_chapter
            # 1. Inspect & Triage (Mode A) or use pre-configured (Mode B / Join)
            if is_join:
                final_tracks = [p.part1_track for p in item.join_track_pairs] if item.join_track_pairs else list(item.pre_tracks or [])
                all_tracks = item.pre_all_tracks or final_tracks
                final_splits = []
                duration_ns = sum(i.duration_ns for i in item.join_inspections) or item.pre_duration_ns
            elif item.mode == "mkv" and item.pre_tracks is not None:
                all_tracks = item.pre_all_tracks or item.pre_tracks
                final_tracks = list(item.pre_tracks)
                final_splits = list(item.pre_splits or [])
                duration_ns = item.pre_duration_ns
            else:
                self._set_stage(item, "Inspecting MKV tracks & chapters...")
                inspection = inspect_mkv(item.mkvmerge_exe, item.source_mkv)
                duration_ns = inspection.duration_ns
                all_tracks = inspection.tracks
                for w in inspection.warnings:
                    self._job_log(item, f"[warn] {w}")

                baseline = None if (is_extra or is_movie) else self._batch_baselines.get(item.batch_id)
                triage = triage_tracks(
                    inspection.tracks,
                    profile=item.profile,
                    keep_signs_and_songs=item.keep_signs_and_songs,
                    baseline_signature=baseline,
                    is_extra=is_extra,
                )

                # Check if user previously chose "Apply track choices to remaining matching titles on this disc"
                learned_applied = False
                final_tracks = triage.tracks
                if not is_extra and item.batch_id in self._batch_track_overrides:
                    learned_sig, learned_tmpl = self._batch_track_overrides[item.batch_id]
                    if triage.signature == learned_sig:
                        final_tracks = apply_learned_track_override(inspection.tracks, learned_tmpl)
                        learned_applied = True
                        self._job_log(item, f"[auto] Applied saved disc track selection to {item.title_label}.")

                if not is_extra and not is_movie and item.batch_id not in self._batch_baselines and (not triage.drift_detected or learned_applied):
                    self._batch_baselines[item.batch_id] = triage.signature

                is_multi = (not is_extra) and (not is_movie) and (
                    item.role == "Multi-Episode"
                    or (inspection.duration_ns > MEGA_TITLE_MIN_SECONDS * 1_000_000_000)
                )
                playlist_res = analyze_playlist_splits(
                    inspection.chapters,
                    playitem_durations_ns=item.playitem_durations_ns or None,
                    is_multi_title=is_multi,
                )
                suggested_splits = playlist_res.splits
                if playlist_res.used_mpls:
                    is_multi = True
                if suggested_splits or item.playitem_durations_ns:
                    write_split_sidecar(
                        item.source_mkv,
                        source_playlist=item.title_label,
                        discovery_method="mpls_playitems" if playlist_res.used_mpls else "",
                        playitem_durations_ns=item.playitem_durations_ns,
                        suggested_split_chapters=suggested_splits,
                        chapter_timestamps_ns=[c.start_ns for c in inspection.chapters],
                    )

                review_reasons: list[str] = []
                if playlist_res.audit_reasons:
                    review_reasons.extend(playlist_res.audit_reasons)
                elif is_multi and item.pause_chapters_on_multi:
                    review_reasons.append("Multi-Episode title (BD playlist split) ready for review.")
                if not learned_applied:
                    if item.force_manual_review or item.profile.always_manual_review:
                        review_reasons.append(f"Manual Track Review enabled ({item.profile.name}).")
                    if triage.drift_detected and item.profile.pause_on_drift:
                        review_reasons.extend(triage.drift_reasons)

                final_splits = suggested_splits

                if review_reasons:
                    self._job_log(item, f"[review] Paused in Review Queue: {' ; '.join(review_reasons)}")
                    self._set_stage(item, "Waiting for Review Queue...")
                    self._review_event.clear()
                    self._review_action = "approve"
                    self._approved_trim_end = None
                    self._apply_review_to_rest = False
                    self._approved_series_title = None
                    self._approved_season = None
                    self._approved_start_episode = None
                    self._approved_update_batch_numbering = True
                    self.review_requested.emit(
                        inspection,
                        final_tracks,
                        suggested_splits,
                        review_reasons,
                        item.title_label,
                        ep_start,
                        item,
                    )
                    self._review_event.wait()

                    if self._cancel_current_event.is_set() or self._review_action == "cancel":
                        return _done_outcome(
                            "cancelled",
                            error_message="Cancelled during review.",
                            staging_mkv_path=str(item.source_mkv),
                        )
                    if self._review_action == "skip":
                        self._job_log(item, f"[skip] Skipped {item.title_label}; staging MKV preserved at {item.source_mkv}")
                        return _done_outcome(
                            "skipped",
                            error_message="Skipped by user during review.",
                            staging_mkv_path=str(item.source_mkv),
                        )
                    final_tracks = self._approved_tracks
                    final_splits = self._approved_splits
                    final_trim_ch = self._approved_trim_end
                    self._job_log(
                        item,
                        f"[review] Approved — splits={final_splits or 'none'}, trim_end={final_trim_ch or 'none'}",
                    )
                    if self._approved_series_title:
                        item.series_title = self._approved_series_title
                    if self._approved_season is not None:
                        item.season = self._approved_season
                    if self._approved_start_episode is not None and not is_extra and not is_movie:
                        ep_start = self._approved_start_episode
                        ep_label = f"S{item.season:02d}E{ep_start:02d}"
                    if self._approved_update_batch_numbering and not is_extra and not is_movie:
                        with self._cond:
                            self._batch_naming_overrides[item.batch_id] = (item.series_title, item.season)
                    if self._apply_review_to_rest and not is_extra:
                        tmpl = build_track_override_template(inspection.tracks, final_tracks)
                        self._batch_track_overrides[item.batch_id] = (triage.signature, tmpl)
                        self._batch_baselines[item.batch_id] = triage.signature
                        self._job_log(item, "[auto] Saved approved track layout for remaining matching titles on this disc.")

            # 2. Compute effective splits / join chapter cleanup & run muxing
            if is_join:
                chapters_file: Optional[Path] = None
                if (
                    item.join_clean_chapters
                    and item.join_inspections
                    and any(insp.chapters for insp in item.join_inspections)
                    and not any(insp.chapters_estimated for insp in item.join_inspections)
                ):
                    merged_ch = build_merged_chapters(item.join_inspections, trim_short_end_chapters=True)
                    if merged_ch.chapters:
                        flac_dir.mkdir(parents=True, exist_ok=True)
                        chapters_file = flac_dir / f"{temp_base_stem}_chapters.txt"
                        chapters_file.write_text(format_ogm_chapters_text(merged_ch.chapters), encoding="utf-8")
                        for note in merged_ch.trimmed_notes:
                            self._job_log(item, f"[join-chapters] Trimmed dummy end chapter: {note}")
                        self._job_log(item, f"[join-chapters] Prepared {len(merged_ch.chapters)} renumbered chapters.")

                post_join_flac = bool(item.convert_pcm_to_flac and has_kept_pcm_audio(final_tracks))
                if post_join_flac:
                    if not item.ffmpeg_exe or not Path(item.ffmpeg_exe).is_file():
                        raise RuntimeError(
                            f"PCM->FLAC enabled, but ffmpeg.exe was not found at: {item.ffmpeg_exe or '(unset)'}"
                        )
                    mux_target_dir = flac_dir / "joined_pcm"
                    mux_target_dir.mkdir(parents=True, exist_ok=True)
                else:
                    mux_target_dir = dest_dir

                self._set_stage(
                    item,
                    f"Joining {len(item.join_source_mkvs)} parts before PCM->FLAC..." if post_join_flac else f"Joining {len(item.join_source_mkvs)} parts into {dest_dir.name or dest_dir}...",
                )
                self.progress_changed.emit(0)
                join_out_mkv = mux_target_dir / f"{temp_base_stem}.mkv"
                join_cmd = build_mkvmerge_join_cmd(
                    item.mkvmerge_exe,
                    item.join_source_mkvs,
                    join_out_mkv,
                    item.join_track_pairs,
                    chapters_file=chapters_file,
                )
                self._job_log(item, f"[mkvmerge] {' '.join(join_cmd)}")
                mux_rc, _mux_out = run_mkvmerge_command(
                    join_cmd,
                    log_callback=lambda l, it=item: self._job_log(it, l),
                    progress_callback=self.progress_changed.emit,
                    cancel_event=self._cancel_current_event,
                    process_callback=self._set_active_proc,
                )
                if self._cancel_current_event.is_set() or mux_rc == -1:
                    cleanup_temp_parts(mux_target_dir, temp_base_stem)
                    shutil.rmtree(flac_dir, ignore_errors=True)
                    return _done_outcome(
                        "cancelled",
                        error_message="Cancelled during multi-part join.",
                        staging_mkv_path=str(item.source_mkv),
                    )
                if mux_rc not in (0, 1):
                    raise RuntimeError(f"mkvmerge join exited with code {mux_rc}.")

                if post_join_flac:
                    if not join_out_mkv.is_file():
                        raise FileNotFoundError(f"Joined MKV not produced at {join_out_mkv}")
                    kept_audio = [t for t in final_tracks if t.keep and t.track_type == "audio"]
                    pcm_ords = [idx for idx, tr in enumerate(kept_audio) if is_pcm_audio(tr)]
                    final_joined_mkv = dest_dir / f"{temp_base_stem}.mkv"
                    self._set_stage(item, "Converting joined PCM audio -> FLAC...")
                    self.progress_changed.emit(0)
                    ff_cmd = build_ffmpeg_remux_pcm_to_flac_cmd(item.ffmpeg_exe, join_out_mkv, final_joined_mkv, pcm_ords)
                    self._job_log(item, f"[ffmpeg] {' '.join(ff_cmd)}")
                    rc_ff, out_ff = run_ffmpeg_command(
                        ff_cmd,
                        total_duration_ns=duration_ns,
                        log_callback=lambda l, it=item: self._job_log(it, l),
                        progress_callback=self.progress_changed.emit,
                        cancel_event=self._cancel_current_event,
                        process_callback=self._set_active_proc,
                    )
                    if self._cancel_current_event.is_set() or rc_ff == -1:
                        cleanup_temp_parts(dest_dir, temp_base_stem)
                        shutil.rmtree(flac_dir, ignore_errors=True)
                        return _done_outcome(
                            "cancelled",
                            error_message="Cancelled during joined PCM->FLAC conversion.",
                            staging_mkv_path=str(item.source_mkv),
                        )
                    if rc_ff != 0 or not final_joined_mkv.is_file():
                        raise RuntimeError(f"ffmpeg PCM->FLAC failed on joined MKV (exit {rc_ff}).\n{out_ff[-300:]}")
                    try:
                        join_out_mkv.unlink(missing_ok=True)
                    except OSError:
                        pass
            else:
                # Single-source mux/split (Mode A / Mode B)
                # (MKVToolNix cannot split FLAC tracks, so split PCM locally first, then convert each split part to FLAC!)
                effective_splits, has_trim = combine_splits_with_trim(final_splits, final_trim_ch)
                post_split_flac = bool(
                    effective_splits and item.convert_pcm_to_flac and has_kept_pcm_audio(final_tracks)
                )

                if post_split_flac:
                    if not item.ffmpeg_exe or not Path(item.ffmpeg_exe).is_file():
                        raise RuntimeError(
                            f"PCM->FLAC enabled, but ffmpeg.exe was not found at: {item.ffmpeg_exe or '(unset)'}"
                        )
                    flac_replacements: Optional[dict[int, Path]] = {}
                    mux_target_dir = flac_dir / "split_pcm"
                    mux_target_dir.mkdir(parents=True, exist_ok=True)
                else:
                    flac_replacements = self._convert_pcm_tracks(item, all_tracks, final_tracks, flac_dir, duration_ns)
                    if flac_replacements is None:
                        shutil.rmtree(flac_dir, ignore_errors=True)
                        return _done_outcome(
                            "cancelled",
                            error_message="Cancelled during PCM->FLAC conversion.",
                            staging_mkv_path=str(item.source_mkv),
                        )
                    mux_target_dir = dest_dir

                # 3. Direct-to-destination mkvmerge mux/split (or local PCM split when post-split FLAC is needed)
                self._set_stage(
                    item,
                    "Splitting PCM chapters locally before FLAC..." if post_split_flac else f"Muxing to {dest_dir.name or dest_dir}...",
                )
                self.progress_changed.emit(0)
                mux_cmd = build_mkvmerge_cmd(
                    item.mkvmerge_exe,
                    item.source_mkv,
                    mux_target_dir / f"{temp_base_stem}.mkv",
                    final_tracks,
                    effective_splits,
                    flac_replacements=flac_replacements,
                )
                self._job_log(item, f"[mkvmerge] {' '.join(mux_cmd)}")
                mux_rc, _mux_out = run_mkvmerge_command(
                    mux_cmd,
                    log_callback=lambda l, it=item: self._job_log(it, l),
                    progress_callback=self.progress_changed.emit,
                    cancel_event=self._cancel_current_event,
                    process_callback=self._set_active_proc,
                )
                if self._cancel_current_event.is_set() or mux_rc == -1:
                    cleanup_temp_parts(mux_target_dir, temp_base_stem)
                    shutil.rmtree(flac_dir, ignore_errors=True)
                    return _done_outcome(
                        "cancelled",
                        error_message="Cancelled during mux.",
                        staging_mkv_path=str(item.source_mkv),
                    )
                if mux_rc not in (0, 1):
                    raise RuntimeError(f"mkvmerge exited with code {mux_rc}.")

                if has_trim:
                    trimmed_tail = discard_trimmed_tail_part(mux_target_dir, temp_base_stem)
                    if trimmed_tail is not None:
                        self._job_log(item, f"[trim] Discarded trailing part from Chapter {final_trim_ch}+ ({trimmed_tail.name}).")

                if post_split_flac:
                    kept_audio = [t for t in final_tracks if t.keep and t.track_type == "audio"]
                    pcm_ords = [idx for idx, tr in enumerate(kept_audio) if is_pcm_audio(tr)]
                    split_parts = find_mux_sources(mux_target_dir, temp_base_stem)
                    if not split_parts:
                        raise FileNotFoundError(f"No split MKV parts produced in {mux_target_dir}")
                    est_part_dur = duration_ns // max(1, len(split_parts))
                    for p_idx, part_src in enumerate(split_parts, start=1):
                        if self._cancel_current_event.is_set():
                            cleanup_temp_parts(dest_dir, temp_base_stem)
                            shutil.rmtree(flac_dir, ignore_errors=True)
                            return _done_outcome(
                                "cancelled",
                                error_message="Cancelled during post-split PCM->FLAC conversion.",
                                staging_mkv_path=str(item.source_mkv),
                            )
                        part_dst = dest_dir / f"{temp_base_stem}-{p_idx:03d}.mkv"
                        self._set_stage(item, f"Converting split part {p_idx}/{len(split_parts)} PCM -> FLAC...")
                        self.progress_changed.emit(0)
                        ff_cmd = build_ffmpeg_remux_pcm_to_flac_cmd(item.ffmpeg_exe, part_src, part_dst, pcm_ords)
                        self._job_log(item, f"[ffmpeg] {' '.join(ff_cmd)}")
                        rc_ff, out_ff = run_ffmpeg_command(
                            ff_cmd,
                            total_duration_ns=est_part_dur,
                            log_callback=lambda l, it=item: self._job_log(it, l),
                            progress_callback=self.progress_changed.emit,
                            cancel_event=self._cancel_current_event,
                            process_callback=self._set_active_proc,
                        )
                        if self._cancel_current_event.is_set() or rc_ff == -1:
                            cleanup_temp_parts(dest_dir, temp_base_stem)
                            shutil.rmtree(flac_dir, ignore_errors=True)
                            return _done_outcome(
                                "cancelled",
                                error_message="Cancelled during post-split PCM->FLAC conversion.",
                                staging_mkv_path=str(item.source_mkv),
                            )
                        if rc_ff != 0 or not part_dst.is_file():
                            raise RuntimeError(f"ffmpeg PCM->FLAC failed on split part {p_idx} (exit {rc_ff}).\n{out_ff[-300:]}")
                        try:
                            part_src.unlink(missing_ok=True)
                        except OSError:
                            pass

            # 4. Instant same-volume rename (with chunked progress fallback if cross-drive)
            def on_transfer(pct: int, copied: int, total: int) -> None:
                self.progress_changed.emit(pct)
                if total > 0:
                    self._set_stage(
                        item,
                        f"Finalizing {ep_label} ({pct}% — {copied / (1024**3):.2f} / {total / (1024**3):.2f} GB)...",
                    )

            self._set_stage(
                item,
                f"Staging {ep_label} locally for HandBrake..." if compress_locally else f"Finalizing {ep_label}...",
            )
            rename_root = local_ready_dir if compress_locally else final_output_root
            if is_extra:
                produced = collect_and_rename_extra_output(
                    temp_mux_dir=dest_dir,
                    base_stem=temp_base_stem,
                    output_dir=rename_root,
                    extra_type=item.extra_type,
                    extra_name=item.extra_name,
                    progress_callback=on_transfer,
                )
            elif is_movie:
                produced = collect_and_rename_movie_output(
                    temp_mux_dir=dest_dir,
                    base_stem=temp_base_stem,
                    output_dir=rename_root,
                    movie_title=item.series_title,
                    year=item.movie_year,
                    imdb_id=item.imdb_id,
                    media_server=item.media_server,
                    progress_callback=on_transfer,
                )
            else:
                produced = collect_and_rename_outputs(
                    temp_mux_dir=dest_dir,
                    base_stem=temp_base_stem,
                    output_dir=rename_root,
                    series_title=item.series_title,
                    season=item.season,
                    start_episode=ep_start,
                    episode_titles=item.episode_titles,
                    progress_callback=on_transfer,
                )
                with self._cond:
                    if item.role == "Multi-Episode" or len(produced) > 1 or item.batch_id in self._batch_ep_cursors:
                        self._batch_ep_cursors[item.batch_id] = ep_start + len(produced)

            # 5. Cleanup temp staging (if compress_locally, delete raw rip + mux scratch, keep local_ready for HandBrake!)
            shutil.rmtree(flac_dir, ignore_errors=True)
            staged_pairs: list[tuple[str, str]] = []
            cleanup_root_str = ""
            if compress_locally and local_ready_dir is not None:
                if local_mux_dir is not None:
                    shutil.rmtree(local_mux_dir, ignore_errors=True)
                try:
                    if item.source_mkv.exists():
                        item.source_mkv.unlink(missing_ok=True)
                except OSError:
                    pass
                for p in produced:
                    rel = p.relative_to(local_ready_dir)
                    staged_pairs.append((str(p), str(final_output_root / rel)))
                cleanup_root_str = str(item.staging_dir_to_clean)
                self._job_log(
                    item,
                    f"[stage] Muxed {len(produced)} file(s) locally in {local_ready_dir}; queued for local compression before transfer to {final_output_root}.",
                )
            elif item.staging_dir_to_clean is not None:
                shutil.rmtree(item.staging_dir_to_clean, ignore_errors=True)
            self.progress_changed.emit(100)

            out_range = ep_label
            if not is_extra and not is_movie and len(produced) > 1:
                out_range = f"S{item.season:02d}E{ep_start:02d}-E{ep_start + len(produced) - 1:02d}"

            return _done_outcome(
                "succeeded",
                intended=out_range,
                output_files=[dst for _, dst in staged_pairs] if staged_pairs else [str(p) for p in produced],
                staged_encode_pairs=staged_pairs,
                staging_dir_to_clean=cleanup_root_str,
            )
        except Exception as exc:
            cleanup_temp_parts(dest_dir, temp_base_stem)
            shutil.rmtree(flac_dir, ignore_errors=True)
            self._job_log(item, f"[ERROR] {item.title_label} failed: {exc}")
            return _done_outcome(
                "failed",
                error_message=str(exc),
                staging_mkv_path=str(item.source_mkv),
            )


# ------------------------------------------------------------------ Independent HandBrakeCLI Compression Queue Worker


@dataclass
class EncodeJob:
    """One video compression job processed sequentially on the background encode queue."""

    job_id: str
    source_mkv: Path
    handbrake_exe: str
    preset_key: str = "balanced_1080p_hevc"
    audio_mode: str = "copy_all"
    keep_all_subtitles: bool = True
    custom_json_path: str = ""
    custom_preset_name: str = ""
    encoder_override: str = ""
    quality_rf: Optional[int] = None
    preserve_grain: bool = False
    output_dir: str = ""
    replace_original: bool = False
    origin_label: str = "Batch"  # "Batch" | "Auto (Extra)" | "Auto (Rip)"
    final_target_path: str = ""  # When set, encode locally then move compressed output here & remove staged source_mkv
    cleanup_staging_dir: str = ""  # Optional staging root to remove once no staged MKVs remain

    @property
    def short_tag(self) -> str:
        name = self.source_mkv.name
        if len(name) > 28:
            name = name[:25].rstrip() + "..."
        return f"Compress | {name}"


@dataclass
class EncodeOutcome:
    """Completion record for a single EncodeJob."""

    job_id: str
    source_mkv: str
    output_mkv: str
    origin_label: str
    preset_label: str
    status: str  # "succeeded" | "failed" | "cancelled"
    before_bytes: int = 0
    after_bytes: int = 0
    savings_text: str = ""
    error_message: str = ""
    finished_at: str = ""


class EncodeQueueWorker(QThread):
    """Independent background worker encoding finished/standalone MKVs via HandBrakeCLI without stalling MakeMKV."""

    log_line = Signal(str)
    status_changed = Signal(str)
    progress_changed = Signal(int)
    queue_changed = Signal()
    job_finished = Signal(object)  # EncodeOutcome

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._cond = threading.Condition()
        self._pending: deque[Optional[EncodeJob]] = deque()
        self._active_job: Optional[EncodeJob] = None
        self._active_detail: str = ""
        self._stop_event = threading.Event()
        self._cancel_current_event = threading.Event()
        self._proc_lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen[str]] = None

    def _set_active_proc(self, proc: Optional[subprocess.Popen[str]]) -> None:
        with self._proc_lock:
            self._active_proc = proc

    def enqueue(self, job: EncodeJob) -> None:
        with self._cond:
            self._pending.append(job)
            self._cond.notify_all()
        self.queue_changed.emit()

    def is_busy(self) -> bool:
        with self._cond:
            return (self._active_job is not None) or any(x is not None for x in self._pending)

    def snapshot_queue(self) -> tuple[Optional[EncodeJob], list[EncodeJob], str]:
        with self._cond:
            waiting = [x for x in self._pending if x is not None]
            return self._active_job, waiting, self._active_detail

    def remove_pending_job(self, job_id: str) -> bool:
        removed = False
        with self._cond:
            new_q: deque[Optional[EncodeJob]] = deque()
            for x in self._pending:
                if x is not None and x.job_id == job_id and not removed:
                    removed = True
                    continue
                new_q.append(x)
            self._pending = new_q
        if removed:
            self.queue_changed.emit()
        return removed

    def cancel_current(self) -> bool:
        with self._cond:
            active = self._active_job is not None
        if not active:
            return False
        self._cancel_current_event.set()
        with self._proc_lock:
            proc = self._active_proc
        terminate_process_tree(proc)
        return True

    def cancel_all(self) -> None:
        self._cancel_current_event.set()
        with self._proc_lock:
            proc = self._active_proc
        terminate_process_tree(proc)
        with self._cond:
            self._pending.clear()
            self._cond.notify_all()
        self.queue_changed.emit()

    def shutdown(self) -> None:
        self._stop_event.set()
        self.cancel_all()
        with self._cond:
            self._pending.append(None)
            self._cond.notify_all()

    def run(self) -> None:
        while not self._stop_event.is_set():
            with self._cond:
                while not self._pending:
                    self._cond.wait()
                job = self._pending.popleft()
                if job is None:
                    self._active_job = None
                    self._active_detail = ""
                    break
                self._active_job = job
                self._active_detail = "Starting..."

            self._cancel_current_event.clear()
            self.queue_changed.emit()
            try:
                outcome = self._encode_one(job)
                self.job_finished.emit(outcome)
            except Exception as exc:
                self.log_line.emit(f"[{job.short_tag}] [ERROR] Unhandled compression worker error: {exc}")
                self.job_finished.emit(
                    EncodeOutcome(
                        job_id=job.job_id,
                        source_mkv=str(job.source_mkv),
                        output_mkv="",
                        origin_label=job.origin_label,
                        preset_label=job.custom_preset_name or job.preset_key,
                        status="failed",
                        error_message=str(exc),
                        finished_at=datetime.now().strftime("%H:%M:%S"),
                    )
                )
            finally:
                with self._cond:
                    self._active_job = None
                    self._active_detail = ""
                    empty_now = not any(x is not None for x in self._pending)
                self.queue_changed.emit()
                if empty_now:
                    self.progress_changed.emit(0)
                    self.status_changed.emit("Compression queue idle.")

    def _encode_one(self, job: EncodeJob) -> EncodeOutcome:
        src = Path(job.source_mkv)
        preset_disp = job.custom_preset_name or job.preset_key
        temp_out: Optional[Path] = None
        before_bytes = 0
        try:
            if not src.is_file():
                raise FileNotFoundError(f"Source MKV not found: {src}")
            if not job.handbrake_exe or not Path(job.handbrake_exe).is_file():
                raise FileNotFoundError(f"HandBrakeCLI.exe not found at: {job.handbrake_exe or '(unset)'}")

            before_bytes = src.stat().st_size
            if job.final_target_path:
                final_dst = Path(job.final_target_path)
                final_dst.parent.mkdir(parents=True, exist_ok=True)
                if final_dst.exists():
                    final_target, _ = resolve_compression_output_path(
                        final_dst,
                        output_dir=str(final_dst.parent),
                        replace_original=False,
                    )
                else:
                    final_target = final_dst
                _, temp_out = resolve_compression_output_path(
                    src,
                    output_dir="",
                    replace_original=True,
                )
            else:
                final_target, temp_out = resolve_compression_output_path(
                    src,
                    output_dir=job.output_dir,
                    replace_original=job.replace_original,
                )
            temp_out.parent.mkdir(parents=True, exist_ok=True)

            cmd = build_handbrake_cmd(
                job.handbrake_exe,
                src,
                temp_out,
                preset_key=job.preset_key,
                audio_mode=job.audio_mode,
                keep_all_subtitles=job.keep_all_subtitles,
                custom_json_path=job.custom_json_path,
                custom_preset_name=job.custom_preset_name,
                encoder_override=job.encoder_override,
                quality_rf=job.quality_rf,
                preserve_grain=job.preserve_grain,
            )
            self.log_line.emit(f"[{job.short_tag}] {' '.join(cmd)}")
            with self._cond:
                self._active_detail = "Encoding..."
            self.status_changed.emit(f"Compressing {src.name}...")
            self.progress_changed.emit(0)

            def on_prog(pct: int, detail: str) -> None:
                with self._cond:
                    self._active_detail = detail
                self.progress_changed.emit(pct)
                self.status_changed.emit(f"Compressing {src.name} — {detail}")

            rc, out = run_handbrake_command(
                cmd,
                log_callback=lambda line: self.log_line.emit(f"[{job.short_tag}] {line}"),
                progress_callback=on_prog,
                cancel_event=self._cancel_current_event,
                process_callback=self._set_active_proc,
            )

            if self._cancel_current_event.is_set() or rc == -1:
                if temp_out and temp_out.exists():
                    temp_out.unlink(missing_ok=True)
                return EncodeOutcome(
                    job_id=job.job_id,
                    source_mkv=str(src),
                    output_mkv="",
                    origin_label=job.origin_label,
                    preset_label=preset_disp,
                    status="cancelled",
                    before_bytes=before_bytes,
                    error_message="Cancelled by user.",
                    finished_at=datetime.now().strftime("%H:%M:%S"),
                )

            if rc != 0:
                raise RuntimeError(f"HandBrakeCLI exited with code {rc}.\n{out[-300:]}")
            if not temp_out.is_file() or temp_out.stat().st_size <= 0:
                raise RuntimeError("HandBrakeCLI finished without producing a valid non-empty MKV.")

            after_bytes = temp_out.stat().st_size
            savings = format_size_savings(before_bytes, after_bytes)
            if (job.replace_original or job.final_target_path) and before_bytes > 0 and after_bytes >= before_bytes:
                temp_out.unlink(missing_ok=True)
                if job.final_target_path:
                    with self._cond:
                        self._active_detail = f"Moving lossless original to {final_target.parent.name}..."
                    self.status_changed.emit(f"Moving lossless {src.name} to destination...")
                    move_file_with_progress(src, final_target)
                    self._cleanup_staged_encode_source(src, job.cleanup_staging_dir)
                    kept_path = str(final_target)
                else:
                    kept_path = str(src)
                self.progress_changed.emit(100)
                self.log_line.emit(
                    f"[{job.short_tag}] Compressed file was not smaller ({savings}); kept original lossless file."
                )
                return EncodeOutcome(
                    job_id=job.job_id,
                    source_mkv=str(src),
                    output_mkv=kept_path,
                    origin_label=job.origin_label,
                    preset_label=preset_disp,
                    status="skipped",
                    before_bytes=before_bytes,
                    after_bytes=after_bytes,
                    savings_text=f"Kept original ({savings})",
                    error_message="Compressed output was not smaller than original.",
                    finished_at=datetime.now().strftime("%H:%M:%S"),
                )

            if job.final_target_path:
                with self._cond:
                    self._active_detail = f"Transferring to {final_target.parent.name}..."
                self.status_changed.emit(f"Transferring compressed {final_target.name} to destination...")
            move_file_with_progress(temp_out, final_target)
            if job.final_target_path:
                self._cleanup_staged_encode_source(src, job.cleanup_staging_dir)
            self.progress_changed.emit(100)
            self.log_line.emit(f"[{job.short_tag}] Finished -> {final_target.name} ({savings})")
            return EncodeOutcome(
                job_id=job.job_id,
                source_mkv=str(src),
                output_mkv=str(final_target),
                origin_label=job.origin_label,
                preset_label=preset_disp,
                status="succeeded",
                before_bytes=before_bytes,
                after_bytes=after_bytes,
                savings_text=savings,
                finished_at=datetime.now().strftime("%H:%M:%S"),
            )
        except Exception as exc:
            if temp_out and temp_out.exists():
                try:
                    temp_out.unlink(missing_ok=True)
                except OSError:
                    pass
            self.log_line.emit(f"[{job.short_tag}] [ERROR] {exc}")
            return EncodeOutcome(
                job_id=job.job_id,
                source_mkv=str(src),
                output_mkv="",
                origin_label=job.origin_label,
                preset_label=preset_disp,
                status="failed",
                before_bytes=before_bytes,
                error_message=str(exc),
                finished_at=datetime.now().strftime("%H:%M:%S"),
            )

    @staticmethod
    def _cleanup_staged_encode_source(src: Path, cleanup_staging_dir: str) -> None:
        try:
            if src.exists():
                src.unlink(missing_ok=True)
        except OSError:
            pass
        if cleanup_staging_dir:
            root = Path(cleanup_staging_dir)
            ready = root / "local_ready"
            try:
                remaining = list(ready.rglob("*.mkv")) if ready.is_dir() else []
                if not remaining and root.is_dir():
                    shutil.rmtree(root, ignore_errors=True)
            except OSError:
                pass


# ------------------------------------------------------------------ Multi-Drive Queue Manager


class QueueManager(QObject):
    """Coordinates N concurrent optical drive rip workers + sequential post-processing + compression queues."""

    log_line = Signal(str)
    busy_drives_changed = Signal(set)  # set[str] of disc_specs currently ripping
    drive_cleared = Signal(str)  # disc_spec finished ripping (ready to clear scan cache)
    drive_completed = Signal(str, bool)  # disc_spec, was_cancelled
    drive_aborted = Signal(str, str)  # disc_spec, error_message
    decryption_warning_detected = Signal(str)  # disc_spec
    drives_remapped = Signal(list)  # list[OpticalDrive]
    rip_queue_changed = Signal()
    drive_progress = Signal(str, int, str)  # disc_spec, pct, status_text
    process_status = Signal(str)
    process_progress = Signal(int)
    queue_size_changed = Signal(int)
    jobs_changed = Signal()
    review_requested = Signal(object, object, list, list, str, int, object)
    outcome_recorded = Signal(object)  # TitleOutcome
    encode_status = Signal(str)
    encode_progress = Signal(int)
    encode_queue_changed = Signal()
    encode_outcome_recorded = Signal(object)  # EncodeOutcome

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rip_workers: dict[str, DriveRipWorker] = {}
        self._ejected_drives: set[str] = set()
        self._cancelled_drives: set[str] = set()
        self._aborted_drive_errors: dict[str, str] = {}
        self._safe_single_drive_mode: bool = False
        self._safe_drive_gate = threading.Lock()
        self._process_worker = PostProcessQueueWorker(self)
        self._process_worker.log_line.connect(self.log_line)
        self._process_worker.status_changed.connect(self.process_status)
        self._process_worker.progress_changed.connect(self.process_progress)
        self._process_worker.queue_size_changed.connect(self.queue_size_changed)
        self._process_worker.jobs_changed.connect(self.jobs_changed)
        self._process_worker.review_requested.connect(self.review_requested)
        self._process_worker.item_finished.connect(self.outcome_recorded)
        self._process_worker.start()

        self._encode_worker = EncodeQueueWorker(self)
        self._encode_worker.log_line.connect(self.log_line)
        self._encode_worker.status_changed.connect(self.encode_status)
        self._encode_worker.progress_changed.connect(self.encode_progress)
        self._encode_worker.queue_changed.connect(self.encode_queue_changed)
        self._encode_worker.job_finished.connect(self.encode_outcome_recorded)
        self._encode_worker.start()

    def busy_drives(self) -> set[str]:
        return set(self._rip_workers.keys())

    def is_drive_busy(self, disc_spec: str) -> bool:
        return disc_spec in self._rip_workers

    def was_drive_ejected(self, disc_spec: str) -> bool:
        return disc_spec in self._ejected_drives

    def set_safe_single_drive_mode(self, enabled: bool) -> None:
        self._safe_single_drive_mode = bool(enabled)

    def was_drive_cancelled(self, disc_spec: str) -> bool:
        return disc_spec in self._cancelled_drives

    def drive_abort_error(self, disc_spec: str) -> str:
        return self._aborted_drive_errors.get(disc_spec, "")

    def snapshot_rip_queues(self) -> list[tuple[str, Optional[ModeAJob], list[ModeAJob]]]:
        """Return [(disc_spec, active_job, waiting_jobs)] for all active optical drive rip workers."""
        snap: list[tuple[str, Optional[ModeAJob], list[ModeAJob]]] = []
        for disc_spec, worker in sorted(self._rip_workers.items()):
            active, waiting = worker.snapshot_jobs()
            snap.append((disc_spec, active, waiting))
        return snap

    def skip_pending_rip_title(self, disc_spec: str, title_id: int) -> bool:
        worker = self._rip_workers.get(disc_spec)
        if not worker:
            return False
        return worker.skip_pending_title(title_id)

    def skip_active_rip_title(self, disc_spec: str) -> bool:
        worker = self._rip_workers.get(disc_spec)
        if not worker:
            return False
        return worker.skip_current_title()

    def has_active_work(self) -> bool:
        return bool(self._rip_workers) or self._process_worker.is_busy() or self._encode_worker.is_busy()

    def snapshot_queue(self) -> tuple[Optional[PostProcessItem], list[PostProcessItem], str]:
        return self._process_worker.snapshot_queue()

    def remove_pending_item(self, item_id: str) -> bool:
        return self._process_worker.remove_pending_item(item_id)

    def enqueue_encode_job(self, job: EncodeJob) -> None:
        self._encode_worker.enqueue(job)

    def snapshot_encode_queue(self) -> tuple[Optional[EncodeJob], list[EncodeJob], str]:
        return self._encode_worker.snapshot_queue()

    def remove_pending_encode_job(self, job_id: str) -> bool:
        return self._encode_worker.remove_pending_job(job_id)

    def cancel_current_encode(self) -> bool:
        return self._encode_worker.cancel_current()

    def cancel_all_encodes(self) -> None:
        self._encode_worker.cancel_all()

    def enqueue_disc_batch(self, batch: DiscRipBatch) -> None:
        if batch.disc_spec in self._rip_workers:
            raise RuntimeError(f"Drive {batch.disc_spec} is already busy ripping.")
        self._ejected_drives.discard(batch.disc_spec)
        self._cancelled_drives.discard(batch.disc_spec)
        self._aborted_drive_errors.pop(batch.disc_spec, None)

        gate = self._safe_drive_gate if self._safe_single_drive_mode else None
        worker = DriveRipWorker(batch, safe_drive_gate=gate, parent=self)
        worker.log_line.connect(self.log_line)
        worker.drive_progress.connect(self.drive_progress)
        worker.item_ready.connect(self._process_worker.enqueue)
        worker.direct_completed.connect(self.outcome_recorded)
        worker.rip_failed.connect(self.outcome_recorded)
        worker.drive_aborted.connect(self.drive_aborted)
        worker.decryption_warning_detected.connect(self.decryption_warning_detected)
        worker.drives_remapped.connect(self.drives_remapped)
        worker.drive_finished.connect(self._on_drive_finished)
        worker.queue_changed.connect(self.rip_queue_changed)

        self._rip_workers[batch.disc_spec] = worker
        self.busy_drives_changed.emit(self.busy_drives())
        self.rip_queue_changed.emit()
        worker.start()

    def enqueue_mode_b(self, item: PostProcessItem) -> None:
        self._process_worker.enqueue(item)

    def _on_drive_finished(self, disc_spec: str, cancelled: bool) -> None:
        worker = self._rip_workers.pop(disc_spec, None)
        ejected = False
        abort_err = ""
        if worker:
            ejected = bool(worker.was_ejected)
            abort_err = str(worker.last_abort_error or "")
            worker.wait(2000)
        if ejected:
            self._ejected_drives.add(disc_spec)
        else:
            self._ejected_drives.discard(disc_spec)
        if cancelled:
            self._cancelled_drives.add(disc_spec)
        else:
            self._cancelled_drives.discard(disc_spec)
        if abort_err:
            self._aborted_drive_errors[disc_spec] = abort_err
            self.drive_progress.emit(disc_spec, 0, f"Aborted: {abort_err[:100]}")
        else:
            self._aborted_drive_errors.pop(disc_spec, None)
            self.drive_progress.emit(disc_spec, 100, "Drive idle (ready for next disc).")
        self.busy_drives_changed.emit(self.busy_drives())
        self.rip_queue_changed.emit()
        self.drive_completed.emit(disc_spec, cancelled)
        self.drive_cleared.emit(disc_spec)

    def submit_review(
        self,
        tracks: list[TrackInfo],
        splits: list[int],
        apply_to_rest_of_disc: bool = False,
        trim_end_chapter: Optional[int] = None,
        series_title: Optional[str] = None,
        season: Optional[int] = None,
        start_episode: Optional[int] = None,
        update_batch_numbering: bool = True,
    ) -> None:
        self._process_worker.submit_review(
            tracks,
            splits,
            apply_to_rest_of_disc=apply_to_rest_of_disc,
            trim_end_chapter=trim_end_chapter,
            series_title=series_title,
            season=season,
            start_episode=start_episode,
            update_batch_numbering=update_batch_numbering,
        )

    def set_batch_episode_cursor(self, batch_id: str, next_episode: int) -> None:
        self._process_worker.set_batch_episode_cursor(batch_id, next_episode)

    def skip_current_review(self) -> None:
        self._process_worker.skip_current()

    def cancel_drive(self, disc_spec: str) -> bool:
        """Cancel the active rip worker for a single optical drive without touching other drives."""
        worker = self._rip_workers.get(disc_spec)
        if not worker:
            return False
        self.log_line.emit(f"[ui] Cancelling active rip on {disc_spec}...")
        worker.cancel()
        return True

    def cancel_all(self) -> None:
        for worker in list(self._rip_workers.values()):
            worker.cancel()
        self._process_worker.cancel_all()
        self._encode_worker.cancel_all()

    def shutdown(self) -> None:
        for worker in list(self._rip_workers.values()):
            worker.cancel()
            worker.wait(3000)
        self._rip_workers.clear()
        self._process_worker.shutdown()
        self._process_worker.wait(3000)
        self._encode_worker.shutdown()
        self._encode_worker.wait(3000)
