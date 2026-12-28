"""Configuration persistence, tool path detection, library roots, and unified built-in/custom profiles."""

from __future__ import annotations

import ctypes
from dataclasses import asdict, dataclass, field
from datetime import datetime
import errno
import hashlib
import json
import locale
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import threading
import time
from typing import Any, Callable, Optional, TypeVar

from theme_manager import ACCENT_PRESETS, THEME_MODES, normalize_hex_color


DEFAULT_MAKEMKV_PATHS = (
    r"C:\Program Files (x86)\MakeMKV\makemkvcon64.exe",
    r"C:\Program Files\MakeMKV\makemkvcon64.exe",
    "/Applications/MakeMKV.app/Contents/MacOS/makemkvcon",
    str(Path.home() / "Applications" / "MakeMKV.app" / "Contents" / "MacOS" / "makemkvcon"),
    "/opt/homebrew/bin/makemkvcon",
    "/usr/local/bin/makemkvcon",
    "/usr/bin/makemkvcon",
)

DEFAULT_MKVMERGE_PATHS = (
    r"C:\Program Files\MKVToolNix\mkvmerge.exe",
    r"C:\Program Files (x86)\MKVToolNix\mkvmerge.exe",
    "/opt/homebrew/bin/mkvmerge",
    "/usr/local/bin/mkvmerge",
    "/Applications/MKVToolNix.app/Contents/MacOS/mkvmerge",
    str(Path.home() / "Applications" / "MKVToolNix.app" / "Contents" / "MacOS" / "mkvmerge"),
    "/usr/bin/mkvmerge",
)

