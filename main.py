"""Entrypoint for AnimeMKV Studio."""

from __future__ import annotations

import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog

from config_manager import ConfigManager, ProfileManager
from ui_mainwindow import FirstRunDialog, MainWindow, apply_dark_theme


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    smoke_test = "--smoke-test" in args

    app = QApplication(sys.argv)
    app.setApplicationName("AnimeMKV Studio")
    apply_dark_theme(app)

    profile_mgr = ProfileManager()
    config_mgr = ConfigManager(profile_manager=profile_mgr)

    if not smoke_test and not config_mgr.config_path.is_file():
        cfg = config_mgr.load()
        wizard = FirstRunDialog(cfg, profile_mgr)
        if wizard.exec() == QDialog.DialogCode.Accepted:
            cfg = wizard.apply_choices()
        else:
            cfg.first_run_completed = True
        config_mgr.save(cfg)

    window = MainWindow(config_manager=config_mgr, profile_manager=profile_mgr)
    window.show()

    if smoke_test:
        assert window.profile_combo.count() >= 6
        assert window.library_mode_combo.count() == 2
        assert window.mode_tabs.count() == 3
        assert window.titles_table.columnCount() == 11
        assert window.review_track_widget.table.columnCount() == 10
        assert window.review_chapter_widget.table.columnCount() == 7
        assert window.mode_b_track_widget.table.columnCount() == 10
        assert window.mode_b_chapter_widget.table.columnCount() == 7
        assert window.review_chapter_widget.pattern_start_spin.value() == 6
        assert window.mode_b_chapter_widget.pattern_step_spin.value() == 5
        assert window.rip_progress_bar is not None
        assert window.process_progress_bar is not None
        assert window.apply_review_to_disc_cb is not None
        assert bool(window.profile_summary_label.text())

        def _finish_smoke() -> None:
            window.close()
            app.quit()

        QTimer.singleShot(150, _finish_smoke)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
