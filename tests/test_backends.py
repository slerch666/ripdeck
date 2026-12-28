"""Unit tests for AnimeMKV Studio backends, config persistence, and Mode B safety."""

from __future__ import annotations

import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config_manager import (
    AppConfig,
    ConfigManager,
    LibraryDestination,
    ManualAudioSubOverride,
    ProfileManager,
    PublisherProfile,
    available_tv_providers,
    create_settings_backup,
    detect_ffmpeg_path,
    detect_handbrake_path,
    detect_makemkv_path,
    detect_mkvmerge_path,
    detect_system_language,
    get_profile,
    init_file_logger,
    language_display_name,
    list_settings_backups,
    neutral_default_movie_root,
    neutral_default_tv_root,
    neutral_default_tv_shows_root,
    resolve_language_input,
    restore_settings_backup,
)
from makemkv_backend import (
    DiscTitle,
    OpticalDrive,
    _is_verbose_makemkv_dump_line,
    build_rip_cmd,
    build_scan_disc_cmd,
    build_scan_drives_cmd,
    classify_makemkv_hardware_error,
    detect_drive_identity_mismatch,
    extract_makemkv_failure_summary,
    find_drive_spec_for_device,
    normalize_device_path,
    parse_disc_info,
    parse_drives,
    parse_mpls_playitem_durations_ns,
    parse_progress_line,
    run_makemkv_command,
    select_recommended_titles,
)
from metadata_backend import (
    QueuedEpisodeRange,
    are_placeholder_episode_titles,
    detect_episode_overlap,
    detect_next_episode_number,
    extract_imdb_id,
    fetch_season_episodes,
    parse_disc_label,
    series_titles_match,
)
from theme_manager import (
    ACCENT_PRESETS,
    THEME_MODES,
    build_stylesheet,
    contrast_text_color,
    normalize_hex_color,
    resolve_accent_hex,
    resolve_theme_mode,
)
from mkvmerge_backend import (
    ChapterInfo,
    JoinTrackPair,
    MkvInspection,
    TrackInfo,
    apply_learned_track_override,
    auto_match_join_tracks,
    build_ffmpeg_pcm_to_flac_cmd,
    build_merged_chapters,
    build_mkvmerge_cmd,
    build_mkvmerge_join_cmd,
    build_track_override_template,
    cleanup_temp_parts,
    _norm_lang,
    collect_and_rename_extra_output,
    collect_and_rename_movie_output,
    collect_and_rename_outputs,
    combine_splits_with_trim,
    compute_chapter_rows,
    detect_existing_extra_numbers,
    detect_next_extra_number,
    discard_trimmed_tail_part,
    find_mpls_split_chapters,
    format_episode_filename,
    format_extra_relative_path,
    format_movie_folder_and_filename,
    format_ogm_chapters_text,
    generate_chapter_split_pattern,
    get_audio_ordinal,
    inspect_mkv,
    is_auto_extra_name,
    is_pcm_audio,
    parse_chapters_simple,
    parse_chapters_xml,
    parse_ffmpeg_time_progress,
    parse_mkvmerge_json,
    parse_mkvmerge_progress,
    parse_split_chapter_list,
    resolve_movie_output_dir,
    resolve_tv_output_dirs,
    sanitize_filename,
    suggest_episode_splits,
    triage_tracks,
    validate_join_mappings,
)
from network_helper import (
    build_windows_net_use_cmd,
    generate_linux_mount_snippets,
    normalize_unc_path,
    parse_network_share,
)


class TestConfigManager(unittest.TestCase):
    def test_save_and_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            mgr = ConfigManager(cfg_path)
            self.assertFalse(AppConfig.default(Path(tmp)).makemkv_directio)
            cfg = AppConfig(
                makemkv_path=r"C:\Tools\makemkvcon64.exe",
                mkvmerge_path=r"C:\Tools\mkvmerge.exe",
                ffmpeg_path=r"C:\Tools\ffmpeg.exe",
                makemkv_profile_path=r"C:\Tools\custom.mmcp.xml",
                makemkv_directio=True,
                staging_dir=r"D:\Temp\Staging",
                output_dir=r"E:\Anime",
                keep_signs_and_songs=False,
                convert_pcm_to_flac=True,
                active_profile="Individual Episodes — Drop CC",
                force_manual_review=True,
                theme_mode="High Contrast Dark",
                theme_accent="Sakura",
                theme_custom_accent="#d946ef",
                rip_options_expanded=True,
                last_series_title="Cowboy Bebop",
                last_season=2,
                last_start_episode=5,
            )
            mgr.save(cfg)
            loaded = mgr.load()
            self.assertEqual(loaded.makemkv_path, cfg.makemkv_path)
            self.assertEqual(loaded.mkvmerge_path, cfg.mkvmerge_path)
            self.assertEqual(loaded.ffmpeg_path, cfg.ffmpeg_path)
            self.assertEqual(loaded.makemkv_profile_path, cfg.makemkv_profile_path)
            self.assertTrue(loaded.makemkv_directio)
            self.assertEqual(loaded.staging_dir, cfg.staging_dir)
            self.assertEqual(loaded.output_dir, cfg.output_dir)
            self.assertFalse(loaded.keep_signs_and_songs)
            self.assertTrue(loaded.convert_pcm_to_flac)
            self.assertEqual(loaded.active_profile, "Individual Episodes — Drop CC")
            self.assertTrue(loaded.force_manual_review)
            self.assertEqual(loaded.theme_mode, "High Contrast Dark")
            self.assertEqual(loaded.theme_accent, "Sakura")
            self.assertEqual(loaded.theme_custom_accent, "#d946ef")
            self.assertTrue(loaded.rip_options_expanded)
            self.assertEqual(loaded.last_series_title, "Cowboy Bebop")
            self.assertEqual(loaded.last_season, 2)
            self.assertEqual(loaded.last_start_episode, 5)


class TestMakeMKVBackend(unittest.TestCase):
    def test_parse_drives_filters_unused_slots(self) -> None:
        raw = (
            'DRV:0,2,999,12,"BD-RE  WH16NS60","ANIME_DISC_1","D:"\n'
            'DRV:1,0,999,0,"DVD-ROM Virtual","","E:"\n'
            'DRV:2,256,999,0,"","",""\n'
        )
        drives = parse_drives(raw)
        self.assertEqual(len(drives), 2)
        self.assertTrue(drives[0].has_disc)
        self.assertEqual(drives[0].spec, "disc:0")
        self.assertEqual(drives[0].disc_name, "ANIME_DISC_1")
        self.assertFalse(drives[1].has_disc)
        self.assertEqual(drives[1].spec, "disc:1")

    def test_parse_disc_info_and_progress(self) -> None:
        raw = (
            'CINFO:2,0,"TEST_DISC"\n'
            'TINFO:0,2,0,"Title 0"\n'
            'TINFO:0,8,0,"24"\n'
            'TINFO:0,9,0,"1:36:00"\n'
            'TINFO:0,11,0,"21474836480"\n'
            'TINFO:0,16,0,"00001.mpls"\n'
            'SINFO:0,0,1,6201,"Video"\n'
            'SINFO:0,1,1,6202,"Audio"\n'
            'SINFO:0,1,3,0,"jpn"\n'
            'SINFO:0,1,6,0,"FLAC"\n'
            'SINFO:0,1,14,0,"2"\n'
            'SINFO:0,2,1,6203,"Subtitles"\n'
            'SINFO:0,2,3,0,"eng"\n'
            'SINFO:0,3,1,6203,"Subtitles"\n'
            'SINFO:0,3,3,0,"eng"\n'
        )
        disc_name, titles = parse_disc_info(raw)
        self.assertEqual(disc_name, "TEST_DISC")
        self.assertEqual(len(titles), 1)
        t = titles[0]
        self.assertEqual(t.chapter_count, 24)
        self.assertEqual(t.duration_seconds, 5760)
        self.assertAlmostEqual(t.size_gb, 20.0, places=2)
        self.assertIn("JPN FLAC 2ch", t.audio_summary())
        self.assertEqual(t.subtitle_summary(), "ENG x2")

        self.assertEqual(parse_progress_line("PRGV:120,45000,65536"), (120, 45000, 65536))
        self.assertIsNone(parse_progress_line("MSG:1005,0,1"))

    def test_title_selection_discotek_vs_sentai(self) -> None:
        discotek_titles = [
            DiscTitle(title_id=0, duration_seconds=5800, chapter_count=20, size_bytes=20_000_000_000, source_file="00001.mpls"),
            DiscTitle(title_id=1, duration_seconds=90, chapter_count=1, size_bytes=200_000_000, source_file="00002.mpls"),
        ]
        ids, pause = select_recommended_titles(discotek_titles, "mega_preferred")
        self.assertEqual(ids, [0])
        self.assertTrue(pause)

        # Sentai disc with a Play-All mega title + 4 episode titles + 1 duplicate playlist
        sentai_titles = [
            DiscTitle(title_id=0, duration_seconds=5800, chapter_count=20, size_bytes=20_000_000_000, source_file="00000.mpls"),
            DiscTitle(title_id=1, duration_seconds=1440, chapter_count=5, size_bytes=5_000_000_000, source_file="00001.mpls"),
            DiscTitle(title_id=2, duration_seconds=1440, chapter_count=5, size_bytes=5_000_000_000, source_file="00001.mpls"),  # duplicate
            DiscTitle(title_id=3, duration_seconds=1435, chapter_count=5, size_bytes=4_900_000_000, source_file="00002.mpls"),
            DiscTitle(title_id=4, duration_seconds=1450, chapter_count=5, size_bytes=5_100_000_000, source_file="00003.mpls"),
        ]
        ids, pause = select_recommended_titles(sentai_titles, "episodes_preferred")
        self.assertEqual(ids, [1, 3, 4])
        self.assertFalse(pause)

    def test_build_rip_cmd_with_profile(self) -> None:
        cmd = build_rip_cmd("makemkvcon64.exe", "disc:0", 2, r"C:\staging", r"C:\custom.mmcp.xml")
        self.assertEqual(
            cmd,
            [
                "makemkvcon64.exe",
                "-r",
                "--noscan",
                "--progress=-same",
                "--profile=C:\\custom.mmcp.xml",
                "mkv",
                "disc:0",
                "2",
                r"C:\staging",
            ],
        )

    def test_build_scan_cmds_noscan_flags(self) -> None:
        self.assertEqual(
            build_scan_disc_cmd("makemkvcon64.exe", "disc:1"),
            ["makemkvcon64.exe", "-r", "--noscan", "--progress=-same", "info", "disc:1"],
        )
        self.assertEqual(
            build_scan_disc_cmd("makemkvcon64.exe", "disc:1", directio=True),
            ["makemkvcon64.exe", "-r", "--noscan", "--directio=true", "--progress=-same", "info", "disc:1"],
        )
        self.assertEqual(
            build_rip_cmd("makemkvcon64.exe", "disc:0", 2, r"C:\staging", "", directio=True),
            ["makemkvcon64.exe", "-r", "--noscan", "--directio=true", "--progress=-same", "mkv", "disc:0", "2", r"C:\staging"],
        )
        self.assertEqual(
            build_scan_drives_cmd("makemkvcon64.exe"),
            ["makemkvcon64.exe", "-r", "info", "disc:9999"],
        )
        self.assertEqual(
            build_scan_drives_cmd("makemkvcon64.exe", noscan=True),
            ["makemkvcon64.exe", "-r", "--noscan", "info", "disc:9999"],
        )


