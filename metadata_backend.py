"""Pure-Python metadata lookup (TMDB, TVDB v4, TVMaze, Jikan, IMDb), disc label parsing, and episode continuation scanner."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Optional
import urllib.error
import urllib.parse
import urllib.request


USER_AGENT = "AnimeMKVStudio/2.0"


@dataclass(frozen=True)
class ParsedDiscLabel:
    """Result of parsing a raw Blu-ray/DVD volume label (e.g. APOTHECARY_DIARIES_S2D2)."""

    series_title: str
    season: Optional[int]
    disc_number: Optional[int]
    raw_label: str


@dataclass(frozen=True)
class ShowSearchResult:
    """Normalized TV show match from TMDB, TVDB, TVMaze, or Jikan."""

    provider: str
    show_id: str
    title: str
    year: str = ""
    overview: str = ""

    @property
    def display_label(self) -> str:
        yr = f" ({self.year})" if self.year else ""
        return f"{self.title}{yr} [{self.provider} #{self.show_id}]"


@dataclass(frozen=True)
class MovieSearchResult:
    """Normalized Movie match from IMDb suggestion or TMDB."""

    title: str
    year: str
    imdb_id: str
    source: str = "IMDb"
    tmdb_id: str = ""

    @property
    def display_label(self) -> str:
        yr = f" ({self.year})" if self.year else ""
        imdb = f" [{self.imdb_id}]" if self.imdb_id else ""
        return f"{self.title}{yr}{imdb}"


# ------------------------------------------------------------------ Disc Label & Folder Continuation


def parse_disc_label(raw_label: str) -> ParsedDiscLabel:
    """Extract clean Series Title, Season #, and Disc # from raw disc volume labels."""
    raw = (raw_label or "").strip()
    if not raw:
        return ParsedDiscLabel(series_title="", season=None, disc_number=None, raw_label="")

    # Normalize separators to spaces
    working = re.sub(r"[_\-.]+", " ", raw).strip()
    season: Optional[int] = None
    disc_num: Optional[int] = None

    # Pattern 1: Combined S2D2 / S02 D02 / S2_D1
    m_comb = re.search(r"\bS(\d{1,2})\s*D(?:ISC)?\s*(\d{1,2})\b", working, re.IGNORECASE)
    if m_comb:
        season = int(m_comb.group(1))
        disc_num = int(m_comb.group(2))
        working = (working[: m_comb.start()] + " " + working[m_comb.end() :]).strip()

    # Pattern 2: Season N / S02
    if season is None:
        m_season = re.search(r"\b(?:SEASON\s*|S)(\d{1,2})\b", working, re.IGNORECASE)
        if m_season:
            season = int(m_season.group(1))
            working = (working[: m_season.start()] + " " + working[m_season.end() :]).strip()

    # Pattern 3: Disc N / D2 / Vol N / BD1 / DVD1
    if disc_num is None:
        m_disc = re.search(
            r"\b(?:DISC|DISK|VOL(?:UME)?|BD|DVD|D)\s*(\d{1,2})\b",
            working,
            re.IGNORECASE,
        )
        if m_disc:
            disc_num = int(m_disc.group(1))
            working = (working[: m_disc.start()] + " " + working[m_disc.end() :]).strip()

    # Strip trailing boilerplate tokens like BD, BLU RAY, BLURAY, DVD, PART N if at end
    working = re.sub(r"\b(?:BLU\s*RAY|BLURAY|BD|DVD|UHD|4K)\b", "", working, flags=re.IGNORECASE)
    working = re.sub(r"\s+", " ", working).strip()

    # Title-case ALL CAPS volume names nicely
    if working and (working.isupper() or working.islower()):
        working = working.title()

    return ParsedDiscLabel(
        series_title=working,
        season=season,
        disc_number=disc_num,
        raw_label=raw,
    )


def detect_next_episode_number(
    season_dir: str | Path,
    season: int,
    queued_max_episode: int = 0,
) -> tuple[int, list[int]]:
    """Scan season_dir for existing SxxExx or SxEE files and return (next_ep, sorted_existing_eps)."""
    found_eps: set[int] = set()
    folder = Path(season_dir) if season_dir else None

    if folder:
        try:
            is_existing_dir = folder.is_dir()
        except OSError:
            is_existing_dir = False
        if is_existing_dir:
            s_re = re.compile(
                rf"(?:S0?{season}E(\d{{1,3}})|\b0?{season}x(\d{{1,3}})\b)",
                re.IGNORECASE,
            )
            try:
                entries = list(folder.iterdir())
            except OSError:
                entries = []
            for entry in entries:
                try:
                    if not entry.is_file():
                        continue
                except OSError:
                    continue
                if entry.suffix.lower() not in (".mkv", ".mp4", ".m4v", ".avi", ".ts"):
                    continue
                if entry.name.startswith("._tmp_") or entry.name.startswith("_animemkv_tmp_"):
                    continue
                for m in s_re.finditer(entry.stem):
                    ep_str = m.group(1) or m.group(2)
                    if ep_str:
                        found_eps.add(int(ep_str))

    highest = max(max(found_eps, default=0), max(0, queued_max_episode))
    return highest + 1, sorted(found_eps)


