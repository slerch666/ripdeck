"""Entrypoint for AnimeMKV Studio."""

from __future__ import annotations

import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog

from config_manager import ConfigManager, ProfileManager
from theme_manager import ACCENT_PRESETS, THEME_MODES, apply_theme
from ui_mainwindow import BackupRestoreDialog, FirstRunDialog, MainWindow


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    smoke_test = "--smoke-test" in args

    app = QApplication(sys.argv)
    app.setApplicationName("AnimeMKV Studio")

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
        assert window.library_mode_combo.count() == 2
        assert window.mode_tabs.count() == 3
        assert window.mode_tabs.tabText(0) == "1. Rip Optical Disc"
        assert window.titles_table.columnCount() == 11
        assert window.review_track_widget.table.columnCount() == 10
        assert window.review_chapter_widget.table.columnCount() == 7
        assert window.mode_b_track_widget.table.columnCount() == 10
        assert window.mode_b_chapter_widget.table.columnCount() == 7
        assert window.review_chapter_widget.pattern_start_spin.value() == 6
        assert window.mode_b_chapter_widget.pattern_step_spin.value() == 5
        assert window.active_drives_grid is not None
        assert window.process_progress_bar is not None
        assert window.rip_options_frame is not None
        assert window.empty_hint_frame is not None
        assert window.apply_review_to_disc_cb is not None
        assert bool(window.profile_summary_label.text())

        # Exercise 3-step Guided Setup Wizard & Backup/Restore dialog without mutating disk files
        wiz = FirstRunDialog(cfg, profile_mgr, is_rerun=True, parent=window)
        assert wiz.pages.count() == 3
        assert wiz.pages.currentIndex() == 0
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

        # Exercise all theme modes and Sakura / Custom accents without QSS warnings
        for mode in ("Dark", "Light", "High Contrast Dark", "High Contrast Light"):
            apply_theme(app, mode, "Sakura")
        apply_theme(app, "Dark", "Custom", "#d946ef")
        apply_theme(app, cfg.theme_mode, cfg.theme_accent, cfg.theme_custom_accent)

        def _finish_smoke() -> None:
            window.close()
            app.quit()

        QTimer.singleShot(150, _finish_smoke)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
