"""PySide6 dark-mode GUI for AnimeMKV Studio v2 (Multi-Drive Parallel Rip + Queue + Metadata + Plex/Jellyfin)."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Optional
import urllib.parse
import webbrowser

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QFont, QPalette, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from config_manager import (
    AppConfig,
    ConfigManager,
    LIBRARY_MODES,
    MEDIA_SERVER_FORMATS,
    METADATA_PROVIDERS,
    PLEX_EXTRA_TYPES,
    PROFILES,
    detect_ffmpeg_path,
    detect_makemkv_path,
    detect_mkvmerge_path,
    get_profile,
)
from makemkv_backend import (
    DiscTitle,
    EPISODE_MAX_SECONDS,
    EPISODE_MIN_SECONDS,
    MEGA_TITLE_MIN_SECONDS,
    OpticalDrive,
    select_recommended_titles,
)
from metadata_backend import (
    MovieSearchResult,
    ShowSearchResult,
    detect_next_episode_number,
    extract_imdb_id,
    parse_disc_label,
)
from mkvmerge_backend import (
    ChapterInfo,
    MkvInspection,
    TrackInfo,
    compute_chapter_rows,
    format_episode_filename,
    format_extra_relative_path,
    format_movie_folder_and_filename,
    format_ns,
    resolve_movie_output_dir,
    resolve_tv_output_dirs,
    suggest_episode_splits,
    triage_tracks,
)
from pipeline_worker import (
    DiscInfoWorker,
    DiscRipBatch,
    DriveScanWorker,
    MetadataLookupWorker,
    MkvInspectWorker,
    ModeAJob,
    PostProcessItem,
    QueueManager,
    TitleOutcome,
)


DARK_STYLESHEET = """
QWidget {
    background-color: #14171d;
    color: #e6e9ef;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog {
    background-color: #14171d;
}
QGroupBox {
    background-color: #1b1f27;
    border: 1px solid #2b3240;
    border-radius: 6px;
    margin-top: 10px;
    padding: 10px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    color: #9bb4e8;
}
QTabWidget::pane {
    border: 1px solid #2b3240;
    background-color: #1b1f27;
    border-radius: 6px;
}
QTabBar::tab {
    background-color: #171a21;
    color: #9ba3b4;
    border: 1px solid #2b3240;
    border-bottom: none;
    padding: 7px 16px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #1b1f27;
    color: #ffffff;
    border-bottom: 2px solid #3b82f6;
}
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
    background-color: #11141a;
    border: 1px solid #303746;
    border-radius: 4px;
    padding: 5px 8px;
    color: #e6e9ef;
    selection-background-color: #2563eb;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #3b82f6;
}
QComboBox QAbstractItemView {
    background-color: #1b1f27;
    border: 1px solid #303746;
    selection-background-color: #2563eb;
}
QPushButton, QToolButton {
    background-color: #252b37;
    border: 1px solid #363f52;
    border-radius: 5px;
    padding: 6px 12px;
    color: #e6e9ef;
    font-weight: 600;
}
QPushButton:hover, QToolButton:hover {
    background-color: #2e3646;
    border-color: #4b5873;
}
QPushButton:pressed, QToolButton:pressed {
    background-color: #1f2430;
}
QPushButton:disabled {
    background-color: #1a1d24;
    color: #5f6778;
    border-color: #262b36;
}
QPushButton#primaryBtn {
    background-color: #2563eb;
    border-color: #3b82f6;
    color: #ffffff;
}
QPushButton#primaryBtn:hover {
    background-color: #1d4ed8;
}
QPushButton#primaryBtn:disabled {
    background-color: #1b2845;
    border-color: #263a63;
    color: #6b7aa1;
}
QPushButton#dangerBtn {
    background-color: #7f1d1d;
    border-color: #dc2626;
    color: #ffffff;
}
QPushButton#dangerBtn:hover {
    background-color: #991b1b;
}
QPushButton#approveBtn {
    background-color: #15803d;
    border-color: #22c55e;
    color: #ffffff;
}
QPushButton#approveBtn:hover {
    background-color: #166534;
}
QTableWidget {
    background-color: #11141a;
    alternate-background-color: #161a22;
    border: 1px solid #2b3240;
    gridline-color: #232936;
    selection-background-color: #233c6e;
    selection-color: #ffffff;
}
QHeaderView::section {
    background-color: #1f2430;
    color: #b7c2d6;
    padding: 5px 8px;
    border: none;
    border-right: 1px solid #2b3240;
    border-bottom: 1px solid #2b3240;
    font-weight: 600;
}
QProgressBar {
    background-color: #11141a;
    border: 1px solid #2b3240;
    border-radius: 5px;
    text-align: center;
    height: 20px;
    color: #ffffff;
    font-weight: 600;
}
QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 4px;
}
QFrame#reviewBanner {
    background-color: #36260b;
    border: 1px solid #d97706;
    border-radius: 6px;
}
QFrame#dropZone {
    background-color: #12161d;
    border: 2px dashed #3b465c;
    border-radius: 8px;
}
QFrame#dropZone:hover {
    border-color: #3b82f6;
}
"""


def _safe_is_file(path_str: str) -> bool:
    if not path_str or not path_str.strip():
        return False
    try:
        return Path(path_str.strip()).is_file()
    except OSError:
        return False


def apply_dark_theme(app: QApplication) -> None:
    """Apply dark palette and global stylesheet to the QApplication."""
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#14171d"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#e6e9ef"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#11141a"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#161a22"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#e6e9ef"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#252b37"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#e6e9ef"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#2563eb"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    app.setPalette(palette)
    app.setStyleSheet(DARK_STYLESHEET)


class DropZoneWidget(QFrame):
    """Drag-and-drop target for selecting an existing .mkv file in Mode B."""

    file_dropped = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("dropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(80)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(12)

        self.info_label = QLabel("Drag and drop an existing .mkv file here, or click Browse...")
        self.info_label.setWordWrap(True)
        self.info_label.setStyleSheet("background: transparent; color: #b7c2d6;")

        self.browse_btn = QPushButton("Browse MKV...")
        self.browse_btn.clicked.connect(self._browse_file)

        layout.addWidget(self.info_label, 1)
        layout.addWidget(self.browse_btn)

    def set_selected_file(self, file_path: str) -> None:
        if file_path:
            self.info_label.setText(f"Loaded MKV:\n{file_path}")
            self.info_label.setStyleSheet("background: transparent; color: #e6e9ef; font-weight: 600;")
        else:
            self.info_label.setText("Drag and drop an existing .mkv file here, or click Browse...")
            self.info_label.setStyleSheet("background: transparent; color: #b7c2d6;")

    def _browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Existing MKV File",
            "",
            "Matroska Video (*.mkv);;All Files (*.*)",
        )
        if path:
            self.file_dropped.emit(path)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile().lower().endswith(".mkv"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local.lower().endswith(".mkv") and Path(local).is_file():
                self.file_dropped.emit(local)
                event.acceptProposedAction()
                return
        event.ignore()


class SettingsDialog(QDialog):
    """Dialog for configuring tool paths, library roots, media server format, and metadata API keys."""

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("AnimeMKV Studio — Settings")
        self.setMinimumWidth(720)
        self._config = config

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(9)

        self.makemkv_edit = QLineEdit(config.makemkv_path)
        self.makemkv_status = QLabel()
        form.addRow("makemkvcon64.exe:", self._path_row(self.makemkv_edit, self.makemkv_status, self._browse_makemkv))

        self.mkvmerge_edit = QLineEdit(config.mkvmerge_path)
        self.mkvmerge_status = QLabel()
        form.addRow("mkvmerge.exe:", self._path_row(self.mkvmerge_edit, self.mkvmerge_status, self._browse_mkvmerge))

        self.ffmpeg_edit = QLineEdit(config.ffmpeg_path)
        self.ffmpeg_edit.setPlaceholderText("Optional ffmpeg.exe (needed only when 'Convert PCM -> FLAC' is enabled)")
        self.ffmpeg_status = QLabel()
        form.addRow("ffmpeg.exe:", self._path_row(self.ffmpeg_edit, self.ffmpeg_status, self._browse_ffmpeg))

        self.mmcp_edit = QLineEdit(config.makemkv_profile_path)
        self.mmcp_edit.setPlaceholderText("Optional custom .mmcp.xml profile")
        self.mmcp_status = QLabel()
        form.addRow("Custom .mmcp.xml:", self._path_row(self.mmcp_edit, self.mmcp_status, self._browse_mmcp))

        self.staging_edit = QLineEdit(config.staging_dir)
        self.staging_status = QLabel()
        form.addRow("Local Staging Folder:", self._path_row(self.staging_edit, self.staging_status, self._browse_staging))

        self.tv_root_edit = QLineEdit(config.anime_tv_root)
        self.tv_root_status = QLabel()
        form.addRow("Default Anime TV Root:", self._path_row(self.tv_root_edit, self.tv_root_status, self._browse_tv_root))

        self.movie_root_edit = QLineEdit(config.movie_root)
        self.movie_root_status = QLabel()
        form.addRow("Default Movie Root:", self._path_row(self.movie_root_edit, self.movie_root_status, self._browse_movie_root))

        self.server_combo = QComboBox()
        self.server_combo.addItems(list(MEDIA_SERVER_FORMATS))
        self.server_combo.setCurrentText(config.media_server_format)
        form.addRow("Media Server Naming:", self.server_combo)

        self.meta_combo = QComboBox()
        self.meta_combo.addItems(list(METADATA_PROVIDERS))
        self.meta_combo.setCurrentText(config.metadata_provider)
        form.addRow("TV Metadata Provider:", self.meta_combo)

        self.tmdb_key_edit = QLineEdit(config.tmdb_api_key)
        self.tmdb_key_edit.setPlaceholderText("Free TMDB v3 API Key or v4 Read Access Token (themoviedb.org)")
        self.tmdb_key_edit.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        form.addRow("TMDB API Key (Free):", self.tmdb_key_edit)

        self.tvdb_key_edit = QLineEdit(config.tvdb_api_key)
        self.tvdb_key_edit.setPlaceholderText("Optional TheTVDB v4 API Key")
        self.tvdb_key_edit.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        form.addRow("TVDB v4 API Key:", self.tvdb_key_edit)

        self.tvdb_pin_edit = QLineEdit(config.tvdb_pin)
        self.tvdb_pin_edit.setPlaceholderText("Optional TheTVDB Subscriber PIN")
        self.tvdb_pin_edit.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        form.addRow("TVDB Subscriber PIN:", self.tvdb_pin_edit)

        layout.addLayout(form)

        bottom_row = QHBoxLayout()
        auto_btn = QPushButton("Auto-Detect Tools")
        auto_btn.clicked.connect(self._auto_detect)
        bottom_row.addWidget(auto_btn)
        bottom_row.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bottom_row.addWidget(buttons)
        layout.addLayout(bottom_row)

        for edit in (
            self.makemkv_edit,
            self.mkvmerge_edit,
            self.ffmpeg_edit,
            self.mmcp_edit,
            self.staging_edit,
            self.tv_root_edit,
            self.movie_root_edit,
        ):
            edit.textChanged.connect(self._refresh_badges)
        self._refresh_badges()

    def _path_row(self, edit: QLineEdit, badge: QLabel, browse_cb) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        btn = QPushButton("Browse...")
        btn.clicked.connect(browse_cb)
        badge.setMinimumWidth(78)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(edit, 1)
        h.addWidget(btn)
        h.addWidget(badge)
        return w

    def _set_badge(self, label: QLabel, ok: bool, text: str) -> None:
        color = "#22c55e" if ok else "#ef4444"
        label.setText(text)
        label.setStyleSheet(f"color: {color}; font-weight: 700;")

    def _refresh_badges(self) -> None:
        mk_ok = _safe_is_file(self.makemkv_edit.text())
        self._set_badge(self.makemkv_status, mk_ok, "Found" if mk_ok else "Missing")
        mm_ok = _safe_is_file(self.mkvmerge_edit.text())
        self._set_badge(self.mkvmerge_status, mm_ok, "Found" if mm_ok else "Missing")
        for edit, badge in ((self.ffmpeg_edit, self.ffmpeg_status), (self.mmcp_edit, self.mmcp_status)):
            val = edit.text().strip()
            if not val:
                badge.setText("Optional")
                badge.setStyleSheet("color: #9ba3b4;")
            else:
                ok = _safe_is_file(val)
                self._set_badge(badge, ok, "Found" if ok else "Missing")

        self._set_badge(self.staging_status, bool(self.staging_edit.text().strip()), "Ready" if self.staging_edit.text().strip() else "Required")
        self._set_badge(self.tv_root_status, bool(self.tv_root_edit.text().strip()), "Set" if self.tv_root_edit.text().strip() else "Unset")
        self._set_badge(self.movie_root_status, bool(self.movie_root_edit.text().strip()), "Set" if self.movie_root_edit.text().strip() else "Unset")

    def _auto_detect(self) -> None:
        if mk := detect_makemkv_path():
            self.makemkv_edit.setText(mk)
        if mm := detect_mkvmerge_path():
            self.mkvmerge_edit.setText(mm)
        if ff := detect_ffmpeg_path():
            self.ffmpeg_edit.setText(ff)
        self._refresh_badges()

    def _browse_makemkv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Locate makemkvcon64.exe", "", "Executables (*.exe);;All Files (*.*)")
        if path:
            self.makemkv_edit.setText(path)

    def _browse_mkvmerge(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Locate mkvmerge.exe", "", "Executables (*.exe);;All Files (*.*)")
        if path:
            self.mkvmerge_edit.setText(path)

    def _browse_ffmpeg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Locate ffmpeg.exe", "", "Executables (*.exe);;All Files (*.*)")
        if path:
            self.ffmpeg_edit.setText(path)

    def _browse_mmcp(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select Custom MakeMKV Profile", "", "MakeMKV Profile (*.mmcp.xml);;XML (*.xml);;All Files (*.*)")
        if path:
            self.mmcp_edit.setText(path)

    def _browse_staging(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Local Staging Folder", self.staging_edit.text())
        if path:
            self.staging_edit.setText(path)

    def _browse_tv_root(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Default Anime TV Root", self.tv_root_edit.text())
        if path:
            self.tv_root_edit.setText(path)

    def _browse_movie_root(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Default Movie Root", self.movie_root_edit.text())
        if path:
            self.movie_root_edit.setText(path)

    def apply_to_config(self, cfg: AppConfig) -> AppConfig:
        cfg.makemkv_path = self.makemkv_edit.text().strip()
        cfg.mkvmerge_path = self.mkvmerge_edit.text().strip()
        cfg.ffmpeg_path = self.ffmpeg_edit.text().strip()
        cfg.makemkv_profile_path = self.mmcp_edit.text().strip()
        cfg.staging_dir = self.staging_edit.text().strip() or cfg.staging_dir
        cfg.anime_tv_root = self.tv_root_edit.text().strip() or r"Z:\\"
        cfg.movie_root = self.movie_root_edit.text().strip() or r"Y:\\"
        cfg.media_server_format = self.server_combo.currentText()
        cfg.metadata_provider = self.meta_combo.currentText()
        cfg.tmdb_api_key = self.tmdb_key_edit.text().strip()
        cfg.tvdb_api_key = self.tvdb_key_edit.text().strip()
        cfg.tvdb_pin = self.tvdb_pin_edit.text().strip()
        return cfg


class TriageReportDialog(QDialog):
    """Report listing succeeded, skipped, and failed titles with Mode B triage shortcut."""

    load_in_mode_b_requested = Signal(str)

    def __init__(self, outcomes: list[TitleOutcome], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pipeline Session Report — Triage Summary")
        self.setMinimumSize(840, 400)
        self.outcomes = outcomes

        layout = QVBoxLayout(self)
        succeeded = sum(1 for o in outcomes if o.status == "succeeded")
        failed = sum(1 for o in outcomes if o.status == "failed")
        skipped = sum(1 for o in outcomes if o.status == "skipped")

        summary = QLabel(
            f"Session Summary: {succeeded} succeeded, {failed} failed, {skipped} skipped. "
            "Preserved staging MKVs can be loaded directly into Mode B for manual triage."
        )
        summary.setWordWrap(True)
        layout.addWidget(summary)

        self.table = QTableWidget(len(outcomes), 5)
        self.table.setHorizontalHeaderLabels(["Title", "Output Target", "Status", "Details / Output", "Staging MKV"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)

        for row, o in enumerate(outcomes):
            self.table.setItem(row, 0, QTableWidgetItem(o.title_label))
            self.table.setItem(row, 1, QTableWidgetItem(o.intended_episodes))
            status_item = QTableWidgetItem(o.status.upper())
            if o.status == "succeeded":
                status_item.setForeground(QColor("#22c55e"))
            elif o.status == "failed":
                status_item.setForeground(QColor("#ef4444"))
            else:
                status_item.setForeground(QColor("#f59e0b"))
            self.table.setItem(row, 2, status_item)

            detail = ", ".join(Path(p).name for p in o.output_files) if o.output_files else o.error_message
            self.table.setItem(row, 3, QTableWidgetItem(detail))
            self.table.setItem(row, 4, QTableWidgetItem(o.staging_mkv_path))

        self.table.resizeColumnsToContents()
        layout.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        self.load_btn = QPushButton("Load Selected Staging MKV into Mode B")
        self.load_btn.clicked.connect(self._on_load_selected)
        btn_row.addWidget(self.load_btn)
        btn_row.addStretch(1)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _on_load_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self.outcomes):
            return
        path = self.outcomes[row].staging_mkv_path
        if not path or not Path(path).is_file():
            QMessageBox.information(self, "No Staging MKV", "The selected row has no preserved staging .mkv file.")
            return
        self.load_in_mode_b_requested.emit(path)
        self.accept()


class MainWindow(QMainWindow):
    """Main desktop window for AnimeMKV Studio v2."""

    def __init__(self, config_manager: Optional[ConfigManager] = None) -> None:
        super().__init__()
        self.config_manager = config_manager or ConfigManager()
        self.config: AppConfig = self.config_manager.load()

        self.discovered_drives: list[OpticalDrive] = []
        self.disc_titles: list[DiscTitle] = []
        self.title_checked_ids: set[int] = set()
        self.title_roles: dict[int, str] = {}
        self.title_extra_types: dict[int, str] = {}
        self.title_extra_names: dict[int, str] = {}

        self.episode_titles: dict[int, str] = {}
        self.queued_max_episodes: dict[tuple[str, int], int] = {}
        self.session_outcomes: list[TitleOutcome] = []
        self._active_drive_statuses: dict[str, str] = {}

        self.current_inspection: Optional[MkvInspection] = None
        self.current_tracks: list[TrackInfo] = []
        self.current_chapters: list[ChapterInfo] = []

        self._updating_tables = False
        self._review_active = False
        self._review_target_episode = 1
        self._drive_worker: Optional[DriveScanWorker] = None
        self._disc_worker: Optional[DiscInfoWorker] = None
        self._inspect_worker: Optional[MkvInspectWorker] = None
        self._meta_worker: Optional[MetadataLookupWorker] = None
        self._pending_show_results: list[ShowSearchResult] = []
        self._pending_movie_results: list[MovieSearchResult] = []

        self.queue_manager = QueueManager(self)
        self.queue_manager.log_line.connect(self.append_log)
        self.queue_manager.busy_drives_changed.connect(self._on_busy_drives_changed)
        self.queue_manager.drive_progress.connect(self._on_drive_rip_progress)
        self.queue_manager.process_status.connect(self._on_process_status)
        self.queue_manager.process_progress.connect(self._on_process_progress)
        self.queue_manager.queue_size_changed.connect(self._on_queue_size_changed)
        self.queue_manager.review_requested.connect(self._on_review_requested)
        self.queue_manager.outcome_recorded.connect(self._on_outcome_recorded)

        self.setWindowTitle("AnimeMKV Studio v2 — Multi-Drive MakeMKV + MKVToolNix Pipeline")
        self.resize(1320, 920)

        self._build_ui()
        self._load_config_into_ui()
        self._apply_library_mode_visibility()
        self._update_output_preview()
        self._refresh_tool_warnings()

    def closeEvent(self, event) -> None:
        self.queue_manager.shutdown()
        super().closeEvent(event)

    # ------------------------------------------------------------------ UI Setup

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # 1. Top Header & Profile Bar
        top_bar = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        app_title = QLabel("AnimeMKV Studio")
        app_title.setStyleSheet("font-size: 18px; font-weight: 700; color: #ffffff;")
        self.tool_badge = QLabel("")
        self.tool_badge.setStyleSheet("font-size: 11px; color: #9ba3b4;")
        title_box.addWidget(app_title)
        title_box.addWidget(self.tool_badge)
        top_bar.addLayout(title_box)
        top_bar.addStretch(1)

        top_bar.addWidget(QLabel("Library:"))
        self.library_mode_combo = QComboBox()
        self.library_mode_combo.addItems(list(LIBRARY_MODES))
        self.library_mode_combo.currentTextChanged.connect(self._on_library_mode_changed)
        top_bar.addWidget(self.library_mode_combo)

        top_bar.addWidget(QLabel("Profile:"))
        self.profile_combo = QComboBox()
        self.profile_combo.addItems(list(PROFILES.keys()))
        self.profile_combo.setMinimumWidth(175)
        self.profile_combo.currentTextChanged.connect(self._on_profile_changed)
        top_bar.addWidget(self.profile_combo)

        self.manual_review_cb = QCheckBox("Manual Track Review")
        self.manual_review_cb.toggled.connect(self._save_ui_prefs)
        top_bar.addWidget(self.manual_review_cb)

        self.keep_signs_cb = QCheckBox("Keep Signs & Songs")
        self.keep_signs_cb.toggled.connect(self._on_signs_toggle_changed)
        top_bar.addWidget(self.keep_signs_cb)

        self.pcm_to_flac_cb = QCheckBox("PCM -> FLAC")
        self.pcm_to_flac_cb.setToolTip("Convert kept PCM/LPCM audio to lossless FLAC at source bit depth & sample rate (requires ffmpeg.exe).")
        self.pcm_to_flac_cb.toggled.connect(self._save_ui_prefs)
        top_bar.addWidget(self.pcm_to_flac_cb)

        self.auto_eject_cb = QCheckBox("Auto-Eject")
        self.auto_eject_cb.setToolTip("Automatically eject optical drive when its disc finishes ripping.")
        self.auto_eject_cb.toggled.connect(self._save_ui_prefs)
        top_bar.addWidget(self.auto_eject_cb)

        self.settings_btn = QPushButton("Settings...")
        self.settings_btn.clicked.connect(self._open_settings)
        top_bar.addWidget(self.settings_btn)
        root.addLayout(top_bar)

        # Main vertical splitter between Input Tabs and Track/Chapter Workspace
        self.main_splitter = QSplitter(Qt.Orientation.Vertical)

        # 2. Input Mode Tabs
        self.mode_tabs = QTabWidget()

        # --- Tab A: Optical Drive Scan ---
        tab_a = QWidget()
        tab_a_layout = QVBoxLayout(tab_a)
        tab_a_layout.setContentsMargins(10, 10, 10, 10)
        tab_a_layout.setSpacing(6)

        drive_row = QHBoxLayout()
        drive_row.addWidget(QLabel("Drive:"))
        self.drive_combo = QComboBox()
        self.drive_combo.addItem("disc:0", "disc:0")
        self.drive_combo.addItem("disc:1", "disc:1")
        self.drive_combo.setMinimumWidth(340)
        drive_row.addWidget(self.drive_combo, 1)

        self.detect_drives_btn = QPushButton("Detect Drives")
        self.detect_drives_btn.clicked.connect(self._start_drive_scan)
        drive_row.addWidget(self.detect_drives_btn)

        self.scan_disc_btn = QPushButton("Scan Disc")
        self.scan_disc_btn.setObjectName("primaryBtn")
        self.scan_disc_btn.clicked.connect(self._start_disc_scan)
        drive_row.addWidget(self.scan_disc_btn)
        tab_a_layout.addLayout(drive_row)

        self.disc_badge_label = QLabel("")
        self.disc_badge_label.setStyleSheet("color: #93c5fd; font-size: 12px; font-weight: 600;")
        self.disc_badge_label.setVisible(False)
        tab_a_layout.addWidget(self.disc_badge_label)

        self.titles_table = QTableWidget(0, 11)
        self.titles_table.setHorizontalHeaderLabels(
            [
                "Keep",
                "Title ID",
                "Role",
                "Extra Type",
                "Extra Name",
                "Chapters",
                "Runtime",
                "Size (GB)",
                "Audio",
                "Subtitles",
                "Assigned Output",
            ]
        )
        self.titles_table.setAlternatingRowColors(True)
        self.titles_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.titles_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.titles_table.verticalHeader().setVisible(False)
        self.titles_table.itemChanged.connect(self._on_title_item_changed)
        th = self.titles_table.horizontalHeader()
        th.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        th.setSectionResizeMode(9, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(10, QHeaderView.ResizeMode.ResizeToContents)
        tab_a_layout.addWidget(self.titles_table, 1)

        title_actions = QHBoxLayout()
        self.move_title_up_btn = QPushButton("Move Up")
        self.move_title_up_btn.clicked.connect(lambda: self._move_title_row(-1))
        self.move_title_down_btn = QPushButton("Move Down")
        self.move_title_down_btn.clicked.connect(lambda: self._move_title_row(1))
        self.auto_select_btn = QPushButton("Auto-Select by Profile")
        self.auto_select_btn.clicked.connect(self._auto_select_titles)
        self.select_all_titles_btn = QPushButton("Select All")
        self.select_all_titles_btn.clicked.connect(lambda: self._set_all_titles_checked(True))
        self.clear_titles_btn = QPushButton("Clear")
        self.clear_titles_btn.clicked.connect(lambda: self._set_all_titles_checked(False))

        title_actions.addWidget(self.move_title_up_btn)
        title_actions.addWidget(self.move_title_down_btn)
        title_actions.addWidget(self.auto_select_btn)
        title_actions.addWidget(self.select_all_titles_btn)
        title_actions.addWidget(self.clear_titles_btn)
        title_actions.addStretch(1)

        self.pause_chapters_cb = QCheckBox("Pause to Review Chapters Before Splitting")
        self.pause_chapters_cb.setChecked(True)
        title_actions.addWidget(self.pause_chapters_cb)
        tab_a_layout.addLayout(title_actions)

        self.mode_tabs.addTab(tab_a, "Mode A — Optical Drive Scan")

        # --- Tab B: Existing MKV File ---
        tab_b = QWidget()
        tab_b_layout = QVBoxLayout(tab_b)
        tab_b_layout.setContentsMargins(10, 10, 10, 10)
        tab_b_layout.setSpacing(8)

        self.drop_zone = DropZoneWidget()
        self.drop_zone.file_dropped.connect(self.load_existing_mkv)
        tab_b_layout.addWidget(self.drop_zone)

        self.mode_b_summary_label = QLabel("No MKV loaded yet. Drop an .mkv file above to inspect tracks and chapters.")
        self.mode_b_summary_label.setStyleSheet("color: #9ba3b4;")
        tab_b_layout.addWidget(self.mode_b_summary_label)

        mode_b_extra_row = QHBoxLayout()
        self.mode_b_extra_cb = QCheckBox("Save as Plex/Jellyfin Extra")
        self.mode_b_extra_cb.toggled.connect(self._on_mode_b_extra_toggled)
        mode_b_extra_row.addWidget(self.mode_b_extra_cb)

        mode_b_extra_row.addWidget(QLabel("Extra Type:"))
        self.mode_b_extra_type_combo = QComboBox()
        self.mode_b_extra_type_combo.addItems(list(PLEX_EXTRA_TYPES))
        self.mode_b_extra_type_combo.setEnabled(False)
        self.mode_b_extra_type_combo.currentTextChanged.connect(self._update_output_preview)
        mode_b_extra_row.addWidget(self.mode_b_extra_type_combo)

        mode_b_extra_row.addWidget(QLabel("Extra Name:"))
        self.mode_b_extra_name_edit = QLineEdit()
        self.mode_b_extra_name_edit.setPlaceholderText("e.g. Clean Opening 1")
        self.mode_b_extra_name_edit.setEnabled(False)
        self.mode_b_extra_name_edit.textChanged.connect(self._update_output_preview)
        mode_b_extra_row.addWidget(self.mode_b_extra_name_edit, 1)
        tab_b_layout.addLayout(mode_b_extra_row)
        tab_b_layout.addStretch(1)

        self.mode_tabs.addTab(tab_b, "Mode B — Existing MKV File")
        self.main_splitter.addWidget(self.mode_tabs)

        # 3. Review / Track Triage / Chapter Mapper Workspace
        workspace_widget = QWidget()
        ws_layout = QVBoxLayout(workspace_widget)
        ws_layout.setContentsMargins(0, 0, 0, 0)
        ws_layout.setSpacing(6)

        self.review_banner = QFrame()
        self.review_banner.setObjectName("reviewBanner")
        self.review_banner.setVisible(False)
        rb_layout = QHBoxLayout(self.review_banner)
        rb_layout.setContentsMargins(12, 8, 12, 8)
        self.review_banner_label = QLabel("")
        self.review_banner_label.setWordWrap(True)
        self.review_banner_label.setStyleSheet("background: transparent; color: #fde68a; font-weight: 600;")
        rb_layout.addWidget(self.review_banner_label, 1)

        self.approve_review_btn = QPushButton("Approve & Continue")
        self.approve_review_btn.setObjectName("approveBtn")
        self.approve_review_btn.clicked.connect(self._on_approve_review)
        rb_layout.addWidget(self.approve_review_btn)

        self.skip_review_btn = QPushButton("Skip This Title")
        self.skip_review_btn.clicked.connect(self._on_skip_review)
        rb_layout.addWidget(self.skip_review_btn)
        ws_layout.addWidget(self.review_banner)

        ws_splitter = QSplitter(Qt.Orientation.Horizontal)

        track_group = QGroupBox("Track Triage (Audio & Subtitles)")
        tg_layout = QVBoxLayout(track_group)
        tg_layout.setSpacing(6)

        self.tracks_table = QTableWidget(0, 10)
        self.tracks_table.setHorizontalHeaderLabels(
            ["Keep", "ID", "Type", "Lang", "Codec", "Frames / Bytes", "Role", "Track Name", "Default", "Forced"]
        )
        self.tracks_table.setAlternatingRowColors(True)
        self.tracks_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tracks_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tracks_table.verticalHeader().setVisible(False)
        self.tracks_table.itemChanged.connect(self._on_track_item_changed)
        tth = self.tracks_table.horizontalHeader()
        tth.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        tth.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        tg_layout.addWidget(self.tracks_table, 1)

        track_btns = QHBoxLayout()
        self.track_up_btn = QPushButton("Move Track Up")
        self.track_up_btn.clicked.connect(lambda: self._move_track_row(-1))
        self.track_down_btn = QPushButton("Move Track Down")
        self.track_down_btn.clicked.connect(lambda: self._move_track_row(1))
        self.retriage_btn = QPushButton("Re-Apply Profile Triage")
        self.retriage_btn.clicked.connect(self._reapply_track_triage)
        track_btns.addWidget(self.track_up_btn)
        track_btns.addWidget(self.track_down_btn)
        track_btns.addWidget(self.retriage_btn)
        track_btns.addStretch(1)
        tg_layout.addLayout(track_btns)
        ws_splitter.addWidget(track_group)

        chapter_group = QGroupBox("Chapter-to-Episode Mapper")
        cg_layout = QVBoxLayout(chapter_group)
        cg_layout.setSpacing(6)

        self.chapters_table = QTableWidget(0, 7)
        self.chapters_table.setHorizontalHeaderLabels(
            ["Split Before", "Ch #", "Start", "Duration", "Cumulative", "Episode", "Chapter Name"]
        )
        self.chapters_table.setAlternatingRowColors(True)
        self.chapters_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.chapters_table.verticalHeader().setVisible(False)
        self.chapters_table.itemChanged.connect(self._on_chapter_item_changed)
        chh = self.chapters_table.horizontalHeader()
        chh.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        cg_layout.addWidget(self.chapters_table, 1)

        chap_btns = QHBoxLayout()
        self.suggest_splits_btn = QPushButton("Suggest Episode Splits (~24 min)")
        self.suggest_splits_btn.clicked.connect(self._suggest_splits)
        self.clear_splits_btn = QPushButton("Clear Splits")
        self.clear_splits_btn.clicked.connect(self._clear_splits)
        self.single_ep_btn = QPushButton("Single Episode / No Split")
        self.single_ep_btn.clicked.connect(self._clear_splits)
        chap_btns.addWidget(self.suggest_splits_btn)
        chap_btns.addWidget(self.clear_splits_btn)
        chap_btns.addWidget(self.single_ep_btn)
        chap_btns.addStretch(1)
        cg_layout.addLayout(chap_btns)
        ws_splitter.addWidget(chapter_group)

        ws_splitter.setStretchFactor(0, 1)
        ws_splitter.setStretchFactor(1, 1)
        ws_layout.addWidget(ws_splitter, 1)

        self.main_splitter.addWidget(workspace_widget)
        self.main_splitter.setStretchFactor(0, 2)
        self.main_splitter.setStretchFactor(1, 3)
        root.addWidget(self.main_splitter, 1)

        # 4. Output Naming, Metadata Lookup & Queue Control Bar
        out_group = QGroupBox("Output Naming, Metadata & Multi-Drive Queue")
        out_grid = QGridLayout(out_group)
        out_grid.setSpacing(7)

        # Row 0: Title + TV/Movie metadata controls
        self.title_field_label = QLabel("Series Title:")
        out_grid.addWidget(self.title_field_label, 0, 0)
        self.series_edit = QLineEdit()
        self.series_edit.setPlaceholderText("e.g. The Apothecary Diaries")
        self.series_edit.textChanged.connect(self._on_naming_changed)
        out_grid.addWidget(self.series_edit, 0, 1, 1, 2)

        # TV-specific widgets
        self.season_label = QLabel("Season #:")
        self.season_spin = QSpinBox()
        self.season_spin.setRange(1, 99)
        self.season_spin.setValue(1)
        self.season_spin.valueChanged.connect(self._on_season_or_title_changed)

        self.start_ep_label = QLabel("Start Ep #:")
        self.start_ep_spin = QSpinBox()
        self.start_ep_spin.setRange(1, 9999)
        self.start_ep_spin.setValue(1)
        self.start_ep_spin.valueChanged.connect(self._on_naming_changed)

        self.fetch_eps_btn = QPushButton("Fetch Ep Titles")
        self.fetch_eps_btn.setToolTip("Fetch episode titles from your configured metadata provider (TMDB / TVDB / TVMaze / Jikan).")
        self.fetch_eps_btn.clicked.connect(self._start_tv_lookup)

        # Movie-specific widgets
        self.year_label = QLabel("Year:")
        self.movie_year_edit = QLineEdit()
        self.movie_year_edit.setPlaceholderText("e.g. 1999")
        self.movie_year_edit.setMaximumWidth(75)
        self.movie_year_edit.textChanged.connect(self._on_naming_changed)

        self.imdb_label = QLabel("IMDb ID:")
        self.imdb_edit = QLineEdit()
        self.imdb_edit.setPlaceholderText("tt0133093 or paste IMDb URL")
        self.imdb_edit.textChanged.connect(self._on_imdb_text_changed)

        self.lookup_imdb_btn = QPushButton("Lookup IMDb")
        self.lookup_imdb_btn.clicked.connect(self._start_movie_lookup)

        self.open_imdb_btn = QPushButton("Open IMDb")
        self.open_imdb_btn.clicked.connect(self._open_imdb_in_browser)

        tv_meta_box = QHBoxLayout()
        tv_meta_box.setContentsMargins(0, 0, 0, 0)
        tv_meta_box.addWidget(self.season_label)
        tv_meta_box.addWidget(self.season_spin)
        tv_meta_box.addWidget(self.start_ep_label)
        tv_meta_box.addWidget(self.start_ep_spin)
        tv_meta_box.addWidget(self.fetch_eps_btn)
        tv_meta_box.addWidget(self.year_label)
        tv_meta_box.addWidget(self.movie_year_edit)
        tv_meta_box.addWidget(self.imdb_label)
        tv_meta_box.addWidget(self.imdb_edit)
        tv_meta_box.addWidget(self.lookup_imdb_btn)
        tv_meta_box.addWidget(self.open_imdb_btn)
        out_grid.addLayout(tv_meta_box, 0, 3, 1, 3)

        # Row 1: Output Override
        out_grid.addWidget(QLabel("Output Override:"), 1, 0)
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setPlaceholderText("Leave blank to use default Z:\\<Series>\\Season XX or Y:\\<Movie>...")
        self.output_dir_edit.textChanged.connect(self._on_naming_changed)
        out_grid.addWidget(self.output_dir_edit, 1, 1, 1, 3)

        self.output_browse_btn = QPushButton("Browse...")
        self.output_browse_btn.clicked.connect(self._browse_output_dir)
        out_grid.addWidget(self.output_browse_btn, 1, 4)

        self.clear_override_btn = QPushButton("Use Default Root")
        self.clear_override_btn.clicked.connect(lambda: self.output_dir_edit.clear())
        out_grid.addWidget(self.clear_override_btn, 1, 5)

        # Row 2: Live Preview + Action Buttons
        self.preview_label = QLabel("Preview: Z:\\Series Title\\Season 01\\Series Title - S01E01.mkv")
        self.preview_label.setStyleSheet("color: #93c5fd; font-weight: 600;")
        self.preview_label.setWordWrap(True)
        out_grid.addWidget(self.preview_label, 2, 0, 1, 4)

        ctrl_row = QHBoxLayout()
        self.start_btn = QPushButton("Queue Rip")
        self.start_btn.setObjectName("primaryBtn")
        self.start_btn.setMinimumWidth(130)
        self.start_btn.clicked.connect(self._start_pipeline)

        self.report_btn = QPushButton("Session Report (0)")
        self.report_btn.setEnabled(False)
        self.report_btn.clicked.connect(self._open_session_report)

        self.cancel_btn = QPushButton("Cancel All")
        self.cancel_btn.setObjectName("dangerBtn")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel_active_work)
        ctrl_row.addWidget(self.start_btn)
        ctrl_row.addWidget(self.report_btn)
        ctrl_row.addWidget(self.cancel_btn)
        out_grid.addLayout(ctrl_row, 2, 4, 1, 2)

        # Row 3: Active Parallel Drives & Post-Processing Queue Status
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        out_grid.addWidget(self.progress_bar, 3, 0, 1, 3)

        self.status_label = QLabel("Ready. Queue rips across multiple drives simultaneously.")
        self.status_label.setStyleSheet("color: #b7c2d6;")
        out_grid.addWidget(self.status_label, 3, 3, 1, 3)

        self.drives_status_label = QLabel("Active Drives: None  |  Post-Process Queue: 0 pending")
        self.drives_status_label.setStyleSheet("color: #86efac; font-size: 12px;")
        out_grid.addWidget(self.drives_status_label, 4, 0, 1, 6)

        root.addWidget(out_group)

        # 5. Collapsible Live Log Console
        log_header = QHBoxLayout()
        self.log_toggle_btn = QToolButton()
        self.log_toggle_btn.setText("▼ Live Log Console")
        self.log_toggle_btn.setCheckable(True)
        self.log_toggle_btn.setChecked(False)
        self.log_toggle_btn.toggled.connect(self._toggle_log_console)
        log_header.addWidget(self.log_toggle_btn)
        log_header.addStretch(1)

        self.clear_log_btn = QPushButton("Clear Log")
        self.clear_log_btn.clicked.connect(lambda: self.log_console.clear())
        self.copy_log_btn = QPushButton("Copy Log")
        self.copy_log_btn.clicked.connect(self._copy_log)
        log_header.addWidget(self.clear_log_btn)
        log_header.addWidget(self.copy_log_btn)
        root.addLayout(log_header)

        self.log_console = QPlainTextEdit()
        self.log_console.setReadOnly(True)
        self.log_console.setMaximumBlockCount(4000)
        self.log_console.setFont(QFont("Consolas", 10))
        self.log_console.setMaximumHeight(165)
        self.log_console.setVisible(False)
        root.addWidget(self.log_console)

        self.mode_tabs.currentChanged.connect(self._on_tab_changed)

    # ------------------------------------------------------------------ Config & Visibility

    def _load_config_into_ui(self) -> None:
        widgets = (
            self.library_mode_combo,
            self.profile_combo,
            self.manual_review_cb,
            self.keep_signs_cb,
            self.pcm_to_flac_cb,
            self.auto_eject_cb,
            self.series_edit,
            self.season_spin,
            self.start_ep_spin,
            self.movie_year_edit,
            self.imdb_edit,
            self.output_dir_edit,
        )
        for w in widgets:
            w.blockSignals(True)
        try:
            self.library_mode_combo.setCurrentText(self.config.last_library_mode)
            self.profile_combo.setCurrentText(self.config.active_profile)
            self.manual_review_cb.setChecked(self.config.force_manual_review)
            self.keep_signs_cb.setChecked(self.config.keep_signs_and_songs)
            self.pcm_to_flac_cb.setChecked(self.config.convert_pcm_to_flac)
            self.auto_eject_cb.setChecked(self.config.auto_eject_after_rip)
            self.series_edit.setText(self.config.last_series_title)
            self.season_spin.setValue(max(1, self.config.last_season))
            self.start_ep_spin.setValue(max(1, self.config.last_start_episode))
            self.movie_year_edit.setText(self.config.last_movie_year)
            self.imdb_edit.setText(self.config.last_imdb_id)
            self.output_dir_edit.setText(self.config.output_dir)
        finally:
            for w in widgets:
                w.blockSignals(False)

    def _save_ui_prefs(self) -> None:
        self.config.last_library_mode = self.library_mode_combo.currentText()
        self.config.active_profile = self.profile_combo.currentText()
        self.config.force_manual_review = self.manual_review_cb.isChecked()
        self.config.keep_signs_and_songs = self.keep_signs_cb.isChecked()
        self.config.convert_pcm_to_flac = self.pcm_to_flac_cb.isChecked()
        self.config.auto_eject_after_rip = self.auto_eject_cb.isChecked()
        self.config.last_series_title = self.series_edit.text().strip()
        self.config.last_season = self.season_spin.value()
        self.config.last_start_episode = self.start_ep_spin.value()
        self.config.last_movie_year = self.movie_year_edit.text().strip()
        self.config.last_imdb_id = self.imdb_edit.text().strip()
        self.config.output_dir = self.output_dir_edit.text().strip()
        self.config_manager.save(self.config)

    def _apply_library_mode_visibility(self) -> None:
        is_movie = self.library_mode_combo.currentText() == "Movie"
        self.title_field_label.setText("Movie Title:" if is_movie else "Series Title:")
        self.series_edit.setPlaceholderText("e.g. The Matrix" if is_movie else "e.g. The Apothecary Diaries")

        for w in (self.season_label, self.season_spin, self.start_ep_label, self.start_ep_spin, self.fetch_eps_btn):
            w.setVisible(not is_movie)
        for w in (self.year_label, self.movie_year_edit, self.imdb_label, self.imdb_edit, self.lookup_imdb_btn, self.open_imdb_btn):
            w.setVisible(is_movie)

    def _refresh_tool_warnings(self) -> None:
        mk_ok = _safe_is_file(self.config.makemkv_path)
        mm_ok = _safe_is_file(self.config.mkvmerge_path)
        ff_ok = _safe_is_file(self.config.ffmpeg_path)
        mk_txt = "MakeMKV OK" if mk_ok else "MakeMKV Missing"
        mm_txt = "MKVToolNix OK" if mm_ok else "MKVToolNix Missing"
        ff_txt = "ffmpeg OK" if ff_ok else "ffmpeg Unset"
        self.tool_badge.setText(
            f"{mk_txt}  |  {mm_txt}  |  {ff_txt}  |  Server: {self.config.media_server_format}  |  Meta: {self.config.metadata_provider}"
        )

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.config, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.config = dlg.apply_to_config(self.config)
            self.config_manager.save(self.config)
            self._refresh_tool_warnings()
            self._update_output_preview()

    def _browse_output_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Custom Output Override Folder", self.output_dir_edit.text())
        if path:
            self.output_dir_edit.setText(path)
            self._save_ui_prefs()

    # ------------------------------------------------------------------ Logging & Queue Status

    def append_log(self, text: str) -> None:
        self.log_console.appendPlainText(text)

    def _toggle_log_console(self, checked: bool) -> None:
        self.log_console.setVisible(checked)
        self.log_toggle_btn.setText("▲ Live Log Console" if checked else "▼ Live Log Console")

    def _copy_log(self) -> None:
        QApplication.clipboard().setText(self.log_console.toPlainText())

    def _refresh_drives_status_strip(self, pending_count: Optional[int] = None) -> None:
        q_count = pending_count if pending_count is not None else self.queue_manager._process_worker.pending_count()
        busy = self.queue_manager.busy_drives()
        if busy:
            parts = [f"{d}: {self._active_drive_statuses.get(d, 'Ripping...')}" for d in sorted(busy)]
            drive_txt = "  |  ".join(parts)
        else:
            drive_txt = "None"
        self.drives_status_label.setText(f"Active Drives: {drive_txt}  |  Post-Process Queue: {q_count} pending")
        self.cancel_btn.setEnabled(bool(busy) or q_count > 0 or self._review_active)

    def _on_busy_drives_changed(self, busy_drives: set[str]) -> None:
        # Enforce Drive-Busy Lockout on drive_combo!
        model = self.drive_combo.model()
        if isinstance(model, QStandardItemModel):
            for idx in range(self.drive_combo.count()):
                spec = str(self.drive_combo.itemData(idx) or "")
                base_label = self._drive_base_label(spec)
                item = model.item(idx)
                if spec in busy_drives:
                    self.drive_combo.setItemText(idx, f"{base_label}  [BUSY: Ripping]")
                    if item:
                        item.setEnabled(False)
                else:
                    self.drive_combo.setItemText(idx, base_label)
                    if item:
                        item.setEnabled(True)
                    self._active_drive_statuses.pop(spec, None)

        # If currently selected drive became busy, auto-switch to first non-busy drive if available
        cur_spec = str(self.drive_combo.currentData() or "")
        if cur_spec in busy_drives:
            for idx in range(self.drive_combo.count()):
                if str(self.drive_combo.itemData(idx) or "") not in busy_drives:
                    self.drive_combo.setCurrentIndex(idx)
                    break

        self._refresh_drives_status_strip()

    def _drive_base_label(self, disc_spec: str) -> str:
        for drv in self.discovered_drives:
            if drv.spec == disc_spec:
                return drv.display_label
        return disc_spec

    def _on_drive_rip_progress(self, disc_spec: str, pct: int, status: str) -> None:
        self._active_drive_statuses[disc_spec] = f"{status} ({pct}%)"
        self._refresh_drives_status_strip()
        if not self._review_active:
            self.progress_bar.setValue(pct)
            self.status_label.setText(f"[{disc_spec}] {status}")

    def _on_process_status(self, status: str) -> None:
        self.status_label.setText(status)

    def _on_process_progress(self, pct: int) -> None:
        self.progress_bar.setValue(pct)

    def _on_queue_size_changed(self, count: int) -> None:
        self._refresh_drives_status_strip(pending_count=count)

    def _on_outcome_recorded(self, outcome: TitleOutcome) -> None:
        self.session_outcomes.append(outcome)
        self.report_btn.setText(f"Session Report ({len(self.session_outcomes)})")
        self.report_btn.setEnabled(True)
        if outcome.status == "succeeded":
            names = ", ".join(Path(p).name for p in outcome.output_files)
            self.append_log(f"[done] {outcome.title_label} -> {names}")
        else:
            self.append_log(f"[{outcome.status}] {outcome.title_label}: {outcome.error_message}")

    def _open_session_report(self) -> None:
        dlg = TriageReportDialog(self.session_outcomes, self)
        dlg.load_in_mode_b_requested.connect(self.load_existing_mkv)
        dlg.exec()

    def _cancel_active_work(self) -> None:
        self.append_log("[ui] Cancelling all active drives and queued post-processing...")
        if self._drive_worker and self._drive_worker.isRunning():
            self._drive_worker.cancel()
        if self._disc_worker and self._disc_worker.isRunning():
            self._disc_worker.cancel()
        self.queue_manager.cancel_all()
        self.review_banner.setVisible(False)
        self._review_active = False
        self._refresh_drives_status_strip()

    # ------------------------------------------------------------------ Library Mode, Profile & Naming

    def _on_library_mode_changed(self, mode: str) -> None:
        self._apply_library_mode_visibility()
        if mode == "Movie":
            self.profile_combo.setCurrentText("Movie (Standard)")
        elif self.profile_combo.currentText() == "Movie (Standard)":
            self.profile_combo.setCurrentText("Discotek / Aniplex")
        self._save_ui_prefs()
        if self.disc_titles:
            self._reset_title_roles_for_mode()
            self._auto_select_titles()
        self._update_output_preview()

    def _on_profile_changed(self, name: str) -> None:
        self._save_ui_prefs()
        self._refresh_tool_warnings()
        profile = get_profile(name)
        if profile.always_manual_review and not self.manual_review_cb.isChecked():
            self.manual_review_cb.setChecked(True)
        if self.disc_titles:
            self._auto_select_titles()
        if self.current_inspection is not None and not self._review_active:
            self._reapply_track_triage()

    def _on_signs_toggle_changed(self, _checked: bool) -> None:
        self._save_ui_prefs()
        if self.current_inspection is not None and not self._review_active:
            self._reapply_track_triage()

    def _on_tab_changed(self, idx: int) -> None:
        self.start_btn.setText("Queue Rip" if idx == 0 else "Queue MKV")
        self._update_output_preview()

    def _on_imdb_text_changed(self, text: str) -> None:
        extracted = extract_imdb_id(text)
        if extracted and extracted != text.strip():
            self.imdb_edit.blockSignals(True)
            self.imdb_edit.setText(extracted)
            self.imdb_edit.blockSignals(False)
        self._on_naming_changed()

    def _on_season_or_title_changed(self) -> None:
        self._auto_suggest_start_episode()
        self._on_naming_changed()

    def _on_naming_changed(self) -> None:
        self._save_ui_prefs()
        self._refresh_title_assignments()
        self._refresh_chapter_table()
        self._update_output_preview()

    def _on_mode_b_extra_toggled(self, checked: bool) -> None:
        self.mode_b_extra_type_combo.setEnabled(checked)
        self.mode_b_extra_name_edit.setEnabled(checked)
        if checked and not self.mode_b_extra_name_edit.text().strip() and self.current_inspection:
            self.mode_b_extra_name_edit.setText(Path(self.current_inspection.file_path).stem)
        self._update_output_preview()

    def _current_output_dirs(self) -> tuple[Path, Path]:
        override = self.output_dir_edit.text().strip()
        title = self.series_edit.text().strip() or "Untitled"
        if self.library_mode_combo.currentText() == "Movie":
            m_dir = resolve_movie_output_dir(
                self.config.movie_root,
                title,
                self.movie_year_edit.text().strip(),
                extract_imdb_id(self.imdb_edit.text()),
                self.config.media_server_format,
                custom_override=override,
            )
            return m_dir, m_dir
        return resolve_tv_output_dirs(
            self.config.anime_tv_root,
            title,
            self.season_spin.value(),
            custom_override=override,
        )

    def _auto_suggest_start_episode(self) -> None:
        if self.library_mode_combo.currentText() != "Anime TV":
            return
        series = self.series_edit.text().strip()
        if not series:
            return
        season = self.season_spin.value()
        season_dir, _ = self._current_output_dirs()
        queued_max = self.queued_max_episodes.get((series.lower(), season), 0)
        next_ep, existing = detect_next_episode_number(season_dir, season, queued_max_episode=queued_max)
        if existing or queued_max > 0:
            self.start_ep_spin.blockSignals(True)
            self.start_ep_spin.setValue(next_ep)
            self.start_ep_spin.blockSignals(False)
            note = f"Auto-set Start Ep to E{next_ep:02d}"
            if existing:
                note += f" (found E{existing[0]:02d}-E{existing[-1]:02d} in {season_dir})"
            self.disc_badge_label.setText(note)
            self.disc_badge_label.setVisible(True)

    def _update_output_preview(self) -> None:
        main_dir, extras_dir = self._current_output_dirs()
        if self.mode_tabs.currentIndex() == 1 and self.mode_b_extra_cb.isChecked():
            ex_type = self.mode_b_extra_type_combo.currentText()
            ex_name = self.mode_b_extra_name_edit.text().strip() or "Extra"
            rel = format_extra_relative_path(ex_type, ex_name)
            self.preview_label.setText(f"Preview (Extra): {extras_dir / rel}")
            return

        title = self.series_edit.text().strip() or "Untitled"
        if self.library_mode_combo.currentText() == "Movie":
            _, mf = format_movie_folder_and_filename(
                title,
                self.movie_year_edit.text().strip(),
                extract_imdb_id(self.imdb_edit.text()),
                self.config.media_server_format,
            )
            self.preview_label.setText(f"Preview ({self.config.media_server_format} Movie): {main_dir / mf}")
            return

        season = self.season_spin.value()
        start_ep = self._review_target_episode if self._review_active else self.start_ep_spin.value()
        ep_title = self.episode_titles.get(start_ep, "")
        first_file = format_episode_filename(title, season, start_ep, ep_title)
        meta_hint = f"  [{len(self.episode_titles)} ep titles loaded]" if self.episode_titles else ""
        self.preview_label.setText(f"Preview: {main_dir / first_file}{meta_hint}")

    # ------------------------------------------------------------------ Metadata Lookups

    def _start_tv_lookup(self) -> None:
        query = self.series_edit.text().strip()
        if not query:
            QMessageBox.information(self, "Series Title Needed", "Enter a Series Title to search.")
            return
        provider = self.config.metadata_provider
        self.status_label.setText(f"Searching {provider} for '{query}'...")
        self.fetch_eps_btn.setEnabled(False)

        self._meta_worker = MetadataLookupWorker(
            action="search_tv",
            provider=provider,
            query=query,
            season=self.season_spin.value(),
            tmdb_key=self.config.tmdb_api_key,
            tvdb_key=self.config.tvdb_api_key,
            tvdb_pin=self.config.tvdb_pin,
            parent=self,
        )
        self._meta_worker.shows_found.connect(self._on_tv_shows_found)
        self._meta_worker.error_occurred.connect(self._on_meta_error)
        self._meta_worker.finished.connect(lambda: self.fetch_eps_btn.setEnabled(True))
        self._meta_worker.start()

    def _on_tv_shows_found(self, shows: list[ShowSearchResult]) -> None:
        if not shows:
            QMessageBox.information(self, "No Matches", "No matching TV shows found.")
            return
        chosen = shows[0]
        if len(shows) > 1:
            labels = [s.display_label for s in shows]
            picked, ok = QInputDialog.getItem(
                self,
                "Select TV Show",
                f"Choose the matching show ({self.config.metadata_provider}):",
                labels,
                0,
                False,
            )
            if not ok:
                return
            chosen = shows[labels.index(picked)]

        self.series_edit.setText(chosen.title)
        self.status_label.setText(f"Fetching Season {self.season_spin.value()} episodes for {chosen.title}...")
        self.fetch_eps_btn.setEnabled(False)
        self._meta_worker = MetadataLookupWorker(
            action="fetch_episodes",
            provider=chosen.provider,
            show_id=chosen.show_id,
            season=self.season_spin.value(),
            tmdb_key=self.config.tmdb_api_key,
            tvdb_key=self.config.tvdb_api_key,
            tvdb_pin=self.config.tvdb_pin,
            parent=self,
        )
        self._meta_worker.episodes_fetched.connect(self._on_episodes_fetched)
        self._meta_worker.error_occurred.connect(self._on_meta_error)
        self._meta_worker.finished.connect(lambda: self.fetch_eps_btn.setEnabled(True))
        self._meta_worker.start()

    def _on_episodes_fetched(self, episodes: dict[int, str]) -> None:
        self.episode_titles = episodes
        self.status_label.setText(f"Loaded {len(episodes)} episode title(s) for Season {self.season_spin.value()}.")
        self._refresh_title_assignments()
        self._update_output_preview()

    def _start_movie_lookup(self) -> None:
        query = self.series_edit.text().strip()
        if not query:
            QMessageBox.information(self, "Movie Title Needed", "Enter a Movie Title to search IMDb.")
            return
        self.status_label.setText(f"Looking up '{query}' on IMDb...")
        self.lookup_imdb_btn.setEnabled(False)
        self._meta_worker = MetadataLookupWorker(
            action="search_movie",
            provider="IMDb",
            query=query,
            tmdb_key=self.config.tmdb_api_key,
            parent=self,
        )
        self._meta_worker.movies_found.connect(self._on_movies_found)
        self._meta_worker.error_occurred.connect(self._on_meta_error)
        self._meta_worker.finished.connect(lambda: self.lookup_imdb_btn.setEnabled(True))
        self._meta_worker.start()

    def _on_movies_found(self, movies: list[MovieSearchResult]) -> None:
        if not movies:
            QMessageBox.information(self, "No IMDb Match", "No matches found. Click 'Open IMDb' to search in your browser and paste the tt ID.")
            return
        chosen = movies[0]
        if len(movies) > 1:
            labels = [m.display_label for m in movies]
            picked, ok = QInputDialog.getItem(self, "Select Movie", "Choose matching IMDb entry:", labels, 0, False)
            if not ok:
                return
            chosen = movies[labels.index(picked)]
        self.series_edit.setText(chosen.title)
        if chosen.year:
            self.movie_year_edit.setText(chosen.year)
        if chosen.imdb_id:
            self.imdb_edit.setText(chosen.imdb_id)
        self.status_label.setText(f"Matched {chosen.display_label}")

    def _open_imdb_in_browser(self) -> None:
        q = urllib.parse.quote(self.series_edit.text().strip())
        url = f"https://www.imdb.com/find/?q={q}" if q else "https://www.imdb.com/"
        webbrowser.open(url)

    def _on_meta_error(self, msg: str) -> None:
        self.append_log(f"[meta-error] {msg}")
        self.status_label.setText(f"Metadata lookup failed: {msg}")
        QMessageBox.warning(self, "Metadata Lookup Error", msg)

    # ------------------------------------------------------------------ Mode A: Drive & Disc Scan

    def _ensure_makemkv_exists(self) -> bool:
        if Path(self.config.makemkv_path).is_file():
            return True
        QMessageBox.warning(self, "MakeMKV Not Found", f"makemkvcon64.exe not found at:\n{self.config.makemkv_path}\n\nOpen Settings to configure.")
        return False

    def _ensure_mkvmerge_exists(self) -> bool:
        if Path(self.config.mkvmerge_path).is_file():
            return True
        QMessageBox.warning(self, "MKVToolNix Not Found", f"mkvmerge.exe not found at:\n{self.config.mkvmerge_path}\n\nOpen Settings to configure.")
        return False

    def _start_drive_scan(self) -> None:
        if not self._ensure_makemkv_exists():
            return
        self.detect_drives_btn.setEnabled(False)
        self.status_label.setText("Detecting optical drives...")
        self._drive_worker = DriveScanWorker(self.config.makemkv_path, self)
        self._drive_worker.log_line.connect(self.append_log)
        self._drive_worker.drives_found.connect(self._on_drives_found)
        self._drive_worker.error_occurred.connect(self._on_scan_error)
        self._drive_worker.finished.connect(lambda: self.detect_drives_btn.setEnabled(True))
        self._drive_worker.start()

    def _on_drives_found(self, drives: list[OpticalDrive]) -> None:
        self.discovered_drives = drives
        self.drive_combo.clear()
        if not drives:
            self.drive_combo.addItem("disc:0", "disc:0")
            self.drive_combo.addItem("disc:1", "disc:1")
            self.status_label.setText("No optical drives reported; using default disc:0 / disc:1.")
            return

        busy = self.queue_manager.busy_drives()
        best_idx = 0
        for i, drv in enumerate(drives):
            self.drive_combo.addItem(drv.display_label, drv.spec)
            if drv.has_disc and drv.spec not in busy:
                best_idx = i
        self.drive_combo.setCurrentIndex(best_idx)
        self._on_busy_drives_changed(busy)
        self.status_label.setText(f"Found {len(drives)} optical drive(s).")

    def _start_disc_scan(self) -> None:
        if not self._ensure_makemkv_exists():
            return
        disc_spec = str(self.drive_combo.currentData() or "disc:0")
        if self.queue_manager.is_drive_busy(disc_spec):
            QMessageBox.warning(
                self,
                "Drive Busy",
                f"{disc_spec} is currently ripping a disc. Pick an idle optical drive to scan.",
            )
            return

        self.scan_disc_btn.setEnabled(False)
        self.status_label.setText(f"Scanning {disc_spec}...")
        self.progress_bar.setValue(0)
        self._disc_worker = DiscInfoWorker(self.config.makemkv_path, disc_spec, self)
        self._disc_worker.log_line.connect(self.append_log)
        self._disc_worker.progress_updated.connect(lambda pct, st: (self.progress_bar.setValue(pct), self.status_label.setText(st)))
        self._disc_worker.disc_scanned.connect(self._on_disc_scanned)
        self._disc_worker.error_occurred.connect(self._on_scan_error)
        self._disc_worker.finished.connect(lambda: self.scan_disc_btn.setEnabled(True))
        self._disc_worker.start()

    def _default_role_for_title(self, title: DiscTitle) -> str:
        is_movie = self.library_mode_combo.currentText() == "Movie"
        if title.duration_seconds > MEGA_TITLE_MIN_SECONDS:
            return "Feature Film" if is_movie else "Multi-Episode"
        if not is_movie and EPISODE_MIN_SECONDS <= title.duration_seconds <= EPISODE_MAX_SECONDS:
            return "Episode"
        return "Extra"

    def _reset_title_roles_for_mode(self) -> None:
        self.title_roles.clear()
        self.title_extra_types.clear()
        self.title_extra_names.clear()
        extra_idx = 1
        for t in self.disc_titles:
            role = self._default_role_for_title(t)
            self.title_roles[t.title_id] = role
            self.title_extra_types[t.title_id] = "Featurettes"
            if role == "Extra":
                self.title_extra_names[t.title_id] = f"Extra {extra_idx}"
                extra_idx += 1
            else:
                self.title_extra_names[t.title_id] = f"Extra Title {t.title_id}"

    def _get_title_role(self, title: DiscTitle) -> str:
        return self.title_roles.get(title.title_id, self._default_role_for_title(title))

    def _on_disc_scanned(self, disc_name: str, titles: list[DiscTitle]) -> None:
        self.disc_titles = titles
        self._reset_title_roles_for_mode()

        parsed = parse_disc_label(disc_name)
        if parsed.series_title:
            self.series_edit.blockSignals(True)
            self.series_edit.setText(parsed.series_title)
            self.series_edit.blockSignals(False)
        if parsed.season is not None and self.library_mode_combo.currentText() == "Anime TV":
            self.season_spin.blockSignals(True)
            self.season_spin.setValue(parsed.season)
            self.season_spin.blockSignals(False)

        badge_parts = []
        if parsed.season is not None:
            badge_parts.append(f"Season {parsed.season}")
        if parsed.disc_number is not None:
            badge_parts.append(f"Disc {parsed.disc_number}")
        if parsed.raw_label:
            badge_parts.append(f"Raw: {parsed.raw_label}")
        if badge_parts:
            self.disc_badge_label.setText("Detected: " + "  •  ".join(badge_parts))
            self.disc_badge_label.setVisible(True)
        else:
            self.disc_badge_label.setVisible(False)

        self._auto_suggest_start_episode()
        self._auto_select_titles()
        self.status_label.setText(f"Disc scanned ({disc_name or 'Disc'}): {len(titles)} title(s) found.")

    def _on_scan_error(self, msg: str) -> None:
        self.append_log(f"[error] {msg}")
        self.status_label.setText(msg)
        QMessageBox.warning(self, "Scan Error", msg)

    def _auto_select_titles(self) -> None:
        profile = get_profile(self.profile_combo.currentText())
        selected_ids, should_pause = select_recommended_titles(self.disc_titles, strategy=profile.title_strategy)
        self.title_checked_ids = set(selected_ids)
        self.pause_chapters_cb.setChecked(should_pause)
        self._populate_titles_table()

    def _set_all_titles_checked(self, checked: bool) -> None:
        self.title_checked_ids = {t.title_id for t in self.disc_titles} if checked else set()
        self._update_pause_checkbox_from_selection()
        self._populate_titles_table()

    def _update_pause_checkbox_from_selection(self) -> None:
        checked = [t for t in self.disc_titles if t.title_id in self.title_checked_ids]
        non_extras = [t for t in checked if self._get_title_role(t) != "Extra"]
        if any(self._get_title_role(t) == "Multi-Episode" for t in non_extras):
            self.pause_chapters_cb.setChecked(True)
        elif non_extras:
            self.pause_chapters_cb.setChecked(False)

    def _on_title_role_changed(self, title_id: int, new_role: str) -> None:
        if self._updating_tables:
            return
        self.title_roles[title_id] = new_role
        self._update_pause_checkbox_from_selection()
        self._populate_titles_table()

    def _on_title_extra_type_changed(self, title_id: int, new_type: str) -> None:
        if self._updating_tables:
            return
        self.title_extra_types[title_id] = new_type
        self._populate_titles_table()

    def _populate_titles_table(self) -> None:
        self._updating_tables = True
        try:
            self.titles_table.setRowCount(len(self.disc_titles))
            season = self.season_spin.value()
            ep_cursor = self.start_ep_spin.value()
            is_movie_mode = self.library_mode_combo.currentText() == "Movie"
            title_text = self.series_edit.text().strip() or "Untitled"

            for row, t in enumerate(self.disc_titles):
                checked = t.title_id in self.title_checked_ids
                role = self._get_title_role(t)
                extra_type = self.title_extra_types.get(t.title_id, "Featurettes")
                extra_name = self.title_extra_names.get(t.title_id, f"Extra Title {t.title_id}")
                is_extra = role == "Extra"

                keep_item = QTableWidgetItem()
                keep_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                keep_item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                keep_item.setData(Qt.ItemDataRole.UserRole, t.title_id)
                self.titles_table.setItem(row, 0, keep_item)

                tid_item = QTableWidgetItem(f"{t.title_id}")
                tid_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.titles_table.setItem(row, 1, tid_item)

                role_combo = QComboBox()
                role_combo.addItems(["Episode", "Multi-Episode", "Feature Film", "Extra"])
                role_combo.setCurrentText(role)
                role_combo.currentTextChanged.connect(lambda val, tid=t.title_id: self._on_title_role_changed(tid, val))
                self.titles_table.setCellWidget(row, 2, role_combo)

                # Leave Extra Type & Extra Name completely blank unless Role == "Extra"
                if is_extra:
                    type_combo = QComboBox()
                    type_combo.addItems(list(PLEX_EXTRA_TYPES))
                    type_combo.setCurrentText(extra_type)
                    type_combo.currentTextChanged.connect(lambda val, tid=t.title_id: self._on_title_extra_type_changed(tid, val))
                    self.titles_table.setCellWidget(row, 3, type_combo)

                    name_item = QTableWidgetItem(extra_name)
                    name_item.setData(Qt.ItemDataRole.UserRole, t.title_id)
                    name_item.setFlags(Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    self.titles_table.setItem(row, 4, name_item)
                else:
                    self.titles_table.removeCellWidget(row, 3)
                    blank_type = QTableWidgetItem("")
                    blank_type.setFlags(Qt.ItemFlag.ItemIsSelectable)
                    self.titles_table.setItem(row, 3, blank_type)
                    blank_name = QTableWidgetItem("")
                    blank_name.setFlags(Qt.ItemFlag.ItemIsSelectable)
                    self.titles_table.setItem(row, 4, blank_name)

                for col, text in (
                    (5, f"{t.chapter_count}"),
                    (6, t.duration_str),
                    (7, f"{t.size_gb:.2f}"),
                    (8, t.audio_summary()),
                    (9, t.subtitle_summary()),
                ):
                    it = QTableWidgetItem(text)
                    it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    self.titles_table.setItem(row, col, it)

                if checked:
                    if is_extra:
                        assigned = str(format_extra_relative_path(extra_type, extra_name))
                    elif is_movie_mode or role == "Feature Film":
                        _, mf = format_movie_folder_and_filename(
                            title_text,
                            self.movie_year_edit.text().strip(),
                            extract_imdb_id(self.imdb_edit.text()),
                            self.config.media_server_format,
                        )
                        assigned = mf
                    elif role == "Multi-Episode":
                        assigned = f"S{season:02d}E{ep_cursor:02d}+ (Split)"
                    else:
                        ep_t = self.episode_titles.get(ep_cursor, "")
                        assigned = f"S{season:02d}E{ep_cursor:02d}" + (f" - {ep_t}" if ep_t else "")
                        ep_cursor += 1
                else:
                    assigned = "—"
                out_item = QTableWidgetItem(assigned)
                out_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.titles_table.setItem(row, 10, out_item)

            self.titles_table.resizeColumnsToContents()
            self.titles_table.horizontalHeader().setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        finally:
            self._updating_tables = False
        self._update_output_preview()

    def _refresh_title_assignments(self) -> None:
        if self.disc_titles:
            self._populate_titles_table()

    def _on_title_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_tables:
            return
        tid = item.data(Qt.ItemDataRole.UserRole)
        if tid is None:
            return
        if item.column() == 0:
            if item.checkState() == Qt.CheckState.Checked:
                self.title_checked_ids.add(int(tid))
            else:
                self.title_checked_ids.discard(int(tid))
            self._update_pause_checkbox_from_selection()
            self._populate_titles_table()
        elif item.column() == 4:
            self.title_extra_names[int(tid)] = item.text().strip() or f"Extra Title {tid}"
            self._populate_titles_table()

    def _move_title_row(self, delta: int) -> None:
        row = self.titles_table.currentRow()
        if row < 0:
            return
        target = row + delta
        if target < 0 or target >= len(self.disc_titles):
            return
        self.disc_titles[row], self.disc_titles[target] = self.disc_titles[target], self.disc_titles[row]
        self._populate_titles_table()
        self.titles_table.selectRow(target)

    # ------------------------------------------------------------------ Mode B Inspection

    def load_existing_mkv(self, mkv_path: str) -> None:
        if not self._ensure_mkvmerge_exists():
            return
        self.mode_tabs.setCurrentIndex(1)
        self.drop_zone.set_selected_file(mkv_path)
        self.mode_b_summary_label.setText(f"Inspecting {Path(mkv_path).name}...")
        self.status_label.setText(f"Inspecting {Path(mkv_path).name}...")
        self._inspect_worker = MkvInspectWorker(self.config.mkvmerge_path, mkv_path, self)
        self._inspect_worker.inspected.connect(self._on_mode_b_inspected)
        self._inspect_worker.error_occurred.connect(self._on_inspect_error)
        self._inspect_worker.start()

    def _on_inspect_error(self, msg: str) -> None:
        self.append_log(f"[error] {msg}")
        self.mode_b_summary_label.setText(f"Inspection failed: {msg}")
        QMessageBox.warning(self, "MKV Inspection Failed", msg)

    def _on_mode_b_inspected(self, inspection: MkvInspection) -> None:
        self.current_inspection = inspection
        profile = get_profile(self.profile_combo.currentText())
        triage = triage_tracks(
            inspection.tracks,
            profile=profile,
            keep_signs_and_songs=self.keep_signs_cb.isChecked(),
            is_extra=self.mode_b_extra_cb.isChecked(),
        )
        self.current_tracks = triage.tracks
        self.current_chapters = inspection.chapters

        if self.library_mode_combo.currentText() == "Anime TV" and inspection.duration_ns > MEGA_TITLE_MIN_SECONDS * 1_000_000_000:
            suggested = set(suggest_episode_splits(self.current_chapters))
            for ch in self.current_chapters:
                ch.split_before = ch.chapter_number in suggested

        for w in inspection.warnings:
            self.append_log(f"[warn] {w}")

        dur_str = format_ns(inspection.duration_ns)
        drift_note = f"  |  Review flagged: {'; '.join(triage.drift_reasons)}" if triage.drift_detected else "  |  Track auto-triage clean."
        self.mode_b_summary_label.setText(
            f"Loaded {Path(inspection.file_path).name} — Runtime {dur_str}, "
            f"{len(inspection.tracks)} tracks, {len(inspection.chapters)} chapters{drift_note}"
        )
        self._populate_tracks_table()
        self._refresh_chapter_table()
        self._update_output_preview()

    # ------------------------------------------------------------------ Track & Chapter Tables

    def _reapply_track_triage(self) -> None:
        if self.current_inspection is None:
            return
        profile = get_profile(self.profile_combo.currentText())
        source_tracks = self.current_tracks if self._review_active else self.current_inspection.tracks
        triage = triage_tracks(
            source_tracks,
            profile=profile,
            keep_signs_and_songs=self.keep_signs_cb.isChecked(),
            is_extra=self.mode_b_extra_cb.isChecked() if not self._review_active else False,
        )
        self.current_tracks = triage.tracks
        self._populate_tracks_table()

    def _populate_tracks_table(self) -> None:
        self._updating_tables = True
        try:
            self.tracks_table.setRowCount(len(self.current_tracks))
            for row, tr in enumerate(self.current_tracks):
                keep_item = QTableWidgetItem()
                keep_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                keep_item.setCheckState(Qt.CheckState.Checked if tr.keep else Qt.CheckState.Unchecked)
                self.tracks_table.setItem(row, 0, keep_item)

                for col, text in (
                    (1, str(tr.track_id)),
                    (2, tr.track_type),
                    (3, tr.language),
                    (4, tr.codec),
                    (5, tr.stats_display()),
                    (6, tr.role_label),
                ):
                    it = QTableWidgetItem(text)
                    it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    self.tracks_table.setItem(row, col, it)

                name_item = QTableWidgetItem(tr.track_name)
                name_item.setFlags(Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.tracks_table.setItem(row, 7, name_item)

                def_item = QTableWidgetItem()
                if tr.track_type in ("audio", "subtitles"):
                    def_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    def_item.setCheckState(Qt.CheckState.Checked if tr.default_track else Qt.CheckState.Unchecked)
                else:
                    def_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    def_item.setText("Yes" if tr.default_track else "No")
                self.tracks_table.setItem(row, 8, def_item)

                forced_item = QTableWidgetItem()
                if tr.track_type == "subtitles":
                    forced_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    forced_item.setCheckState(Qt.CheckState.Checked if tr.forced_track else Qt.CheckState.Unchecked)
                else:
                    forced_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    forced_item.setText("—")
                self.tracks_table.setItem(row, 9, forced_item)

            self.tracks_table.resizeColumnsToContents()
            self.tracks_table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        finally:
            self._updating_tables = False

    def _on_track_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_tables:
            return
        row = item.row()
        if row < 0 or row >= len(self.current_tracks):
            return
        tr = self.current_tracks[row]
        col = item.column()
        if col == 0:
            tr.keep = item.checkState() == Qt.CheckState.Checked
        elif col == 7:
            tr.track_name = item.text()
        elif col == 8 and tr.track_type in ("audio", "subtitles"):
            checked = item.checkState() == Qt.CheckState.Checked
            tr.default_track = checked
            if checked:
                self._updating_tables = True
                try:
                    for other_row, other in enumerate(self.current_tracks):
                        if other_row != row and other.track_type == tr.track_type and other.default_track:
                            other.default_track = False
                            if oi := self.tracks_table.item(other_row, 8):
                                oi.setCheckState(Qt.CheckState.Unchecked)
                finally:
                    self._updating_tables = False
        elif col == 9 and tr.track_type == "subtitles":
            tr.forced_track = item.checkState() == Qt.CheckState.Checked

    def _move_track_row(self, delta: int) -> None:
        row = self.tracks_table.currentRow()
        if row < 0:
            return
        target = row + delta
        if target < 0 or target >= len(self.current_tracks):
            return
        self.current_tracks[row], self.current_tracks[target] = self.current_tracks[target], self.current_tracks[row]
        self._populate_tracks_table()
        self.tracks_table.selectRow(target)

    def _refresh_chapter_table(self) -> None:
        self._updating_tables = True
        try:
            series = self.series_edit.text().strip() or "Untitled"
            season = self.season_spin.value()
            start_ep = self._review_target_episode if self._review_active else self.start_ep_spin.value()
            rows = compute_chapter_rows(self.current_chapters, series, season, start_ep)
            self.chapters_table.setRowCount(len(rows))
            for r_idx, r in enumerate(rows):
                split_item = QTableWidgetItem()
                if r_idx == 0:
                    split_item.setFlags(Qt.ItemFlag.ItemIsSelectable)
                    split_item.setText("Start")
                else:
                    split_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    split_item.setCheckState(Qt.CheckState.Checked if r.split_before else Qt.CheckState.Unchecked)
                self.chapters_table.setItem(r_idx, 0, split_item)
                self.chapters_table.setItem(r_idx, 1, QTableWidgetItem(str(r.chapter_number)))
                self.chapters_table.setItem(r_idx, 2, QTableWidgetItem(r.start_str))
                self.chapters_table.setItem(r_idx, 3, QTableWidgetItem(r.duration_str))
                self.chapters_table.setItem(r_idx, 4, QTableWidgetItem(r.cumulative_str))
                self.chapters_table.setItem(r_idx, 5, QTableWidgetItem(r.episode_label))
                self.chapters_table.setItem(r_idx, 6, QTableWidgetItem(r.name))
            self.chapters_table.resizeColumnsToContents()
            self.chapters_table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        finally:
            self._updating_tables = False
        self._update_output_preview()

    def _on_chapter_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_tables or item.column() != 0:
            return
        row = item.row()
        if row <= 0 or row >= len(self.current_chapters):
            return
        self.current_chapters[row].split_before = item.checkState() == Qt.CheckState.Checked
        self._refresh_chapter_table()

    def _suggest_splits(self) -> None:
        if not self.current_chapters:
            return
        suggested = set(suggest_episode_splits(self.current_chapters))
        for idx, ch in enumerate(self.current_chapters):
            ch.split_before = (idx > 0) and (ch.chapter_number in suggested)
        self._refresh_chapter_table()

    def _clear_splits(self) -> None:
        for ch in self.current_chapters:
            ch.split_before = False
        self._refresh_chapter_table()

    # ------------------------------------------------------------------ Enqueue Rip / Mode B & Review Pause

    def _start_pipeline(self) -> None:
        if not self._ensure_mkvmerge_exists():
            return

        if self.pcm_to_flac_cb.isChecked():
            if not self.config.ffmpeg_path or not Path(self.config.ffmpeg_path).is_file():
                QMessageBox.warning(
                    self,
                    "ffmpeg.exe Not Configured",
                    "PCM -> FLAC is enabled, but ffmpeg.exe was not found.\nOpen Settings to configure ffmpeg.exe or uncheck PCM -> FLAC.",
                )
                return

        self._save_ui_prefs()
        profile = get_profile(self.profile_combo.currentText())
        lib_mode = self.library_mode_combo.currentText()
        series = self.series_edit.text().strip()
        season = self.season_spin.value()
        start_ep = self.start_ep_spin.value()
        movie_year = self.movie_year_edit.text().strip()
        imdb_id = extract_imdb_id(self.imdb_edit.text())
        main_out_dir, extras_out_dir = self._current_output_dirs()

        if self.mode_tabs.currentIndex() == 0:
            # Mode A: Enqueue Optical Drive Rip Batch
            if not self._ensure_makemkv_exists():
                return
            disc_spec = str(self.drive_combo.currentData() or "disc:0")
            if self.queue_manager.is_drive_busy(disc_spec):
                QMessageBox.warning(self, "Drive Busy", f"{disc_spec} is already ripping. Choose another drive.")
                return

            checked_titles = [t for t in self.disc_titles if t.title_id in self.title_checked_ids]
            if not checked_titles:
                QMessageBox.warning(self, "No Titles Selected", "Check at least one disc title to rip.")
                return

            has_non_extras = any(self._get_title_role(t) != "Extra" for t in checked_titles)
            if has_non_extras and not series:
                QMessageBox.warning(self, "Title Required", "Please enter a Series/Movie Title before queueing.")
                self.series_edit.setFocus()
                return

            jobs: list[ModeAJob] = []
            ep_cursor = start_ep
            for t in checked_titles:
                role = self._get_title_role(t)
                jobs.append(
                    ModeAJob(
                        title=t,
                        assigned_start_episode=ep_cursor,
                        role=role,
                        extra_type=self.title_extra_types.get(t.title_id, "Featurettes"),
                        extra_name=self.title_extra_names.get(t.title_id, f"Extra Title {t.title_id}"),
                    )
                )
                if role == "Episode":
                    ep_cursor += 1

            # Track highest queued episode for auto-continue when next disc is scanned
            if lib_mode == "Anime TV" and series and ep_cursor > start_ep:
                key = (series.lower(), season)
                self.queued_max_episodes[key] = max(self.queued_max_episodes.get(key, 0), ep_cursor - 1)

            device_path = ""
            for drv in self.discovered_drives:
                if drv.spec == disc_spec:
                    device_path = drv.device_path
                    break

            batch = DiscRipBatch(
                batch_id=f"batch_{int(time.time())}_{disc_spec.replace(':', '_')}",
                disc_spec=disc_spec,
                device_path=device_path,
                makemkv_exe=self.config.makemkv_path,
                mkvmerge_exe=self.config.mkvmerge_path,
                ffmpeg_exe=self.config.ffmpeg_path,
                makemkv_profile_path=self.config.makemkv_profile_path,
                staging_dir=Path(self.config.staging_dir),
                auto_eject=self.auto_eject_cb.isChecked(),
                library_mode=lib_mode,
                media_server=self.config.media_server_format,
                series_title=series or "Untitled",
                season=season,
                movie_year=movie_year,
                imdb_id=imdb_id,
                episode_titles=dict(self.episode_titles),
                main_output_dir=main_out_dir,
                extras_output_dir=extras_out_dir,
                profile=profile,
                keep_signs_and_songs=self.keep_signs_cb.isChecked(),
                force_manual_review=self.manual_review_cb.isChecked(),
                pause_chapters_on_multi=self.pause_chapters_cb.isChecked(),
                convert_pcm_to_flac=self.pcm_to_flac_cb.isChecked(),
                jobs=jobs,
            )
            self.queue_manager.enqueue_disc_batch(batch)
            self.append_log(f"[queue] Started rip on {disc_spec} ({len(jobs)} title(s)) -> {main_out_dir}")
            self.status_label.setText(f"Queued {len(jobs)} title(s) on {disc_spec}. You can now scan/queue another drive!")
        else:
            # Mode B: Enqueue Existing MKV directly into PostProcessQueueWorker
            if self.current_inspection is None or not Path(self.current_inspection.file_path).is_file():
                QMessageBox.warning(self, "No MKV Loaded", "Load an existing .mkv file in Mode B first.")
                return
            if not any(t.keep for t in self.current_tracks):
                QMessageBox.warning(self, "No Tracks Kept", "Keep at least one track before muxing.")
                return

            is_extra = self.mode_b_extra_cb.isChecked()
            if not is_extra and not series:
                QMessageBox.warning(self, "Title Required", "Please enter a Series/Movie Title before queueing.")
                self.series_edit.setFocus()
                return

            splits = [ch.chapter_number for idx, ch in enumerate(self.current_chapters) if idx > 0 and ch.split_before]
            role = "Extra" if is_extra else ("Feature Film" if lib_mode == "Movie" else ("Multi-Episode" if splits else "Episode"))
            src = Path(self.current_inspection.file_path)
            item = PostProcessItem(
                item_id=f"modeb_{int(time.time())}",
                batch_id=f"modeb_{int(time.time())}",
                mode="mkv",
                source_mkv=src,
                staging_dir_to_clean=None,  # NEVER delete Mode B source file
                title_label=src.name,
                role=role,
                extra_type=self.mode_b_extra_type_combo.currentText(),
                extra_name=self.mode_b_extra_name_edit.text().strip() or src.stem,
                library_mode=lib_mode,
                media_server=self.config.media_server_format,
                series_title=series or "Untitled",
                season=season,
                assigned_start_episode=start_ep,
                movie_year=movie_year,
                imdb_id=imdb_id,
                episode_titles=dict(self.episode_titles),
                main_output_dir=main_out_dir,
                extras_output_dir=extras_out_dir,
                profile=profile,
                keep_signs_and_songs=self.keep_signs_cb.isChecked(),
                force_manual_review=self.manual_review_cb.isChecked(),
                pause_chapters_on_multi=False,
                convert_pcm_to_flac=self.pcm_to_flac_cb.isChecked(),
                mkvmerge_exe=self.config.mkvmerge_path,
                ffmpeg_exe=self.config.ffmpeg_path,
                pre_tracks=list(self.current_tracks),
                pre_all_tracks=list(self.current_inspection.tracks),
                pre_duration_ns=self.current_inspection.duration_ns,
                pre_splits=splits,
            )
            self.queue_manager.enqueue_mode_b(item)
            self.append_log(f"[queue] Enqueued Mode B MKV: {src.name} -> {main_out_dir}")
            self.status_label.setText(f"Queued {src.name} for post-processing.")

    def _on_review_requested(
        self,
        inspection: MkvInspection,
        tracks: list[TrackInfo],
        suggested_splits: list[int],
        reasons: list[str],
        title_label: str,
        target_episode: int,
    ) -> None:
        self._review_active = True
        self._review_target_episode = target_episode
        self.current_inspection = inspection
        self.current_tracks = tracks
        self.current_chapters = inspection.chapters

        split_set = set(suggested_splits)
        for idx, ch in enumerate(self.current_chapters):
            ch.split_before = (idx > 0) and (ch.chapter_number in split_set)

        self._populate_tracks_table()
        self._refresh_chapter_table()

        reason_text = " • ".join(reasons)
        self.review_banner_label.setText(
            f"Review Required for {title_label} (starting S{self.season_spin.value():02d}E{target_episode:02d}): {reason_text}"
        )
        self.review_banner.setVisible(True)
        self._refresh_drives_status_strip()
        self.raise_()
        self.activateWindow()

    def _on_approve_review(self) -> None:
        if not self._review_active:
            return
        if not any(t.keep for t in self.current_tracks):
            QMessageBox.warning(self, "No Tracks Kept", "Please keep at least one track before continuing.")
            return
        splits = [ch.chapter_number for idx, ch in enumerate(self.current_chapters) if idx > 0 and ch.split_before]
        self.review_banner.setVisible(False)
        self._review_active = False
        self.queue_manager.submit_review(list(self.current_tracks), splits)

    def _on_skip_review(self) -> None:
        if not self._review_active:
            return
        self.review_banner.setVisible(False)
        self._review_active = False
        self.queue_manager.skip_current_review()