def extract_imdb_id(text: str) -> str:
    """Extract an IMDb ID ('tt1234567') from a raw ID or full IMDb URL."""
    m = re.search(r"\b(tt\d{5,10})\b", (text or "").strip(), re.IGNORECASE)
    return m.group(1).lower() if m else ""


# ------------------------------------------------------------------ HTTP Helper


def _http_json(
    url: str,
    headers: Optional[dict[str, str]] = None,
    post_body: Optional[dict] = None,
    timeout: int = 15,
) -> dict | list:
    req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    data_bytes = None
    if post_body is not None:
        data_bytes = json.dumps(post_body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data_bytes, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")[:250]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {exc.code} from {url}: {body or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error reaching {url}: {exc.reason}") from exc


# ------------------------------------------------------------------ IMDb / Movie Lookup


def search_imdb_movies(query: str) -> list[MovieSearchResult]:
    """Query IMDb's free public suggestion endpoint (no API key required)."""
    cleaned = (query or "").strip()
    if not cleaned:
        return []
    first_char = re.sub(r"[^a-z0-9]", "", cleaned.lower())[:1] or "x"
    encoded = urllib.parse.quote(cleaned)
    url = f"https://v3.sg.media-imdb.com/suggestion/{first_char}/{encoded}.json"
    data = _http_json(url)
    if not isinstance(data, dict):
        return []

    results: list[MovieSearchResult] = []
    for item in data.get("d", []) or []:
        if not isinstance(item, dict):
            continue
        imdb_id = str(item.get("id", ""))
        if not imdb_id.startswith("tt"):
            continue
        title = str(item.get("l", "")).strip()
        year = str(item.get("y", "") or "")
        if title:
            results.append(
                MovieSearchResult(
                    title=title,
                    year=year,
                    imdb_id=imdb_id,
                    source="IMDb",
                )
            )
    return results[:10]


def _tmdb_headers_and_params(api_key: str) -> tuple[dict[str, str], str]:
    key = (api_key or "").strip()
    if not key:
        raise RuntimeError("TMDB API Key is not configured. Add your free TMDB key in Settings.")
    # Support both v4 Read Access Token (long JWT) and v3 short API key
    if len(key) > 60 or "." in key:
        return {"Authorization": f"Bearer {key}"}, ""
    return {}, f"api_key={urllib.parse.quote(key)}"


def search_tmdb_movies(query: str, tmdb_api_key: str) -> list[MovieSearchResult]:
    headers, key_param = _tmdb_headers_and_params(tmdb_api_key)
    q = urllib.parse.quote(query.strip())
    sep = f"&{key_param}" if key_param else ""
    url = f"https://api.themoviedb.org/3/search/movie?query={q}{sep}"
    data = _http_json(url, headers=headers)
    results: list[MovieSearchResult] = []
    for item in (data.get("results", []) if isinstance(data, dict) else [])[:8]:
        tmdb_id = str(item.get("id", ""))
        title = str(item.get("title") or item.get("original_title") or "").strip()
        rel = str(item.get("release_date") or "")
        year = rel[:4] if len(rel) >= 4 else ""
        if title and tmdb_id:
            results.append(
                MovieSearchResult(
                    title=title,
                    year=year,
                    imdb_id="",
                    source="TMDB",
                    tmdb_id=tmdb_id,
                )
            )
    return results


def fetch_tmdb_movie_imdb_id(tmdb_id: str, tmdb_api_key: str) -> str:
    headers, key_param = _tmdb_headers_and_params(tmdb_api_key)
    sep = f"?{key_param}" if key_param else ""
    url = f"https://api.themoviedb.org/3/movie/{tmdb_id}/external_ids{sep}"
    data = _http_json(url, headers=headers)
    if isinstance(data, dict):
        return extract_imdb_id(str(data.get("imdb_id") or ""))
    return ""


# ------------------------------------------------------------------ TV Episode Title Providers


