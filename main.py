"""Entrypoint for RipDeck."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import threading
import traceback

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QDialog

from config_manager import AppConfig, ConfigManager, ProfileManager
from makemkv_backend import DiscTitle
from pipeline_worker import MetadataLookupWorker
from theme_manager import ACCENT_PRESETS, THEME_MODES, apply_theme
from ui_mainwindow import BackupRestoreDialog, CustomSearchDialog, FirstRunDialog, MainWindow, SettingsDialog


SINGLE_INSTANCE_SERVER_NAME = "RipDeck_SingleInstance_v1"


class SingleInstanceLock:
    """Prevents multiple RipDeck instances from colliding on optical drives via a local IPC socket."""

    def __init__(self, server_name: str = SINGLE_INSTANCE_SERVER_NAME) -> None:
        self.server_name = server_name
        self._server: QLocalServer | None = None

    def try_acquire(self) -> bool:
        probe = QLocalSocket()
        probe.connectToServer(self.server_name)
        if probe.waitForConnected(250):
            probe.write(b"RAISE\n")
            probe.flush()
            probe.waitForReadyRead(300)
            probe.disconnectFromServer()
            return False

        QLocalServer.removeServer(self.server_name)
        server = QLocalServer()
        if not server.listen(self.server_name):
            # Another process may have bound right between probe and listen; treat conservatively as running
            return False
        self._server = server
        return True

    def attach_window(self, window: MainWindow) -> None:
        if self._server is None:
            return

        def _on_new_connection() -> None:
            if self._server is None:
                return
            while self._server.hasPendingConnections():
                client = self._server.nextPendingConnection()
                if client is None:
                    continue
                client.waitForReadyRead(200)
                client.write(b"OK\n")
                client.flush()
                client.disconnectFromServer()
                if window.isMinimized():
                    window.showNormal()
                window.show()
                window.raise_()
                window.activateWindow()
                try:
                    window.append_log("[ui] Prevented second RipDeck instance — focused existing window.")
                except Exception:
                    pass

        self._server.newConnection.connect(_on_new_connection)

    def release(self) -> None:
        if self._server is not None:
            self._server.close()
            QLocalServer.removeServer(self.server_name)
            self._server = None


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    smoke_test = "--smoke-test" in args

    app = QApplication(sys.argv)
    app.setApplicationName("RipDeck")

    instance_lock: SingleInstanceLock | None = None
    if not smoke_test:
        instance_lock = SingleInstanceLock()
        if not instance_lock.try_acquire():
            return 0
        app.aboutToQuit.connect(instance_lock.release)

    smoke_tmp = tempfile.TemporaryDirectory() if smoke_test else None
    if smoke_tmp is not None:
        tmp_base = Path(smoke_tmp.name)
        profile_mgr = ProfileManager(tmp_base / "profiles.json")
        config_mgr = ConfigManager(tmp_base / "config.json", profile_manager=profile_mgr)
        config_mgr.base_dir = tmp_base
    else:
        profile_mgr = ProfileManager()
        config_mgr = ConfigManager(profile_manager=profile_mgr)
    cfg = config_mgr.load()
    apply_theme(app, cfg.theme_mode, cfg.theme_accent, cfg.theme_custom_accent)

    if not smoke_test and not config_mgr.config_path.is_file():
        if profile_mgr.profiles_path.is_file():
            # Reuse persisted profiles (e.g. Docker /app/config rebuild) without re-prompting to rebuild them.
            cfg.first_run_completed = True
            config_mgr.save(cfg)
        else:
            wizard = FirstRunDialog(cfg, profile_mgr)
            if wizard.exec() == QDialog.DialogCode.Accepted:
                cfg = wizard.apply_choices()
            else:
                cfg.first_run_completed = True
            config_mgr.save(cfg)

    window = MainWindow(
        config_manager=config_mgr,
        profile_manager=profile_mgr,
        auto_detect_drives=not smoke_test,
    )
    if instance_lock is not None:
        instance_lock.attach_window(window)

    if not smoke_test:
        orig_sys_hook = sys.excepthook
        orig_thread_hook = getattr(threading, "excepthook", None)

        def _log_unhandled(exc_type, exc_val, exc_tb) -> None:
            tb_text = "".join(traceback.format_exception(exc_type, exc_val, exc_tb)).rstrip()
            try:
                window._file_logger.error("Unhandled UI exception:\n%s", tb_text)
            except Exception:
                pass
            if orig_sys_hook is not None:
                orig_sys_hook(exc_type, exc_val, exc_tb)

        def _log_thread_unhandled(args) -> None:
            tb_text = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)).rstrip()
            try:
                thread_name = args.thread.name if args.thread else "unknown"
                window._file_logger.error("Unhandled thread (%s) exception:\n%s", thread_name, tb_text)
            except Exception:
                pass
            if orig_thread_hook is not None:
                orig_thread_hook(args)

        sys.excepthook = _log_unhandled
        if hasattr(threading, "excepthook"):
            threading.excepthook = _log_thread_unhandled

    window.show()

    if smoke_test:
        assert window.profile_combo.count() >= 1
        assert window.start_ep_spin.minimum() == 0
        assert window.mode_b_start_ep_spin.minimum() == 0
        assert window.library_mode_combo.count() >= 3
        assert window.mode_tabs.count() == 6
        assert window.mode_tabs.tabText(0) == "1. Rip Optical Disc"
        assert window.mode_tabs.tabText(1) == "2. Review Queue"
        assert window.mode_tabs.tabText(2) == "3. Compress Video"
        assert window.mode_tabs.tabText(3) == "4. Process Existing MKV"
        assert window.mode_tabs.tabText(4) == "5. Batch Rename"
        assert "Jobs" in window.mode_tabs.tabText(5)
        assert window.compress_preserve_grain_cb is not None
        assert not window.compress_preserve_grain_cb.isChecked()
        assert window.rename_table is not None
        assert window.rename_table.columnCount() == 6
        assert window.rename_library_combo.count() >= 3
        assert window.titles_table.columnCount() == 12
        assert window.footer_compress_bar is not None
        assert window.footer_compress_bar.isHidden()
        assert window.selected_totals_label is not None
        assert window.jobs_active_table is not None
        assert window.jobs_done_table is not None
        assert window.log_filter_combo is not None
        assert window.review_track_widget.table.columnCount() == 10
        assert window.review_chapter_widget.table.columnCount() == 7
        assert window.mode_b_track_widget.table.columnCount() == 10
        assert window.mode_b_chapter_widget.table.columnCount() == 7
        assert window.review_chapter_widget.pattern_start_spin.value() == 6
        assert window.mode_b_chapter_widget.pattern_step_spin.value() == 5
        assert window.review_chapter_widget.trim_end_cb is not None
        assert window.mode_b_chapter_widget.trim_end_cb is not None
        assert window.active_drives_grid is not None
        assert window.process_progress_bar is not None
        assert window.rip_options_frame is not None
        assert not window.rip_options_frame.isHidden()
        assert window.keep_signs_cb.text() == "Keep Signs && Songs"
        assert window.report_btn.isEnabled()
        assert window.queue_manager.snapshot_queue() == (None, [], "")
        assert window.empty_hint_frame is not None
        assert window.apply_review_to_disc_cb is not None
        assert bool(window.profile_summary_label.text())

        # Tab 4 (Compress Video) & Top Options Bar v3.1 smoke guards
        assert window.top_compress_extras_cb is not None
        assert window.top_compress_all_cb is not None
        assert window.auto_compress_extras_cb is not None
        assert window.auto_compress_all_cb is not None
        assert window.compress_preset_combo.count() >= 6
        assert window.compress_encoder_combo.count() >= 7
        assert window.compress_rf_spin.value() == 20
        assert window.compress_audio_combo.count() >= 4
        assert window.compress_keep_subs_cb.isChecked()
        assert not window.compress_replace_cb.isChecked()
        assert window.compress_progress_bar is not None
        assert window.compress_queue_table is not None
        assert window.queue_manager.snapshot_encode_queue() == (None, [], "")
        assert window.compress_custom_row.isHidden()
        assert not window.compress_enc_row.isHidden()
        custom_idx = window.compress_preset_combo.findData("custom_json")
        assert custom_idx >= 0
        window.compress_preset_combo.setCurrentIndex(custom_idx)
        assert not window.compress_custom_row.isHidden()
        assert window.compress_enc_row.isHidden()
        assert window.compress_preserve_grain_cb.isHidden()
        window.compress_preset_combo.setCurrentIndex(0)
        assert window.compress_custom_row.isHidden()
        assert not window.compress_enc_row.isHidden()
        assert not window.compress_preserve_grain_cb.isHidden()

        # Exercise SettingsDialog HandBrakeCLI & Safe Single-Drive Mode fields without mutating disk files
        sdlg = SettingsDialog(cfg, profile_mgr, parent=window)
        assert sdlg.handbrake_edit is not None
        assert sdlg.safe_single_drive_cb is not None
        assert not sdlg.safe_single_drive_cb.isChecked()
        sdlg.close()

        # Verify Xreveal banner, non-blocking drive abort alert, and Safe Single-Drive Mode toggle
        assert window.xreveal_banner_frame.isHidden()
        window._on_decryption_conflict_detected("disc:0")
        assert not window.xreveal_banner_frame.isHidden()
        window.xreveal_dismiss_btn.click()
        assert window.xreveal_banner_frame.isHidden()
        window._on_drive_aborted("disc:0", "Simulated USB disconnect")
        assert "Simulated USB disconnect" in window.process_status_label.text()
        window.queue_manager.set_safe_single_drive_mode(True)
        window.queue_manager.set_safe_single_drive_mode(False)

        # Exercise 3-step Guided Setup Wizard & Backup/Restore dialog without mutating disk files
        wiz = FirstRunDialog(cfg, profile_mgr, is_rerun=True, parent=window)
        assert wiz.pages.count() == 3
        assert wiz.pages.currentIndex() == 0
        assert wiz.lang_override_row.isHidden()
        wiz.use_sys_lang_cb.setChecked(False)
        assert not wiz.lang_override_row.isHidden()
        assert wiz.tv_shows_edit is not None
        wiz._go_next()
        assert wiz.pages.currentIndex() == 1
        wiz._go_next()
        assert wiz.pages.currentIndex() == 2
        assert len(wiz._build_planned_profiles()) >= 1
        wiz.close()

        backup_dlg = BackupRestoreDialog(
            config_mgr.base_dir,
            config_mgr.config_path,
            profile_mgr.profiles_path,
            parent=window,
        )
        assert backup_dlg.list_widget is not None
        backup_dlg.close()

        # Regression guard: episodes_fetched Signal(object) must preserve dict[int, str]
        received_eps: list[dict[int, str]] = []
        meta_probe = MetadataLookupWorker("fetch_episodes", "TMDB")
        meta_probe.episodes_fetched.connect(lambda d: received_eps.append(d))
        meta_probe.episodes_fetched.emit({1: "Ep One", 2: "Ep Two"})
        assert received_eps == [{1: "Ep One", 2: "Ep Two"}], f"Signal dropped int keys: {received_eps}"

        # CustomSearchDialog exposes configured API-key engines (TMDB/OMDb) + keyless engines + Paste Episode List tab
        cs_none = CustomSearchDialog(AppConfig(tmdb_api_key="", omdb_api_key=""), "Tojima", 1, parent=window)
        assert [cs_none.provider_combo.itemText(i) for i in range(cs_none.provider_combo.count())] == ["Jikan", "TVMaze"]
        assert cs_none.tabs.count() == 2
        assert cs_none.paste_edit is not None
        cs_none.paste_edit.setPlainText("13. Test Ep 13\n14. Test Ep 14")
        assert cs_none.apply_paste_btn.isEnabled()
        cs_none.close()
        cs_both = CustomSearchDialog(AppConfig(tmdb_api_key="dummy", omdb_api_key="omdb_dummy"), "Tojima", 1, parent=window)
        assert [cs_both.provider_combo.itemText(i) for i in range(cs_both.provider_combo.count())] == ["TMDB", "OMDb", "Jikan", "TVMaze"]
        cs_both.close()

        # Regression guard: switching to cached idle drive when active drive starts ripping updates table
        d3_titles = [
            DiscTitle(title_id=0, duration_seconds=1440, duration_str="0:24:00", size_bytes=4_000_000_000, chapter_count=5),
            DiscTitle(title_id=1, duration_seconds=1440, duration_str="0:24:00", size_bytes=4_000_000_000, chapter_count=5),
        ]
        d4_titles = [
            DiscTitle(title_id=0, duration_seconds=1440, duration_str="0:24:00", size_bytes=4_000_000_000, chapter_count=5),
            DiscTitle(title_id=1, duration_seconds=1440, duration_str="0:24:00", size_bytes=4_000_000_000, chapter_count=5),
            DiscTitle(title_id=2, duration_seconds=1440, duration_str="0:24:00", size_bytes=4_000_000_000, chapter_count=5),
        ]
        window._on_disc_scanned("disc:0", "TOJIMA_DISC_3", d3_titles)
        assert window._active_drive_spec == "disc:0"
        assert window.titles_table.rowCount() == 2
        window._on_disc_scanned("disc:1", "TOJIMA_DISC_4", d4_titles)
        assert window._active_drive_spec == "disc:0"
        assert window.titles_table.rowCount() == 2
        assert "disc:1" in window.drive_states
        assert "[Scanned]" in window.drive_combo.itemText(1)
        assert window.scan_all_btn is not None
        window._on_busy_drives_changed({"disc:0"})
        assert window._active_drive_spec == "disc:1"
        assert len(window.disc_titles) == 3
        assert window.titles_table.rowCount() == 3

        # Regression guard: checked extras number sequentially from Extra 1 (no gaps for unchecked extras)
        extra_disc = [
            DiscTitle(title_id=0, duration_seconds=60, duration_str="0:01:00", size_bytes=20_000_000, chapter_count=1),
            DiscTitle(title_id=1, duration_seconds=60, duration_str="0:01:00", size_bytes=20_000_000, chapter_count=1),
            DiscTitle(title_id=2, duration_seconds=90, duration_str="0:01:30", size_bytes=500_000_000, chapter_count=1),
            DiscTitle(title_id=3, duration_seconds=90, duration_str="0:01:30", size_bytes=500_000_000, chapter_count=1),
        ]
        window._on_disc_scanned("disc:1", "TOJIMA_EXTRAS", extra_disc)
        window.title_checked_ids = {2, 3}
        window._populate_titles_table()
        assert window.title_extra_names[2] == "Extra 1", f"Got {window.title_extra_names}"
        assert window.title_extra_names[3] == "Extra 2", f"Got {window.title_extra_names}"
        window.title_extra_names[2] = "Clean Opening"
        window._populate_titles_table()
        assert window.title_extra_names[2] == "Clean Opening"
        assert window.title_extra_names[3] == "Extra 1"

        # Regression guard: Start Extra # auto-detects existing extras (incl. [Compressed]), supports manual override, resets on show change
        assert window.start_extra_spin is not None
        assert not window.start_extra_pair_a.isHidden()
        with tempfile.TemporaryDirectory() as extra_tmp:
            lib_root = Path(extra_tmp)
            feat_dir = lib_root / "Series X" / "Featurettes"
            feat_dir.mkdir(parents=True)
            (feat_dir / "Extra 1.mkv").write_bytes(b"")
            (feat_dir / "Extra 10.mkv").write_bytes(b"")
            (feat_dir / "Extra 11 [Compressed].mkv").write_bytes(b"")

            old_libs = list(window.config.libraries)
            old_lib_mode = window.library_mode_combo.currentText()
            try:
                window.config.libraries = [
                    {"name": "Anime TV", "kind": "TV", "root_dir": str(lib_root)},
                    {"name": "Movies", "kind": "Movie", "root_dir": str(lib_root)},
                ]
                window._refresh_library_combos()
                window.library_mode_combo.setCurrentText("Anime TV")
                assert not window.start_extra_pair_a.isHidden()
                window._on_disc_scanned("disc:1", "SERIES_X_DISC_2", extra_disc)
                window.title_checked_ids = {1, 2, 3}
                window.title_extra_names[1] = "Clean Opening"
                window.series_edit.setText("Series X")
                window._auto_suggest_start_extras(force_refresh=True)
                assert window.start_extra_spin.value() == 12, f"Got {window.start_extra_spin.value()}"
                assert not window._start_extra_manual
                assert window.title_extra_names[1] == "Clean Opening"
                assert window.title_extra_names[2] == "Extra 12", f"Got {window.title_extra_names}"
                assert window.title_extra_names[3] == "Extra 13", f"Got {window.title_extra_names}"

                window.start_extra_spin.setValue(25)
                assert window._start_extra_manual
                assert window.title_extra_names[1] == "Clean Opening"
                assert window.title_extra_names[2] == "Extra 25", f"Got {window.title_extra_names}"
                assert window.title_extra_names[3] == "Extra 26", f"Got {window.title_extra_names}"

                window.series_edit.setText("Series Y")
                window._auto_suggest_start_extras(force_refresh=True)
                assert not window._start_extra_manual
                assert window.start_extra_spin.value() == 1, f"Got {window.start_extra_spin.value()}"
                assert window.title_extra_names[1] == "Clean Opening"
                assert window.title_extra_names[2] == "Extra 1", f"Got {window.title_extra_names}"
                assert window.title_extra_names[3] == "Extra 2", f"Got {window.title_extra_names}"

                window.library_mode_combo.setCurrentText("Movies")
                assert not window.start_extra_pair_a.isHidden()
            finally:
                window.config.libraries = old_libs
                window._refresh_library_combos()
                window.library_mode_combo.setCurrentText(old_lib_mode)
                window._start_extra_manual = False
                window._start_extra_manual_dir = ""

        # Regression guard: scan updates OpticalDrive.disc_name and eject clears it
        from makemkv_backend import OpticalDrive

        window.discovered_drives = [
            OpticalDrive(index=0, visible=2, flags=1, drive_name="BD-RE", disc_name="OLD_DISC", device_path="D:")
        ]
        window._on_disc_scanned("disc:0", "NEW_DISC", d3_titles)
        assert window.discovered_drives[0].disc_name == "NEW_DISC"

        # Regression guard: cancelling a rip keeps cached disc titles; ejecting clears them
        window.queue_manager._cancelled_drives.add("disc:0")
        window.queue_manager._ejected_drives.discard("disc:0")
        window._on_drive_cleared("disc:0")
        assert "disc:0" in window.drive_states
        assert len(window.drive_states["disc:0"].titles) == 2

        window.queue_manager._cancelled_drives.discard("disc:0")
        window.queue_manager._ejected_drives.add("disc:0")
        window._on_drive_cleared("disc:0")
        assert window.discovered_drives[0].disc_name == ""
        assert window.discovered_drives[0].visible == 0
        assert "disc:0" not in window.drive_states

        # Regression guard: selecting Feature Film / Movie auto-switches Library -> Movies & enables Direct Rip
        window.library_mode_combo.setCurrentText("Anime TV")
        assert not window.direct_rip_cb.isEnabled()
        window.profile_combo.setCurrentText("Feature Film / Movie")
        assert window._is_movie_library(window.library_mode_combo.currentText())
        assert window.direct_rip_cb.isEnabled()
        movie_disc = [
            DiscTitle(title_id=0, duration_seconds=5400, duration_str="1:30:00", size_bytes=18_000_000_000, chapter_count=12),
            DiscTitle(title_id=1, duration_seconds=1200, duration_str="0:20:00", size_bytes=3_000_000_000, chapter_count=1),
        ]
        window._on_disc_scanned(window._active_drive_spec, "HARRYHAUSEN", movie_disc)
        assert window._get_title_role(movie_disc[0]) == "Feature Film"
        assert window._get_title_role(movie_disc[1]) == "Extra"
        assert not window.pause_chapters_cb.isChecked()
        assert "Selected:" in window.selected_totals_label.text()

        # Regression guard: _clear_review_banner clears review track and chapter tables
        from mkvmerge_backend import ChapterInfo, MkvInspection, TrackInfo

        window.review_track_widget.set_tracks([TrackInfo(track_id=0, track_type="video", codec="AVC")])
        window.review_chapter_widget.set_chapters([ChapterInfo(chapter_number=1, start_ns=0, end_ns=1_000_000_000)])
        assert window.review_track_widget.table.rowCount() == 1
        assert window.review_chapter_widget.table.rowCount() == 1
        window._clear_review_banner()
        assert window.review_track_widget.table.rowCount() == 0
        assert window.review_chapter_widget.table.rowCount() == 0

        # Regression guard: switching away from Manual (Full Review) unchecks Manual Review
        window.profile_combo.setCurrentText("Manual (Full Review)")
        assert window.manual_review_cb.isChecked()
        window.profile_combo.setCurrentText("General TV — Dual Audio")
        assert not window.manual_review_cb.isChecked()

        # Regression guard: single-episode vs multi-episode Review Queue clarity
        single_insp = MkvInspection(
            file_path="ep1.mkv",
            duration_ns=1440 * 1_000_000_000,
            tracks=[TrackInfo(track_id=0, track_type="video", codec="AVC")],
            chapters=[ChapterInfo(chapter_number=1, start_ns=0, end_ns=1440 * 1_000_000_000)],
        )
        window._on_review_requested(single_insp, single_insp.tracks, [], ["Audio drift (AC-3)"], "Title 0", 1, item=None)
        assert "S01E01" in window.review_banner_label.text()
        assert "starting S01E01" not in window.review_banner_label.text()
        assert "No chapter splits scheduled" in window.review_tip_label.text()
        assert window.review_chapter_widget.isHidden()
        assert not window.review_chapters_toggle_btn.isHidden()
        window.review_chapters_toggle_btn.setChecked(True)
        assert not window.review_chapter_widget.isHidden()

        window._on_review_requested(single_insp, single_insp.tracks, [6, 11], ["Multi-Episode"], "Title 0", 1, item=None)
        assert "starting S01E01" in window.review_banner_label.text()
        assert not window.review_chapter_widget.isHidden()
        assert window.review_chapters_toggle_btn.isHidden()
        window._clear_review_banner()

        # Regression guard: _queue_mode_a_rip completes without UnboundLocalError / NameError
        if smoke_tmp is not None:
            smoke_root = Path(smoke_tmp.name)
            fake_makemkv = smoke_root / "makemkvcon64.exe"
            fake_mkvmerge = smoke_root / "mkvmerge.exe"
            fake_lib = smoke_root / "SmokeLibrary"
            fake_staging = smoke_root / "SmokeStaging"
            fake_makemkv.write_text("", encoding="utf-8")
            fake_mkvmerge.write_text("", encoding="utf-8")
            fake_lib.mkdir(parents=True, exist_ok=True)
            fake_staging.mkdir(parents=True, exist_ok=True)
            orig_mk = window.config.makemkv_path
            orig_mm = window.config.mkvmerge_path
            orig_staging = window.config.staging_dir
            orig_remind = window.config.remind_metadata_lookup
            orig_pcm = window.pcm_to_flac_cb.isChecked()
            orig_enqueue = window.queue_manager.enqueue_disc_batch
            captured_batches = []
            try:
                window.config.makemkv_path = str(fake_makemkv)
                window.config.mkvmerge_path = str(fake_mkvmerge)
                window.config.staging_dir = str(fake_staging)
                window.config.remind_metadata_lookup = False
                window.pcm_to_flac_cb.setChecked(False)
                window.profile_combo.setCurrentText("General TV — Dual Audio")
                window.library_mode_combo.setCurrentText("Anime TV")
                window.series_edit.setText("Smoke Test Show")
                tv_disc = [
                    DiscTitle(title_id=0, duration_seconds=1440, duration_str="0:24:00", size_bytes=1024, chapter_count=5),
                ]
                window._on_disc_scanned(window._active_drive_spec, "SMOKE_DISC", tv_disc)
                window.output_dir_edit.setText(str(fake_lib))
                window.title_checked_ids = {0}
                window.title_compress_ids.clear()
                window.queue_manager.enqueue_disc_batch = lambda b: captured_batches.append(b)
                window._queue_mode_a_rip()
                assert len(captured_batches) == 1, f"Expected 1 queued batch, got {len(captured_batches)}"

                # Regression guard: Inline one-off Manual Audio & Subtitles panel on Tab 1
                assert not window.manual_audio_sub_cb.isChecked()
                assert window.manual_rules_body.isHidden()
                assert window.manual_rules_reset_btn.isHidden()
                assert window.manual_rules_save_btn.isHidden()
                orig_custom_count = len(profile_mgr.custom_profiles)

                # Movie + Direct Rip guard: enabling one-off override disables and unchecks Direct Rip
                window.profile_combo.setCurrentText("Feature Film / Movie")
                window.library_mode_combo.setCurrentText("Movies")
                assert window.direct_rip_cb.isEnabled()
                window.direct_rip_cb.blockSignals(True)
                window.direct_rip_cb.setChecked(True)
                window.direct_rip_cb.blockSignals(False)
                window.manual_audio_sub_cb.setChecked(True)
                assert not window.manual_rules_body.isHidden()
                assert not window.manual_rules_reset_btn.isHidden()
                assert not window.manual_rules_save_btn.isHidden()
                assert "[One-Off Audio/Subs]" in window.profile_summary_label.text()
                assert not window.direct_rip_cb.isEnabled()
                assert not window.direct_rip_cb.isChecked()

                # Switching back to TV + scanning disc with FRE/GER audio & SWE/THA subs populates clickable checkboxes
                from makemkv_backend import MakeMKVStream
                from ui_mainwindow import LanguagePickerWidget

                probe_picker = LanguagePickerWidget(allow_none=False, default_code="eng")
                for ext_code in ("swe", "tha", "ara"):
                    assert probe_picker.combo.findData(ext_code) >= 0, f"Extended language {ext_code} missing from picker"
                probe_picker.deleteLater()

                window.profile_combo.setCurrentText("General TV — Dual Audio")
                assert not window.manual_audio_sub_cb.isChecked(), "Profile switch must reset one-off override"
                assert window.manual_rules_body.isHidden()
                window.library_mode_combo.setCurrentText("Anime TV")
                window._switch_to_drive("disc:0")
                intl_disc = [
                    DiscTitle(
                        title_id=0,
                        duration_seconds=1440,
                        duration_str="0:24:00",
                        size_bytes=1024,
                        chapter_count=5,
                        streams={
                            1: MakeMKVStream(1, stream_type="Audio", lang_code="fra", lang_name="French"),
                            2: MakeMKVStream(2, stream_type="Audio", lang_code="deu", lang_name="German"),
                            3: MakeMKVStream(3, stream_type="Subtitles", lang_code="swe", lang_name="Swedish"),
                            4: MakeMKVStream(4, stream_type="Subtitles", lang_code="tha", lang_name="Thai"),
                        },
                    ),
                ]
                window._on_disc_scanned("disc:0", "ONE_OFF_DISC_0", intl_disc)
                window.output_dir_edit.setText(str(fake_lib))
                window.series_edit.setText("One-Off Show")
                window.title_checked_ids = {0}
                window.manual_audio_sub_cb.setChecked(True)
                assert "fre" in window.manual_audio_picker._checkboxes
                assert "ger" in window.manual_audio_picker._checkboxes
                assert "swe" in window.manual_sub_picker._checkboxes
                assert "tha" in window.manual_sub_picker._checkboxes
                window.manual_audio_picker.set_state(False, ("fre", "ger"), "ger")
                window.manual_audio_qual_combo.setCurrentIndex(window.manual_audio_qual_combo.findData("lossy"))
                window.manual_sub_picker.set_state(False, ("swe", "tha"), "")
                window.manual_sub_picker.add_and_check_language("ara")
                assert "ara" in window.manual_sub_picker._checkboxes
                assert window.manual_sub_picker._checkboxes["ara"].isChecked()
                eff_prof = window._effective_mode_a_profile()
                assert eff_prof.audio_mode == "custom_langs"
                assert eff_prof.audio_keep_languages == ("fre", "ger")
                assert eff_prof.audio_default_lang == "ger"
                assert eff_prof.audio_quality == "lossy"
                assert eff_prof.subtitle_mode == "custom_langs"
                assert eff_prof.subtitle_keep_languages == ("swe", "tha", "ara")
                assert eff_prof.subtitle_default_lang == ""
                assert eff_prof.pause_on_drift is True
                assert "(No Default)" in window.profile_summary_label.text()
                assert len(profile_mgr.custom_profiles) == orig_custom_count

                # Multi-drive isolation: disc:0 keeps override, disc:1 stays clean, switching back restores disc:0
                window._on_disc_scanned("disc:1", "OTHER_DISC_1", tv_disc)
                window._switch_to_drive("disc:1")
                assert not window.manual_audio_sub_cb.isChecked()
                assert window.manual_rules_body.isHidden()
                window._switch_to_drive("disc:0")
                assert window.manual_audio_sub_cb.isChecked()
                assert not window.manual_rules_body.isHidden()
                assert window._effective_mode_a_profile().audio_keep_languages == ("fre", "ger")
                assert window._effective_mode_a_profile().subtitle_keep_languages == ("swe", "tha", "ara")
                assert window._effective_mode_a_profile().subtitle_default_lang == ""

                # Enqueue Mode A with override active -> DiscRipBatch receives overridden multi-language profile
                captured_one_off = []
                window.queue_manager.enqueue_disc_batch = lambda b: captured_one_off.append(b)
                window.series_edit.setText("One-Off Show")
                window.output_dir_edit.setText(str(fake_lib))
                window.title_checked_ids = {0}
                window._queue_mode_a_rip()
                assert len(captured_one_off) == 1, f"Expected 1 one-off batch, got {len(captured_one_off)}"
                assert captured_one_off[0].profile.audio_mode == "custom_langs"
                assert captured_one_off[0].profile.audio_keep_languages == ("fre", "ger")
                assert captured_one_off[0].profile.audio_default_lang == "ger"
                assert captured_one_off[0].profile.audio_quality == "lossy"
                assert captured_one_off[0].profile.subtitle_keep_languages == ("swe", "tha", "ara")
                assert captured_one_off[0].profile.subtitle_default_lang == ""
                assert captured_one_off[0].profile.pause_on_drift is True
                assert "(One-Off)" in captured_one_off[0].profile.name

                # Re-scanning the same disc resets/collapses the override
                window._on_disc_scanned("disc:0", "RESCANNED_DISC_0", tv_disc)
                assert not window.manual_audio_sub_cb.isChecked()
                assert window.manual_rules_body.isHidden()

                # Regression guard: _queue_mode_b_mkv & _start_batch_compression enqueue cleanly without TypeError
                fake_mkv = smoke_root / "sample_mode_b.mkv"
                fake_mkv.write_bytes(b"mkv")
                fake_hb = smoke_root / "HandBrakeCLI.exe"
                fake_hb.write_text("", encoding="utf-8")
                orig_hb = window.config.handbrake_path
                orig_enq_b = window.queue_manager.enqueue_mode_b
                orig_enq_enc = window.queue_manager.enqueue_encode_job
                captured_b = []
                captured_enc = []
                try:
                    window.config.handbrake_path = str(fake_hb)
                    window._refresh_tool_warnings()
                    b_insp = MkvInspection(
                        file_path=str(fake_mkv),
                        duration_ns=2880 * 1_000_000_000,
                        tracks=[
                            TrackInfo(track_id=0, track_type="video", codec="AVC", keep=True),
                            TrackInfo(track_id=1, track_type="audio", codec="FLAC", language="jpn", keep=True, default_track=True),
                        ],
                        chapters=[
                            ChapterInfo(chapter_number=1, start_ns=0, end_ns=1440 * 1_000_000_000),
                            ChapterInfo(chapter_number=2, start_ns=1440 * 1_000_000_000, end_ns=2880 * 1_000_000_000),
                        ],
                    )
                    window._on_mode_b_inspected(b_insp)
                    window.mode_b_library_combo.setCurrentText("Anime TV")
                    window.mode_b_series_edit.setText("Smoke Mode B Show")
                    window.mode_b_override_edit.setText(str(fake_lib))
                    window.mode_b_compress_cb.setChecked(True)
                    window.queue_manager.enqueue_mode_b = lambda it: captured_b.append(it)
                    window._queue_mode_b_mkv()
                    assert len(captured_b) == 1, f"Expected 1 Mode B item, got {len(captured_b)}"
                    assert captured_b[0].compress is True

                    # Regression guard: Tab 4 Join Multi-Part Movie mode
                    fake_p1 = smoke_root / "Doctor_Zhivago_Disc1.mkv"
                    fake_p2 = smoke_root / "Doctor_Zhivago_Disc2.mkv"
                    fake_p1.write_bytes(b"mkv1")
                    fake_p2.write_bytes(b"mkv2")
                    j_insp1 = MkvInspection(
                        file_path=str(fake_p1),
                        duration_ns=6000 * 1_000_000_000,
                        tracks=[
                            TrackInfo(0, "video", "HEVC", codec_id="V_MPEGH/ISO/HEVC", pixel_dimensions="3840x2160", keep=True),
                            TrackInfo(1, "audio", "DTS-HD MA", language="eng", codec_id="A_DTS", audio_channels=6, keep=True, default_track=True),
                            TrackInfo(2, "subtitles", "PGS", language="eng", codec_id="S_HDMV/PGS", keep=True),
                        ],
                        chapters=[
                            ChapterInfo(1, 0, 5998 * 1_000_000_000, "Overture"),
                            ChapterInfo(2, 5998 * 1_000_000_000, 6000 * 1_000_000_000, "Chapter 02"),
                        ],
                    )
                    j_insp2 = MkvInspection(
                        file_path=str(fake_p2),
                        duration_ns=5800 * 1_000_000_000,
                        tracks=[
                            TrackInfo(0, "video", "HEVC", codec_id="V_MPEGH/ISO/HEVC", pixel_dimensions="3840x2160", keep=True),
                            TrackInfo(1, "subtitles", "PGS", language="eng", codec_id="S_HDMV/PGS", keep=True),
                            TrackInfo(2, "audio", "DTS-HD MA", language="eng", codec_id="A_DTS", audio_channels=6, keep=True),
                        ],
                        chapters=[
                            ChapterInfo(1, 0, 5800 * 1_000_000_000, "Entr'acte"),
                        ],
                    )
                    window.mode_b_join_radio.setChecked(True)
                    window.load_join_inspections([j_insp1, j_insp2])
                    assert window.mode_b_join_align_widget.table.rowCount() >= 2
                    window.mode_b_series_edit.setText("Doctor Zhivago")
                    window.mode_b_year_edit.setText("1965")
                    window._queue_mode_b_mkv()
                    assert len(captured_b) == 2, f"Expected 2 Mode B items (single + join), got {len(captured_b)}"
                    join_item = captured_b[1]
                    assert len(join_item.join_source_mkvs) == 2
                    assert join_item.staging_dir_to_clean is None
                    assert join_item.temp_work_root is not None
                    assert join_item.join_track_pairs[1].part_track_ids[1] == 2

                    # Audit regression guards for Join Mode
                    # 1. Per-row status flags codec mismatch as ERR:
                    j_insp2.tracks.append(
                        TrackInfo(3, "audio", "AC3", language="eng", codec_id="A_AC3", audio_channels=6, keep=True)
                    )
                    window.load_join_inspections([j_insp1, j_insp2])
                    audio_combo = window.mode_b_join_align_widget.table.cellWidget(1, 1)
                    ac3_idx = audio_combo.findData(3)
                    assert ac3_idx >= 0
                    audio_combo.setCurrentIndex(ac3_idx)
                    assert "ERR:" in window.mode_b_join_align_widget.table.item(1, 2).text()
                    assert "Codec mismatch" in window.mode_b_join_align_widget.table.item(1, 2).text()

                    # 2. Single <-> Join toggle preserves manual Join alignment selection
                    audio_combo = window.mode_b_join_align_widget.table.cellWidget(1, 1)
                    audio_combo.setCurrentIndex(0)  # (None — Part 1 only)
                    assert window.mode_b_join_align_widget.current_pairs()[1].part_track_ids[1] is None
                    window.mode_b_single_radio.setChecked(True)
                    window.mode_b_join_radio.setChecked(True)
                    assert window.mode_b_join_align_widget.current_pairs()[1].part_track_ids[1] is None

                    # 3. Async Single MKV inspection completing while in Join Mode doesn't clobber Join UI
                    saved_summary = window.mode_b_summary_label.text()
                    saved_rows = window.mode_b_track_widget.table.rowCount()
                    window._on_mode_b_inspected(
                        MkvInspection(
                            file_path=str(fake_mkv),
                            duration_ns=120 * 1_000_000_000,
                            tracks=[TrackInfo(0, "audio", "FLAC", language="jpn", keep=True)],
                        )
                    )
                    assert window.mode_b_summary_label.text() == saved_summary
                    assert window.mode_b_track_widget.table.rowCount() == saved_rows

                    # 4. Selecting a TV profile in Join Mode keeps library on Movie
                    assert window._is_movie_library(window.mode_b_library_combo.currentText())
                    for idx in range(window.mode_b_profile_combo.count()):
                        p_name = window.mode_b_profile_combo.itemText(idx)
                        if "Discotek" in p_name or "Anime" in p_name:
                            window.mode_b_profile_combo.setCurrentText(p_name)
                            break
                    assert window._is_movie_library(window.mode_b_library_combo.currentText())

                    # 5. Global Keep Signs & Songs toggle in Join Mode re-triages cleanly
                    window.keep_signs_cb.setChecked(not window.keep_signs_cb.isChecked())
                    window.keep_signs_cb.setChecked(not window.keep_signs_cb.isChecked())

                    window.mode_b_single_radio.setChecked(True)

                    window._add_compress_files([str(fake_mkv)])
                    window.queue_manager.enqueue_encode_job = lambda j: captured_enc.append(j)
                    window._start_batch_compression()
                    assert len(captured_enc) == 1, f"Expected 1 EncodeJob, got {len(captured_enc)}"
                finally:
                    window.queue_manager.enqueue_mode_b = orig_enq_b
                    window.queue_manager.enqueue_encode_job = orig_enq_enc
                    window.config.handbrake_path = orig_hb
                    window._refresh_tool_warnings()
                    window.mode_b_override_edit.clear()
            finally:
                window.queue_manager.enqueue_disc_batch = orig_enqueue
                window.config.makemkv_path = orig_mk
                window.config.mkvmerge_path = orig_mm
                window.config.staging_dir = orig_staging
                window.config.remind_metadata_lookup = orig_remind
                window.pcm_to_flac_cb.setChecked(orig_pcm)
                window.output_dir_edit.clear()

        # Exercise all theme modes and Sakura / Custom accents without QSS warnings
        for mode in ("Dark", "Light", "High Contrast Dark", "High Contrast Light"):
            apply_theme(app, mode, "Sakura")
        apply_theme(app, "Dark", "Custom", "#d946ef")
        apply_theme(app, cfg.theme_mode, cfg.theme_accent, cfg.theme_custom_accent)

        def _finish_smoke() -> None:
            window.close()
            for h in list(window._file_logger.handlers):
                h.flush()
                h.close()
                window._file_logger.removeHandler(h)
            app.quit()

        QTimer.singleShot(150, _finish_smoke)

    code = app.exec()
    if smoke_tmp is not None:
        smoke_tmp.cleanup()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
