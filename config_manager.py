"""Configuration persistence, tool path detection, library roots, and publisher/movie profiles."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import shutil
from typing import Optional


DEFAULT_MAKEMKV_PATHS = (
    r"C:\Program Files (x86)\MakeMKV\makemkvcon64.exe",
    r"C:\Program Files\MakeMKV\makemkvcon64.exe",
)

DEFAULT_MKVMERGE_PATHS = (
    r"C:\Program Files\MKVToolNix\mkvmerge.exe",
    r"C:\Program Files (x86)\MKVToolNix\mkvmerge.exe",
)

DEFAULT_FFMPEG_PATHS = (
    r"C:\ffmpeg\bin\ffmpeg.exe",
    r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
    r"C:\Program Files (x86)\ffmpeg\bin\ffmpeg.exe",
    str(Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"),
)

# Official Plex / Jellyfin TV & Movie local extra folder names
PLEX_EXTRA_TYPES: tuple[str, ...] = (
    "Featurettes",
    "Trailers",
    "Interviews",
    "Behind The Scenes",
    "Deleted Scenes",
    "Scenes",
    "Shorts",
    "Other",
)

MEDIA_SERVER_FORMATS: tuple[str, ...] = ("Plex", "Jellyfin")
METADATA_PROVIDERS: tuple[str, ...] = ("TMDB", "TVDB", "TVMaze", "Jikan")
LIBRARY_MODES: tuple[str, ...] = ("Anime TV", "Movie")


@dataclass(frozen=True)
class PublisherProfile:
    """Presets controlling disc title selection, audio/subtitle triage, and pause behavior."""

    name: str
    description: str
    title_strategy: str  # "mega_preferred" | "episodes_preferred" | "feature_preferred"
    audio_strategy: str  # "jpn_lossless" | "eng_lossless_plus_jpn"
    subtitle_strategy: str  # "standard" | "sentai_three_stream" | "movie_standard"
    pause_chapters_for_mega: bool = True
    always_manual_review: bool = False


PROFILES: dict[str, PublisherProfile] = {
    "Discotek / Aniplex": PublisherProfile(
        name="Discotek / Aniplex",
        description=(
            "Prefers single Multi-Episode title (>60 min) with Pause to Review Chapters; "
            "keeps Japanese lossless/PCM audio and auto-tags English Full Dialogue + Signs & Songs."
        ),
        title_strategy="mega_preferred",
        audio_strategy="jpn_lossless",
        subtitle_strategy="standard",
        pause_chapters_for_mega=True,
        always_manual_review=False,
    ),
    "Sentai": PublisherProfile(
        name="Sentai",
        description=(
            "Prefers individual 18-35 min episode titles; keeps Japanese lossless audio "
            "and handles Sentai 3-stream English subs (1: Signs, 2: Full Dialogue, 3: drop CC)."
        ),
        title_strategy="episodes_preferred",
        audio_strategy="jpn_lossless",
        subtitle_strategy="sentai_three_stream",
        pause_chapters_for_mega=True,
        always_manual_review=False,
    ),
    "Crunchyroll / Funimation": PublisherProfile(
        name="Crunchyroll / Funimation",
        description=(
            "Prefers individual 18-35 min episode titles; keeps Japanese lossless audio "
            "and selects largest English subtitle track as Full Dialogue (+ optional Signs & Songs)."
        ),
        title_strategy="episodes_preferred",
        audio_strategy="jpn_lossless",
        subtitle_strategy="standard",
        pause_chapters_for_mega=True,
        always_manual_review=False,
    ),
    "Movie (Standard)": PublisherProfile(
        name="Movie (Standard)",
        description=(
            "Feature film preset: English lossless audio (Default) + Japanese audio if present "
            "(lossless preferred), English Forced & Full subs + all Japanese subs (non-forced)."
        ),
        title_strategy="feature_preferred",
        audio_strategy="eng_lossless_plus_jpn",
        subtitle_strategy="movie_standard",
        pause_chapters_for_mega=False,
        always_manual_review=False,
    ),
    "Manual (Full Review)": PublisherProfile(
        name="Manual (Full Review)",
        description=(
            "Always pauses after inspection so you can manually choose audio/subtitle tracks "
            "and chapter splits for discs with commentary, mislabeled audio, or unusual layouts."
        ),
        title_strategy="episodes_preferred",
        audio_strategy="jpn_lossless",
        subtitle_strategy="standard",
        pause_chapters_for_mega=True,
        always_manual_review=True,
    ),
}


def get_profile(name: str) -> PublisherProfile:
    """Return the named PublisherProfile, falling back to Discotek / Aniplex."""
    return PROFILES.get(name, PROFILES["Discotek / Aniplex"])


@dataclass
class AppConfig:
    """Persisted user configuration stored in config.json."""

    makemkv_path: str = DEFAULT_MAKEMKV_PATHS[0]
    mkvmerge_path: str = DEFAULT_MKVMERGE_PATHS[0]
    ffmpeg_path: str = ""
    makemkv_profile_path: str = ""
    staging_dir: str = ""
    output_dir: str = ""
    anime_tv_root: str = "Z:\\"
    movie_root: str = "Y:\\"
    media_server_format: str = "Plex"
    metadata_provider: str = "TMDB"
    tmdb_api_key: str = ""
    tvdb_api_key: str = ""
    tvdb_pin: str = ""
    keep_signs_and_songs: bool = True
    convert_pcm_to_flac: bool = False
    auto_eject_after_rip: bool = True
    active_profile: str = "Discotek / Aniplex"
    last_library_mode: str = "Anime TV"
    force_manual_review: bool = False
    last_series_title: str = ""
    last_season: int = 1
    last_start_episode: int = 1
    last_movie_year: str = ""
    last_imdb_id: str = ""

    @classmethod
    def default(cls, base_dir: Path) -> "AppConfig":
        return cls(
            makemkv_path=detect_makemkv_path() or DEFAULT_MAKEMKV_PATHS[0],
            mkvmerge_path=detect_mkvmerge_path() or DEFAULT_MKVMERGE_PATHS[0],
            ffmpeg_path=detect_ffmpeg_path() or "",
            makemkv_profile_path="",
            staging_dir=str(base_dir / "staging"),
            output_dir="",
            anime_tv_root="Z:\\",
            movie_root="Y:\\",
            media_server_format="Plex",
            metadata_provider="TMDB",
            tmdb_api_key="",
            tvdb_api_key="",
            tvdb_pin="",
            keep_signs_and_songs=True,
            convert_pcm_to_flac=False,
            auto_eject_after_rip=True,
            active_profile="Discotek / Aniplex",
            last_library_mode="Anime TV",
            force_manual_review=False,
            last_series_title="",
            last_season=1,
            last_start_episode=1,
            last_movie_year="",
            last_imdb_id="",
        )


def _find_executable(candidates: tuple[str, ...], exe_names: tuple[str, ...]) -> Optional[str]:
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    for exe_name in exe_names:
        found = shutil.which(exe_name)
        if found:
            return found
    return None


def detect_makemkv_path() -> Optional[str]:
    """Return an existing makemkvcon64.exe path from defaults or PATH."""
    return _find_executable(DEFAULT_MAKEMKV_PATHS, ("makemkvcon64.exe", "makemkvcon.exe"))


def detect_mkvmerge_path() -> Optional[str]:
    """Return an existing mkvmerge.exe path from defaults or PATH."""
    return _find_executable(DEFAULT_MKVMERGE_PATHS, ("mkvmerge.exe",))


def detect_ffmpeg_path() -> Optional[str]:
    """Return an existing ffmpeg.exe path from common locations or PATH."""
    return _find_executable(DEFAULT_FFMPEG_PATHS, ("ffmpeg.exe", "ffmpeg"))


def find_mkvextract_path(mkvmerge_path: str) -> Optional[str]:
    """Locate mkvextract.exe alongside mkvmerge.exe or on PATH."""
    if mkvmerge_path:
        sibling = Path(mkvmerge_path).parent / "mkvextract.exe"
        if sibling.is_file():
            return str(sibling)
        sibling_unix = Path(mkvmerge_path).parent / "mkvextract"
        if sibling_unix.is_file():
            return str(sibling_unix)
    for default_dir in (r"C:\Program Files\MKVToolNix", r"C:\Program Files (x86)\MKVToolNix"):
        candidate = Path(default_dir) / "mkvextract.exe"
        if candidate.is_file():
            return str(candidate)
    return shutil.which("mkvextract.exe") or shutil.which("mkvextract")


def _normalize_root_str(path_str: str, fallback: str) -> str:
    raw = (path_str or "").strip()
    if not raw:
        return fallback
    while "\\\\" in raw[1:]:
        raw = raw[0] + raw[1:].replace("\\\\", "\\")
    return str(Path(raw))


def _same_dir_str(a: str, b: str) -> bool:
    if not a or not b:
        return False
    norm_a = a.strip().replace("/", "\\").rstrip("\\").lower()
    norm_b = b.strip().replace("/", "\\").rstrip("\\").lower()
    return bool(norm_a and norm_a == norm_b)


class ConfigManager:
    """Loads and saves AppConfig to config.json."""

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self.base_dir = Path(__file__).resolve().parent
        self.config_path = Path(config_path) if config_path else self.base_dir / "config.json"

    def load(self) -> AppConfig:
        defaults = AppConfig.default(self.base_dir)
        if not self.config_path.is_file():
            return defaults

        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return defaults

        if not isinstance(raw, dict):
            return defaults

        cfg = AppConfig(
            makemkv_path=str(raw.get("makemkv_path", defaults.makemkv_path)),
            mkvmerge_path=str(raw.get("mkvmerge_path", defaults.mkvmerge_path)),
            ffmpeg_path=str(raw.get("ffmpeg_path", defaults.ffmpeg_path)),
            makemkv_profile_path=str(raw.get("makemkv_profile_path", defaults.makemkv_profile_path)),
            staging_dir=str(raw.get("staging_dir", defaults.staging_dir) or defaults.staging_dir),
            output_dir=str(raw.get("output_dir", defaults.output_dir)),
            anime_tv_root=str(raw.get("anime_tv_root", defaults.anime_tv_root) or defaults.anime_tv_root),
            movie_root=str(raw.get("movie_root", defaults.movie_root) or defaults.movie_root),
            media_server_format=str(raw.get("media_server_format", defaults.media_server_format)),
            metadata_provider=str(raw.get("metadata_provider", defaults.metadata_provider)),
            tmdb_api_key=str(raw.get("tmdb_api_key", defaults.tmdb_api_key)),
            tvdb_api_key=str(raw.get("tvdb_api_key", defaults.tvdb_api_key)),
            tvdb_pin=str(raw.get("tvdb_pin", defaults.tvdb_pin)),
            keep_signs_and_songs=bool(raw.get("keep_signs_and_songs", defaults.keep_signs_and_songs)),
            convert_pcm_to_flac=bool(raw.get("convert_pcm_to_flac", defaults.convert_pcm_to_flac)),
            auto_eject_after_rip=bool(raw.get("auto_eject_after_rip", defaults.auto_eject_after_rip)),
            active_profile=str(raw.get("active_profile", defaults.active_profile)),
            last_library_mode=str(raw.get("last_library_mode", defaults.last_library_mode)),
            force_manual_review=bool(raw.get("force_manual_review", defaults.force_manual_review)),
            last_series_title=str(raw.get("last_series_title", defaults.last_series_title)),
            last_season=max(1, int(raw.get("last_season", defaults.last_season) or 1)),
            last_start_episode=max(1, int(raw.get("last_start_episode", defaults.last_start_episode) or 1)),
            last_movie_year=str(raw.get("last_movie_year", defaults.last_movie_year)),
            last_imdb_id=str(raw.get("last_imdb_id", defaults.last_imdb_id)),
        )
        if cfg.active_profile not in PROFILES:
            cfg.active_profile = defaults.active_profile
        if cfg.media_server_format not in MEDIA_SERVER_FORMATS:
            cfg.media_server_format = "Plex"
        if cfg.metadata_provider not in METADATA_PROVIDERS:
            cfg.metadata_provider = "TMDB"
        if cfg.last_library_mode not in LIBRARY_MODES:
            cfg.last_library_mode = "Anime TV"

        # Normalize roots (clean up older raw double-backslash strings) and clear stale root-only overrides
        cfg.anime_tv_root = _normalize_root_str(cfg.anime_tv_root, "Z:\\")
        cfg.movie_root = _normalize_root_str(cfg.movie_root, "Y:\\")
        if _same_dir_str(cfg.output_dir, cfg.anime_tv_root) or _same_dir_str(cfg.output_dir, cfg.movie_root):
            cfg.output_dir = ""
        return cfg

    def save(self, config: AppConfig) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(asdict(config), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