def _tvdb_login(api_key: str, pin: str = "") -> str:
    key = (api_key or "").strip()
    if not key:
        raise RuntimeError("TVDB API Key is not configured. Add your TVDB key (and optional PIN) in Settings.")
    body: dict[str, str] = {"apikey": key}
    if pin and pin.strip():
        body["pin"] = pin.strip()
    data = _http_json("https://api4.thetvdb.com/v4/login", post_body=body)
    token = (data.get("data") or {}).get("token", "") if isinstance(data, dict) else ""
    if not token:
        raise RuntimeError("TVDB v4 login failed to return a bearer token.")
    return str(token)


def search_tv_shows(
    provider: str,
    query: str,
    tmdb_api_key: str = "",
    tvdb_api_key: str = "",
    tvdb_pin: str = "",
) -> list[ShowSearchResult]:
    """Search TV/Anime shows on TMDB, TVDB v4, TVMaze, or Jikan."""
    q_text = (query or "").strip()
    if not q_text:
        return []
    q = urllib.parse.quote(q_text)

    if provider == "TMDB":
        headers, key_param = _tmdb_headers_and_params(tmdb_api_key)
        sep = f"&{key_param}" if key_param else ""
        data = _http_json(f"https://api.themoviedb.org/3/search/tv?query={q}{sep}", headers=headers)
        out: list[ShowSearchResult] = []
        for item in (data.get("results", []) if isinstance(data, dict) else [])[:10]:
            rel = str(item.get("first_air_date") or "")
            out.append(
                ShowSearchResult(
                    provider="TMDB",
                    show_id=str(item.get("id", "")),
                    title=str(item.get("name") or item.get("original_name") or "").strip(),
                    year=rel[:4] if len(rel) >= 4 else "",
                    overview=str(item.get("overview") or "")[:160],
                )
            )
        return out

    if provider == "TVDB":
        token = _tvdb_login(tvdb_api_key, tvdb_pin)
        data = _http_json(
            f"https://api4.thetvdb.com/v4/search?query={q}&type=series",
            headers={"Authorization": f"Bearer {token}"},
        )
        out = []
        for item in (data.get("data", []) if isinstance(data, dict) else [])[:10]:
            sid = str(item.get("tvdb_id") or item.get("id") or "").replace("series-", "")
            out.append(
                ShowSearchResult(
                    provider="TVDB",
                    show_id=sid,
                    title=str(item.get("name") or "").strip(),
                    year=str(item.get("year") or ""),
                    overview=str(item.get("overview") or "")[:160],
                )
            )
        return out

    if provider == "Jikan":
        data = _http_json(f"https://api.jikan.moe/v4/anime?q={q}&limit=10")
        out = []
        for item in (data.get("data", []) if isinstance(data, dict) else [])[:10]:
            title = str(item.get("title_english") or item.get("title") or "").strip()
            yr = str(item.get("year") or "")
            out.append(
                ShowSearchResult(
                    provider="Jikan",
                    show_id=str(item.get("mal_id", "")),
                    title=title,
                    year=yr,
                    overview=str(item.get("synopsis") or "")[:160],
                )
            )
        return out

    # Default / TVMaze (no API key required)
    data = _http_json(f"https://api.tvmaze.com/search/shows?q={q}")
    out = []
    for entry in (data if isinstance(data, list) else [])[:10]:
        show = entry.get("show") or {}
        prem = str(show.get("premiered") or "")
        out.append(
            ShowSearchResult(
                provider="TVMaze",
                show_id=str(show.get("id", "")),
                title=str(show.get("name") or "").strip(),
                year=prem[:4] if len(prem) >= 4 else "",
            )
        )
    return out