class TestMkvmergeBackend(unittest.TestCase):
    def test_parse_mkvmerge_json_and_language_suffixed_stats(self) -> None:
        payload = {
            "container": {"properties": {"duration": 1440_000_000_000}},
            "tracks": [
                {"id": 0, "type": "video", "codec": "MPEG-4p10/AVC/H.264", "properties": {"language": "und"}},
                {
                    "id": 1,
                    "type": "audio",
                    "codec": "PCM",
                    "properties": {"language": "jpn", "tag_number_of_bytes-jpn": "500000000"},
                },
                {
                    "id": 2,
                    "type": "subtitles",
                    "codec": "HDMV PGS",
                    "properties": {"language": "eng", "tag_number_of_frames-eng": "35", "tag_number_of_bytes-eng": "120000"},
                },
                {
                    "id": 3,
                    "type": "subtitles",
                    "codec": "HDMV PGS",
                    "properties": {"language": "eng", "tag_number_of_frames": "410", "tag_number_of_bytes": "2400000"},
                },
            ],
            "chapters": [{"num_entries": 5}],
        }
        info = parse_mkvmerge_json(json.dumps(payload), "test.mkv")
        self.assertEqual(len(info.tracks), 4)
        self.assertEqual(info.tracks[2].num_frames, 35)
        self.assertEqual(info.tracks[2].num_bytes, 120000)
        self.assertEqual(info.tracks[3].num_frames, 410)
        self.assertEqual(len(info.chapters), 5)

    def test_parse_chapters_simple_and_xml(self) -> None:
        ogm = (
            "CHAPTER01=00:00:00.000\n"
            "CHAPTER01NAME=Intro\n"
            "CHAPTER02=00:01:30.000\n"
            "CHAPTER02NAME=Part A\n"
            "CHAPTER03=00:12:00.000\n"
            "CHAPTER03NAME=Part B\n"
        )
        chs = parse_chapters_simple(ogm, duration_ns=24 * 60 * 1_000_000_000)
        self.assertEqual(len(chs), 3)
        self.assertEqual(chs[0].duration_ns, 90 * 1_000_000_000)
        self.assertEqual(chs[2].duration_ns, 12 * 60 * 1_000_000_000)

        xml = """<?xml version="1.0"?>
        <Chapters><EditionEntry>
          <ChapterAtom><ChapterTimeStart>00:00:00.000000000</ChapterTimeStart><ChapterDisplay><ChapterString>Cold Open</ChapterString></ChapterDisplay></ChapterAtom>
          <ChapterAtom><ChapterTimeStart>00:02:00.000000000</ChapterTimeStart><ChapterDisplay><ChapterString>Opening</ChapterString></ChapterDisplay></ChapterAtom>
        </EditionEntry></Chapters>"""
        xml_chs = parse_chapters_xml(xml, duration_ns=1500 * 1_000_000_000)
        self.assertEqual(len(xml_chs), 2)
        self.assertEqual(xml_chs[0].name, "Cold Open")
        self.assertEqual(xml_chs[0].duration_ns, 120 * 1_000_000_000)

    def test_triage_discotek_two_subs_and_toggle(self) -> None:
        tracks = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", language="und"),
            TrackInfo(track_id=1, track_type="audio", codec="PCM", language="jpn"),
            TrackInfo(track_id=2, track_type="audio", codec="AC-3", language="eng"),
            TrackInfo(track_id=3, track_type="subtitles", codec="PGS", language="eng", num_frames=40, num_bytes=100_000),
            TrackInfo(track_id=4, track_type="subtitles", codec="PGS", language="eng", num_frames=500, num_bytes=2_500_000),
        ]
        prof = get_profile("Discotek / Aniplex")

        # Keep Signs & Songs ON
        res_keep = triage_tracks(tracks, prof, keep_signs_and_songs=True)
        self.assertFalse(res_keep.drift_detected)
        kept_subs = [t for t in res_keep.tracks if t.track_type == "subtitles" and t.keep]
        self.assertEqual([t.track_id for t in kept_subs], [4, 3])  # Full Dialogue first
        self.assertTrue(kept_subs[0].default_track)
        self.assertFalse(kept_subs[0].forced_track)
        self.assertFalse(kept_subs[1].default_track)
        self.assertTrue(kept_subs[1].forced_track)

        # Keep Signs & Songs OFF
        res_drop = triage_tracks(tracks, prof, keep_signs_and_songs=False)
        kept_subs_drop = [t for t in res_drop.tracks if t.track_type == "subtitles" and t.keep]
        self.assertEqual([t.track_id for t in kept_subs_drop], [4])

    def test_triage_sentai_three_streams_drops_cc_and_catches_bad_order(self) -> None:
        prof = get_profile("Sentai")
        # Standard Sentai: [0] Signs (small), [1] Full Dialogue (large), [2] CC (large)
        sentai_tracks = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", language="und"),
            TrackInfo(track_id=1, track_type="audio", codec="DTS-HD MA", language="jpn"),
            TrackInfo(track_id=2, track_type="audio", codec="DTS-HD MA", language="eng"),
            TrackInfo(track_id=3, track_type="subtitles", codec="PGS", language="eng", num_frames=45, num_bytes=110_000),
            TrackInfo(track_id=4, track_type="subtitles", codec="PGS", language="eng", num_frames=420, num_bytes=1_900_000),
            TrackInfo(track_id=5, track_type="subtitles", codec="PGS", language="eng", num_frames=460, num_bytes=2_100_000),
        ]
        res = triage_tracks(sentai_tracks, prof, keep_signs_and_songs=True)
        self.assertFalse(res.drift_detected)
        subs = {t.track_id: t for t in res.tracks if t.track_type == "subtitles"}
        self.assertTrue(subs[4].keep and subs[4].default_track and not subs[4].forced_track)
        self.assertTrue(subs[3].keep and not subs[3].default_track and subs[3].forced_track)
        self.assertFalse(subs[5].keep)
        self.assertEqual(subs[5].role_label, "CC / SDH (Dropped)")

        # Reordered / abnormal Sentai streams: stream 0 is huge -> drift must trigger!
        weird_tracks = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", language="und"),
            TrackInfo(track_id=1, track_type="audio", codec="FLAC", language="jpn"),
            TrackInfo(track_id=3, track_type="subtitles", codec="PGS", language="eng", num_frames=460, num_bytes=2_100_000),
            TrackInfo(track_id=4, track_type="subtitles", codec="PGS", language="eng", num_frames=45, num_bytes=110_000),
            TrackInfo(track_id=5, track_type="subtitles", codec="PGS", language="eng", num_frames=420, num_bytes=1_900_000),
        ]
        res_weird = triage_tracks(weird_tracks, prof, keep_signs_and_songs=True)
        self.assertTrue(res_weird.drift_detected)

    def test_triage_drift_on_missing_stats_commentary_and_baseline_mismatch(self) -> None:
        prof = get_profile("Crunchyroll / Funimation")

        missing_stats = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", language="und"),
            TrackInfo(track_id=1, track_type="audio", codec="FLAC", language="jpn"),
            TrackInfo(track_id=2, track_type="subtitles", codec="PGS", language="eng"),
            TrackInfo(track_id=3, track_type="subtitles", codec="PGS", language="eng"),
        ]
        self.assertTrue(triage_tracks(missing_stats, prof, True).drift_detected)

        ep1 = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", language="und"),
            TrackInfo(track_id=1, track_type="audio", codec="FLAC", language="jpn"),
            TrackInfo(track_id=2, track_type="audio", codec="FLAC", language="eng"),
            TrackInfo(track_id=3, track_type="subtitles", codec="PGS", language="eng", num_frames=400),
        ]
        r1 = triage_tracks(ep1, prof, True)
        self.assertFalse(r1.drift_detected)

        # Episode 5 adds an extra English commentary audio + extra sub -> baseline drift!
        ep5 = ep1 + [
            TrackInfo(track_id=4, track_type="audio", codec="AC-3", language="eng"),
            TrackInfo(track_id=5, track_type="subtitles", codec="PGS", language="eng", num_frames=350),
        ]
        r5 = triage_tracks(ep5, prof, True, baseline_signature=r1.signature)
        self.assertTrue(r5.drift_detected)

    def test_suggest_episode_splits_and_cumulative_rows(self) -> None:
        # 3 episodes x 4 chapters of 6 min each = 12 chapters (24 min per episode)
        min_ns = 60 * 1_000_000_000
        chapters = [
            ChapterInfo(
                chapter_number=i + 1,
                start_ns=i * 6 * min_ns,
                end_ns=(i + 1) * 6 * min_ns,
                name=f"Chapter {i + 1:02d}",
            )
            for i in range(12)
        ]
        splits = suggest_episode_splits(chapters)
        self.assertEqual(splits, [5, 9])

        for ch in chapters:
            ch.split_before = ch.chapter_number in splits
        rows = compute_chapter_rows(chapters, "Test Show", season=1, start_episode=1)
        self.assertEqual(rows[0].episode_label, "S01E01")
        self.assertEqual(rows[3].cumulative_str, "24:00")
        self.assertEqual(rows[4].episode_label, "S01E02")
        self.assertEqual(rows[4].cumulative_str, "06:00")
        self.assertEqual(rows[8].episode_label, "S01E03")

    def test_build_mkvmerge_cmd_and_progress(self) -> None:
        tracks = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", keep=True),
            TrackInfo(track_id=1, track_type="audio", codec="FLAC", language="jpn", default_track=True, keep=True),
            TrackInfo(track_id=4, track_type="subtitles", codec="PGS", language="eng", track_name="Full Dialogue", default_track=True, forced_track=False, keep=True),
            TrackInfo(track_id=3, track_type="subtitles", codec="PGS", language="eng", track_name="Signs & Songs", default_track=False, forced_track=True, keep=True),
            TrackInfo(track_id=5, track_type="subtitles", codec="PGS", language="eng", keep=False),
        ]
        cmd = build_mkvmerge_cmd("mkvmerge.exe", "in.mkv", "out.mkv", tracks, split_chapters=[5, 9])
        self.assertIn("--track-order", cmd)
        self.assertEqual(cmd[cmd.index("--track-order") + 1], "0:0,0:1,0:4,0:3")
        self.assertEqual(cmd[cmd.index("--split") + 1], "chapters:5,9")
        self.assertEqual(parse_mkvmerge_progress("#GUI#progress 73%"), 73)

    def test_filename_sanitization_and_mode_b_source_safety(self) -> None:
        self.assertEqual(sanitize_filename('Show: "Re:Zero" / Test?'), "Show ReZero Test")
        self.assertEqual(format_episode_filename("Show: Test", 1, 3), "Show Test - S01E03.mkv")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_mkv = root / "user_source_do_not_delete.mkv"
            source_mkv.write_bytes(b"source")

            temp_mux = root / "staging" / "mux_modeb"
            temp_mux.mkdir(parents=True)
            (temp_mux / "_part-001.mkv").write_bytes(b"ep1")
            (temp_mux / "_part-002.mkv").write_bytes(b"ep2")

            out_dir = root / "output"
            produced = collect_and_rename_outputs(
                temp_mux_dir=temp_mux,
                base_stem="_part",
                output_dir=out_dir,
                series_title="My Anime",
                season=1,
                start_episode=1,
            )
            self.assertEqual([p.name for p in produced], ["My Anime - S01E01.mkv", "My Anime - S01E02.mkv"])
            self.assertTrue(source_mkv.is_file())

    def test_extras_triage_allows_zero_subs_and_plex_extra_output(self) -> None:
        prof = get_profile("Discotek / Aniplex")
        clean_op_tracks = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", language="und"),
            TrackInfo(track_id=1, track_type="audio", codec="PCM", language="jpn"),
        ]
        # Episode mode flags drift for 0 subs
        ep_res = triage_tracks(clean_op_tracks, prof, True, is_extra=False)
        self.assertTrue(ep_res.drift_detected)

        # Extra mode allows 0 subs without drift
        extra_res = triage_tracks(clean_op_tracks, prof, True, is_extra=True)
        self.assertFalse(extra_res.drift_detected)

        self.assertEqual(
            format_extra_relative_path("Featurettes", "Clean Opening: 1"),
            Path("Featurettes") / "Clean Opening 1.mkv",
        )
        self.assertEqual(
            format_extra_relative_path("InvalidType", "Live Event"),
            Path("Other") / "Live Event.mkv",
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            temp_mux = root / "mux"
            temp_mux.mkdir()
            (temp_mux / "_part.mkv").write_bytes(b"op")
            out_dir = root / "Show"
            produced = collect_and_rename_extra_output(
                temp_mux_dir=temp_mux,
                base_stem="_part",
                output_dir=out_dir,
                extra_type="Featurettes",
                extra_name="Clean Opening 1",
            )
            self.assertEqual(len(produced), 1)
            self.assertEqual(produced[0], out_dir / "Featurettes" / "Clean Opening 1.mkv")
            self.assertTrue(produced[0].is_file())

    def test_pcm_to_flac_helpers_and_mkvmerge_replacement(self) -> None:
        all_tracks = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", keep=True),
            TrackInfo(track_id=1, track_type="audio", codec="PCM", language="jpn", default_track=True, keep=True),
            TrackInfo(track_id=2, track_type="audio", codec="DTS-HD MA", language="eng", keep=False),
            TrackInfo(track_id=3, track_type="subtitles", codec="PGS", language="eng", track_name="Full Dialogue", default_track=True, keep=True),
        ]
        self.assertTrue(is_pcm_audio(all_tracks[1]))
        self.assertFalse(is_pcm_audio(all_tracks[2]))
        self.assertEqual(get_audio_ordinal(all_tracks, 1), 0)
        self.assertEqual(get_audio_ordinal(all_tracks, 2), 1)

        ff_cmd = build_ffmpeg_pcm_to_flac_cmd("ffmpeg.exe", "in.mkv", "track_1.flac", audio_ordinal=0)
        self.assertIn("-vn", ff_cmd)
        self.assertIn("0:a:0", ff_cmd)
        self.assertIn("flac", ff_cmd)
        self.assertEqual(
            parse_ffmpeg_time_progress("size= 1234kB time=00:12:00.00 bitrate=1000kbits/s", 24 * 60 * 1_000_000_000),
            50,
        )

        # Build mkvmerge command replacing PCM track 1 with external track_1.flac
        cmd = build_mkvmerge_cmd(
            "mkvmerge.exe",
            "in.mkv",
            "out.mkv",
            all_tracks,
            flac_replacements={1: Path("track_1.flac")},
        )
        # Input 0 should drop all audio (-A) since only kept audio track was replaced
        self.assertIn("-A", cmd)
        self.assertEqual(cmd[cmd.index("--track-order") + 1], "0:0,1:0,0:3")
        self.assertEqual(cmd[-1], "track_1.flac")
        self.assertIn("0:jpn", cmd)

    def test_v2_disc_label_parser_and_auto_continue_scanner(self) -> None:
        p1 = parse_disc_label("APOTHECARY_DIARIES_S2D2")
        self.assertEqual(p1.series_title, "Apothecary Diaries")
        self.assertEqual(p1.season, 2)
        self.assertEqual(p1.disc_number, 2)

        p2 = parse_disc_label("COWBOY_BEBOP_SEASON_1_DISC_3_BD")
        self.assertEqual(p2.series_title, "Cowboy Bebop")
        self.assertEqual(p2.season, 1)
        self.assertEqual(p2.disc_number, 3)

        self.assertEqual(extract_imdb_id("https://www.imdb.com/title/tt0133093/?ref_=fn_al_tt_1"), "tt0133093")
        self.assertEqual(extract_imdb_id("TT0133093"), "tt0133093")

        with tempfile.TemporaryDirectory() as tmp:
            s2 = Path(tmp) / "Season 02"
            s2.mkdir()
            # Mix of S02E## and legacy FileBot 2x## formats
            (s2 / "The Apothecary Diaries - S02E01 - Maomao.mkv").write_bytes(b"1")
            (s2 / "The Apothecary Diaries - 2x06 - Test.mkv").write_bytes(b"6")
            (s2 / "_animemkv_tmp_999.mkv").write_bytes(b"ignore")

            next_ep, existing = detect_next_episode_number(s2, season=2)
            self.assertEqual(existing, [1, 6])
            self.assertEqual(next_ep, 7)

            next_with_queue, _ = detect_next_episode_number(s2, season=2, queued_max_episode=12)
            self.assertEqual(next_with_queue, 13)

    def test_v2_movie_triage_english_plus_japanese_and_plex_jellyfin_naming(self) -> None:
        prof = get_profile("Movie (Standard)")
        movie_tracks = [
            TrackInfo(track_id=0, track_type="video", codec="HEVC", language="und"),
            TrackInfo(track_id=1, track_type="audio", codec="TrueHD", language="eng"),
            TrackInfo(track_id=2, track_type="audio", codec="AC-3", language="eng"),
            TrackInfo(track_id=3, track_type="audio", codec="DTS-HD MA", language="jpn"),
            TrackInfo(track_id=4, track_type="audio", codec="AC-3", language="fra"),
            TrackInfo(track_id=5, track_type="subtitles", codec="PGS", language="eng", num_frames=20),
            TrackInfo(track_id=6, track_type="subtitles", codec="PGS", language="eng", num_frames=900),
            TrackInfo(track_id=7, track_type="subtitles", codec="PGS", language="jpn", num_frames=850),
            TrackInfo(track_id=8, track_type="subtitles", codec="PGS", language="jpn", num_frames=120),
            TrackInfo(track_id=9, track_type="subtitles", codec="PGS", language="spa", num_frames=800),
        ]
        res = triage_tracks(movie_tracks, prof, keep_signs_and_songs=True)
        self.assertFalse(res.drift_detected)
        by_id = {t.track_id: t for t in res.tracks}
        # English lossless is Default, Japanese lossless is kept (non-default), French/AC-3 dropped
        self.assertTrue(by_id[1].keep and by_id[1].default_track)
        self.assertTrue(by_id[3].keep and not by_id[3].default_track)
        self.assertFalse(by_id[2].keep)
        self.assertFalse(by_id[4].keep)
        # English Forced + Full kept, ALL Japanese subs kept (non-forced), Spanish dropped
        self.assertTrue(by_id[5].keep and by_id[5].forced_track)
        self.assertTrue(by_id[6].keep and not by_id[6].forced_track)
        self.assertTrue(by_id[7].keep and not by_id[7].forced_track and not by_id[7].default_track)
        self.assertTrue(by_id[8].keep and not by_id[8].forced_track and not by_id[8].default_track)
        self.assertFalse(by_id[9].keep)

        # Plex vs Jellyfin Movie naming + Episode titles
        self.assertEqual(
            format_episode_filename("The Apothecary Diaries", 2, 1, "Maomao and Maomao"),
            "The Apothecary Diaries - S02E01 - Maomao and Maomao.mkv",
        )
        self.assertEqual(
            format_movie_folder_and_filename("The Matrix", "1999", "tt0133093", "Plex"),
            ("The Matrix (1999) {imdb-tt0133093}", "The Matrix (1999) {imdb-tt0133093}.mkv"),
        )
        self.assertEqual(
            format_movie_folder_and_filename("The Matrix", "1999", "tt0133093", "Jellyfin"),
            ("The Matrix (1999) [imdbid-tt0133093]", "The Matrix (1999) [imdbid-tt0133093].mkv"),
        )

        s_dir, ex_dir = resolve_tv_output_dirs("Z:\\", "The Apothecary Diaries", 2)
        self.assertEqual(s_dir, Path("Z:\\") / "The Apothecary Diaries" / "Season 02")
        self.assertEqual(ex_dir, Path("Z:\\") / "The Apothecary Diaries")

        m_dir = resolve_movie_output_dir("Y:\\", "The Matrix", "1999", "tt0133093", "Plex")
        self.assertEqual(m_dir, Path("Y:\\") / "The Matrix (1999) {imdb-tt0133093}")

    def test_v2_direct_to_destination_rename_and_temp_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "The Matrix (1999) {imdb-tt0133093}"
            dest.mkdir()
            (dest / "_animemkv_tmp_1.mkv").write_bytes(b"movie_bytes")
            produced = collect_and_rename_movie_output(
                temp_mux_dir=dest,
                base_stem="_animemkv_tmp_1",
                output_dir=dest,
                movie_title="The Matrix",
                year="1999",
                imdb_id="tt0133093",
                media_server="Plex",
            )
            self.assertEqual(produced[0].name, "The Matrix (1999) {imdb-tt0133093}.mkv")
            self.assertFalse((dest / "_animemkv_tmp_1.mkv").exists())

            # Verify cleanup_temp_parts removes aborted temp splits without touching real outputs
            (dest / "_animemkv_tmp_2-001.mkv").write_bytes(b"junk")
            cleanup_temp_parts(dest, "_animemkv_tmp_2")
            self.assertFalse((dest / "_animemkv_tmp_2-001.mkv").exists())
            self.assertTrue(produced[0].is_file())

    def test_tmdb_season_404_falls_back_to_episode_groups(self) -> None:
        def fake_http_json(url: str, headers=None, post_body=None, timeout=15):
            if "/tv/220542/season/2" in url:
                raise RuntimeError("HTTP 404 from https://api.themoviedb.org/3/tv/220542/season/2: not found")
            if "/tv/220542/episode_groups" in url:
                return {
                    "results": [
                        {"id": "grp_seasons", "name": "Seasons", "type": 6, "group_count": 2, "episode_count": 48}
                    ]
                }
            if "/tv/episode_group/grp_seasons" in url:
                return {
                    "id": "grp_seasons",
                    "name": "Seasons",
                    "groups": [
                        {"name": "Season 1", "order": 1, "episodes": [{"order": 0, "episode_number": 1, "name": "Maomao"}]},
                        {
                            "name": "Season 2",
                            "order": 2,
                            "episodes": [
                                {"order": 0, "episode_number": 25, "name": "Maomao and Maomao"},
                                {"order": 1, "episode_number": 26, "name": "Caravan"},
                            ],
                        },
                    ],
                }
            raise AssertionError(f"Unexpected URL: {url}")

        with patch("metadata_backend._http_json", side_effect=fake_http_json):
            eps = fetch_season_episodes("TMDB", "220542", season=2, tmdb_api_key="fake_key")
        self.assertEqual(eps, {1: "Maomao and Maomao", 2: "Caravan"})

    def test_v21_config_root_override_clearing_and_normalization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "output_dir": "Z:/",
                        "anime_tv_root": r"Z:\\",
                        "movie_root": r"Y:\\",
                    }
                ),
                encoding="utf-8",
            )
            loaded = ConfigManager(cfg_path).load()
            self.assertEqual(loaded.anime_tv_root, "Z:\\")
            self.assertEqual(loaded.movie_root, "Y:\\")
            self.assertEqual(loaded.output_dir, "")

    def test_v21_mpls_parser_dp_splitter_and_pattern_generator(self) -> None:
        # Build a synthetic MPLS0200 binary with 2 PlayItems of 24 min (1440s * 45000 ticks)
        in_ticks = 600 * 45_000
        out_ticks = in_ticks + 1440 * 45_000
        play_item = bytearray(22)
        struct.pack_into(">H", play_item, 0, 20)
        play_item[2:7] = b"00001"
        play_item[7:11] = b"M2TS"
        struct.pack_into(">II", play_item, 14, in_ticks, out_ticks)

        playlist_block = bytearray(10) + play_item + play_item
        struct.pack_into(">IH", playlist_block, 0, len(playlist_block) - 4, 0)
        struct.pack_into(">HH", playlist_block, 6, 2, 0)

        header = bytearray(40)
        header[0:8] = b"MPLS0200"
        struct.pack_into(">I", header, 8, 40)

        with tempfile.TemporaryDirectory() as tmp:
            mpls = Path(tmp) / "00001.mpls"
            mpls.write_bytes(bytes(header) + bytes(playlist_block))
            durs = parse_mpls_playitem_durations_ns(mpls)
            self.assertEqual(len(durs), 2)
            self.assertAlmostEqual(durs[0] / 1_000_000_000, 1440.0, delta=0.1)

        # Verify DP global best-fit does not mis-split a Toradora-like ED/Preview sequence
        # 2 episodes: Ep1 = [3m OP, 19m Body, 1.5m ED, 0.5m Preview] (24m), Ep2 = [3m OP, 19m Body, 1.5m ED, 0.5m Preview] (24m)
        sec = 1_000_000_000
        durs_sec = [180, 1140, 90, 30, 180, 1140, 90, 30]
        chapters = []
        cur = 0
        for idx, ds in enumerate(durs_sec, start=1):
            chapters.append(ChapterInfo(chapter_number=idx, start_ns=cur, end_ns=cur + ds * sec, name=f"Ch {idx}"))
            cur += ds * sec
        splits = suggest_episode_splits(chapters)
        self.assertEqual(splits, [5])

        # Verify MPLS chapter matching overrides greedy/DP cleanly
        self.assertEqual(find_mpls_split_chapters(chapters, [1440 * sec, 1440 * sec]), [5])

        # Pattern generator & text parser for 300-chapter SD-on-BD Discotek discs
        self.assertEqual(generate_chapter_split_pattern(25, 6, 5), [6, 11, 16, 21])
        self.assertEqual(parse_split_chapter_list("1, 6, 11, 11, 999, 16", total_chapters=25), [6, 11, 16])

    def test_v21_network_share_parser_and_linux_snippets(self) -> None:
        self.assertEqual(parse_network_share(r"\\192.168.1.50\Media\Anime"), ("192.168.1.50", "Media/Anime"))
        self.assertEqual(parse_network_share("smb://nas/Anime"), ("nas", "Anime"))
        self.assertEqual(normalize_unc_path("smb://nas/Media/Anime"), r"\\nas\Media\Anime")

        cmd = build_windows_net_use_cmd("z", "smb://nas/Anime", username="stephen", password="secret")
        self.assertEqual(cmd, ["net", "use", "Z:", r"\\nas\Anime", "secret", "/user:stephen", "/persistent:yes"])

        sn = generate_linux_mount_snippets(r"\\192.168.1.50\Anime", username="stephen", mount_point="/mnt/anime")
        self.assertIn("//192.168.1.50/Anime", sn["docker_compose"])
        self.assertIn("vers=3.0,uid=1000,gid=1000,file_mode=0664,dir_mode=0775", sn["fstab"])
        self.assertIn("sudo mount -t cifs", sn["mount_cmd"])

    def test_v22_legacy_profile_migration_neutral_defaults_and_profile_manager(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            prof_mgr = ProfileManager(tmp_path / "profiles.json")

            # Fresh install without config.json gets neutral Videos/Anime & Videos/Movies + starter profile
            fresh_cfg = ConfigManager(tmp_path / "missing_config.json", profile_manager=prof_mgr).load()
            self.assertEqual(fresh_cfg.anime_tv_root, neutral_default_tv_root())
            self.assertEqual(fresh_cfg.movie_root, neutral_default_movie_root())
            self.assertEqual(fresh_cfg.active_profile, "General TV — Dual Audio")
            self.assertFalse(fresh_cfg.first_run_completed)

            # Existing config.json preserves Z:\ / Y:\ and migrates v2.1 & v2.2 legacy profile names
            legacy_cfg_path = tmp_path / "config.json"
            legacy_cfg_path.write_text(
                json.dumps(
                    {
                        "anime_tv_root": "Z:\\",
                        "movie_root": "Y:\\",
                        "active_profile": "Sentai",
                        "default_profile": "Play-All / Multi-Episode Discs (e.g. Discotek, Aniplex)",
                    }
                ),
                encoding="utf-8",
            )
            migrated = ConfigManager(legacy_cfg_path, profile_manager=prof_mgr).load()
            self.assertEqual(migrated.anime_tv_root, "Z:\\")
            self.assertEqual(migrated.movie_root, "Y:\\")
            self.assertEqual(migrated.active_profile, "Individual Episodes — Drop CC")
            self.assertEqual(migrated.default_profile, "Play-All / Multi-Episode")
            self.assertTrue(migrated.first_run_completed)

            legacy_v22_path = tmp_path / "config_v22.json"
            legacy_v22_path.write_text(
                json.dumps({"active_profile": "General TV — Dual Audio (Starter)"}),
                encoding="utf-8",
            )
            migrated_v22 = ConfigManager(legacy_v22_path, profile_manager=prof_mgr).load()
            self.assertEqual(migrated_v22.active_profile, "General TV — Dual Audio")

            # Custom profile save / reload / export / import / delete
            custom = PublisherProfile(
                name="My Spanish Dubbed",
                description="Keep Spanish lossy + Signs",
                built_in=False,
                audio_mode="dual",
                audio_primary_lang="spa",
                audio_secondary_lang="jpn",
                audio_quality="lossy",
                subtitle_primary_lang="spa",
                subtitle_mode="anime_dubbed",
            )
            prof_mgr.save_custom(custom)
            reloaded = ProfileManager(tmp_path / "profiles.json")
            self.assertIn("My Spanish Dubbed", reloaded.custom_profiles)
            self.assertIn("SPA (Default) + JPN", reloaded.get("My Spanish Dubbed").summary_text())

            export_file = tmp_path / "exported.json"
            reloaded.export_profile("My Spanish Dubbed", export_file)
            reloaded.delete_custom("My Spanish Dubbed")
            self.assertNotIn("My Spanish Dubbed", reloaded.custom_profiles)

            imported = reloaded.import_profile(export_file)
            self.assertEqual(imported.name, "My Spanish Dubbed")
            self.assertEqual(imported.audio_quality, "lossy")

    def test_v22_generalized_audio_sub_modes_and_apply_to_rest_of_disc(self) -> None:
        tracks = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", language="und"),
            TrackInfo(track_id=1, track_type="audio", codec="TrueHD", language="eng"),
            TrackInfo(track_id=2, track_type="audio", codec="AC-3", language="eng"),
            TrackInfo(track_id=3, track_type="audio", codec="FLAC", language="jpn"),
            TrackInfo(track_id=4, track_type="audio", codec="AC-3", language="eng", track_name="Director Commentary"),
            TrackInfo(track_id=5, track_type="subtitles", codec="PGS", language="eng", num_frames=45),
            TrackInfo(track_id=6, track_type="subtitles", codec="PGS", language="eng", num_frames=450),
        ]

        # Test Anime Dubbed + Prefer Lossy
        dub_prof = PublisherProfile(
            name="Dubbed Lossy",
            description="",
            built_in=False,
            audio_mode="dual",
            audio_primary_lang="eng",
            audio_secondary_lang="jpn",
            audio_quality="lossy",
            exclude_commentary=True,
            subtitle_primary_lang="eng",
            subtitle_mode="anime_dubbed",
        )
        res = triage_tracks(tracks, dub_prof, keep_signs_and_songs=True)
        by_id = {t.track_id: t for t in res.tracks}
        # AC-3 ENG (lossy) chosen as Default, FLAC JPN secondary, Commentary dropped
        self.assertTrue(by_id[2].keep and by_id[2].default_track)
        self.assertTrue(by_id[3].keep and not by_id[3].default_track)
        self.assertFalse(by_id[1].keep)
        self.assertFalse(by_id[4].keep)
        # Dubbed subs: Signs (45 frames) is Default+Forced, Full (450 frames) is non-default
        self.assertTrue(by_id[5].keep and by_id[5].default_track and by_id[5].forced_track)
        self.assertTrue(by_id[6].keep and not by_id[6].default_track and not by_id[6].forced_track)

        # Test keep_all_non_commentary + keep_all_matching
        all_prof = PublisherProfile(
            name="Archival",
            description="",
            built_in=False,
            audio_mode="all_non_commentary",
            audio_primary_lang="jpn",
            audio_quality="lossless",
            exclude_commentary=True,
            subtitle_primary_lang="eng",
            subtitle_mode="keep_all_matching",
        )
        res_all = triage_tracks(tracks, all_prof, keep_signs_and_songs=True)
        by_id_all = {t.track_id: t for t in res_all.tracks}
        self.assertTrue(by_id_all[1].keep and by_id_all[2].keep and by_id_all[3].keep and by_id_all[3].default_track)
        self.assertFalse(by_id_all[4].keep)  # commentary dropped
        self.assertTrue(by_id_all[5].keep and by_id_all[6].keep)

        # Test "Apply track choices to remaining matching titles on this disc"
        approved = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", keep=True, default_track=True),
            TrackInfo(track_id=3, track_type="audio", codec="FLAC", language="jpn", keep=True, default_track=True, track_name="JPN"),
            TrackInfo(track_id=6, track_type="subtitles", codec="PGS", language="eng", keep=True, default_track=True, track_name="Dialogue"),
        ]
        tmpl = build_track_override_template(tracks, approved)
        ep2_tracks = [
            TrackInfo(track_id=10, track_type="video", codec="AVC", language="und"),
            TrackInfo(track_id=11, track_type="audio", codec="TrueHD", language="eng"),
            TrackInfo(track_id=12, track_type="audio", codec="AC-3", language="eng"),
            TrackInfo(track_id=13, track_type="audio", codec="FLAC", language="jpn"),
            TrackInfo(track_id=14, track_type="audio", codec="AC-3", language="eng"),
            TrackInfo(track_id=15, track_type="subtitles", codec="PGS", language="eng", num_frames=50),
            TrackInfo(track_id=16, track_type="subtitles", codec="PGS", language="eng", num_frames=500),
        ]
        applied = apply_learned_track_override(ep2_tracks, tmpl)
        kept_ids = [t.track_id for t in applied if t.keep]
        self.assertEqual(kept_ids, [10, 13, 16])
        self.assertEqual(next(t for t in applied if t.track_id == 16).track_name, "Dialogue")

    def test_v23_theme_engine_overlap_guard_and_drive_labels(self) -> None:
        # 5 theme modes + 7 accent presets including Sakura
        self.assertEqual(
            THEME_MODES,
            ("System (Follow OS)", "Dark", "Light", "High Contrast Dark", "High Contrast Light"),
        )
        for key in ("Ocean Blue", "Indigo", "Sakura", "Emerald", "Amber", "Teal", "Crimson"):
            self.assertIn(key, ACCENT_PRESETS)

        self.assertEqual(resolve_theme_mode("System (Follow OS)", os_is_light=True), "light")
        self.assertEqual(resolve_theme_mode("System (Follow OS)", os_is_light=False), "dark")
        self.assertEqual(resolve_theme_mode("High Contrast Dark", os_is_light=True), "hc_dark")
        self.assertEqual(resolve_theme_mode("High Contrast Light", os_is_light=False), "hc_light")

        self.assertEqual(normalize_hex_color("f472b6"), "#f472b6")
        self.assertEqual(normalize_hex_color("bad-hex", "#123456"), "#123456")
        self.assertEqual(resolve_accent_hex("Custom", "F59E0B"), "#f59e0b")
        self.assertEqual(contrast_text_color("#f472b6"), "#090d16")
        self.assertEqual(contrast_text_color("#1d4ed8"), "#ffffff")

        for mode in ("dark", "light", "hc_dark", "hc_light"):
            qss = build_stylesheet(mode, "#f472b6")
            self.assertNotIn("QWidget {", qss)
            self.assertIn("QLabel, QCheckBox, QRadioButton, QWidget#pairWrap", qss)
            self.assertIn("QSpinBox::up-arrow", qss)

        # Disc-first OpticalDrive display label
        drv = OpticalDrive(
            index=0,
            visible=2,
            flags=12,
            drive_name="BD-RE HL-DT-ST BD-RE  WH14NS40 1.02 M40211G3616",
            disc_name="DUSK_BEYOND_THE_END",
            device_path="A:",
        )
        self.assertEqual(drv.display_label, "disc:0 (A:) — [DUSK_BEYOND_THE_END]  •  WH14NS40")

        # Episode Overlap Guard against in-flight drives, Play-All discs, and disk files
        rep_inflight = detect_episode_overlap(
            start_ep=1,
            episode_count=6,
            existing_disk_eps=[],
            inflight_ranges=[QueuedEpisodeRange(disc_spec="disc:1", start_ep=1, end_ep=6)],
        )
        self.assertTrue(rep_inflight.has_overlap)
        self.assertEqual(rep_inflight.suggested_next_ep, 7)
        self.assertIn("disc:1", rep_inflight.reason)

        rep_mega = detect_episode_overlap(
            start_ep=3,
            episode_count=6,
            existing_disk_eps=[],
            inflight_ranges=[QueuedEpisodeRange(disc_spec="disc:0", start_ep=1, end_ep=1, is_multi_ep=True)],
        )
        self.assertTrue(rep_mega.has_overlap)
        self.assertTrue(rep_mega.has_inflight_multi_ep)

        rep_disk = detect_episode_overlap(
            start_ep=5,
            episode_count=4,
            existing_disk_eps=[1, 2, 3, 4, 5, 6],
            inflight_ranges=[],
        )
        self.assertTrue(rep_disk.has_overlap)
        self.assertEqual(rep_disk.existing_disk_conflicts, [5, 6])
        self.assertEqual(rep_disk.suggested_next_ep, 7)

        rep_clean = detect_episode_overlap(
            start_ep=7,
            episode_count=6,
            existing_disk_eps=[1, 2, 3],
            inflight_ranges=[QueuedEpisodeRange(disc_spec="disc:1", start_ep=4, end_ep=6)],
        )
        self.assertFalse(rep_clean.has_overlap)

    def test_v24_languages_backups_cc_and_prefix_matching(self) -> None:
        # Language resolution & system language detection
        sys_name, sys_iso = detect_system_language()
        self.assertTrue(bool(sys_name))
        self.assertEqual(len(sys_iso), 3)
        self.assertEqual(resolve_language_input("English"), ("English", "eng"))
        self.assertEqual(resolve_language_input("ja"), ("Japanese", "jpn"))
        self.assertEqual(resolve_language_input("fra"), ("French", "fre"))
        self.assertEqual(resolve_language_input("Spanish"), ("Spanish", "spa"))
        self.assertIsNone(resolve_language_input("klingon123"))
        self.assertEqual(language_display_name("jpn"), "Japanese")
        self.assertEqual(language_display_name("eng"), "English")

        # Backup & restore snapshots + ProfileManager.visible_profile_names
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prof_mgr = ProfileManager(base / "profiles.json")
            cfg_mgr = ConfigManager(base / "config.json", profile_manager=prof_mgr)

            # Safety net: hide_builtins=True falls back when no custom profiles exist yet
            self.assertEqual(prof_mgr.visible_profile_names(hide_builtins=True), prof_mgr.profile_names())

            custom = PublisherProfile(
                name="My Anime (English)",
                description="Custom wizard profile",
                built_in=False,
                subtitle_mode="sentai_three_stream",
                include_closed_captions=True,
            )
            prof_mgr.save_custom(custom)
            self.assertEqual(prof_mgr.visible_profile_names(hide_builtins=True), ["My Anime (English)"])
            self.assertIn("Individual Episodes — Drop CC", prof_mgr.visible_profile_names(hide_builtins=False))

            self.assertTrue(AppConfig().remind_metadata_lookup)
            cfg = AppConfig(
                active_profile="My Anime (English)",
                hide_builtin_profiles=True,
                last_start_episode=0,
                remind_metadata_lookup=False,
            )
            cfg_mgr.save(cfg)
            snap_dir = create_settings_backup(base, cfg_mgr.config_path, prof_mgr.profiles_path, reason="pre_wizard")
            snaps = list_settings_backups(base)
            self.assertEqual(len(snaps), 1)
            self.assertTrue(snaps[0].has_config)
            self.assertTrue(snaps[0].has_profiles)
            self.assertEqual(snaps[0].reason, "pre_wizard")
            self.assertEqual(snaps[0].active_profile, "My Anime (English)")

            # Overwrite live config & profiles, then restore snapshot
            cfg_mgr.save(AppConfig(active_profile="General TV — Dual Audio", hide_builtin_profiles=False))
            prof_mgr.delete_custom("My Anime (English)")
            self.assertNotIn("My Anime (English)", prof_mgr.profile_names())

            restored_cfg, restored_profs = restore_settings_backup(snap_dir, cfg_mgr.config_path, prof_mgr.profiles_path)
            self.assertTrue(restored_cfg)
            self.assertTrue(restored_profs)
            prof_mgr.load()
            reloaded_cfg = cfg_mgr.load()
            self.assertEqual(reloaded_cfg.active_profile, "My Anime (English)")
            self.assertTrue(reloaded_cfg.hide_builtin_profiles)
            self.assertEqual(reloaded_cfg.last_start_episode, 0)
            self.assertFalse(reloaded_cfg.remind_metadata_lookup)
            self.assertIn("My Anime (English)", prof_mgr.profile_names())

        # Closed Captions: Sentai 3-stream & cc_only & SDH drop/keep
        sentai_subs = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", language="und"),
            TrackInfo(track_id=1, track_type="audio", codec="FLAC", language="jpn"),
            TrackInfo(track_id=2, track_type="subtitles", codec="PGS", language="eng", num_frames=40),
            TrackInfo(track_id=3, track_type="subtitles", codec="PGS", language="eng", num_frames=450),
            TrackInfo(track_id=4, track_type="subtitles", codec="PGS", language="eng", num_frames=620, track_name="English SDH"),
        ]
        drop_cc_prof = PublisherProfile(
            name="Test Drop CC",
            description="Drop CC subtest",
            subtitle_mode="sentai_three_stream",
            include_closed_captions=False,
        )
        res_drop = triage_tracks([TrackInfo(**vars(t)) for t in sentai_subs], drop_cc_prof, True)
        self.assertEqual([t.track_id for t in res_drop.tracks if t.track_type == "subtitles" and t.keep], [3, 2])

        keep_cc_prof = PublisherProfile(
            name="Test Keep CC",
            description="Keep CC subtest",
            subtitle_mode="sentai_three_stream",
            include_closed_captions=True,
        )
        res_keep = triage_tracks([TrackInfo(**vars(t)) for t in sentai_subs], keep_cc_prof, True)
        self.assertEqual([t.track_id for t in res_keep.tracks if t.track_type == "subtitles" and t.keep], [3, 2, 4])

        cc_only_prof = PublisherProfile(
            name="Test CC Only",
            description="CC only subtest",
            subtitle_mode="cc_only",
            include_closed_captions=True,
        )
        res_cc_only = triage_tracks([TrackInfo(**vars(t)) for t in sentai_subs], cc_only_prof, True)
        self.assertEqual([t.track_id for t in res_cc_only.tracks if t.track_type == "subtitles" and t.keep], [4])

        # Series prefix matching for Disc 1 (TMDB resolved) -> Disc 2 (raw truncated label)
        self.assertTrue(series_titles_match("Dusk Beyond the End of the World", "Dusk Beyond the End"))
        self.assertTrue(series_titles_match("Dusk Beyond the End", "Dusk Beyond the End of the World"))
        self.assertFalse(series_titles_match("Frieren", "Toradora"))

        # Configured-only TV provider filtering
        self.assertEqual(available_tv_providers(AppConfig(tmdb_api_key="", tvdb_api_key="")), ["Jikan", "TVMaze"])
        self.assertEqual(available_tv_providers(AppConfig(tmdb_api_key="abc", tvdb_api_key="")), ["TMDB", "Jikan", "TVMaze"])
        self.assertEqual(available_tv_providers(AppConfig(tmdb_api_key="abc", omdb_api_key="xyz")), ["TMDB", "OMDb", "Jikan", "TVMaze"])

        # Rotating file logger writes to <base>/logs/animemkv.log without duplicating handlers
        with tempfile.TemporaryDirectory() as tmp:
            logger1, log_path = init_file_logger(Path(tmp))
            logger2, _ = init_file_logger(Path(tmp))
            self.assertIs(logger1, logger2)
            self.assertEqual(len(logger1.handlers), 1)
            logger1.info("[meta] test trace line")
            for h in list(logger1.handlers):
                h.flush()
                h.close()
                logger1.removeHandler(h)
            self.assertTrue(log_path.is_file())
            self.assertIn("[meta] test trace line", log_path.read_text(encoding="utf-8"))

        # Crisp styled checkbox & radio indicators with existing SVG checkmark assets across all 4 theme modes
        for mode in ("dark", "light", "hc_dark", "hc_light"):
            qss = build_stylesheet(mode, "#3b82f6")
            self.assertIn("QCheckBox::indicator, QTableWidget::indicator", qss)
            self.assertIn("QRadioButton::indicator", qss)
            self.assertIn("assets/check_", qss)
        self.assertTrue((PROJECT_ROOT / "assets" / "check_white.svg").is_file())
        self.assertTrue((PROJECT_ROOT / "assets" / "check_dark.svg").is_file())

        # Sequential & collision-safe Extra auto-numbering
        self.assertTrue(is_auto_extra_name(""))
        self.assertTrue(is_auto_extra_name("Extra 1"))
        self.assertTrue(is_auto_extra_name("Extra 4"))
        self.assertTrue(is_auto_extra_name("Extra Title 12"))
        self.assertFalse(is_auto_extra_name("Clean Opening"))
        with tempfile.TemporaryDirectory() as tmp:
            show_dir = Path(tmp)
            self.assertEqual(detect_existing_extra_numbers(show_dir, "Featurettes"), [])
            self.assertEqual(detect_next_extra_number(show_dir, "Featurettes"), 1)
            feat = show_dir / "Featurettes"
            feat.mkdir()
            (feat / "Extra 1.mkv").write_bytes(b"")
            (feat / "Extra 02.mkv").write_bytes(b"")
            (feat / "Extra 10 [Compressed].mkv").write_bytes(b"")
            (feat / "Extra 11 (2).mkv").write_bytes(b"")
            (feat / "Extra 12_1.mkv").write_bytes(b"")
            (feat / "Extra 13 - Part 1.mkv").write_bytes(b"")
            (feat / "Extra 14.mp4").write_bytes(b"")
            (feat / "._tmp_Extra 99.mkv").write_bytes(b"")
            (feat / "_animemkv_tmp_Extra 99.mkv").write_bytes(b"")
            (feat / "_animemkv_enc_tmp_Extra 99.mkv").write_bytes(b"")
            (feat / "Clean Opening 50.mkv").write_bytes(b"")
            (feat / "Extra Commentary.mkv").write_bytes(b"")
            (feat / "Clean Opening.mkv").write_bytes(b"")
            self.assertEqual(
                detect_existing_extra_numbers(show_dir, "Featurettes"),
                [1, 2, 10, 11, 12, 13, 14],
            )
            self.assertEqual(detect_next_extra_number(show_dir, "Featurettes"), 15)
            self.assertEqual(detect_next_extra_number(show_dir, "Featurettes", queued_max=18), 19)
            self.assertEqual(detect_next_extra_number(show_dir, "Trailers"), 1)

    def test_v25_log_filter_libraries_trim_and_placeholders(self) -> None:
        # 1. Verbose MakeMKV dump filter
        self.assertTrue(_is_verbose_makemkv_dump_line('SINFO:46,0,1,6201,"Video"'))
        self.assertTrue(_is_verbose_makemkv_dump_line('TINFO:0,2,0,"Title"'))
        self.assertTrue(_is_verbose_makemkv_dump_line('CINFO:32,0,"MY_DISC"'))
        self.assertFalse(_is_verbose_makemkv_dump_line('MSG:1005,0,1,"MakeMKV v1.17.8 started"'))
        self.assertFalse(_is_verbose_makemkv_dump_line('DRV:0,2,999,1,"BD-RE","DISC","D:"'))

        # 2. LibraryDestination v2.4 -> v2.5 migration, custom libraries, and Profile.default_library
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg_path = base / "config.json"
            prof_path = base / "profiles.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "anime_tv_root": r"Z:\Anime",
                        "movie_root": r"Y:\Movies",
                        "last_library_mode": "Movie",
                    }
                ),
                encoding="utf-8",
            )
            prof_mgr = ProfileManager(prof_path)
            cfg_mgr = ConfigManager(cfg_path, profile_manager=prof_mgr)
            loaded = cfg_mgr.load()
            self.assertEqual(loaded.library_names(), ["Anime TV", "TV Shows", "Movies"])
            self.assertEqual(loaded.get_library("Anime TV").root_dir, r"Z:\Anime")
            self.assertEqual(loaded.get_library("Movies").kind, "Movie")
            self.assertEqual(loaded.get_library("Movie").name, "Movies")
            self.assertEqual(loaded.last_library_mode, "Movies")

            # Custom library + Profile.default_library persistence
            loaded.libraries.append({"name": "4K Movies", "kind": "Movie", "root_dir": r"Y:\Movies4K"})
            cfg_mgr.save(loaded)
            reloaded = cfg_mgr.load()
            self.assertIn("4K Movies", reloaded.library_names())
            self.assertEqual(reloaded.get_library("4K Movies").root_dir, r"Y:\Movies4K")

            custom = PublisherProfile(
                name="My 4K Profile",
                description="4K test",
                built_in=False,
                default_library="4K Movies",
            )
            prof_mgr.save_custom(custom)
            prof_mgr2 = ProfileManager(prof_path)
            self.assertEqual(prof_mgr2.get("My 4K Profile").default_library, "4K Movies")

        # 3. Chapter Trim-End helpers and compute_chapter_rows preview
        splits, has_trim = combine_splits_with_trim([6, 11, 13], trim_end_chapter=11)
        self.assertTrue(has_trim)
        self.assertEqual(splits, [6, 11])
        self.assertEqual(combine_splits_with_trim([6, 11], trim_end_chapter=None), ([6, 11], False))

        chapters = [
            ChapterInfo(chapter_number=i, start_ns=(i - 1) * 300_000_000_000, end_ns=i * 300_000_000_000)
            for i in range(1, 5)
        ]
        rows = compute_chapter_rows(chapters, "Show", 1, 1, trim_end_chapter=4)
        self.assertEqual(rows[2].episode_label, "S01E01")
        self.assertEqual(rows[3].episode_label, "TRIMMED (Discarded)")
        self.assertEqual(rows[3].cumulative_str, "—")

        with tempfile.TemporaryDirectory() as tmp:
            mux_dir = Path(tmp)
            (mux_dir / "_animemkv_tmp_1-001.mkv").write_bytes(b"ep1")
            (mux_dir / "_animemkv_tmp_1-002.mkv").write_bytes(b"trim_tail")
            removed = discard_trimmed_tail_part(mux_dir, "_animemkv_tmp_1")
            self.assertIsNotNone(removed)
            self.assertFalse((mux_dir / "_animemkv_tmp_1-002.mkv").exists())
            out_dir = mux_dir / "out"
            produced = collect_and_rename_outputs(mux_dir, "_animemkv_tmp_1", out_dir, "Show", 1, 5)
            self.assertEqual([p.name for p in produced], ["Show - S01E05.mkv"])

        # 4. Placeholder episode title detection
        self.assertTrue(are_placeholder_episode_titles({1: "Episode 1", 2: "Episode 2", 3: "Episode 3"}))
        self.assertFalse(are_placeholder_episode_titles({1: "Episode 1", 2: "Real Title", 3: "Another Real Title"}))
        self.assertFalse(are_placeholder_episode_titles({1: "Episode 1", 2: "Episode 2"}))

    def test_v30_handbrake_presets_cmd_progress_and_config(self) -> None:
        from handbrake_backend import (
            BUILTIN_COMPRESSION_PRESETS,
            build_handbrake_cmd,
            format_size_savings,
            get_compression_preset,
            parse_handbrake_preset_json,
            parse_handbrake_progress,
            resolve_compression_output_path,
        )

        self.assertEqual(len(BUILTIN_COMPRESSION_PRESETS), 5)
        self.assertEqual(get_compression_preset("unknown_key").key, "balanced_1080p_hevc")

        # Built-in preset command building across audio/sub modes
        cmd_copy = build_handbrake_cmd(
            "HandBrakeCLI.exe",
            "in.mkv",
            "out.mkv",
            preset_key="balanced_1080p_hevc",
            audio_mode="copy_all",
            keep_all_subtitles=True,
        )
        self.assertIn("-e", cmd_copy)
        self.assertIn("x265", cmd_copy)
        self.assertIn("--markers", cmd_copy)
        self.assertEqual(cmd_copy[cmd_copy.index("-E") + 1], "copy")
        self.assertIn("--all-subtitles", cmd_copy)

        cmd_flac = build_handbrake_cmd(
            "HandBrakeCLI.exe",
            "in.mkv",
            "out.mkv",
            preset_key="compact_extras_1080p",
            audio_mode="flac_all",
            keep_all_subtitles=False,
        )
        self.assertEqual(cmd_flac[cmd_flac.index("-E") + 1], "flac24")
        self.assertNotIn("--all-subtitles", cmd_flac)

        cmd_aac = build_handbrake_cmd(
            "HandBrakeCLI.exe",
            "in.mkv",
            "out.mkv",
            audio_mode="aac_small",
        )
        self.assertEqual(cmd_aac[cmd_aac.index("-E") + 1], "av_aac")
        self.assertEqual(cmd_aac[cmd_aac.index("-B") + 1], "256")

        # Custom JSON preset import + nested ChildrenArray parsing
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            json_file = base / "presets.json"
            json_file.write_text(
                json.dumps(
                    {
                        "PresetList": [
                            {
                                "Folder": True,
                                "PresetName": "My Folder",
                                "ChildrenArray": [
                                    {"Folder": False, "PresetName": "Anime Clean 10-bit"},
                                    {"Folder": False, "PresetName": "Movies Grain"},
                                ],
                            },
                            {"Folder": False, "PresetName": "Standalone Preset"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            parsed_names = parse_handbrake_preset_json(json_file)
            self.assertEqual(parsed_names, ["Anime Clean 10-bit", "Movies Grain", "Standalone Preset"])

            cmd_custom = build_handbrake_cmd(
                "HandBrakeCLI.exe",
                "in.mkv",
                "out.mkv",
                preset_key="custom_json",
                audio_mode="preset_default",
                keep_all_subtitles=True,
                custom_json_path=str(json_file),
                custom_preset_name="Anime Clean 10-bit",
            )
            self.assertIn("--preset-import-file", cmd_custom)
            self.assertEqual(cmd_custom[cmd_custom.index("-Z") + 1], "Anime Clean 10-bit")
            self.assertNotIn("-E", cmd_custom)
            self.assertIn("--all-subtitles", cmd_custom)

            # Output path resolution (alongside vs custom dir vs replace original)
            src = base / "Ep01.mkv"
            src.write_bytes(b"source")
            f_def, t_def = resolve_compression_output_path(src, output_dir="", replace_original=False)
            self.assertEqual(f_def.name, "Ep01 [Compressed].mkv")
            self.assertTrue(t_def.name.startswith("_animemkv_enc_tmp_"))
            self.assertEqual(t_def.parent, src.parent)

            out_sub = base / "compressed"
            f_dir, t_dir = resolve_compression_output_path(src, output_dir=str(out_sub), replace_original=False)
            self.assertEqual(f_dir, out_sub / "Ep01.mkv")
            self.assertEqual(t_dir.parent, out_sub)

            f_rep, t_rep = resolve_compression_output_path(src, output_dir=str(out_sub), replace_original=True)
            self.assertEqual(f_rep, src)
            self.assertEqual(t_rep.parent, src.parent)

            # Config v2.5 -> v3.0 roundtrip
            cfg_mgr = ConfigManager(base / "config.json")
            cfg = AppConfig(
                handbrake_path=r"C:\Tools\HandBrakeCLI.exe",
                compress_preset="high_quality_1080p_hevc",
                compress_audio_mode="flac_all",
                compress_keep_all_subs=False,
                auto_compress_extras=True,
                auto_compress_all_rips=False,
            )
            cfg_mgr.save(cfg)
            loaded = cfg_mgr.load()
            self.assertEqual(loaded.handbrake_path, r"C:\Tools\HandBrakeCLI.exe")
            self.assertEqual(loaded.compress_preset, "high_quality_1080p_hevc")
            self.assertEqual(loaded.compress_audio_mode, "flac_all")
            self.assertFalse(loaded.compress_keep_all_subs)
            self.assertTrue(loaded.auto_compress_extras)
            self.assertFalse(loaded.auto_compress_all_rips)

        # Progress parser & size savings formatting
        self.assertEqual(
            parse_handbrake_progress("Encoding: task 1 of 1, 42.35 % (58.12 fps, avg 55.04 fps, ETA 00h04m12s)"),
            (42, "42% • 58.1 fps • ETA 00h04m12s"),
        )
        self.assertIsNone(parse_handbrake_progress("Muxing: this may take awhile..."))
        self.assertIn("75.0% smaller", format_size_savings(4 * 1024**3, 1 * 1024**3))

        # AMD GPU hardware encoder maps software --encoder-preset to valid VCE presets (speed/balanced/quality)
        import handbrake_backend

        with patch.object(handbrake_backend.sys, "platform", "win32"):
            cmd_amd = build_handbrake_cmd(
                "HandBrakeCLI.exe",
                "in.mkv",
                "out.mkv",
                preset_key="balanced_1080p_hevc",
                audio_mode="flac_all",
                encoder_override="vce_h265",
                quality_rf=18,
            )
            self.assertEqual(cmd_amd[cmd_amd.index("-e") + 1], "vce_h265")
            self.assertEqual(cmd_amd[cmd_amd.index("-q") + 1], "18")
            self.assertEqual(cmd_amd[cmd_amd.index("--encoder-preset") + 1], "balanced")
            self.assertEqual(cmd_amd[cmd_amd.index("-E") + 1], "flac24")

            cmd_vce_quality = build_handbrake_cmd(
                "HandBrakeCLI.exe",
                "in.mkv",
                "out.mkv",
                preset_key="high_quality_1080p_hevc",
                encoder_override="vce_h265_10bit",
            )
            self.assertEqual(cmd_vce_quality[cmd_vce_quality.index("-e") + 1], "vce_h265_10bit")
            self.assertEqual(cmd_vce_quality[cmd_vce_quality.index("--encoder-preset") + 1], "quality")

            cmd_vce_speed = build_handbrake_cmd(
                "HandBrakeCLI.exe",
                "in.mkv",
                "out.mkv",
                preset_key="compact_extras_1080p",
                encoder_override="vce_h265_10bit",
            )
            self.assertEqual(cmd_vce_speed[cmd_vce_speed.index("--encoder-preset") + 1], "speed")

            vce_no_preset_args = handbrake_backend._apply_encoder_and_rf(
                ("-f", "av_mkv", "-e", "x265"),
                encoder_override="vce_h265_10bit",
            )
            self.assertEqual(
                vce_no_preset_args[vce_no_preset_args.index("--encoder-preset") + 1],
                "balanced",
            )

        # v3.1: LibraryDestination.default_profile + find_orphaned_staged_rips
        from config_manager import find_orphaned_staged_rips

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg_mgr = ConfigManager(base / "config.json")
            cfg = AppConfig(
                libraries=[{"name": "TV Shows", "kind": "TV", "root_dir": r"V:\\", "default_profile": "General TV — Dual Audio"}],
                compress_encoder="vce_h265",
                compress_quality_rf=18,
            )
            cfg_mgr.save(cfg)
            loaded = cfg_mgr.load()
            self.assertEqual(loaded.get_library("TV Shows").default_profile, "General TV — Dual Audio")
            self.assertEqual(loaded.compress_encoder, "vce_h265")
            self.assertEqual(loaded.compress_quality_rf, 18)

            staged_mkv = base / "staging" / "run_12345_disc_0_t0" / "rip" / "Disc_t00.mkv"
            staged_mkv.parent.mkdir(parents=True)
            staged_mkv.write_bytes(b"mkv")
            self.assertEqual(find_orphaned_staged_rips(base / "staging"), [staged_mkv])

        # v3.1.1: post-split PCM->FLAC remux command preserves all streams while converting selected PCM ordinals
        from mkvmerge_backend import build_ffmpeg_remux_pcm_to_flac_cmd

        remux_cmd = build_ffmpeg_remux_pcm_to_flac_cmd("ffmpeg.exe", "part_001.mkv", "out_001.mkv", [0])
        self.assertIn("-map", remux_cmd)
        self.assertIn("0", remux_cmd)
        self.assertIn("-c", remux_cmd)
        self.assertIn("copy", remux_cmd)
        self.assertEqual(remux_cmd[remux_cmd.index("-c:a:0") + 1], "flac")

    def test_v32_omdb_tvdb_fallback_and_pasted_episode_parser(self) -> None:
        from config_manager import METADATA_PROVIDERS, available_tv_providers
        from metadata_backend import parse_pasted_episode_list

        # 1. TVDB removed from METADATA_PROVIDERS; OMDb added; legacy TVDB config silently falls back to TMDB
        self.assertIn("OMDb", METADATA_PROVIDERS)
        self.assertNotIn("TVDB", METADATA_PROVIDERS)
        self.assertEqual(available_tv_providers(AppConfig(tmdb_api_key="", omdb_api_key="")), ["Jikan", "TVMaze"])
        self.assertEqual(
            available_tv_providers(AppConfig(tmdb_api_key="t", omdb_api_key="o")),
            ["TMDB", "OMDb", "Jikan", "TVMaze"],
        )

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(
                json.dumps({"metadata_provider": "TVDB", "omdb_api_key": "freekey123"}),
                encoding="utf-8",
            )
            loaded = ConfigManager(cfg_path).load()
            self.assertEqual(loaded.metadata_provider, "TMDB")
            self.assertEqual(loaded.omdb_api_key, "freekey123")

        # 2. Wikipedia / Fandom tab-separated table with double numbers, quotes, citations, and air dates
        wiki_tsv = (
            "No.\tTitle\tOriginal air date\n"
            "13\t13\t\"Discovered! The Deadly Plum-Blossom Technique\"[1]\tJanuary 9, 1981\n"
            "14\t14\t\"Dogma Annihilation? The Demon Doctor's Laughing Gas\"\t1981-01-16\n"
        )
        self.assertEqual(
            parse_pasted_episode_list(wiki_tsv),
            {
                13: "Discovered! The Deadly Plum-Blossom Technique",
                14: "Dogma Annihilation? The Demon Doctor's Laughing Gas",
            },
        )

        # 3. SxxExx and numbered list formats
        mixed = (
            "S01E15 - Genius Monster vs. Rider in a Contest of Wits (January 23, 1981)\n"
            "16. **Help! The One-Eyed Monster Comes to Attack!**\n"
            "Ep 17: I Want Kazuya's Blood! The Strange Sword Calls\n"
        )
        self.assertEqual(
            parse_pasted_episode_list(mixed),
            {
                15: "Genius Monster vs. Rider in a Contest of Wits",
                16: "Help! The One-Eyed Monster Comes to Attack!",
                17: "I Want Kazuya's Blood! The Strange Sword Calls",
            },
        )

        # 4. Plain unnumbered lines using start_episode
        plain = "It Even Attracts Airplanes!!\nIn the Care of a Clock?\n"
        self.assertEqual(
            parse_pasted_episode_list(plain, start_episode=25),
            {25: "It Even Attracts Airplanes!!", 26: "In the Care of a Clock?"},
        )

    def test_v33_hardening_theme_tints_movie_defaults_and_atomic_move(self) -> None:
        from config_manager import BUILTIN_PROFILES
        from metadata_backend import _redact_url_secrets
        from mkvmerge_backend import move_file_with_progress, sanitize_filename
        from theme_manager import resolve_theme_tokens

        # 1. API key redaction in HTTP error URLs
        redacted = _redact_url_secrets("https://api.themoviedb.org/3/search/movie?query=test&api_key=SECRET123")
        self.assertNotIn("SECRET123", redacted)
        self.assertIn("api_key=***", redacted)
        redacted_omdb = _redact_url_secrets("https://www.omdbapi.com/?apikey=MYOMDBKEY&s=Ray")
        self.assertNotIn("MYOMDBKEY", redacted_omdb)
        self.assertIn("apikey=***", redacted_omdb)

        # 2. Windows reserved device names & control characters in sanitize_filename
        self.assertEqual(sanitize_filename("CON"), "_CON")
        self.assertEqual(sanitize_filename("nul.txt"), "_nul.txt")
        self.assertEqual(sanitize_filename("Ray\x00Harryhausen\x1f"), "RayHarryhausen")

        # 3. Theme-tinted backgrounds differ by accent in Dark/Light, while HC stays pure black/white
        dark_blue = resolve_theme_tokens("dark", "#3b82f6")
        dark_sakura = resolve_theme_tokens("dark", "#f472b6")
        self.assertNotEqual(dark_blue["window"], dark_sakura["window"])
        self.assertNotEqual(dark_blue["surface"], dark_sakura["surface"])

        light_blue = resolve_theme_tokens("light", "#3b82f6")
        light_emerald = resolve_theme_tokens("light", "#10b981")
        self.assertNotEqual(light_blue["window"], light_emerald["window"])

        hc_dark_sakura = resolve_theme_tokens("hc_dark", "#f472b6")
        hc_light_sakura = resolve_theme_tokens("hc_light", "#f472b6")
        self.assertEqual(hc_dark_sakura["window"], "#000000")
        self.assertEqual(hc_light_sakura["window"], "#ffffff")

        # 4. Built-in Feature Film / Movie profile defaults to Movies library & sound/direct_rip toggles persist
        from makemkv_backend import has_on_the_fly_decryption_warning

        self.assertTrue(has_on_the_fly_decryption_warning('MSG:3334,1288,0,"It appears that you have on-the-fly decryption software enabled."'))
        self.assertFalse(has_on_the_fly_decryption_warning('MSG:5010,0,0,"Failed to open disc"'))
        self.assertEqual(BUILTIN_PROFILES["Feature Film / Movie"].default_library, "Movies")
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            mgr = ConfigManager(cfg_path)
            cfg = AppConfig(enable_notification_sounds=False, direct_rip_skip_remux=True)
            mgr.save(cfg)
            reloaded = mgr.load()
            self.assertFalse(reloaded.enable_notification_sounds)
            self.assertTrue(reloaded.direct_rip_skip_remux)

            # 5. move_file_with_progress leaves no .part file behind
            src = Path(tmp) / "source.mkv"
            dst = Path(tmp) / "out" / "final.mkv"
            src.write_bytes(b"hello mkv")
            move_file_with_progress(src, dst)
            self.assertTrue(dst.is_file())
            self.assertEqual(dst.read_bytes(), b"hello mkv")
            self.assertFalse(src.exists())
            self.assertFalse((dst.parent / ".final.mkv.part").exists())

    def test_preserve_film_grain_and_batch_renamer(self) -> None:
        from handbrake_backend import build_handbrake_cmd
        from renamer_backend import (
            RenamePlanItem,
            compute_rename_plan,
            detect_episode_from_filename,
            execute_rename_plan,
            guess_series_and_season,
            undo_rename_batch,
        )

        # 1. Preserve film grain flags per encoder
        cmd_x265 = build_handbrake_cmd(
            "HandBrakeCLI.exe", "in.mkv", "out.mkv",
            preset_key="high_quality_1080p_hevc", preserve_grain=True,
        )
        self.assertIn("--encopts", cmd_x265)
        self.assertIn("no-sao=1:strong-intra-smoothing=0:deblock=-1,-1", cmd_x265)

        cmd_x264 = build_handbrake_cmd(
            "HandBrakeCLI.exe", "in.mkv", "out.mkv",
            preset_key="compatible_1080p_h264", preserve_grain=True,
        )
        self.assertIn("--encoder-tune", cmd_x264)
        self.assertIn("film", cmd_x264)

        cmd_gpu = build_handbrake_cmd(
            "HandBrakeCLI.exe", "in.mkv", "out.mkv",
            preset_key="balanced_1080p_hevc", encoder_override="nvenc_h265", preserve_grain=True,
        )
        self.assertNotIn("--encopts", cmd_gpu)
        self.assertNotIn("--encoder-tune", cmd_gpu)

        # 2. Config persistence for compress_preserve_grain
        with tempfile.TemporaryDirectory() as tmp:
            mgr = ConfigManager(Path(tmp) / "config.json")
            mgr.save(AppConfig(compress_preserve_grain=True))
            self.assertTrue(mgr.load().compress_preserve_grain)

        # 3. Episode detection & series/season guessing
        self.assertEqual(detect_episode_from_filename("Cowboy.Bebop.S01E05.1080p.mkv"), (1, 5))
        self.assertEqual(detect_episode_from_filename("Show_2x11_BluRay.mkv"), (2, 11))
        self.assertEqual(detect_episode_from_filename("Trigun - Ep 03.mkv"), (None, 3))
        self.assertIsNone(detect_episode_from_filename("title_t00.mkv"))

        # 4. Batch rename execute + undo round-trip
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "Cowboy Bebop" / "Season 01"
            src_dir.mkdir(parents=True)
            f1 = src_dir / "title_t00.mkv"
            f2 = src_dir / "title_t01.mkv"
            f1.write_bytes(b"ep1")
            f2.write_bytes(b"ep2")

            series_guess, season_guess = guess_series_and_season([f1, f2])
            self.assertEqual(series_guess, "Cowboy Bebop")
            self.assertEqual(season_guess, 1)

            items = [
                RenamePlanItem(source_path=f1, episode_number=1, episode_title="Asteroid Blues"),
                RenamePlanItem(source_path=f2, episode_number=2, episode_title="Stray Dog Strut"),
            ]
            lib_root = root / "Library"
            compute_rename_plan(
                items,
                is_movie_library=False,
                library_root=str(lib_root),
                series_or_movie_title="Cowboy Bebop",
                season=1,
                move_to_library=True,
            )
            self.assertEqual([it.status for it in items], ["Ready", "Ready"])
            completed, errors = execute_rename_plan(items)
            self.assertEqual(errors, [])
            self.assertEqual(len(completed), 2)
            self.assertTrue((lib_root / "Cowboy Bebop" / "Season 01" / "Cowboy Bebop - S01E01 - Asteroid Blues.mkv").is_file())
            self.assertFalse(f1.exists())

            reverted, undo_errs = undo_rename_batch(completed)
            self.assertEqual(undo_errs, [])
            self.assertEqual(reverted, 2)
            self.assertTrue(f1.is_file())
            self.assertTrue(f2.is_file())

        # 5. Staging job_meta.json sidecar round-trip for leftover staged Extras
        from config_manager import BUILTIN_PROFILES
        from makemkv_backend import DiscTitle
        from pipeline_worker import DiscRipBatch, ModeAJob, read_staging_job_meta, write_staging_job_meta

        with tempfile.TemporaryDirectory() as tmp:
            stage_dir = Path(tmp) / "run_123_disc_0_t31"
            rip_dir = stage_dir / "rip"
            rip_dir.mkdir(parents=True)
            staged_mkv = rip_dir / "RAY_t31.mkv"
            staged_mkv.write_bytes(b"mkv")
            job = ModeAJob(
                title=DiscTitle(title_id=31, duration_seconds=600, duration_str="0:10:00", size_bytes=500_000_000, chapter_count=1),
                assigned_start_episode=1,
                role="Extra",
                extra_type="Featurettes",
                extra_name="Ray Harryhausen Featurette",
            )
            batch = DiscRipBatch(
                batch_id="b1",
                disc_spec="disc:0",
                device_path="D:",
                makemkv_exe="makemkvcon64.exe",
                mkvmerge_exe="mkvmerge.exe",
                ffmpeg_exe="",
                makemkv_profile_path="",
                staging_dir=Path(tmp),
                auto_eject=False,
                library_mode="Movies",
                media_server="Plex",
                series_title="Ray Harryhausen Special Effects Titan",
                season=1,
                movie_year="2011",
                imdb_id="tt1697655",
                episode_titles={},
                main_output_dir=Path(tmp),
                extras_output_dir=Path(tmp),
                profile=BUILTIN_PROFILES["Feature Film / Movie"],
                keep_signs_and_songs=True,
                force_manual_review=False,
                pause_chapters_on_multi=False,
                convert_pcm_to_flac=False,
                jobs=[job],
                library_kind="Movie",
            )
            write_staging_job_meta(stage_dir, batch, job)
            loaded = read_staging_job_meta(staged_mkv)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded["library_mode"], "Movies")
            self.assertEqual(loaded["role"], "Extra")
            self.assertEqual(loaded["extra_type"], "Featurettes")
            self.assertEqual(loaded["extra_name"], "Ray Harryhausen Featurette")
            self.assertEqual(loaded["movie_year"], "2011")
            self.assertEqual(loaded["imdb_id"], "tt1697655")

    def test_drive_swap_scsi_timeout_and_stall_guards(self) -> None:
        # 1. Path normalization & DRV identity mismatch helper
        self.assertEqual(normalize_device_path("A:\\"), "a:")
        self.assertEqual(normalize_device_path("b:"), "b:")
        self.assertEqual(normalize_device_path("/dev/rdisk4/"), "/dev/rdisk4")

        drv_a = 'DRV:0,0,999,0,"BD-RE HL-DT-ST WH14NS40","","A:"'
        drv_b = 'DRV:0,0,999,0,"BD-RE ASUS BW-16D1HT","","B:"'
        drv_slot1 = 'DRV:1,0,999,0,"BD-RE ASUS BW-16D1HT","","B:"'
        self.assertIsNone(detect_drive_identity_mismatch(drv_a, "disc:0", "A:"))
        self.assertIsNone(detect_drive_identity_mismatch(drv_slot1, "disc:0", "A:"))
        mismatch = detect_drive_identity_mismatch(drv_b, "disc:0", "A:")
        self.assertIsNotNone(mismatch)
        assert mismatch is not None
        self.assertIn("switched from A: to B:", mismatch)

        # 2. Hardware error classification
        self.assertEqual(
            classify_makemkv_hardware_error(
                'MSG:2003,0,3,"Error \'Scsi error - HARDWARE ERROR:TIMEOUT ON LOGICAL UNIT\' occurred"'
            ),
            "timeout",
        )
        self.assertEqual(
            classify_makemkv_hardware_error(
                'MSG:2003,0,3,"Error \'OS error - STATUS_DEVICE_NOT_CONNECTED\' occurred"'
            ),
            "disconnect",
        )
        self.assertIsNone(classify_makemkv_hardware_error('MSG:5011,0,0,"Operation successfully completed"'))

        # 3. Live run_makemkv_command abort on drive-index swap
        reasons: list[str] = []
        rc, _ = run_makemkv_command(
            [
                sys.executable,
                "-u",
                "-c",
                'import time; print(\'DRV:0,0,999,0,"BD-RE ASUS BW-16D1HT","","B:"\', flush=True); time.sleep(10)',
            ],
            expected_disc_spec="disc:0",
            expected_device_path="A:",
            abort_reason_out=reasons,
        )
        self.assertEqual(rc, -2)
        self.assertEqual(len(reasons), 1)
        self.assertIn("switched from A: to B:", reasons[0])

        # 4. Live run_makemkv_command abort on consecutive SCSI hardware timeouts
        reasons_to: list[str] = []
        rc_to, _ = run_makemkv_command(
            [
                sys.executable,
                "-u",
                "-c",
                (
                    "import time\n"
                    "for _ in range(3):\n"
                    "    print('MSG:2003,0,3,\"Error Scsi error - HARDWARE ERROR:TIMEOUT ON LOGICAL UNIT\"', flush=True)\n"
                    "time.sleep(10)\n"
                ),
            ],
            expected_disc_spec="disc:1",
            expected_device_path="B:",
            max_scsi_timeouts=3,
            abort_reason_out=reasons_to,
        )
        self.assertEqual(rc_to, -2)
        self.assertEqual(len(reasons_to), 1)
        self.assertIn("SCSI hardware timeouts", reasons_to[0])

        # 5. Live run_makemkv_command stall watchdog during silent hang
        reasons_stall: list[str] = []
        rc_stall, _ = run_makemkv_command(
            [
                sys.executable,
                "-u",
                "-c",
                'import time; print(\'PRGC:5057,0,"Analyzing seamless segments"\', flush=True); time.sleep(10)',
            ],
            stall_timeout_seconds=0.4,
            abort_reason_out=reasons_stall,
        )
        self.assertEqual(rc_stall, -2)
        self.assertEqual(len(reasons_stall), 1)
        self.assertIn("Analyzing seamless segments", reasons_stall[0])

    def test_dual_audio_japanese_only_movie_and_macos_helpers(self) -> None:
        from config_manager import BUILTIN_PROFILES, resolve_tool_executable_path
        from renamer_backend import collect_video_files

        movie_prof = BUILTIN_PROFILES["Feature Film / Movie"]

        # 1. Japanese-only BD with 2 JPN audio tracks + ENG full subs:
        #    promotes best JPN lossless track without false ENG-missing drift or duplicate JPN pick.
        jp_tracks = [
            TrackInfo(track_id=0, track_type="video", codec="HEVC", language="und"),
            TrackInfo(track_id=1, track_type="audio", codec="DTS-HD Master Audio", language="jpn"),
            TrackInfo(track_id=2, track_type="audio", codec="AC-3", language="jpn"),
            TrackInfo(track_id=3, track_type="subtitles", codec="HDMV PGS", language="eng", num_frames=1100),
        ]
        jp_triage = triage_tracks(jp_tracks, movie_prof, keep_signs_and_songs=True)
        kept_audio = [t for t in jp_triage.tracks if t.track_type == "audio" and t.keep]
        self.assertEqual([t.track_id for t in kept_audio], [1])
        self.assertTrue(kept_audio[0].default_track)
        self.assertFalse(any("No ENG" in r for r in jp_triage.drift_reasons))

        # 2. French-only BD (neither ENG nor JPN): still keeps FRE fallback AND flags drift for review.
        fr_tracks = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", language="und"),
            TrackInfo(track_id=1, track_type="audio", codec="DTS-HD Master Audio", language="fre"),
            TrackInfo(track_id=2, track_type="subtitles", codec="HDMV PGS", language="eng", num_frames=900),
        ]
        fr_triage = triage_tracks(fr_tracks, movie_prof, keep_signs_and_songs=True)
        fr_audio = [t for t in fr_triage.tracks if t.track_type == "audio" and t.keep]
        self.assertEqual([t.track_id for t in fr_audio], [1])
        self.assertTrue(any("No ENG/JPN audio track found" in r for r in fr_triage.drift_reasons))

        # 3. macOS .app bundle resolution + AppleDouble ._ dotfile filtering
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "MakeMKV.app"
            inner_bin = app_dir / "Contents" / "MacOS" / "makemkvcon"
            inner_bin.parent.mkdir(parents=True, exist_ok=True)
            inner_bin.write_bytes(b"bin")
            self.assertEqual(resolve_tool_executable_path(str(app_dir), "makemkvcon"), str(inner_bin))

            vid_dir = Path(tmp) / "vids"
            vid_dir.mkdir()
            real_mkv = vid_dir / "Ep01.mkv"
            dot_mkv = vid_dir / "._Ep01.mkv"
            real_mkv.write_bytes(b"real")
            dot_mkv.write_bytes(b"appledouble")
            self.assertEqual(collect_video_files([str(vid_dir)]), [real_mkv])

    def test_linux_eject_optical_drive(self) -> None:
        from unittest.mock import MagicMock, patch
        import makemkv_backend

        with patch.object(makemkv_backend.sys, "platform", "linux"):
            ok_proc = MagicMock(returncode=0)
            with patch.object(makemkv_backend.subprocess, "run", return_value=ok_proc) as run_mock:
                self.assertTrue(makemkv_backend.eject_optical_drive("/dev/sr0"))
                run_mock.assert_called_once_with(["eject", "/dev/sr0"], capture_output=True, timeout=10)

            with patch.object(makemkv_backend.subprocess, "run", return_value=ok_proc) as run_mock:
                self.assertTrue(makemkv_backend.eject_optical_drive(""))
                run_mock.assert_called_once_with(["eject"], capture_output=True, timeout=10)

            fail_proc = MagicMock(returncode=1)
            with patch.object(makemkv_backend.subprocess, "run", return_value=fail_proc):
                self.assertFalse(makemkv_backend.eject_optical_drive("/dev/sr0"))

    def test_v34_playlist_only_splits_audit_and_local_encode_cleanup(self) -> None:
        from mkvmerge_backend import analyze_playlist_splits
        from pipeline_worker import EncodeQueueWorker, PostProcessQueueWorker

        sec = 1_000_000_000
        # 8 chapters of 6 min each = 48 min (2x 24-min episodes)
        chapters = [
            ChapterInfo(chapter_number=i + 1, start_ns=i * 360 * sec, end_ns=(i + 1) * 360 * sec)
            for i in range(8)
        ]

        # 1. Clean BD .mpls PlayItem boundaries -> exact splits, no audit
        res_clean = analyze_playlist_splits(
            chapters,
            playitem_durations_ns=[1440 * sec, 1440 * sec],
            is_multi_title=True,
        )
        self.assertTrue(res_clean.used_mpls)
        self.assertEqual(res_clean.splits, [5])
        self.assertEqual(res_clean.audit_reasons, [])

        # 2. Missing .mpls data on multi-episode -> empty splits + Audit reason (no duration guessing!)
        res_missing = analyze_playlist_splits(chapters, playitem_durations_ns=None, is_multi_title=True)
        self.assertFalse(res_missing.used_mpls)
        self.assertEqual(res_missing.splits, [])
        self.assertTrue(any(r.startswith("Audit:") for r in res_missing.audit_reasons))

        # 3. Single PlayItem on multi-episode -> empty splits + Audit reason
        res_single = analyze_playlist_splits(chapters, playitem_durations_ns=[2880 * sec], is_multi_title=True)
        self.assertEqual(res_single.splits, [])
        self.assertTrue(any(r.startswith("Audit:") for r in res_single.audit_reasons))

        # 4. Misaligned PlayItem boundary (>4s from any chapter start) -> empty splits + Audit reason
        res_misaligned = analyze_playlist_splits(
            chapters,
            playitem_durations_ns=[1400 * sec, 1480 * sec],
            is_multi_title=True,
        )
        self.assertEqual(res_misaligned.splits, [])
        self.assertTrue(any(r.startswith("Audit:") for r in res_misaligned.audit_reasons))

        # 5. Single-episode title with no .mpls -> no splits, no audit
        res_ep = analyze_playlist_splits(chapters[:4], playitem_durations_ns=None, is_multi_title=False)
        self.assertEqual(res_ep.splits, [])
        self.assertEqual(res_ep.audit_reasons, [])

        # 6. Batch episode cursor override & staged encode cleanup
        ppw = PostProcessQueueWorker()
        ppw.set_batch_episode_cursor("batch_1", 9)
        self.assertEqual(ppw._batch_ep_cursors["batch_1"], 9)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "run_1"
            ready = root / "local_ready" / "Season 01"
            ready.mkdir(parents=True)
            ep1 = ready / "Show - S01E01.mkv"
            ep2 = ready / "Show - S01E02.mkv"
            ep1.write_bytes(b"1")
            ep2.write_bytes(b"2")

            # Removing ep1 keeps root because ep2 still remains
            EncodeQueueWorker._cleanup_staged_encode_source(ep1, str(root))
            self.assertFalse(ep1.exists())
            self.assertTrue(root.exists())

            # Removing ep2 cleans up the entire staging root
            EncodeQueueWorker._cleanup_staged_encode_source(ep2, str(root))
            self.assertFalse(root.exists())

    def test_v35_docker_config_dir_and_library_path_check(self) -> None:
        import os
        from unittest.mock import patch
        from config_manager import check_library_path, resolve_app_config_dir

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # 1. RIPDECK_CONFIG_DIR env override
            env_cfg = base / "mounted_cfg"
            with patch.dict(os.environ, {"RIPDECK_CONFIG_DIR": str(env_cfg)}):
                self.assertEqual(resolve_app_config_dir(base), env_cfg)

            # 2. Subfolder config/ auto-detected when profiles.json or config.json exists
            with patch.dict(os.environ, {"RIPDECK_CONFIG_DIR": ""}):
                self.assertEqual(resolve_app_config_dir(base), base)
                sub_cfg = base / "config"
                sub_cfg.mkdir()
                (sub_cfg / "profiles.json").write_text("{}", encoding="utf-8")
                self.assertEqual(resolve_app_config_dir(base), sub_cfg)

            # 3. check_library_path missing vs valid with subfolders
            missing = check_library_path(base / "does_not_exist")
            self.assertFalse(missing.exists)
            self.assertFalse(missing.writable)

            lib_dir = base / "tv"
            (lib_dir / "Show A").mkdir(parents=True)
            ok = check_library_path(lib_dir)
            self.assertTrue(ok.exists)
            self.assertTrue(ok.writable)
            self.assertEqual(ok.subfolder_count, 1)
            self.assertFalse(ok.suspicious_empty_mount)

    def test_v36_linux_vaapi_encoders_and_hw_detection(self) -> None:
        from unittest.mock import MagicMock, patch
        import handbrake_backend
        from handbrake_backend import build_handbrake_cmd, detect_available_hw_encoders, resolve_encoder_for_platform

        self.assertEqual(resolve_encoder_for_platform("vce_h265", "linux"), "vaapi_h265")
        self.assertEqual(resolve_encoder_for_platform("vce_h265_10bit", "linux"), "vaapi_h265_10bit")
        self.assertEqual(resolve_encoder_for_platform("vaapi_h265", "win32"), "vce_h265")
        self.assertEqual(resolve_encoder_for_platform("nvenc_h265", "linux"), "nvenc_h265")

        with tempfile.TemporaryDirectory() as tmp:
            fake_hb = Path(tmp) / "HandBrakeCLI"
            fake_hb.write_text("bin", encoding="utf-8")
            with patch.object(handbrake_backend.sys, "platform", "linux"):
                cmd = build_handbrake_cmd(
                    str(fake_hb),
                    Path(tmp) / "in.mkv",
                    Path(tmp) / "out.mkv",
                    encoder_override="vce_h265",
                    quality_rf=21,
                )
                self.assertIn("vaapi_h265", cmd)
                self.assertNotIn("--encoder-preset", cmd)

                mock_proc = MagicMock(stdout="Available encoders: x265 vaapi_h265 vaapi_h265_10bit nvenc_h265", stderr="")
                with patch.object(handbrake_backend.subprocess, "run", return_value=mock_proc):
                    with patch.object(handbrake_backend.Path, "exists", return_value=True):
                        found = detect_available_hw_encoders(str(fake_hb))
                        self.assertIn("vaapi_h265", found)
                        self.assertIn("vaapi_h265_10bit", found)
                        self.assertIn("nvenc_h265", found)

    def test_v37_backup_export_and_fingerprint(self) -> None:
        from config_manager import compute_settings_fingerprint, export_settings_backup

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg_p = base / "config.json"
            prof_p = base / "profiles.json"
            cfg_p.write_text('{"active_profile": "General", "last_backup_dir": "A"}', encoding="utf-8")
            prof_p.write_text('{"profiles": []}', encoding="utf-8")

            fp1 = compute_settings_fingerprint(cfg_p, prof_p)
            # Changing backup metadata or transient per-disc UI state must NOT change fingerprint
            cfg_p.write_text(
                '{"active_profile": "General", "last_backup_dir": "B", "last_series_title": "Cowboy Bebop", "last_season": 2}',
                encoding="utf-8",
            )
            fp2 = compute_settings_fingerprint(cfg_p, prof_p)
            self.assertEqual(fp1, fp2)

            # Changing real setting MUST change fingerprint
            cfg_p.write_text('{"active_profile": "Movies", "last_backup_dir": "B"}', encoding="utf-8")
            fp3 = compute_settings_fingerprint(cfg_p, prof_p)
            self.assertNotEqual(fp1, fp3)

            dest = base / "cloud_backup"
            out_dir = export_settings_backup(dest, cfg_p, prof_p, reason="test")
            self.assertTrue((out_dir / "config.json").is_file())
            self.assertTrue((out_dir / "profiles.json").is_file())
            self.assertTrue((out_dir / "manifest.json").is_file())

    def test_v38_keep_all_non_forced_subs_and_bd_playlist_discovery_sidecars(self) -> None:
        import xml.etree.ElementTree as ET
        from makemkv_backend import (
            discover_disc_playlist_splits,
            parse_mpls_details,
            write_auto_makemkv_profile,
        )
        from mkvmerge_backend import (
            analyze_playlist_splits,
            read_split_sidecar,
            resolve_splits_from_sidecar,
            write_split_sidecar,
        )

        # 1. keep_all subtitle mode keeps all languages, excludes MKV forced_track & "Forced" named tracks,
        #    preserves source_forced across re-triage, and sets Default only on first primary-language track.
        tracks = [
            TrackInfo(track_id=0, track_type="video", codec="AVC", language="und"),
            TrackInfo(track_id=1, track_type="audio", codec="PCM", language="jpn"),
            TrackInfo(track_id=2, track_type="subtitles", codec="PGS", language="eng", forced_track=True, source_forced=True),
            TrackInfo(track_id=3, track_type="subtitles", codec="PGS", language="eng", track_name="English"),
            TrackInfo(track_id=4, track_type="subtitles", codec="PGS", language="jpn", track_name="Japanese"),
            TrackInfo(track_id=5, track_type="subtitles", codec="PGS", language="fre", track_name="French (Forced)"),
            TrackInfo(track_id=6, track_type="subtitles", codec="PGS", language="spa", track_name="Spanish"),
        ]
        keep_all_prof = PublisherProfile(
            name="All Subs Non-Forced",
            description="",
            built_in=False,
            audio_mode="all_non_commentary",
            audio_primary_lang="jpn",
            subtitle_primary_lang="eng",
            subtitle_secondary_lang="jpn",
            subtitle_mode="keep_all",
        )
        res = triage_tracks(tracks, keep_all_prof, keep_signs_and_songs=False)
        by_id = {t.track_id: t for t in res.tracks}
        self.assertFalse(by_id[2].keep)
        self.assertTrue(by_id[2].source_forced)
        self.assertTrue(by_id[3].keep and by_id[3].default_track and not by_id[3].forced_track)
        self.assertTrue(by_id[4].keep and not by_id[4].default_track and not by_id[4].forced_track)
        self.assertFalse(by_id[5].keep)
        self.assertTrue(by_id[6].keep and not by_id[6].default_track and not by_id[6].forced_track)
        self.assertFalse(res.drift_detected)

        # Re-triaging the output tracks still remembers track 2 was source_forced
        res2 = triage_tracks(res.tracks, keep_all_prof, keep_signs_and_songs=False)
        by_id2 = {t.track_id: t for t in res2.tracks}
        self.assertFalse(by_id2[2].keep)
        self.assertTrue(by_id2[3].keep and by_id2[4].keep and by_id2[6].keep)

        # keep_all_matching also excludes forced tracks while keeping non-forced matching languages
        match_prof = PublisherProfile(
            name="Match Non-Forced",
            description="",
            built_in=False,
            subtitle_primary_lang="eng",
            subtitle_secondary_lang="jpn",
            subtitle_mode="keep_all_matching",
            keep_secondary_subs_non_forced=True,
        )
        res_m = triage_tracks(tracks, match_prof, keep_signs_and_songs=False)
        by_idm = {t.track_id: t for t in res_m.tracks}
        self.assertFalse(by_idm[2].keep)
        self.assertTrue(by_idm[3].keep and by_idm[4].keep)
        self.assertFalse(by_idm[5].keep)
        self.assertFalse(by_idm[6].keep)

        # 2. Auto MakeMKV .mmcp.xml profile validity & forced-exclusion rules
        with tempfile.TemporaryDirectory() as tmp:
            mmcp_p = write_auto_makemkv_profile(Path(tmp) / "auto.mmcp.xml")
            xml_text = mmcp_p.read_text(encoding="utf-8")
            root = ET.fromstring(xml_text)
            mkv_settings = root.find("mkvSettings")
            self.assertIsNotNone(mkv_settings)
            self.assertEqual(mkv_settings.attrib.get("ignoreForcedSubtitlesFlag"), "true")
            outputs = root.findall("./trackSettings/output")
            self.assertEqual(len(outputs), 3)
            for out_el in outputs:
                self.assertEqual(out_el.attrib.get("defaultSelection"), "+sel:all,-sel:mvcvideo,-sel:forced,=100:all")

        # 3. MakeMKV SINFO attr 22 (0x200 forced flag) + subtitle_summary excluding forced child streams
        raw_info = (
            'CINFO:32,0,"TEST_DISC"\n'
            'TINFO:0,9,0,"0:24:00"\n'
            'SINFO:0,1,1,0,"Subtitles"\n'
            'SINFO:0,1,3,0,"eng"\n'
            'SINFO:0,1,30,0,"English"\n'
            'SINFO:0,2,1,0,"Subtitles"\n'
            'SINFO:0,2,3,0,"eng"\n'
            'SINFO:0,2,22,0,"512"\n'
            'SINFO:0,2,30,0,"English (forced only)"\n'
            'SINFO:0,3,1,0,"Subtitles"\n'
            'SINFO:0,3,3,0,"jpn"\n'
            'SINFO:0,3,30,0,"Japanese"\n'
        )
        _, parsed_titles = parse_disc_info(raw_info)
        self.assertEqual(len(parsed_titles), 1)
        self.assertFalse(parsed_titles[0].streams[1].is_forced)
        self.assertTrue(parsed_titles[0].streams[2].is_forced)
        self.assertEqual(parsed_titles[0].subtitle_summary(), "ENG x1, JPN x1")

        # 4. Synthetic MPLS0200 parser (PlayItems + PlayListMarks) + sibling episode playlist discovery
        def _build_mpls(items: list[tuple[str, int, int]], marks: list[tuple[int, int]] | None = None) -> bytes:
            # Header (60 bytes): magic + playlist_start + mark_start
            pi_buf = bytearray()
            for clip_id, in_t, out_t in items:
                body = bytearray(20)
                body[0:5] = clip_id.encode("ascii")[:5].ljust(5, b"0")
                body[5:9] = b"M2TS"
                struct.pack_into(">II", body, 12, in_t, out_t)
                pi_buf += struct.pack(">H", len(body)) + body

            pl_header = bytearray(10)
            struct.pack_into(">I", pl_header, 0, 6 + len(pi_buf))
            struct.pack_into(">H", pl_header, 6, len(items))
            playlist_start = 60
            pl_bytes = bytes(pl_header) + bytes(pi_buf)

            mk_bytes = b""
            mark_start = 0
            if marks:
                mark_start = playlist_start + len(pl_bytes)
                mk_buf = bytearray()
                for pid, ts in marks:
                    entry = bytearray(14)
                    entry[1] = 1  # entry mark
                    struct.pack_into(">HI", entry, 2, pid, ts)
                    mk_buf += entry
                mk_hdr = bytearray(6)
                struct.pack_into(">I", mk_hdr, 0, 2 + len(mk_buf))
                struct.pack_into(">H", mk_hdr, 4, len(marks))
                mk_bytes = bytes(mk_hdr) + bytes(mk_buf)

            hdr = bytearray(playlist_start)
            hdr[0:8] = b"MPLS0200"
            struct.pack_into(">II", hdr, 8, playlist_start, mark_start)
            return bytes(hdr) + pl_bytes + mk_bytes

        with tempfile.TemporaryDirectory() as tmp:
            pl_dir = Path(tmp) / "BDMV" / "PLAYLIST"
            pl_dir.mkdir(parents=True)
            t0 = 600 * 45_000
            ep1_len = 85 * 60 * 45_000  # 85-min TV drama special!
            ep2_len = 46 * 60 * 45_000
            ep3_len = 46 * 60 * 45_000

            # Single PlayItem Play-All playlist (00001.mpls) + 3 sibling episode playlists on clip 00000
            (pl_dir / "00001.mpls").write_bytes(
                _build_mpls([("00000", t0, t0 + ep1_len + ep2_len + ep3_len)]),
            )
            (pl_dir / "00010.mpls").write_bytes(_build_mpls([("00000", t0, t0 + ep1_len)]))
            (pl_dir / "00011.mpls").write_bytes(_build_mpls([("00000", t0 + ep1_len, t0 + ep1_len + ep2_len)]))
            (pl_dir / "00012.mpls").write_bytes(_build_mpls([("00000", t0 + ep1_len + ep2_len, t0 + ep1_len + ep2_len + ep3_len)]))

            # Multi-PlayItem playlist with PlayListMarks (00002.mpls)
            (pl_dir / "00002.mpls").write_bytes(
                _build_mpls(
                    [("00001", t0, t0 + ep1_len), ("00002", t0, t0 + ep2_len)],
                    marks=[(0, t0), (0, t0 + 30 * 60 * 45_000), (1, t0), (1, t0 + 20 * 60 * 45_000)],
                )
            )

            info2 = parse_mpls_details(pl_dir / "00002.mpls")
            self.assertIsNotNone(info2)
            self.assertEqual(len(info2.play_items), 2)
            self.assertEqual(len(info2.chapter_marks), 4)

            disc_multi = discover_disc_playlist_splits(pl_dir, "00002.mpls")
            self.assertEqual(disc_multi.discovery_method, "mpls_playitems")
            self.assertEqual(disc_multi.mark_boundary_chapters, [3])

            disc_sib = discover_disc_playlist_splits(pl_dir, "00001.mpls")
            self.assertEqual(disc_sib.discovery_method, "sibling_episode_playlists")
            self.assertEqual(disc_sib.sibling_playlists, ["00010.mpls", "00011.mpls", "00012.mpls"])
            self.assertEqual(len(disc_sib.playitem_durations_ns), 3)

            # Build matching MKV chapters for the 85m + 46m + 46m Play-All file
            sec = 1_000_000_000
            ep1_s = 85 * 60
            ep2_s = 46 * 60
            ep3_s = 46 * 60
            chapters = [
                ChapterInfo(chapter_number=1, start_ns=0, end_ns=2000 * sec),
                ChapterInfo(chapter_number=2, start_ns=2000 * sec, end_ns=ep1_s * sec),
                ChapterInfo(chapter_number=3, start_ns=ep1_s * sec, end_ns=(ep1_s + 1400) * sec),
                ChapterInfo(chapter_number=4, start_ns=(ep1_s + 1400) * sec, end_ns=(ep1_s + ep2_s) * sec),
                ChapterInfo(chapter_number=5, start_ns=(ep1_s + ep2_s) * sec, end_ns=(ep1_s + ep2_s + ep3_s) * sec),
            ]
            split_res = analyze_playlist_splits(chapters, playitem_durations_ns=disc_sib.playitem_durations_ns, is_multi_title=True)
            self.assertTrue(split_res.used_mpls)
            self.assertEqual(split_res.splits, [3, 5])

            # 5. Sidecar write/read/resolve roundtrip + job_meta.json fallback
            mkv_p = Path(tmp) / "title_t00.mkv"
            mkv_p.write_bytes(b"")
            sc_p = write_split_sidecar(
                mkv_p,
                source_playlist="00001.mpls",
                discovery_method=disc_sib.discovery_method,
                playitem_durations_ns=disc_sib.playitem_durations_ns,
                suggested_split_chapters=split_res.splits,
                sibling_playlists=disc_sib.sibling_playlists,
            )
            self.assertIsNotNone(sc_p)
            loaded_sc = read_split_sidecar(mkv_p)
            self.assertIsNotNone(loaded_sc)
            resolved_splits, _ = resolve_splits_from_sidecar(chapters, loaded_sc)
            self.assertEqual(resolved_splits, [3, 5])

            # Delete sidecar and test job_meta.json fallback in parent dir
            sc_p.unlink()
            (Path(tmp) / "job_meta.json").write_text(
                json.dumps({"source_playlist": "00001.mpls", "playitem_durations_ns": disc_sib.playitem_durations_ns}),
                encoding="utf-8",
            )
            loaded_meta = read_split_sidecar(mkv_p)
            self.assertIsNotNone(loaded_meta)
            resolved_meta_splits, _ = resolve_splits_from_sidecar(chapters, loaded_meta)
            self.assertEqual(resolved_meta_splits, [3, 5])

    def test_docker_nonroot_puid_pgid_umask_wiring(self) -> None:
        dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
        compose = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        env_example = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
        entrypoint = (PROJECT_ROOT / "entrypoint.sh").read_text(encoding="utf-8")

        self.assertIn("gosu", dockerfile)
        for key in ("PUID", "PGID", "UMASK"):
            self.assertIn(f"{key}=${{{key}:-", compose)
            self.assertIn(f"{key}=", env_example)
            self.assertIn(f'{key}="${{{key}:-', entrypoint)

        self.assertIn('umask "${UMASK}"', entrypoint)
        self.assertIn('gosu "${TARGET_USER}"', entrypoint)
        self.assertIn('export HOME="${RUN_HOME}"', entrypoint)
        self.assertIn("ln -sfn /root/.MakeMKV", entrypoint)
        self.assertIn("/dev/sr* /dev/sg* /dev/dri/render* /dev/dri/card*", entrypoint)
        # Never recursively chown large NAS /media shares
        self.assertNotIn("chown -R \"${PUID}:${PGID}\" /media", entrypoint)

    def test_handbrake_background_priority_flags(self) -> None:
        import subprocess
        from handbrake_backend import _handbrake_creation_flags

        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        below_norm = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000)
        idle = getattr(subprocess, "IDLE_PRIORITY_CLASS", 0x00000040)

        self.assertEqual(_handbrake_creation_flags("below_normal", platform_name="win32"), no_win | below_norm)
        self.assertEqual(_handbrake_creation_flags("low", platform_name="win32"), no_win | idle)
        self.assertEqual(_handbrake_creation_flags("normal", platform_name="win32"), no_win)
        self.assertEqual(_handbrake_creation_flags("below_normal", platform_name="linux"), 0)

    def test_prerip_preflight_timeout_and_fast_path(self) -> None:
        import time as _time
        from types import SimpleNamespace
        from config_manager import (
            check_library_path,
            run_prerip_preflight,
            run_prerip_preflight_with_timeout,
            run_with_timeout,
        )

        # 1. run_with_timeout returns fast value normally and times out promptly on hung call
        ok, val = run_with_timeout(lambda: 42, timeout_s=1.0, default=-1)
        self.assertTrue(ok)
        self.assertEqual(val, 42)

        t0 = _time.monotonic()
        ok_slow, val_slow = run_with_timeout(lambda: (_time.sleep(2.0), 99)[1], timeout_s=0.1, default=-1)
        elapsed = _time.monotonic() - t0
        self.assertFalse(ok_slow)
        self.assertEqual(val_slow, -1)
        self.assertLess(elapsed, 0.8)

        # 2. Normal fast path: check_library_path(quick=True), disk space, existing eps, extra numbering
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            lib_dir = base / "Anime"
            show_dir = lib_dir / "Argento Soma"
            season_dir = show_dir / "Season 01"
            feat_dir = show_dir / "Featurettes"
            staging_dir = base / "staging"
            season_dir.mkdir(parents=True)
            feat_dir.mkdir(parents=True)
            staging_dir.mkdir(parents=True)
            (lib_dir / "Another Show").mkdir()
            (season_dir / "Argento Soma - S01E01.mkv").write_bytes(b"")
            (season_dir / "Argento Soma - S01E02.mkv").write_bytes(b"")
            (feat_dir / "Extra 1.mkv").write_bytes(b"")

            st_full = check_library_path(lib_dir, quick=False)
            st_quick = check_library_path(lib_dir, quick=True)
            self.assertEqual(st_full.subfolder_count, 2)
            self.assertEqual(st_quick.subfolder_count, 1)
            self.assertTrue(st_quick.exists and st_quick.writable)

            res = run_prerip_preflight(
                dest_root=lib_dir,
                override_dir="",
                staging_dir=staging_dir,
                main_out_dir=season_dir,
                extras_out_dir=show_dir,
                direct_rip_on=False,
                needed_bytes=10 * (1024 ** 3),
                check_episodes=True,
                season=1,
                extra_types=["Featurettes", "Trailers"],
                queued_extra_max_by_type={"Featurettes": 0, "Trailers": 2},
                disk_usage_fn=lambda _p: SimpleNamespace(free=2 * (1024 ** 3)),
                episode_detector=detect_next_episode_number,
                extra_detector=None,
                extra_existing_detector=detect_existing_extra_numbers,
            )
            self.assertFalse(res.dest_timed_out)
            self.assertIsNotNone(res.dest_status)
            self.assertTrue(res.dest_status.exists and res.dest_status.writable)
            self.assertEqual(res.existing_episodes, [1, 2])
            self.assertEqual(res.extra_existing_numbers["Featurettes"], [1])
            self.assertEqual(res.extra_existing_numbers["Trailers"], [])
            self.assertEqual(res.extra_next_numbers["Featurettes"], 2)
            self.assertEqual(res.extra_next_numbers["Trailers"], 3)
            self.assertTrue(any("Staging" in w for w in res.low_space_warnings))

            # 3. Hung NAS path: times out promptly with dest_timed_out=True and preserves queued extra fallback
            def _hung_checker(_p, **_kw):
                _time.sleep(2.0)
                return check_library_path(lib_dir, quick=True)

            t1 = _time.monotonic()
            timed_res = run_prerip_preflight_with_timeout(
                timeout_s=0.12,
                dest_root=lib_dir,
                override_dir="",
                staging_dir=staging_dir,
                main_out_dir=season_dir,
                extras_out_dir=show_dir,
                direct_rip_on=True,
                needed_bytes=0,
                check_episodes=True,
                season=1,
                extra_types=["Featurettes"],
                queued_extra_max_by_type={"Featurettes": 3},
                path_checker=_hung_checker,
                episode_detector=detect_next_episode_number,
                extra_detector=detect_next_extra_number,
            )
            elapsed_hung = _time.monotonic() - t1
            self.assertTrue(timed_res.dest_timed_out)
            self.assertEqual(timed_res.extra_next_numbers["Featurettes"], 4)
            self.assertLess(elapsed_hung, 0.9)

    def test_check_library_path_oserror_and_stale_handle(self) -> None:
        import errno
        from unittest.mock import patch
        from config_manager import check_library_path

        estale = getattr(errno, "ESTALE", 116)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            # 1. Missing directory
            missing = check_library_path(base / "does_not_exist")
            self.assertFalse(missing.exists)
            self.assertFalse(missing.writable)
            self.assertFalse(missing.stale_mount)
            self.assertEqual(missing.error, "Directory does not exist.")

            # 2. Regular file instead of directory
            file_path = base / "not_a_dir.txt"
            file_path.write_text("hi", encoding="utf-8")
            as_file = check_library_path(file_path)
            self.assertFalse(as_file.exists)
            self.assertFalse(as_file.stale_mount)
            self.assertIn("not a directory", as_file.error.lower())

            # 3. os.stat raises ESTALE (stale NFS handle)
            with patch("config_manager.os.stat", side_effect=OSError(estale, "Stale file handle")):
                st_stale = check_library_path(base)
            self.assertFalse(st_stale.exists)
            self.assertFalse(st_stale.writable)
            self.assertTrue(st_stale.stale_mount)
            self.assertIn("Stale file handle", st_stale.error)
            self.assertNotIn("does not exist", st_stale.error.lower())

            # 4. os.stat raises PermissionError (EACCES)
            with patch("config_manager.os.stat", side_effect=PermissionError(errno.EACCES, "Permission denied")):
                st_perm = check_library_path(base)
            self.assertFalse(st_perm.exists)
            self.assertFalse(st_perm.stale_mount)
            self.assertIn("Cannot access directory", st_perm.error)
            self.assertIn("Permission denied", st_perm.error)

            # 5. os.scandir raises ESTALE on an existing directory
            with patch("config_manager.os.scandir", side_effect=OSError(estale, "Stale file handle")):
                st_scan_stale = check_library_path(base)
            self.assertTrue(st_scan_stale.exists)
            self.assertFalse(st_scan_stale.writable)
            self.assertTrue(st_scan_stale.stale_mount)
            self.assertIn("Stale file handle", st_scan_stale.error)


class TestMultiPartJoin(unittest.TestCase):
    def test_parse_mkvmerge_json_enriched_properties(self) -> None:
        raw = json.dumps(
            {
                "container": {"properties": {"duration": 5_400_000_000_000}},
                "tracks": [
                    {
                        "id": 0,
                        "type": "video",
                        "codec": "HEVC/H.265/MPEG-H",
                        "properties": {
                            "codec_id": "V_MPEGH/ISO/HEVC",
                            "pixel_dimensions": "3840x2160",
                            "language": "und",
                        },
                    },
                    {
                        "id": 1,
                        "type": "audio",
                        "codec": "DTS-HD Master Audio",
                        "properties": {
                            "codec_id": "A_DTS",
                            "language": "eng",
                            "audio_channels": 6,
                            "audio_sampling_frequency": 48000,
                        },
                    },
                ],
                "chapters": [{"num_entries": 2}],
            }
        )
        insp = parse_mkvmerge_json(raw, file_path="part1.mkv")
        self.assertTrue(insp.chapters_estimated)
        self.assertEqual(insp.tracks[0].codec_id, "V_MPEGH/ISO/HEVC")
        self.assertEqual(insp.tracks[0].pixel_dimensions, "3840x2160")
        self.assertEqual(insp.tracks[1].audio_channels, 6)
        self.assertEqual(insp.tracks[1].audio_sampling_frequency, 48000)

    def test_auto_match_join_tracks_handles_swapped_ids_channels_forced_and_3parts(self) -> None:
        p1 = MkvInspection(
            file_path="disc1.mkv",
            duration_ns=3_600_000_000_000,
            tracks=[
                TrackInfo(0, "video", "HEVC", codec_id="V_MPEGH/ISO/HEVC", pixel_dimensions="3840x2160", keep=True),
                TrackInfo(1, "audio", "DTS-HD MA", language="eng", codec_id="A_DTS", audio_channels=6, keep=True, default_track=True),
                TrackInfo(2, "audio", "AC3", language="eng", codec_id="A_AC3", audio_channels=2, track_name="Commentary", keep=True),
                TrackInfo(3, "subtitles", "PGS", language="eng", codec_id="S_HDMV/PGS", source_forced=True, forced_track=True, keep=True),
                TrackInfo(4, "subtitles", "PGS", language="eng", codec_id="S_HDMV/PGS", source_forced=False, keep=True),
                TrackInfo(5, "audio", "AC3", language="rus", codec_id="A_AC3", audio_channels=2, keep=True),
            ],
        )
        p2 = MkvInspection(
            file_path="disc2.mkv",
            duration_ns=3_200_000_000_000,
            tracks=[
                TrackInfo(0, "video", "HEVC", codec_id="V_MPEGH/ISO/HEVC", pixel_dimensions="3840x2160"),
                TrackInfo(1, "audio", "AC3", language="eng", codec_id="A_AC3", audio_channels=2, track_name="Director Commentary"),
                TrackInfo(2, "audio", "DTS-HD MA", language="eng", codec_id="A_DTS", audio_channels=6),
                TrackInfo(3, "subtitles", "PGS", language="eng", codec_id="S_HDMV/PGS", source_forced=False),
                TrackInfo(4, "subtitles", "PGS", language="eng", codec_id="S_HDMV/PGS", source_forced=True),
            ],
        )
        p3 = MkvInspection(
            file_path="disc3.mkv",
            duration_ns=1_000_000_000_000,
            tracks=[
                TrackInfo(0, "video", "HEVC", codec_id="V_MPEGH/ISO/HEVC", pixel_dimensions="3840x2160"),
                TrackInfo(1, "audio", "DTS-HD MA", language="eng", codec_id="A_DTS", audio_channels=6),
                TrackInfo(2, "audio", "AC3", language="eng", codec_id="A_AC3", audio_channels=2),
                TrackInfo(3, "subtitles", "PGS", language="eng", codec_id="S_HDMV/PGS", source_forced=True),
                TrackInfo(4, "subtitles", "PGS", language="eng", codec_id="S_HDMV/PGS", source_forced=False),
            ],
        )

        pairs = auto_match_join_tracks(p1.tracks, [p1, p2, p3])
        by_id = {p.part1_track.track_id: p.part_track_ids for p in pairs}
        self.assertEqual(by_id[0], {1: 0, 2: 0})
        self.assertEqual(by_id[1], {1: 2, 2: 1})
        self.assertEqual(by_id[2], {1: 1, 2: 2})
        self.assertEqual(by_id[3], {1: 4, 2: 3})
        self.assertEqual(by_id[4], {1: 3, 2: 4})
        self.assertEqual(by_id[5], {1: None, 2: None})

        # Ensure triage_tracks preserves join metadata (codec_id, pixel_dimensions, audio_channels)
        triaged = triage_tracks(p1.tracks, get_profile("Feature Film / Movie"), keep_signs_and_songs=True)
        triaged_video = next(t for t in triaged.tracks if t.track_type == "video")
        triaged_audio = next(t for t in triaged.tracks if t.track_id == 1)
        self.assertEqual(triaged_video.pixel_dimensions, "3840x2160")
        self.assertEqual(triaged_video.codec_id, "V_MPEGH/ISO/HEVC")
        self.assertEqual(triaged_audio.audio_channels, 6)

    def test_validate_join_mappings_errors_and_warnings(self) -> None:
        p1 = MkvInspection(
            file_path="p1.mkv",
            tracks=[
                TrackInfo(0, "video", "HEVC", codec_id="V_MPEGH/ISO/HEVC", pixel_dimensions="3840x2160", keep=True),
                TrackInfo(1, "audio", "DTS-HD", language="eng", codec_id="A_DTS", audio_channels=6, keep=True),
                TrackInfo(2, "audio", "AC3", language="fra", codec_id="A_AC3", audio_channels=2, keep=False),
            ],
        )
        p2 = MkvInspection(
            file_path="p2.mkv",
            tracks=[
                TrackInfo(0, "video", "HEVC", codec_id="V_MPEGH/ISO/HEVC", pixel_dimensions="3840x2160"),
                TrackInfo(1, "audio", "DTS-HD", language="eng", codec_id="A_DTS", audio_channels=6),
                TrackInfo(2, "audio", "AC3", language="fra", codec_id="A_AC3", audio_channels=2),
                TrackInfo(3, "subtitles", "PGS", language="eng", codec_id="S_HDMV/PGS"),
            ],
        )
        pairs = auto_match_join_tracks(p1.tracks, [p1, p2])
        errs, warns = validate_join_mappings([p1, p2], pairs)
        self.assertEqual(errs, [])
        self.assertEqual(len(warns), 1)
        self.assertIn("#3", warns[0])

        bad_pairs = [
            JoinTrackPair(p1.tracks[0], {1: 0}),
            JoinTrackPair(p1.tracks[1], {1: 2}),
            JoinTrackPair(TrackInfo(9, "audio", "DTS-HD", language="eng", codec_id="A_DTS", audio_channels=6, keep=True), {1: 2}),
        ]
        errs2, _ = validate_join_mappings([p1, p2], bad_pairs)
        self.assertTrue(any("multiple Part 1 tracks" in e for e in errs2))
        self.assertTrue(any("Codec mismatch" in e for e in errs2))

        p3 = MkvInspection(file_path="p3.mkv", tracks=[TrackInfo(0, "video", "HEVC", codec_id="V_MPEGH/ISO/HEVC")])
        non_contig = [JoinTrackPair(p1.tracks[0], {1: None, 2: 0})]
        errs3, _ = validate_join_mappings([p1, p2, p3], non_contig)
        self.assertTrue(any("contiguous" in e for e in errs3))

    def test_build_merged_chapters_trims_short_end_preserves_names_and_offsets(self) -> None:
        sec = 1_000_000_000
        p1 = MkvInspection(
            file_path="p1.mkv",
            duration_ns=120 * sec,
            chapters=[
                ChapterInfo(1, 0, 40 * sec, "Overture"),
                ChapterInfo(2, 40 * sec, 119 * sec, "Chapter 02"),
                ChapterInfo(3, 119 * sec, 120 * sec, "Chapter 03"),
            ],
        )
        p2 = MkvInspection(
            file_path="p2.mkv",
            duration_ns=100 * sec,
            chapters=[
                ChapterInfo(1, 0, 50 * sec, "Entr'acte"),
                ChapterInfo(2, 50 * sec, 98 * sec, "Chapter 02"),
                ChapterInfo(3, 98 * sec, 100 * sec, "Final Credits"),
            ],
        )
        res = build_merged_chapters([p1, p2], trim_short_end_chapters=True)
        self.assertEqual(len(res.trimmed_notes), 1)
        self.assertIn("Part 1 Ch 3", res.trimmed_notes[0])
        self.assertEqual(len(res.chapters), 5)
        self.assertEqual([c.name for c in res.chapters], ["Overture", "Chapter 02", "Entr'acte", "Chapter 04", "Final Credits"])
        self.assertEqual(res.chapters[2].start_ns, 120 * sec)
        self.assertEqual(res.chapters[3].start_ns, 170 * sec)
        ogm = format_ogm_chapters_text(res.chapters)
        self.assertIn("CHAPTER03=00:02:00.000", ogm)
        self.assertIn("CHAPTER03NAME=Entr'acte", ogm)

        p1_long_end = MkvInspection(
            file_path="p1.mkv",
            duration_ns=120 * sec,
            chapters=[
                ChapterInfo(1, 0, 114 * sec, "Chapter 01"),
                ChapterInfo(2, 114 * sec, 120 * sec, "Intermission"),
            ],
        )
        res2 = build_merged_chapters([p1_long_end, p2], trim_short_end_chapters=True)
        self.assertEqual(res2.trimmed_notes, [])
        self.assertEqual(len(res2.chapters), 5)

    def test_build_mkvmerge_join_cmd_flags_and_partial_part1_only(self) -> None:
        pairs = [
            JoinTrackPair(TrackInfo(0, "video", "HEVC", keep=True), {1: 0, 2: 0}),
            JoinTrackPair(TrackInfo(1, "audio", "DTS-HD", language="eng", keep=True, default_track=True, track_name="Main 5.1"), {1: 2, 2: 1}),
            JoinTrackPair(TrackInfo(2, "subtitles", "PGS", language="eng", keep=True, forced_track=True, track_name="Forced"), {1: None, 2: None}),
            JoinTrackPair(TrackInfo(3, "audio", "AC3", language="fra", keep=False), {1: 3, 2: 2}),
        ]
        cmd = build_mkvmerge_join_cmd(
            "mkvmerge.exe",
            ["d1.mkv", "d2.mkv", "d3.mkv"],
            "joined.mkv",
            pairs,
            chapters_file="merged_chapters.txt",
        )
        self.assertIn("--append-mode", cmd)
        self.assertEqual(cmd[cmd.index("--track-order") + 1], "0:0,0:1,0:2")
        self.assertEqual(cmd[cmd.index("--append-to") + 1], "1:0:0:0,2:0:1:0,1:2:0:1,2:1:1:2")
        self.assertEqual(cmd[cmd.index("--chapters") + 1], "merged_chapters.txt")
        self.assertEqual(cmd.count("--no-chapters"), 3)
        self.assertEqual(cmd.count("+"), 2)
        d2_idx = cmd.index("d2.mkv")
        d2_slice = cmd[cmd.index("+") : d2_idx]
        self.assertIn("-S", d2_slice)
        self.assertIn("2", d2_slice)

    def test_real_mkvmerge_join_integration(self) -> None:
        mm = detect_mkvmerge_path()
        if not mm or not Path(mm).is_file():
            fallback = Path(r"C:\Program Files\MKVToolNix\mkvmerge.exe")
            mm = str(fallback) if fallback.is_file() else ""
        if not mm:
            self.skipTest("mkvmerge.exe not installed on host")

        def _write_wav(path: Path, channels: int, dur_sec: int = 2, sr: int = 48000) -> None:
            n_samples = sr * dur_sec
            data_size = n_samples * channels * 2
            hdr = struct.pack(
                "<4sI4s4sIHHIIHH4sI",
                b"RIFF",
                36 + data_size,
                b"WAVE",
                b"fmt ",
                16,
                1,
                channels,
                sr,
                sr * channels * 2,
                channels * 2,
                16,
                b"data",
                data_size,
            )
            path.write_bytes(hdr + (b"\x00" * data_size))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav_stereo = root / "stereo.wav"
            wav_mono = root / "mono.wav"
            _write_wav(wav_stereo, 2, dur_sec=2)
            _write_wav(wav_mono, 1, dur_sec=2)
            srt = root / "sub.srt"
            srt.write_text("1\n00:00:00,100 --> 00:00:01,500\nTest\n", encoding="utf-8")

            ch1 = root / "ch1.txt"
            ch1.write_text(
                "CHAPTER01=00:00:00.000\nCHAPTER01NAME=Overture\n"
                "CHAPTER02=00:00:01.600\nCHAPTER02NAME=Chapter 02\n",
                encoding="utf-8",
            )
            ch2 = root / "ch2.txt"
            ch2.write_text(
                "CHAPTER01=00:00:00.000\nCHAPTER01NAME=Chapter 01\n"
                "CHAPTER02=00:00:01.000\nCHAPTER02NAME=Chapter 02\n",
                encoding="utf-8",
            )

            part1 = root / "part1.mkv"
            part2 = root / "part2.mkv"
            subprocess.run(
                [
                    mm, "-o", str(part1),
                    "--chapters", str(ch1),
                    "--language", "0:eng", str(wav_stereo),
                    "--language", "0:jpn", str(wav_mono),
                    "--language", "0:eng", str(srt),
                ],
                check=True,
                capture_output=True,
            )
            subprocess.run(
                [
                    mm, "-o", str(part2),
                    "--chapters", str(ch2),
                    "--language", "0:jpn", str(wav_mono),
                    "--language", "0:eng", str(wav_stereo),
                    "--language", "0:eng", str(srt),
                ],
                check=True,
                capture_output=True,
            )

            insp1 = inspect_mkv(mm, part1)
            insp2 = inspect_mkv(mm, part2)
            pairs = auto_match_join_tracks(insp1.tracks, [insp1, insp2])
            errs, warns = validate_join_mappings([insp1, insp2], pairs)
            self.assertEqual(errs, [])
            self.assertEqual(warns, [])

            merged_ch = build_merged_chapters([insp1, insp2], trim_short_end_chapters=True)
            self.assertEqual(len(merged_ch.trimmed_notes), 1)
            merged_ch_file = root / "merged_ch.txt"
            merged_ch_file.write_text(format_ogm_chapters_text(merged_ch.chapters), encoding="utf-8")

            joined = root / "joined.mkv"
            cmd = build_mkvmerge_join_cmd(mm, [part1, part2], joined, pairs, chapters_file=merged_ch_file)
            proc = subprocess.run(cmd, capture_output=True, text=True)
            self.assertIn(proc.returncode, (0, 1), msg=proc.stdout + "\n" + proc.stderr)

            joined_insp = inspect_mkv(mm, joined)
            self.assertGreaterEqual(joined_insp.duration_ns, 3_800_000_000)
            self.assertEqual(len(joined_insp.tracks), 3)
            self.assertEqual([c.name for c in joined_insp.chapters], ["Overture", "Chapter 02", "Chapter 03"])

    def test_auto_match_kept_tracks_take_priority_over_unkept(self) -> None:
        p1 = MkvInspection(
            file_path="disc1.mkv",
            duration_ns=1_000_000_000,
            tracks=[
                TrackInfo(0, "video", "HEVC", codec_id="V_MPEGH/ISO/HEVC", pixel_dimensions="1920x1080", keep=True),
                TrackInfo(1, "audio", "AC3", language="eng", codec_id="A_AC3", audio_channels=2, keep=False),
                TrackInfo(2, "audio", "AC3", language="eng", codec_id="A_AC3", audio_channels=2, keep=True),
            ],
        )
        p2 = MkvInspection(
            file_path="disc2.mkv",
            duration_ns=1_000_000_000,
            tracks=[
                TrackInfo(0, "video", "HEVC", codec_id="V_MPEGH/ISO/HEVC", pixel_dimensions="1920x1080"),
                TrackInfo(1, "audio", "AC3", language="eng", codec_id="A_AC3", audio_channels=2),
            ],
        )
        pairs = auto_match_join_tracks(p1.tracks, [p1, p2])
        by_id = {pr.part1_track.track_id: pr.part_track_ids.get(1) for pr in pairs}
        self.assertEqual(by_id[2], 1)
        self.assertIsNone(by_id[1])
        errs, warns = validate_join_mappings([p1, p2], pairs)
        self.assertEqual(errs, [])
        self.assertEqual(warns, [])

    def test_sample_rate_mismatch_rejected_and_validated(self) -> None:
        p1 = MkvInspection(
            file_path="disc1.mkv",
            duration_ns=1_000_000_000,
            tracks=[
                TrackInfo(0, "audio", "FLAC", language="eng", codec_id="A_FLAC", audio_channels=2, audio_sampling_frequency=48000, keep=True),
            ],
        )
        p2 = MkvInspection(
            file_path="disc2.mkv",
            duration_ns=1_000_000_000,
            tracks=[
                TrackInfo(0, "audio", "FLAC", language="eng", codec_id="A_FLAC", audio_channels=2, audio_sampling_frequency=96000),
            ],
        )
        pairs = auto_match_join_tracks(p1.tracks, [p1, p2])
        self.assertIsNone(pairs[0].part_track_ids[1])

        forced_pair = [JoinTrackPair(part1_track=p1.tracks[0], part_track_ids={1: 0})]
        errs, _warns = validate_join_mappings([p1, p2], forced_pair)
        self.assertTrue(any("sample rate mismatch" in e.lower() for e in errs), msg=errs)

    def test_join_temp_work_root_keeps_source_dir_clean(self) -> None:
        from unittest.mock import patch
        from pipeline_worker import PostProcessItem, PostProcessQueueWorker

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "source_ro"
            out_dir = root / "out"
            work_dir = root / "local_staging"
            src_dir.mkdir()
            out_dir.mkdir()
            work_dir.mkdir()

            p1 = src_dir / "part1.mkv"
            p2 = src_dir / "part2.mkv"
            p1.write_bytes(b"1")
            p2.write_bytes(b"2")

            insp1 = MkvInspection(
                file_path=str(p1),
                duration_ns=10_000_000_000,
                tracks=[TrackInfo(0, "video", "HEVC", codec_id="V_MPEGH/ISO/HEVC", pixel_dimensions="1920x1080", keep=True)],
                chapters=[ChapterInfo(1, 0, 10_000_000_000, "Chapter 01")],
            )
            insp2 = MkvInspection(
                file_path=str(p2),
                duration_ns=10_000_000_000,
                tracks=[TrackInfo(0, "video", "HEVC", codec_id="V_MPEGH/ISO/HEVC", pixel_dimensions="1920x1080", keep=True)],
                chapters=[ChapterInfo(1, 0, 10_000_000_000, "Chapter 01")],
            )
            pairs = auto_match_join_tracks(insp1.tracks, [insp1, insp2])

            item = PostProcessItem(
                item_id="j1",
                batch_id="j1",
                mode="mkv",
                source_mkv=p1,
                staging_dir_to_clean=None,
                title_label="Test Join (2 parts)",
                role="Feature Film",
                extra_type="Featurettes",
                extra_name="",
                library_mode="Movies",
                library_kind="Movie",
                media_server="Plex",
                series_title="Test Join",
                season=1,
                assigned_start_episode=1,
                movie_year="2025",
                imdb_id="",
                episode_titles={},
                main_output_dir=out_dir,
                extras_output_dir=out_dir,
                profile=get_profile("Feature Film / Movie"),
                keep_signs_and_songs=True,
                force_manual_review=False,
                pause_chapters_on_multi=False,
                convert_pcm_to_flac=False,
                mkvmerge_exe="mkvmerge.exe",
                ffmpeg_exe="",
                pre_tracks=list(insp1.tracks),
                pre_all_tracks=list(insp1.tracks),
                pre_duration_ns=20_000_000_000,
                join_source_mkvs=[p1, p2],
                join_track_pairs=pairs,
                join_inspections=[insp1, insp2],
                join_clean_chapters=True,
                temp_work_root=work_dir,
            )

            seen_chapters_paths: list[Path] = []
            seen_src_dir_entries_during_run: list[list[str]] = []

            def _fake_run(cmd, **_kwargs):
                seen_src_dir_entries_during_run.append(sorted(p.name for p in src_dir.iterdir()))
                out_idx = cmd.index("-o") + 1
                Path(cmd[out_idx]).write_bytes(b"joined")
                if "--chapters" in cmd:
                    seen_chapters_paths.append(Path(cmd[cmd.index("--chapters") + 1]))
                return 0, ""

            worker = PostProcessQueueWorker()
            with patch("pipeline_worker.run_mkvmerge_command", side_effect=_fake_run):
                outcome = worker._process_one(item)

            self.assertEqual(outcome.status, "succeeded", msg=outcome.error_message)
            self.assertEqual(seen_src_dir_entries_during_run, [["part1.mkv", "part2.mkv"]])
            self.assertEqual(len(seen_chapters_paths), 1)
            self.assertTrue(str(seen_chapters_paths[0]).startswith(str(work_dir)))
            self.assertEqual(list(work_dir.iterdir()), [])
            self.assertTrue(p1.is_file() and p2.is_file())


class ManualAudioSubOverrideTests(unittest.TestCase):
    def test_from_profile_and_apply_preserves_base_and_forces_drift_pause(self) -> None:
        base = PublisherProfile(
            name="Unattended Anime",
            description="Base desc",
            examples="Test",
            built_in=False,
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
            pause_on_drift=False,
            always_manual_review=False,
            include_closed_captions=False,
            default_library="Anime TV",
        )
        roundtrip = ManualAudioSubOverride.from_profile(base)
        self.assertFalse(roundtrip.audio_keep_all)
        self.assertEqual(roundtrip.audio_languages, ("jpn",))
        self.assertEqual(roundtrip.audio_default_lang, "jpn")
        self.assertEqual(roundtrip.subtitle_languages, ("eng",))
        self.assertEqual(roundtrip.subtitle_default_lang, "eng")
        self.assertTrue(roundtrip.include_forced_subs)

        override = ManualAudioSubOverride(
            audio_keep_all=False,
            audio_languages=("fra", "ENG", "jpn"),
            audio_default_lang="fra",
            audio_quality="lossy",
            exclude_commentary=False,
            subtitle_keep_all=False,
            subtitle_languages=("sv", "tha", "ara"),
            subtitle_default_lang="",  # off by default
            include_forced_subs=True,
            include_closed_captions=True,
        )
        eff = override.apply_to_profile(base)

        # Base remains immutable
        self.assertEqual(base.audio_primary_lang, "jpn")
        self.assertFalse(base.pause_on_drift)
        self.assertFalse(base.include_closed_captions)

        # Non-audio/sub fields preserved; name tagged; drift pause forced on
        self.assertEqual(eff.name, "Unattended Anime (One-Off)")
        self.assertEqual(eff.title_strategy, "mega_preferred")
        self.assertEqual(eff.default_library, "Anime TV")
        self.assertTrue(eff.pause_chapters_for_mega)
        self.assertTrue(eff.pause_on_drift)
        self.assertFalse(eff.always_manual_review)

        # Normalized multi-language audio/sub fields
        self.assertEqual(eff.audio_mode, "custom_langs")
        self.assertEqual(eff.audio_keep_languages, ("fre", "eng", "jpn"))
        self.assertEqual(eff.audio_default_lang, "fre")
        self.assertEqual(eff.audio_quality, "lossy")
        self.assertFalse(eff.exclude_commentary)
        self.assertEqual(eff.subtitle_mode, "custom_langs")
        self.assertEqual(eff.subtitle_keep_languages, ("swe", "tha", "ara"))
        self.assertEqual(eff.subtitle_default_lang, "")
        self.assertTrue(eff.include_forced_subs)
        self.assertTrue(eff.include_closed_captions)
        self.assertIn("(No Default)", eff.summary_text())
        self.assertIn("FRE (Default)", eff.summary_text())

        # Idempotent suffix when applied again
        eff2 = override.apply_to_profile(eff)
        self.assertEqual(eff2.name, "Unattended Anime (One-Off)")

    def test_multi_language_audio_default_and_no_default(self) -> None:
        base = get_profile("General TV — Dual Audio")
        tracks = [
            TrackInfo(0, "video", "AVC", language="und", keep=True),
            TrackInfo(1, "audio", "FLAC", language="eng", keep=True),
            TrackInfo(2, "audio", "FLAC", language="jpn", keep=True),
            TrackInfo(3, "audio", "AC3", language="fre", keep=True),
            TrackInfo(4, "audio", "AC3", language="ger", keep=True),
        ]
        ov_fre_def = ManualAudioSubOverride(
            audio_keep_all=False,
            audio_languages=("eng", "jpn", "fre"),
            audio_default_lang="fre",
            audio_quality="lossless",
            subtitle_keep_all=False,
            subtitle_languages=(),
            subtitle_default_lang="",
        )
        res = triage_tracks(tracks, profile=ov_fre_def.apply_to_profile(base), keep_signs_and_songs=True)
        by_id = {t.track_id: t for t in res.tracks}
        self.assertTrue(by_id[1].keep and not by_id[1].default_track)
        self.assertTrue(by_id[2].keep and not by_id[2].default_track)
        self.assertTrue(by_id[3].keep and by_id[3].default_track)
        self.assertFalse(by_id[4].keep)
        # Zero subtitle languages requested -> no subtitle drift
        self.assertFalse(res.drift_detected, msg=str(res.drift_reasons))

        ov_no_def = ManualAudioSubOverride(
            audio_keep_all=False,
            audio_languages=("eng", "jpn"),
            audio_default_lang="",
            audio_quality="lossless",
            subtitle_keep_all=False,
            subtitle_languages=(),
            subtitle_default_lang="",
        )
        res_nd = triage_tracks(tracks, profile=ov_no_def.apply_to_profile(base), keep_signs_and_songs=True)
        by_id_nd = {t.track_id: t for t in res_nd.tracks}
        self.assertTrue(by_id_nd[1].keep and not by_id_nd[1].default_track)
        self.assertTrue(by_id_nd[2].keep and not by_id_nd[2].default_track)
        self.assertFalse(by_id_nd[3].keep)
        self.assertFalse(by_id_nd[4].keep)

    def test_random_subtitle_languages_no_default_forced_and_cc(self) -> None:
        base = get_profile("Play-All / Multi-Episode")
        tracks = [
            TrackInfo(0, "video", "AVC", language="und", keep=True),
            TrackInfo(1, "audio", "FLAC", language="jpn", keep=True),
            TrackInfo(2, "subtitles", "PGS", language="eng", num_frames=400, keep=True),
            TrackInfo(3, "subtitles", "PGS", language="swe", num_frames=390, keep=True),
            TrackInfo(4, "subtitles", "PGS", language="tha", num_frames=50, source_forced=True, forced_track=True, keep=True),
            TrackInfo(5, "subtitles", "PGS", language="ara", track_name="Arabic SDH", num_frames=420, keep=True),
        ]
        ov_off = ManualAudioSubOverride(
            audio_keep_all=False,
            audio_languages=("jpn",),
            audio_default_lang="jpn",
            subtitle_keep_all=False,
            subtitle_languages=("swe", "tha", "ara"),
            subtitle_default_lang="",  # none / off by default
            include_forced_subs=False,
            include_closed_captions=False,
        )
        res_off = triage_tracks(tracks, profile=ov_off.apply_to_profile(base), keep_signs_and_songs=True)
        by_id = {t.track_id: t for t in res_off.tracks}
        self.assertFalse(by_id[2].keep)
        self.assertTrue(by_id[3].keep and not by_id[3].default_track)
        self.assertFalse(by_id[4].keep)  # forced excluded
        self.assertFalse(by_id[5].keep)  # CC excluded

        ov_on = ManualAudioSubOverride(
            audio_keep_all=False,
            audio_languages=("jpn",),
            audio_default_lang="jpn",
            subtitle_keep_all=False,
            subtitle_languages=("swe", "tha", "ara"),
            subtitle_default_lang="",
            include_forced_subs=True,
            include_closed_captions=True,
        )
        res_on = triage_tracks(tracks, profile=ov_on.apply_to_profile(base), keep_signs_and_songs=True)
        by_id_on = {t.track_id: t for t in res_on.tracks}
        self.assertFalse(by_id_on[2].keep)
        self.assertTrue(by_id_on[3].keep and not by_id_on[3].default_track)
        self.assertTrue(by_id_on[4].keep and by_id_on[4].forced_track and not by_id_on[4].default_track)
        self.assertTrue(by_id_on[5].keep and not by_id_on[5].default_track)

    def test_keep_all_subtitles_no_default_and_norm_lang(self) -> None:
        self.assertEqual(_norm_lang("nld"), "dut")
        self.assertEqual(_norm_lang("ces"), "cze")
        self.assertEqual(_norm_lang("sv"), "swe")
        self.assertEqual(_norm_lang("fra"), "fre")

        base = get_profile("General TV — Dual Audio")
        tracks = [
            TrackInfo(0, "video", "AVC", language="und", keep=True),
            TrackInfo(1, "audio", "FLAC", language="eng", keep=True),
            TrackInfo(2, "subtitles", "PGS", language="swe", num_frames=300, keep=True),
            TrackInfo(3, "subtitles", "PGS", language="tha", num_frames=280, keep=True),
            TrackInfo(4, "subtitles", "PGS", language="dut", num_frames=30, source_forced=True, forced_track=True, keep=True),
        ]
        ov_all = ManualAudioSubOverride(
            audio_keep_all=True,
            audio_default_lang="",
            subtitle_keep_all=True,
            subtitle_default_lang="",
            include_forced_subs=True,
            include_closed_captions=True,
        )
        res = triage_tracks(tracks, profile=ov_all.apply_to_profile(base), keep_signs_and_songs=True)
        for t in res.tracks:
            if t.track_type in ("audio", "subtitles"):
                self.assertTrue(t.keep)
                self.assertFalse(t.default_track)

    def test_custom_langs_profile_persistence_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pm = ProfileManager(Path(tmp) / "profiles.json")
            base = get_profile("General TV — Dual Audio")
            ov = ManualAudioSubOverride(
                audio_keep_all=False,
                audio_languages=("eng", "fre", "ger"),
                audio_default_lang="fre",
                subtitle_keep_all=False,
                subtitle_languages=("swe", "ara"),
                subtitle_default_lang="",
                include_forced_subs=False,
                include_closed_captions=True,
            )
            eff = ov.apply_to_profile(base)
            custom = PublisherProfile(
                name="My Euro Disc",
                description=eff.description,
                built_in=False,
                title_strategy=eff.title_strategy,
                audio_mode=eff.audio_mode,
                audio_primary_lang=eff.audio_primary_lang,
                audio_secondary_lang=eff.audio_secondary_lang,
                audio_quality=eff.audio_quality,
                exclude_commentary=eff.exclude_commentary,
                subtitle_primary_lang=eff.subtitle_primary_lang,
                subtitle_secondary_lang=eff.subtitle_secondary_lang,
                subtitle_mode=eff.subtitle_mode,
                keep_secondary_subs_non_forced=eff.keep_secondary_subs_non_forced,
                pause_chapters_for_mega=eff.pause_chapters_for_mega,
                pause_on_drift=True,
                always_manual_review=False,
                include_closed_captions=eff.include_closed_captions,
                audio_keep_languages=eff.audio_keep_languages,
                audio_default_lang=eff.audio_default_lang,
                subtitle_keep_languages=eff.subtitle_keep_languages,
                subtitle_default_lang=eff.subtitle_default_lang,
                include_forced_subs=eff.include_forced_subs,
            )
            pm.save_custom(custom)
            reloaded = ProfileManager(Path(tmp) / "profiles.json").get("My Euro Disc")
            self.assertEqual(reloaded.audio_mode, "custom_langs")
            self.assertEqual(reloaded.audio_keep_languages, ("eng", "fre", "ger"))
            self.assertEqual(reloaded.audio_default_lang, "fre")
            self.assertEqual(reloaded.subtitle_mode, "custom_langs")
            self.assertEqual(reloaded.subtitle_keep_languages, ("swe", "ara"))
            self.assertEqual(reloaded.subtitle_default_lang, "")
            self.assertFalse(reloaded.include_forced_subs)
            self.assertTrue(reloaded.include_closed_captions)

    def test_find_drive_spec_for_device(self) -> None:
        drives_normal = [
            OpticalDrive(index=0, visible=2, flags=0, drive_name="WH14NS40", disc_name="DISC_A", device_path="A:"),
            OpticalDrive(index=1, visible=2, flags=0, drive_name="BW-16D1HT", disc_name="DISC_B", device_path="B:\\"),
        ]
        self.assertEqual(find_drive_spec_for_device(drives_normal, "a:\\"), "disc:0")
        self.assertEqual(find_drive_spec_for_device(drives_normal, "B:"), "disc:1")
        self.assertIsNone(find_drive_spec_for_device(drives_normal, "Z:"))

        drives_swapped = [
            OpticalDrive(index=0, visible=2, flags=0, drive_name="BW-16D1HT", disc_name="DISC_B", device_path="B:"),
            OpticalDrive(index=1, visible=2, flags=0, drive_name="WH14NS40", disc_name="DISC_A", device_path="A:"),
        ]
        self.assertEqual(find_drive_spec_for_device(drives_swapped, "B:"), "disc:0")
        self.assertEqual(find_drive_spec_for_device(drives_swapped, "a:"), "disc:1")

    def test_makemkv_startup_lock_serializes_open_and_releases_on_save(self) -> None:
        import threading
        import time

        shared_lock = threading.Lock()
        events: list[tuple[str, float]] = []
        ev_lock = threading.Lock()

        def _rec(tag: str) -> None:
            with ev_lock:
                events.append((tag, time.monotonic()))

        script_1 = (
            "import time\n"
            "print('OPEN_1', flush=True)\n"
            "time.sleep(0.35)\n"
            "print('PRGC:5017,0,\"Saving to MKV file\"', flush=True)\n"
            "time.sleep(0.45)\n"
            "print('DONE_1', flush=True)\n"
        )
        script_2 = (
            "import time\n"
            "print('OPEN_2', flush=True)\n"
            "print('PRGC:5017,0,\"Saving to MKV file\"', flush=True)\n"
            "time.sleep(0.1)\n"
            "print('DONE_2', flush=True)\n"
        )

        def _run_one(script: str) -> None:
            run_makemkv_command(
                [sys.executable, "-u", "-c", script],
                log_callback=lambda line: _rec(line) if line in ("OPEN_1", "DONE_1", "OPEN_2", "DONE_2") else None,
                startup_lock=shared_lock,
                startup_lock_timeout_seconds=10.0,
            )

        t1 = threading.Thread(target=_run_one, args=(script_1,))
        t2 = threading.Thread(target=_run_one, args=(script_2,))
        t1.start()
        time.sleep(0.08)
        t2.start()
        t1.join(timeout=5.0)
        t2.join(timeout=5.0)

        times = dict(events)
        self.assertIn("OPEN_1", times)
        self.assertIn("OPEN_2", times)
        self.assertIn("DONE_1", times)
        # Thread 2 must wait while thread 1 is opening (~0.35s), then start BEFORE thread 1 finishes streaming (~0.80s)
        self.assertGreaterEqual(times["OPEN_2"] - times["OPEN_1"], 0.25)
        self.assertLess(times["OPEN_2"], times["DONE_1"])

    def test_makemkv_decryption_warning_callback_fires_once(self) -> None:
        calls: list[int] = []
        script = (
            "print('MSG:3334,1288,0,\"It appears that you have on-the-fly decryption software enabled\"', flush=True)\n"
            "print('MSG:3334,1288,0,\"Duplicate warning line\"', flush=True)\n"
            "print('MSG:5011,0,0,\"Operation successfully completed\"', flush=True)\n"
        )
        rc, _out = run_makemkv_command(
            [sys.executable, "-u", "-c", script],
            decryption_warning_callback=lambda: calls.append(1),
        )
        self.assertEqual(rc, 0)
        self.assertEqual(len(calls), 1)

    def test_safe_single_drive_mode_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cm = ConfigManager(cfg_path)
            default_cfg = cm.load()
            self.assertFalse(default_cfg.safe_single_drive_mode)

            default_cfg.safe_single_drive_mode = True
            cm.save(default_cfg)
            reloaded = cm.load()
            self.assertTrue(reloaded.safe_single_drive_mode)

    def test_extract_makemkv_failure_summary(self) -> None:
        scsi_log = "\n".join(
            [
                'MSG:2003,16777216,3,"Error \'OS error - The specified request is not a valid operation for the target device\' occurred while reading \'\\\\Device\\\\CdRom1\' at offset \'58549727232\'","Error \'%1\'","OS error"',
                'MSG:2003,16777216,3,"Error \'Scsi error - ILLEGAL REQUEST:INVALID FIELD IN CDB\' occurred while reading \'/BDMV/STREAM/00009.m2ts\' at offset \'58549727232\'","Error \'%1\'","Scsi error"',
                'MSG:1002,32,1,"LIBMKV_TRACE: Exception: Error in p->FetchFrames(2,true)","LIBMKV_TRACE: %1","Exception"',
                'MSG:5003,0,2,"Failed to save title 1 to file C:\\\\Video\\\\test.mkv","Failed to save title %1 to file %2","1","C:\\\\Video\\\\test.mkv"',
                'MSG:5004,128,2,"0 titles saved, 1 failed","%1 titles saved, %2 failed","0","1"',
            ]
        )
        summary = extract_makemkv_failure_summary(scsi_log)
        self.assertIn("MakeMKV failed to save title", summary)
        self.assertIn("ILLEGAL REQUEST:INVALID FIELD IN CDB", summary)

        only_save_fail = (
            'MSG:5003,0,2,"Failed to save title 1 to file C:\\\\Video\\\\test.mkv",'
            '"Failed to save title %1 to file %2","1","C:\\\\Video\\\\test.mkv"\n'
            'MSG:5004,128,2,"0 titles saved, 1 failed","%1 titles saved, %2 failed","0","1"'
        )
        self.assertIn("Failed to save title 1", extract_makemkv_failure_summary(only_save_fail))

        clean_ok = 'MSG:5005,128,1,"1 titles saved","%1 titles saved","1"\nMSG:5011,0,0,"Operation successfully completed","Operation successfully completed"'
        self.assertEqual(extract_makemkv_failure_summary(clean_ok), "")


if __name__ == "__main__":
    unittest.main()