DEFAULT_FFMPEG_PATHS = (
    r"C:\ffmpeg\bin\ffmpeg.exe",
    r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
    r"C:\Program Files (x86)\ffmpeg\bin\ffmpeg.exe",
    str(Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"),
    "/opt/homebrew/bin/ffmpeg",
    "/usr/local/bin/ffmpeg",
    "/usr/bin/ffmpeg",
)

DEFAULT_HANDBRAKE_PATHS = (
    r"C:\Program Files\HandBrake\HandBrakeCLI.exe",
    r"C:\Program Files (x86)\HandBrake\HandBrakeCLI.exe",
    r"C:\HandBrake\HandBrakeCLI.exe",
    str(Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / "HandBrakeCLI.exe"),
    "/opt/homebrew/bin/HandBrakeCLI",
    "/usr/local/bin/HandBrakeCLI",
    "/usr/bin/HandBrakeCLI",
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
METADATA_PROVIDERS: tuple[str, ...] = ("TMDB", "OMDb", "TVMaze", "Jikan")
LIBRARY_KINDS: tuple[str, ...] = ("TV", "Movie")
LIBRARY_MODES: tuple[str, ...] = ("Anime TV", "Movie")


@dataclass(frozen=True)
class LibraryDestination:
    """Named output library destination with TV or Movie naming semantics and optional default profile."""

    name: str
    kind: str = "TV"  # "TV" | "Movie"
    root_dir: str = ""
    default_profile: str = ""

# Primary user-friendly languages shown first in pickers (Display Name, ISO-639-2 code)
COMMON_LANGUAGES: tuple[tuple[str, str], ...] = (
    ("English", "eng"),
    ("Japanese", "jpn"),
    ("Spanish", "spa"),
    ("French", "fre"),
    ("German", "ger"),
    ("Italian", "ita"),
    ("Portuguese", "por"),
    ("Korean", "kor"),
    ("Chinese", "chi"),
    ("Russian", "rus"),
    ("Dutch", "dut"),
    ("Polish", "pol"),
)

# Extended ISO-639-2 catalog for type-in validation: (Display Name, ISO-639-2/B code, accepted aliases)
ISO_639_2_CATALOG: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("English", "eng", ("eng", "en", "english")),
    ("Japanese", "jpn", ("jpn", "ja", "jp", "japanese")),
    ("Spanish", "spa", ("spa", "es", "spanish", "castilian")),
    ("French", "fre", ("fre", "fra", "fr", "french")),
    ("German", "ger", ("ger", "deu", "de", "german")),
    ("Italian", "ita", ("ita", "it", "italian")),
    ("Portuguese", "por", ("por", "pt", "portuguese")),
    ("Korean", "kor", ("kor", "ko", "korean")),
    ("Chinese", "chi", ("chi", "zho", "zh", "chinese", "mandarin", "cantonese")),
    ("Russian", "rus", ("rus", "ru", "russian")),
    ("Dutch", "dut", ("dut", "nld", "nl", "dutch", "flemish")),
    ("Polish", "pol", ("pol", "pl", "polish")),
    ("Swedish", "swe", ("swe", "sv", "swedish")),
    ("Norwegian", "nor", ("nor", "nob", "nno", "no", "nb", "nn", "norwegian")),
    ("Danish", "dan", ("dan", "da", "danish")),
    ("Finnish", "fin", ("fin", "fi", "finnish")),
    ("Icelandic", "ice", ("ice", "isl", "is", "icelandic")),
    ("Czech", "cze", ("cze", "ces", "cs", "czech")),
    ("Slovak", "slo", ("slo", "slk", "sk", "slovak")),
    ("Hungarian", "hun", ("hun", "hu", "hungarian")),
    ("Romanian", "rum", ("rum", "ron", "ro", "romanian")),
    ("Bulgarian", "bul", ("bul", "bg", "bulgarian")),
    ("Croatian", "hrv", ("hrv", "hr", "croatian")),
    ("Serbian", "srp", ("srp", "sr", "serbian")),
    ("Slovenian", "slv", ("slv", "sl", "slovenian")),
    ("Greek", "gre", ("gre", "ell", "el", "greek")),
    ("Turkish", "tur", ("tur", "tr", "turkish")),
    ("Ukrainian", "ukr", ("ukr", "uk", "ukrainian")),
    ("Arabic", "ara", ("ara", "ar", "arabic")),
    ("Hebrew", "heb", ("heb", "he", "iw", "hebrew")),
    ("Persian", "per", ("per", "fas", "fa", "persian", "farsi")),
    ("Hindi", "hin", ("hin", "hi", "hindi")),
    ("Bengali", "ben", ("ben", "bn", "bengali")),
    ("Tamil", "tam", ("tam", "ta", "tamil")),
    ("Telugu", "tel", ("tel", "te", "telugu")),
    ("Thai", "tha", ("tha", "th", "thai")),
    ("Vietnamese", "vie", ("vie", "vi", "vietnamese")),
    ("Indonesian", "ind", ("ind", "id", "in", "indonesian")),
    ("Malay", "may", ("may", "msa", "ms", "malay")),
    ("Filipino", "fil", ("fil", "tgl", "tl", "filipino", "tagalog")),
    ("Catalan", "cat", ("cat", "ca", "catalan")),
    ("Basque", "baq", ("baq", "eus", "eu", "basque")),
    ("Galician", "glg", ("glg", "gl", "galician")),
    ("Irish", "gle", ("gle", "ga", "irish")),
    ("Welsh", "wel", ("wel", "cym", "cy", "welsh")),
    ("Scottish Gaelic", "gla", ("gla", "gd", "gaelic")),
    ("Latin", "lat", ("lat", "la", "latin")),
    ("Estonian", "est", ("est", "et", "estonian")),
    ("Latvian", "lav", ("lav", "lv", "latvian")),
    ("Lithuanian", "lit", ("lit", "lt", "lithuanian")),
    ("Malayalam", "mal", ("mal", "ml", "malayalam")),
    ("Marathi", "mar", ("mar", "mr", "marathi")),
    ("Punjabi", "pan", ("pan", "pa", "punjabi")),
    ("Urdu", "urd", ("urd", "ur", "urdu")),
    ("Swahili", "swa", ("swa", "sw", "swahili")),
    ("Afrikaans", "afr", ("afr", "af", "afrikaans")),
    ("Undetermined", "und", ("und", "undetermined")),
)


def resolve_language_input(raw: str) -> Optional[tuple[str, str]]:
    """Resolve a language name, ISO-639-1, or ISO-639-2 code into (Display Name, iso_639_2)."""
    text = " ".join((raw or "").strip().lower().split())
    if not text:
        return None
    # Also accept strings like "Swedish (swe)"
    paren = re.match(r"^.*?\(([a-z]{2,3})\)$", text)
    candidates = [text]
    if paren:
        candidates.insert(0, paren.group(1))

    for cand in candidates:
        for display_name, iso_code, aliases in ISO_639_2_CATALOG:
            if cand == display_name.lower() or cand == iso_code or cand in aliases:
                return display_name, iso_code
    return None


def normalize_language_code(raw: str) -> str:
    """Normalize any display name, ISO-639-1, or ISO-639-2/T/B code to canonical ISO-639-2/B."""
    cleaned = (raw or "").strip().lower()
    if not cleaned:
        return "und"
    resolved = resolve_language_input(cleaned)
    if resolved:
        return resolved[1]
    return cleaned


def extended_catalog_languages() -> list[tuple[str, str]]:
    """Return (Display Name, ISO-639-2) for catalog languages not in COMMON_LANGUAGES, Undetermined last."""
    common_codes = {code for _, code in COMMON_LANGUAGES}
    extras = [
        (name, code)
        for name, code, _aliases in ISO_639_2_CATALOG
        if code not in common_codes and code != "und"
    ]
    extras.sort(key=lambda pair: pair[0].lower())
    if "und" not in common_codes:
        extras.append(("Undetermined", "und"))
    return extras


def language_display_name(iso_code: str) -> str:
    """Return user-friendly language name for an ISO-639-2 code (or uppercase code if custom)."""
    cleaned = (iso_code or "").strip().lower()
    if not cleaned:
        return "(None)"
    matched = resolve_language_input(cleaned)
    return matched[0] if matched else cleaned.upper()


def detect_system_language() -> tuple[str, str]:
    """Detect the OS UI/locale language as (Display Name, ISO-639-2 code), defaulting to ('English', 'eng')."""
    locale_tag = ""
    if sys.platform == "win32":
        try:
            lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            locale_tag = locale.windows_locale.get(lcid, "") or ""
        except Exception:
            locale_tag = ""
    if not locale_tag:
        try:
            loc, _enc = locale.getlocale()
            locale_tag = loc or ""
        except Exception:
            locale_tag = ""
    if locale_tag:
        base = re.split(r"[-_.]", locale_tag.strip())[0]
        resolved = resolve_language_input(base)
        if resolved:
            return resolved
    return ("English", "eng")


# Standard ISO-639-2 codes used by Plex, Jellyfin, VLC, and MPV
ISO_639_2_LANGUAGES: tuple[str, ...] = (
    "jpn",
    "eng",
    "spa",
    "fre",
    "ger",
    "ita",
    "por",
    "kor",
    "chi",
    "rus",
    "und",
)

AUDIO_MODES: tuple[tuple[str, str], ...] = (
    ("primary_only", "Primary Language Only"),
    ("dual", "Dual Audio (Primary + Secondary)"),
    ("all_non_commentary", "Keep All Non-Commentary"),
)

AUDIO_QUALITY_OPTIONS: tuple[tuple[str, str], ...] = (
    ("lossless", "Prefer Lossless (TrueHD / DTS-HD / FLAC / PCM)"),
    ("lossy", "Prefer Lossy / Smaller Size (AC3 / AAC / DTS)"),
)

SUBTITLE_MODES: tuple[tuple[str, str], ...] = (
    ("anime_subbed", "Anime Subbed (Full=Default, Signs=Forced)"),
    ("anime_dubbed", "Anime Dubbed (Signs=Default+Forced)"),
    ("sentai_three_stream", "Drop Closed Captions (Sentai 3-Stream)"),
    ("movie_standard", "Movie Standard (Forced + Full + Secondary Non-Forced)"),
    ("cc_only", "Closed Captions / SDH Only (Best Effort)"),
    ("keep_all_matching", "Keep All Matching Language Subs (Non-Forced)"),
    ("keep_all", "Keep All Subtitles (Non-Forced Only)"),
)

TITLE_STRATEGIES: tuple[tuple[str, str], ...] = (
    ("episodes_preferred", "Individual Episodes (18-35 min)"),
    ("mega_preferred", "Play-All / Multi-Episode (>60 min)"),
    ("feature_preferred", "Feature Film (Longest Title)"),
)


@dataclass(frozen=True)
class PublisherProfile:
    """Unified preset controlling disc title selection, audio/subtitle rules, and review behavior."""

    name: str
    description: str
    built_in: bool = True
    title_strategy: str = "episodes_preferred"  # "mega_preferred" | "episodes_preferred" | "feature_preferred"
    audio_mode: str = "primary_only"  # "primary_only" | "dual" | "all_non_commentary"
    audio_primary_lang: str = "jpn"
    audio_secondary_lang: str = "eng"
    audio_quality: str = "lossless"  # "lossless" | "lossy"
    exclude_commentary: bool = True
    subtitle_primary_lang: str = "eng"
    subtitle_secondary_lang: str = ""
    subtitle_mode: str = "anime_subbed"  # "anime_subbed" | "anime_dubbed" | "sentai_three_stream" | "movie_standard" | "keep_all_matching" | "keep_all"
    keep_secondary_subs_non_forced: bool = False
    pause_chapters_for_mega: bool = True
    pause_on_drift: bool = True
    always_manual_review: bool = False
    include_closed_captions: bool = False
    default_library: str = ""
    examples: str = ""
    audio_keep_languages: tuple[str, ...] = ()
    audio_default_lang: Optional[str] = None
    subtitle_keep_languages: tuple[str, ...] = ()
    subtitle_default_lang: Optional[str] = None
    include_forced_subs: bool = True

    def summary_text(self) -> str:
        """Return a concise plain-English summary of what this profile keeps, drops, and pauses on."""
        title_desc = {
            "mega_preferred": "Multi-Episode (>60m)",
            "episodes_preferred": "Individual Eps (18-35m)",
            "feature_preferred": "Feature Film",
        }.get(self.title_strategy, self.title_strategy)

        qual = "lossless" if self.audio_quality == "lossless" else "smaller lossy"
        p_lang = self.audio_primary_lang.upper()
        s_lang = self.audio_secondary_lang.upper() if self.audio_secondary_lang else ""
        if self.audio_mode == "custom_langs":
            aud_langs = [c.upper() for c in self.audio_keep_languages if c]
            if not aud_langs:
                audio_desc = f"None ({qual})"
            elif self.audio_default_lang == "":
                audio_desc = f"{', '.join(aud_langs)} (No Default, {qual})"
            else:
                def_code = (self.audio_default_lang or aud_langs[0]).upper()
                parts = [f"{c} (Default)" if c == def_code else c for c in aud_langs]
                audio_desc = f"{', '.join(parts)} ({qual})"
        elif self.audio_mode == "dual" and s_lang:
            audio_desc = f"{p_lang} (Default) + {s_lang} ({qual})"
        elif self.audio_mode == "all_non_commentary":
            if self.audio_default_lang == "":
                audio_desc = f"All non-commentary (No Default, {qual})"
            else:
                def_code = (self.audio_default_lang or self.audio_primary_lang).upper()
                audio_desc = f"All non-commentary ({def_code} Default, {qual})"
        else:
            audio_desc = f"{p_lang} only ({qual})"

        sub_p = self.subtitle_primary_lang.upper()
        sub_s = self.subtitle_secondary_lang.upper() if self.subtitle_secondary_lang else ""
        if self.subtitle_mode == "custom_langs":
            if self.subtitle_keep_languages == ("*",):
                def_note = "No Default" if not self.subtitle_default_lang else f"{self.subtitle_default_lang.upper()} Default"
                sub_desc = f"All Languages ({def_note})"
                if self.include_forced_subs:
                    sub_desc += " + Forced"
                if self.include_closed_captions:
                    sub_desc += " + CC"
            elif not self.subtitle_keep_languages:
                sub_desc = "None (No Subtitles)"
            else:
                sub_langs = [c.upper() for c in self.subtitle_keep_languages if c]
                if not self.subtitle_default_lang:
                    sub_desc = f"{', '.join(sub_langs)} (No Default)"
                else:
                    def_sub = self.subtitle_default_lang.upper()
                    parts = [f"{c} (Default)" if c == def_sub else c for c in sub_langs]
                    sub_desc = ", ".join(parts)
                if self.include_forced_subs:
                    sub_desc += " + Forced"
                if self.include_closed_captions:
                    sub_desc += " + CC"
        else:
            if self.subtitle_mode == "keep_all" and self.subtitle_default_lang == "":
                keep_all_desc = "All Languages (Non-Forced, No Default)"
            else:
                keep_all_desc = f"All Languages (Non-Forced; {sub_p} Default)" if sub_p else "All Languages (Non-Forced)"
            sub_map = {
                "anime_subbed": f"{sub_p} Full (Default) + Signs (Forced)",
                "anime_dubbed": f"{sub_p} Signs (Default+Forced)",
                "sentai_three_stream": f"{sub_p} [Signs, Full, {'Keep CC' if self.include_closed_captions else 'Drop CC'}]",
                "movie_standard": f"{sub_p} Forced & Full" + (f" + All {sub_s} (non-forced)" if (self.keep_secondary_subs_non_forced and sub_s) else ""),
                "cc_only": f"{sub_p} CC / SDH Only (best effort)",
                "keep_all_matching": f"All {sub_p}" + (f"+{sub_s}" if (self.keep_secondary_subs_non_forced and sub_s) else "") + " (non-forced)",
                "keep_all": keep_all_desc,
            }
            sub_desc = sub_map.get(self.subtitle_mode, self.subtitle_mode)
            if self.include_closed_captions and self.subtitle_mode not in ("sentai_three_stream", "cc_only", "keep_all_matching", "keep_all"):
                sub_desc += " + CC (best effort)"

        if self.always_manual_review:
            rev_desc = "Always pause for review"
        elif self.pause_on_drift and self.pause_chapters_for_mega:
            rev_desc = "Pause on Multi-Ep or Drift"
        elif self.pause_on_drift:
            rev_desc = "Pause on Drift only"
        elif self.pause_chapters_for_mega:
            rev_desc = "Pause on Multi-Ep only"
        else:
            rev_desc = "Unattended"

        tag = "Built-in" if self.built_in else "Custom"
        ex_prefix = f"Best for: {self.examples}  •  " if self.examples else ""
        lib_suffix = f"  |  Library: {self.default_library}" if self.default_library else ""
        return (
            f"[{tag}] {ex_prefix}Titles: {title_desc}  |  Audio: {audio_desc}"
            f"  |  Subs: {sub_desc}  |  Review: {rev_desc}{lib_suffix}"
        )

    @classmethod
    def from_dict(cls, raw: dict, built_in: bool = False) -> "PublisherProfile":
        raw_aud_keep = raw.get("audio_keep_languages") or ()
        aud_keep = tuple(
            dict.fromkeys(
                "*" if str(x).strip() == "*" else normalize_language_code(str(x))
                for x in raw_aud_keep
                if str(x).strip()
            )
        )
        raw_sub_keep = raw.get("subtitle_keep_languages") or ()
        sub_keep = tuple(
            dict.fromkeys(
                "*" if str(x).strip() == "*" else normalize_language_code(str(x))
                for x in raw_sub_keep
                if str(x).strip()
            )
        )
        raw_aud_def = raw.get("audio_default_lang", None)
        if raw_aud_def is None:
            aud_def: Optional[str] = None
        else:
            aud_def_s = str(raw_aud_def).strip()
            aud_def = "" if not aud_def_s else normalize_language_code(aud_def_s)

        raw_sub_def = raw.get("subtitle_default_lang", None)
        if raw_sub_def is None:
            sub_def: Optional[str] = None
        else:
            sub_def_s = str(raw_sub_def).strip()
            sub_def = "" if not sub_def_s else normalize_language_code(sub_def_s)

        return cls(
            name=str(raw.get("name", "Custom Profile")).strip() or "Custom Profile",
            description=str(raw.get("description", "")).strip(),
            built_in=built_in,
            title_strategy=str(raw.get("title_strategy", "episodes_preferred")),
            audio_mode=str(raw.get("audio_mode", "dual")),
            audio_primary_lang=str(raw.get("audio_primary_lang", "jpn")).lower(),
            audio_secondary_lang=str(raw.get("audio_secondary_lang", "eng")).lower(),
            audio_quality=str(raw.get("audio_quality", "lossless")),
            exclude_commentary=bool(raw.get("exclude_commentary", True)),
            subtitle_primary_lang=str(raw.get("subtitle_primary_lang", "eng")).lower(),
            subtitle_secondary_lang=str(raw.get("subtitle_secondary_lang", "")).lower(),
            subtitle_mode=str(raw.get("subtitle_mode", "anime_subbed")),
            keep_secondary_subs_non_forced=bool(raw.get("keep_secondary_subs_non_forced", False)),
            pause_chapters_for_mega=bool(raw.get("pause_chapters_for_mega", True)),
            pause_on_drift=bool(raw.get("pause_on_drift", True)),
            always_manual_review=bool(raw.get("always_manual_review", False)),
            include_closed_captions=bool(raw.get("include_closed_captions", False)),
            default_library=str(raw.get("default_library", "")).strip(),
            examples=str(raw.get("examples", "")).strip(),
            audio_keep_languages=aud_keep,
            audio_default_lang=aud_def,
            subtitle_keep_languages=sub_keep,
            subtitle_default_lang=sub_def,
            include_forced_subs=bool(raw.get("include_forced_subs", True)),
        )


@dataclass(frozen=True)
class ManualAudioSubOverride:
    """One-off per-disc multi-language audio & subtitle overrides for Tab 1 (never persisted to disk)."""

    audio_keep_all: bool = False
    audio_languages: tuple[str, ...] = ("jpn",)
    audio_default_lang: str = "__auto__"  # "__auto__" | "" (none) | ISO code
    audio_quality: str = "lossless"
    exclude_commentary: bool = True
    subtitle_keep_all: bool = False
    subtitle_languages: tuple[str, ...] = ("eng",)
    subtitle_default_lang: str = ""  # "" (none / off by default) | ISO code
    include_forced_subs: bool = True
    include_closed_captions: bool = False

    @classmethod
    def from_profile(cls, profile: PublisherProfile) -> "ManualAudioSubOverride":
        # Audio
        if profile.audio_mode == "all_non_commentary":
            aud_keep_all = True
            aud_langs: tuple[str, ...] = ()
            if profile.audio_default_lang == "":
                aud_default = ""
            elif profile.audio_default_lang:
                aud_default = normalize_language_code(profile.audio_default_lang)
            elif profile.audio_primary_lang:
                aud_default = normalize_language_code(profile.audio_primary_lang)
            else:
                aud_default = "__auto__"
        elif profile.audio_mode == "custom_langs":
            aud_keep_all = False
            aud_langs = tuple(
                dict.fromkeys(
                    normalize_language_code(c) for c in profile.audio_keep_languages if c and c != "*"
                )
            )
            if profile.audio_default_lang is None:
                aud_default = "__auto__"
            elif profile.audio_default_lang == "":
                aud_default = ""
            else:
                aud_default = normalize_language_code(profile.audio_default_lang)
        else:
            aud_keep_all = False
            ordered_aud: list[str] = []
            if profile.audio_primary_lang:
                ordered_aud.append(normalize_language_code(profile.audio_primary_lang))
            if profile.audio_mode == "dual" and profile.audio_secondary_lang:
                sec = normalize_language_code(profile.audio_secondary_lang)
                if sec not in ordered_aud:
                    ordered_aud.append(sec)
            aud_langs = tuple(ordered_aud)
            aud_default = normalize_language_code(profile.audio_primary_lang) if profile.audio_primary_lang else "__auto__"

        # Subtitles
        if profile.subtitle_mode == "keep_all":
            sub_keep_all = True
            sub_langs: tuple[str, ...] = ()
            if profile.subtitle_default_lang == "":
                sub_default = ""
            elif profile.subtitle_default_lang:
                sub_default = normalize_language_code(profile.subtitle_default_lang)
            elif profile.subtitle_primary_lang:
                sub_default = normalize_language_code(profile.subtitle_primary_lang)
            else:
                sub_default = ""
            inc_forced = False
        elif profile.subtitle_mode == "custom_langs":
            if profile.subtitle_keep_languages == ("*",):
                sub_keep_all = True
                sub_langs = ()
            else:
                sub_keep_all = False
                sub_langs = tuple(
                    dict.fromkeys(
                        normalize_language_code(c) for c in profile.subtitle_keep_languages if c and c != "*"
                    )
                )
            sub_default = "" if not profile.subtitle_default_lang else normalize_language_code(profile.subtitle_default_lang)
            inc_forced = bool(profile.include_forced_subs)
        else:
            sub_keep_all = False
            ordered_sub: list[str] = []
            if profile.subtitle_primary_lang:
                ordered_sub.append(normalize_language_code(profile.subtitle_primary_lang))
            if profile.keep_secondary_subs_non_forced and profile.subtitle_secondary_lang:
                sec_sub = normalize_language_code(profile.subtitle_secondary_lang)
                if sec_sub not in ordered_sub:
                    ordered_sub.append(sec_sub)
            sub_langs = tuple(ordered_sub)
            sub_default = normalize_language_code(profile.subtitle_primary_lang) if profile.subtitle_primary_lang else ""
            inc_forced = profile.subtitle_mode not in ("keep_all_matching", "keep_all")

        return cls(
            audio_keep_all=aud_keep_all,
            audio_languages=aud_langs,
            audio_default_lang=aud_default,
            audio_quality=profile.audio_quality,
            exclude_commentary=bool(profile.exclude_commentary),
            subtitle_keep_all=sub_keep_all,
            subtitle_languages=sub_langs,
            subtitle_default_lang=sub_default,
            include_forced_subs=inc_forced,
            include_closed_captions=bool(profile.include_closed_captions),
        )

    def apply_to_profile(self, base: PublisherProfile) -> PublisherProfile:
        aud_langs = tuple(
            dict.fromkeys(normalize_language_code(c) for c in self.audio_languages if str(c).strip())
        )
        sub_langs = tuple(
            dict.fromkeys(normalize_language_code(c) for c in self.subtitle_languages if str(c).strip())
        )
        if self.audio_default_lang == "__auto__":
            aud_default: Optional[str] = None
        elif self.audio_default_lang == "":
            aud_default = ""
        else:
            aud_default = normalize_language_code(self.audio_default_lang)

        if self.audio_keep_all:
            audio_mode = "all_non_commentary"
            audio_keep_languages: tuple[str, ...] = ()
            audio_primary = aud_default if aud_default else (base.audio_primary_lang or "jpn")
            audio_secondary = ""
        else:
            audio_mode = "custom_langs"
            audio_keep_languages = aud_langs
            audio_primary = aud_default if aud_default else (aud_langs[0] if aud_langs else (base.audio_primary_lang or "jpn"))
            audio_secondary = aud_langs[1] if len(aud_langs) > 1 else ""

        sub_default = "" if not self.subtitle_default_lang else normalize_language_code(self.subtitle_default_lang)
        sub_primary = sub_default or (sub_langs[0] if sub_langs else "")
        sub_secondary = sub_langs[1] if len(sub_langs) > 1 else ""

        eff_name = base.name if base.name.endswith(" (One-Off)") else f"{base.name} (One-Off)"
        return PublisherProfile(
            name=eff_name,
            description=base.description,
            examples=base.examples,
            built_in=base.built_in,
            title_strategy=base.title_strategy,
            audio_mode=audio_mode,
            audio_primary_lang=audio_primary,
            audio_secondary_lang=audio_secondary,
            audio_quality=self.audio_quality or base.audio_quality,
            exclude_commentary=bool(self.exclude_commentary),
            subtitle_primary_lang=sub_primary,
            subtitle_secondary_lang=sub_secondary,
            subtitle_mode="custom_langs",
            keep_secondary_subs_non_forced=len(sub_langs) > 1,
            pause_chapters_for_mega=bool(base.pause_chapters_for_mega),
            pause_on_drift=True,
            always_manual_review=bool(base.always_manual_review),
            include_closed_captions=bool(self.include_closed_captions),
            default_library=base.default_library,
            audio_keep_languages=audio_keep_languages,
            audio_default_lang=aud_default,
            subtitle_keep_languages=("*",) if self.subtitle_keep_all else sub_langs,
            subtitle_default_lang=sub_default,
            include_forced_subs=bool(self.include_forced_subs),
        )


BUILTIN_PROFILES: dict[str, PublisherProfile] = {
    "Play-All / Multi-Episode": PublisherProfile(
        name="Play-All / Multi-Episode",
        description="Single >60 min play-all title + pause to split chapters; Japanese lossless audio + English Full & Signs subs.",
        examples="Discotek, Aniplex",
        built_in=True,
        title_strategy="mega_preferred",
        audio_mode="primary_only",
        audio_primary_lang="jpn",
        audio_secondary_lang="",
        audio_quality="lossless",
        exclude_commentary=True,
        subtitle_primary_lang="eng",
        subtitle_secondary_lang="",
        subtitle_mode="anime_subbed",
        keep_secondary_subs_non_forced=False,
        pause_chapters_for_mega=True,
        pause_on_drift=True,
        always_manual_review=False,
    ),
    "Individual Episodes — Standard": PublisherProfile(
        name="Individual Episodes — Standard",
        description="18-35 min episode titles; Japanese lossless audio + largest English subtitle as Full Dialogue.",
        examples="Crunchyroll, Funimation",
        built_in=True,
        title_strategy="episodes_preferred",
        audio_mode="primary_only",
        audio_primary_lang="jpn",
        audio_secondary_lang="",
        audio_quality="lossless",
        exclude_commentary=True,
        subtitle_primary_lang="eng",
        subtitle_secondary_lang="",
        subtitle_mode="anime_subbed",
        keep_secondary_subs_non_forced=False,
        pause_chapters_for_mega=True,
        pause_on_drift=True,
        always_manual_review=False,
    ),
    "Individual Episodes — Drop CC": PublisherProfile(
        name="Individual Episodes — Drop CC",
        description="18-35 min episode titles; Japanese lossless audio + Sentai 3-stream English sub CC drop.",
        examples="Sentai",
        built_in=True,
        title_strategy="episodes_preferred",
        audio_mode="primary_only",
        audio_primary_lang="jpn",
        audio_secondary_lang="",
        audio_quality="lossless",
        exclude_commentary=True,
        subtitle_primary_lang="eng",
        subtitle_secondary_lang="",
        subtitle_mode="sentai_three_stream",
        keep_secondary_subs_non_forced=False,
        pause_chapters_for_mega=True,
        pause_on_drift=True,
        always_manual_review=False,
    ),
    "Feature Film / Movie": PublisherProfile(
        name="Feature Film / Movie",
        description="Longest feature film title; English lossless (Default) + Japanese audio + English Forced/Full & all Japanese subs.",
        examples="Anime & Live-Action Movies",
        built_in=True,
        title_strategy="feature_preferred",
        audio_mode="dual",
        audio_primary_lang="eng",
        audio_secondary_lang="jpn",
        audio_quality="lossless",
        exclude_commentary=True,
        subtitle_primary_lang="eng",
        subtitle_secondary_lang="jpn",
        subtitle_mode="movie_standard",
        keep_secondary_subs_non_forced=True,
        pause_chapters_for_mega=False,
        pause_on_drift=True,
        always_manual_review=False,
        default_library="Movies",
    ),
    "General TV — Dual Audio": PublisherProfile(
        name="General TV — Dual Audio",
        description="Safe out-of-the-box starter keeping both English (Default) and Japanese audio + English subtitles.",
        examples="Starter Default — Both Languages",
        built_in=True,
        title_strategy="episodes_preferred",
        audio_mode="dual",
        audio_primary_lang="eng",
        audio_secondary_lang="jpn",
        audio_quality="lossless",
        exclude_commentary=True,
        subtitle_primary_lang="eng",
        subtitle_secondary_lang="",
        subtitle_mode="anime_subbed",
        keep_secondary_subs_non_forced=False,
        pause_chapters_for_mega=True,
        pause_on_drift=True,
        always_manual_review=False,
    ),
    "Manual (Full Review)": PublisherProfile(
        name="Manual (Full Review)",
        description="Always pauses after inspection for interactive track & chapter review on commentary or unusual discs.",
        examples="Commentary & Unusual Discs",
        built_in=True,
        title_strategy="episodes_preferred",
        audio_mode="primary_only",
        audio_primary_lang="jpn",
        audio_secondary_lang="",
        audio_quality="lossless",
        exclude_commentary=True,
        subtitle_primary_lang="eng",
        subtitle_secondary_lang="",
        subtitle_mode="anime_subbed",
        keep_secondary_subs_non_forced=False,
        pause_chapters_for_mega=True,
        pause_on_drift=True,
        always_manual_review=True,
    ),
}

# Preserve backward compatibility for existing v2.1 & v2.2 config.json files
LEGACY_PROFILE_NAME_MAP: dict[str, str] = {
    "Discotek / Aniplex": "Play-All / Multi-Episode",
    "Play-All / Multi-Episode Discs (e.g. Discotek, Aniplex)": "Play-All / Multi-Episode",
    "Crunchyroll / Funimation": "Individual Episodes — Standard",
    "Individual Episodes — Standard (e.g. Crunchyroll, Funimation)": "Individual Episodes — Standard",
    "Sentai": "Individual Episodes — Drop CC",
    "Individual Episodes — Drop CC (e.g. Sentai)": "Individual Episodes — Drop CC",
    "Movie (Standard)": "Feature Film / Movie",
    "General TV — Dual Audio (Starter)": "General TV — Dual Audio",
}

# Keep PROFILES exported for backward compatibility
PROFILES: dict[str, PublisherProfile] = BUILTIN_PROFILES


def resolve_app_config_dir(base_dir: Path) -> Path:
    """Resolve persistent config directory (honors RIPDECK_CONFIG_DIR for Docker/Linux)."""
    env_dir = (os.environ.get("RIPDECK_CONFIG_DIR") or "").strip()
    if env_dir:
        return Path(env_dir)
    sub_cfg = base_dir / "config"
    if sub_cfg.is_dir() and ((sub_cfg / "config.json").is_file() or (sub_cfg / "profiles.json").is_file()):
        return sub_cfg
    return base_dir


@dataclass
class LibraryPathStatus:
    """Result of probing a library or staging directory for existence, writability, and mount health."""

    path: str
    exists: bool
    writable: bool
    subfolder_count: int = 0
    free_bytes: int = 0
    suspicious_empty_mount: bool = False
    error: str = ""
    stale_mount: bool = False


_T = TypeVar("_T")


def run_with_timeout(
    fn: Callable[[], _T],
    timeout_s: float,
    default: _T,
) -> tuple[bool, _T]:
    """Run fn() on a daemon thread with a hard wall-clock timeout.

    Unlike ThreadPoolExecutor context managers, this never joins a thread that
    is wedged in kernel D-state on a hung NFS/SMB mount. Returns (completed, value).
    """
    done = threading.Event()
    box: dict[str, Any] = {}

    def _target() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:  # pragma: no cover - surfaced on caller thread
            box["exc"] = exc
        finally:
            done.set()

    t = threading.Thread(target=_target, name="ripdeck-fs-probe", daemon=True)
    t.start()
    if not done.wait(max(0.001, float(timeout_s))):
        return False, default
    if "exc" in box:
        raise box["exc"]
    return True, box.get("value", default)


def _is_stale_file_handle(exc: BaseException) -> bool:
    err_no = getattr(exc, "errno", None)
    estale = getattr(errno, "ESTALE", None)
    if estale is not None and err_no == estale:
        return True
    return "stale file handle" in str(exc).lower()


def check_library_path(root_dir: str | Path, *, quick: bool = False) -> LibraryPathStatus:
    """Check whether a library/staging path exists, is writable, and looks mounted."""
    raw = str(root_dir or "").strip()
    if not raw:
        return LibraryPathStatus(path="", exists=False, writable=False, error="Path is empty.")
    p = Path(raw)
    try:
        st_info = os.stat(p)
    except FileNotFoundError:
        return LibraryPathStatus(path=str(p), exists=False, writable=False, error="Directory does not exist.")
    except NotADirectoryError:
        return LibraryPathStatus(path=str(p), exists=False, writable=False, error="Path is not a directory.")
    except OSError as exc:
        if _is_stale_file_handle(exc):
            return LibraryPathStatus(
                path=str(p),
                exists=False,
                writable=False,
                stale_mount=True,
                error="Stale file handle — NAS/NFS mount dropped or remounted.",
            )
        return LibraryPathStatus(
            path=str(p),
            exists=False,
            writable=False,
            error=f"Cannot access directory ({exc.strerror or exc}).",
        )
    if not stat.S_ISDIR(st_info.st_mode):
        return LibraryPathStatus(path=str(p), exists=False, writable=False, error="Path exists but is not a directory.")

    subfolders = 0
    try:
        with os.scandir(p) as it:
            for entry in it:
                if entry.name.startswith("."):
                    continue
                try:
                    if entry.is_dir():
                        subfolders += 1
                        if quick:
                            break
                except OSError:
                    continue
    except OSError as exc:
        if _is_stale_file_handle(exc):
            return LibraryPathStatus(
                path=str(p),
                exists=True,
                writable=False,
                stale_mount=True,
                error="Stale file handle — NAS/NFS mount dropped or remounted.",
            )
        return LibraryPathStatus(
            path=str(p),
            exists=True,
            writable=False,
            error=f"Cannot list directory ({exc.strerror or exc}).",
        )

    writable = False
    write_err = ""
    stale_mount = False
    probe = p / f".ripdeck_write_test_{os.getpid()}_{threading.get_ident()}"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        writable = True
    except OSError as exc:
        if _is_stale_file_handle(exc):
            stale_mount = True
            write_err = "Stale file handle — NAS/NFS mount dropped or remounted."
        else:
            write_err = str(exc)

    free_bytes = 0
    try:
        free_bytes = shutil.disk_usage(p).free
    except OSError:
        pass

    norm = str(p).replace("\\", "/")
    suspicious_empty = bool(
        subfolders == 0
        and (norm.startswith("/media/") or norm.startswith("/mnt/"))
        and not os.path.ismount(p)
    )
    return LibraryPathStatus(
        path=str(p),
        exists=True,
        writable=writable,
        subfolder_count=subfolders,
        free_bytes=free_bytes,
        suspicious_empty_mount=suspicious_empty,
        error=write_err,
        stale_mount=stale_mount,
    )


@dataclass
class PreRipPreflightResult:
    """Result of off-thread pre-rip NAS/filesystem checks."""

    dest_probe_path: str = ""
    dest_status: Optional[LibraryPathStatus] = None
    dest_timed_out: bool = False
    low_space_warnings: list[str] = field(default_factory=list)
    existing_episodes: list[int] = field(default_factory=list)
    extra_next_numbers: dict[str, int] = field(default_factory=dict)
    extra_existing_numbers: dict[str, list[int]] = field(default_factory=dict)
    elapsed_s: float = 0.0


def _resolve_existing_ancestor(path: Path) -> Path:
    probe = path
    try:
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
    except OSError:
        return probe
    return probe


def run_prerip_preflight(
    *,
    dest_root: Path,
    override_dir: str,
    staging_dir: Path,
    main_out_dir: Path,
    extras_out_dir: Path,
    direct_rip_on: bool,
    needed_bytes: int,
    check_episodes: bool,
    season: int,
    extra_types: list[str],
    queued_extra_max_by_type: dict[str, int],
    path_checker: Callable[..., LibraryPathStatus] = check_library_path,
    disk_usage_fn: Callable[[Path], Any] = shutil.disk_usage,
    episode_detector: Optional[Callable[[Path, int], tuple[int, list[int]]]] = None,
    extra_detector: Optional[Callable[..., int]] = None,
    extra_existing_detector: Optional[Callable[[Path, str], list[int]]] = None,
) -> PreRipPreflightResult:
    """Execute all pre-rip filesystem probes (safe to run on a background daemon thread)."""
    t0 = time.monotonic()
    res = PreRipPreflightResult()

    # 1. Local staging free-space check first (instant on local SSD)
    if needed_bytes > 0 and not direct_rip_on:
        try:
            st_probe = _resolve_existing_ancestor(staging_dir)
            if st_probe.exists():
                free_bytes = disk_usage_fn(st_probe).free
                if free_bytes < int(needed_bytes * 1.05):
                    res.low_space_warnings.append(
                        f"• Staging ({st_probe}): {free_bytes / (1024 ** 3):.1f} GB free, "
                        f"need ~{needed_bytes / (1024 ** 3):.1f} GB"
                    )
        except OSError:
            pass

    # 2. Destination folder / mount writability probe
    dest_probe = _resolve_existing_ancestor(dest_root) if override_dir else dest_root
    res.dest_probe_path = str(dest_probe)
    try:
        st = path_checker(dest_probe, quick=True)
    except TypeError:
        st = path_checker(dest_probe)
    res.dest_status = st

    # 3. Remaining NAS reads only if destination exists
    if st.exists:
        if needed_bytes > 0:
            try:
                out_probe = _resolve_existing_ancestor(main_out_dir)
                if out_probe == dest_probe and st.free_bytes > 0:
                    free_bytes = st.free_bytes
                elif out_probe.exists():
                    free_bytes = disk_usage_fn(out_probe).free
                else:
                    free_bytes = -1
                if 0 <= free_bytes < int(needed_bytes * 1.05):
                    res.low_space_warnings.append(
                        f"• Output ({out_probe}): {free_bytes / (1024 ** 3):.1f} GB free, "
                        f"need ~{needed_bytes / (1024 ** 3):.1f} GB"
                    )
            except OSError:
                pass

        if check_episodes and episode_detector is not None:
            try:
                _, existing_eps = episode_detector(main_out_dir, season)
                res.existing_episodes = list(existing_eps)
            except OSError:
                res.existing_episodes = []

        if extra_types and (extra_detector is not None or extra_existing_detector is not None):
            seen_types: set[str] = set()
            for etype in extra_types:
                if etype in seen_types:
                    continue
                seen_types.add(etype)
                q_max = max(0, int(queued_extra_max_by_type.get(etype, 0) or 0))
                try:
                    if extra_existing_detector is not None:
                        existing_nums = list(extra_existing_detector(extras_out_dir, etype))
                        res.extra_existing_numbers[etype] = existing_nums
                        if extra_detector is not None:
                            res.extra_next_numbers[etype] = extra_detector(extras_out_dir, etype, queued_max=q_max)
                        else:
                            res.extra_next_numbers[etype] = max(max(existing_nums, default=0), q_max) + 1
                    else:
                        res.extra_next_numbers[etype] = extra_detector(extras_out_dir, etype, queued_max=q_max)
                except OSError:
                    res.extra_existing_numbers[etype] = []
                    res.extra_next_numbers[etype] = q_max + 1

    res.elapsed_s = time.monotonic() - t0
    return res


def run_prerip_preflight_with_timeout(
    *,
    timeout_s: float = 4.0,
    **kwargs: Any,
) -> PreRipPreflightResult:
    """Synchronous timeout-guarded wrapper around run_prerip_preflight()."""
    dest_root = Path(kwargs["dest_root"])
    extra_types: list[str] = list(kwargs.get("extra_types") or [])
    q_map: dict[str, int] = dict(kwargs.get("queued_extra_max_by_type") or {})
    fallback = PreRipPreflightResult(
        dest_probe_path=str(dest_root),
        dest_timed_out=True,
        extra_next_numbers={et: max(0, int(q_map.get(et, 0) or 0)) + 1 for et in dict.fromkeys(extra_types)},
        elapsed_s=float(timeout_s),
    )
    ok, result = run_with_timeout(lambda: run_prerip_preflight(**kwargs), timeout_s, fallback)
    return result if ok else fallback


class ProfileManager:
    """Manages read-only built-in profiles and user custom profiles in profiles.json."""

    def __init__(self, profiles_path: Optional[Path] = None) -> None:
        self.base_dir = Path(__file__).resolve().parent
        cfg_dir = resolve_app_config_dir(self.base_dir)
        self.profiles_path = Path(profiles_path) if profiles_path else cfg_dir / "profiles.json"
        self.custom_profiles: dict[str, PublisherProfile] = {}
        self.load()

    def load(self) -> dict[str, PublisherProfile]:
        self.custom_profiles.clear()
        if not self.profiles_path.is_file():
            return self.custom_profiles
        try:
            raw = json.loads(self.profiles_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return self.custom_profiles

        items = raw.get("profiles", raw) if isinstance(raw, dict) else raw
        if isinstance(items, dict):
            for name, data in items.items():
                if isinstance(data, dict) and name not in BUILTIN_PROFILES:
                    data = dict(data)
                    data.setdefault("name", name)
                    prof = PublisherProfile.from_dict(data, built_in=False)
                    self.custom_profiles[prof.name] = prof
        elif isinstance(items, list):
            for data in items:
                if isinstance(data, dict):
                    prof = PublisherProfile.from_dict(data, built_in=False)
                    if prof.name not in BUILTIN_PROFILES:
                        self.custom_profiles[prof.name] = prof
        return self.custom_profiles

    def save(self) -> None:
        self.profiles_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"profiles": [asdict(p) for p in self.custom_profiles.values()]}
        self.profiles_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def all_profiles(self) -> dict[str, PublisherProfile]:
        merged = dict(BUILTIN_PROFILES)
        merged.update(self.custom_profiles)
        return merged

    def profile_names(self) -> list[str]:
        return list(BUILTIN_PROFILES.keys()) + sorted(self.custom_profiles.keys())

    def visible_profile_names(self, hide_builtins: bool = False) -> list[str]:
        """Return visible profile names for main dropdowns, falling back to built-ins if no custom profiles exist."""
        if hide_builtins and self.custom_profiles:
            return sorted(self.custom_profiles.keys())
        return self.profile_names()

    def get(self, name: str) -> PublisherProfile:
        resolved = LEGACY_PROFILE_NAME_MAP.get(name, name)
        if resolved in self.custom_profiles:
            return self.custom_profiles[resolved]
        if resolved in BUILTIN_PROFILES:
            return BUILTIN_PROFILES[resolved]
        return BUILTIN_PROFILES["General TV — Dual Audio"]

    def save_custom(self, profile: PublisherProfile) -> PublisherProfile:
        clean_name = profile.name.strip()
        if not clean_name:
            raise ValueError("Profile name cannot be empty.")
        if clean_name in BUILTIN_PROFILES:
            raise ValueError(f"'{clean_name}' is a read-only built-in profile. Choose a new custom name.")
        stored = PublisherProfile(
            name=clean_name,
            description=profile.description.strip(),
            built_in=False,
            title_strategy=profile.title_strategy,
            audio_mode=profile.audio_mode,
            audio_primary_lang=profile.audio_primary_lang.lower(),
            audio_secondary_lang=profile.audio_secondary_lang.lower(),
            audio_quality=profile.audio_quality,
            exclude_commentary=profile.exclude_commentary,
            subtitle_primary_lang=profile.subtitle_primary_lang.lower(),
            subtitle_secondary_lang=profile.subtitle_secondary_lang.lower(),
            subtitle_mode=profile.subtitle_mode,
            keep_secondary_subs_non_forced=profile.keep_secondary_subs_non_forced,
            pause_chapters_for_mega=profile.pause_chapters_for_mega,
            pause_on_drift=profile.pause_on_drift,
            always_manual_review=profile.always_manual_review,
            include_closed_captions=profile.include_closed_captions,
            default_library=profile.default_library.strip(),
            examples=profile.examples.strip(),
            audio_keep_languages=tuple(profile.audio_keep_languages),
            audio_default_lang=profile.audio_default_lang,
            subtitle_keep_languages=tuple(profile.subtitle_keep_languages),
            subtitle_default_lang=profile.subtitle_default_lang,
            include_forced_subs=bool(profile.include_forced_subs),
        )
        self.custom_profiles[clean_name] = stored
        self.save()
        return stored

    def delete_custom(self, name: str) -> bool:
        if name in BUILTIN_PROFILES:
            return False
        if name in self.custom_profiles:
            del self.custom_profiles[name]
            self.save()
            return True
        return False

    def export_profile(self, name: str, dest_path: str | Path) -> None:
        prof = self.get(name)
        data = asdict(prof)
        data["built_in"] = False
        Path(dest_path).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def import_profile(self, src_path: str | Path) -> PublisherProfile:
        raw = json.loads(Path(src_path).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("Invalid profile JSON format.")
        prof = PublisherProfile.from_dict(raw, built_in=False)
        if prof.name in BUILTIN_PROFILES:
            prof = PublisherProfile.from_dict({**asdict(prof), "name": f"{prof.name} (Imported)"}, built_in=False)
        return self.save_custom(prof)


def get_profile(name: str, profile_manager: Optional[ProfileManager] = None) -> PublisherProfile:
    """Return the named PublisherProfile (migrating legacy names automatically)."""
    resolved = LEGACY_PROFILE_NAME_MAP.get(name, name)
    if profile_manager is not None:
        return profile_manager.get(resolved)
    return BUILTIN_PROFILES.get(resolved, BUILTIN_PROFILES["General TV — Dual Audio"])


def _default_media_home() -> Path:
    return Path.home() / ("Movies" if sys.platform == "darwin" else "Videos")


def neutral_default_tv_root() -> str:
    return str(_default_media_home() / "Anime")


def neutral_default_tv_shows_root() -> str:
    return str(_default_media_home() / "TV Shows")


def neutral_default_movie_root() -> str:
    return str(_default_media_home() / "Movies")


@dataclass
class AppConfig:
    """Persisted user configuration stored in config.json."""

    makemkv_path: str = DEFAULT_MAKEMKV_PATHS[0]
    mkvmerge_path: str = DEFAULT_MKVMERGE_PATHS[0]
    ffmpeg_path: str = ""
    handbrake_path: str = ""
    makemkv_profile_path: str = ""
    makemkv_directio: bool = False
    staging_dir: str = ""
    output_dir: str = ""
    anime_tv_root: str = ""
    tv_shows_root: str = ""
    movie_root: str = ""
    libraries: list[dict[str, str]] = field(default_factory=list)
    media_server_format: str = "Plex"
    metadata_provider: str = "TMDB"
    tmdb_api_key: str = ""
    omdb_api_key: str = ""
    tvdb_api_key: str = ""
    tvdb_pin: str = ""
    keep_signs_and_songs: bool = True
    convert_pcm_to_flac: bool = False
    auto_eject_after_rip: bool = True
    remind_metadata_lookup: bool = True
    default_profile: str = "General TV — Dual Audio"
    active_profile: str = "General TV — Dual Audio"
    last_library_mode: str = "Anime TV"
    force_manual_review: bool = False
    first_run_completed: bool = False
    hide_builtin_profiles: bool = False
    theme_mode: str = "System (Follow OS)"
    theme_accent: str = "Ocean Blue"
    theme_custom_accent: str = "#3b82f6"
    rip_options_expanded: bool = True
    last_series_title: str = ""
    last_season: int = 1
    last_start_episode: int = 1
    last_movie_year: str = ""
    last_imdb_id: str = ""
    compress_preset: str = "balanced_1080p_hevc"
    compress_encoder: str = ""
    compress_quality_rf: int = 20
    compress_preserve_grain: bool = False
    compress_audio_mode: str = "copy_all"
    compress_keep_all_subs: bool = True
    compress_custom_json_path: str = ""
    compress_custom_preset_name: str = ""
    compress_output_dir: str = ""
    compress_replace_original: bool = False
    auto_compress_extras: bool = False
    auto_compress_all_rips: bool = False
    remind_compress_settings: bool = True
    enable_notification_sounds: bool = True
    direct_rip_skip_remux: bool = False
    safe_single_drive_mode: bool = False
    last_backup_dir: str = ""
    last_backup_fingerprint: str = ""
    prompt_backup_on_close: bool = True

    def __post_init__(self) -> None:
        if not self.libraries:
            self.sync_libraries_from_legacy_roots()

    def _default_library_dicts(self) -> list[dict[str, str]]:
        return [
            {
                "name": "Anime TV",
                "kind": "TV",
                "root_dir": self.anime_tv_root or neutral_default_tv_root(),
            },
            {
                "name": "TV Shows",
                "kind": "TV",
                "root_dir": self.tv_shows_root or neutral_default_tv_shows_root(),
            },
            {
                "name": "Movies",
                "kind": "Movie",
                "root_dir": self.movie_root or neutral_default_movie_root(),
            },
        ]

    def library_destinations(self) -> list[LibraryDestination]:
        """Return validated LibraryDestination objects, auto-seeding defaults if empty."""
        out: list[LibraryDestination] = []
        seen: set[str] = set()
        raw_list = self.libraries if self.libraries else self._default_library_dicts()
        for entry in raw_list:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())
            kind = str(entry.get("kind") or "TV").strip()
            if kind not in LIBRARY_KINDS:
                kind = "Movie" if kind.lower() == "movie" else "TV"
            fallback_root = neutral_default_movie_root() if kind == "Movie" else neutral_default_tv_root()
            root_dir = _normalize_root_str(str(entry.get("root_dir") or ""), fallback_root)
            def_prof = str(entry.get("default_profile") or "").strip()
            out.append(LibraryDestination(name=name, kind=kind, root_dir=root_dir, default_profile=def_prof))
        if not out:
            for entry in self._default_library_dicts():
                out.append(LibraryDestination(name=entry["name"], kind=entry["kind"], root_dir=entry["root_dir"]))
        return out

    def library_names(self) -> list[str]:
        return [lib.name for lib in self.library_destinations()]

    def get_library(self, name: str) -> LibraryDestination:
        """Look up a library by exact or case-insensitive name, handling legacy 'Movie' aliases."""
        libs = self.library_destinations()
        cleaned = (name or "").strip()
        for lib in libs:
            if lib.name == cleaned:
                return lib
        lowered = cleaned.lower()
        for lib in libs:
            if lib.name.lower() == lowered:
                return lib
        if lowered == "movie":
            for lib in libs:
                if lib.kind == "Movie":
                    return lib
        return libs[0]

    def sync_legacy_roots_from_libraries(self) -> None:
        """Keep anime_tv_root, tv_shows_root, and movie_root aligned with configured libraries."""
        libs = self.library_destinations()
        tv_libs = [l for l in libs if l.kind == "TV"]
        movie_libs = [l for l in libs if l.kind == "Movie"]

        anime_match = next((l for l in tv_libs if "anime" in l.name.lower()), None)
        tv_show_match = next((l for l in tv_libs if l.name.lower() == "tv shows"), None)

        if anime_match:
            self.anime_tv_root = anime_match.root_dir
        elif tv_libs:
            self.anime_tv_root = tv_libs[0].root_dir

        if tv_show_match:
            self.tv_shows_root = tv_show_match.root_dir
        elif len(tv_libs) > 1:
            self.tv_shows_root = tv_libs[1].root_dir
        elif tv_libs:
            self.tv_shows_root = tv_libs[0].root_dir

        if movie_libs:
            self.movie_root = movie_libs[0].root_dir

    def sync_libraries_from_legacy_roots(self) -> None:
        """Update or seed Anime TV, TV Shows, and Movies entries from legacy root fields without dropping extras."""
        existing = [dict(e) for e in (self.libraries or []) if isinstance(e, dict)]
        seeded = self._default_library_dicts()
        if not existing:
            self.libraries = seeded
            return

        by_lower = {str(e.get("name") or "").strip().lower(): e for e in existing}
        for spec in seeded:
            key = spec["name"].lower()
            if key in by_lower:
                by_lower[key]["root_dir"] = spec["root_dir"]
            else:
                existing.append(spec)
        self.libraries = existing

    @classmethod
    def default(cls, base_dir: Path) -> "AppConfig":
        anime_root = neutral_default_tv_root()
        tv_root = neutral_default_tv_shows_root()
        mv_root = neutral_default_movie_root()
        fallback_makemkv = (
            DEFAULT_MAKEMKV_PATHS[0]
            if sys.platform == "win32"
            else ("/Applications/MakeMKV.app/Contents/MacOS/makemkvcon" if sys.platform == "darwin" else "")
        )
        fallback_mkvmerge = DEFAULT_MKVMERGE_PATHS[0] if sys.platform == "win32" else ""
        return cls(
            makemkv_path=detect_makemkv_path() or fallback_makemkv,
            mkvmerge_path=detect_mkvmerge_path() or fallback_mkvmerge,
            ffmpeg_path=detect_ffmpeg_path() or "",
            handbrake_path=detect_handbrake_path() or "",
            makemkv_profile_path="",
            makemkv_directio=False,
            staging_dir=str(base_dir / "staging"),
            output_dir="",
            anime_tv_root=anime_root,
            tv_shows_root=tv_root,
            movie_root=mv_root,
            libraries=[
                {"name": "Anime TV", "kind": "TV", "root_dir": anime_root},
                {"name": "TV Shows", "kind": "TV", "root_dir": tv_root},
                {"name": "Movies", "kind": "Movie", "root_dir": mv_root},
            ],
            media_server_format="Plex",
            metadata_provider="TMDB",
            tmdb_api_key="",
            omdb_api_key="",
            tvdb_api_key="",
            tvdb_pin="",
            keep_signs_and_songs=True,
            convert_pcm_to_flac=False,
            auto_eject_after_rip=True,
            remind_metadata_lookup=True,
            default_profile="General TV — Dual Audio",
            active_profile="General TV — Dual Audio",
            last_library_mode="Anime TV",
            force_manual_review=False,
            first_run_completed=False,
            hide_builtin_profiles=False,
            theme_mode="System (Follow OS)",
            theme_accent="Ocean Blue",
            theme_custom_accent="#3b82f6",
            rip_options_expanded=True,
            last_series_title="",
            last_season=1,
            last_start_episode=1,
            last_movie_year="",
            last_imdb_id="",
            compress_preset="balanced_1080p_hevc",
            compress_encoder="",
            compress_quality_rf=20,
            compress_preserve_grain=False,
            compress_audio_mode="copy_all",
            compress_keep_all_subs=True,
            compress_custom_json_path="",
            compress_custom_preset_name="",
            compress_output_dir="",
            compress_replace_original=False,
            auto_compress_extras=False,
            auto_compress_all_rips=False,
            remind_compress_settings=True,
            enable_notification_sounds=True,
            direct_rip_skip_remux=False,
        )


def resolve_tool_executable_path(raw_path: str, unix_binary_name: str) -> str:
    """Resolve macOS .app bundle paths (e.g. /Applications/MakeMKV.app) to their inner CLI binary."""
    cleaned = (raw_path or "").strip()
    if not cleaned:
        return ""
    p = Path(cleaned)
    if p.suffix.lower() == ".app":
        inner = p / "Contents" / "MacOS" / unix_binary_name
        try:
            if inner.is_file():
                return str(inner)
        except OSError:
            pass
    return cleaned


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
    return _find_executable(DEFAULT_MAKEMKV_PATHS, ("makemkvcon64.exe", "makemkvcon.exe", "makemkvcon"))


def detect_mkvmerge_path() -> Optional[str]:
    """Return an existing mkvmerge.exe path from defaults or PATH."""
    return _find_executable(DEFAULT_MKVMERGE_PATHS, ("mkvmerge.exe", "mkvmerge"))


def detect_ffmpeg_path() -> Optional[str]:
    """Return an existing ffmpeg.exe path from common locations or PATH."""
    return _find_executable(DEFAULT_FFMPEG_PATHS, ("ffmpeg.exe", "ffmpeg"))


def detect_handbrake_path() -> Optional[str]:
    """Return an existing HandBrakeCLI.exe path from common locations or PATH."""
    return _find_executable(DEFAULT_HANDBRAKE_PATHS, ("HandBrakeCLI.exe", "HandBrakeCLI"))


def find_mkvextract_path(mkvmerge_path: str) -> Optional[str]:
    """Locate mkvextract.exe alongside mkvmerge.exe or on PATH."""
    if mkvmerge_path:
        sibling = Path(mkvmerge_path).parent / "mkvextract.exe"
        if sibling.is_file():
            return str(sibling)
        sibling_unix = Path(mkvmerge_path).parent / "mkvextract"
        if sibling_unix.is_file():
            return str(sibling_unix)
    for default_dir in (
        r"C:\Program Files\MKVToolNix",
        r"C:\Program Files (x86)\MKVToolNix",
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/Applications/MKVToolNix.app/Contents/MacOS",
        str(Path.home() / "Applications" / "MKVToolNix.app" / "Contents" / "MacOS"),
        "/usr/bin",
    ):
        for exe_name in ("mkvextract.exe", "mkvextract"):
            candidate = Path(default_dir) / exe_name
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

    def __init__(self, config_path: Optional[Path] = None, profile_manager: Optional[ProfileManager] = None) -> None:
        self.base_dir = Path(__file__).resolve().parent
        cfg_dir = resolve_app_config_dir(self.base_dir)
        self.config_path = Path(config_path) if config_path else cfg_dir / "config.json"
        self.profile_manager = profile_manager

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

        raw_active = str(raw.get("active_profile", defaults.active_profile))
        migrated_active = LEGACY_PROFILE_NAME_MAP.get(raw_active, raw_active)

        raw_default = str(raw.get("default_profile", migrated_active or defaults.default_profile))
        migrated_default = LEGACY_PROFILE_NAME_MAP.get(raw_default, raw_default)

        # Existing config.json files are treated as already onboarded unless explicitly False
        first_run_done = bool(raw.get("first_run_completed", True))

        raw_libs = raw.get("libraries")
        parsed_libs: list[dict[str, str]] = []
        if isinstance(raw_libs, list):
            seen_lib_names: set[str] = set()
            for entry in raw_libs:
                if not isinstance(entry, dict):
                    continue
                lname = str(entry.get("name") or "").strip()
                if not lname or lname.lower() in seen_lib_names:
                    continue
                seen_lib_names.add(lname.lower())
                lkind = str(entry.get("kind") or "TV").strip()
                if lkind not in LIBRARY_KINDS:
                    lkind = "Movie" if lkind.lower() == "movie" else "TV"
                lroot = _normalize_root_str(
                    str(entry.get("root_dir") or ""),
                    defaults.movie_root if lkind == "Movie" else defaults.anime_tv_root,
                )
                lprof = str(entry.get("default_profile") or "").strip()
                parsed_libs.append({"name": lname, "kind": lkind, "root_dir": lroot, "default_profile": lprof})

        anime_root = _normalize_root_str(str(raw.get("anime_tv_root", defaults.anime_tv_root) or ""), defaults.anime_tv_root)
        tv_shows_root = _normalize_root_str(str(raw.get("tv_shows_root", defaults.tv_shows_root) or ""), defaults.tv_shows_root)
        movie_root = _normalize_root_str(str(raw.get("movie_root", defaults.movie_root) or ""), defaults.movie_root)

        if not parsed_libs:
            parsed_libs = [
                {"name": "Anime TV", "kind": "TV", "root_dir": anime_root},
                {"name": "TV Shows", "kind": "TV", "root_dir": tv_shows_root},
                {"name": "Movies", "kind": "Movie", "root_dir": movie_root},
            ]

        cfg = AppConfig(
            makemkv_path=str(raw.get("makemkv_path", defaults.makemkv_path)),
            mkvmerge_path=str(raw.get("mkvmerge_path", defaults.mkvmerge_path)),
            ffmpeg_path=str(raw.get("ffmpeg_path", defaults.ffmpeg_path)),
            handbrake_path=str(raw.get("handbrake_path", defaults.handbrake_path)),
            makemkv_profile_path=str(raw.get("makemkv_profile_path", defaults.makemkv_profile_path)),
            makemkv_directio=bool(raw.get("makemkv_directio", defaults.makemkv_directio)),
            staging_dir=str(raw.get("staging_dir", defaults.staging_dir) or defaults.staging_dir),
            output_dir=str(raw.get("output_dir", defaults.output_dir)),
            anime_tv_root=anime_root,
            tv_shows_root=tv_shows_root,
            movie_root=movie_root,
            libraries=parsed_libs,
            media_server_format=str(raw.get("media_server_format", defaults.media_server_format)),
            metadata_provider=str(raw.get("metadata_provider", defaults.metadata_provider)),
            tmdb_api_key=str(raw.get("tmdb_api_key", defaults.tmdb_api_key)),
            omdb_api_key=str(raw.get("omdb_api_key", defaults.omdb_api_key)),
            tvdb_api_key=str(raw.get("tvdb_api_key", defaults.tvdb_api_key)),
            tvdb_pin=str(raw.get("tvdb_pin", defaults.tvdb_pin)),
            keep_signs_and_songs=bool(raw.get("keep_signs_and_songs", defaults.keep_signs_and_songs)),
            convert_pcm_to_flac=bool(raw.get("convert_pcm_to_flac", defaults.convert_pcm_to_flac)),
            auto_eject_after_rip=bool(raw.get("auto_eject_after_rip", defaults.auto_eject_after_rip)),
            remind_metadata_lookup=bool(raw.get("remind_metadata_lookup", defaults.remind_metadata_lookup)),
            default_profile=migrated_default,
            active_profile=migrated_active,
            last_library_mode=str(raw.get("last_library_mode", defaults.last_library_mode)),
            force_manual_review=bool(raw.get("force_manual_review", defaults.force_manual_review)),
            first_run_completed=first_run_done,
            hide_builtin_profiles=bool(raw.get("hide_builtin_profiles", defaults.hide_builtin_profiles)),
            theme_mode=str(raw.get("theme_mode", defaults.theme_mode)),
            theme_accent=str(raw.get("theme_accent", defaults.theme_accent)),
            theme_custom_accent=normalize_hex_color(str(raw.get("theme_custom_accent", defaults.theme_custom_accent)), defaults.theme_custom_accent),
            rip_options_expanded=bool(raw.get("rip_options_expanded", defaults.rip_options_expanded)),
            last_series_title=str(raw.get("last_series_title", defaults.last_series_title)),
            last_season=max(1, int(raw.get("last_season", defaults.last_season) or 1)),
            last_start_episode=max(0, int(raw["last_start_episode"])) if raw.get("last_start_episode") is not None else defaults.last_start_episode,
            last_movie_year=str(raw.get("last_movie_year", defaults.last_movie_year)),
            last_imdb_id=str(raw.get("last_imdb_id", defaults.last_imdb_id)),
            compress_preset=str(raw.get("compress_preset", defaults.compress_preset) or defaults.compress_preset),
            compress_encoder=str(raw.get("compress_encoder", defaults.compress_encoder) or ""),
            compress_quality_rf=max(0, min(51, int(raw.get("compress_quality_rf", defaults.compress_quality_rf) or 20))),
            compress_preserve_grain=bool(raw.get("compress_preserve_grain", defaults.compress_preserve_grain)),
            compress_audio_mode=str(raw.get("compress_audio_mode", defaults.compress_audio_mode) or defaults.compress_audio_mode),
            compress_keep_all_subs=bool(raw.get("compress_keep_all_subs", defaults.compress_keep_all_subs)),
            compress_custom_json_path=str(raw.get("compress_custom_json_path", defaults.compress_custom_json_path)),
            compress_custom_preset_name=str(raw.get("compress_custom_preset_name", defaults.compress_custom_preset_name)),
            compress_output_dir=str(raw.get("compress_output_dir", defaults.compress_output_dir)),
            compress_replace_original=bool(raw.get("compress_replace_original", defaults.compress_replace_original)),
            auto_compress_extras=bool(raw.get("auto_compress_extras", defaults.auto_compress_extras)),
            auto_compress_all_rips=bool(raw.get("auto_compress_all_rips", defaults.auto_compress_all_rips)),
            remind_compress_settings=bool(raw.get("remind_compress_settings", defaults.remind_compress_settings)),
            enable_notification_sounds=bool(raw.get("enable_notification_sounds", defaults.enable_notification_sounds)),
            direct_rip_skip_remux=bool(raw.get("direct_rip_skip_remux", defaults.direct_rip_skip_remux)),
            safe_single_drive_mode=bool(raw.get("safe_single_drive_mode", defaults.safe_single_drive_mode)),
            last_backup_dir=str(raw.get("last_backup_dir", defaults.last_backup_dir)),
            last_backup_fingerprint=str(raw.get("last_backup_fingerprint", defaults.last_backup_fingerprint)),
            prompt_backup_on_close=bool(raw.get("prompt_backup_on_close", defaults.prompt_backup_on_close)),
        )

        valid_profiles = (
            self.profile_manager.all_profiles() if self.profile_manager is not None else BUILTIN_PROFILES
        )
        if cfg.active_profile not in valid_profiles:
            cfg.active_profile = defaults.active_profile
        if cfg.default_profile not in valid_profiles:
            cfg.default_profile = defaults.default_profile
        if cfg.media_server_format not in MEDIA_SERVER_FORMATS:
            cfg.media_server_format = "Plex"
        if cfg.metadata_provider not in METADATA_PROVIDERS:
            cfg.metadata_provider = "TMDB"

        cfg.sync_legacy_roots_from_libraries()
        valid_lib_names = cfg.library_names()
        if cfg.last_library_mode not in valid_lib_names:
            cfg.last_library_mode = cfg.get_library(cfg.last_library_mode).name

        if cfg.theme_mode not in THEME_MODES:
            cfg.theme_mode = "System (Follow OS)"
        if cfg.theme_accent != "Custom" and cfg.theme_accent not in ACCENT_PRESETS:
            cfg.theme_accent = "Ocean Blue"

        if any(_same_dir_str(cfg.output_dir, lib.root_dir) for lib in cfg.library_destinations()):
            cfg.output_dir = ""
        return cfg

    def save(self, config: AppConfig) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(asdict(config), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )


@dataclass(frozen=True)
class BackupSnapshot:
    """Metadata describing a saved config.json + profiles.json backup folder."""

    path: Path
    name: str
    timestamp_label: str
    reason: str
    has_config: bool
    has_profiles: bool
    active_profile: str = ""


def create_settings_backup(
    base_dir: Path,
    config_path: Path,
    profiles_path: Path,
    reason: str = "manual",
) -> Path:
    """Create a timestamped snapshot of config.json and profiles.json inside base_dir/backups/."""
    backups_dir = Path(base_dir) / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now()
    clean_reason = re.sub(r"[^a-zA-Z0-9_-]+", "_", (reason or "manual").strip()).strip("_") or "manual"
    base_name = f"backup_{now.strftime('%Y%m%d_%H%M%S')}_{clean_reason}"
    snap_dir = backups_dir / base_name
    suffix = 2
    while snap_dir.exists():
        snap_dir = backups_dir / f"{base_name}_{suffix}"
        suffix += 1
    snap_dir.mkdir(parents=True, exist_ok=True)

    has_cfg = False
    active_prof = ""
    if config_path.is_file():
        shutil.copy2(config_path, snap_dir / "config.json")
        has_cfg = True
        try:
            parsed = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                active_prof = str(parsed.get("active_profile", ""))
        except (OSError, json.JSONDecodeError):
            pass

    has_prof = False
    if profiles_path.is_file():
        shutil.copy2(profiles_path, snap_dir / "profiles.json")
        has_prof = True

    manifest = {
        "reason": clean_reason,
        "created_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "has_config": has_cfg,
        "has_profiles": has_prof,
        "active_profile": active_prof,
    }
    (snap_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return snap_dir


_FINGERPRINT_IGNORED_KEYS = frozenset({
    "last_backup_dir",
    "last_backup_fingerprint",
    "prompt_backup_on_close",
    "last_series_title",
    "last_season",
    "last_start_episode",
    "last_movie_year",
    "last_imdb_id",
    "output_dir",
    "last_library_mode",
    "rip_options_expanded",
})


def compute_settings_fingerprint(config_path: Path, profiles_path: Path) -> str:
    """Return a stable SHA-256 fingerprint of config.json and profiles.json (ignoring backup metadata & transient UI state)."""
    h = hashlib.sha256()
    if config_path.is_file():
        try:
            raw = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                filtered = {
                    k: v
                    for k, v in raw.items()
                    if k not in _FINGERPRINT_IGNORED_KEYS
                }
                h.update(json.dumps(filtered, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        except (OSError, json.JSONDecodeError):
            h.update(config_path.read_bytes())
    h.update(b"\x00")
    if profiles_path.is_file():
        try:
            h.update(profiles_path.read_bytes())
        except OSError:
            pass
    return h.hexdigest()


def export_settings_backup(
    dest_dir: Path,
    config_path: Path,
    profiles_path: Path,
    reason: str = "export",
) -> Path:
    """Export a timestamped RipDeck_Backup_* folder (config.json, profiles.json, manifest.json) into dest_dir."""
    root = Path(dest_dir)
    root.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    base_name = f"RipDeck_Backup_{now.strftime('%Y%m%d_%H%M%S')}"
    out_dir = root / base_name
    suffix = 2
    while out_dir.exists():
        out_dir = root / f"{base_name}_{suffix}"
        suffix += 1
    out_dir.mkdir(parents=True, exist_ok=True)

    has_cfg = False
    active_prof = ""
    if config_path.is_file():
        shutil.copy2(config_path, out_dir / "config.json")
        has_cfg = True
        try:
            parsed = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                active_prof = str(parsed.get("active_profile", ""))
        except (OSError, json.JSONDecodeError):
            pass

    has_prof = False
    if profiles_path.is_file():
        shutil.copy2(profiles_path, out_dir / "profiles.json")
        has_prof = True

    manifest = {
        "reason": reason,
        "created_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "has_config": has_cfg,
        "has_profiles": has_prof,
        "active_profile": active_prof,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return out_dir


def list_settings_backups(base_dir: Path) -> list[BackupSnapshot]:
    """Return available config/profiles backup snapshots ordered newest-first."""
    backups_dir = Path(base_dir) / "backups"
    if not backups_dir.is_dir():
        return []

    snapshots: list[BackupSnapshot] = []
    for entry in sorted(backups_dir.iterdir(), key=lambda p: p.name, reverse=True):
        if not entry.is_dir():
            continue
        cfg_file = entry / "config.json"
        prof_file = entry / "profiles.json"
        man_file = entry / "manifest.json"
        if not cfg_file.is_file() and not prof_file.is_file() and not man_file.is_file():
            continue

        reason = "backup"
        ts_label = entry.name
        active_prof = ""
        if man_file.is_file():
            try:
                man = json.loads(man_file.read_text(encoding="utf-8"))
                if isinstance(man, dict):
                    reason = str(man.get("reason", reason))
                    ts_label = str(man.get("created_at", ts_label))
                    active_prof = str(man.get("active_profile", ""))
            except (OSError, json.JSONDecodeError):
                pass

        snapshots.append(
            BackupSnapshot(
                path=entry,
                name=entry.name,
                timestamp_label=ts_label,
                reason=reason,
                has_config=cfg_file.is_file(),
                has_profiles=prof_file.is_file(),
                active_profile=active_prof,
            )
        )
    return snapshots


def restore_settings_backup(
    snapshot_dir: Path,
    config_path: Path,
    profiles_path: Path,
) -> tuple[bool, bool]:
    """Restore config.json and profiles.json from a snapshot folder."""
    snap = Path(snapshot_dir)
    if not snap.is_dir():
        raise FileNotFoundError(f"Backup folder not found: {snap}")

    restored_cfg = False
    restored_prof = False
    snap_cfg = snap / "config.json"
    snap_prof = snap / "profiles.json"

    if snap_cfg.is_file():
        config_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(snap_cfg, config_path)
        restored_cfg = True

    if snap_prof.is_file():
        profiles_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(snap_prof, profiles_path)
        restored_prof = True
    else:
        man_file = snap / "manifest.json"
        if man_file.is_file():
            try:
                man = json.loads(man_file.read_text(encoding="utf-8"))
                if isinstance(man, dict) and man.get("has_profiles") is False and profiles_path.is_file():
                    profiles_path.unlink()
            except (OSError, json.JSONDecodeError):
                pass

    return restored_cfg, restored_prof


def available_tv_providers(config: AppConfig) -> list[str]:
    """Return TV metadata providers ready to query (configured API-key engines + keyless Jikan/TVMaze)."""
    providers: list[str] = []
    if (config.tmdb_api_key or "").strip():
        providers.append("TMDB")
    if (config.omdb_api_key or "").strip():
        providers.append("OMDb")
    providers.extend(["Jikan", "TVMaze"])
    return providers


def init_file_logger(base_dir: Path) -> tuple[logging.Logger, Path]:
    """Initialize a rotating UTF-8 log file at <base_dir>/logs/animemkv.log (idempotent per path)."""
    log_dir = Path(base_dir) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = (log_dir / "animemkv.log").resolve()
    logger = logging.getLogger(f"animemkv.file.{log_path}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        handler = RotatingFileHandler(
            str(log_path),
            maxBytes=2_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
        logger.addHandler(handler)
    return logger, log_path


def find_orphaned_staged_rips(staging_dir: str | Path) -> list[Path]:
    """Return any leftover staged .mkv files inside <staging_dir>/run_*/rip/."""
    root = Path(staging_dir) if staging_dir else None
    if root is None:
        return []
    try:
        if not root.is_dir():
            return []
        found = [p for p in sorted(root.glob("run_*/rip/*.mkv")) if p.is_file()]
        return found
    except OSError:
        return []