def _fetch_tmdb_episode_group_season(
    show_id: str,
    season: int,
    headers: dict[str, str],
    key_param: str,
) -> dict[int, str]:
    """Fallback for anime where TMDB puts all episodes in Season 1 and splits seasons in Episode Groups."""
    sep = f"?{key_param}" if key_param else ""
    groups_resp = _http_json(
        f"https://api.themoviedb.org/3/tv/{show_id}/episode_groups{sep}",
        headers=headers,
    )
    candidates = groups_resp.get("results", []) if isinstance(groups_resp, dict) else []
    if not candidates:
        return {}

    # Prefer groups named 'Season...' or TV/DVD/Digital groupings that have enough groups for `season`
    def _group_rank(g: dict) -> tuple[int, int, int]:
        name = str(g.get("name") or "").lower()
        g_count = int(g.get("group_count") or 0)
        g_type = int(g.get("type") or 0)
        has_enough = 0 if g_count >= season else 1
        name_pref = 0 if ("season" in name or "tv" in name or "cour" in name) else 1
        type_pref = 0 if g_type in (6, 3, 4) else 1  # 6=TV, 3=DVD, 4=Digital
        return (has_enough, name_pref, type_pref)

    for cand in sorted(candidates, key=_group_rank):
        gid = str(cand.get("id") or "")
        if not gid:
            continue
        detail = _http_json(
            f"https://api.themoviedb.org/3/tv/episode_group/{gid}{sep}",
            headers=headers,
        )
        subgroups = detail.get("groups", []) if isinstance(detail, dict) else []
        target_group = None
        for sg in subgroups:
            sg_name = str(sg.get("name") or "").strip().lower()
            if sg_name in (f"season {season}", f"season {season:02d}", f"s{season}", f"s{season:02d}"):
                target_group = sg
                break
        if target_group is None:
            for sg in subgroups:
                if sg.get("order") == season:
                    target_group = sg
                    break
        if target_group is None:
            continue

        raw_eps = target_group.get("episodes", []) or []
        raw_eps_sorted = sorted(raw_eps, key=lambda e: (e.get("order", 9999), e.get("episode_number", 9999)))
        episodes: dict[int, str] = {}
        for idx, ep in enumerate(raw_eps_sorted, start=1):
            name = str(ep.get("name") or "").strip()
            if name:
                episodes[idx] = name
        if episodes:
            return episodes

    return {}


def fetch_season_episodes(
    provider: str,
    show_id: str,
    season: int,
    tmdb_api_key: str = "",
    tvdb_api_key: str = "",
    tvdb_pin: str = "",
) -> dict[int, str]:
    """Fetch {episode_number: episode_title} for the requested season."""
    episodes: dict[int, str] = {}

    if provider == "TMDB":
        headers, key_param = _tmdb_headers_and_params(tmdb_api_key)
        sep = f"?{key_param}" if key_param else ""
        try:
            data = _http_json(
                f"https://api.themoviedb.org/3/tv/{show_id}/season/{season}{sep}",
                headers=headers,
            )
            for ep in (data.get("episodes", []) if isinstance(data, dict) else []):
                num = ep.get("episode_number")
                name = str(ep.get("name") or "").strip()
                if isinstance(num, int) and name:
                    episodes[num] = name
            if episodes:
                return episodes
        except RuntimeError as exc:
            if "HTTP 404" not in str(exc):
                raise

        # TMDB frequently puts multi-season anime inside Episode Groups instead of /season/{N}
        group_eps = _fetch_tmdb_episode_group_season(show_id, season, headers, key_param)
        if group_eps:
            return group_eps

        raise RuntimeError(
            f"TMDB does not have a Season {season} (or matching Episode Group) for show #{show_id}. "
            "TMDB often bundles multi-season anime under Season 1 — try Season 1 or switch provider to TVDB/TVMaze in Settings."
        )

    if provider == "TVDB":
        token = _tvdb_login(tvdb_api_key, tvdb_pin)
        page = 0
        while page < 10:
            data = _http_json(
                f"https://api4.thetvdb.com/v4/series/{show_id}/episodes/default?season={season}&page={page}",
                headers={"Authorization": f"Bearer {token}"},
            )
            ep_list = ((data.get("data") or {}).get("episodes") or []) if isinstance(data, dict) else []
            if not ep_list:
                break
            for ep in ep_list:
                if ep.get("seasonNumber") != season:
                    continue
                num = ep.get("number")
                name = str(ep.get("name") or "").strip()
                if isinstance(num, int) and name:
                    episodes[num] = name
            links = data.get("links") or {}
            if not links.get("next"):
                break
            page += 1
        return episodes

    if provider == "Jikan":
        page = 1
        while page <= 5:
            data = _http_json(f"https://api.jikan.moe/v4/anime/{show_id}/episodes?page={page}")
            ep_list = data.get("data", []) if isinstance(data, dict) else []
            if not ep_list:
                break
            for ep in ep_list:
                num = ep.get("mal_id")
                name = str(ep.get("title") or "").strip()
                if isinstance(num, int) and name:
                    episodes[num] = name
            pag = data.get("pagination") or {}
            if not pag.get("has_next_page"):
                break
            page += 1
        return episodes

    # TVMaze
    data = _http_json(f"https://api.tvmaze.com/shows/{show_id}/episodes")
    for ep in (data if isinstance(data, list) else []):
        if ep.get("season") == season:
            num = ep.get("number")
            name = str(ep.get("name") or "").strip()
            if isinstance(num, int) and name:
                episodes[num] = name
    return episodes


