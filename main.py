"""Entrypoint for RipDeck."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog

from config_manager import AppConfig, ConfigManager, ProfileManager
from makemkv_backend import DiscTitle
from pipeline_worker import MetadataLookupWorker
from theme_manager import ACCENT_PRESETS, THEME_MODES, apply_theme
from ui_mainwindow import BackupRestoreDialog, CustomSearchDialog, FirstRunDialog, MainWindow, SettingsDialog


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    smoke_test = "--smoke-test" in args

    app = QApplication(sys.argv)
    app.setApplicationName("RipDeck")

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
    window.show()

    if smoke_test:
        assert window.profile_combo.count() >= 1
        assert window.start_ep_spin.minimum() == 0
        assert window.mode_b_start_ep_spin.minimum() == 0
        assert window.library_mode_combo.count() >= 3
        assert window.mode_tabs.count() == 4
        assert window.mode_tabs.tabText(0) == "1. Rip Optical Disc"
        assert window.mode_tabs.tabText(3) == "4. Compress Video"
        assert window.titles_table.columnCount() == 11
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
        window.compress_preset_combo.setCurrentIndex(0)
        assert window.compress_custom_row.isHidden()
        assert not window.compress_enc_row.isHidden()

        # Exercise SettingsDialog HandBrakeCLI field without mutating disk files
        sdlg = SettingsDialog(cfg, profile_mgr, parent=window)
        assert sdlg.handbrake_edit is not None
        sdlg.close()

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

        # Regression guard: scan updates OpticalDrive.disc_name and eject clears it
        from makemkv_backend import OpticalDrive

        window.discovered_drives = [
            OpticalDrive(index=0, visible=2, flags=1, drive_name="BD-RE", disc_name="OLD_DISC", device_path="D:")
        ]
        window._on_disc_scanned("disc:0", "NEW_DISC", d3_titles)
        assert window.discovered_drives[0].disc_name == "NEW_DISC"
        window.queue_manager._ejected_drives.add("disc:0")
        window._on_drive_cleared("disc:0")
        assert window.discovered_drives[0].disc_name == ""
        assert window.discovered_drives[0].visible == 0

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
