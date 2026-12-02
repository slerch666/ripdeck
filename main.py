"""Entrypoint for AnimeMKV Studio."""

from __future__ import annotations

import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from ui_mainwindow import MainWindow, apply_dark_theme


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    smoke_test = "--smoke-test" in args

    app = QApplication(sys.argv)
    app.setApplicationName("AnimeMKV Studio")
    apply_dark_theme(app)

    window = MainWindow()
    window.show()

    if smoke_test:
        # Verify core widgets exist and process initial Qt event loop cleanly
        assert window.profile_combo.count() == 5
        assert window.library_mode_combo.count() == 2
        assert window.mode_tabs.count() == 2
        assert window.titles_table.columnCount() == 11
        assert window.tracks_table.columnCount() == 10
        assert window.chapters_table.columnCount() == 7

        def _finish_smoke() -> None:
            window.close()
            app.quit()

        QTimer.singleShot(150, _finish_smoke)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