@dataclass(frozen=True)
class QueuedEpisodeRange:
    """Tracks episode numbers reserved by an in-flight or queued optical drive batch."""

    disc_spec: str
    start_ep: int
    end_ep: int
    is_multi_ep: bool = False


@dataclass(frozen=True)
class EpisodeOverlapReport:
    """Result of checking a candidate rip's episode numbers against disk & in-flight drives."""

    has_overlap: bool
    overlapping_episodes: list[int]
    conflicting_drives: list[str]
    existing_disk_conflicts: list[int]
    has_inflight_multi_ep: bool
    suggested_next_ep: int
    reason: str


def _format_ep_span(eps: list[int]) -> str:
    if not eps:
        return ""
    ordered = sorted(set(eps))
    if len(ordered) == 1:
        return f"E{ordered[0]:02d}"
    return f"E{ordered[0]:02d}-E{ordered[-1]:02d}"


def detect_episode_overlap(
    start_ep: int,
    episode_count: int,
    existing_disk_eps: list[int],
    inflight_ranges: list[QueuedEpisodeRange],
) -> EpisodeOverlapReport:
    """Detect whether [start_ep .. start_ep + episode_count - 1] collides with existing files or active drives."""
    count = max(1, int(episode_count))
    target_set = set(range(start_ep, start_ep + count))

    disk_conflicts = sorted(target_set & set(existing_disk_eps))
    drive_hits: dict[str, list[int]] = {}
    inflight_overlap_eps: set[int] = set()
    multi_ep_drives: list[str] = []

    for rng in inflight_ranges:
        rng_set = set(range(rng.start_ep, max(rng.start_ep, rng.end_ep) + 1))
        shared = sorted(target_set & rng_set)
        if shared:
            inflight_overlap_eps.update(shared)
            drive_hits.setdefault(rng.disc_spec, []).extend(shared)
        if rng.is_multi_ep and (start_ep >= rng.start_ep or rng.start_ep in target_set):
            if rng.disc_spec not in multi_ep_drives:
                multi_ep_drives.append(rng.disc_spec)
            if rng.disc_spec not in drive_hits:
                drive_hits[rng.disc_spec] = [rng.start_ep]

    all_conflicts = sorted(set(disk_conflicts) | inflight_overlap_eps)
    max_taken = max([0] + list(existing_disk_eps) + [max(r.start_ep, r.end_ep) for r in inflight_ranges])
    suggested_next_ep = max_taken + 1
    has_overlap = bool(all_conflicts or multi_ep_drives)

    reasons: list[str] = []
    for drv, eps in drive_hits.items():
        if drv in multi_ep_drives:
            reasons.append(f"{drv} has a Play-All/Multi-Episode rip queued starting at E{min(eps):02d}")
        else:
            reasons.append(f"{drv} already queued {_format_ep_span(eps)}")
    if disk_conflicts:
        reasons.append(f"output folder already has {_format_ep_span(disk_conflicts)} on disk")

    return EpisodeOverlapReport(
        has_overlap=has_overlap,
        overlapping_episodes=all_conflicts,
        conflicting_drives=list(drive_hits.keys()),
        existing_disk_conflicts=disk_conflicts,
        has_inflight_multi_ep=bool(multi_ep_drives),
        suggested_next_ep=suggested_next_ep,
        reason="; ".join(reasons),
    )


def series_titles_match(title_a: str, title_b: str) -> bool:
    """Return True if two series titles match identically or share a strong prefix (e.g. raw disc label vs TMDB title)."""
    norm_a = " ".join(re.findall(r"[a-z0-9]+", (title_a or "").lower()))
    norm_b = " ".join(re.findall(r"[a-z0-9]+", (title_b or "").lower()))
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b:
        return True
    shorter, longer = (norm_a, norm_b) if len(norm_a) <= len(norm_b) else (norm_b, norm_a)
    if len(shorter) >= 6 and longer.startswith(f"{shorter} "):
        return True
    if len(shorter) >= 8 and longer.startswith(shorter):
        return True
    return False


_PLACEHOLDER_EP_TITLE_RE = re.compile(r"^(?:episode\s*\d+|ep\.?\s*\d+|tba|tbd|untitled)$", re.IGNORECASE)


def are_placeholder_episode_titles(episodes: dict[int, str]) -> bool:
    """Return True when a fetched episode list mostly consists of generic placeholder titles like 'Episode 2'."""
    if len(episodes) < 3:
        return False
    hits = sum(1 for t in episodes.values() if _PLACEHOLDER_EP_TITLE_RE.match((t or "").strip()))
    return (hits * 2) >= len(episodes)
