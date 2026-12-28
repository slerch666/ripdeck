"""PySide6 GUI for RipDeck v3.2 (Multi-Drive Rip + Compress Video + Live Jobs + Multi-Library)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
import shutil
import sys
import threading
import time
from typing import Optional
import urllib.parse
import webbrowser

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QDragEnterEvent, QDropEvent, QFont, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QApplication,
    QCheckBox,
    QColorDialog,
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
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from config_manager import (
    AUDIO_MODES,
    AUDIO_QUALITY_OPTIONS,
    AppConfig,
    BUILTIN_PROFILES,
    COMMON_LANGUAGES,
    BackupSnapshot,
    ConfigManager,
    ISO_639_2_LANGUAGES,
    LIBRARY_KINDS,
    LIBRARY_MODES,
    LibraryDestination,
    MEDIA_SERVER_FORMATS,
    METADATA_PROVIDERS,
    ManualAudioSubOverride,
    PLEX_EXTRA_TYPES,
    PreRipPreflightResult,
    ProfileManager,
    PublisherProfile,
    SUBTITLE_MODES,
    TITLE_STRATEGIES,
    available_tv_providers,
    check_library_path,
    compute_settings_fingerprint,
    create_settings_backup,
    detect_ffmpeg_path,
    detect_handbrake_path,
    detect_makemkv_path,
    detect_mkvmerge_path,
    detect_system_language,
    export_settings_backup,
    extended_catalog_languages,
    find_orphaned_staged_rips,
    get_profile,
    init_file_logger,
    language_display_name,
    list_settings_backups,
    neutral_default_tv_shows_root,
    normalize_language_code,
    resolve_language_input,
    resolve_tool_executable_path,
    restore_settings_backup,
    run_prerip_preflight,
    run_with_timeout,
)

_IS_WINDOWS = sys.platform == "win32"
_MAKEMKV_EXE_LABEL = "makemkvcon64.exe" if _IS_WINDOWS else "makemkvcon"
_MKVMERGE_EXE_LABEL = "mkvmerge.exe" if _IS_WINDOWS else "mkvmerge"
_FFMPEG_EXE_LABEL = "ffmpeg.exe" if _IS_WINDOWS else "ffmpeg"
_HANDBRAKE_EXE_LABEL = "HandBrakeCLI.exe" if _IS_WINDOWS else "HandBrakeCLI"
from handbrake_backend import (
    BUILTIN_COMPRESSION_PRESETS,
    COMPRESSION_AUDIO_MODES,
    COMPRESSION_ENCODERS,
    CUSTOM_JSON_PRESET_KEY,
    CUSTOM_JSON_PRESET_LABEL,
    detect_available_hw_encoders,
    detect_handbrake_gui_presets_json,
    get_compression_preset,
    parse_handbrake_preset_json,
)
from makemkv_backend import (
    DiscTitle,
    EPISODE_MAX_SECONDS,
    EPISODE_MIN_SECONDS,
    MEGA_TITLE_MIN_SECONDS,
    OpticalDrive,
    discover_disc_playlist_splits,
    select_recommended_titles,
)
from metadata_backend import (
    EpisodeOverlapReport,
    MovieSearchResult,
    QueuedEpisodeRange,
    ShowSearchResult,
    are_placeholder_episode_titles,
    detect_episode_overlap,
    detect_next_episode_number,
    extract_imdb_id,
    parse_disc_label,
    parse_pasted_episode_list,
    series_titles_match,
)
from mkvmerge_backend import (
    ChapterInfo,
    JoinTrackPair,
    MkvInspection,
    TrackInfo,
    analyze_playlist_splits,
    auto_match_join_tracks,
    build_merged_chapters,
    combine_splits_with_trim,
    compute_chapter_rows,
    detect_existing_extra_numbers,
    detect_next_extra_number,
    format_episode_filename,
    format_extra_relative_path,
    format_movie_folder_and_filename,
    format_ns,
    generate_chapter_split_pattern,
    has_kept_pcm_audio,
    is_auto_extra_name,
    parse_split_chapter_list,
    read_split_sidecar,
    resolve_movie_output_dir,
    resolve_splits_from_sidecar,
    resolve_tv_output_dirs,
    sanitize_filename,
    suggest_episode_splits,
    tracks_codec_compatible,
    triage_tracks,
    validate_join_mappings,
)
from network_helper import (
    generate_linux_mount_snippets,
    map_windows_drive,
)
from pipeline_worker import (
    DiscInfoWorker,
    DiscRipBatch,
    DriveScanWorker,
    EncodeJob,
    EncodeOutcome,
    MetadataLookupWorker,
    MkvInspectWorker,
    ModeAJob,
    MultiMkvInspectWorker,
    PostProcessItem,
    QueueManager,
    TitleOutcome,
    read_staging_job_meta,
)
from renamer_backend import (
    RenamePlanItem,
    VIDEO_EXTENSIONS,
    collect_video_files,
    compute_rename_plan,
    detect_episode_from_filename,
    execute_rename_plan,
    guess_series_and_season,
    undo_rename_batch,
)
from theme_manager import (
    ACCENT_PRESETS,
    THEME_MODES,
    apply_theme,
    contrast_text_color,
    detect_os_is_light,
    normalize_hex_color,
    resolve_accent_hex,
)


def _safe_is_file(path_str: str) -> bool:
    if not path_str or not path_str.strip():
        return False
    try:
        return Path(path_str.strip()).is_file()
    except OSError:
        return False


def _pair(label_text: str, widget: QWidget, expand_widget: bool = False) -> tuple[QLabel, QWidget]:
    """Create a tight label + widget horizontal container with fixed-width label and optional field stretch."""
    w = QWidget()
    w.setObjectName("pairWrap")
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(8)
    lbl = QLabel(label_text)
    lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
    h.addWidget(lbl, 0)
    if expand_widget:
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, widget.sizePolicy().verticalPolicy())
        h.addWidget(widget, 1)
    else:
        h.addWidget(widget, 0)
    return lbl, w


def _vsep() -> QFrame:
    """Create a subtle 1px vertical divider for grouping controls inside a toolbar or row."""
    sep = QFrame()
    sep.setObjectName("vSep")
    sep.setFrameShape(QFrame.Shape.NoFrame)
    sep.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
    sep.setFixedWidth(1)
    return sep


def _hsep() -> QFrame:
    """Create a subtle 1px horizontal divider between input groups and action rows."""
    sep = QFrame()
    sep.setObjectName("hSep")
    sep.setFrameShape(QFrame.Shape.NoFrame)
    sep.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    sep.setFixedHeight(1)
    return sep


def _cluster_tag(text: str) -> QLabel:
    """Create a compact muted label for naming a logical cluster of controls."""
    lbl = QLabel(text)
    lbl.setObjectName("clusterTag")
    lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
    return lbl


def _set_form_row_visible(form: QFormLayout, field: QWidget, visible: bool) -> None:
    """Show or hide both a QFormLayout field widget and its paired label so no orphan labels remain."""
    lbl = form.labelForField(field)
    if lbl is not None:
        lbl.setVisible(visible)
    field.setVisible(visible)


def _set_style_role(widget: QWidget, role_name: str) -> None:
    """Assign a semantic QSS objectName and re-polish immediately so theme rules update live."""
    widget.setObjectName(role_name)
    st = widget.style()
    if st is not None:
        st.unpolish(widget)
        st.polish(widget)


def apply_dark_theme(app: QApplication) -> None:
    """Apply default Dark / Ocean Blue theme via theme_manager."""
    apply_theme(app, "Dark", "Ocean Blue")


@dataclass
class DriveScanState:
    """Cached Tab 1 disc scan & naming state per optical drive (disc:0, disc:1, ...)."""

    disc_spec: str
    disc_name: str = ""
    titles: list[DiscTitle] = field(default_factory=list)
    checked_ids: set[int] = field(default_factory=set)
    roles: dict[int, str] = field(default_factory=dict)
    extra_types: dict[int, str] = field(default_factory=dict)
    extra_names: dict[int, str] = field(default_factory=dict)
    compress_ids: set[int] = field(default_factory=set)
    series_title: str = ""
    season: int = 1
    start_ep: int = 1
    start_extra: int = 1
    start_extra_manual: bool = False
    movie_year: str = ""
    imdb_id: str = ""
    episode_titles: dict[int, str] = field(default_factory=dict)
    output_override: str = ""
    library_mode: str = "Anime TV"
    profile_name: str = "General TV — Dual Audio"
    pause_chapters: bool = True
    badge_text: str = ""
    manual_audio_sub_enabled: bool = False
    manual_audio_sub_override: Optional[ManualAudioSubOverride] = None


class DriveProgressCard(QFrame):
    """Compact per-drive rip progress card displayed inside the auto-growing 2-column footer grid."""

    cancel_requested = Signal(str)

    def __init__(self, disc_spec: str, parent=None) -> None:
        super().__init__(parent)
        self.disc_spec = disc_spec
        self.setObjectName("driveCard")
        self.setMaximumHeight(36)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 3, 6, 3)
        layout.setSpacing(8)

        self.title_label = QLabel(disc_spec)
        self.title_label.setMinimumWidth(115)
        self.title_label.setMaximumWidth(210)
        layout.addWidget(self.title_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(15)
        self.progress_bar.setMinimumWidth(95)
        self.progress_bar.setMaximumWidth(150)
        layout.addWidget(self.progress_bar)

        self.status_label = QLabel("Starting...")
        self.status_label.setObjectName("mutedText")
        layout.addWidget(self.status_label, 1)

        self.cancel_btn = QToolButton()
        self.cancel_btn.setText("✕")
        self.cancel_btn.setObjectName("driveCancelBtn")
        self.cancel_btn.setToolTip(f"Cancel active rip on {disc_spec}")
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)
        layout.addWidget(self.cancel_btn)

    def _on_cancel_clicked(self) -> None:
        self.cancel_btn.setEnabled(False)
        self.status_label.setText("Cancelling...")
        self.cancel_requested.emit(self.disc_spec)

    def update_status(self, title_text: str, pct: int, status_text: str) -> None:
        self.title_label.setText(title_text)
        self.progress_bar.setValue(max(0, min(100, pct)))
        self.status_label.setText(status_text)


# ------------------------------------------------------------------ Reusable Track & Chapter Widgets


class TrackTriageWidget(QGroupBox):
    """Reusable Track Triage table + reordering/re-triage controls (isolated per tab)."""

    retriage_requested = Signal()
    tracks_changed = Signal()

    def __init__(self, title: str = "Track Triage (Audio & Subtitles)", parent=None) -> None:
        super().__init__(title, parent)
        self._tracks: list[TrackInfo] = []
        self._updating = False

        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        self.table = QTableWidget(0, 10)
        self.table.setHorizontalHeaderLabels(
            ["Keep", "ID", "Type", "Lang", "Codec", "Frames / Bytes", "Role", "Track Name", "Default", "Forced"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.itemChanged.connect(self._on_item_changed)
        tth = self.table.horizontalHeader()
        for col_idx, width in enumerate((42, 34, 52, 46, 90, 92, 64, 108, 56, 54)):
            tth.setSectionResizeMode(col_idx, QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(col_idx, width)
        tth.setStretchLastSection(False)
        self.table.setMinimumWidth(0)
        self.table.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        layout.addWidget(self.table, 1)

        btns = QHBoxLayout()
        self.up_btn = QPushButton("Move Track Up")
        self.up_btn.clicked.connect(lambda: self._move_row(-1))
        self.down_btn = QPushButton("Move Track Down")
        self.down_btn.clicked.connect(lambda: self._move_row(1))
        self.retriage_btn = QPushButton("Re-Apply Profile Triage")
        self.retriage_btn.clicked.connect(self.retriage_requested.emit)
        btns.addWidget(self.up_btn)
        btns.addWidget(self.down_btn)
        btns.addWidget(self.retriage_btn)
        btns.addStretch(1)
        layout.addLayout(btns)

    def set_tracks(self, tracks: list[TrackInfo]) -> None:
        self._tracks = list(tracks)
        self._populate()
        self.tracks_changed.emit()

    def tracks(self) -> list[TrackInfo]:
        return list(self._tracks)

    def clear(self) -> None:
        self.set_tracks([])

    def _populate(self) -> None:
        self._updating = True
        try:
            self.table.setRowCount(len(self._tracks))
            for row, tr in enumerate(self._tracks):
                keep_item = QTableWidgetItem()
                keep_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                keep_item.setCheckState(Qt.CheckState.Checked if tr.keep else Qt.CheckState.Unchecked)
                self.table.setItem(row, 0, keep_item)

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
                    self.table.setItem(row, col, it)

                name_item = QTableWidgetItem(tr.track_name)
                name_item.setFlags(Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(row, 7, name_item)

                def_item = QTableWidgetItem()
                if tr.track_type in ("audio", "subtitles"):
                    def_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    def_item.setCheckState(Qt.CheckState.Checked if tr.default_track else Qt.CheckState.Unchecked)
                else:
                    def_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    def_item.setText("Yes" if tr.default_track else "No")
                self.table.setItem(row, 8, def_item)

                forced_item = QTableWidgetItem()
                if tr.track_type == "subtitles":
                    forced_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    forced_item.setCheckState(Qt.CheckState.Checked if tr.forced_track else Qt.CheckState.Unchecked)
                else:
                    forced_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    forced_item.setText("—")
                self.table.setItem(row, 9, forced_item)

            self._populate_done_no_resize = True
        finally:
            self._updating = False

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating:
            return
        row = item.row()
        if row < 0 or row >= len(self._tracks):
            return
        tr = self._tracks[row]
        col = item.column()
        if col == 0:
            tr.keep = item.checkState() == Qt.CheckState.Checked
        elif col == 7:
            tr.track_name = item.text()
        elif col == 8 and tr.track_type in ("audio", "subtitles"):
            checked = item.checkState() == Qt.CheckState.Checked
            tr.default_track = checked
            if checked:
                self._updating = True
                try:
                    for other_row, other in enumerate(self._tracks):
                        if other_row != row and other.track_type == tr.track_type and other.default_track:
                            other.default_track = False
                            if oi := self.table.item(other_row, 8):
                                oi.setCheckState(Qt.CheckState.Unchecked)
                finally:
                    self._updating = False
        elif col == 9 and tr.track_type == "subtitles":
            tr.forced_track = item.checkState() == Qt.CheckState.Checked
        self.tracks_changed.emit()

    def _move_row(self, delta: int) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        target = row + delta
        if target < 0 or target >= len(self._tracks):
            return
        self._tracks[row], self._tracks[target] = self._tracks[target], self._tracks[row]
        self._populate()
        self.table.selectRow(target)
        self.tracks_changed.emit()


class ChapterMapperWidget(QGroupBox):
    """Reusable Chapter-to-Episode Mapper with DP Suggest Splits, SD-on-BD Pattern Generator, and Split List input."""

    splits_changed = Signal()

    def __init__(self, title: str = "Chapter-to-Episode Mapper", parent=None) -> None:
        super().__init__(title, parent)
        self._chapters: list[ChapterInfo] = []
        self._series_title = "Untitled"
        self._season = 1
        self._start_episode = 1
        self._updating = False

        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Split Before", "Ch #", "Start", "Duration", "Cumulative", "Episode", "Chapter Name"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.itemChanged.connect(self._on_item_changed)
        chh = self.table.horizontalHeader()
        for col_idx, width in enumerate((86, 44, 64, 70, 76, 80, 160)):
            chh.setSectionResizeMode(col_idx, QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(col_idx, width)
        chh.setStretchLastSection(True)
        self.table.setMinimumWidth(0)
        self.table.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        layout.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.suggest_btn = QPushButton("Suggest Splits (~24 min)")
        self.suggest_btn.clicked.connect(self.suggest_splits)
        self.clear_btn = QPushButton("Clear Splits")
        self.clear_btn.setToolTip("Clear all chapter split points (single file output)")
        self.clear_btn.clicked.connect(self.clear_splits)
        btn_row.addWidget(self.suggest_btn)
        btn_row.addWidget(self.clear_btn)
        btn_row.addWidget(_vsep())

        self.trim_end_cb = QCheckBox("Trim End From Ch:")
        self.trim_end_cb.setToolTip("Discard the chosen chapter through the end of the file (e.g. trailing credits/recap blip).")
        self.trim_end_cb.toggled.connect(self._on_trim_end_toggled)
        btn_row.addWidget(self.trim_end_cb)

        self.trim_end_spin = QSpinBox()
        self.trim_end_spin.setRange(2, 9999)
        self.trim_end_spin.setValue(2)
        self.trim_end_spin.setEnabled(False)
        self.trim_end_spin.valueChanged.connect(self._on_trim_end_value_changed)
        btn_row.addWidget(self.trim_end_spin)

        btn_row.addStretch(1)

        self.advanced_splits_btn = QPushButton("Pattern / Manual Splits ▸")
        self.advanced_splits_btn.setCheckable(True)
        self.advanced_splits_btn.setToolTip("Show or hide SD-on-BD pattern generator, manual split list, and playlist import.")
        self.advanced_splits_btn.toggled.connect(self._on_advanced_splits_toggled)
        btn_row.addWidget(self.advanced_splits_btn)

        self.help_btn = QToolButton()
        self.help_btn.setText("?")
        self.help_btn.setToolTip("Explain chapter splitting and Trim End From Ch")
        self.help_btn.clicked.connect(self._show_chapter_help)
        btn_row.addWidget(self.help_btn)
        layout.addLayout(btn_row)

        self.advanced_splits_frame = QFrame()
        self.advanced_splits_frame.setObjectName("pairWrap")
        self.advanced_splits_frame.setVisible(False)
        pat_row = QHBoxLayout(self.advanced_splits_frame)
        pat_row.setContentsMargins(0, 2, 0, 0)
        pat_row.setSpacing(8)
        self.pattern_start_spin = QSpinBox()
        self.pattern_start_spin.setRange(2, 9999)
        self.pattern_start_spin.setValue(6)
        _, p_start_box = _pair("Pattern Start Ch:", self.pattern_start_spin)
        pat_row.addWidget(p_start_box)

        self.pattern_step_spin = QSpinBox()
        self.pattern_step_spin.setRange(1, 500)
        self.pattern_step_spin.setValue(5)
        _, p_step_box = _pair("Every:", self.pattern_step_spin)
        pat_row.addWidget(p_step_box)

        self.apply_pattern_btn = QPushButton("Apply Pattern")
        self.apply_pattern_btn.clicked.connect(self._apply_pattern)
        pat_row.addWidget(self.apply_pattern_btn)
        pat_row.addWidget(_vsep())

        self.splits_edit = QLineEdit()
        self.splits_edit.setPlaceholderText("e.g. 6, 11, 16, 21...")
        self.splits_edit.returnPressed.connect(self._apply_splits_text)
        _, p_splits_box = _pair("Splits:", self.splits_edit)
        pat_row.addWidget(p_splits_box, 1)

        self.apply_splits_btn = QPushButton("Apply")
        self.apply_splits_btn.clicked.connect(self._apply_splits_text)
        pat_row.addWidget(self.apply_splits_btn)

        self.import_splits_btn = QPushButton("Import Splits...")
        self.import_splits_btn.setToolTip(
            "Load chapter split points from a RipDeck split sidecar (.ripdeck_splits.json), job_meta.json, or Blu-ray .mpls playlist."
        )
        self.import_splits_btn.clicked.connect(self._import_splits_file)
        pat_row.addWidget(self.import_splits_btn)
        layout.addWidget(self.advanced_splits_frame)

    def set_chapters(
        self,
        chapters: list[ChapterInfo],
        series_title: str = "Untitled",
        season: int = 1,
        start_episode: int = 1,
    ) -> None:
        self._chapters = list(chapters)
        self._series_title = series_title or "Untitled"
        self._season = max(1, season)
        self._start_episode = max(0, start_episode)
        self.trim_end_cb.blockSignals(True)
        self.trim_end_spin.blockSignals(True)
        self.trim_end_cb.setChecked(False)
        self.trim_end_spin.setEnabled(False)
        max_ch = max(2, len(self._chapters))
        self.trim_end_spin.setRange(2, max_ch)
        self.trim_end_spin.setValue(max_ch)
        self.trim_end_cb.blockSignals(False)
        self.trim_end_spin.blockSignals(False)
        auto_expand = len(self._chapters) >= 12
        self.advanced_splits_btn.blockSignals(True)
        self.advanced_splits_btn.setChecked(auto_expand)
        self.advanced_splits_btn.blockSignals(False)
        self._on_advanced_splits_toggled(auto_expand)
        self._refresh()

    def _on_advanced_splits_toggled(self, checked: bool) -> None:
        self.advanced_splits_frame.setVisible(checked)
        self.advanced_splits_btn.setText(
            "Pattern / Manual Splits ▾" if checked else "Pattern / Manual Splits ▸"
        )

    def update_naming(self, series_title: str, season: int, start_episode: int) -> None:
        self._series_title = series_title or "Untitled"
        self._season = max(1, season)
        self._start_episode = max(0, start_episode)
        self._refresh()

    def clear(self) -> None:
        self.set_chapters([])

    def trim_end_chapter(self) -> Optional[int]:
        if not self.trim_end_cb.isChecked() or len(self._chapters) < 2:
            return None
        val = self.trim_end_spin.value()
        return val if val >= 2 else None

    def _on_trim_end_toggled(self, checked: bool) -> None:
        self.trim_end_spin.setEnabled(checked and len(self._chapters) >= 2)
        self._refresh()
        self.splits_changed.emit()

    def _on_trim_end_value_changed(self, _val: int) -> None:
        if self.trim_end_cb.isChecked():
            self._refresh()
            self.splits_changed.emit()

    def _show_chapter_help(self) -> None:
        QMessageBox.information(
            self,
            "Chapter Splitter & Trim Help",
            "<b>Split Before:</b> Check a chapter row (or use Pattern / Splits box) to start a new episode file right before that chapter.<br><br>"
            "<b>Trim End From Ch:</b> Check this to cut away trailing chapters (such as a leftover credit blip or next-disc promo) starting at the chosen chapter number through the end of the file. Trimmed chapters are muxed out and discarded automatically instead of creating an extra episode file.",
        )

    def split_chapters(self) -> list[int]:
        trim_ch = self.trim_end_chapter()
        return [
            ch.chapter_number
            for idx, ch in enumerate(self._chapters)
            if idx > 0 and ch.split_before and (trim_ch is None or ch.chapter_number < trim_ch)
        ]

    def set_split_chapters(self, split_nums: list[int]) -> None:
        split_set = set(split_nums)
        for idx, ch in enumerate(self._chapters):
            ch.split_before = (idx > 0) and (ch.chapter_number in split_set)
        self._refresh()
        self.splits_changed.emit()

    def suggest_splits(self) -> None:
        if not self._chapters:
            return
        self.set_split_chapters(suggest_episode_splits(self._chapters))

    def clear_splits(self) -> None:
        self.set_split_chapters([])

    def _apply_pattern(self) -> None:
        if not self._chapters:
            return
        pattern = generate_chapter_split_pattern(
            total_chapters=len(self._chapters),
            start_chapter=self.pattern_start_spin.value(),
            step=self.pattern_step_spin.value(),
        )
        self.set_split_chapters(pattern)

    def _apply_splits_text(self) -> None:
        if not self._chapters:
            return
        parsed = parse_split_chapter_list(self.splits_edit.text(), len(self._chapters))
        self.set_split_chapters(parsed)

    def _import_splits_file(self) -> None:
        if len(self._chapters) < 2:
            QMessageBox.information(
                self,
                "No Chapters to Split",
                "Load an MKV with at least 2 chapters before importing split boundaries.",
            )
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Chapter Splits or Blu-ray Playlist",
            "",
            "RipDeck Splits / BD Playlist (*.json *.mpls);;All Files (*.*)",
        )
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() == ".mpls":
            disc = discover_disc_playlist_splits(p.parent, p.name)
            res = analyze_playlist_splits(
                self._chapters,
                playitem_durations_ns=disc.playitem_durations_ns or None,
                is_multi_title=True,
            )
            if res.splits:
                self.set_split_chapters(res.splits)
                return
            msg = "\n".join(res.audit_reasons) if res.audit_reasons else (disc.notes or "No episode splits matched in .mpls file.")
            QMessageBox.warning(self, "Playlist Split Import", msg)
            return

        sidecar = read_split_sidecar(p)
        if sidecar is None:
            QMessageBox.warning(
                self,
                "Invalid Split File",
                f"No RipDeck playlist timings or saved split chapters were found in:\n{p}",
            )
            return
        splits, note = resolve_splits_from_sidecar(self._chapters, sidecar)
        if splits:
            self.set_split_chapters(splits)
        else:
            QMessageBox.warning(self, "Split Import Did Not Match", note)

    def _refresh(self) -> None:
        self._updating = True
        try:
            trim_ch = self.trim_end_chapter()
            rows = compute_chapter_rows(
                self._chapters,
                self._series_title,
                self._season,
                self._start_episode,
                trim_end_chapter=trim_ch,
            )
            self.table.setRowCount(len(rows))
            for r_idx, r in enumerate(rows):
                is_trimmed = trim_ch is not None and r.chapter_number >= trim_ch
                split_item = QTableWidgetItem()
                if r_idx == 0:
                    split_item.setFlags(Qt.ItemFlag.ItemIsSelectable)
                    split_item.setText("Start")
                elif is_trimmed:
                    split_item.setFlags(Qt.ItemFlag.ItemIsSelectable)
                    split_item.setText("Trim")
                else:
                    split_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    split_item.setCheckState(Qt.CheckState.Checked if r.split_before else Qt.CheckState.Unchecked)
                self.table.setItem(r_idx, 0, split_item)

                row_items = [
                    QTableWidgetItem(str(r.chapter_number)),
                    QTableWidgetItem(r.start_str),
                    QTableWidgetItem(r.duration_str),
                    QTableWidgetItem(r.cumulative_str),
                    QTableWidgetItem(r.episode_label),
                    QTableWidgetItem(r.name),
                ]
                for c_idx, cell_item in enumerate(row_items, start=1):
                    if is_trimmed:
                        cell_item.setForeground(QColor("#94a3b8"))
                    self.table.setItem(r_idx, c_idx, cell_item)

            pass

            active = [str(c) for c in self.split_chapters()]
            self.splits_edit.blockSignals(True)
            self.splits_edit.setText(", ".join(active))
            self.splits_edit.blockSignals(False)
        finally:
            self._updating = False

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating or item.column() != 0:
            return
        row = item.row()
        if row <= 0 or row >= len(self._chapters):
            return
        self._chapters[row].split_before = item.checkState() == Qt.CheckState.Checked
        self._refresh()
        self.splits_changed.emit()


# ------------------------------------------------------------------ Dialogs


class DropZoneWidget(QFrame):
    """Drag-and-drop target for selecting an existing .mkv file in Mode B."""

    file_dropped = Signal(str)
    files_dropped = Signal(list)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("dropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(48)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(12)

        self.info_label = QLabel("Drag and drop an existing .mkv file here (or 2+ MKVs to join), or click Browse...")
        self.info_label.setWordWrap(True)
        _set_style_role(self.info_label, "dropZoneLabel")

        self.browse_btn = QPushButton("Browse MKV...")
        self.browse_btn.clicked.connect(self._browse_file)

        layout.addWidget(self.info_label, 1)
        layout.addWidget(self.browse_btn)

    def set_selected_file(self, file_path: str) -> None:
        if file_path:
            self.info_label.setText(f"Loaded MKV: {file_path}")
            _set_style_role(self.info_label, "dropZoneLabelActive")
        else:
            self.info_label.setText("Drag and drop an existing .mkv file here (or 2+ MKVs to join), or click Browse...")
            _set_style_role(self.info_label, "dropZoneLabel")

    def _browse_file(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Existing MKV File(s)",
            "",
            "Matroska Video (*.mkv);;All Files (*.*)",
        )
        if len(paths) >= 2:
            self.files_dropped.emit(sorted(paths))
        elif len(paths) == 1:
            self.file_dropped.emit(paths[0])

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile().lower().endswith(".mkv"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        files: list[str] = []
        seen: set[str] = set()
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local.lower().endswith(".mkv") and Path(local).is_file():
                norm = str(Path(local))
                if norm not in seen:
                    seen.add(norm)
                    files.append(norm)
        if len(files) >= 2:
            self.files_dropped.emit(sorted(files))
            event.acceptProposedAction()
            return
        if len(files) == 1:
            self.file_dropped.emit(files[0])
            event.acceptProposedAction()
            return
        event.ignore()


class JoinPartsInputWidget(QGroupBox):
    """Ordered list of 2+ MKV parts for seamless multi-disc movie joining."""

    add_files_requested = Signal(list)
    reorder_requested = Signal(int, int)
    remove_requested = Signal(int)
    clear_requested = Signal()
    options_changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__("Parts to Join (In Playback Order — Disc 1, Disc 2, ...)", parent)
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Part", "File", "Runtime", "Tracks / Chapters"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setMaximumHeight(130)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)
        self.add_btn = QPushButton("Add Part(s)...")
        self.add_btn.clicked.connect(self._browse_parts)
        self.up_btn = QPushButton("Move Up")
        self.up_btn.clicked.connect(self._move_up)
        self.down_btn = QPushButton("Move Down")
        self.down_btn.clicked.connect(self._move_down)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.clicked.connect(self._remove_selected)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self.clear_requested.emit)
        ctrl_row.addWidget(self.add_btn)
        ctrl_row.addWidget(self.up_btn)
        ctrl_row.addWidget(self.down_btn)
        ctrl_row.addWidget(self.remove_btn)
        ctrl_row.addWidget(self.clear_btn)
        ctrl_row.addStretch(1)

        self.clean_chapters_cb = QCheckBox("Clean && renumber chapters across parts (trim <5s dummy end chapters)")
        self.clean_chapters_cb.setChecked(True)
        self.clean_chapters_cb.setToolTip(
            "Drops <5s dummy end chapters before the disc break, shifts Part 2+ chapter timestamps, "
            "and renumbers generic Chapter 01..NN entries seamlessly."
        )
        self.clean_chapters_cb.toggled.connect(lambda _c: self.options_changed.emit())
        ctrl_row.addWidget(self.clean_chapters_cb)
        layout.addLayout(ctrl_row)

        note = QLabel("Drag & drop .mkv files here in order. Source MKVs are never deleted — verify the joined movie before removing originals.")
        note.setObjectName("mutedSmall")
        note.setWordWrap(True)
        layout.addWidget(note)

    def set_inspections(self, inspections: list[MkvInspection], select_row: int = -1) -> None:
        self.table.setRowCount(len(inspections))
        for row, insp in enumerate(inspections):
            p = Path(insp.file_path)
            part_it = QTableWidgetItem(f"Part {row + 1}")
            part_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            file_it = QTableWidgetItem(p.name)
            file_it.setToolTip(str(p))
            file_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            dur_it = QTableWidgetItem(format_ns(insp.duration_ns))
            dur_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            info_it = QTableWidgetItem(f"{len(insp.tracks)} tracks / {len(insp.chapters)} ch")
            info_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(row, 0, part_it)
            self.table.setItem(row, 1, file_it)
            self.table.setItem(row, 2, dur_it)
            self.table.setItem(row, 3, info_it)
        if 0 <= select_row < len(inspections):
            self.table.selectRow(select_row)

    def _browse_parts(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select MKV Parts to Join",
            "",
            "Matroska Video (*.mkv);;All Files (*.*)",
        )
        if paths:
            self.add_files_requested.emit(paths)

    def _move_up(self) -> None:
        row = self.table.currentRow()
        if row > 0:
            self.reorder_requested.emit(row, row - 1)

    def _move_down(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < self.table.rowCount() - 1:
            self.reorder_requested.emit(row, row + 1)

    def _remove_selected(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.remove_requested.emit(row)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile().lower().endswith(".mkv"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        files: list[str] = []
        seen: set[str] = set()
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local.lower().endswith(".mkv") and Path(local).is_file():
                norm = str(Path(local))
                if norm not in seen:
                    seen.add(norm)
                    files.append(norm)
        if files:
            self.add_files_requested.emit(sorted(files))
            event.acceptProposedAction()
            return
        event.ignore()


class JoinTrackAlignmentWidget(QGroupBox):
    """Displays and lets the user adjust 1-to-1 track pairing across joined MKV parts."""

    auto_match_requested = Signal()
    mapping_changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__("Track Alignment Across Parts (Part 1 <-> Part 2+)", parent)
        self._inspections: list[MkvInspection] = []
        self._pairs: list[JoinTrackPair] = []
        self._clean_chapters: bool = True
        self._updating = False

        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Part 1 Track", "Part 2 Match", "Status"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumWidth(0)
        self.table.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        layout.addWidget(self.table, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        self.auto_match_btn = QPushButton("Auto-Match Tracks")
        self.auto_match_btn.clicked.connect(self.auto_match_requested.emit)
        bottom.addWidget(self.auto_match_btn)

        self.status_label = QLabel("Add 2 or more MKV parts above to inspect and align tracks across discs.")
        _set_style_role(self.status_label, "mutedText")
        self.status_label.setWordWrap(True)
        bottom.addWidget(self.status_label, 1)
        layout.addLayout(bottom)

    @staticmethod
    def _format_track_label(tr: TrackInfo, include_stats: bool = False) -> str:
        extras: list[str] = []
        if tr.audio_channels is not None:
            extras.append(f"{tr.audio_channels}ch")
        if tr.pixel_dimensions:
            extras.append(tr.pixel_dimensions)
        if tr.role_label:
            extras.append(tr.role_label)
        elif tr.track_name.strip():
            extras.append(tr.track_name.strip())
        elif tr.source_forced:
            extras.append("Forced")
        if include_stats:
            extras.append(tr.stats_display())
        extra_str = f" ({', '.join(extras)})" if extras else ""
        return f"#{tr.track_id} {tr.track_type} | {tr.language} | {tr.codec}{extra_str}"

    def clear(self) -> None:
        self._inspections = []
        self._pairs = []
        self.table.setRowCount(0)
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Part 1 Track", "Part 2 Match", "Status"])
        self.status_label.setText("Add 2 or more MKV parts above to inspect and align tracks across discs.")
        _set_style_role(self.status_label, "mutedText")

    def set_data(
        self,
        inspections: list[MkvInspection],
        pairs: list[JoinTrackPair],
        clean_chapters: bool = True,
    ) -> None:
        self._inspections = list(inspections)
        self._pairs = list(pairs)
        self._clean_chapters = clean_chapters
        self._populate()

    def sync_part1_tracks(self, part1_tracks: list[TrackInfo], clean_chapters: bool = True) -> None:
        self._clean_chapters = clean_chapters
        existing_by_id = {p.part1_track.track_id: p.part_track_ids for p in self._pairs}
        new_pairs: list[JoinTrackPair] = []
        for tr in part1_tracks:
            prev_map = existing_by_id.get(tr.track_id, {})
            new_pairs.append(JoinTrackPair(part1_track=tr, part_track_ids=dict(prev_map)))
        self._pairs = new_pairs
        self._populate()

    def current_pairs(self) -> list[JoinTrackPair]:
        return list(self._pairs)

    def validation_state(self) -> tuple[list[str], list[str]]:
        return validate_join_mappings(self._inspections, self._pairs)

    def _populate(self) -> None:
        self._updating = True
        try:
            num_parts = max(2, len(self._inspections))
            headers = ["Part 1 Track"] + [f"Part {i + 1} Match" for i in range(1, num_parts)] + ["Status"]
            self.table.setColumnCount(len(headers))
            self.table.setHorizontalHeaderLabels(headers)
            hdr = self.table.horizontalHeader()
            for c_idx in range(len(headers) - 1):
                hdr.setSectionResizeMode(c_idx, QHeaderView.ResizeMode.Stretch)
            hdr.setSectionResizeMode(len(headers) - 1, QHeaderView.ResizeMode.ResizeToContents)

            kept_pairs = [p for p in self._pairs if p.part1_track.keep]
            self.table.setRowCount(len(kept_pairs))

            for row, pair in enumerate(kept_pairs):
                p1_tr = pair.part1_track
                p1_item = QTableWidgetItem(self._format_track_label(p1_tr))
                p1_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                p1_item.setToolTip(self._format_track_label(p1_tr, include_stats=True))
                self.table.setItem(row, 0, p1_item)

                for p_idx in range(1, num_parts):
                    combo = QComboBox()
                    combo.addItem("(None — Part 1 only)", None)
                    if p_idx < len(self._inspections):
                        candidates = [
                            tr for tr in self._inspections[p_idx].tracks if tr.track_type == p1_tr.track_type
                        ]
                        for cand in candidates:
                            combo.addItem(self._format_track_label(cand, include_stats=True), cand.track_id)
                        target_tid = pair.part_track_ids.get(p_idx)
                        match_idx = combo.findData(target_tid) if target_tid is not None else 0
                        combo.setCurrentIndex(match_idx if match_idx >= 0 else 0)
                    else:
                        combo.setEnabled(False)
                    combo.currentIndexChanged.connect(
                        lambda _i, pr=pair, pidx=p_idx, cb=combo: self._on_combo_changed(pr, pidx, cb)
                    )
                    self.table.setCellWidget(row, p_idx, combo)

                status_item = QTableWidgetItem("")
                status_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(row, len(headers) - 1, status_item)

            self._refresh_status_indicators()
        finally:
            self._updating = False

    def _on_combo_changed(self, pair: JoinTrackPair, part_idx: int, combo: QComboBox) -> None:
        if self._updating:
            return
        pair.part_track_ids[part_idx] = combo.currentData()
        self._refresh_status_indicators()
        self.mapping_changed.emit()

    def _refresh_status_indicators(self) -> None:
        kept_pairs = [p for p in self._pairs if p.part1_track.keep]
        num_parts = max(2, len(self._inspections))
        status_col = num_parts

        if len(self._inspections) < 2:
            for row in range(len(kept_pairs)):
                if it := self.table.item(row, status_col):
                    it.setText("Need 2+ parts")
            self.status_label.setText("Add 2 or more MKV parts above to inspect and align tracks across discs.")
            _set_style_role(self.status_label, "mutedText")
            return

        part_maps = [{tr.track_id: tr for tr in insp.tracks} for insp in self._inspections]
        used_per_part: list[dict[int, int]] = [{} for _ in range(len(self._inspections))]
        for pair in kept_pairs:
            for p_idx in range(1, len(self._inspections)):
                tid = pair.part_track_ids.get(p_idx)
                if tid is not None:
                    used_per_part[p_idx][tid] = used_per_part[p_idx].get(tid, 0) + 1

        for row, pair in enumerate(kept_pairs):
            p1_tr = pair.part1_track
            row_msgs: list[str] = []
            row_err = False
            row_warn = False
            for p_idx in range(1, len(self._inspections)):
                tid = pair.part_track_ids.get(p_idx)
                if tid is None:
                    row_warn = True
                    row_msgs.append(f"P{p_idx + 1}: None")
                    continue
                if used_per_part[p_idx].get(tid, 0) > 1:
                    row_err = True
                    row_msgs.append(f"P{p_idx + 1}: Duplicate #{tid}")
                    continue
                if p_idx > 1 and pair.part_track_ids.get(p_idx - 1) is None:
                    row_err = True
                    row_msgs.append(f"P{p_idx + 1}: Skipped P{p_idx}")
                    continue
                target_tr = part_maps[p_idx].get(tid)
                if target_tr is None:
                    row_err = True
                    row_msgs.append(f"P{p_idx + 1}: Missing")
                elif not tracks_codec_compatible(p1_tr, target_tr):
                    row_err = True
                    row_msgs.append(f"P{p_idx + 1}: Codec mismatch")
                elif p1_tr.track_type == "video" and p1_tr.pixel_dimensions and target_tr.pixel_dimensions and p1_tr.pixel_dimensions != target_tr.pixel_dimensions:
                    row_err = True
                    row_msgs.append(f"P{p_idx + 1}: Res mismatch")
                elif p1_tr.track_type == "audio" and p1_tr.audio_channels is not None and target_tr.audio_channels is not None and p1_tr.audio_channels != target_tr.audio_channels:
                    row_err = True
                    row_msgs.append(f"P{p_idx + 1}: {p1_tr.audio_channels}ch!={target_tr.audio_channels}ch")
                elif (
                    p1_tr.track_type == "audio"
                    and p1_tr.audio_sampling_frequency is not None
                    and target_tr.audio_sampling_frequency is not None
                    and p1_tr.audio_sampling_frequency != target_tr.audio_sampling_frequency
                ):
                    row_err = True
                    row_msgs.append(f"P{p_idx + 1}: {p1_tr.audio_sampling_frequency}Hz!={target_tr.audio_sampling_frequency}Hz")
                elif p1_tr.language != target_tr.language:
                    row_warn = True
                    row_msgs.append(f"P{p_idx + 1}: {p1_tr.language}->{target_tr.language}")

            if it := self.table.item(row, status_col):
                if row_err:
                    it.setText("ERR: " + "; ".join(row_msgs))
                elif row_warn:
                    it.setText("WARN: " + "; ".join(row_msgs))
                else:
                    it.setText("Matched")

        errors, warnings = validate_join_mappings(self._inspections, self._pairs)
        total_dur_ns = sum(i.duration_ns for i in self._inspections)
        ch_hint = ""
        if self._clean_chapters and any(i.chapters for i in self._inspections) and not any(i.chapters_estimated for i in self._inspections):
            merged_ch = build_merged_chapters(self._inspections, trim_short_end_chapters=True)
            trim_txt = f" (trimmed {', '.join(merged_ch.trimmed_notes)})" if merged_ch.trimmed_notes else ""
            ch_hint = f" | {len(merged_ch.chapters)} chapters{trim_txt}"
        else:
            raw_ch_count = sum(len(i.chapters) for i in self._inspections)
            ch_hint = f" | {raw_ch_count} raw chapters"

        base_summary = f"Combined runtime {format_ns(total_dur_ns)}{ch_hint}."
        if errors:
            self.status_label.setText(f"{base_summary}  ERROR: {' | '.join(errors)}")
            _set_style_role(self.status_label, "errorText")
        elif warnings:
            self.status_label.setText(f"{base_summary}  Note: {' | '.join(warnings)}")
            _set_style_role(self.status_label, "warningBanner")
        else:
            self.status_label.setText(f"{base_summary}  All kept tracks paired cleanly.")
            _set_style_role(self.status_label, "successText")


class MultiMkvDropZone(QFrame):
    """Drag-and-drop target accepting multiple .mkv files or folders (recursively)."""

    files_dropped = Signal(list)

    def __init__(
        self,
        parent=None,
        *,
        extensions: frozenset[str] = frozenset({".mkv"}),
        prompt_text: str = "Drag and drop one or more .mkv files (or folders) here to add them to the compression list.",
    ) -> None:
        super().__init__(parent)
        self._extensions = extensions
        self.setObjectName("dropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(58)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(10)

        self.info_label = QLabel(prompt_text)
        self.info_label.setWordWrap(True)
        _set_style_role(self.info_label, "dropZoneLabel")
        layout.addWidget(self.info_label, 1)

    def _collect_files(self, paths: list[str]) -> list[str]:
        found: list[str] = []
        seen: set[str] = set()
        for raw in paths:
            p = Path(raw)
            try:
                if p.is_file() and not p.name.startswith("._") and p.suffix.lower() in self._extensions:
                    norm = str(p.resolve())
                    if norm.lower() not in seen:
                        seen.add(norm.lower())
                        found.append(str(p))
                elif p.is_dir():
                    for child in sorted(p.rglob("*"), key=lambda x: str(x).lower()):
                        if child.is_file() and not child.name.startswith("._") and child.suffix.lower() in self._extensions:
                            norm = str(child.resolve())
                            if norm.lower() not in seen:
                                seen.add(norm.lower())
                                found.append(str(child))
            except OSError:
                continue
        return found

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                local = url.toLocalFile()
                p = Path(local)
                try:
                    if p.is_dir() or (p.is_file() and p.suffix.lower() in self._extensions):
                        event.acceptProposedAction()
                        return
                except OSError:
                    continue
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = [url.toLocalFile() for url in event.mimeData().urls() if url.toLocalFile()]
        matched = self._collect_files(urls)
        if matched:
            self.files_dropped.emit(matched)
            event.acceptProposedAction()
            return
        event.ignore()


class LanguagePickerWidget(QWidget):
    """User-friendly language dropdown with validated 'Other language...' ISO-639-2 type-in."""

    language_changed = Signal(str)

    def __init__(self, allow_none: bool = False, default_code: str = "eng", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("pairWrap")
        self.allow_none = allow_none

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.combo = QComboBox()
        if allow_none:
            self.combo.addItem("(None)", "")
        for name, code in COMMON_LANGUAGES:
            self.combo.addItem(f"{name} ({code})", code)
        ext_langs = extended_catalog_languages()
        if ext_langs:
            self.combo.insertSeparator(self.combo.count())
            for name, code in ext_langs:
                self.combo.addItem(f"{name} ({code})", code)
        self.combo.insertSeparator(self.combo.count())
        self.combo.addItem("Other language...", "__other__")
        layout.addWidget(self.combo)

        self.other_edit = QLineEdit()
        self.other_edit.setPlaceholderText("Type language or ISO code (e.g. Swedish, sv, swe)")
        self.other_edit.setMinimumWidth(190)
        self.other_edit.setVisible(False)
        layout.addWidget(self.other_edit, 1)

        self.valid_badge = QLabel("")
        self.valid_badge.setVisible(False)
        layout.addWidget(self.valid_badge)

        self.combo.currentIndexChanged.connect(self._on_combo_changed)
        self.other_edit.textChanged.connect(self._on_other_changed)
        self.set_code(default_code)

    def _on_combo_changed(self) -> None:
        is_other = str(self.combo.currentData() or "") == "__other__"
        self.other_edit.setVisible(is_other)
        self.valid_badge.setVisible(is_other)
        if is_other:
            self._validate_other()
        self.language_changed.emit(self.selected_code())

    def _on_other_changed(self) -> None:
        self._validate_other()
        self.language_changed.emit(self.selected_code())

    def _validate_other(self) -> Optional[tuple[str, str]]:
        raw = self.other_edit.text().strip()
        if not raw:
            self.valid_badge.setText("Enter language/code")
            _set_style_role(self.valid_badge, "mutedText")
            return None
        resolved = resolve_language_input(raw)
        if resolved:
            self.valid_badge.setText(f"✓ {resolved[0]} ({resolved[1]})")
            _set_style_role(self.valid_badge, "successText")
            return resolved
        self.valid_badge.setText("Unknown language/ISO code")
        _set_style_role(self.valid_badge, "errorText")
        return None

    def set_code(self, iso_code: str) -> None:
        cleaned = (iso_code or "").strip().lower()
        self.combo.blockSignals(True)
        self.other_edit.blockSignals(True)
        try:
            if not cleaned and self.allow_none:
                self.combo.setCurrentIndex(0)
                self.other_edit.clear()
                self.other_edit.setVisible(False)
                self.valid_badge.setVisible(False)
                return

            idx = self.combo.findData(cleaned)
            if idx >= 0:
                self.combo.setCurrentIndex(idx)
                self.other_edit.clear()
                self.other_edit.setVisible(False)
                self.valid_badge.setVisible(False)
            else:
                other_idx = self.combo.findData("__other__")
                if other_idx >= 0:
                    self.combo.setCurrentIndex(other_idx)
                self.other_edit.setText(cleaned)
                self.other_edit.setVisible(True)
                self.valid_badge.setVisible(True)
                self._validate_other()
        finally:
            self.combo.blockSignals(False)
            self.other_edit.blockSignals(False)

    def is_valid(self) -> bool:
        data = str(self.combo.currentData() or "")
        if data != "__other__":
            return True
        return resolve_language_input(self.other_edit.text()) is not None

    def selected_code(self) -> str:
        data = str(self.combo.currentData() or "")
        if data != "__other__":
            return data
        resolved = resolve_language_input(self.other_edit.text())
        if resolved:
            return resolved[1]
        return self.other_edit.text().strip().lower()[:3]

    def selected_display_name(self) -> str:
        code = self.selected_code()
        return language_display_name(code)


class LanguageMultiPickerWidget(QWidget):
    """100% clickable multi-language picker with disc-language checkboxes, + Add Language dropdown, and independent Default."""

    selection_changed = Signal()

    def __init__(self, kind: str = "subtitles", parent=None) -> None:
        super().__init__(parent)
        self.kind = kind  # "audio" | "subtitles"
        self._disc_langs: list[str] = []
        self._extra_langs: list[str] = []
        self._selected: set[str] = set()
        self._default_lang: str = "" if kind == "subtitles" else "__auto__"
        self._checkboxes: dict[str, QCheckBox] = {}
        self._display_order: list[str] = []
        self._updating: bool = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)
        keep_label = "Keep All Non-Commentary" if kind == "audio" else "Keep All Languages"
        self.keep_all_cb = QCheckBox(keep_label)
        self.keep_all_cb.setToolTip(
            "Keep every non-commentary audio track regardless of language."
            if kind == "audio"
            else "Keep subtitles in every language (subject to Forced and CC checkboxes below)."
        )
        self.keep_all_cb.toggled.connect(self._on_keep_all_toggled)
        top_row.addWidget(self.keep_all_cb)
        top_row.addStretch(1)

        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setToolTip("Uncheck all selected languages.")
        self.clear_btn.clicked.connect(self._on_clear_clicked)
        top_row.addWidget(self.clear_btn)
        outer.addLayout(top_row)

        self.grid_scroll = QScrollArea()
        self.grid_scroll.setWidgetResizable(True)
        self.grid_scroll.setMinimumHeight(44)
        self.grid_scroll.setMaximumHeight(86)
        self.grid_scroll.setFrameShape(QFrame.Shape.StyledPanel)
        self.grid_host = QWidget()
        self.grid_host.setObjectName("scrollContent")
        self.grid_layout = QGridLayout(self.grid_host)
        self.grid_layout.setContentsMargins(4, 4, 4, 4)
        self.grid_layout.setHorizontalSpacing(8)
        self.grid_layout.setVerticalSpacing(3)
        self.grid_scroll.setWidget(self.grid_host)
        outer.addWidget(self.grid_scroll)

        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(8)

        self.add_lang_combo = QComboBox()
        self.add_lang_combo.setMinimumWidth(145)
        self.add_lang_combo.addItem("+ Add Language...", "")
        for name, code in COMMON_LANGUAGES:
            self.add_lang_combo.addItem(f"{name} ({code})", code)
        ext_langs = extended_catalog_languages()
        if ext_langs:
            self.add_lang_combo.insertSeparator(self.add_lang_combo.count())
            for name, code in ext_langs:
                self.add_lang_combo.addItem(f"{name} ({code})", code)
        self.add_lang_combo.activated.connect(self._on_add_lang_activated)
        self.add_lang_combo.setToolTip("Pick any language from the full ISO-639-2 catalog to add and check it immediately.")
        bottom_row.addWidget(self.add_lang_combo)

        bottom_row.addWidget(QLabel("Default:"))
        self.default_combo = QComboBox()
        self.default_combo.setMinimumWidth(155)
        self.default_combo.currentIndexChanged.connect(self._on_default_changed)
        bottom_row.addWidget(self.default_combo, 1)
        outer.addLayout(bottom_row)

        self._rebuild_grid()
        self._refresh_default_combo()

    def _ordered_grid_langs(self) -> list[str]:
        ordered: list[str] = []
        seen: set[str] = set()

        def _add(code: str) -> None:
            norm = normalize_language_code(code)
            if norm and norm not in seen:
                seen.add(norm)
                ordered.append(norm)

        for c in self._disc_langs:
            _add(c)
        for c in self._extra_langs:
            _add(c)
        for c in sorted(self._selected):
            _add(c)
        if not self._disc_langs:
            for c in ("eng", "jpn", "spa", "fre"):
                _add(c)
        return ordered

    def _rebuild_grid(self) -> None:
        while self.grid_layout.count():
            item = self.grid_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._checkboxes.clear()
        self._display_order = self._ordered_grid_langs()
        disc_set = set(self._disc_langs)
        cols = 3
        for idx, code in enumerate(self._display_order):
            label = f"{language_display_name(code)} ({code})"
            if code in disc_set:
                label += " ★"
            cb = QCheckBox(label)
            if code in disc_set:
                cb.setToolTip("Found on scanned disc")
            cb.setChecked(code in self._selected)
            cb.toggled.connect(lambda checked, c=code: self._on_lang_toggled(c, checked))
            self._checkboxes[code] = cb
            self.grid_layout.addWidget(cb, idx // cols, idx % cols)
        self.grid_layout.setRowStretch((len(self._display_order) + cols - 1) // cols, 1)

    def _catalog_default_candidates(self) -> list[str]:
        ordered: list[str] = []
        seen: set[str] = set()

        def _add(code: str) -> None:
            norm = normalize_language_code(code)
            if norm and norm not in seen:
                seen.add(norm)
                ordered.append(norm)

        for c in self._disc_langs:
            _add(c)
        for _, c in COMMON_LANGUAGES:
            _add(c)
        for _, c in extended_catalog_languages():
            _add(c)
        return ordered

    def _refresh_default_combo(self) -> None:
        prev = self._updating
        self._updating = True
        self.default_combo.blockSignals(True)
        try:
            self.default_combo.clear()
            if self.kind == "subtitles":
                self.default_combo.addItem("(None — Off by default)", "")
                fallback = ""
            else:
                self.default_combo.addItem("Auto (First Kept)", "__auto__")
                fallback = "__auto__"

            if self.keep_all_cb.isChecked():
                candidates = self._catalog_default_candidates()
            else:
                candidates = [c for c in self._display_order if c in self._selected]

            for code in candidates:
                self.default_combo.addItem(f"{language_display_name(code)} ({code})", code)

            if self.kind == "audio":
                self.default_combo.addItem("(None — No Default Flag)", "")

            idx = self.default_combo.findData(self._default_lang)
            if idx >= 0:
                self.default_combo.setCurrentIndex(idx)
            else:
                fb_idx = self.default_combo.findData(fallback)
                self.default_combo.setCurrentIndex(max(0, fb_idx))
                self._default_lang = fallback
        finally:
            self.default_combo.blockSignals(False)
            self._updating = prev

    def _sync_enabled_state(self) -> None:
        keep_all = self.keep_all_cb.isChecked()
        self.grid_scroll.setEnabled(not keep_all)
        self.add_lang_combo.setEnabled(not keep_all)
        self.clear_btn.setEnabled(not keep_all)
        self.default_combo.setEnabled(True)

    def _on_keep_all_toggled(self, _checked: bool) -> None:
        if self._updating:
            return
        self._sync_enabled_state()
        self._refresh_default_combo()
        self.selection_changed.emit()

    def _on_lang_toggled(self, code: str, checked: bool) -> None:
        if self._updating:
            return
        if checked:
            self._selected.add(code)
        else:
            self._selected.discard(code)
        self._refresh_default_combo()
        self.selection_changed.emit()

    def _on_clear_clicked(self) -> None:
        if self._updating:
            return
        self._updating = True
        try:
            self._selected.clear()
            self.keep_all_cb.blockSignals(True)
            self.keep_all_cb.setChecked(False)
            self.keep_all_cb.blockSignals(False)
            for cb in self._checkboxes.values():
                cb.blockSignals(True)
                cb.setChecked(False)
                cb.blockSignals(False)
        finally:
            self._updating = False
        self._sync_enabled_state()
        self._refresh_default_combo()
        self.selection_changed.emit()

    def _on_add_lang_activated(self, index: int) -> None:
        code = str(self.add_lang_combo.itemData(index) or "")
        self.add_lang_combo.setCurrentIndex(0)
        if not code:
            return
        self.add_and_check_language(code)

    def _on_default_changed(self) -> None:
        if self._updating:
            return
        self._default_lang = str(self.default_combo.currentData() if self.default_combo.currentData() is not None else "")
        self.selection_changed.emit()

    def add_and_check_language(self, code: str) -> None:
        norm = normalize_language_code(code)
        if not norm:
            return
        if norm not in self._disc_langs and norm not in self._extra_langs:
            self._extra_langs.append(norm)
        self._selected.add(norm)
        self._updating = True
        try:
            self.keep_all_cb.blockSignals(True)
            self.keep_all_cb.setChecked(False)
            self.keep_all_cb.blockSignals(False)
            self._rebuild_grid()
        finally:
            self._updating = False
        self._sync_enabled_state()
        self._refresh_default_combo()
        self.selection_changed.emit()

    def set_disc_languages(self, langs: list[str]) -> None:
        normalized = list(dict.fromkeys(normalize_language_code(c) for c in langs if (c or "").strip()))
        if normalized == self._disc_langs:
            return
        self._disc_langs = normalized
        self._updating = True
        try:
            self._rebuild_grid()
        finally:
            self._updating = False
        self._refresh_default_combo()

    def set_state(self, keep_all: bool, selected_langs: tuple[str, ...], default_lang: str) -> None:
        self._updating = True
        try:
            self.keep_all_cb.blockSignals(True)
            self.keep_all_cb.setChecked(bool(keep_all))
            self.keep_all_cb.blockSignals(False)
            norm_sel = list(dict.fromkeys(normalize_language_code(c) for c in selected_langs if (c or "").strip()))
            self._selected = set(norm_sel)
            for c in norm_sel:
                if c not in self._disc_langs and c not in self._extra_langs:
                    self._extra_langs.append(c)
            self._default_lang = default_lang
            self._rebuild_grid()
        finally:
            self._updating = False
        self._sync_enabled_state()
        self._refresh_default_combo()

    def get_state(self) -> tuple[bool, tuple[str, ...], str]:
        ordered_sel = tuple(c for c in self._display_order if c in self._selected)
        return (self.keep_all_cb.isChecked(), ordered_sel, self._default_lang)


class FirstRunDialog(QDialog):
    """3-step Guided Setup Wizard for OS language detection, media types, CC rules, and template visibility."""

    def __init__(
        self,
        config: AppConfig,
        profile_manager: ProfileManager,
        is_rerun: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("RipDeck — Guided Setup Wizard")
        self.setMinimumSize(760, 560)
        self.config = config
        self.profile_manager = profile_manager
        self.is_rerun = is_rerun
        self._sys_lang_name, self._sys_lang_code = detect_system_language()

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.step_header = QLabel("Step 1 of 3 — Language, Folders & Starter Templates")
        self.step_header.setObjectName("dialogTitle")
        layout.addWidget(self.step_header)

        self.step_subtitle = QLabel(
            "Let's tailor RipDeck to your preferred language and what kind of discs you rip. You can always customize or re-run this wizard in Settings."
        )
        self.step_subtitle.setWordWrap(True)
        self.step_subtitle.setObjectName("mutedText")
        layout.addWidget(self.step_subtitle)

        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)

        # ---- PAGE 0: System Language, Output Folders & Template Visibility ----
        p0 = QWidget()
        p0_layout = QVBoxLayout(p0)
        p0_layout.setSpacing(10)

        lang_group = QGroupBox("1. Your Preferred Spoken & Subtitle Language")
        lg_layout = QVBoxLayout(lang_group)
        lg_layout.setSpacing(6)
        self.use_sys_lang_cb = QCheckBox(
            f"Use detected OS system language ({self._sys_lang_name}) as my default"
        )
        self.use_sys_lang_cb.setChecked(True)
        self.use_sys_lang_cb.toggled.connect(self._on_sys_lang_toggled)
        lg_layout.addWidget(self.use_sys_lang_cb)

        self.lang_override_picker = LanguagePickerWidget(allow_none=False, default_code=self._sys_lang_code)
        _, lang_pair = _pair("Override Language:", self.lang_override_picker, expand_widget=True)
        self.lang_override_row = lang_pair
        self.lang_override_row.setVisible(False)
        lg_layout.addWidget(self.lang_override_row)
        p0_layout.addWidget(lang_group)

        folder_group = QGroupBox("2. Default Library Folders (add custom libraries anytime in Settings)")
        fg = QFormLayout(folder_group)
        fg.setSpacing(8)
        self.tv_edit = QLineEdit(config.anime_tv_root)
        tv_row = QHBoxLayout()
        tv_row.addWidget(self.tv_edit, 1)
        tv_btn = QPushButton("Browse...")
        tv_btn.clicked.connect(lambda: self._browse_dir(self.tv_edit))
        tv_row.addWidget(tv_btn)
        fg.addRow("Anime TV Folder:", tv_row)

        self.tv_shows_edit = QLineEdit(config.tv_shows_root or neutral_default_tv_shows_root())
        tvs_row = QHBoxLayout()
        tvs_row.addWidget(self.tv_shows_edit, 1)
        tvs_btn = QPushButton("Browse...")
        tvs_btn.clicked.connect(lambda: self._browse_dir(self.tv_shows_edit))
        tvs_row.addWidget(tvs_btn)
        fg.addRow("TV Shows Folder:", tvs_row)

        self.movie_edit = QLineEdit(config.movie_root)
        mv_row = QHBoxLayout()
        mv_row.addWidget(self.movie_edit, 1)
        mv_btn = QPushButton("Browse...")
        mv_btn.clicked.connect(lambda: self._browse_dir(self.movie_edit))
        mv_row.addWidget(mv_btn)
        fg.addRow("Movies Folder:", mv_row)
        p0_layout.addWidget(folder_group)

        tmpl_group = QGroupBox("3. Starter Profile Templates")
        tg_layout = QVBoxLayout(tmpl_group)
        self.hide_builtins_cb = QCheckBox(
            "Hide built-in templates in main dropdowns (show only custom profiles I create)"
        )
        self.hide_builtins_cb.setChecked(bool(config.hide_builtin_profiles))
        self.hide_builtins_cb.setToolTip(
            "Built-in templates remain available inside Profiles... to clone anytime, even when hidden from main dropdowns."
        )
        tg_layout.addWidget(self.hide_builtins_cb)
        tmpl_note = QLabel(
            "Tip: Leave unchecked to keep the 6 tested built-in presets in your dropdown as a safety net alongside your custom profiles."
        )
        tmpl_note.setObjectName("mutedSmall")
        tmpl_note.setWordWrap(True)
        tg_layout.addWidget(tmpl_note)
        p0_layout.addWidget(tmpl_group)

        mk_ok = "Found" if _safe_is_file(config.makemkv_path) else "Not detected (configure in Settings)"
        mm_ok = "Found" if _safe_is_file(config.mkvmerge_path) else "Not detected (configure in Settings)"
        ff_ok = "Found" if _safe_is_file(config.ffmpeg_path) else "Optional (not set)"
        tools_lbl = QLabel(f"Detected Tools — MakeMKV: {mk_ok}  |  MKVToolNix: {mm_ok}  |  FFmpeg: {ff_ok}")
        tools_lbl.setObjectName("accentText")
        p0_layout.addWidget(tools_lbl)
        p0_layout.addStretch(1)
        self.pages.addWidget(p0)

        # ---- PAGE 1: Multi-Select Media Preferences ----
        p1 = QWidget()
        p1_outer = QVBoxLayout(p1)
        p1_outer.setContentsMargins(0, 0, 0, 0)
        p1_scroll = QScrollArea()
        p1_scroll.setWidgetResizable(True)
        p1_scroll.setFrameShape(QFrame.Shape.NoFrame)
        p1_inner = QWidget()
        p1_inner.setObjectName("scrollContent")
        p1_layout = QVBoxLayout(p1_inner)
        p1_layout.setSpacing(10)

        p1_intro = QLabel(
            "Check all disc types you plan to rip. A dedicated custom profile will be generated for each checked type (or uncheck all to build manually later)."
        )
        p1_intro.setWordWrap(True)
        p1_intro.setObjectName("mutedText")
        p1_layout.addWidget(p1_intro)

        # A. Episodic Anime
        self.anime_cb = QCheckBox("Episodic Anime (18–35 min episodes or Play-All discs)")
        self.anime_cb.setChecked(True)
        p1_layout.addWidget(self.anime_cb)

        self.anime_panel = QGroupBox("Anime Audio && Subtitle Preferences")
        af = QFormLayout(self.anime_panel)
        af.setSpacing(6)
        self.anime_audio_combo = QComboBox()
        af.addRow("Audio Preference:", self.anime_audio_combo)
        self.anime_sub_combo = QComboBox()
        af.addRow("Subtitle Style:", self.anime_sub_combo)
        self.anime_cc_cb = QCheckBox("Always include Closed Captions (CC / SDH)")
        af.addRow("", self.anime_cc_cb)
        anime_cc_hint = QLabel(
            "Best effort — disc makers don't always label CC reliably. When in doubt, manually check tracks in Review Queue after scanning."
        )
        anime_cc_hint.setObjectName("mutedSmall")
        anime_cc_hint.setWordWrap(True)
        af.addRow("", anime_cc_hint)
        p1_layout.addWidget(self.anime_panel)
        self.anime_cb.toggled.connect(self.anime_panel.setVisible)

        # B. Regular TV Shows
        self.tv_cb = QCheckBox("Regular TV Shows (Live-Action / Western / Broadcast Series)")
        self.tv_cb.setChecked(False)
        p1_layout.addWidget(self.tv_cb)

        self.tv_panel = QGroupBox("Regular TV Audio && Subtitle Preferences")
        self.tv_panel.setVisible(False)
        tf = QFormLayout(self.tv_panel)
        tf.setSpacing(6)
        self.tv_audio_combo = QComboBox()
        self.tv_audio_combo.currentIndexChanged.connect(self._sync_tv_secondary_visibility)
        tf.addRow("Audio Preference:", self.tv_audio_combo)
        self.tv_sec_lang_picker = LanguagePickerWidget(allow_none=False, default_code="spa")
        self.tv_sec_label, self.tv_sec_row = _pair("Secondary Audio Language:", self.tv_sec_lang_picker, expand_widget=True)
        self.tv_sec_row.setVisible(False)
        tf.addRow(self.tv_sec_row)
        self.tv_sub_combo = QComboBox()
        tf.addRow("Subtitles && CC:", self.tv_sub_combo)
        tv_cc_hint = QLabel(
            "Best effort — CC/SDH naming varies by studio. If unsure after a scan, verify track flags in Review Queue."
        )
        tv_cc_hint.setObjectName("mutedSmall")
        tv_cc_hint.setWordWrap(True)
        tf.addRow("", tv_cc_hint)
        p1_layout.addWidget(self.tv_panel)
        self.tv_cb.toggled.connect(self.tv_panel.setVisible)

        # C. Movies
        self.movie_cb = QCheckBox("Movies (Feature Films)")
        self.movie_cb.setChecked(False)
        p1_layout.addWidget(self.movie_cb)

        self.movie_panel = QGroupBox("Movie Audio && Subtitle Preferences")
        self.movie_panel.setVisible(False)
        mf = QFormLayout(self.movie_panel)
        mf.setSpacing(6)
        self.movie_audio_combo = QComboBox()
        self.movie_audio_combo.currentIndexChanged.connect(self._sync_movie_secondary_visibility)
        mf.addRow("Audio Preference:", self.movie_audio_combo)
        self.movie_sec_lang_picker = LanguagePickerWidget(allow_none=False, default_code="jpn")
        _, self.movie_sec_row = _pair("Additional Audio Language:", self.movie_sec_lang_picker, expand_widget=True)
        self.movie_sec_row.setVisible(False)
        mf.addRow(self.movie_sec_row)

        self.movie_reg_subs_cb = QCheckBox("Keep standard subtitles + Forced/Signs in my language")
        self.movie_reg_subs_cb.setChecked(True)
        mf.addRow("Subtitles:", self.movie_reg_subs_cb)

        self.movie_cc_cb = QCheckBox("Always include Closed Captions (CC / SDH — best effort)")
        mf.addRow("", self.movie_cc_cb)

        self.movie_always_lang_subs_cb = QCheckBox("Always keep subtitles in my chosen language even alongside secondary subs")
        self.movie_always_lang_subs_cb.setChecked(True)
        mf.addRow("", self.movie_always_lang_subs_cb)

        self.movie_sub_sec_picker = LanguagePickerWidget(allow_none=True, default_code="")
        _, movie_sub_sec_row = _pair("Also Keep Secondary Subs:", self.movie_sub_sec_picker, expand_widget=True)
        mf.addRow(movie_sub_sec_row)

        movie_cc_hint = QLabel(
            "Best effort — when a Blu-ray omits CC labels, manually confirm subtitle selection in Review Queue after scanning."
        )
        movie_cc_hint.setObjectName("mutedSmall")
        movie_cc_hint.setWordWrap(True)
        mf.addRow("", movie_cc_hint)
        p1_layout.addWidget(self.movie_panel)
        self.movie_cb.toggled.connect(self.movie_panel.setVisible)

        p1_layout.addStretch(1)
        p1_scroll.setWidget(p1_inner)
        p1_outer.addWidget(p1_scroll)
        self.pages.addWidget(p1)

        # ---- PAGE 2: Review Generated Profiles & Pick Startup Default ----
        p2 = QWidget()
        p2_layout = QVBoxLayout(p2)
        p2_layout.setSpacing(10)

        p2_intro = QLabel("Review the custom profile(s) that will be saved to your Profile Builder:")
        p2_intro.setObjectName("mutedText")
        p2_layout.addWidget(p2_intro)

        self.preview_text = QPlainTextEdit()
        self.preview_text.setReadOnly(True)
        p2_layout.addWidget(self.preview_text, 1)

        self.default_choice_combo = QComboBox()
        _, def_pair = _pair("Default Startup Profile:", self.default_choice_combo, expand_widget=True)
        p2_layout.addWidget(def_pair)
        self.pages.addWidget(p2)

        # Bottom wizard navigation
        nav_row = QHBoxLayout()
        self.back_btn = QPushButton("← Back")
        self.back_btn.setEnabled(False)
        self.back_btn.clicked.connect(self._go_back)
        nav_row.addWidget(self.back_btn)
        nav_row.addStretch(1)

        cancel_text = "Cancel" if is_rerun else "Skip Wizard"
        self.skip_btn = QPushButton(cancel_text)
        self.skip_btn.clicked.connect(self.reject)
        nav_row.addWidget(self.skip_btn)

        self.next_btn = QPushButton("Next →")
        self.next_btn.setObjectName("primaryBtn")
        self.next_btn.clicked.connect(self._go_next)
        nav_row.addWidget(self.next_btn)
        layout.addLayout(nav_row)

        self._populate_media_language_labels()

    def _active_lang(self) -> tuple[str, str]:
        if self.use_sys_lang_cb.isChecked():
            return self._sys_lang_name, self._sys_lang_code
        return self.lang_override_picker.selected_display_name(), self.lang_override_picker.selected_code()

    def _on_sys_lang_toggled(self, checked: bool) -> None:
        self.lang_override_row.setVisible(not checked)
        self.lang_override_picker.setEnabled(True)
        if checked:
            self.lang_override_picker.set_code(self._sys_lang_code)

    def _populate_media_language_labels(self) -> None:
        lang_name, lang_code = self._active_lang()

        a_idx = self.anime_audio_combo.currentIndex()
        self.anime_audio_combo.clear()
        self.anime_audio_combo.addItem("Japanese Only (Subbed — Original Audio)", "jpn_only")
        if lang_code != "jpn":
            self.anime_audio_combo.addItem(f"{lang_name} Only (Dubbed)", "user_only")
            self.anime_audio_combo.addItem(f"Dual Audio — Japanese Default + {lang_name}", "dual_jpn")
            self.anime_audio_combo.addItem(f"Dual Audio — {lang_name} Default + Japanese", "dual_user")
        else:
            self.anime_audio_combo.addItem("Dual Audio — Japanese Default + English", "dual_jpn")
        self.anime_audio_combo.setCurrentIndex(min(max(0, a_idx), self.anime_audio_combo.count() - 1))

        s_idx = self.anime_sub_combo.currentIndex()
        self.anime_sub_combo.clear()
        self.anime_sub_combo.addItem(f"Full Subtitles + Signs & Songs ({lang_name})", "anime_subbed")
        self.anime_sub_combo.addItem(f"Signs & Songs Only / Forced ({lang_name} Dubbed)", "anime_dubbed")
        self.anime_sub_combo.addItem(f"Keep All Subtitles in {lang_name} (Non-Forced)", "keep_all_matching")
        self.anime_sub_combo.addItem("Keep All Subtitles (All Languages, Non-Forced)", "keep_all")
        self.anime_sub_combo.setCurrentIndex(min(max(0, s_idx), self.anime_sub_combo.count() - 1))

        t_idx = self.tv_audio_combo.currentIndex()
        self.tv_audio_combo.clear()
        self.tv_audio_combo.addItem(f"{lang_name} Only", "user_only")
        self.tv_audio_combo.addItem(f"{lang_name} Default + Secondary Language", "dual_custom")
        self.tv_audio_combo.addItem(f"Keep All Non-Commentary Audio ({lang_name} Default)", "all_non_commentary")
        self.tv_audio_combo.setCurrentIndex(min(max(0, t_idx), self.tv_audio_combo.count() - 1))
        self._sync_tv_secondary_visibility()

        ts_idx = self.tv_sub_combo.currentIndex()
        self.tv_sub_combo.clear()
        self.tv_sub_combo.addItem(f"Standard Subtitles + Closed Captions (Best Effort)", "std_plus_cc")
        self.tv_sub_combo.addItem("Closed Captions / SDH Only (Best Effort)", "cc_only")
        self.tv_sub_combo.addItem("Standard Subtitles Only (Drop CC)", "std_no_cc")
        self.tv_sub_combo.addItem(f"Keep All {lang_name} Subtitles (Non-Forced)", "keep_all_matching")
        self.tv_sub_combo.addItem("Keep All Subtitles (All Languages, Non-Forced)", "keep_all")
        self.tv_sub_combo.setCurrentIndex(min(max(0, ts_idx), self.tv_sub_combo.count() - 1))

        ma_idx = self.movie_audio_combo.currentIndex()
        self.movie_audio_combo.clear()
        self.movie_audio_combo.addItem(f"{lang_name} Only", "user_only")
        if lang_code != "jpn":
            self.movie_audio_combo.addItem(f"{lang_name} Default + Japanese Audio", "dual_jpn")
        self.movie_audio_combo.addItem(f"{lang_name} Default + Chosen Secondary Language", "dual_custom")
        self.movie_audio_combo.addItem(f"Keep All Non-Commentary Audio ({lang_name} Default)", "all_non_commentary")
        self.movie_audio_combo.setCurrentIndex(min(max(0, ma_idx), self.movie_audio_combo.count() - 1))
        self._sync_movie_secondary_visibility()

    def _sync_tv_secondary_visibility(self) -> None:
        self.tv_sec_row.setVisible(str(self.tv_audio_combo.currentData() or "") == "dual_custom")

    def _sync_movie_secondary_visibility(self) -> None:
        self.movie_sec_row.setVisible(str(self.movie_audio_combo.currentData() or "") == "dual_custom")

    def _build_planned_profiles(self) -> list[PublisherProfile]:
        lang_name, lang_code = self._active_lang()
        planned: list[PublisherProfile] = []

        if self.anime_cb.isChecked():
            a_choice = str(self.anime_audio_combo.currentData() or "jpn_only")
            if a_choice == "jpn_only":
                a_mode, a_p, a_s = "primary_only", "jpn", ""
            elif a_choice == "user_only":
                a_mode, a_p, a_s = "primary_only", lang_code, ""
            elif a_choice == "dual_jpn":
                a_mode, a_p, a_s = "dual", "jpn", (lang_code if lang_code != "jpn" else "eng")
            else:
                a_mode, a_p, a_s = "dual", lang_code, "jpn"
            sub_mode = str(self.anime_sub_combo.currentData() or "anime_subbed")
            planned.append(
                PublisherProfile(
                    name=f"My Anime ({lang_name})",
                    description=f"Guided wizard profile for Episodic Anime ({lang_name}).",
                    built_in=False,
                    title_strategy="episodes_preferred",
                    audio_mode=a_mode,
                    audio_primary_lang=a_p,
                    audio_secondary_lang=a_s,
                    audio_quality="lossless",
                    exclude_commentary=True,
                    subtitle_primary_lang=lang_code,
                    subtitle_secondary_lang="",
                    subtitle_mode=sub_mode,
                    include_closed_captions=self.anime_cc_cb.isChecked(),
                    default_library="Anime TV",
                    pause_chapters_for_mega=True,
                    pause_on_drift=True,
                )
            )

        if self.tv_cb.isChecked():
            t_choice = str(self.tv_audio_combo.currentData() or "user_only")
            if t_choice == "dual_custom":
                t_mode, t_p, t_s = "dual", lang_code, self.tv_sec_lang_picker.selected_code()
            elif t_choice == "all_non_commentary":
                t_mode, t_p, t_s = "all_non_commentary", lang_code, ""
            else:
                t_mode, t_p, t_s = "primary_only", lang_code, ""

            ts_choice = str(self.tv_sub_combo.currentData() or "std_plus_cc")
            if ts_choice == "cc_only":
                ts_mode, ts_cc = "cc_only", True
            elif ts_choice == "std_plus_cc":
                ts_mode, ts_cc = "anime_subbed", True
            elif ts_choice == "keep_all_matching":
                ts_mode, ts_cc = "keep_all_matching", True
            elif ts_choice == "keep_all":
                ts_mode, ts_cc = "keep_all", True
            else:
                ts_mode, ts_cc = "anime_subbed", False

            planned.append(
                PublisherProfile(
                    name=f"My Regular TV ({lang_name})",
                    description=f"Guided wizard profile for Regular TV Shows ({lang_name}).",
                    built_in=False,
                    title_strategy="episodes_preferred",
                    audio_mode=t_mode,
                    audio_primary_lang=t_p,
                    audio_secondary_lang=t_s,
                    audio_quality="lossless",
                    exclude_commentary=True,
                    subtitle_primary_lang=lang_code,
                    subtitle_secondary_lang="",
                    subtitle_mode=ts_mode,
                    include_closed_captions=ts_cc,
                    default_library="TV Shows",
                    pause_chapters_for_mega=True,
                    pause_on_drift=True,
                )
            )

        if self.movie_cb.isChecked():
            m_choice = str(self.movie_audio_combo.currentData() or "user_only")
            if m_choice == "dual_jpn":
                m_mode, m_p, m_s = "dual", lang_code, "jpn"
            elif m_choice == "dual_custom":
                m_mode, m_p, m_s = "dual", lang_code, self.movie_sec_lang_picker.selected_code()
            elif m_choice == "all_non_commentary":
                m_mode, m_p, m_s = "all_non_commentary", lang_code, ""
            else:
                m_mode, m_p, m_s = "primary_only", lang_code, ""

            sub_sec = self.movie_sub_sec_picker.selected_code()
            if self.movie_cc_cb.isChecked() and not self.movie_reg_subs_cb.isChecked():
                m_sub_mode = "cc_only"
            elif self.movie_always_lang_subs_cb.isChecked() and not self.movie_reg_subs_cb.isChecked():
                m_sub_mode = "keep_all_matching"
            else:
                m_sub_mode = "movie_standard"

            planned.append(
                PublisherProfile(
                    name=f"My Movies ({lang_name})",
                    description=f"Guided wizard profile for Movies ({lang_name}).",
                    built_in=False,
                    title_strategy="feature_preferred",
                    audio_mode=m_mode,
                    audio_primary_lang=m_p,
                    audio_secondary_lang=m_s,
                    audio_quality="lossless",
                    exclude_commentary=True,
                    subtitle_primary_lang=lang_code,
                    subtitle_secondary_lang=sub_sec,
                    subtitle_mode=m_sub_mode,
                    keep_secondary_subs_non_forced=bool(sub_sec),
                    include_closed_captions=self.movie_cc_cb.isChecked(),
                    default_library="Movies",
                    pause_chapters_for_mega=False,
                    pause_on_drift=True,
                )
            )
        return planned

    def _refresh_summary_page(self) -> None:
        planned = self._build_planned_profiles()
        self.default_choice_combo.clear()
        if not planned:
            self.preview_text.setPlainText(
                "No media types were checked — no new custom profiles will be created.\n"
                "You can create custom profiles anytime under Profiles..."
            )
            for name in self.profile_manager.visible_profile_names(self.hide_builtins_cb.isChecked()):
                self.default_choice_combo.addItem(name)
        else:
            lines: list[str] = []
            for p in planned:
                lines.append(f"• {p.name}\n  {p.summary_text()}\n")
                self.default_choice_combo.addItem(p.name)
            self.preview_text.setPlainText("\n".join(lines))

    def _sync_nav(self) -> None:
        idx = self.pages.currentIndex()
        titles = (
            "Step 1 of 3 — Language, Folders & Starter Templates",
            "Step 2 of 3 — What Types of Discs Do You Rip?",
            "Step 3 of 3 — Review & Create Your Profiles",
        )
        self.step_header.setText(titles[idx])
        self.back_btn.setEnabled(idx > 0)
        self.next_btn.setText("Finish & Apply" if idx == 2 else "Next →")
        if idx == 2:
            self.next_btn.setObjectName("approveBtn")
        else:
            self.next_btn.setObjectName("primaryBtn")
        st = self.next_btn.style()
        if st is not None:
            st.unpolish(self.next_btn)
            st.polish(self.next_btn)

    def _go_back(self) -> None:
        idx = self.pages.currentIndex()
        if idx > 0:
            self.pages.setCurrentIndex(idx - 1)
            self._sync_nav()

    def _go_next(self) -> None:
        idx = self.pages.currentIndex()
        if idx == 0:
            if not self.use_sys_lang_cb.isChecked() and not self.lang_override_picker.is_valid():
                QMessageBox.warning(self, "Invalid Language", "Please choose a valid language or ISO-639-2 code.")
                return
            self._populate_media_language_labels()
            self.pages.setCurrentIndex(1)
            self._sync_nav()
            return
        if idx == 1:
            if self.tv_cb.isChecked() and str(self.tv_audio_combo.currentData() or "") == "dual_custom" and not self.tv_sec_lang_picker.is_valid():
                QMessageBox.warning(self, "Invalid Language", "Please choose a valid secondary language for Regular TV.")
                return
            if self.movie_cb.isChecked() and str(self.movie_audio_combo.currentData() or "") == "dual_custom" and not self.movie_sec_lang_picker.is_valid():
                QMessageBox.warning(self, "Invalid Language", "Please choose a valid additional language for Movies.")
                return
            if self.movie_cb.isChecked() and not self.movie_sub_sec_picker.is_valid():
                QMessageBox.warning(self, "Invalid Language", "Please choose a valid secondary subtitle language for Movies (or None).")
                return
            self._refresh_summary_page()
            self.pages.setCurrentIndex(2)
            self._sync_nav()
            return
        self.accept()

    def _browse_dir(self, target: QLineEdit) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Output Folder", target.text())
        if path:
            target.setText(path)

    def apply_choices(self) -> AppConfig:
        self.config.anime_tv_root = self.tv_edit.text().strip() or self.config.anime_tv_root
        self.config.tv_shows_root = self.tv_shows_edit.text().strip() or self.config.tv_shows_root
        self.config.movie_root = self.movie_edit.text().strip() or self.config.movie_root
        self.config.sync_libraries_from_legacy_roots()
        self.config.hide_builtin_profiles = self.hide_builtins_cb.isChecked()
        self.config.first_run_completed = True

        planned = self._build_planned_profiles()
        for prof in planned:
            self.profile_manager.save_custom(prof)

        chosen_default = self.default_choice_combo.currentText().strip()
        if chosen_default:
            self.config.default_profile = chosen_default
            self.config.active_profile = chosen_default
        elif planned:
            self.config.default_profile = planned[0].name
            self.config.active_profile = planned[0].name
        return self.config


class BackupRestoreDialog(QDialog):
    """Manage timestamped backups of config.json and profiles.json inside backups/."""

    backup_restored = Signal()

    def __init__(self, base_dir: Path, config_path: Path, profiles_path: Path, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Backup & Restore Settings")
        self.setMinimumSize(640, 420)
        self.base_dir = Path(base_dir)
        self.config_path = Path(config_path)
        self.profiles_path = Path(profiles_path)
        self._snapshots: list[BackupSnapshot] = []

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        hdr = QLabel("Settings && Profile Backups")
        hdr.setObjectName("dialogTitle")
        layout.addWidget(hdr)

        path_lbl = QLabel(f"Snapshots folder: {self.base_dir / 'backups'}")
        path_lbl.setObjectName("mutedSmall")
        path_lbl.setWordWrap(True)
        layout.addWidget(path_lbl)

        self.list_widget = QListWidget()
        layout.addWidget(self.list_widget, 1)

        btn_row = QHBoxLayout()
        create_btn = QPushButton("Create Backup Now")
        create_btn.setObjectName("primaryBtn")
        create_btn.clicked.connect(self._create_backup)
        btn_row.addWidget(create_btn)

        self.restore_btn = QPushButton("Restore Selected Backup")
        self.restore_btn.setObjectName("approveBtn")
        self.restore_btn.clicked.connect(self._restore_selected)
        btn_row.addWidget(self.restore_btn)

        export_btn = QPushButton("Back Up Files to Folder...")
        export_btn.setToolTip("Copy config.json and profiles.json to a chosen folder (e.g. OneDrive, NAS, or USB drive).")
        export_btn.clicked.connect(self._export_to_folder)
        btn_row.addWidget(export_btn)
        btn_row.addStretch(1)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self._reload_list()

    def _reload_list(self) -> None:
        self.list_widget.clear()
        self._snapshots = list_settings_backups(self.base_dir)
        for snap in self._snapshots:
            parts = []
            if snap.has_config:
                parts.append("config")
            if snap.has_profiles:
                parts.append("profiles")
            files_txt = ", ".join(parts) or "empty"
            prof_txt = f"  •  Profile: {snap.active_profile}" if snap.active_profile else ""
            item = QListWidgetItem(f"{snap.timestamp_label}  [{snap.reason}]  ({files_txt}){prof_txt}")
            item.setData(Qt.ItemDataRole.UserRole, str(snap.path))
            self.list_widget.addItem(item)
        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)
        self.restore_btn.setEnabled(bool(self._snapshots))

    def _create_backup(self) -> None:
        snap_path = create_settings_backup(self.base_dir, self.config_path, self.profiles_path, reason="manual")
        self._reload_list()
        QMessageBox.information(self, "Backup Created", f"Saved snapshot:\n{snap_path.name}")

    def _export_to_folder(self) -> None:
        dest = QFileDialog.getExistingDirectory(self, "Choose Folder to Save RipDeck Backup")
        if not dest:
            return
        try:
            out_dir = export_settings_backup(Path(dest), self.config_path, self.profiles_path, reason="manual_export")
            QMessageBox.information(self, "Backup Saved", f"Backed up settings & profiles to:\n{out_dir}")
        except OSError as exc:
            QMessageBox.warning(self, "Backup Failed", f"Could not write backup:\n{exc}")

    def _restore_selected(self) -> None:
        row = self.list_widget.currentRow()
        if row < 0 or row >= len(self._snapshots):
            return
        snap = self._snapshots[row]
        ans = QMessageBox.question(
            self,
            "Restore Backup",
            f"Restore settings and profiles from:\n{snap.timestamp_label} ({snap.reason})?\n\n"
            "Your current config.json and profiles.json will be replaced immediately.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        restore_settings_backup(snap.path, self.config_path, self.profiles_path)
        self.backup_restored.emit()
        QMessageBox.information(self, "Restored", f"Settings restored from {snap.timestamp_label}.")
        self.accept()


class ProfileBuilderDialog(QDialog):
    """Profile manager & builder: view built-in templates, duplicate & customize, edit rules, import/export JSON."""

    profiles_changed = Signal(str)  # emits selected/saved profile name
    hide_builtins_changed = Signal(bool)

    def __init__(
        self,
        profile_manager: ProfileManager,
        active_name: str,
        parent=None,
        hide_builtins: bool = False,
        library_names: Optional[list[str]] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Profile Builder & Manager")
        self.setMinimumSize(940, 640)
        self.profile_manager = profile_manager
        self._current_name = active_name
        self._loading_form = False
        self._library_names = list(library_names or [])

        layout = QHBoxLayout(self)
        layout.setSpacing(12)

        # Left pane: profile list + Duplicate / Delete / Import / Export + Hide Built-ins toggle
        left = QVBoxLayout()
        left.addWidget(QLabel("Available Profiles:"))
        self.profile_list = QListWidget()
        self.profile_list.currentTextChanged.connect(self._on_list_selected)
        left.addWidget(self.profile_list, 1)

        left_btns1 = QHBoxLayout()
        self.dup_btn = QPushButton("Duplicate && Customize")
        self.dup_btn.setObjectName("primaryBtn")
        self.dup_btn.clicked.connect(self._duplicate_selected)
        self.del_btn = QPushButton("Delete Custom")
        self.del_btn.setObjectName("dangerBtn")
        self.del_btn.clicked.connect(self._delete_selected)
        left_btns1.addWidget(self.dup_btn)
        left_btns1.addWidget(self.del_btn)
        left.addLayout(left_btns1)

        left_btns2 = QHBoxLayout()
        self.import_btn = QPushButton("Import JSON...")
        self.import_btn.clicked.connect(self._import_json)
        self.export_btn = QPushButton("Export JSON...")
        self.export_btn.clicked.connect(self._export_json)
        left_btns2.addWidget(self.import_btn)
        left_btns2.addWidget(self.export_btn)
        left.addLayout(left_btns2)

        self.hide_builtins_cb = QCheckBox("Hide built-in templates in main dropdowns (custom only)")
        self.hide_builtins_cb.setChecked(hide_builtins)
        self.hide_builtins_cb.setToolTip("Keep all 6 built-in templates here to clone anytime, while hiding them from the main tab dropdowns.")
        self.hide_builtins_cb.toggled.connect(self.hide_builtins_changed.emit)
        left.addWidget(self.hide_builtins_cb)
        layout.addLayout(left, 1)

        # Right pane: Grouped Rule Editor (scrollable on smaller displays)
        right = QVBoxLayout()
        self.readonly_banner = QLabel("Built-in profiles are read-only templates. Click 'Duplicate & Customize' to create an editable copy.")
        self.readonly_banner.setWordWrap(True)
        self.readonly_banner.setObjectName("warningBanner")
        right.addWidget(self.readonly_banner)

        pb_scroll = QScrollArea()
        pb_scroll.setWidgetResizable(True)
        pb_scroll.setFrameShape(QFrame.Shape.NoFrame)
        pb_inner = QWidget()
        pb_inner.setObjectName("scrollContent")
        pb_v = QVBoxLayout(pb_inner)
        pb_v.setContentsMargins(0, 0, 6, 0)
        pb_v.setSpacing(8)

        # Group 1: General
        gen_box = QGroupBox("General")
        gen_form = QFormLayout(gen_box)
        gen_form.setSpacing(6)
        self.name_edit = QLineEdit()
        gen_form.addRow("Profile Name:", self.name_edit)

        self.desc_edit = QLineEdit()
        gen_form.addRow("Description:", self.desc_edit)

        self.title_strat_combo = QComboBox()
        for key, label in TITLE_STRATEGIES:
            self.title_strat_combo.addItem(label, key)
        gen_form.addRow("Disc Title Detection:", self.title_strat_combo)

        self.default_lib_combo = QComboBox()
        self.default_lib_combo.addItem("(Keep Current Library)", "")
        for lname in self._library_names:
            self.default_lib_combo.addItem(lname, lname)
        self.default_lib_combo.setToolTip("Optional: automatically switch the Library dropdown when this profile is selected.")
        gen_form.addRow("Default Library:", self.default_lib_combo)
        pb_v.addWidget(gen_box)

        # Group 2: Audio Rules
        aud_box = QGroupBox("Audio Rules")
        aud_form = QFormLayout(aud_box)
        aud_form.setSpacing(6)
        self.audio_mode_combo = QComboBox()
        for key, label in AUDIO_MODES:
            self.audio_mode_combo.addItem(label, key)
        aud_form.addRow("Audio Mode:", self.audio_mode_combo)

        self.audio_prim_picker = LanguagePickerWidget(allow_none=False, default_code="jpn")
        aud_form.addRow("Primary Audio Language:", self.audio_prim_picker)

        self.audio_sec_picker = LanguagePickerWidget(allow_none=True, default_code="eng")
        aud_form.addRow("Secondary Audio (Dual):", self.audio_sec_picker)

        self.audio_qual_combo = QComboBox()
        for key, label in AUDIO_QUALITY_OPTIONS:
            self.audio_qual_combo.addItem(label, key)
        aud_form.addRow("Audio Quality Preference:", self.audio_qual_combo)

        self.exclude_comm_cb = QCheckBox("Exclude commentary / cast / staff audio tracks")
        aud_form.addRow("", self.exclude_comm_cb)
        pb_v.addWidget(aud_box)

        # Group 3: Subtitle Rules
        sub_box = QGroupBox("Subtitle Rules")
        sub_form = QFormLayout(sub_box)
        sub_form.setSpacing(6)
        self.sub_mode_combo = QComboBox()
        for key, label in SUBTITLE_MODES:
            self.sub_mode_combo.addItem(label, key)
        sub_form.addRow("Subtitle Handling:", self.sub_mode_combo)

        self.sub_prim_picker = LanguagePickerWidget(allow_none=False, default_code="eng")
        sub_form.addRow("Primary Subtitle Language:", self.sub_prim_picker)

        self.sub_sec_picker = LanguagePickerWidget(allow_none=True, default_code="")
        sub_form.addRow("Secondary Subtitle:", self.sub_sec_picker)

        self.keep_sec_subs_cb = QCheckBox("Keep all secondary language subtitles (non-forced)")
        sub_form.addRow("", self.keep_sec_subs_cb)

        self.include_cc_cb = QCheckBox("Always include Closed Captions (CC / SDH) — best effort")
        self.include_cc_cb.setToolTip(
            "Best effort — disc makers don't always label CC reliably. When in doubt, verify tracks in Review Queue after scanning."
        )
        sub_form.addRow("", self.include_cc_cb)
        pb_v.addWidget(sub_box)

        # Group 4: Review Triggers
        rev_box = QGroupBox("Review Triggers")
        rev_v = QVBoxLayout(rev_box)
        rev_v.setSpacing(5)
        self.pause_mega_cb = QCheckBox("Pause on Multi-Episode (>60 min) blocks for chapter split review")
        rev_v.addWidget(self.pause_mega_cb)

        self.pause_drift_cb = QCheckBox("Pause when unexpected tracks / drift are detected")
        rev_v.addWidget(self.pause_drift_cb)

        self.always_manual_cb = QCheckBox("Always pause for Manual Track Review")
        rev_v.addWidget(self.always_manual_cb)
        pb_v.addWidget(rev_box)

        pb_v.addStretch(1)
        pb_scroll.setWidget(pb_inner)
        right.addWidget(pb_scroll, 1)

        bottom_btns = QHBoxLayout()
        self.save_custom_btn = QPushButton("Save Custom Profile")
        self.save_custom_btn.setObjectName("approveBtn")
        self.save_custom_btn.clicked.connect(self._save_current)
        bottom_btns.addWidget(self.save_custom_btn)

        self.use_close_btn = QPushButton("Use Selected && Close")
        self.use_close_btn.clicked.connect(self._use_and_close)
        bottom_btns.addStretch(1)
        bottom_btns.addWidget(self.use_close_btn)
        right.addLayout(bottom_btns)

        layout.addLayout(right, 2)
        self._reload_list(select_name=active_name)

    def _reload_list(self, select_name: str) -> None:
        self.profile_list.blockSignals(True)
        self.profile_list.clear()
        for name in self.profile_manager.profile_names():
            self.profile_list.addItem(name)
        items = self.profile_list.findItems(select_name, Qt.MatchFlag.MatchExactly)
        if items:
            self.profile_list.setCurrentItem(items[0])
        elif self.profile_list.count() > 0:
            self.profile_list.setCurrentRow(0)
        self.profile_list.blockSignals(False)
        if self.profile_list.currentItem():
            self._on_list_selected(self.profile_list.currentItem().text())

    def _set_combo_by_data(self, combo: QComboBox, val: str) -> None:
        idx = combo.findData(val)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _on_list_selected(self, name: str) -> None:
        if not name:
            return
        self._current_name = name
        prof = self.profile_manager.get(name)
        is_builtin = prof.built_in

        self._loading_form = True
        try:
            self.name_edit.setText(prof.name)
            self.desc_edit.setText(prof.description)
            self._set_combo_by_data(self.title_strat_combo, prof.title_strategy)
            if prof.default_library and self.default_lib_combo.findData(prof.default_library) < 0:
                self.default_lib_combo.addItem(prof.default_library, prof.default_library)
            self._set_combo_by_data(self.default_lib_combo, prof.default_library)
            self._set_combo_by_data(self.audio_mode_combo, prof.audio_mode if prof.audio_mode != "custom_langs" else "dual")
            self.audio_prim_picker.set_code(prof.audio_primary_lang)
            self.audio_sec_picker.set_code(prof.audio_secondary_lang)
            self._set_combo_by_data(self.audio_qual_combo, prof.audio_quality)
            self.exclude_comm_cb.setChecked(prof.exclude_commentary)
            self._set_combo_by_data(
                self.sub_mode_combo,
                prof.subtitle_mode if prof.subtitle_mode != "custom_langs" else "keep_all_matching",
            )
            self.sub_prim_picker.set_code(prof.subtitle_primary_lang)
            self.sub_sec_picker.set_code(prof.subtitle_secondary_lang)
            self.keep_sec_subs_cb.setChecked(prof.keep_secondary_subs_non_forced)
            self.include_cc_cb.setChecked(prof.include_closed_captions)
            self.pause_mega_cb.setChecked(prof.pause_chapters_for_mega)
            self.pause_drift_cb.setChecked(prof.pause_on_drift)
            self.always_manual_cb.setChecked(prof.always_manual_review)
        finally:
            self._loading_form = False

        self.readonly_banner.setVisible(is_builtin)
        self.del_btn.setEnabled(not is_builtin)
        self.save_custom_btn.setEnabled(not is_builtin)
        for w in (
            self.name_edit,
            self.desc_edit,
            self.title_strat_combo,
            self.default_lib_combo,
            self.audio_mode_combo,
            self.audio_prim_picker,
            self.audio_sec_picker,
            self.audio_qual_combo,
            self.exclude_comm_cb,
            self.sub_mode_combo,
            self.sub_prim_picker,
            self.sub_sec_picker,
            self.keep_sec_subs_cb,
            self.include_cc_cb,
            self.pause_mega_cb,
            self.pause_drift_cb,
            self.always_manual_cb,
        ):
            w.setEnabled(not is_builtin)

    def _build_profile_from_form(self, target_name: str) -> PublisherProfile:
        return PublisherProfile(
            name=target_name,
            description=self.desc_edit.text().strip(),
            built_in=False,
            title_strategy=str(self.title_strat_combo.currentData()),
            audio_mode=str(self.audio_mode_combo.currentData()),
            audio_primary_lang=self.audio_prim_picker.selected_code() or "jpn",
            audio_secondary_lang=self.audio_sec_picker.selected_code(),
            audio_quality=str(self.audio_qual_combo.currentData()),
            exclude_commentary=self.exclude_comm_cb.isChecked(),
            subtitle_primary_lang=self.sub_prim_picker.selected_code() or "eng",
            subtitle_secondary_lang=self.sub_sec_picker.selected_code(),
            subtitle_mode=str(self.sub_mode_combo.currentData()),
            keep_secondary_subs_non_forced=self.keep_sec_subs_cb.isChecked(),
            include_closed_captions=self.include_cc_cb.isChecked(),
            default_library=str(self.default_lib_combo.currentData() or ""),
            pause_chapters_for_mega=self.pause_mega_cb.isChecked(),
            pause_on_drift=self.pause_drift_cb.isChecked(),
            always_manual_review=self.always_manual_cb.isChecked(),
        )

    def _duplicate_selected(self) -> None:
        base = self.profile_manager.get(self._current_name)
        new_name, ok = QInputDialog.getText(
            self,
            "Duplicate & Customize Profile",
            "New custom profile name:",
            text=f"{base.name} (Custom)",
        )
        if not ok or not new_name.strip():
            return
        try:
            cloned = PublisherProfile.from_dict(
                {**self._build_profile_from_form(new_name.strip()).__dict__, "name": new_name.strip()},
                built_in=False,
            )
            saved = self.profile_manager.save_custom(cloned)
            self._reload_list(saved.name)
            self.profiles_changed.emit(saved.name)
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot Create Profile", str(exc))

    def _save_current(self) -> None:
        new_name = self.name_edit.text().strip()
        if not new_name:
            QMessageBox.warning(self, "Name Required", "Profile name cannot be empty.")
            return
        for picker, label in (
            (self.audio_prim_picker, "Primary Audio"),
            (self.audio_sec_picker, "Secondary Audio"),
            (self.sub_prim_picker, "Primary Subtitle"),
            (self.sub_sec_picker, "Secondary Subtitle"),
        ):
            if not picker.is_valid():
                QMessageBox.warning(self, "Invalid Language", f"Please choose a valid {label} language or ISO code.")
                return
        try:
            if new_name != self._current_name and self._current_name not in BUILTIN_PROFILES:
                self.profile_manager.delete_custom(self._current_name)
            saved = self.profile_manager.save_custom(self._build_profile_from_form(new_name))
            self._reload_list(saved.name)
            self.profiles_changed.emit(saved.name)
            QMessageBox.information(self, "Saved", f"Saved custom profile '{saved.name}'.")
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot Save Profile", str(exc))

    def _delete_selected(self) -> None:
        if self._current_name in BUILTIN_PROFILES:
            return
        ans = QMessageBox.question(self, "Delete Profile", f"Delete custom profile '{self._current_name}'?")
        if ans == QMessageBox.StandardButton.Yes:
            self.profile_manager.delete_custom(self._current_name)
            fallback = "General TV — Dual Audio"
            self._reload_list(fallback)
            self.profiles_changed.emit(fallback)

    def _import_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Profile JSON", "", "JSON (*.json)")
        if not path:
            return
        try:
            imported = self.profile_manager.import_profile(path)
            self._reload_list(imported.name)
            self.profiles_changed.emit(imported.name)
        except Exception as exc:
            QMessageBox.warning(self, "Import Failed", str(exc))

    def _export_json(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Profile JSON", f"{self._current_name}.json", "JSON (*.json)")
        if not path:
            return
        try:
            self.profile_manager.export_profile(self._current_name, path)
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))

    def _use_and_close(self) -> None:
        self.profiles_changed.emit(self._current_name)
        self.accept()


class NetworkShareDialog(QDialog):
    """Map a Windows drive letter via net use AND generate Linux/Docker CIFS mount snippets."""

    drive_mapped = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Network Share Mapper & Linux / Docker Mount Helper")
        self.setMinimumSize(720, 520)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        self.share_edit = QLineEdit()
        self.share_edit.setPlaceholderText(r"\\192.168.1.50\Anime   or   smb://nas/Media/Anime")
        form.addRow("Network Share Path:", self.share_edit)

        self.drive_combo = QComboBox()
        for letter in ("Z:", "Y:", "X:", "W:", "V:", "U:", "M:", "N:"):
            self.drive_combo.addItem(letter)
        form.addRow("Windows Drive Letter:", self.drive_combo)

        self.user_edit = QLineEdit()
        self.user_edit.setPlaceholderText("SMB username (optional on Windows if already cached)")
        form.addRow("Username:", self.user_edit)

        self.pass_edit = QLineEdit()
        self.pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_edit.setPlaceholderText("SMB password (never saved to config.json)")
        form.addRow("Password:", self.pass_edit)

        self.mount_point_edit = QLineEdit("/mnt/anime")
        form.addRow("Linux Mount Point:", self.mount_point_edit)

        self.persistent_cb = QCheckBox("Reconnect Windows drive at sign-in (/persistent:yes)")
        self.persistent_cb.setChecked(True)
        form.addRow("", self.persistent_cb)
        layout.addLayout(form)

        win_btn_row = QHBoxLayout()
        self.map_btn = QPushButton("Map Windows Drive Now")
        self.map_btn.setObjectName("primaryBtn")
        self.map_btn.clicked.connect(self._map_windows)
        win_btn_row.addWidget(self.map_btn)

        self.status_lbl = QLabel("")
        _set_style_role(self.status_lbl, "mutedText")
        win_btn_row.addWidget(self.status_lbl, 1)
        layout.addLayout(win_btn_row)

        linux_group = QGroupBox("Linux Host && Docker CIFS Snippets (Copy-Paste — avoids Docker SYS_ADMIN)")
        lg_layout = QVBoxLayout(linux_group)
        self.snippets_edit = QPlainTextEdit()
        self.snippets_edit.setReadOnly(True)
        self.snippets_edit.setFont(QFont("Consolas", 10))
        lg_layout.addWidget(self.snippets_edit)

        copy_row = QHBoxLayout()
        copy_btn = QPushButton("Copy Snippets")
        copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.snippets_edit.toPlainText()))
        copy_row.addWidget(copy_btn)
        copy_row.addStretch(1)
        lg_layout.addLayout(copy_row)
        layout.addWidget(linux_group, 1)

        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.rejected.connect(self.reject)
        layout.addWidget(close_box)

        for w in (self.share_edit, self.user_edit, self.mount_point_edit):
            w.textChanged.connect(self._refresh_snippets)
        self._refresh_snippets()

    def _refresh_snippets(self) -> None:
        raw = self.share_edit.text().strip()
        if not raw:
            self.snippets_edit.setPlainText(
                "Enter a share path above (e.g. \\\\192.168.1.50\\Anime) to generate Docker Compose, /etc/fstab, and mount -t cifs commands."
            )
            return
        try:
            sn = generate_linux_mount_snippets(
                raw,
                username=self.user_edit.text().strip() or "user",
                mount_point=self.mount_point_edit.text().strip() or "/mnt/anime",
            )
            text = (
                "# 1. Docker Compose CIFS Volume:\n"
                f"{sn['docker_compose']}\n\n"
                "# 2. Linux /etc/fstab entry:\n"
                f"{sn['fstab']}\n\n"
                "# 3. One-shot Linux mount command:\n"
                f"{sn['mount_cmd']}\n"
            )
            self.snippets_edit.setPlainText(text)
        except ValueError as exc:
            self.snippets_edit.setPlainText(f"# Waiting for valid share path: {exc}")

    def _map_windows(self) -> None:
        drive = self.drive_combo.currentText()
        raw = self.share_edit.text().strip()
        ok, msg = map_windows_drive(
            drive_letter=drive,
            unc_path=raw,
            username=self.user_edit.text().strip(),
            password=self.pass_edit.text(),
            persistent=self.persistent_cb.isChecked(),
        )
        if ok:
            self.status_lbl.setText(f"Mapped {drive} successfully!")
            _set_style_role(self.status_lbl, "successText")
            self.drive_mapped.emit(f"{drive}\\")
        else:
            self.status_lbl.setText(f"Failed: {msg}")
            _set_style_role(self.status_lbl, "errorText")


class _LibraryEditDialog(QDialog):
    """Add or edit a named output Library destination (TV or Movie) with optional default profile."""

    def __init__(
        self,
        initial: Optional[LibraryDestination] = None,
        profile_names: Optional[list[str]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Library Destination" if initial else "Add Library Destination")
        self.setMinimumWidth(540)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        self.name_edit = QLineEdit(initial.name if initial else "")
        self.name_edit.setPlaceholderText("e.g. Anime TV, TV Shows, Movies, 4K Movies, Cartoons")
        form.addRow("Library Name:", self.name_edit)

        self.kind_combo = QComboBox()
        self.kind_combo.addItem("TV (Series / Season XX / SxxExx)", "TV")
        self.kind_combo.addItem("Movie (Title (Year) {imdb-...})", "Movie")
        if initial and initial.kind == "Movie":
            self.kind_combo.setCurrentIndex(1)
        form.addRow("Naming Format:", self.kind_combo)

        self.root_edit = QLineEdit(initial.root_dir if initial else "")
        self.root_edit.setPlaceholderText("e.g. Z:\\  or  V:\\  or  Y:\\")
        root_row = QHBoxLayout()
        root_row.addWidget(self.root_edit, 1)
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_root)
        root_row.addWidget(browse_btn)
        form.addRow("Root Folder:", root_row)

        self.default_profile_combo = QComboBox()
        self.default_profile_combo.addItem("(Keep Current Profile)", "")
        for pname in profile_names or []:
            self.default_profile_combo.addItem(pname, pname)
        if initial and initial.default_profile:
            idx = self.default_profile_combo.findData(initial.default_profile)
            if idx < 0:
                self.default_profile_combo.addItem(initial.default_profile, initial.default_profile)
                idx = self.default_profile_combo.count() - 1
            self.default_profile_combo.setCurrentIndex(idx)
        self.default_profile_combo.setToolTip(
            "Optional: automatically switch the active Profile when you pick this Library."
        )
        form.addRow("Default Profile:", self.default_profile_combo)

        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse_root(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Library Root Folder", self.root_edit.text())
        if path:
            self.root_edit.setText(path)

    def _on_accept(self) -> None:
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "Name Required", "Enter a library name.")
            return
        if not self.root_edit.text().strip():
            QMessageBox.warning(self, "Folder Required", "Enter or browse to a root folder path.")
            return
        self.accept()

    def destination(self) -> LibraryDestination:
        return LibraryDestination(
            name=self.name_edit.text().strip(),
            kind=str(self.kind_combo.currentData() or "TV"),
            root_dir=self.root_edit.text().strip(),
            default_profile=str(self.default_profile_combo.currentData() or ""),
        )


class SettingsDialog(QDialog):
    """Dialog for tool paths, custom named libraries, default profile, network shares, media server, and metadata keys."""

    run_wizard_requested = Signal()
    open_backup_requested = Signal()

    def __init__(self, config: AppConfig, profile_manager: ProfileManager, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("RipDeck — Settings")
        self.setMinimumSize(780, 620)
        self.resize(820, 700)
        self._config = config
        self.profile_manager = profile_manager
        self._libraries: list[LibraryDestination] = list(config.library_destinations())

        layout = QVBoxLayout(self)
        self.settings_tabs = QTabWidget()

        # Tab 1: Tools & Storage
        tools_tab = QWidget()
        tt_layout = QVBoxLayout(tools_tab)
        tt_layout.setContentsMargins(10, 10, 10, 10)
        tt_layout.setSpacing(10)

        cli_group = QGroupBox("External CLI Tools")
        cli_v = QVBoxLayout(cli_group)
        cli_v.setSpacing(8)
        cli_form = QFormLayout()
        cli_form.setSpacing(8)

        self.makemkv_edit = QLineEdit(config.makemkv_path)
        self.makemkv_status = QLabel()
        cli_form.addRow(f"{_MAKEMKV_EXE_LABEL}:", self._path_row(self.makemkv_edit, self.makemkv_status, self._browse_makemkv))

        self.mkvmerge_edit = QLineEdit(config.mkvmerge_path)
        self.mkvmerge_status = QLabel()
        cli_form.addRow(f"{_MKVMERGE_EXE_LABEL}:", self._path_row(self.mkvmerge_edit, self.mkvmerge_status, self._browse_mkvmerge))

        self.ffmpeg_edit = QLineEdit(config.ffmpeg_path)
        self.ffmpeg_edit.setPlaceholderText(f"Optional {_FFMPEG_EXE_LABEL} (needed only when 'PCM -> FLAC' is enabled)")
        self.ffmpeg_status = QLabel()
        cli_form.addRow(f"{_FFMPEG_EXE_LABEL}:", self._path_row(self.ffmpeg_edit, self.ffmpeg_status, self._browse_ffmpeg))

        self.handbrake_edit = QLineEdit(config.handbrake_path)
        self.handbrake_edit.setPlaceholderText(f"Optional {_HANDBRAKE_EXE_LABEL} (needed only for Tab 3 'Compress Video')")
        self.handbrake_status = QLabel()
        cli_form.addRow(f"{_HANDBRAKE_EXE_LABEL}:", self._path_row(self.handbrake_edit, self.handbrake_status, self._browse_handbrake))

        self.mmcp_edit = QLineEdit(config.makemkv_profile_path)
        self.mmcp_edit.setPlaceholderText("Optional custom .mmcp.xml profile")
        self.mmcp_status = QLabel()
        cli_form.addRow("Custom .mmcp.xml:", self._path_row(self.mmcp_edit, self.mmcp_status, self._browse_mmcp))
        cli_v.addLayout(cli_form)

        auto_row = QHBoxLayout()
        auto_row.addStretch(1)
        auto_btn = QPushButton("Auto-Detect Tools")
        auto_btn.clicked.connect(self._auto_detect)
        auto_row.addWidget(auto_btn)
        cli_v.addLayout(auto_row)
        tt_layout.addWidget(cli_group)

        stor_group = QGroupBox("Staging && Network Drives")
        stor_v = QVBoxLayout(stor_group)
        stor_v.setSpacing(8)
        stor_form = QFormLayout()
        stor_form.setSpacing(8)
        self.staging_edit = QLineEdit(config.staging_dir)
        self.staging_status = QLabel()
        stor_form.addRow("Local Staging Folder:", self._path_row(self.staging_edit, self.staging_status, self._browse_staging))
        stor_v.addLayout(stor_form)

        share_row = QHBoxLayout()
        share_note = QLabel("Mount an SMB/NAS share on Windows or generate Linux/Docker CIFS mount commands.")
        share_note.setObjectName("mutedSmall")
        share_note.setWordWrap(True)
        share_row.addWidget(share_note, 1)
        share_btn = QPushButton("Map Network Share / Linux Mount...")
        share_btn.clicked.connect(self._open_share_helper)
        share_row.addWidget(share_btn)
        stor_v.addLayout(share_row)
        tt_layout.addWidget(stor_group)

        drv_group = QGroupBox("Optical Drive Stability")
        drv_v = QVBoxLayout(drv_group)
        drv_v.setSpacing(6)
        self.safe_single_drive_cb = QCheckBox(
            "Safe Single-Drive Mode — serialize optical drive rips (one drive active at a time)"
        )
        self.safe_single_drive_cb.setChecked(bool(config.safe_single_drive_mode))
        self.safe_single_drive_cb.setToolTip(
            "Prevents two USB optical drives from reading simultaneously (recommended if both drives share a USB hub "
            "or experience lockups). You can still queue discs on both drives; the second drive waits automatically."
        )
        drv_v.addWidget(self.safe_single_drive_cb)
        tt_layout.addWidget(drv_group)
        tt_layout.addStretch(1)
        self.settings_tabs.addTab(tools_tab, "Tools && Storage")

        # Tab 2: Libraries & Naming
        libs_tab = QWidget()
        lt_layout = QVBoxLayout(libs_tab)
        lt_layout.setContentsMargins(10, 10, 10, 10)
        lt_layout.setSpacing(10)

        lib_group = QGroupBox("Library Destinations")
        lib_layout = QVBoxLayout(lib_group)
        lib_layout.setSpacing(8)

        self.libs_table = QTableWidget(0, 4)
        self.libs_table.setHorizontalHeaderLabels(["Library Name", "Type", "Root Folder", "Default Profile"])
        self.libs_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.libs_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.libs_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.libs_table.verticalHeader().setVisible(False)
        self.libs_table.setMinimumHeight(180)
        self.libs_table.doubleClicked.connect(self._edit_library)
        lh = self.libs_table.horizontalHeader()
        lh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        lh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        lh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        lh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        lib_layout.addWidget(self.libs_table, 1)

        lib_btns = QHBoxLayout()
        lib_btns.setSpacing(6)
        self.add_lib_btn = QPushButton("Add Library...")
        self.add_lib_btn.clicked.connect(self._add_library)
        self.edit_lib_btn = QPushButton("Edit...")
        self.edit_lib_btn.clicked.connect(self._edit_library)
        self.browse_lib_btn = QPushButton("Browse Folder...")
        self.browse_lib_btn.clicked.connect(self._browse_selected_library)
        self.remove_lib_btn = QPushButton("Remove")
        self.remove_lib_btn.clicked.connect(self._remove_library)
        self.test_libs_btn = QPushButton("Test Library Paths")
        self.test_libs_btn.setToolTip("Verify each library folder (and staging folder) exists, is writable, and see visible subfolder count.")
        self.test_libs_btn.clicked.connect(self._test_library_paths)
        lib_btns.addWidget(self.add_lib_btn)
        lib_btns.addWidget(self.edit_lib_btn)
        lib_btns.addWidget(self.browse_lib_btn)
        lib_btns.addWidget(self.remove_lib_btn)
        lib_btns.addStretch(1)
        lib_btns.addWidget(self.test_libs_btn)
        lib_layout.addLayout(lib_btns)
        lt_layout.addWidget(lib_group, 1)

        defaults_group = QGroupBox("Defaults && Media Server")
        def_form = QFormLayout(defaults_group)
        def_form.setSpacing(8)
        self.default_profile_combo = QComboBox()
        self.default_profile_combo.addItems(
            self.profile_manager.visible_profile_names(hide_builtins=config.hide_builtin_profiles)
        )
        self.default_profile_combo.setCurrentText(self.profile_manager.get(config.default_profile).name)
        def_form.addRow("Default Startup Profile:", self.default_profile_combo)

        self.server_combo = QComboBox()
        self.server_combo.addItems(list(MEDIA_SERVER_FORMATS))
        self.server_combo.setCurrentText(config.media_server_format)
        def_form.addRow("Media Server Naming:", self.server_combo)
        lt_layout.addWidget(defaults_group)
        self.settings_tabs.addTab(libs_tab, "Libraries && Naming")

        # Tab 3: Metadata & Maintenance
        meta_tab = QWidget()
        mt_layout = QVBoxLayout(meta_tab)
        mt_layout.setContentsMargins(10, 10, 10, 10)
        mt_layout.setSpacing(10)

        meta_group = QGroupBox("Metadata Providers && API Keys")
        meta_form = QFormLayout(meta_group)
        meta_form.setSpacing(8)
        self.meta_combo = QComboBox()
        self.meta_combo.addItems(list(METADATA_PROVIDERS))
        self.meta_combo.setCurrentText(config.metadata_provider)
        meta_form.addRow("TV Metadata Provider:", self.meta_combo)

        self.tmdb_key_edit = QLineEdit(config.tmdb_api_key)
        self.tmdb_key_edit.setPlaceholderText("Free TMDB v3 API Key or v4 Read Access Token (themoviedb.org)")
        self.tmdb_key_edit.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        meta_form.addRow("TMDB API Key (Free):", self.tmdb_key_edit)

        self.omdb_key_edit = QLineEdit(config.omdb_api_key)
        self.omdb_key_edit.setPlaceholderText("Free OMDb API Key (omdbapi.com — IMDb-backed TV & Movie lookup)")
        self.omdb_key_edit.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        meta_form.addRow("OMDb API Key (Free):", self.omdb_key_edit)
        mt_layout.addWidget(meta_group)

        notif_group = QGroupBox("Reminders && Notifications")
        notif_v = QVBoxLayout(notif_group)
        notif_v.setSpacing(6)
        self.remind_metadata_cb = QCheckBox(
            "Remind me if I click Queue Rip without looking up series / episode titles (or IMDb ID)"
        )
        self.remind_metadata_cb.setChecked(config.remind_metadata_lookup)
        self.remind_metadata_cb.setToolTip(
            "Shows a confirmation prompt before queuing a rip if you haven't run Fetch Ep Titles (or Lookup IMDb) yet. "
            "Check this box anytime to re-enable the reminder if you previously dismissed it."
        )
        notif_v.addWidget(self.remind_metadata_cb)

        self.sound_alerts_cb = QCheckBox(
            "Play notification sound when a disc finishes ripping or pauses for manual review"
        )
        self.sound_alerts_cb.setChecked(config.enable_notification_sounds)
        self.sound_alerts_cb.setToolTip(
            "Uncheck to silence all completion and manual-review audio notifications."
        )
        notif_v.addWidget(self.sound_alerts_cb)
        mt_layout.addWidget(notif_group)

        maint_group = QGroupBox("Backups && Setup Wizard")
        maint_v = QVBoxLayout(maint_group)
        maint_v.setSpacing(8)

        bk_row = QHBoxLayout()
        bk_note = QLabel("Save or restore config.json and profiles.json snapshots before major changes.")
        bk_note.setObjectName("mutedSmall")
        bk_note.setWordWrap(True)
        bk_row.addWidget(bk_note, 1)
        backup_btn = QPushButton("Backup / Restore...")
        backup_btn.setToolTip("Back up or restore config.json and profiles.json snapshots")
        backup_btn.clicked.connect(self.open_backup_requested.emit)
        bk_row.addWidget(backup_btn)
        maint_v.addLayout(bk_row)

        wz_row = QHBoxLayout()
        wz_note = QLabel("Re-run the 3-step Guided Setup Wizard to reconfigure paths, languages, and starter profiles.")
        wz_note.setObjectName("mutedSmall")
        wz_note.setWordWrap(True)
        wz_row.addWidget(wz_note, 1)
        wizard_btn = QPushButton("Run Setup Wizard...")
        wizard_btn.setToolTip("Re-run the 3-step Guided Setup Wizard (with optional automatic backup)")
        wizard_btn.clicked.connect(self.run_wizard_requested.emit)
        wz_row.addWidget(wizard_btn)
        maint_v.addLayout(wz_row)
        mt_layout.addWidget(maint_group)
        mt_layout.addStretch(1)
        self.settings_tabs.addTab(meta_tab, "Metadata && Maintenance")

        layout.addWidget(self.settings_tabs, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        for edit in (
            self.makemkv_edit,
            self.mkvmerge_edit,
            self.ffmpeg_edit,
            self.handbrake_edit,
            self.mmcp_edit,
            self.staging_edit,
        ):
            edit.textChanged.connect(self._refresh_badges)
        self._refresh_libraries_table()
        self._refresh_badges()

    def _refresh_libraries_table(self, select_row: int = 0) -> None:
        self.libs_table.setRowCount(len(self._libraries))
        for r_idx, lib in enumerate(self._libraries):
            self.libs_table.setItem(r_idx, 0, QTableWidgetItem(lib.name))
            self.libs_table.setItem(r_idx, 1, QTableWidgetItem(lib.kind))
            self.libs_table.setItem(r_idx, 2, QTableWidgetItem(lib.root_dir))
            self.libs_table.setItem(r_idx, 3, QTableWidgetItem(lib.default_profile or "—"))
        if self._libraries:
            self.libs_table.selectRow(max(0, min(select_row, len(self._libraries) - 1)))

    def _add_library(self) -> None:
        dlg = _LibraryEditDialog(None, self.profile_manager.profile_names(), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        dest = dlg.destination()
        if any(l.name.lower() == dest.name.lower() for l in self._libraries):
            QMessageBox.warning(self, "Duplicate Library", f"A library named '{dest.name}' already exists.")
            return
        self._libraries.append(dest)
        self._refresh_libraries_table(len(self._libraries) - 1)

    def _edit_library(self) -> None:
        row = self.libs_table.currentRow()
        if row < 0 or row >= len(self._libraries):
            return
        cur = self._libraries[row]
        dlg = _LibraryEditDialog(cur, self.profile_manager.profile_names(), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        updated = dlg.destination()
        if any(i != row and l.name.lower() == updated.name.lower() for i, l in enumerate(self._libraries)):
            QMessageBox.warning(self, "Duplicate Library", f"Another library named '{updated.name}' already exists.")
            return
        self._libraries[row] = updated
        self._refresh_libraries_table(row)

    def _browse_selected_library(self) -> None:
        row = self.libs_table.currentRow()
        if row < 0 or row >= len(self._libraries):
            return
        cur = self._libraries[row]
        path = QFileDialog.getExistingDirectory(self, f"Select Root Folder for {cur.name}", cur.root_dir)
        if path:
            self._libraries[row] = LibraryDestination(
                name=cur.name,
                kind=cur.kind,
                root_dir=path,
                default_profile=cur.default_profile,
            )
            self._refresh_libraries_table(row)

    def _remove_library(self) -> None:
        row = self.libs_table.currentRow()
        if row < 0 or row >= len(self._libraries):
            return
        if len(self._libraries) <= 1:
            QMessageBox.information(self, "Keep At Least One Library", "You must keep at least one configured library.")
            return
        del self._libraries[row]
        self._refresh_libraries_table(row)

    def _open_share_helper(self) -> None:
        dlg = NetworkShareDialog(self)
        dlg.drive_mapped.connect(self._on_drive_mapped)
        dlg.exec()

    def _test_library_paths(self) -> None:
        lines: list[str] = []
        checks: list[tuple[str, str]] = [(f"{lib.name} ({lib.kind})", lib.root_dir) for lib in self._libraries]
        staging_txt = self.staging_edit.text().strip()
        if staging_txt:
            checks.append(("Staging Directory", staging_txt))
        for label, path_str in checks:
            ok, st = run_with_timeout(lambda p=path_str: check_library_path(p), timeout_s=4.0, default=None)
            if not ok or st is None:
                lines.append(f"⏱️ {label}: {path_str} — timed out after 4s (NAS busy, spinning up, or disconnected)")
                continue
            if not st.exists:
                lines.append(f"❌ {label}: {st.path or '(empty)'} — {st.error}")
            elif not st.writable:
                lines.append(f"❌ {label}: {st.path} — NOT writable ({st.error or 'permission denied'})")
            elif st.suspicious_empty_mount:
                free_gb = st.free_bytes / (1024 ** 3)
                lines.append(
                    f"⚠️ {label}: {st.path} — writable ({free_gb:.1f} GB free), but 0 subfolders visible & not a mountpoint (verify NAS/NFS mount)"
                )
            else:
                free_gb = st.free_bytes / (1024 ** 3)
                lines.append(
                    f"✅ {label}: {st.path} — OK (writable, {st.subfolder_count} subfolder(s), {free_gb:.1f} GB free)"
                )
        QMessageBox.information(self, "Library & Staging Path Check", "\n".join(lines) or "No libraries configured.")

    def _on_drive_mapped(self, mapped_root: str) -> None:
        row = self.libs_table.currentRow()
        if 0 <= row < len(self._libraries):
            cur = self._libraries[row]
            self._libraries[row] = LibraryDestination(name=cur.name, kind=cur.kind, root_dir=mapped_root)
            self._refresh_libraries_table(row)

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
        label.setText(text)
        _set_style_role(label, "successText" if ok else "errorText")

    def _refresh_badges(self) -> None:
        mk_ok = _safe_is_file(resolve_tool_executable_path(self.makemkv_edit.text(), "makemkvcon"))
        self._set_badge(self.makemkv_status, mk_ok, "Found" if mk_ok else "Missing")
        mm_ok = _safe_is_file(resolve_tool_executable_path(self.mkvmerge_edit.text(), "mkvmerge"))
        self._set_badge(self.mkvmerge_status, mm_ok, "Found" if mm_ok else "Missing")
        for edit, badge, bin_name in (
            (self.ffmpeg_edit, self.ffmpeg_status, "ffmpeg"),
            (self.handbrake_edit, self.handbrake_status, "HandBrakeCLI"),
            (self.mmcp_edit, self.mmcp_status, ""),
        ):
            val = edit.text().strip()
            if not val:
                badge.setText("Optional")
                _set_style_role(badge, "mutedText")
            else:
                resolved = resolve_tool_executable_path(val, bin_name) if bin_name else val
                ok = _safe_is_file(resolved)
                self._set_badge(badge, ok, "Found" if ok else "Missing")

        self._set_badge(self.staging_status, bool(self.staging_edit.text().strip()), "Ready" if self.staging_edit.text().strip() else "Required")

    def _auto_detect(self) -> None:
        if mk := detect_makemkv_path():
            self.makemkv_edit.setText(mk)
        if mm := detect_mkvmerge_path():
            self.mkvmerge_edit.setText(mm)
        if ff := detect_ffmpeg_path():
            self.ffmpeg_edit.setText(ff)
        if hb := detect_handbrake_path():
            self.handbrake_edit.setText(hb)
        self._refresh_badges()

    @staticmethod
    def _exe_file_filter() -> str:
        import sys as _sys

        return "Executables (*.exe);;All Files (*.*)" if _sys.platform == "win32" else "All Files (*)"

    def _browse_makemkv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, f"Locate MakeMKV ({_MAKEMKV_EXE_LABEL})", "", self._exe_file_filter())
        if path:
            self.makemkv_edit.setText(resolve_tool_executable_path(path, "makemkvcon"))

    def _browse_mkvmerge(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, f"Locate MKVToolNix ({_MKVMERGE_EXE_LABEL})", "", self._exe_file_filter())
        if path:
            self.mkvmerge_edit.setText(resolve_tool_executable_path(path, "mkvmerge"))

    def _browse_ffmpeg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, f"Locate FFmpeg ({_FFMPEG_EXE_LABEL})", "", self._exe_file_filter())
        if path:
            self.ffmpeg_edit.setText(resolve_tool_executable_path(path, "ffmpeg"))

    def _browse_handbrake(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, f"Locate {_HANDBRAKE_EXE_LABEL}", "", self._exe_file_filter())
        if path:
            self.handbrake_edit.setText(resolve_tool_executable_path(path, "HandBrakeCLI"))

    def _browse_mmcp(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select Custom MakeMKV Profile", "", "MakeMKV Profile (*.mmcp.xml);;XML (*.xml);;All Files (*.*)")
        if path:
            self.mmcp_edit.setText(path)

    def _browse_staging(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Local Staging Folder", self.staging_edit.text())
        if path:
            self.staging_edit.setText(path)

    def apply_to_config(self, cfg: AppConfig) -> AppConfig:
        cfg.makemkv_path = resolve_tool_executable_path(self.makemkv_edit.text(), "makemkvcon")
        cfg.mkvmerge_path = resolve_tool_executable_path(self.mkvmerge_edit.text(), "mkvmerge")
        cfg.ffmpeg_path = resolve_tool_executable_path(self.ffmpeg_edit.text(), "ffmpeg")
        cfg.handbrake_path = resolve_tool_executable_path(self.handbrake_edit.text(), "HandBrakeCLI")
        cfg.makemkv_profile_path = self.mmcp_edit.text().strip()
        cfg.makemkv_directio = False
        cfg.staging_dir = self.staging_edit.text().strip() or cfg.staging_dir
        cfg.libraries = [
            {
                "name": lib.name,
                "kind": lib.kind,
                "root_dir": lib.root_dir,
                "default_profile": lib.default_profile,
            }
            for lib in self._libraries
        ]
        cfg.sync_legacy_roots_from_libraries()
        cfg.default_profile = self.default_profile_combo.currentText()
        cfg.media_server_format = self.server_combo.currentText()
        cfg.metadata_provider = self.meta_combo.currentText()
        cfg.tmdb_api_key = self.tmdb_key_edit.text().strip()
        cfg.omdb_api_key = self.omdb_key_edit.text().strip()
        cfg.remind_metadata_lookup = self.remind_metadata_cb.isChecked()
        cfg.enable_notification_sounds = self.sound_alerts_cb.isChecked()
        cfg.safe_single_drive_mode = self.safe_single_drive_cb.isChecked()
        return cfg


class JobsDialog(QDialog):
    """Live post-processing FIFO queue viewer + completed/failed/skipped session report."""

    load_in_mode_b_requested = Signal(str)

    def __init__(self, queue_manager: QueueManager, outcomes: list[TitleOutcome], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Jobs & Session Report — Post-Processing FIFO Queue")
        self.setMinimumSize(920, 540)
        self.queue_manager = queue_manager
        self.outcomes = outcomes
        self._waiting_items: list[PostProcessItem] = []

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        q_group = QGroupBox("Active && Waiting Post-Process Queue (FIFO)")
        ql = QVBoxLayout(q_group)
        ql.setSpacing(6)
        self.queue_table = QTableWidget(0, 5)
        self.queue_table.setHorizontalHeaderLabels(["State", "Source", "Target", "Profile", "Destination"])
        self.queue_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.queue_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.queue_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.queue_table.verticalHeader().setVisible(False)
        qh = self.queue_table.horizontalHeader()
        qh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        qh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        qh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        qh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        qh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        ql.addWidget(self.queue_table)

        q_btn_row = QHBoxLayout()
        self.remove_wait_btn = QPushButton("Remove Selected Waiting Job")
        self.remove_wait_btn.clicked.connect(self._remove_selected_waiting)
        q_btn_row.addWidget(self.remove_wait_btn)
        q_btn_row.addStretch(1)
        ql.addLayout(q_btn_row)
        layout.addWidget(q_group, 1)

        done_group = QGroupBox("Completed / Failed / Skipped in This Session")
        dl = QVBoxLayout(done_group)
        dl.setSpacing(6)
        self.done_table = QTableWidget(0, 6)
        self.done_table.setHorizontalHeaderLabels(["Time", "Title", "Output Target", "Status", "Details / Output", "Staging MKV"])
        self.done_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.done_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.done_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.done_table.verticalHeader().setVisible(False)
        self.done_table.horizontalHeader().setStretchLastSection(True)
        dl.addWidget(self.done_table)
        layout.addWidget(done_group, 1)

        btn_row = QHBoxLayout()
        self.load_btn = QPushButton("Load Selected Staging MKV into Process Existing")
        self.load_btn.clicked.connect(self._on_load_selected)
        btn_row.addWidget(self.load_btn)
        self.del_staging_btn = QPushButton("Delete Selected Staging MKV")
        self.del_staging_btn.setObjectName("dangerBtn")
        self.del_staging_btn.clicked.connect(self._on_delete_staging_selected)
        btn_row.addWidget(self.del_staging_btn)
        btn_row.addStretch(1)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.queue_manager.jobs_changed.connect(self.refresh)
        self.queue_manager.outcome_recorded.connect(self.refresh)
        self.queue_manager.encode_queue_changed.connect(self.refresh)
        self.finished.connect(self._disconnect_signals)
        self.refresh()

    def _disconnect_signals(self) -> None:
        for sig in (
            self.queue_manager.jobs_changed,
            self.queue_manager.outcome_recorded,
            self.queue_manager.encode_queue_changed,
        ):
            try:
                sig.disconnect(self.refresh)
            except (RuntimeError, TypeError):
                pass

    def refresh(self) -> None:
        active_item, waiting, active_stage = self.queue_manager.snapshot_queue()
        self._waiting_items = list(waiting)

        q_rows: list[tuple[str, PostProcessItem, bool]] = []
        if active_item is not None:
            q_rows.append((f"RUNNING ({active_stage or 'Working...'})", active_item, True))
        for idx, it in enumerate(waiting, start=1):
            q_rows.append((f"QUEUED #{idx}", it, False))

        self.queue_table.setRowCount(len(q_rows))
        for r_idx, (state_txt, it, is_running) in enumerate(q_rows):
            state_cell = QTableWidgetItem(state_txt)
            state_cell.setForeground(QColor("#38bdf8" if is_running else "#f59e0b"))
            state_cell.setData(Qt.ItemDataRole.UserRole, "" if is_running else it.item_id)
            src_txt = f"{it.disc_spec} ({it.device_path})" if it.disc_spec else ("Process Existing" if it.mode == "mkv" else it.title_label)
            dest_txt = str(it.extras_output_dir if it.role == "Extra" else it.main_output_dir)
            self.queue_table.setItem(r_idx, 0, state_cell)
            self.queue_table.setItem(r_idx, 1, QTableWidgetItem(src_txt))
            self.queue_table.setItem(r_idx, 2, QTableWidgetItem(it.target_summary))
            self.queue_table.setItem(r_idx, 3, QTableWidgetItem(it.profile.name))
            self.queue_table.setItem(r_idx, 4, QTableWidgetItem(dest_txt))

        self.remove_wait_btn.setEnabled(bool(waiting))

        succeeded = sum(1 for o in self.outcomes if o.status == "succeeded")
        failed = sum(1 for o in self.outcomes if o.status == "failed")
        skipped = sum(1 for o in self.outcomes if o.status == "skipped")
        running_n = 1 if active_item is not None else 0
        enc_active, enc_waiting, _ = self.queue_manager.snapshot_encode_queue()
        enc_n = (1 if enc_active is not None else 0) + len(enc_waiting)
        enc_note = f"  •  Video Compression Queue: {enc_n} job(s)" if enc_n else ""
        self.summary_label.setText(
            f"Mux Queue: {running_n} running, {len(waiting)} waiting in FIFO{enc_note}  •  "
            f"Completed: {succeeded} succeeded, {failed} failed, {skipped} skipped. "
            "Preserved staging MKVs can be loaded into Tab 4 (Process Existing)."
        )

        self.done_table.setRowCount(len(self.outcomes))
        for row, o in enumerate(self.outcomes):
            self.done_table.setItem(row, 0, QTableWidgetItem(o.finished_at or "—"))
            self.done_table.setItem(row, 1, QTableWidgetItem(o.title_label))
            self.done_table.setItem(row, 2, QTableWidgetItem(o.intended_episodes))
            status_item = QTableWidgetItem(o.status.upper())
            if o.status == "succeeded":
                status_item.setForeground(QColor("#22c55e"))
            elif o.status == "failed":
                status_item.setForeground(QColor("#ef4444"))
            else:
                status_item.setForeground(QColor("#f59e0b"))
            self.done_table.setItem(row, 3, status_item)
            detail = ", ".join(Path(p).name for p in o.output_files) if o.output_files else o.error_message
            self.done_table.setItem(row, 4, QTableWidgetItem(detail))
            self.done_table.setItem(row, 5, QTableWidgetItem(o.staging_mkv_path))
        self.done_table.resizeColumnsToContents()

    def _remove_selected_waiting(self) -> None:
        row = self.queue_table.currentRow()
        if row < 0:
            return
        cell = self.queue_table.item(row, 0)
        item_id = str(cell.data(Qt.ItemDataRole.UserRole) or "") if cell else ""
        if not item_id:
            QMessageBox.information(self, "Cannot Remove Running Job", "Only waiting FIFO jobs can be removed here. Use Cancel All to abort the active job.")
            return
        self.queue_manager.remove_pending_item(item_id)

    def _on_load_selected(self) -> None:
        row = self.done_table.currentRow()
        if row < 0 or row >= len(self.outcomes):
            return
        path = self.outcomes[row].staging_mkv_path
        if not path or not Path(path).is_file():
            QMessageBox.information(self, "No Staging MKV", "The selected row has no preserved staging .mkv file.")
            return
        self.load_in_mode_b_requested.emit(path)
        self.accept()

    def _on_delete_staging_selected(self) -> None:
        row = self.done_table.currentRow()
        if row < 0 or row >= len(self.outcomes):
            return
        path_str = self.outcomes[row].staging_mkv_path
        if not path_str or not Path(path_str).is_file():
            QMessageBox.information(self, "No Staging MKV", "The selected row has no preserved staging .mkv file.")
            return
        p = Path(path_str)
        ans = QMessageBox.question(
            self,
            "Delete Staged Rip",
            f"Permanently delete staged rip?\n\n{p.name}\n({p.parent})",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            run_dir = p.parent.parent if p.parent.name.lower() == "rip" else None
            if run_dir and run_dir.name.startswith("run_"):
                shutil.rmtree(run_dir, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)
            self.outcomes[row].staging_mkv_path = ""
            self.refresh()
        except OSError as exc:
            QMessageBox.warning(self, "Delete Failed", str(exc))


class StagedRipsDialog(QDialog):
    """Prompt shown when orphaned staging MKV files remain from a prior failed/cancelled session."""

    load_in_mode_b_requested = Signal(str)

    def __init__(self, staged_files: list[Path], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Unfinished Staged Rips Found")
        self.setMinimumSize(780, 360)
        self._files: list[Path] = list(staged_files)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        intro = QLabel(
            "Found leftover ripped MKV file(s) in your staging folder from a previous failed, skipped, or cancelled run.\n"
            "You can load one into Tab 4 (Process Existing MKV) to finish splitting/muxing without re-ripping, or delete them to free disk space."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Staged MKV", "Size", "Run Folder"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        btns = QHBoxLayout()
        self.load_btn = QPushButton("Load into Tab 4 (Process Existing)")
        self.load_btn.setObjectName("primaryBtn")
        self.load_btn.clicked.connect(self._load_selected)
        btns.addWidget(self.load_btn)

        self.del_btn = QPushButton("Delete Selected")
        self.del_btn.setObjectName("dangerBtn")
        self.del_btn.clicked.connect(self._delete_selected)
        btns.addWidget(self.del_btn)

        self.del_all_btn = QPushButton("Delete All")
        self.del_all_btn.clicked.connect(self._delete_all)
        btns.addWidget(self.del_all_btn)

        btns.addStretch(1)
        keep_btn = QPushButton("Keep for Later")
        keep_btn.clicked.connect(self.accept)
        btns.addWidget(keep_btn)
        layout.addLayout(btns)
        self._refresh()

    def _refresh(self) -> None:
        self.table.setRowCount(len(self._files))
        for row, p in enumerate(self._files):
            try:
                sz = p.stat().st_size
                sz_str = f"{sz / (1024**3):.2f} GB" if sz >= 1024**3 else f"{sz / (1024**2):.1f} MB"
            except OSError:
                sz_str = "—"
            self.table.setItem(row, 0, QTableWidgetItem(p.name))
            self.table.setItem(row, 1, QTableWidgetItem(sz_str))
            self.table.setItem(row, 2, QTableWidgetItem(str(p.parent.parent)))
        if self._files:
            self.table.selectRow(0)
        has_any = bool(self._files)
        self.load_btn.setEnabled(has_any)
        self.del_btn.setEnabled(has_any)
        self.del_all_btn.setEnabled(has_any)

    def _remove_file(self, p: Path) -> None:
        run_dir = p.parent.parent if p.parent.name.lower() == "rip" else None
        if run_dir and run_dir.name.startswith("run_"):
            shutil.rmtree(run_dir, ignore_errors=True)
        else:
            p.unlink(missing_ok=True)

    def _load_selected(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._files) and self._files[row].is_file():
            self.load_in_mode_b_requested.emit(str(self._files[row]))
            self.accept()

    def _delete_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._files):
            return
        p = self._files[row]
        ans = QMessageBox.question(self, "Delete Staged Rip", f"Permanently delete {p.name}?")
        if ans == QMessageBox.StandardButton.Yes:
            self._remove_file(p)
            del self._files[row]
            self._refresh()

    def _delete_all(self) -> None:
        if not self._files:
            return
        ans = QMessageBox.question(
            self,
            "Delete All Staged Rips",
            f"Permanently delete all {len(self._files)} staged MKV file(s)?",
        )
        if ans == QMessageBox.StandardButton.Yes:
            for p in list(self._files):
                self._remove_file(p)
            self._files.clear()
            self._refresh()


TriageReportDialog = JobsDialog


class ThemeDialog(QDialog):
    """Live theme & accent color configurator supporting System Follow-OS, Dark, Light, and High Contrast."""

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Appearance & Theme")
        self.setMinimumWidth(520)
        self._orig_mode = config.theme_mode
        self._orig_accent = config.theme_accent
        self._orig_custom_hex = config.theme_custom_accent

        self.selected_mode = config.theme_mode
        self.selected_accent = config.theme_accent
        self.selected_custom_hex = normalize_hex_color(config.theme_custom_accent)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        hdr = QLabel("Appearance && Accent Color")
        hdr.setObjectName("dialogTitle")
        layout.addWidget(hdr)

        mode_group = QGroupBox("Color Mode")
        mg_layout = QVBoxLayout(mode_group)
        mg_layout.setSpacing(6)
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(list(THEME_MODES))
        self.mode_combo.setCurrentText(self.selected_mode)
        self.mode_combo.currentTextChanged.connect(self._on_mode_changed)
        _, mode_pair = _pair("Theme Mode:", self.mode_combo, expand_widget=True)
        mg_layout.addWidget(mode_pair)

        app = QApplication.instance()
        os_state = "Light" if detect_os_is_light(app) else "Dark"
        os_hint = QLabel(f"OS is currently reporting {os_state} mode. 'System (Follow OS)' switches automatically.")
        os_hint.setObjectName("mutedSmall")
        os_hint.setWordWrap(True)
        mg_layout.addWidget(os_hint)
        layout.addWidget(mode_group)

        accent_group = QGroupBox("Accent Color Presets & Custom Picker")
        ag_layout = QVBoxLayout(accent_group)
        ag_layout.setSpacing(10)

        swatch_grid = QGridLayout()
        swatch_grid.setSpacing(8)
        self._swatch_buttons: dict[str, QPushButton] = {}
        for idx, (name, hex_val) in enumerate(ACCENT_PRESETS.items()):
            btn = QPushButton(name)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _chk=False, n=name: self._on_preset_clicked(n))
            self._swatch_buttons[name] = btn
            swatch_grid.addWidget(btn, idx // 4, idx % 4)

        self.custom_btn = QPushButton("Custom Color...")
        self.custom_btn.setCheckable(True)
        self.custom_btn.clicked.connect(self._on_custom_clicked)
        swatch_grid.addWidget(self.custom_btn, len(ACCENT_PRESETS) // 4, len(ACCENT_PRESETS) % 4)
        ag_layout.addLayout(swatch_grid)

        self.active_color_label = QLabel("")
        self.active_color_label.setObjectName("mutedText")
        ag_layout.addWidget(self.active_color_label)
        layout.addWidget(accent_group)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._refresh_swatch_styles()

    def _refresh_swatch_styles(self) -> None:
        for name, btn in self._swatch_buttons.items():
            hx = ACCENT_PRESETS[name]
            fg = contrast_text_color(hx)
            is_sel = self.selected_accent == name
            btn.setChecked(is_sel)
            border = "3px solid #ffffff" if is_sel else f"1px solid {hx}"
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {hx}; color: {fg}; border: {border}; font-weight: 700; padding: 6px 10px; border-radius: 5px; }}"
            )
        is_custom = self.selected_accent == "Custom"
        self.custom_btn.setChecked(is_custom)
        if is_custom:
            fg = contrast_text_color(self.selected_custom_hex)
            self.custom_btn.setStyleSheet(
                f"QPushButton {{ background-color: {self.selected_custom_hex}; color: {fg}; border: 3px solid #ffffff; font-weight: 700; padding: 6px 10px; border-radius: 5px; }}"
            )
        else:
            self.custom_btn.setStyleSheet("")
        active_hex = resolve_accent_hex(self.selected_accent, self.selected_custom_hex)
        self.active_color_label.setText(f"Active Accent: {self.selected_accent} ({active_hex})")

    def _preview_theme(self) -> None:
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, self.selected_mode, self.selected_accent, self.selected_custom_hex)
        self._refresh_swatch_styles()

    def _on_mode_changed(self, mode: str) -> None:
        self.selected_mode = mode
        self._preview_theme()

    def _on_preset_clicked(self, name: str) -> None:
        self.selected_accent = name
        self._preview_theme()

    def _on_custom_clicked(self) -> None:
        initial = QColor(resolve_accent_hex(self.selected_accent, self.selected_custom_hex))
        chosen = QColorDialog.getColor(initial, self, "Choose Custom Accent Color")
        if chosen.isValid():
            self.selected_accent = "Custom"
            self.selected_custom_hex = chosen.name().lower()
        self._preview_theme()

    def reject(self) -> None:
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, self._orig_mode, self._orig_accent, self._orig_custom_hex)
        super().reject()

    def apply_to_config(self, cfg: AppConfig) -> AppConfig:
        cfg.theme_mode = self.selected_mode
        cfg.theme_accent = self.selected_accent
        cfg.theme_custom_accent = self.selected_custom_hex
        return cfg


class CustomSearchDialog(QDialog):
    """Search alternate series names across online providers or paste an episode list from any webpage."""

    def __init__(
        self,
        config: AppConfig,
        initial_query: str = "",
        initial_season: int = 1,
        initial_start_episode: int = 1,
        log_cb=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Custom Series Search & Paste Episode List")
        self.setMinimumSize(660, 480)
        self.config = config
        self._log_cb = log_cb
        self._shows: list[ShowSearchResult] = []
        self._pasted_episodes: dict[int, str] = {}
        self._worker: Optional[MetadataLookupWorker] = None

        self.selected_series_title: str = initial_query.strip()
        self.selected_season: int = max(1, initial_season)
        self.fetched_episodes: dict[int, str] = {}
        self.selected_provider: str = ""

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        title_lbl = QLabel("Custom Series Search & Paste Episode List")
        title_lbl.setObjectName("dialogTitle")
        layout.addWidget(title_lbl)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)

        # ---- Tab 1: Online Search ----
        search_tab = QWidget()
        st_layout = QVBoxLayout(search_tab)
        st_layout.setSpacing(8)

        hint_lbl = QLabel(
            "Try an alternate, shortened, or Japanese title, or switch metadata providers for this lookup without changing your Settings default."
        )
        hint_lbl.setWordWrap(True)
        hint_lbl.setObjectName("mutedSmall")
        st_layout.addWidget(hint_lbl)

        search_form = QFormLayout()
        search_form.setSpacing(8)

        self.provider_combo = QComboBox()
        ready_providers = available_tv_providers(config)
        self.provider_combo.addItems(ready_providers)
        if config.metadata_provider in ready_providers:
            self.provider_combo.setCurrentText(config.metadata_provider)
        search_form.addRow("Metadata Provider:", self.provider_combo)

        missing_key_providers = [
            name
            for name, key in (("TMDB", config.tmdb_api_key), ("OMDb", config.omdb_api_key))
            if not (key or "").strip()
        ]
        if missing_key_providers:
            hidden_lbl = QLabel(
                f"Hidden (add free API key in Settings to enable): {', '.join(missing_key_providers)}"
            )
            hidden_lbl.setObjectName("mutedSmall")
            search_form.addRow("", hidden_lbl)

        query_row = QWidget()
        qh = QHBoxLayout(query_row)
        qh.setContentsMargins(0, 0, 0, 0)
        qh.setSpacing(6)
        self.query_edit = QLineEdit(initial_query.strip())
        self.query_edit.setPlaceholderText("e.g. Tojima or Kamen Rider Super-1")
        self.query_edit.returnPressed.connect(self._run_search)
        qh.addWidget(self.query_edit, 1)

        self.season_spin = QSpinBox()
        self.season_spin.setRange(1, 99)
        self.season_spin.setValue(max(1, initial_season))
        qh.addWidget(QLabel("Season:"))
        qh.addWidget(self.season_spin)

        self.search_btn = QPushButton("Search")
        self.search_btn.setObjectName("primaryBtn")
        self.search_btn.clicked.connect(self._run_search)
        qh.addWidget(self.search_btn)
        search_form.addRow("Search Title:", query_row)
        st_layout.addLayout(search_form)

        res_group = QGroupBox("Matching Shows")
        rl = QVBoxLayout(res_group)
        rl.setSpacing(6)

        self.matches_combo = QComboBox()
        self.matches_combo.currentIndexChanged.connect(self._on_match_changed)
        rl.addWidget(self.matches_combo)

        self.overview_label = QLabel("Run a search above to see matching shows.")
        self.overview_label.setWordWrap(True)
        self.overview_label.setObjectName("mutedSmall")
        rl.addWidget(self.overview_label)
        st_layout.addWidget(res_group)

        name_group = QGroupBox("Series Name to Use for Folders && Filenames")
        nl = QVBoxLayout(name_group)
        nl.setSpacing(6)

        self.use_matched_radio = QRadioButton("Use the matched provider's title")
        self.use_custom_radio = QRadioButton("Use my custom Series Title:")
        self.use_matched_radio.setChecked(True)
        self.use_matched_radio.toggled.connect(self._sync_name_mode)
        nl.addWidget(self.use_matched_radio)

        custom_row = QHBoxLayout()
        custom_row.setContentsMargins(0, 0, 0, 0)
        custom_row.addWidget(self.use_custom_radio)
        self.custom_title_edit = QLineEdit(initial_query.strip())
        self.custom_title_edit.setPlaceholderText("Folder / filename series title")
        self.custom_title_edit.setEnabled(False)
        custom_row.addWidget(self.custom_title_edit, 1)
        nl.addLayout(custom_row)
        st_layout.addWidget(name_group)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("mutedSmall")
        st_layout.addWidget(self.status_label)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.apply_btn = QPushButton("Fetch Episode Titles && Apply")
        self.apply_btn.setObjectName("approveBtn")
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self._run_fetch_episodes)
        btn_row.addWidget(self.apply_btn)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        st_layout.addLayout(btn_row)
        self.tabs.addTab(search_tab, "1. Online Search")

        # ---- Tab 2: Paste Episode List ----
        paste_tab = QWidget()
        pt_layout = QVBoxLayout(paste_tab)
        pt_layout.setSpacing(8)

        paste_hint = QLabel(
            "Copy an episode list from Wikipedia, Fandom Wiki, IMDb, or plain text and paste it below. "
            "RipDeck auto-parses Wikipedia/Fandom tables, 'S01E13 - Title', numbered lines ('13. Title'), or plain one-per-line titles."
        )
        paste_hint.setWordWrap(True)
        paste_hint.setObjectName("mutedSmall")
        pt_layout.addWidget(paste_hint)

        paste_meta_row = QHBoxLayout()
        paste_meta_row.setSpacing(8)
        paste_meta_row.addWidget(QLabel("Series Title:"))
        self.paste_series_edit = QLineEdit(initial_query.strip())
        self.paste_series_edit.setPlaceholderText("Series title for folders & filenames")
        paste_meta_row.addWidget(self.paste_series_edit, 1)

        paste_meta_row.addWidget(QLabel("Season:"))
        self.paste_season_spin = QSpinBox()
        self.paste_season_spin.setRange(1, 99)
        self.paste_season_spin.setValue(max(1, initial_season))
        paste_meta_row.addWidget(self.paste_season_spin)

        paste_meta_row.addWidget(QLabel("Start Ep # (unnumbered):"))
        self.paste_start_ep_spin = QSpinBox()
        self.paste_start_ep_spin.setRange(1, 9999)
        self.paste_start_ep_spin.setValue(max(1, initial_start_episode))
        self.paste_start_ep_spin.valueChanged.connect(self._refresh_paste_preview)
        paste_meta_row.addWidget(self.paste_start_ep_spin)
        pt_layout.addLayout(paste_meta_row)

        self.paste_edit = QPlainTextEdit()
        self.paste_edit.setPlaceholderText(
            "Example formats:\n"
            "13. Discovered! The Deadly \"Plum-Blossom\" Technique\n"
            "S01E14 - Dogma Annihilation? The Demon Doctor's Laughing Gas\n"
            "Or paste rows directly from a Wikipedia / Fandom episode table..."
        )
        self.paste_edit.textChanged.connect(self._refresh_paste_preview)
        pt_layout.addWidget(self.paste_edit, 1)

        self.paste_preview_label = QLabel("Paste episode titles above to see live parsed preview.")
        self.paste_preview_label.setWordWrap(True)
        self.paste_preview_label.setObjectName("mutedSmall")
        pt_layout.addWidget(self.paste_preview_label)

        paste_btn_row = QHBoxLayout()
        paste_btn_row.addStretch(1)
        self.apply_paste_btn = QPushButton("Apply Pasted Episode Titles")
        self.apply_paste_btn.setObjectName("approveBtn")
        self.apply_paste_btn.setEnabled(False)
        self.apply_paste_btn.clicked.connect(self._apply_pasted_titles)
        paste_btn_row.addWidget(self.apply_paste_btn)

        paste_cancel_btn = QPushButton("Cancel")
        paste_cancel_btn.clicked.connect(self.reject)
        paste_btn_row.addWidget(paste_cancel_btn)
        pt_layout.addLayout(paste_btn_row)
        self.tabs.addTab(paste_tab, "2. Paste Episode List")

    def _refresh_paste_preview(self) -> None:
        parsed = parse_pasted_episode_list(
            self.paste_edit.toPlainText(),
            start_episode=self.paste_start_ep_spin.value(),
        )
        self._pasted_episodes = parsed
        self.apply_paste_btn.setEnabled(bool(parsed))
        if not parsed:
            self.paste_preview_label.setText("Paste episode titles above to see live parsed preview.")
            return
        keys = sorted(parsed.keys())
        sample_parts = [f"E{k:02d}: {parsed[k]}" for k in keys[:3]]
        if len(keys) > 3:
            sample_parts.append(f"... E{keys[-1]:02d}: {parsed[keys[-1]]}")
        self.paste_preview_label.setText(
            f"Parsed {len(keys)} episode(s) (E{keys[0]:02d}–E{keys[-1]:02d}): " + "  |  ".join(sample_parts)
        )

    def _apply_pasted_titles(self) -> None:
        if not self._pasted_episodes:
            return
        series_name = self.paste_series_edit.text().strip() or self.query_edit.text().strip()
        self.selected_series_title = series_name
        self.selected_season = self.paste_season_spin.value()
        self.fetched_episodes = dict(self._pasted_episodes)
        self.selected_provider = "Pasted List"
        self._log(
            f"[meta] [paste] Applied {len(self.fetched_episodes)} pasted episode title(s) for Season {self.selected_season}."
        )
        self.accept()

    def _log(self, msg: str) -> None:
        if callable(self._log_cb):
            self._log_cb(msg)

    def _sync_name_mode(self) -> None:
        self.custom_title_edit.setEnabled(self.use_custom_radio.isChecked())

    def _set_busy(self, busy: bool, status_text: str = "") -> None:
        self.search_btn.setEnabled(not busy)
        self.provider_combo.setEnabled(not busy)
        self.query_edit.setEnabled(not busy)
        self.season_spin.setEnabled(not busy)
        self.apply_btn.setEnabled((not busy) and bool(self._shows))
        if status_text:
            self.status_label.setText(status_text)

    def _run_search(self) -> None:
        query = self.query_edit.text().strip()
        if not query:
            self.status_label.setText("Enter a search term first.")
            return
        provider = self.provider_combo.currentText()
        season = self.season_spin.value()
        self._log(f"[meta] [custom-search] Searching {provider} for '{query}' (Season {season})...")
        self._set_busy(True, f"Searching {provider} for '{query}'...")

        self._worker = MetadataLookupWorker(
            action="search_tv",
            provider=provider,
            query=query,
            season=season,
            tmdb_key=self.config.tmdb_api_key,
            omdb_key=self.config.omdb_api_key,
            parent=self,
        )
        self._worker.shows_found.connect(self._on_shows_found)
        self._worker.error_occurred.connect(self._on_error)
        self._worker.start()

    def _on_shows_found(self, shows: list[ShowSearchResult]) -> None:
        self._shows = list(shows)
        self.matches_combo.blockSignals(True)
        self.matches_combo.clear()
        for s in self._shows:
            self.matches_combo.addItem(s.display_label)
        self.matches_combo.blockSignals(False)

        provider = self.provider_combo.currentText()
        self._log(f"[meta] [custom-search] {provider} returned {len(self._shows)} show match(es).")
        if not self._shows:
            self.overview_label.setText("No matches returned. Try a shorter title or switch providers above.")
            self._set_busy(False, f"No matches found on {provider}.")
            return

        self.matches_combo.setCurrentIndex(0)
        self._on_match_changed(0)
        self._set_busy(False, f"Found {len(self._shows)} match(es) on {provider}. Pick one and click Fetch Episode Titles & Apply.")

    def _on_match_changed(self, idx: int) -> None:
        if 0 <= idx < len(self._shows):
            chosen = self._shows[idx]
            desc = chosen.overview or "(No overview provided)"
            self.overview_label.setText(f"[{chosen.provider} #{chosen.show_id}] {chosen.title} — {desc}")
            self.use_matched_radio.setText(f"Use the matched provider's title ({chosen.title})")
            if not self.custom_title_edit.text().strip():
                self.custom_title_edit.setText(chosen.title)
        else:
            self.overview_label.setText("Run a search above to see matching shows.")
            self.use_matched_radio.setText("Use the matched provider's title")

    def _run_fetch_episodes(self) -> None:
        idx = self.matches_combo.currentIndex()
        if idx < 0 or idx >= len(self._shows):
            return
        chosen = self._shows[idx]
        season = self.season_spin.value()
        self._log(f"[meta] [custom-search] Fetching Season {season} episodes from {chosen.provider} for '{chosen.title}' (ID {chosen.show_id})...")
        self._set_busy(True, f"Fetching Season {season} episode titles from {chosen.provider}...")

        self._worker = MetadataLookupWorker(
            action="fetch_episodes",
            provider=chosen.provider,
            show_id=chosen.show_id,
            season=season,
            tmdb_key=self.config.tmdb_api_key,
            omdb_key=self.config.omdb_api_key,
            parent=self,
        )
        self._worker.episodes_fetched.connect(self._on_episodes_fetched)
        self._worker.error_occurred.connect(self._on_error)
        self._worker.start()

    def _on_episodes_fetched(self, episodes: dict[int, str]) -> None:
        idx = self.matches_combo.currentIndex()
        chosen = self._shows[idx] if 0 <= idx < len(self._shows) else None
        season = self.season_spin.value()
        provider = chosen.provider if chosen else self.provider_combo.currentText()
        self._log(f"[meta] [custom-search] {provider} returned {len(episodes)} episode title(s) for Season {season}.")
        if not episodes:
            self._set_busy(
                False,
                f"{provider} returned 0 episode titles for Season {season}. Try a different Season # or switch providers above.",
            )
            return

        if self.use_custom_radio.isChecked() and self.custom_title_edit.text().strip():
            self.selected_series_title = self.custom_title_edit.text().strip()
        elif chosen is not None:
            self.selected_series_title = chosen.title
        else:
            self.selected_series_title = self.query_edit.text().strip()
        self.selected_season = season
        self.fetched_episodes = dict(episodes)
        self.selected_provider = provider
        self.accept()

    def _on_error(self, msg: str) -> None:
        self._log(f"[meta-error] [custom-search] {msg}")
        self._set_busy(False, f"Lookup error: {msg}")


# ------------------------------------------------------------------ Main Window


class MainWindow(QMainWindow):
    """Main desktop window for RipDeck v3.2."""

    def __init__(
        self,
        config_manager: Optional[ConfigManager] = None,
        profile_manager: Optional[ProfileManager] = None,
        auto_detect_drives: bool = True,
    ) -> None:
        super().__init__()
        self.profile_manager = profile_manager or ProfileManager()
        self.config_manager = config_manager or ConfigManager(profile_manager=self.profile_manager)
        self.config: AppConfig = self.config_manager.load()
        self._file_logger, self._log_file_path = init_file_logger(self.config_manager.base_dir)

        # Per-Drive Scan Cache (Mode A)
        self.discovered_drives: list[OpticalDrive] = []
        self.drive_states: dict[str, DriveScanState] = {}
        self._active_drive_spec: str = "disc:0"

        self.disc_titles: list[DiscTitle] = []
        self.title_checked_ids: set[int] = set()
        self.title_compress_ids: set[int] = set()
        self.title_roles: dict[int, str] = {}
        self.title_extra_types: dict[int, str] = {}
        self.title_extra_names: dict[int, str] = {}
        self.episode_titles: dict[int, str] = {}
        self.queued_max_episodes: dict[tuple[str, int], int] = {}
        self.queued_episode_ranges: dict[tuple[str, int], list[QueuedEpisodeRange]] = {}
        self.queued_extra_max: dict[tuple[str, str], int] = {}
        self._inflight_series_meta: dict[tuple[str, int], tuple[str, dict[int, str]]] = {}

        # Review Queue state (Tab 2)
        self._review_active = False
        self._review_inspection: Optional[MkvInspection] = None
        self._review_item: Optional[PostProcessItem] = None
        self._review_target_episode = 1
        self._review_season = 1
        self._review_title = "Untitled"

        # Tab index constants (workflow order: Rip -> Review -> Compress -> Existing MKV -> Batch Rename -> Jobs)
        self.TAB_RIP = 0
        self.TAB_REVIEW = 1
        self.TAB_COMPRESS = 2
        self.TAB_EXISTING = 3
        self.TAB_RENAME = 4
        self.TAB_JOBS = 5

        # Mode B state (Tab 4 — Isolated Existing MKV)
        self.mode_b_inspection: Optional[MkvInspection] = None
        self._mode_b_single_tracks: list[TrackInfo] = []
        self.mode_b_episode_titles: dict[int, str] = {}
        self.mode_b_join_inspections: list[MkvInspection] = []
        self.mode_b_join_pairs: list[JoinTrackPair] = []

        # Compress Video state (Tab 3 — HandBrakeCLI)
        self._compress_staged_files: list[Path] = []
        self.encode_outcomes: list[EncodeOutcome] = []

        # Batch Rename state (Tab 5 — FileBot-style Drop & Rename)
        self._rename_items: list[RenamePlanItem] = []
        self._rename_episode_titles: dict[int, str] = {}
        self._rename_last_undo: list[tuple[Path, Path]] = []
        self._rename_updating_table: bool = False

        # Session & worker state
        self.session_outcomes: list[TitleOutcome] = []
        self._log_entries: list[str] = []
        self._active_drive_statuses: dict[str, tuple[int, str]] = {}
        self._drive_cards: dict[str, DriveProgressCard] = {}
        self._drive_series_map: dict[str, str] = {}
        self._updating_tables = False
        self._switching_drive = False
        self._syncing_profile_lib = False
        self._updating_manual_rules = False
        self._drive_worker: Optional[DriveScanWorker] = None
        self._disc_workers: dict[str, DiscInfoWorker] = {}
        self._pending_scan_queue: list[str] = []
        self._scan_progress_map: dict[str, tuple[int, str]] = {}
        self._xreveal_popup_shown: bool = False
        self._inspect_worker: Optional[MkvInspectWorker] = None
        self._multi_inspect_worker: Optional[MultiMkvInspectWorker] = None
        self._meta_worker: Optional[MetadataLookupWorker] = None
        self._meta_target_mode: str = "mode_a"
        self._meta_target_disc_spec: str = ""
        self._meta_fetch_active: bool = False
        self._preflight_active: bool = False
        self._preflight_timer: Optional[QTimer] = None
        self._extra_disk_max_cache: dict[tuple[str, str], tuple[float, int]] = {}
        self._start_extra_manual: bool = False
        self._start_extra_manual_dir: str = ""
        self._prompt_on_close_allowed: bool = bool(auto_detect_drives)

        self.queue_manager = QueueManager(self)
        self.queue_manager.set_safe_single_drive_mode(self.config.safe_single_drive_mode)
        self.queue_manager.log_line.connect(self.append_log)
        self.queue_manager.busy_drives_changed.connect(self._on_busy_drives_changed)
        self.queue_manager.drive_cleared.connect(self._on_drive_cleared)
        self.queue_manager.drive_completed.connect(self._on_drive_completed)
        self.queue_manager.drive_aborted.connect(self._on_drive_aborted)
        self.queue_manager.decryption_warning_detected.connect(self._on_decryption_conflict_detected)
        self.queue_manager.drives_remapped.connect(self._on_drives_remapped)
        self.queue_manager.rip_queue_changed.connect(self._on_rip_queue_changed)
        self.queue_manager.drive_progress.connect(self._on_drive_rip_progress)
        self.queue_manager.process_status.connect(self._on_process_status)
        self.queue_manager.process_progress.connect(self._on_process_progress)
        self.queue_manager.queue_size_changed.connect(self._on_queue_size_changed)
        self.queue_manager.jobs_changed.connect(self._on_jobs_changed)
        self.queue_manager.review_requested.connect(self._on_review_requested)
        self.queue_manager.outcome_recorded.connect(self._on_outcome_recorded)
        self.queue_manager.encode_status.connect(self._on_encode_status)
        self.queue_manager.encode_progress.connect(self._on_encode_progress)
        self.queue_manager.encode_queue_changed.connect(self._on_encode_queue_changed)
        self.queue_manager.encode_outcome_recorded.connect(self._on_encode_outcome_recorded)

        self.setWindowTitle("RipDeck — Multi-Drive Blu-ray/DVD Rip, Remux & Compression Pipeline")
        self.setMinimumSize(900, 620)
        self.resize(1360, 900)

        self._build_ui()
        self._load_config_into_ui()
        self._set_manual_audio_sub_state(False)
        self._apply_current_theme()
        self._apply_mode_a_visibility()
        self._apply_mode_b_visibility()
        self._update_profile_tooltips()
        self._update_profile_summary()
        self._update_empty_hint()
        self._update_extra_columns_visibility()
        self._sync_override_chip()
        self._update_mode_a_preview()
        self._update_mode_b_preview()
        self._refresh_tool_warnings()
        self._refresh_jobs_button()
        self._on_active_tab_changed(self.mode_tabs.currentIndex())

        app = QApplication.instance()
        if app is not None and hasattr(app.styleHints(), "colorSchemeChanged"):
            app.styleHints().colorSchemeChanged.connect(self._on_os_color_scheme_changed)

        if auto_detect_drives and _safe_is_file(self.config.makemkv_path):
            QTimer.singleShot(400, self._start_drive_scan)
        if auto_detect_drives:
            QTimer.singleShot(1100, self._check_orphaned_staged_rips)

    def closeEvent(self, event) -> None:
        if self._prompt_on_close_allowed and self.config.prompt_backup_on_close:
            cur_fp = compute_settings_fingerprint(
                self.config_manager.config_path,
                self.profile_manager.profiles_path,
            )
            if cur_fp != (self.config.last_backup_fingerprint or ""):
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Question)
                box.setWindowTitle("Back Up Settings & Profiles?")
                box.setText("Your RipDeck settings or profiles are new or updated since your last backup.")
                box.setInformativeText("Would you like to back up config.json and profiles.json to a folder before closing?")
                backup_btn = box.addButton("Back Up Now...", QMessageBox.ButtonRole.AcceptRole)
                skip_btn = box.addButton("Close Without Backup", QMessageBox.ButtonRole.RejectRole)
                mute_btn = box.addButton("Don't Ask Again", QMessageBox.ButtonRole.DestructiveRole)
                box.setDefaultButton(backup_btn)
                box.exec()
                clicked = box.clickedButton()
                if clicked == backup_btn:
                    self._backup_files_to_folder()
                elif clicked == skip_btn:
                    self.config.last_backup_fingerprint = cur_fp
                    self.config_manager.save(self.config)
                elif clicked == mute_btn:
                    self.config.prompt_backup_on_close = False
                    self.config_manager.save(self.config)
                else:
                    event.ignore()
                    return
        if self._preflight_timer is not None:
            self._preflight_timer.stop()
            self._preflight_timer.deleteLater()
            self._preflight_timer = None
            self._preflight_active = False
        self._pending_scan_queue.clear()
        if self._drive_worker and self._drive_worker.isRunning():
            self._drive_worker.cancel()
        for worker in list(self._disc_workers.values()):
            if worker and worker.isRunning():
                worker.cancel()
        if self._inspect_worker and self._inspect_worker.isRunning():
            self._inspect_worker.cancel()
            self._inspect_worker.wait(3000)
        if self._multi_inspect_worker and self._multi_inspect_worker.isRunning():
            self._multi_inspect_worker.cancel()
            self._multi_inspect_worker.wait(3000)
        if self._meta_worker and self._meta_worker.isRunning():
            self._meta_worker.wait(2000)
        self.queue_manager.shutdown()
        super().closeEvent(event)

    # ------------------------------------------------------------------ UI Construction

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        # 1. Decluttered Global Header Bar + Profile Summary + Collapsible Rip Options
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        app_title = QLabel("RipDeck")
        app_title.setObjectName("appTitle")
        self.tool_badge = QLabel("")
        self.tool_badge.setObjectName("mutedSmall")
        title_box.addWidget(app_title)
        title_box.addWidget(self.tool_badge)
        top_bar.addLayout(title_box)
        top_bar.addStretch(1)

        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(240)
        self.profile_combo.addItems(
            self.profile_manager.visible_profile_names(hide_builtins=self.config.hide_builtin_profiles)
        )
        self.profile_combo.currentTextChanged.connect(self._on_profile_changed)
        self.profile_combo.activated.connect(lambda _idx: self._on_profile_changed(self.profile_combo.currentText()))
        _, prof_pair = _pair("Profile:", self.profile_combo)
        top_bar.addWidget(prof_pair)

        self.profiles_btn = QPushButton("Profiles...")
        self.profiles_btn.setToolTip("Open the Profile Builder to clone, edit, import, or export disc automation rules.")
        self.profiles_btn.clicked.connect(self._open_profile_builder)
        top_bar.addWidget(self.profiles_btn)

        top_bar.addWidget(_vsep())

        self.settings_btn = QPushButton("Settings...")
        self.settings_btn.clicked.connect(self._open_settings)
        top_bar.addWidget(self.settings_btn)

        self.more_menu_btn = QToolButton()
        self.more_menu_btn.setObjectName("menuBtn")
        self.more_menu_btn.setText("More")
        self.more_menu_btn.setToolTip("Theme, backup/restore, and setup wizard")
        self.more_menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more_menu = QMenu(self.more_menu_btn)
        act_theme = more_menu.addAction("Theme && Accent...")
        act_theme.triggered.connect(self._open_theme_dialog)
        act_backup_dir = more_menu.addAction("Back Up Files to Folder...")
        act_backup_dir.triggered.connect(self._backup_files_to_folder)
        act_backup_snap = more_menu.addAction("Backup / Restore Snapshots...")
        act_backup_snap.triggered.connect(lambda: self._open_backup_restore_dialog(self))
        more_menu.addSeparator()
        act_wizard = more_menu.addAction("Run Setup Wizard...")
        act_wizard.triggered.connect(lambda: self._run_setup_wizard_from_settings(self))
        self.more_menu_btn.setMenu(more_menu)
        top_bar.addWidget(self.more_menu_btn)
        root.addLayout(top_bar)

        self.profile_summary_label = QLabel("")
        self.profile_summary_label.setObjectName("accentText")
        self.profile_summary_label.setWordWrap(True)
        root.addWidget(self.profile_summary_label)

        self.rip_options_frame = QFrame()
        self.rip_options_frame.setObjectName("ripOptionsBar")
        self.rip_options_frame.setVisible(True)
        ro_layout = QHBoxLayout(self.rip_options_frame)
        ro_layout.setContentsMargins(10, 5, 10, 5)
        ro_layout.setSpacing(10)

        # Cluster 1: Mux (shared by Tab 1 & Tab 4)
        self._ro_mux_tag = _cluster_tag("Mux:")
        ro_layout.addWidget(self._ro_mux_tag)

        self.keep_signs_cb = QCheckBox("Keep Signs && Songs")
        self.keep_signs_cb.setToolTip("Keep the smaller Forced/Signs & Songs subtitle track alongside Full Dialogue subtitles.")
        self.keep_signs_cb.toggled.connect(self._on_signs_toggle_changed)
        ro_layout.addWidget(self.keep_signs_cb)

        self.pcm_to_flac_cb = QCheckBox("PCM -> FLAC")
        self.pcm_to_flac_cb.setToolTip(f"Losslessly convert kept uncompressed PCM/LPCM audio tracks to smaller FLAC (requires {_FFMPEG_EXE_LABEL}).")
        self.pcm_to_flac_cb.toggled.connect(self._save_ui_prefs)
        ro_layout.addWidget(self.pcm_to_flac_cb)

        # Cluster 2: Disc Rip (Tab 1 only)
        self.direct_rip_cb = QCheckBox("Direct Rip (Skip Remux)")
        self.direct_rip_cb.setToolTip(
            "Movies & Manual (Full Review) only: write MakeMKV directly to the destination share (hidden temp folder -> atomic rename) "
            "and skip mkvmerge post-processing."
        )
        self.direct_rip_cb.toggled.connect(self._on_direct_rip_toggled)
        ro_layout.addWidget(self.direct_rip_cb)

        self._ro_sep1 = _vsep()
        ro_layout.addWidget(self._ro_sep1)
        self._ro_disc_tag = _cluster_tag("Disc:")
        ro_layout.addWidget(self._ro_disc_tag)

        self.manual_review_cb = QCheckBox("Manual Review")
        self.manual_review_cb.setToolTip("Always pause in Tab 2 after ripping to manually confirm audio/subtitle tracks and chapters.")
        self.manual_review_cb.toggled.connect(self._save_ui_prefs)
        ro_layout.addWidget(self.manual_review_cb)

        self.auto_eject_cb = QCheckBox("Auto-Eject")
        self.auto_eject_cb.setToolTip("Automatically eject the optical drive tray as soon as all selected titles finish ripping.")
        self.auto_eject_cb.toggled.connect(self._save_ui_prefs)
        ro_layout.addWidget(self.auto_eject_cb)

        # Cluster 3: Auto-Compress (Tab 1 only)
        self._ro_sep2 = _vsep()
        ro_layout.addWidget(self._ro_sep2)
        self._ro_comp_tag = _cluster_tag("Auto-Compress:")
        ro_layout.addWidget(self._ro_comp_tag)

        self.top_compress_extras_cb = QCheckBox("Extras")
        self.top_compress_extras_cb.setToolTip("Auto-compress newly ripped Extras in the background using Tab 3 (Compress Video) settings.")
        self.top_compress_extras_cb.toggled.connect(lambda checked: self._on_auto_compress_toggled("extras", checked, from_top=True))
        ro_layout.addWidget(self.top_compress_extras_cb)

        self.top_compress_all_cb = QCheckBox("All")
        self.top_compress_all_cb.setToolTip("Auto-compress ALL newly ripped episodes, movies, and extras in the background using Tab 3 (Compress Video) settings.")
        self.top_compress_all_cb.toggled.connect(lambda checked: self._on_auto_compress_toggled("all", checked, from_top=True))
        ro_layout.addWidget(self.top_compress_all_cb)

        ro_layout.addStretch(1)

        self.save_profile_btn = QPushButton("Save to Profile")
        self.save_profile_btn.setToolTip("Save current toggles back to active custom profile, or fork a built-in into a new custom profile.")
        self.save_profile_btn.clicked.connect(self._quick_save_to_profile)
        ro_layout.addWidget(self.save_profile_btn)

        self._ro_disc_only_widgets = [
            self.direct_rip_cb,
            self._ro_sep1,
            self._ro_disc_tag,
            self.manual_review_cb,
            self.auto_eject_cb,
            self._ro_sep2,
            self._ro_comp_tag,
            self.top_compress_extras_cb,
            self.top_compress_all_cb,
            self.save_profile_btn,
        ]
        root.addWidget(self.rip_options_frame)

        # 2. Clean 6-Tab Workflow Workspace
        self.mode_tabs = QTabWidget()
        self.mode_tabs.currentChanged.connect(self._on_active_tab_changed)

        # ---------------- TAB 1: Rip Optical Disc ----------------
        tab_a = QWidget()
        tab_a_layout = QVBoxLayout(tab_a)
        tab_a_layout.setContentsMargins(10, 10, 10, 10)
        tab_a_layout.setSpacing(8)

        drive_row = QHBoxLayout()
        drive_row.setSpacing(8)
        self.drive_combo = QComboBox()
        self.drive_combo.addItem("disc:0", "disc:0")
        self.drive_combo.addItem("disc:1", "disc:1")
        self.drive_combo.setMinimumWidth(340)
        self.drive_combo.currentIndexChanged.connect(self._on_drive_selection_changed)
        self.drive_combo.activated.connect(self._on_drive_activated)
        _, drv_pair = _pair("Drive:", self.drive_combo, expand_widget=True)
        drive_row.addWidget(drv_pair, 1)

        self.detect_drives_btn = QPushButton("Detect Drives")
        self.detect_drives_btn.clicked.connect(self._start_drive_scan)
        drive_row.addWidget(self.detect_drives_btn)

        self.scan_disc_btn = QPushButton("Scan Disc")
        self.scan_disc_btn.setObjectName("primaryBtn")
        self.scan_disc_btn.clicked.connect(self._start_disc_scan)
        drive_row.addWidget(self.scan_disc_btn)

        self.scan_all_btn = QPushButton("Scan All")
        self.scan_all_btn.setToolTip("Scan all idle drives with loaded discs sequentially (one at a time for drive/USB stability)")
        self.scan_all_btn.clicked.connect(self._start_scan_all_drives)
        drive_row.addWidget(self.scan_all_btn)
        tab_a_layout.addLayout(drive_row)

        self.scan_bar_frame = QFrame()
        self.scan_bar_frame.setObjectName("scanBar")
        self.scan_bar_frame.setVisible(False)
        scan_bar_layout = QHBoxLayout(self.scan_bar_frame)
        scan_bar_layout.setContentsMargins(8, 4, 8, 4)
        scan_bar_layout.setSpacing(10)

        self.scan_status_label = QLabel("")
        scan_bar_layout.addWidget(self.scan_status_label, 1)

        self.scan_progress_bar = QProgressBar()
        self.scan_progress_bar.setObjectName("scanProgressBar")
        self.scan_progress_bar.setRange(0, 0)
        self.scan_progress_bar.setFixedHeight(16)
        self.scan_progress_bar.setMinimumWidth(180)
        self.scan_progress_bar.setMaximumWidth(280)
        scan_bar_layout.addWidget(self.scan_progress_bar)

        self.cancel_scan_btn = QPushButton("Cancel Scan")
        self.cancel_scan_btn.setObjectName("dangerBtn")
        self.cancel_scan_btn.clicked.connect(self._cancel_active_scan)
        scan_bar_layout.addWidget(self.cancel_scan_btn)
        tab_a_layout.addWidget(self.scan_bar_frame)

        self.disc_badge_label = QLabel("")
        self.disc_badge_label.setObjectName("accentText")
        self.disc_badge_label.setWordWrap(True)
        self.disc_badge_label.setMinimumWidth(0)
        self.disc_badge_label.setVisible(False)
        tab_a_layout.addWidget(self.disc_badge_label)

        self.xreveal_banner_frame = QFrame()
        self.xreveal_banner_frame.setObjectName("warningBanner")
        self.xreveal_banner_frame.setVisible(False)
        self.xreveal_banner_frame.setStyleSheet(
            "QFrame#warningBanner { background-color: rgba(217, 119, 6, 0.16); "
            "border: 1px solid #d97706; border-radius: 6px; }"
        )
        xb_layout = QHBoxLayout(self.xreveal_banner_frame)
        xb_layout.setContentsMargins(10, 6, 10, 6)
        xb_layout.setSpacing(8)
        self.xreveal_banner_label = QLabel("")
        self.xreveal_banner_label.setWordWrap(True)
        self.xreveal_banner_label.setMinimumWidth(0)
        xb_layout.addWidget(self.xreveal_banner_label, 1)
        self.xreveal_dismiss_btn = QPushButton("Dismiss")
        self.xreveal_dismiss_btn.clicked.connect(lambda: self.xreveal_banner_frame.setVisible(False))
        xb_layout.addWidget(self.xreveal_dismiss_btn)
        tab_a_layout.addWidget(self.xreveal_banner_frame)

        self.empty_hint_frame = QFrame()
        self.empty_hint_frame.setObjectName("emptyHintFrame")
        eh_layout = QHBoxLayout(self.empty_hint_frame)
        eh_layout.setContentsMargins(12, 8, 12, 8)
        eh_lbl = QLabel(
            "Quick Start:   1. Click Detect Drives & Scan Disc   →   2. Verify Series Title & Start Ep # below   →   3. Click Queue Rip"
        )
        eh_lbl.setObjectName("mutedText")
        eh_lbl.setWordWrap(True)
        eh_layout.addWidget(eh_lbl)
        tab_a_layout.addWidget(self.empty_hint_frame)

        self.titles_table = QTableWidget(0, 12)
        self.titles_table.setHorizontalHeaderLabels(
            [
                "Keep",
                "Compress",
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
        for col_idx, width in enumerate((44, 48, 56, 120, 110, 140, 74, 72, 78, 220, 220, 240)):
            th.setSectionResizeMode(col_idx, QHeaderView.ResizeMode.Interactive)
            self.titles_table.setColumnWidth(col_idx, width)
        th.setStretchLastSection(True)
        self.titles_table.setMinimumWidth(0)
        self.titles_table.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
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
        title_actions.addWidget(_vsep())
        title_actions.addWidget(self.auto_select_btn)
        title_actions.addWidget(self.select_all_titles_btn)
        title_actions.addWidget(self.clear_titles_btn)
        title_actions.addWidget(_vsep())
        self.selected_totals_label = QLabel("Selected: 0 titles")
        self.selected_totals_label.setObjectName("accentText")
        title_actions.addWidget(self.selected_totals_label)
        title_actions.addStretch(1)

        self.show_extras_cols_cb = QCheckBox("Show Extra Columns")
        self.show_extras_cols_cb.setToolTip("Show Extra Type and Extra Name columns even when no Extras are currently checked.")
        self.show_extras_cols_cb.toggled.connect(self._update_extra_columns_visibility)
        title_actions.addWidget(self.show_extras_cols_cb)

        self.pause_chapters_cb = QCheckBox("Pause to Review Chapters")
        self.pause_chapters_cb.setChecked(True)
        self.pause_chapters_cb.setToolTip("Pause Multi-Episode (>60m) titles in Tab 2 so you can verify or adjust episode chapter splits.")
        title_actions.addWidget(self.pause_chapters_cb)
        tab_a_layout.addLayout(title_actions)

        # Inline One-Off Manual Audio & Subtitle Rules Panel (per-disc, never persisted)
        self.manual_rules_frame = QFrame()
        self.manual_rules_frame.setObjectName("manualRulesBar")
        mr_outer = QVBoxLayout(self.manual_rules_frame)
        mr_outer.setContentsMargins(10, 5, 10, 5)
        mr_outer.setSpacing(6)

        mr_header = QHBoxLayout()
        mr_header.setSpacing(10)
        self.manual_audio_sub_cb = QCheckBox("Manual Audio && Subtitles (One-Off)")
        self.manual_audio_sub_cb.setToolTip(
            "Override audio & subtitle selection rules for this disc only without creating a profile.\n"
            "Resets when switching profiles, scanning a new disc, or restarting RipDeck."
        )
        self.manual_audio_sub_cb.toggled.connect(self._on_manual_audio_sub_toggled)
        mr_header.addWidget(self.manual_audio_sub_cb)

        self.manual_rules_hint_label = QLabel(
            "Using active profile rules — check to override audio & subtitles for this disc only"
        )
        self.manual_rules_hint_label.setObjectName("mutedSmall")
        self.manual_rules_hint_label.setWordWrap(True)
        mr_header.addWidget(self.manual_rules_hint_label, 1)

        self.manual_rules_reset_btn = QPushButton("Reset to Profile")
        self.manual_rules_reset_btn.setToolTip("Reload audio and subtitle controls from the currently selected profile.")
        self.manual_rules_reset_btn.setVisible(False)
        self.manual_rules_reset_btn.clicked.connect(self._reset_manual_audio_sub_to_profile)
        mr_header.addWidget(self.manual_rules_reset_btn)

        self.manual_rules_save_btn = QPushButton("Save as Profile...")
        self.manual_rules_save_btn.setToolTip("Save these one-off audio and subtitle settings as a new reusable custom profile.")
        self.manual_rules_save_btn.setVisible(False)
        self.manual_rules_save_btn.clicked.connect(self._save_manual_audio_sub_as_profile)
        mr_header.addWidget(self.manual_rules_save_btn)
        mr_outer.addLayout(mr_header)

        self.manual_rules_body = QWidget()
        self.manual_rules_body.setVisible(False)
        mrb_outer = QVBoxLayout(self.manual_rules_body)
        mrb_outer.setContentsMargins(0, 2, 0, 2)
        mrb_outer.setSpacing(6)
        mrb_outer.addWidget(_hsep())

        mr_cols = QHBoxLayout()
        mr_cols.setSpacing(14)

        # Left column: Audio Tracks
        mr_aud_col = QVBoxLayout()
        mr_aud_col.setSpacing(4)
        mr_aud_col.addWidget(_cluster_tag("Audio Tracks (★ = on disc)"))
        self.manual_audio_picker = LanguageMultiPickerWidget("audio")
        self.manual_audio_picker.selection_changed.connect(self._on_manual_audio_sub_field_changed)
        mr_aud_col.addWidget(self.manual_audio_picker)

        mr_aud_opts = QHBoxLayout()
        mr_aud_opts.setSpacing(8)
        mr_aud_opts.addWidget(QLabel("Quality:"))
        self.manual_audio_qual_combo = QComboBox()
        for key, label in AUDIO_QUALITY_OPTIONS:
            self.manual_audio_qual_combo.addItem(label, key)
        self.manual_audio_qual_combo.currentIndexChanged.connect(self._on_manual_audio_sub_field_changed)
        mr_aud_opts.addWidget(self.manual_audio_qual_combo, 1)
        self.manual_exclude_comm_cb = QCheckBox("Drop Commentary")
        self.manual_exclude_comm_cb.setToolTip("Exclude commentary, cast, staff, or director audio tracks.")
        self.manual_exclude_comm_cb.toggled.connect(self._on_manual_audio_sub_field_changed)
        mr_aud_opts.addWidget(self.manual_exclude_comm_cb)
        mr_aud_col.addLayout(mr_aud_opts)
        mr_cols.addLayout(mr_aud_col, 1)

        mr_cols.addWidget(_vsep())

        # Right column: Subtitle Tracks
        mr_sub_col = QVBoxLayout()
        mr_sub_col.setSpacing(4)
        mr_sub_col.addWidget(_cluster_tag("Subtitle Tracks (★ = on disc)"))
        self.manual_sub_picker = LanguageMultiPickerWidget("subtitles")
        self.manual_sub_picker.selection_changed.connect(self._on_manual_audio_sub_field_changed)
        mr_sub_col.addWidget(self.manual_sub_picker)

        mr_sub_opts = QHBoxLayout()
        mr_sub_opts.setSpacing(10)
        self.manual_include_forced_cb = QCheckBox("Keep Forced / Signs")
        self.manual_include_forced_cb.setToolTip("Keep forced-only / Signs & Songs tracks in selected subtitle languages.")
        self.manual_include_forced_cb.toggled.connect(self._on_manual_audio_sub_field_changed)
        mr_sub_opts.addWidget(self.manual_include_forced_cb)
        self.manual_include_cc_cb = QCheckBox("Keep CC / SDH")
        self.manual_include_cc_cb.setToolTip("Keep Closed Caption / SDH subtitle tracks when labeled on disc (best effort).")
        self.manual_include_cc_cb.toggled.connect(self._on_manual_audio_sub_field_changed)
        mr_sub_opts.addWidget(self.manual_include_cc_cb)
        mr_sub_opts.addStretch(1)
        mr_sub_col.addLayout(mr_sub_opts)
        mr_cols.addLayout(mr_sub_col, 1)

        mrb_outer.addLayout(mr_cols)
        mr_outer.addWidget(self.manual_rules_body)
        tab_a_layout.addWidget(self.manual_rules_frame)

        # Mode A Breathable Output & Metadata Group
        out_a = QGroupBox("Output Destination && Naming")
        oa_layout = QVBoxLayout(out_a)
        oa_layout.setSpacing(8)

        # Row 0: Library | wide Series/Movie Title | Fetch Ep Titles (or Year)
        oa_row0 = QHBoxLayout()
        oa_row0.setSpacing(14)
        self.library_mode_combo = QComboBox()
        self.library_mode_combo.addItems(self.config.library_names())
        self.library_mode_combo.currentTextChanged.connect(self._on_library_mode_changed)
        _, lib_pair_a = _pair("Library:", self.library_mode_combo)
        oa_row0.addWidget(lib_pair_a)

        self.series_edit = QLineEdit()
        self.series_edit.setPlaceholderText("e.g. The Apothecary Diaries")
        self.series_edit.textChanged.connect(self._on_mode_a_naming_changed)
        self.series_edit.editingFinished.connect(self._auto_suggest_start_extras)
        self.title_field_label, series_pair_a = _pair("Series Title:", self.series_edit, expand_widget=True)
        oa_row0.addWidget(series_pair_a, 1)

        self.fetch_eps_btn = QPushButton("Fetch Ep Titles")
        self.fetch_eps_btn.clicked.connect(lambda: self._start_tv_lookup("mode_a"))
        oa_row0.addWidget(self.fetch_eps_btn)

        self.custom_search_btn = QPushButton("Custom Search...")
        self.custom_search_btn.setToolTip("Search alternate names or switch metadata providers for this disc")
        self.custom_search_btn.clicked.connect(lambda: self._open_custom_search("mode_a"))
        oa_row0.addWidget(self.custom_search_btn)

        self.movie_year_edit = QLineEdit()
        self.movie_year_edit.setPlaceholderText("1999")
        self.movie_year_edit.setMaximumWidth(75)
        self.movie_year_edit.textChanged.connect(self._on_mode_a_naming_changed)
        self.year_label, self.year_pair_a = _pair("Year:", self.movie_year_edit)
        oa_row0.addWidget(self.year_pair_a)
        oa_layout.addLayout(oa_row0)

        # Row 1: Season + Start Ep (or IMDb lookup) | compact Custom Folder Override
        oa_row1 = QHBoxLayout()
        oa_row1.setSpacing(14)
        self.season_spin = QSpinBox()
        self.season_spin.setRange(1, 99)
        self.season_spin.setValue(1)
        self.season_spin.valueChanged.connect(self._on_mode_a_season_changed)
        self.season_label, self.season_pair_a = _pair("Season #:", self.season_spin)
        oa_row1.addWidget(self.season_pair_a)

        self.start_ep_spin = QSpinBox()
        self.start_ep_spin.setRange(0, 9999)
        self.start_ep_spin.setValue(1)
        self.start_ep_spin.valueChanged.connect(self._on_mode_a_naming_changed)
        self.start_ep_label, self.start_ep_pair_a = _pair("Start Ep #:", self.start_ep_spin)
        oa_row1.addWidget(self.start_ep_pair_a)

        self.imdb_edit = QLineEdit()
        self.imdb_edit.setPlaceholderText("tt0133093 or IMDb URL")
        self.imdb_edit.setMinimumWidth(170)
        self.imdb_edit.textChanged.connect(self._on_mode_a_imdb_changed)
        self.imdb_label, self.imdb_pair_a = _pair("IMDb ID:", self.imdb_edit)
        oa_row1.addWidget(self.imdb_pair_a)

        self.lookup_imdb_btn = QPushButton("Lookup IMDb")
        self.lookup_imdb_btn.clicked.connect(lambda: self._start_movie_lookup("mode_a"))
        self.open_imdb_btn = QPushButton("Open IMDb")
        self.open_imdb_btn.clicked.connect(lambda: self._open_imdb_in_browser(self.series_edit.text()))
        oa_row1.addWidget(self.lookup_imdb_btn)
        oa_row1.addWidget(self.open_imdb_btn)

        self.start_extra_spin = QSpinBox()
        self.start_extra_spin.setRange(1, 9999)
        self.start_extra_spin.setValue(1)
        self.start_extra_spin.setToolTip(
            "Starting number for auto-named Extras (Extra N). Automatically advances past existing "
            "Extra files in the target Extra subfolder on disk and queued drives; edit manually to override."
        )
        self.start_extra_spin.valueChanged.connect(self._on_mode_a_start_extra_changed)
        self.start_extra_label, self.start_extra_pair_a = _pair("Start Extra #:", self.start_extra_spin)
        oa_row1.addWidget(self.start_extra_pair_a)

        oa_row1.addStretch(1)

        # Hidden backing field keeps state-save/restore compatible while UI shows a compact chip + button
        self.output_dir_edit = QLineEdit(out_a)
        self.output_dir_edit.setVisible(False)
        self.output_dir_edit.textChanged.connect(self._on_mode_a_override_text_changed)

        self.override_chip_label = QLabel("")
        self.override_chip_label.setObjectName("overrideChip")
        self.override_chip_label.setVisible(False)
        oa_row1.addWidget(self.override_chip_label)

        self.output_browse_btn = QPushButton("Custom Folder...")
        self.output_browse_btn.setToolTip("Optional: pick a one-off destination folder for this disc instead of the default library root.")
        self.output_browse_btn.clicked.connect(self._browse_mode_a_override)
        oa_row1.addWidget(self.output_browse_btn)

        self.clear_override_btn = QPushButton("Reset")
        self.clear_override_btn.setToolTip("Clear custom folder override and return to Default Root from Settings.")
        self.clear_override_btn.clicked.connect(lambda: self.output_dir_edit.clear())
        self.clear_override_btn.setVisible(False)
        oa_row1.addWidget(self.clear_override_btn)
        oa_layout.addLayout(oa_row1)

        # Row 2: Live Output Preview right beside Queue Rip action button
        oa_layout.addWidget(_hsep())
        oa_row2 = QHBoxLayout()
        oa_row2.setSpacing(12)
        self.preview_label = QLabel("")
        self.preview_label.setObjectName("previewText")
        self.preview_label.setWordWrap(True)
        oa_row2.addWidget(self.preview_label, 1)

        self.start_btn = QPushButton("Queue Rip")
        self.start_btn.setObjectName("approveBtn")
        self.start_btn.setMinimumWidth(135)
        self.start_btn.clicked.connect(self._queue_mode_a_rip)
        oa_row2.addWidget(self.start_btn)
        oa_layout.addLayout(oa_row2)
        tab_a_layout.addWidget(out_a)

        self.mode_tabs.addTab(tab_a, "1. Rip Optical Disc")

        # ---------------- TAB 2: Review Queue ----------------
        tab_rev = QWidget()
        rev_layout = QVBoxLayout(tab_rev)
        rev_layout.setContentsMargins(10, 10, 10, 10)
        rev_layout.setSpacing(8)

        self.review_idle_frame = QFrame()
        self.review_idle_frame.setObjectName("emptyHintFrame")
        ri_layout = QHBoxLayout(self.review_idle_frame)
        ri_layout.setContentsMargins(12, 8, 12, 8)
        self.review_idle_label = QLabel(
            "No ripped titles currently paused for review. Multi-Episode blocks, Manual Track Review, or Drift detections will appear here."
        )
        self.review_idle_label.setObjectName("mutedText")
        self.review_idle_label.setWordWrap(True)
        ri_layout.addWidget(self.review_idle_label)
        rev_layout.addWidget(self.review_idle_frame)

        self.review_banner = QFrame()
        self.review_banner.setObjectName("reviewBanner")
        self.review_banner.setVisible(False)
        rb_layout = QHBoxLayout(self.review_banner)
        rb_layout.setContentsMargins(12, 8, 12, 8)
        rb_layout.setSpacing(10)

        rb_text_col = QVBoxLayout()
        rb_text_col.setSpacing(4)
        self.review_banner_label = QLabel("")
        self.review_banner_label.setWordWrap(True)
        self.review_banner_label.setObjectName("reviewBannerText")
        rb_text_col.addWidget(self.review_banner_label)

        self.review_naming_row = QWidget()
        rn_layout = QHBoxLayout(self.review_naming_row)
        rn_layout.setContentsMargins(0, 2, 0, 2)
        rn_layout.setSpacing(8)
        rn_layout.addWidget(QLabel("Series:"))
        self.review_series_edit = QLineEdit()
        self.review_series_edit.setMinimumWidth(180)
        self.review_series_edit.textChanged.connect(self._on_review_naming_changed)
        rn_layout.addWidget(self.review_series_edit, 1)
        self.review_season_lbl = QLabel("Season:")
        rn_layout.addWidget(self.review_season_lbl)
        self.review_season_spin = QSpinBox()
        self.review_season_spin.setRange(1, 99)
        self.review_season_spin.valueChanged.connect(self._on_review_naming_changed)
        rn_layout.addWidget(self.review_season_spin)
        self.review_start_ep_lbl = QLabel("Start Ep:")
        rn_layout.addWidget(self.review_start_ep_lbl)
        self.review_start_ep_spin = QSpinBox()
        self.review_start_ep_spin.setRange(0, 9999)
        self.review_start_ep_spin.valueChanged.connect(self._on_review_naming_changed)
        rn_layout.addWidget(self.review_start_ep_spin)
        self.review_update_batch_cb = QCheckBox("Update remaining disc numbering")
        self.review_update_batch_cb.setChecked(True)
        self.review_update_batch_cb.setObjectName("reviewBannerCheck")
        self.review_update_batch_cb.setToolTip(
            "Also apply this corrected Series/Season/Episode numbering cursor to subsequent titles from this disc."
        )
        rn_layout.addWidget(self.review_update_batch_cb)
        rb_text_col.addWidget(self.review_naming_row)

        self.review_tip_label = QLabel(
            "Tip: Pick tracks to keep & set Default/Forced on the left, adjust chapter split points on the right, then click Approve & Continue."
        )
        self.review_tip_label.setWordWrap(True)
        self.review_tip_label.setObjectName("reviewBannerText")
        rb_text_col.addWidget(self.review_tip_label)
        rb_layout.addLayout(rb_text_col, 1)

        self.apply_review_to_disc_cb = QCheckBox("Apply track choices to remaining matching titles on this disc")
        self.apply_review_to_disc_cb.setObjectName("reviewBannerCheck")
        rb_layout.addWidget(self.apply_review_to_disc_cb)

        self.review_chapters_toggle_btn = QPushButton("Chapters / Trim End (Optional) ▸")
        self.review_chapters_toggle_btn.setCheckable(True)
        self.review_chapters_toggle_btn.setVisible(False)
        self.review_chapters_toggle_btn.setToolTip(
            "Single-file output (no chapter splits scheduled). Click to expand chapters if you want to inspect them or set Trim End From Ch."
        )
        self.review_chapters_toggle_btn.toggled.connect(self._on_review_chapters_toggled)
        rb_layout.addWidget(self.review_chapters_toggle_btn)

        self.approve_review_btn = QPushButton("Approve & Continue")
        self.approve_review_btn.setObjectName("approveBtn")
        self.approve_review_btn.clicked.connect(self._on_approve_review)
        rb_layout.addWidget(self.approve_review_btn)

        self.skip_review_btn = QPushButton("Skip This Title")
        self.skip_review_btn.clicked.connect(self._on_skip_review)
        rb_layout.addWidget(self.skip_review_btn)
        rev_layout.addWidget(self.review_banner)

        self.rev_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.review_track_widget = TrackTriageWidget("Review Track Triage")
        self.review_track_widget.retriage_requested.connect(self._reapply_review_triage)
        self.review_chapter_widget = ChapterMapperWidget("Review Chapter-to-Episode Mapper")
        self.rev_splitter.addWidget(self.review_track_widget)
        self.rev_splitter.addWidget(self.review_chapter_widget)
        self.rev_splitter.setStretchFactor(0, 1)
        self.rev_splitter.setStretchFactor(1, 1)
        self.rev_splitter.setSizes([660, 660])
        rev_layout.addWidget(self.rev_splitter, 1)

        self.mode_tabs.addTab(tab_rev, "2. Review Queue")

        # ---------------- TAB 4: Process Existing MKV (Isolated!) ----------------
        tab_b = QWidget()
        tab_b_layout = QVBoxLayout(tab_b)
        tab_b_layout.setContentsMargins(10, 10, 10, 10)
        tab_b_layout.setSpacing(8)

        mode_b_bar = QHBoxLayout()
        mode_b_bar.setSpacing(10)
        mode_b_bar.addWidget(QLabel("Mode:"))
        self.mode_b_single_radio = QRadioButton("Single MKV (Remux / Split)")
        self.mode_b_single_radio.setChecked(True)
        self.mode_b_join_radio = QRadioButton("Join Multi-Part Movie (2+ Discs)")
        self.mode_b_join_radio.setToolTip(
            "Combine a 2+ disc movie (e.g. Doctor Zhivago, LOTR Extended) into one seamless MKV with matched audio/subtitles and clean chapters."
        )
        self.mode_b_single_radio.toggled.connect(self._on_mode_b_mode_toggled)
        mode_b_bar.addWidget(self.mode_b_single_radio)
        mode_b_bar.addWidget(self.mode_b_join_radio)
        mode_b_bar.addWidget(_vsep())
        self.mode_b_summary_label = QLabel("No MKV loaded yet. Drop an .mkv file below to inspect tracks and chapters.")
        self.mode_b_summary_label.setObjectName("mutedText")
        self.mode_b_summary_label.setWordWrap(True)
        mode_b_bar.addWidget(self.mode_b_summary_label, 1)
        tab_b_layout.addLayout(mode_b_bar)

        self.mode_b_input_stack = QStackedWidget()
        self.drop_zone = DropZoneWidget()
        self.drop_zone.file_dropped.connect(self.load_existing_mkv)
        self.drop_zone.files_dropped.connect(self._on_drop_zone_multi_files)
        self.mode_b_input_stack.addWidget(self.drop_zone)

        self.mode_b_join_parts_widget = JoinPartsInputWidget()
        self.mode_b_join_parts_widget.add_files_requested.connect(self._add_join_parts)
        self.mode_b_join_parts_widget.reorder_requested.connect(self._reorder_join_parts)
        self.mode_b_join_parts_widget.remove_requested.connect(self._remove_join_part)
        self.mode_b_join_parts_widget.clear_requested.connect(self._clear_join_parts)
        self.mode_b_join_parts_widget.options_changed.connect(self._on_join_options_changed)
        self.mode_b_input_stack.addWidget(self.mode_b_join_parts_widget)
        self._sync_mode_b_input_stack_height()
        tab_b_layout.addWidget(self.mode_b_input_stack)

        # Center workspace gets majority height (mirrors Tab 1 flow: Input -> Inspect/Edit -> Output & Queue)
        b_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.mode_b_track_widget = TrackTriageWidget("Track Triage")
        self.mode_b_track_widget.retriage_requested.connect(self._reapply_mode_b_triage)
        self.mode_b_track_widget.tracks_changed.connect(self._on_mode_b_tracks_changed)

        self.mode_b_right_stack = QStackedWidget()
        self.mode_b_chapter_widget = ChapterMapperWidget("Chapter-to-Episode Mapper")
        self.mode_b_chapter_widget.splits_changed.connect(self._update_mode_b_preview)
        self.mode_b_right_stack.addWidget(self.mode_b_chapter_widget)

        self.mode_b_join_align_widget = JoinTrackAlignmentWidget()
        self.mode_b_join_align_widget.auto_match_requested.connect(self._auto_match_join_tracks_ui)
        self.mode_b_join_align_widget.mapping_changed.connect(self._update_mode_b_preview)
        self.mode_b_right_stack.addWidget(self.mode_b_join_align_widget)

        b_splitter.addWidget(self.mode_b_track_widget)
        b_splitter.addWidget(self.mode_b_right_stack)
        b_splitter.setStretchFactor(0, 1)
        b_splitter.setStretchFactor(1, 1)
        b_splitter.setSizes([660, 660])
        tab_b_layout.addWidget(b_splitter, 1)

        out_b = QGroupBox("Output Destination && Naming")
        ob_layout = QVBoxLayout(out_b)
        ob_layout.setSpacing(8)

        # Row 0: Library | Profile | Series/Movie Title | Fetch Ep Titles (or Year)
        ob_row0 = QHBoxLayout()
        ob_row0.setSpacing(12)
        self.mode_b_library_combo = QComboBox()
        self.mode_b_library_combo.addItems(self.config.library_names())
        self.mode_b_library_combo.currentTextChanged.connect(self._on_mode_b_library_changed)
        _, lib_pair_b = _pair("Library:", self.mode_b_library_combo)
        ob_row0.addWidget(lib_pair_b)

        self.mode_b_profile_combo = QComboBox()
        self.mode_b_profile_combo.addItems(
            self.profile_manager.visible_profile_names(hide_builtins=self.config.hide_builtin_profiles)
        )
        self.mode_b_profile_combo.currentTextChanged.connect(self._on_mode_b_profile_changed)
        self.mode_b_profile_combo.activated.connect(
            lambda _idx: self._on_mode_b_profile_changed(self.mode_b_profile_combo.currentText())
        )
        _, prof_pair_b = _pair("Profile:", self.mode_b_profile_combo)
        ob_row0.addWidget(prof_pair_b)

        self.mode_b_series_edit = QLineEdit()
        self.mode_b_series_edit.setPlaceholderText("e.g. Toradora!")
        self.mode_b_series_edit.textChanged.connect(self._on_mode_b_naming_changed)
        self.mode_b_title_label, series_pair_b = _pair("Series Title:", self.mode_b_series_edit, expand_widget=True)
        ob_row0.addWidget(series_pair_b, 1)

        self.mode_b_fetch_btn = QPushButton("Fetch Ep Titles")
        self.mode_b_fetch_btn.clicked.connect(lambda: self._start_tv_lookup("mode_b"))
        ob_row0.addWidget(self.mode_b_fetch_btn)

        self.mode_b_custom_search_btn = QPushButton("Custom Search...")
        self.mode_b_custom_search_btn.setToolTip("Search alternate names or switch metadata providers for this file")
        self.mode_b_custom_search_btn.clicked.connect(lambda: self._open_custom_search("mode_b"))
        ob_row0.addWidget(self.mode_b_custom_search_btn)

        self.mode_b_year_edit = QLineEdit()
        self.mode_b_year_edit.setPlaceholderText("1999")
        self.mode_b_year_edit.setMaximumWidth(75)
        self.mode_b_year_edit.textChanged.connect(self._on_mode_b_naming_changed)
        self.mode_b_year_label, self.mode_b_year_pair = _pair("Year:", self.mode_b_year_edit)
        ob_row0.addWidget(self.mode_b_year_pair)
        ob_layout.addLayout(ob_row0)

        # Row 1: Season + Start Ep (or IMDb) | Conditional Extra Fields | Custom Folder chip + button
        ob_row1 = QHBoxLayout()
        ob_row1.setSpacing(10)
        self.mode_b_season_spin = QSpinBox()
        self.mode_b_season_spin.setRange(1, 99)
        self.mode_b_season_spin.setValue(1)
        self.mode_b_season_spin.valueChanged.connect(self._on_mode_b_naming_changed)
        self.mode_b_season_label, self.mode_b_season_pair = _pair("Season #:", self.mode_b_season_spin)
        ob_row1.addWidget(self.mode_b_season_pair)

        self.mode_b_start_ep_spin = QSpinBox()
        self.mode_b_start_ep_spin.setRange(0, 9999)
        self.mode_b_start_ep_spin.setValue(1)
        self.mode_b_start_ep_spin.valueChanged.connect(self._on_mode_b_naming_changed)
        self.mode_b_start_ep_label, self.mode_b_start_ep_pair = _pair("Start Ep #:", self.mode_b_start_ep_spin)
        ob_row1.addWidget(self.mode_b_start_ep_pair)

        self.mode_b_imdb_edit = QLineEdit()
        self.mode_b_imdb_edit.setPlaceholderText("tt0133093 or IMDb URL")
        self.mode_b_imdb_edit.setMinimumWidth(160)
        self.mode_b_imdb_edit.textChanged.connect(self._on_mode_b_imdb_changed)
        self.mode_b_imdb_label, self.mode_b_imdb_pair = _pair("IMDb ID:", self.mode_b_imdb_edit)
        ob_row1.addWidget(self.mode_b_imdb_pair)

        self.mode_b_lookup_imdb_btn = QPushButton("Lookup IMDb")
        self.mode_b_lookup_imdb_btn.clicked.connect(lambda: self._start_movie_lookup("mode_b"))
        self.mode_b_open_imdb_btn = QPushButton("Open IMDb")
        self.mode_b_open_imdb_btn.clicked.connect(lambda: self._open_imdb_in_browser(self.mode_b_series_edit.text()))
        ob_row1.addWidget(self.mode_b_lookup_imdb_btn)
        ob_row1.addWidget(self.mode_b_open_imdb_btn)

        ob_row1.addWidget(_vsep())
        self.mode_b_extra_cb = QCheckBox("Save as Extra")
        self.mode_b_extra_cb.setToolTip("Save this file into a Plex/Jellyfin Extra subfolder (e.g. Featurettes, Interviews).")
        self.mode_b_extra_cb.toggled.connect(self._on_mode_b_extra_toggled)
        ob_row1.addWidget(self.mode_b_extra_cb)

        self.mode_b_extra_type_combo = QComboBox()
        self.mode_b_extra_type_combo.addItems(list(PLEX_EXTRA_TYPES))
        self.mode_b_extra_type_combo.setEnabled(False)
        self.mode_b_extra_type_combo.currentTextChanged.connect(self._update_mode_b_preview)
        _, self.mode_b_extra_type_pair = _pair("Type:", self.mode_b_extra_type_combo)
        self.mode_b_extra_type_pair.setVisible(False)
        ob_row1.addWidget(self.mode_b_extra_type_pair)

        self.mode_b_extra_name_edit = QLineEdit()
        self.mode_b_extra_name_edit.setPlaceholderText("Extra Name (e.g. Clean Opening 1)")
        self.mode_b_extra_name_edit.setEnabled(False)
        self.mode_b_extra_name_edit.textChanged.connect(self._update_mode_b_preview)
        _, self.mode_b_extra_name_pair = _pair("Name:", self.mode_b_extra_name_edit, expand_widget=True)
        self.mode_b_extra_name_pair.setVisible(False)
        ob_row1.addWidget(self.mode_b_extra_name_pair, 1)

        ob_row1.addStretch(1)

        # Hidden backing field keeps programmatic override calls compatible while UI shows compact chip + button
        self.mode_b_override_edit = QLineEdit(out_b)
        self.mode_b_override_edit.setVisible(False)
        self.mode_b_override_edit.textChanged.connect(self._sync_mode_b_override_chip)
        self.mode_b_override_edit.textChanged.connect(self._on_mode_b_naming_changed)

        self.mode_b_override_chip_label = QLabel("")
        self.mode_b_override_chip_label.setObjectName("overrideChip")
        self.mode_b_override_chip_label.setVisible(False)
        ob_row1.addWidget(self.mode_b_override_chip_label)

        b_browse_btn = QPushButton("Custom Folder...")
        b_browse_btn.setToolTip("Optional: pick a one-off destination folder instead of the default library root.")
        b_browse_btn.clicked.connect(self._browse_mode_b_override)
        ob_row1.addWidget(b_browse_btn)

        self.mode_b_clear_override_btn = QPushButton("Reset")
        self.mode_b_clear_override_btn.setToolTip("Clear custom folder override and return to Default Root from Settings.")
        self.mode_b_clear_override_btn.clicked.connect(lambda: self.mode_b_override_edit.clear())
        self.mode_b_clear_override_btn.setVisible(False)
        ob_row1.addWidget(self.mode_b_clear_override_btn)
        ob_layout.addLayout(ob_row1)

        ob_layout.addWidget(_hsep())

        # Row 2: Live Output Preview | Compress after mux | Queue MKV button
        ob_row2 = QHBoxLayout()
        ob_row2.setSpacing(12)
        self.mode_b_preview_label = QLabel("")
        self.mode_b_preview_label.setObjectName("previewText")
        self.mode_b_preview_label.setWordWrap(True)
        ob_row2.addWidget(self.mode_b_preview_label, 1)

        self.mode_b_compress_cb = QCheckBox("Compress after mux")
        self.mode_b_compress_cb.setToolTip(
            "Automatically queue the muxed/split MKV output(s) to HandBrakeCLI using your Tab 3 compression settings."
        )
        ob_row2.addWidget(self.mode_b_compress_cb)

        self.mode_b_queue_btn = QPushButton("Queue MKV")
        self.mode_b_queue_btn.setObjectName("approveBtn")
        self.mode_b_queue_btn.setMinimumWidth(135)
        self.mode_b_queue_btn.clicked.connect(self._queue_mode_b_mkv)
        ob_row2.addWidget(self.mode_b_queue_btn)
        ob_layout.addLayout(ob_row2)
        tab_b_layout.addWidget(out_b)

        # ---------------- TAB 3: Compress Video (Optional HandBrakeCLI Post-Encode & Batch) ----------------
        tab_c = QWidget()
        tab_c_layout = QVBoxLayout(tab_c)
        tab_c_layout.setContentsMargins(10, 10, 10, 10)
        tab_c_layout.setSpacing(8)

        # Missing HandBrakeCLI banner (full width)
        self.compress_tool_banner = QFrame()
        self.compress_tool_banner.setObjectName("warningBanner")
        tb_layout = QHBoxLayout(self.compress_tool_banner)
        tb_layout.setContentsMargins(10, 6, 10, 6)
        tb_lbl = QLabel(
            f"<b>Optional Video Compression Engine Not Found:</b> Point RipDeck to <b>{_HANDBRAKE_EXE_LABEL}</b> in Settings to shrink MKVs here or auto-compress after ripping."
        )
        tb_lbl.setWordWrap(True)
        tb_layout.addWidget(tb_lbl, 1)
        tb_settings_btn = QPushButton("Open Settings...")
        tb_settings_btn.clicked.connect(self._open_settings)
        tb_layout.addWidget(tb_settings_btn)
        tab_c_layout.addWidget(self.compress_tool_banner)

        compress_splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Pane (~44%): Settings & Output / Auto-Compress (scrollable on small windows)
        c_left_scroll = QScrollArea()
        c_left_scroll.setWidgetResizable(True)
        c_left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        c_left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        c_left_inner = QWidget()
        c_left_inner.setObjectName("scrollContent")
        c_left_layout = QVBoxLayout(c_left_inner)
        c_left_layout.setContentsMargins(0, 0, 6, 0)
        c_left_layout.setSpacing(8)

        cfg_group = QGroupBox("Compression Preset && Encoding")
        self._compress_cfg_form = QFormLayout(cfg_group)
        cf = self._compress_cfg_form
        cf.setSpacing(8)

        preset_wrap = QWidget()
        preset_wrap.setObjectName("pairWrap")
        pw_v = QVBoxLayout(preset_wrap)
        pw_v.setContentsMargins(0, 0, 0, 0)
        pw_v.setSpacing(3)
        self.compress_preset_combo = QComboBox()
        self.compress_preset_combo.setMinimumWidth(0)
        self.compress_preset_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for preset in BUILTIN_COMPRESSION_PRESETS:
            self.compress_preset_combo.addItem(preset.label, preset.key)
        self.compress_preset_combo.addItem(CUSTOM_JSON_PRESET_LABEL, CUSTOM_JSON_PRESET_KEY)
        self.compress_preset_combo.currentIndexChanged.connect(self._on_compress_preset_changed)
        pw_v.addWidget(self.compress_preset_combo)

        self.compress_preset_desc = QLabel("")
        self.compress_preset_desc.setObjectName("mutedSmall")
        self.compress_preset_desc.setWordWrap(True)
        pw_v.addWidget(self.compress_preset_desc)
        cf.addRow("Quality Preset:", preset_wrap)

        self.compress_enc_row = QWidget()
        self.compress_enc_row.setObjectName("pairWrap")
        enc_v = QVBoxLayout(self.compress_enc_row)
        enc_v.setContentsMargins(0, 0, 0, 0)
        enc_v.setSpacing(3)
        enc_h = QHBoxLayout()
        enc_h.setContentsMargins(0, 0, 0, 0)
        enc_h.setSpacing(10)
        self.compress_encoder_combo = QComboBox()
        self.compress_encoder_combo.setMinimumWidth(0)
        self.compress_encoder_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for key, label in COMPRESSION_ENCODERS:
            self.compress_encoder_combo.addItem(label, key)
        self.compress_encoder_combo.setToolTip("Choose CPU software encoding for smallest files, or AMD / NVIDIA / Intel GPU hardware encoding for much faster speed.")
        self.compress_encoder_combo.currentIndexChanged.connect(self._save_ui_prefs)
        enc_h.addWidget(self.compress_encoder_combo, 1)

        self.compress_rf_spin = QSpinBox()
        self.compress_rf_spin.setRange(14, 30)
        self.compress_rf_spin.setValue(20)
        self.compress_rf_spin.setToolTip("Constant Quality (RF): lower = higher quality & larger file (e.g. 18 archival, 20 balanced, 24 compact extras).")
        self.compress_rf_spin.valueChanged.connect(self._save_ui_prefs)
        _, rf_pair = _pair("RF:", self.compress_rf_spin)
        enc_h.addWidget(rf_pair)
        enc_v.addLayout(enc_h)

        self.compress_hw_hint = QLabel("")
        self.compress_hw_hint.setObjectName("mutedSmall")
        self.compress_hw_hint.setWordWrap(True)
        self.compress_hw_hint.setVisible(False)
        enc_v.addWidget(self.compress_hw_hint)
        cf.addRow("Video Encoder:", self.compress_enc_row)

        self.compress_preserve_grain_cb = QCheckBox(
            "Preserve Film Grain (disable smoothing / no-sao)"
        )
        self.compress_preserve_grain_cb.setToolTip(
            "Retains natural 35mm film grain on older movies and film-shot extras.\n"
            "• Software x265 / x265 10-bit: applies no-sao=1:strong-intra-smoothing=0:deblock=-1,-1.\n"
            "• Software x264: applies --encoder-tune film.\n"
            "• Hardware GPU encoders ignore software grain-tuning flags."
        )
        self.compress_preserve_grain_cb.toggled.connect(self._save_ui_prefs)
        cf.addRow("Film Grain:", self.compress_preserve_grain_cb)

        self.compress_custom_row = QWidget()
        self.compress_custom_row.setObjectName("pairWrap")
        cc_v = QVBoxLayout(self.compress_custom_row)
        cc_v.setContentsMargins(0, 0, 0, 0)
        cc_v.setSpacing(6)
        self.compress_json_edit = QLineEdit()
        self.compress_json_edit.setPlaceholderText("Path to HandBrake presets.json (auto-detects GUI presets)")
        self.compress_json_edit.textChanged.connect(self._on_compress_json_path_changed)
        cc_v.addWidget(self.compress_json_edit)

        cc_btns = QHBoxLayout()
        cc_btns.setContentsMargins(0, 0, 0, 0)
        cc_btns.setSpacing(6)
        cc_gui_btn = QPushButton("Load HandBrake GUI")
        cc_gui_btn.setToolTip("Auto-load your saved custom presets from HandBrake GUI (%APPDATA%\\HandBrake\\presets.json)")
        cc_gui_btn.clicked.connect(self._load_handbrake_gui_presets)
        cc_btns.addWidget(cc_gui_btn)
        cc_browse_btn = QPushButton("Browse .json...")
        cc_browse_btn.clicked.connect(self._browse_compress_json)
        cc_btns.addWidget(cc_browse_btn)
        self.compress_json_preset_combo = QComboBox()
        self.compress_json_preset_combo.setMinimumWidth(140)
        self.compress_json_preset_combo.currentTextChanged.connect(self._save_ui_prefs)
        cc_btns.addWidget(self.compress_json_preset_combo, 1)
        cc_v.addLayout(cc_btns)
        cf.addRow("Custom JSON:", self.compress_custom_row)
        _set_form_row_visible(cf, self.compress_custom_row, False)

        self.compress_audio_combo = QComboBox()
        self.compress_audio_combo.setMinimumWidth(0)
        self.compress_audio_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for key, label in COMPRESSION_AUDIO_MODES:
            self.compress_audio_combo.addItem(label, key)
        self.compress_audio_combo.currentIndexChanged.connect(self._save_ui_prefs)
        cf.addRow("Audio:", self.compress_audio_combo)

        self.compress_keep_subs_cb = QCheckBox("Keep all subtitle tracks && chapters (recommended)")
        self.compress_keep_subs_cb.setChecked(True)
        self.compress_keep_subs_cb.toggled.connect(self._save_ui_prefs)
        cf.addRow("Subtitles:", self.compress_keep_subs_cb)
        c_left_layout.addWidget(cfg_group)

        out_auto_group = QGroupBox("Batch Output && Auto-Compress After Rip")
        oa_g = QVBoxLayout(out_auto_group)
        oa_g.setSpacing(6)

        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        self.compress_output_edit = QLineEdit()
        self.compress_output_edit.setPlaceholderText("Blank = Alongside original as '<Name> [Compressed].mkv'")
        self.compress_output_edit.textChanged.connect(self._save_ui_prefs)
        _, comp_out_pair = _pair("Output:", self.compress_output_edit, expand_widget=True)
        out_row.addWidget(comp_out_pair, 1)
        comp_out_browse = QPushButton("Browse...")
        comp_out_browse.clicked.connect(self._browse_compress_output)
        out_row.addWidget(comp_out_browse)
        comp_out_reset = QPushButton("Reset")
        comp_out_reset.clicked.connect(lambda: self.compress_output_edit.clear())
        out_row.addWidget(comp_out_reset)
        oa_g.addLayout(out_row)

        self.compress_replace_cb = QCheckBox("Replace original file after verified encode")
        self.compress_replace_cb.setToolTip("For manual batch files: overwrite each source MKV once compression succeeds.")
        self.compress_replace_cb.toggled.connect(self._on_compress_replace_toggled)
        oa_g.addWidget(self.compress_replace_cb)

        oa_g.addWidget(_hsep())
        oa_g.addWidget(_cluster_tag("Automatic After Disc Ripping (Optional)"))

        self.auto_compress_extras_cb = QCheckBox("Auto-compress Extras after ripping (save space on bonus features)")
        self.auto_compress_extras_cb.setToolTip("Automatically shrinks newly ripped Extra files using the preset above and safely replaces each file only after verified encode.")
        self.auto_compress_extras_cb.toggled.connect(lambda checked: self._on_auto_compress_toggled("extras", checked, from_top=False))
        oa_g.addWidget(self.auto_compress_extras_cb)

        self.auto_compress_all_cb = QCheckBox("Auto-compress all ripped episodes && movies after muxing")
        self.auto_compress_all_cb.setToolTip("Automatically shrinks every newly ripped episode, movie, and extra in the background without slowing down optical disc ripping.")
        self.auto_compress_all_cb.toggled.connect(lambda checked: self._on_auto_compress_toggled("all", checked, from_top=False))
        oa_g.addWidget(self.auto_compress_all_cb)

        ag_note = QLabel(
            "Runs in a background queue so optical drives keep ripping full speed. Originals are replaced only after a verified encode."
        )
        ag_note.setObjectName("mutedSmall")
        ag_note.setWordWrap(True)
        oa_g.addWidget(ag_note)
        c_left_layout.addWidget(out_auto_group)
        c_left_layout.addStretch(1)

        c_left_scroll.setWidget(c_left_inner)
        compress_splitter.addWidget(c_left_scroll)

        # Right Pane (~56%): Standalone Batch Files (top) & Live Queue (bottom)
        c_right_splitter = QSplitter(Qt.Orientation.Vertical)

        batch_group = QGroupBox("Files to Compress (Standalone Batch)")
        bg_layout = QVBoxLayout(batch_group)
        bg_layout.setSpacing(6)

        self.compress_drop_zone = MultiMkvDropZone()
        self.compress_drop_zone.setMinimumHeight(46)
        self.compress_drop_zone.setMaximumHeight(54)
        self.compress_drop_zone.files_dropped.connect(self._add_compress_files)
        bg_layout.addWidget(self.compress_drop_zone)

        batch_btns = QHBoxLayout()
        batch_btns.setSpacing(6)
        add_files_btn = QPushButton("Add MKVs...")
        add_files_btn.clicked.connect(self._browse_compress_files)
        add_folder_btn = QPushButton("Add Folder...")
        add_folder_btn.clicked.connect(self._browse_compress_folder)
        rm_file_btn = QPushButton("Remove")
        rm_file_btn.clicked.connect(self._remove_selected_staged_compress)
        clr_files_btn = QPushButton("Clear")
        clr_files_btn.clicked.connect(self._clear_staged_compress)
        batch_btns.addWidget(add_files_btn)
        batch_btns.addWidget(add_folder_btn)
        batch_btns.addWidget(rm_file_btn)
        batch_btns.addWidget(clr_files_btn)
        batch_btns.addStretch(1)
        self.start_compress_btn = QPushButton("Start Compression")
        self.start_compress_btn.setObjectName("approveBtn")
        self.start_compress_btn.setMinimumWidth(140)
        self.start_compress_btn.clicked.connect(self._start_batch_compression)
        batch_btns.addWidget(self.start_compress_btn)
        bg_layout.addLayout(batch_btns)

        self.compress_staged_table = QTableWidget(0, 3)
        self.compress_staged_table.setHorizontalHeaderLabels(["File", "Size", "Location"])
        self.compress_staged_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.compress_staged_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.compress_staged_table.verticalHeader().setVisible(False)
        self.compress_staged_table.setMinimumHeight(100)
        csh = self.compress_staged_table.horizontalHeader()
        csh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        csh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        csh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        bg_layout.addWidget(self.compress_staged_table, 1)
        c_right_splitter.addWidget(batch_group)

        queue_group = QGroupBox("Live Compression Queue && Progress")
        qg_layout = QVBoxLayout(queue_group)
        qg_layout.setSpacing(6)

        q_prog_row = QHBoxLayout()
        q_prog_row.setSpacing(8)
        self.compress_progress_bar = QProgressBar()
        self.compress_progress_bar.setRange(0, 100)
        self.compress_progress_bar.setValue(0)
        self.compress_progress_bar.setMinimumWidth(180)
        q_prog_row.addWidget(self.compress_progress_bar)

        self.compress_status_label = QLabel("Compression queue idle.")
        self.compress_status_label.setObjectName("mutedText")
        q_prog_row.addWidget(self.compress_status_label, 1)
        qg_layout.addLayout(q_prog_row)

        q_btn_row = QHBoxLayout()
        q_btn_row.setSpacing(6)
        self.remove_compress_btn = QPushButton("Remove Queued")
        self.remove_compress_btn.setEnabled(False)
        self.remove_compress_btn.clicked.connect(self._remove_selected_queued_compress)
        q_btn_row.addWidget(self.remove_compress_btn)

        self.cancel_compress_one_btn = QPushButton("Cancel Current")
        self.cancel_compress_one_btn.setEnabled(False)
        self.cancel_compress_one_btn.clicked.connect(self.queue_manager.cancel_current_encode)
        q_btn_row.addWidget(self.cancel_compress_one_btn)

        self.cancel_compress_all_btn = QPushButton("Cancel All")
        self.cancel_compress_all_btn.setObjectName("dangerBtn")
        self.cancel_compress_all_btn.setEnabled(False)
        self.cancel_compress_all_btn.clicked.connect(self.queue_manager.cancel_all_encodes)
        q_btn_row.addWidget(self.cancel_compress_all_btn)
        q_btn_row.addStretch(1)
        qg_layout.addLayout(q_btn_row)

        self.compress_queue_table = QTableWidget(0, 5)
        self.compress_queue_table.setHorizontalHeaderLabels(["State", "File", "Origin", "Preset", "Result / Space Saved"])
        self.compress_queue_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.compress_queue_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.compress_queue_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.compress_queue_table.verticalHeader().setVisible(False)
        self.compress_queue_table.setMinimumHeight(100)
        cqh = self.compress_queue_table.horizontalHeader()
        cqh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        cqh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        cqh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        cqh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        cqh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        qg_layout.addWidget(self.compress_queue_table, 1)
        c_right_splitter.addWidget(queue_group)

        c_right_splitter.setStretchFactor(0, 1)
        c_right_splitter.setStretchFactor(1, 1)
        compress_splitter.addWidget(c_right_splitter)

        compress_splitter.setStretchFactor(0, 44)
        compress_splitter.setStretchFactor(1, 56)
        compress_splitter.setSizes([590, 730])
        tab_c_layout.addWidget(compress_splitter, 1)

        # ---------------- TAB 5: Batch Rename (FileBot-Style Drop -> Configure -> Preview -> Apply) ----------------
        tab_ren = QWidget()
        tab_ren_layout = QVBoxLayout(tab_ren)
        tab_ren_layout.setContentsMargins(10, 10, 10, 10)
        tab_ren_layout.setSpacing(8)

        # 1. Drop Zone + File Management Toolbar
        self.rename_drop_zone = MultiMkvDropZone(
            extensions=VIDEO_EXTENSIONS,
            prompt_text="Drag and drop video files or folders here (.mkv, .mp4, .m4v, .avi, .ts, .mov) to preview Plex/Jellyfin names.",
        )
        self.rename_drop_zone.setMinimumHeight(46)
        self.rename_drop_zone.setMaximumHeight(54)
        self.rename_drop_zone.files_dropped.connect(self._add_rename_files)
        tab_ren_layout.addWidget(self.rename_drop_zone)

        ren_btns = QHBoxLayout()
        ren_btns.setSpacing(6)
        ren_add_files = QPushButton("Add Files...")
        ren_add_files.clicked.connect(self._browse_rename_files)
        ren_add_folder = QPushButton("Add Folder...")
        ren_add_folder.clicked.connect(self._browse_rename_folder)
        ren_rm_btn = QPushButton("Remove Selected")
        ren_rm_btn.clicked.connect(self._remove_selected_rename_rows)
        ren_clr_btn = QPushButton("Clear List")
        ren_clr_btn.clicked.connect(self._clear_rename_list)
        ren_btns.addWidget(ren_add_files)
        ren_btns.addWidget(ren_add_folder)
        ren_btns.addWidget(ren_rm_btn)
        ren_btns.addWidget(ren_clr_btn)
        ren_btns.addStretch(1)

        self.rename_autodetect_cb = QCheckBox("Auto-detect Ep # from filename")
        self.rename_autodetect_cb.setChecked(True)
        self.rename_autodetect_cb.setToolTip(
            "Automatically read SxxExx, NxNN, or Ep ## from dropped filenames; falls back to sequential numbering from Start Ep #."
        )
        self.rename_autodetect_cb.toggled.connect(self._reapply_rename_episode_numbers)
        ren_btns.addWidget(self.rename_autodetect_cb)
        tab_ren_layout.addLayout(ren_btns)

        # 2. Target Naming & Metadata
        ren_ctrl = QGroupBox("Target Naming && Metadata")
        rc_row = QHBoxLayout(ren_ctrl)
        rc_row.setSpacing(8)
        self.rename_library_combo = QComboBox()
        self.rename_library_combo.addItems(self.config.library_names())
        self.rename_library_combo.currentTextChanged.connect(self._on_rename_library_changed)
        _, ren_lib_pair = _pair("Library:", self.rename_library_combo)
        rc_row.addWidget(ren_lib_pair)

        self.rename_series_edit = QLineEdit()
        self.rename_series_edit.setPlaceholderText("Series or Movie Title (auto-guessed from folder when dropped)")
        self.rename_series_edit.textChanged.connect(self._refresh_rename_preview)
        self.rename_title_label, ren_title_pair = _pair("Series:", self.rename_series_edit, expand_widget=True)
        rc_row.addWidget(ren_title_pair, 3)

        self.rename_season_spin = QSpinBox()
        self.rename_season_spin.setRange(0, 99)
        self.rename_season_spin.setValue(1)
        self.rename_season_spin.valueChanged.connect(self._refresh_rename_preview)
        _, self.rename_season_pair = _pair("Season:", self.rename_season_spin)
        rc_row.addWidget(self.rename_season_pair)

        self.rename_start_ep_spin = QSpinBox()
        self.rename_start_ep_spin.setRange(0, 999)
        self.rename_start_ep_spin.setValue(1)
        self.rename_start_ep_spin.valueChanged.connect(self._reapply_rename_episode_numbers)
        _, self.rename_start_ep_pair = _pair("Start Ep:", self.rename_start_ep_spin)
        rc_row.addWidget(self.rename_start_ep_pair)

        self.rename_lookup_tv_btn = QPushButton("Lookup Episodes")
        self.rename_lookup_tv_btn.setToolTip("Fetch episode titles using TMDB, OMDb, Jikan, or TVMaze")
        self.rename_lookup_tv_btn.clicked.connect(lambda: self._start_tv_lookup("rename"))
        rc_row.addWidget(self.rename_lookup_tv_btn)

        self.rename_custom_search_btn = QPushButton("Custom Search / Paste...")
        self.rename_custom_search_btn.setToolTip("Search alternate show names or paste an episode list from any webpage")
        self.rename_custom_search_btn.clicked.connect(lambda: self._open_custom_search("rename"))
        rc_row.addWidget(self.rename_custom_search_btn)

        self.rename_year_edit = QLineEdit()
        self.rename_year_edit.setPlaceholderText("Year")
        self.rename_year_edit.setMaximumWidth(70)
        self.rename_year_edit.textChanged.connect(self._refresh_rename_preview)
        _, self.rename_year_pair = _pair("Year:", self.rename_year_edit)
        rc_row.addWidget(self.rename_year_pair)

        self.rename_imdb_edit = QLineEdit()
        self.rename_imdb_edit.setPlaceholderText("tt1234567")
        self.rename_imdb_edit.setMaximumWidth(110)
        self.rename_imdb_edit.textChanged.connect(self._refresh_rename_preview)
        _, self.rename_imdb_pair = _pair("IMDb:", self.rename_imdb_edit)
        rc_row.addWidget(self.rename_imdb_pair)

        self.rename_lookup_imdb_btn = QPushButton("Lookup IMDb")
        self.rename_lookup_imdb_btn.clicked.connect(lambda: self._start_movie_lookup("rename"))
        rc_row.addWidget(self.rename_lookup_imdb_btn)

        rc_row.addWidget(_vsep())
        self.rename_move_cb = QCheckBox("Move into Library folder")
        self.rename_move_cb.setToolTip(
            "Unchecked (default): rename files safely in their current folder.\n"
            "Checked: organize into <Library Root>\\<Series>\\Season XX\\ or <Movie> (Year) {imdb-tt...}\\."
        )
        self.rename_move_cb.toggled.connect(self._refresh_rename_preview)
        rc_row.addWidget(self.rename_move_cb)
        tab_ren_layout.addWidget(ren_ctrl)

        # 3. Preview Table
        self.rename_table = QTableWidget(0, 6)
        self.rename_table.setHorizontalHeaderLabels(
            ["Use", "Current File", "Role", "Ep # / Extra Name", "New Filename / Destination", "Status"]
        )
        self.rename_table.setAlternatingRowColors(True)
        self.rename_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.rename_table.verticalHeader().setVisible(False)
        self.rename_table.itemChanged.connect(self._on_rename_table_item_changed)
        rh = self.rename_table.horizontalHeader()
        rh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        rh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        rh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        rh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        rh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        rh.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        tab_ren_layout.addWidget(self.rename_table, 1)

        # 4. Bottom Action Bar
        tab_ren_layout.addWidget(_hsep())
        ren_footer = QHBoxLayout()
        ren_footer.setSpacing(10)
        self.rename_summary_label = QLabel("Drop video files or folders above to preview clean Plex/Jellyfin filenames.")
        self.rename_summary_label.setObjectName("accentText")
        self.rename_summary_label.setWordWrap(True)
        ren_footer.addWidget(self.rename_summary_label, 1)

        self.rename_undo_btn = QPushButton("Undo Last Batch")
        self.rename_undo_btn.setEnabled(False)
        self.rename_undo_btn.setToolTip("Revert the most recent batch rename back to its original filenames/locations")
        self.rename_undo_btn.clicked.connect(self._undo_last_rename_batch)
        ren_footer.addWidget(self.rename_undo_btn)

        self.rename_apply_btn = QPushButton("Apply Renames")
        self.rename_apply_btn.setObjectName("approveBtn")
        self.rename_apply_btn.setMinimumWidth(140)
        self.rename_apply_btn.setEnabled(False)
        self.rename_apply_btn.clicked.connect(self._apply_rename_batch)
        ren_footer.addWidget(self.rename_apply_btn)
        tab_ren_layout.addLayout(ren_footer)

        # ---------------- TAB 6: Unified Jobs Dashboard & Filterable Live Log ----------------
        tab_j = QWidget()
        tab_j_layout = QVBoxLayout(tab_j)
        tab_j_layout.setContentsMargins(10, 10, 10, 10)
        tab_j_layout.setSpacing(8)

        self.jobs_summary_label = QLabel("All queues idle.")
        self.jobs_summary_label.setObjectName("accentText")
        self.jobs_summary_label.setWordWrap(True)
        tab_j_layout.addWidget(self.jobs_summary_label)

        jobs_splitter = QSplitter(Qt.Orientation.Vertical)

        # Top pane: Active & Queued Work (Rips + Mux + Compression)
        active_box = QGroupBox("Active && Queued Work (Rip / Mux / Compress)")
        ab_layout = QVBoxLayout(active_box)
        ab_layout.setSpacing(6)
        self.jobs_active_table = QTableWidget(0, 5)
        self.jobs_active_table.setHorizontalHeaderLabels(
            ["Stage", "Status", "Source / Drive", "Title / Target", "Details"]
        )
        self.jobs_active_table.setAlternatingRowColors(True)
        self.jobs_active_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.jobs_active_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.jobs_active_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.jobs_active_table.verticalHeader().setVisible(False)
        jah = self.jobs_active_table.horizontalHeader()
        for col_idx, width in enumerate((80, 160, 120, 260, 280)):
            jah.setSectionResizeMode(col_idx, QHeaderView.ResizeMode.Interactive)
            self.jobs_active_table.setColumnWidth(col_idx, width)
        jah.setStretchLastSection(True)
        self.jobs_active_table.setMinimumWidth(0)
        self.jobs_active_table.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        ab_layout.addWidget(self.jobs_active_table, 1)

        ab_btns = QHBoxLayout()
        self.jobs_skip_btn = QPushButton("Remove / Skip Selected")
        self.jobs_skip_btn.setToolTip(
            "Drop a waiting Rip title, skip the actively ripping title, remove a waiting Mux/Compress job, or cancel the active encode."
        )
        self.jobs_skip_btn.setEnabled(False)
        self.jobs_skip_btn.clicked.connect(self._on_jobs_skip_selected)
        ab_btns.addWidget(self.jobs_skip_btn)

        self.jobs_adjust_ep_btn = QPushButton("Adjust Next Ep #...")
        self.jobs_adjust_ep_btn.setToolTip(
            "Override the next episode number for the selected Mux item's disc batch."
        )
        self.jobs_adjust_ep_btn.setEnabled(False)
        self.jobs_adjust_ep_btn.clicked.connect(self._on_jobs_adjust_batch_episode)
        ab_btns.addWidget(self.jobs_adjust_ep_btn)

        ab_btns.addStretch(1)
        ab_layout.addLayout(ab_btns)
        jobs_splitter.addWidget(active_box)

        # Middle pane: Completed / Session History
        done_box = QGroupBox("Completed && Session History")
        db_layout = QVBoxLayout(done_box)
        db_layout.setSpacing(6)
        self.jobs_done_table = QTableWidget(0, 6)
        self.jobs_done_table.setHorizontalHeaderLabels(
            ["Time", "Stage", "Title", "Status", "Output / Savings", "Destination"]
        )
        self.jobs_done_table.setAlternatingRowColors(True)
        self.jobs_done_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.jobs_done_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.jobs_done_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.jobs_done_table.verticalHeader().setVisible(False)
        jdh = self.jobs_done_table.horizontalHeader()
        for col_idx, width in enumerate((80, 90, 200, 95, 240, 260)):
            jdh.setSectionResizeMode(col_idx, QHeaderView.ResizeMode.Interactive)
            self.jobs_done_table.setColumnWidth(col_idx, width)
        jdh.setStretchLastSection(True)
        self.jobs_done_table.setMinimumWidth(0)
        self.jobs_done_table.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        db_layout.addWidget(self.jobs_done_table, 1)

        db_btns = QHBoxLayout()
        self.jobs_open_folder_btn = QPushButton("Open Output Folder")
        self.jobs_open_folder_btn.setToolTip("Open the selected completed item's destination folder in Explorer")
        self.jobs_open_folder_btn.clicked.connect(self._on_jobs_open_output_folder)
        self.jobs_load_staging_btn = QPushButton("Load Staged MKV in Tab 4")
        self.jobs_load_staging_btn.setToolTip("Load a preserved staging MKV into Tab 4 (Process Existing MKV)")
        self.jobs_load_staging_btn.clicked.connect(self._on_jobs_load_staging)
        db_btns.addWidget(self.jobs_open_folder_btn)
        db_btns.addWidget(self.jobs_load_staging_btn)
        db_btns.addStretch(1)
        db_layout.addLayout(db_btns)
        jobs_splitter.addWidget(done_box)

        # Bottom pane: Shared Filterable Live Log
        log_box = QGroupBox("Live Log (All Tabs)")
        lb_layout = QVBoxLayout(log_box)
        lb_layout.setSpacing(6)
        log_bar = QHBoxLayout()
        self.log_filter_combo = QComboBox()
        self.log_filter_combo.addItems(
            [
                "All",
                "Important (Done / Warnings / Errors)",
                "Rip (MakeMKV)",
                "Mux (mkvmerge / ffmpeg)",
                "Compress (HandBrake)",
            ]
        )
        self.log_filter_combo.currentTextChanged.connect(self._rebuild_filtered_log)
        _, lf_pair = _pair("Filter:", self.log_filter_combo)
        log_bar.addWidget(lf_pair)
        log_bar.addStretch(1)
        self.clear_log_btn = QPushButton("Clear")
        self.clear_log_btn.clicked.connect(self._clear_log)
        self.copy_log_btn = QPushButton("Copy")
        self.copy_log_btn.clicked.connect(self._copy_log)
        self.open_logs_btn = QPushButton("Open Logs Folder")
        self.open_logs_btn.setToolTip("Open the rotating file logs folder for troubleshooting")
        self.open_logs_btn.clicked.connect(self._open_log_folder)
        log_bar.addWidget(self.clear_log_btn)
        log_bar.addWidget(self.copy_log_btn)
        log_bar.addWidget(self.open_logs_btn)
        lb_layout.addLayout(log_bar)

        self.log_console = QPlainTextEdit()
        self.log_console.setReadOnly(True)
        self.log_console.setMaximumBlockCount(4000)
        self.log_console.setFont(QFont("Consolas", 10))
        lb_layout.addWidget(self.log_console, 1)
        jobs_splitter.addWidget(log_box)

        jobs_splitter.setStretchFactor(0, 3)
        jobs_splitter.setStretchFactor(1, 3)
        jobs_splitter.setStretchFactor(2, 4)
        tab_j_layout.addWidget(jobs_splitter, 1)

        # Add remaining tabs in workflow order:
        # 1. Rip Optical Disc | 2. Review Queue | 3. Compress Video | 4. Process Existing MKV | 5. Batch Rename | 6. Jobs & Log
        self.mode_tabs.addTab(tab_c, "3. Compress Video")
        self.mode_tabs.addTab(tab_b, "4. Process Existing MKV")
        self.mode_tabs.addTab(tab_ren, "5. Batch Rename")
        self.mode_tabs.addTab(tab_j, "6. Jobs && Log")
        root.addWidget(self.mode_tabs, 1)

        # 3. Auto-Growing 2-Column Active Rips Grid + Post-Process & Auto-Hiding Compress Footer
        footer_frame = QFrame()
        fl = QGridLayout(footer_frame)
        fl.setContentsMargins(0, 4, 0, 0)
        fl.setSpacing(6)
        fl.setColumnStretch(2, 1)
        fl.setColumnStretch(3, 1)

        # Row 0: Optical Drive Rip Progress (idle label OR auto-growing 2-column DriveProgressCard grid)
        fl.addWidget(QLabel("Active Rips:"), 0, 0)
        rips_holder = QWidget()
        rips_holder.setObjectName("pairWrap")
        rips_holder_layout = QVBoxLayout(rips_holder)
        rips_holder_layout.setContentsMargins(0, 0, 0, 0)
        rips_holder_layout.setSpacing(2)

        self.rip_idle_label = QLabel("Idle — no optical drives ripping.")
        self.rip_idle_label.setObjectName("mutedText")
        rips_holder_layout.addWidget(self.rip_idle_label)

        self.active_drives_scroll = QScrollArea()
        self.active_drives_scroll.setWidgetResizable(True)
        self.active_drives_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.active_drives_scroll.setVisible(False)
        scroll_content = QWidget()
        scroll_content.setObjectName("scrollContent")
        self.active_drives_grid = QGridLayout(scroll_content)
        self.active_drives_grid.setContentsMargins(0, 0, 0, 0)
        self.active_drives_grid.setSpacing(6)
        self.active_drives_grid.setColumnStretch(0, 1)
        self.active_drives_grid.setColumnStretch(1, 1)
        self.active_drives_scroll.setWidget(scroll_content)
        rips_holder_layout.addWidget(self.active_drives_scroll)
        fl.addWidget(rips_holder, 0, 1, 1, 3)

        self.report_btn = QPushButton("Jobs (0)")
        self.report_btn.setToolTip("Switch to Tab 6 (Jobs & Log) to view all active, queued, and completed work")
        self.report_btn.clicked.connect(self._open_session_report)
        fl.addWidget(self.report_btn, 0, 4)

        self.cancel_btn = QPushButton("Cancel All")
        self.cancel_btn.setObjectName("dangerBtn")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel_active_work)
        fl.addWidget(self.cancel_btn, 0, 5)

        # Row 1: Sequential Post-Processing Queue Progress
        fl.addWidget(QLabel("Post-Process:"), 1, 0)
        self.process_progress_bar = QProgressBar()
        self.process_progress_bar.setObjectName("processBar")
        self.process_progress_bar.setRange(0, 100)
        self.process_progress_bar.setValue(0)
        self.process_progress_bar.setMinimumWidth(200)
        fl.addWidget(self.process_progress_bar, 1, 1)

        self.process_status_label = QLabel("Queue idle (0 pending).")
        self.process_status_label.setObjectName("successText")
        self.process_status_label.setMinimumWidth(0)
        self.process_status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        fl.addWidget(self.process_status_label, 1, 2, 1, 4)

        # Row 2: Auto-Hiding Video Compression Progress (only visible while encoding or queued)
        self.footer_compress_label = QLabel("Compress:")
        self.footer_compress_bar = QProgressBar()
        self.footer_compress_bar.setRange(0, 100)
        self.footer_compress_bar.setValue(0)
        self.footer_compress_bar.setMinimumWidth(200)
        self.footer_compress_status = QLabel("Compression queue idle.")
        self.footer_compress_status.setObjectName("accentText")
        self.footer_compress_status.setMinimumWidth(0)
        self.footer_compress_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        fl.addWidget(self.footer_compress_label, 2, 0)
        fl.addWidget(self.footer_compress_bar, 2, 1)
        fl.addWidget(self.footer_compress_status, 2, 2, 1, 4)
        for w in (self.footer_compress_label, self.footer_compress_bar, self.footer_compress_status):
            w.setVisible(False)

        root.addWidget(footer_frame)

    # ------------------------------------------------------------------ Config, Profiles & Visibility

    def _get_library(self, lib_name: str) -> LibraryDestination:
        return self.config.get_library(lib_name)

    def _is_movie_library(self, lib_name: str) -> bool:
        return self._get_library(lib_name).kind == "Movie"

    def _refresh_library_combos(self) -> None:
        names = self.config.library_names()
        for combo in (self.library_mode_combo, self.mode_b_library_combo, self.rename_library_combo):
            cur = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(names)
            resolved = self.config.get_library(cur or self.config.last_library_mode).name
            combo.setCurrentText(resolved)
            combo.blockSignals(False)

    def _load_config_into_ui(self) -> None:
        widgets = (
            self.library_mode_combo,
            self.profile_combo,
            self.manual_review_cb,
            self.keep_signs_cb,
            self.pcm_to_flac_cb,
            self.auto_eject_cb,
            self.top_compress_extras_cb,
            self.top_compress_all_cb,
            self.direct_rip_cb,
            self.series_edit,
            self.season_spin,
            self.start_ep_spin,
            self.movie_year_edit,
            self.imdb_edit,
            self.output_dir_edit,
            self.mode_b_library_combo,
            self.mode_b_profile_combo,
            self.rename_library_combo,
            self.auto_compress_extras_cb,
            self.auto_compress_all_cb,
            self.compress_preset_combo,
            self.compress_encoder_combo,
            self.compress_rf_spin,
            self.compress_preserve_grain_cb,
            self.compress_json_edit,
            self.compress_json_preset_combo,
            self.compress_audio_combo,
            self.compress_keep_subs_cb,
            self.compress_output_edit,
            self.compress_replace_cb,
        )
        for w in widgets:
            w.blockSignals(True)
        try:
            lib_names = self.config.library_names()
            visible = self.profile_manager.visible_profile_names(hide_builtins=self.config.hide_builtin_profiles)
            for combo in (self.library_mode_combo, self.mode_b_library_combo, self.rename_library_combo):
                combo.clear()
                combo.addItems(lib_names)
            resolved_lib = self.config.get_library(self.config.last_library_mode).name
            self.library_mode_combo.setCurrentText(resolved_lib)
            self.mode_b_library_combo.setCurrentText(resolved_lib)
            self.rename_library_combo.setCurrentText(resolved_lib)
            prof_name = self.profile_manager.get(self.config.active_profile).name
            for combo in (self.profile_combo, self.mode_b_profile_combo):
                combo.clear()
                combo.addItems(visible)
                if prof_name in visible:
                    combo.setCurrentText(prof_name)
                elif visible:
                    combo.setCurrentIndex(0)
            active_prof = self.profile_manager.get(self.profile_combo.currentText())
            reconciled_lib = self._resolve_target_library_for_profile(active_prof, resolved_lib)
            if reconciled_lib and reconciled_lib != resolved_lib:
                resolved_lib = reconciled_lib
                self.library_mode_combo.setCurrentText(resolved_lib)
                self.mode_b_library_combo.setCurrentText(resolved_lib)
                self.config.last_library_mode = resolved_lib
            self.manual_review_cb.setChecked(self.config.force_manual_review)
            self.keep_signs_cb.setChecked(self.config.keep_signs_and_songs)
            self.pcm_to_flac_cb.setChecked(self.config.convert_pcm_to_flac)
            self.auto_eject_cb.setChecked(self.config.auto_eject_after_rip)
            self.direct_rip_cb.setChecked(self.config.direct_rip_skip_remux)
            self.series_edit.setText(self.config.last_series_title)
            self.season_spin.setValue(max(1, self.config.last_season))
            self.start_ep_spin.setValue(max(0, self.config.last_start_episode))
            self.movie_year_edit.setText(self.config.last_movie_year)
            self.imdb_edit.setText(self.config.last_imdb_id)
            self.output_dir_edit.setText(self.config.output_dir)

            self.auto_compress_extras_cb.setChecked(self.config.auto_compress_extras)
            self.auto_compress_all_cb.setChecked(self.config.auto_compress_all_rips)
            self.top_compress_extras_cb.setChecked(self.config.auto_compress_extras)
            self.top_compress_all_cb.setChecked(self.config.auto_compress_all_rips)
            p_idx = self.compress_preset_combo.findData(self.config.compress_preset)
            self.compress_preset_combo.setCurrentIndex(p_idx if p_idx >= 0 else 0)
            e_idx = self.compress_encoder_combo.findData(self.config.compress_encoder)
            self.compress_encoder_combo.setCurrentIndex(e_idx if e_idx >= 0 else 0)
            self.compress_rf_spin.setValue(max(14, min(30, int(self.config.compress_quality_rf or 20))))
            self.compress_preserve_grain_cb.setChecked(bool(self.config.compress_preserve_grain))
            a_idx = self.compress_audio_combo.findData(self.config.compress_audio_mode)
            self.compress_audio_combo.setCurrentIndex(a_idx if a_idx >= 0 else 0)
            self.compress_keep_subs_cb.setChecked(self.config.compress_keep_all_subs)
            json_path = self.config.compress_custom_json_path
            if not json_path:
                gui_json = detect_handbrake_gui_presets_json()
                if gui_json is not None:
                    json_path = str(gui_json)
            self.compress_json_edit.setText(json_path)
            self._reload_compress_json_presets(self.config.compress_custom_preset_name)
            self.compress_output_edit.setText(self.config.compress_output_dir)
            self.compress_replace_cb.setChecked(self.config.compress_replace_original)
        finally:
            for w in widgets:
                w.blockSignals(False)
        self._sync_compress_preset_ui()
        self._on_rename_library_changed()
        self._on_active_tab_changed(self.mode_tabs.currentIndex())

    def _on_active_tab_changed(self, tab_index: int) -> None:
        if not hasattr(self, "rip_options_frame"):
            return
        if tab_index == self.TAB_RIP:
            self.profile_summary_label.setVisible(True)
            self.rip_options_frame.setVisible(True)
            for w in self._ro_disc_only_widgets:
                w.setVisible(True)
        elif tab_index == self.TAB_REVIEW:
            self.profile_summary_label.setVisible(True)
            self.rip_options_frame.setVisible(False)
        elif tab_index == self.TAB_EXISTING:
            self.profile_summary_label.setVisible(False)
            self.rip_options_frame.setVisible(True)
            for w in self._ro_disc_only_widgets:
                w.setVisible(False)
        else:
            self.profile_summary_label.setVisible(False)
            self.rip_options_frame.setVisible(False)

    def _save_ui_prefs(self) -> None:
        self.config.last_library_mode = self.library_mode_combo.currentText()
        self.config.active_profile = self.profile_combo.currentText()
        self.config.rip_options_expanded = True
        self.config.force_manual_review = self.manual_review_cb.isChecked()
        self.config.keep_signs_and_songs = self.keep_signs_cb.isChecked()
        self.config.convert_pcm_to_flac = self.pcm_to_flac_cb.isChecked()
        self.config.auto_eject_after_rip = self.auto_eject_cb.isChecked()
        self.config.direct_rip_skip_remux = self.direct_rip_cb.isChecked()
        self.config.last_series_title = self.series_edit.text().strip()
        self.config.last_season = self.season_spin.value()
        self.config.last_start_episode = self.start_ep_spin.value()
        self.config.last_movie_year = self.movie_year_edit.text().strip()
        self.config.last_imdb_id = self.imdb_edit.text().strip()
        self.config.output_dir = self.output_dir_edit.text().strip()
        self.config.auto_compress_extras = self.auto_compress_extras_cb.isChecked()
        self.config.auto_compress_all_rips = self.auto_compress_all_cb.isChecked()
        self.config.compress_preset = str(self.compress_preset_combo.currentData() or "balanced_1080p_hevc")
        self.config.compress_encoder = str(self.compress_encoder_combo.currentData() or "")
        self.config.compress_quality_rf = self.compress_rf_spin.value()
        self.config.compress_preserve_grain = self.compress_preserve_grain_cb.isChecked()
        self.config.compress_audio_mode = str(self.compress_audio_combo.currentData() or "copy_all")
        self.config.compress_keep_all_subs = self.compress_keep_subs_cb.isChecked()
        self.config.compress_custom_json_path = self.compress_json_edit.text().strip()
        self.config.compress_custom_preset_name = self.compress_json_preset_combo.currentText().strip()
        self.config.compress_output_dir = self.compress_output_edit.text().strip()
        self.config.compress_replace_original = self.compress_replace_cb.isChecked()
        self.config_manager.save(self.config)

    def _apply_current_theme(self) -> None:
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, self.config.theme_mode, self.config.theme_accent, self.config.theme_custom_accent)

    def _on_os_color_scheme_changed(self, _scheme) -> None:
        if self.config.theme_mode == "System (Follow OS)":
            self._apply_current_theme()

    def _open_theme_dialog(self) -> None:
        dlg = ThemeDialog(self.config, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.config = dlg.apply_to_config(self.config)
            self.config_manager.save(self.config)
        self._apply_current_theme()

    def _update_profile_tooltips(self) -> None:
        for combo in (self.profile_combo, self.mode_b_profile_combo):
            for idx in range(combo.count()):
                prof = self.profile_manager.get(combo.itemText(idx))
                parts = [p.strip() for p in prof.summary_text().split("  |  ") if p.strip()]
                tip = "\n".join(parts)
                if prof.description and prof.built_in:
                    tip = f"{tip}\n{prof.description}"
                combo.setItemData(idx, tip, Qt.ItemDataRole.ToolTipRole)

    def _refresh_profile_combos(self, select_name: str) -> None:
        names = self.profile_manager.visible_profile_names(hide_builtins=self.config.hide_builtin_profiles)
        b_cur = self.mode_b_profile_combo.currentText()
        for combo, target in ((self.profile_combo, select_name), (self.mode_b_profile_combo, b_cur)):
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(names)
            resolved = self.profile_manager.get(target).name
            if resolved in names:
                combo.setCurrentText(resolved)
            elif names:
                combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self._update_profile_tooltips()
        self._update_profile_summary()

    def _set_combo_by_data(self, combo: QComboBox, value: str) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _extract_disc_languages(self, titles: list[DiscTitle]) -> tuple[list[str], list[str]]:
        aud_langs: list[str] = []
        sub_langs: list[str] = []
        aud_seen: set[str] = set()
        sub_seen: set[str] = set()
        for t in titles:
            for _, s in sorted(t.streams.items()):
                stype = (s.stream_type or "").strip().lower()
                raw_lang = (s.lang_code or s.lang_name or "").strip()
                if not raw_lang:
                    continue
                code = normalize_language_code(raw_lang)
                if stype == "audio":
                    if code not in aud_seen:
                        aud_seen.add(code)
                        aud_langs.append(code)
                elif stype.startswith("sub"):
                    if code not in sub_seen:
                        sub_seen.add(code)
                        sub_langs.append(code)
        return aud_langs, sub_langs

    def _sync_manual_disc_languages(self) -> None:
        if not hasattr(self, "manual_audio_picker"):
            return
        aud_langs, sub_langs = self._extract_disc_languages(self.disc_titles)
        self.manual_audio_picker.set_disc_languages(aud_langs)
        self.manual_sub_picker.set_disc_languages(sub_langs)

    def _populate_manual_rules_from_override(self, ov: ManualAudioSubOverride) -> None:
        self._updating_manual_rules = True
        widgets = (
            self.manual_audio_qual_combo,
            self.manual_exclude_comm_cb,
            self.manual_include_forced_cb,
            self.manual_include_cc_cb,
        )
        for w in widgets:
            w.blockSignals(True)
        try:
            self.manual_audio_picker.set_state(ov.audio_keep_all, ov.audio_languages, ov.audio_default_lang)
            self._set_combo_by_data(self.manual_audio_qual_combo, ov.audio_quality)
            self.manual_exclude_comm_cb.setChecked(bool(ov.exclude_commentary))
            self.manual_sub_picker.set_state(ov.subtitle_keep_all, ov.subtitle_languages, ov.subtitle_default_lang)
            self.manual_include_forced_cb.setChecked(bool(ov.include_forced_subs))
            self.manual_include_cc_cb.setChecked(bool(ov.include_closed_captions))
        finally:
            for w in widgets:
                w.blockSignals(False)
            self._updating_manual_rules = False

    def _read_manual_audio_sub_override(self) -> ManualAudioSubOverride:
        aud_all, aud_langs, aud_def = self.manual_audio_picker.get_state()
        sub_all, sub_langs, sub_def = self.manual_sub_picker.get_state()
        return ManualAudioSubOverride(
            audio_keep_all=aud_all,
            audio_languages=aud_langs,
            audio_default_lang=aud_def,
            audio_quality=str(self.manual_audio_qual_combo.currentData() or "lossless"),
            exclude_commentary=self.manual_exclude_comm_cb.isChecked(),
            subtitle_keep_all=sub_all,
            subtitle_languages=sub_langs,
            subtitle_default_lang=sub_def,
            include_forced_subs=self.manual_include_forced_cb.isChecked(),
            include_closed_captions=self.manual_include_cc_cb.isChecked(),
        )

    def _validate_manual_audio_sub_pickers(self) -> bool:
        ov = self._read_manual_audio_sub_override()
        if not ov.audio_keep_all and not ov.audio_languages:
            QMessageBox.warning(
                self,
                "Audio Language Required",
                "Check at least one audio language or enable 'Keep All Non-Commentary' before continuing.",
            )
            return False
        return True

    def _set_manual_audio_sub_state(
        self,
        enabled: bool,
        override: Optional[ManualAudioSubOverride] = None,
    ) -> None:
        self.manual_audio_sub_cb.blockSignals(True)
        self.manual_audio_sub_cb.setChecked(bool(enabled))
        self.manual_audio_sub_cb.blockSignals(False)
        self.manual_rules_body.setVisible(bool(enabled))
        self.manual_rules_reset_btn.setVisible(bool(enabled))
        self.manual_rules_save_btn.setVisible(bool(enabled))
        _set_style_role(self.manual_rules_frame, "manualRulesBarActive" if enabled else "manualRulesBar")
        if enabled:
            self.manual_rules_hint_label.setText(
                "Active for this disc only • Resets on profile change, new scan, or restart • Drift pauses in Review Queue"
            )
            _set_style_role(self.manual_rules_hint_label, "accentText")
        else:
            self.manual_rules_hint_label.setText(
                "Using active profile rules — check to pick any audio & subtitle languages for this disc only"
            )
            _set_style_role(self.manual_rules_hint_label, "mutedSmall")
        self._sync_manual_disc_languages()
        base = self.profile_manager.get(self.profile_combo.currentText())
        self._populate_manual_rules_from_override(override if override is not None else ManualAudioSubOverride.from_profile(base))
        self._update_profile_summary()
        self._sync_direct_rip_availability()

    def _effective_mode_a_profile(self) -> PublisherProfile:
        base = self.profile_manager.get(self.profile_combo.currentText())
        if hasattr(self, "manual_audio_sub_cb") and self.manual_audio_sub_cb.isChecked():
            return self._read_manual_audio_sub_override().apply_to_profile(base)
        return base

    def _on_manual_audio_sub_toggled(self, checked: bool) -> None:
        self._set_manual_audio_sub_state(checked, override=None)

    def _on_manual_audio_sub_field_changed(self) -> None:
        if self._updating_manual_rules:
            return
        self._update_profile_summary()

    def _reset_manual_audio_sub_to_profile(self) -> None:
        base = self.profile_manager.get(self.profile_combo.currentText())
        self._sync_manual_disc_languages()
        self._populate_manual_rules_from_override(ManualAudioSubOverride.from_profile(base))
        self._update_profile_summary()

    def _save_manual_audio_sub_as_profile(self) -> None:
        if not self._validate_manual_audio_sub_pickers():
            return
        base = self.profile_manager.get(self.profile_combo.currentText())
        new_name, ok = QInputDialog.getText(
            self,
            "Save One-Off Rules as Custom Profile",
            "Enter a name for the new custom profile:",
            text=f"{base.name} (Custom)",
        )
        if not ok or not new_name.strip():
            return
        eff = self._read_manual_audio_sub_override().apply_to_profile(base)
        updated = PublisherProfile(
            name=new_name.strip(),
            description=base.description,
            examples=base.examples,
            built_in=False,
            title_strategy=base.title_strategy,
            audio_mode=eff.audio_mode,
            audio_primary_lang=eff.audio_primary_lang,
            audio_secondary_lang=eff.audio_secondary_lang,
            audio_quality=eff.audio_quality,
            exclude_commentary=eff.exclude_commentary,
            subtitle_primary_lang=eff.subtitle_primary_lang,
            subtitle_secondary_lang=eff.subtitle_secondary_lang,
            subtitle_mode=eff.subtitle_mode,
            include_closed_captions=eff.include_closed_captions,
            default_library=base.default_library,
            keep_secondary_subs_non_forced=eff.keep_secondary_subs_non_forced,
            pause_chapters_for_mega=self.pause_chapters_cb.isChecked(),
            pause_on_drift=True,
            always_manual_review=self.manual_review_cb.isChecked(),
            audio_keep_languages=eff.audio_keep_languages,
            audio_default_lang=eff.audio_default_lang,
            subtitle_keep_languages=eff.subtitle_keep_languages,
            subtitle_default_lang=eff.subtitle_default_lang,
            include_forced_subs=eff.include_forced_subs,
        )
        try:
            saved = self.profile_manager.save_custom(updated)
            self._refresh_profile_combos(saved.name)
            self._set_manual_audio_sub_state(False)
            self._save_ui_prefs()
            self.process_status_label.setText(f"Saved one-off rules as profile '{saved.name}'.")
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot Save Profile", str(exc))

    def _update_profile_summary(self) -> None:
        prof = self._effective_mode_a_profile()
        summary = prof.summary_text()
        if hasattr(self, "manual_audio_sub_cb") and self.manual_audio_sub_cb.isChecked():
            for prefix in ("[Built-in]", "[Custom]"):
                if summary.startswith(prefix):
                    summary = "[One-Off Audio/Subs]" + summary[len(prefix):]
                    break
        self.profile_summary_label.setText(summary)

    def _open_profile_builder(self) -> None:
        dlg = ProfileBuilderDialog(
            self.profile_manager,
            self.profile_combo.currentText(),
            self,
            hide_builtins=self.config.hide_builtin_profiles,
            library_names=self.config.library_names(),
        )
        dlg.profiles_changed.connect(self._on_builder_profiles_changed)
        dlg.hide_builtins_changed.connect(self._on_hide_builtins_changed)
        dlg.exec()

    def _on_hide_builtins_changed(self, hide: bool) -> None:
        self.config.hide_builtin_profiles = hide
        self.config_manager.save(self.config)
        self._refresh_profile_combos(self.profile_combo.currentText())
        self._on_profile_changed(self.profile_combo.currentText())

    def _on_builder_profiles_changed(self, chosen_name: str) -> None:
        self._refresh_profile_combos(chosen_name)
        self._on_profile_changed(self.profile_combo.currentText())

    def _quick_save_to_profile(self) -> None:
        manual_on = hasattr(self, "manual_audio_sub_cb") and self.manual_audio_sub_cb.isChecked()
        if manual_on and not self._validate_manual_audio_sub_pickers():
            return
        cur = self.profile_manager.get(self.profile_combo.currentText())
        if cur.built_in:
            new_name, ok = QInputDialog.getText(
                self,
                "Save to New Custom Profile",
                f"'{cur.name}' is a built-in template.\nEnter a custom profile name to save your tweaks:",
                text=f"{cur.name} (Custom)",
            )
            if not ok or not new_name.strip():
                return
            target_name = new_name.strip()
        else:
            target_name = cur.name

        source_prof = self._read_manual_audio_sub_override().apply_to_profile(cur) if manual_on else cur
        updated = PublisherProfile(
            name=target_name,
            description=cur.description,
            examples=cur.examples,
            built_in=False,
            title_strategy=cur.title_strategy,
            audio_mode=source_prof.audio_mode,
            audio_primary_lang=source_prof.audio_primary_lang,
            audio_secondary_lang=source_prof.audio_secondary_lang,
            audio_quality=source_prof.audio_quality,
            exclude_commentary=source_prof.exclude_commentary,
            subtitle_primary_lang=source_prof.subtitle_primary_lang,
            subtitle_secondary_lang=source_prof.subtitle_secondary_lang,
            subtitle_mode=source_prof.subtitle_mode,
            include_closed_captions=source_prof.include_closed_captions,
            default_library=cur.default_library,
            keep_secondary_subs_non_forced=source_prof.keep_secondary_subs_non_forced,
            pause_chapters_for_mega=self.pause_chapters_cb.isChecked(),
            pause_on_drift=True if manual_on else cur.pause_on_drift,
            always_manual_review=self.manual_review_cb.isChecked(),
            audio_keep_languages=source_prof.audio_keep_languages,
            audio_default_lang=source_prof.audio_default_lang,
            subtitle_keep_languages=source_prof.subtitle_keep_languages,
            subtitle_default_lang=source_prof.subtitle_default_lang,
            include_forced_subs=source_prof.include_forced_subs,
        )
        try:
            saved = self.profile_manager.save_custom(updated)
            self._refresh_profile_combos(saved.name)
            if manual_on:
                self._set_manual_audio_sub_state(False)
            self._save_ui_prefs()
            self.process_status_label.setText(f"Saved settings to profile '{saved.name}'.")
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot Save Profile", str(exc))

    def _apply_mode_a_visibility(self) -> None:
        is_movie = self._is_movie_library(self.library_mode_combo.currentText())
        self.title_field_label.setText("Movie Title:" if is_movie else "Series Title:")
        self.series_edit.setPlaceholderText("e.g. The Matrix" if is_movie else "e.g. The Apothecary Diaries")
        self.fetch_eps_btn.setVisible(not is_movie)
        self.custom_search_btn.setVisible(not is_movie)
        self.season_pair_a.setVisible(not is_movie)
        self.start_ep_pair_a.setVisible(not is_movie)
        self.year_pair_a.setVisible(is_movie)
        self.imdb_pair_a.setVisible(is_movie)
        self.lookup_imdb_btn.setVisible(is_movie)
        self.open_imdb_btn.setVisible(is_movie)
        self._sync_direct_rip_availability()

    def _sync_direct_rip_availability(self) -> None:
        if not hasattr(self, "direct_rip_cb"):
            return
        manual_override_on = hasattr(self, "manual_audio_sub_cb") and self.manual_audio_sub_cb.isChecked()
        is_movie = self._is_movie_library(self.library_mode_combo.currentText())
        profile = self.profile_manager.get(self.profile_combo.currentText())
        allowed = (not manual_override_on) and (is_movie or bool(profile.always_manual_review))
        self.direct_rip_cb.setEnabled(allowed)
        if not allowed:
            if self.direct_rip_cb.isChecked():
                self.direct_rip_cb.blockSignals(True)
                self.direct_rip_cb.setChecked(False)
                self.direct_rip_cb.blockSignals(False)
            if manual_override_on:
                self.direct_rip_cb.setToolTip(
                    "Unavailable while Manual Audio & Subtitles (One-Off) is enabled: custom audio/subtitle rules "
                    "require mkvmerge remuxing."
                )
            else:
                self.direct_rip_cb.setToolTip(
                    "Unavailable for TV libraries: TV shows need mkvmerge for track triage, Forced/Default subtitle flags, "
                    "and chapter splitting. Switch to a Movie library or Manual (Full Review) to enable Direct Rip."
                )
        else:
            self.direct_rip_cb.setToolTip(
                "Write MakeMKV directly to a hidden temp folder on the destination share and rename atomically on finish "
                "(skips local staging and mkvmerge track stripping / flag fixes)."
            )

    def _on_direct_rip_toggled(self, checked: bool) -> None:
        self._save_ui_prefs()
        if checked:
            QMessageBox.information(
                self,
                "Direct Rip (Skip Remux) Enabled",
                "MakeMKV will rip straight to a hidden temp folder on your destination share and rename cleanly on finish "
                "(zero local SSD staging).\n\n"
                "Note: Because this skips mkvmerge, profile track stripping, Forced/Default subtitle flags, PCM -> FLAC, "
                "and chapter splitting are bypassed. That's why Direct Rip is restricted to Movies and Manual (Full Review) "
                "rather than TV libraries.",
            )

    def _is_mode_b_join_mode(self) -> bool:
        return hasattr(self, "mode_b_join_radio") and self.mode_b_join_radio.isChecked()

    def _apply_mode_b_visibility(self) -> None:
        is_movie = self._is_movie_library(self.mode_b_library_combo.currentText()) or self._is_mode_b_join_mode()
        self.mode_b_title_label.setText("Movie Title:" if is_movie else "Series Title:")
        self.mode_b_series_edit.setPlaceholderText("e.g. The Matrix" if is_movie else "e.g. Toradora!")
        self.mode_b_fetch_btn.setVisible(not is_movie)
        self.mode_b_custom_search_btn.setVisible(not is_movie)
        self.mode_b_season_pair.setVisible(not is_movie)
        self.mode_b_start_ep_pair.setVisible(not is_movie)
        self.mode_b_year_pair.setVisible(is_movie)
        self.mode_b_imdb_pair.setVisible(is_movie)
        self.mode_b_lookup_imdb_btn.setVisible(is_movie)
        self.mode_b_open_imdb_btn.setVisible(is_movie)

    def _refresh_tool_warnings(self) -> None:
        mk_ok = _safe_is_file(self.config.makemkv_path)
        mm_ok = _safe_is_file(self.config.mkvmerge_path)
        ff_ok = _safe_is_file(self.config.ffmpeg_path)
        hb_ok = _safe_is_file(self.config.handbrake_path)
        mk_txt = "MakeMKV OK" if mk_ok else "MakeMKV Missing"
        mm_txt = "MKVToolNix OK" if mm_ok else "MKVToolNix Missing"
        ff_txt = "ffmpeg OK" if ff_ok else "ffmpeg Unset"
        hb_txt = "HandBrake OK" if hb_ok else "HandBrake Optional"
        self.tool_badge.setText(
            f"{mk_txt}  |  {mm_txt}  |  {ff_txt}  |  {hb_txt}  |  Server: {self.config.media_server_format}  |  Meta: {self.config.metadata_provider}"
        )
        if hasattr(self, "compress_tool_banner"):
            self.compress_tool_banner.setVisible(not hb_ok)
        if hasattr(self, "compress_hw_hint"):
            if hb_ok:
                hw_list = detect_available_hw_encoders(self.config.handbrake_path)
                if hw_list:
                    self.compress_hw_hint.setText(f"Detected GPU encoders: {', '.join(hw_list)}")
                else:
                    self.compress_hw_hint.setText("No GPU hardware encoders detected (CPU x265 / x264 available).")
            else:
                self.compress_hw_hint.setText("")
            self.compress_hw_hint.setVisible(bool(self.compress_hw_hint.text()))
        if hasattr(self, "titles_table"):
            self._update_extra_columns_visibility()
        if hasattr(self, "mode_b_compress_cb"):
            self.mode_b_compress_cb.setEnabled(hb_ok)
            if not hb_ok:
                self.mode_b_compress_cb.setChecked(False)
                self.mode_b_compress_cb.setToolTip(
                    f"Configure {_HANDBRAKE_EXE_LABEL} in Settings to enable post-mux compression."
                )
            else:
                self.mode_b_compress_cb.setToolTip(
                    "Automatically queue the muxed/split MKV output(s) to HandBrakeCLI using your Tab 3 compression settings."
                )

    def _reload_all_from_disk(self) -> None:
        self.profile_manager.load()
        self.config = self.config_manager.load()
        self._load_config_into_ui()
        self._apply_current_theme()
        self._apply_mode_a_visibility()
        self._apply_mode_b_visibility()
        self._update_profile_tooltips()
        self._update_profile_summary()
        self._refresh_tool_warnings()
        self._update_mode_a_preview()
        self._update_mode_b_preview()

    def _open_backup_restore_dialog(self, parent_dialog: Optional[QDialog] = None) -> None:
        dlg = BackupRestoreDialog(
            self.config_manager.base_dir,
            self.config_manager.config_path,
            self.profile_manager.profiles_path,
            parent_dialog or self,
        )
        restored = {"ok": False}

        def _on_restored() -> None:
            restored["ok"] = True
            self._reload_all_from_disk()
            self.append_log("[backup] Restored settings and profiles from snapshot.")

        dlg.backup_restored.connect(_on_restored)
        dlg.exec()
        if restored["ok"] and isinstance(parent_dialog, QDialog) and parent_dialog.isVisible():
            parent_dialog.reject()

    def _backup_files_to_folder(self) -> None:
        start_dir = self.config.last_backup_dir or str(Path.home())
        dest = QFileDialog.getExistingDirectory(self, "Choose Folder to Back Up RipDeck Files", start_dir)
        if not dest:
            return
        try:
            out_dir = export_settings_backup(
                Path(dest),
                self.config_manager.config_path,
                self.profile_manager.profiles_path,
                reason="manual_backup",
            )
            self.config.last_backup_dir = str(Path(dest))
            self.config.last_backup_fingerprint = compute_settings_fingerprint(
                self.config_manager.config_path,
                self.profile_manager.profiles_path,
            )
            self.config_manager.save(self.config)
            self.append_log(f"[backup] Exported settings & profiles -> {out_dir}")
            QMessageBox.information(self, "Backup Saved", f"Backed up settings & profiles to:\n{out_dir}")
        except OSError as exc:
            QMessageBox.warning(self, "Backup Failed", f"Could not write backup:\n{exc}")

    def _run_setup_wizard_from_settings(self, settings_dlg: Optional[QDialog] = None) -> None:
        box = QMessageBox(settings_dlg or self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Run Setup Wizard")
        box.setText("Back up your current Settings & Profiles before running the Setup Wizard?")
        box.setInformativeText(
            "Saving a snapshot lets you restore your exact current setup anytime via Settings → Backup / Restore..."
        )
        backup_btn = box.addButton("Back Up & Continue", QMessageBox.ButtonRole.AcceptRole)
        skip_btn = box.addButton("Continue Without Backup", QMessageBox.ButtonRole.ActionRole)
        cancel_btn = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(backup_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked == cancel_btn or clicked not in (backup_btn, skip_btn):
            return

        if clicked == backup_btn:
            try:
                snap = create_settings_backup(
                    self.config_manager.base_dir,
                    self.config_manager.config_path,
                    self.profile_manager.profiles_path,
                    reason="pre_wizard",
                )
                self.append_log(f"[backup] Created pre-wizard snapshot: {snap.name}")
            except OSError as exc:
                QMessageBox.warning(settings_dlg or self, "Backup Failed", f"Could not create backup:\n{exc}")
                return

        if isinstance(settings_dlg, QDialog) and settings_dlg.isVisible():
            settings_dlg.reject()

        cfg_copy = replace(self.config)
        wiz = FirstRunDialog(cfg_copy, self.profile_manager, is_rerun=True, parent=self)
        if wiz.exec() == QDialog.DialogCode.Accepted:
            self.config = wiz.apply_choices()
            self.config_manager.save(self.config)
            self._reload_all_from_disk()
            self.append_log("[wizard] Setup Wizard settings and profiles applied.")

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.config, self.profile_manager, self)
        dlg.open_backup_requested.connect(lambda: self._open_backup_restore_dialog(dlg))
        dlg.run_wizard_requested.connect(lambda: self._run_setup_wizard_from_settings(dlg))
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.config = dlg.apply_to_config(self.config)
            self.config_manager.save(self.config)
            self.queue_manager.set_safe_single_drive_mode(self.config.safe_single_drive_mode)
            self._refresh_library_combos()
            self._apply_mode_a_visibility()
            self._apply_mode_b_visibility()
            self._refresh_tool_warnings()
            self._update_mode_a_preview()
            self._update_mode_b_preview()

    # ------------------------------------------------------------------ Logging & Dual Progress Footer

    def _log_matches_filter(self, text: str) -> bool:
        mode = self.log_filter_combo.currentText() if hasattr(self, "log_filter_combo") else "All"
        if mode == "All":
            return True
        low = text.lower()
        if mode.startswith("Important"):
            if text.startswith(("MSG:3307", "DRV:", "PRGC:", "PRGT:")):
                return False
            return any(
                tag in low
                for tag in ("[done]", "[error]", "[compress]", "[queue]", "[scan]", "[ui]", "[review]", "warning", "failed", "skipped", "cancelled")
            )
        if mode.startswith("Rip"):
            return "[makemkv" in low or "[mpls" in low or "[scan]" in low or text.startswith(("MSG:", "PRG", "DRV:"))
        if mode.startswith("Mux"):
            return "[mkvmerge]" in low or "[ffmpeg]" in low or "[done]" in low or "[review]" in low
        if mode.startswith("Compress"):
            return "[compress]" in low or "[enc" in low or "handbrake" in low
        return True

    def _rebuild_filtered_log(self) -> None:
        filtered = [line for line in self._log_entries if self._log_matches_filter(line)]
        self.log_console.setPlainText("\n".join(filtered))
        sb = self.log_console.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())

    def _clear_log(self) -> None:
        self._log_entries.clear()
        self.log_console.clear()

    def append_log(self, text: str) -> None:
        self._log_entries.append(text)
        if len(self._log_entries) > 4000:
            self._log_entries = self._log_entries[-4000:]
        if self._log_matches_filter(text):
            self.log_console.appendPlainText(text)
        try:
            self._file_logger.info("%s", text)
        except OSError:
            pass

    def _copy_log(self) -> None:
        QApplication.clipboard().setText(self.log_console.toPlainText())

    def _open_log_folder(self) -> None:
        self._log_file_path.parent.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._log_file_path.parent)))

    def _refresh_rip_footer(self) -> None:
        busy = sorted(self.queue_manager.busy_drives())
        active_set = set(busy)

        # Remove finished drive cards cleanly
        for spec in list(self._drive_cards.keys()):
            if spec not in active_set:
                card = self._drive_cards.pop(spec)
                self.active_drives_grid.removeWidget(card)
                card.deleteLater()

        if busy:
            self.rip_idle_label.setVisible(False)
            for idx, spec in enumerate(busy):
                card = self._drive_cards.get(spec)
                if card is None:
                    card = DriveProgressCard(spec, self.active_drives_scroll.widget())
                    card.cancel_requested.connect(self._cancel_single_drive)
                    self._drive_cards[spec] = card
                else:
                    self.active_drives_grid.removeWidget(card)

                pct, st = self._active_drive_statuses.get(spec, (0, "Ripping..."))
                series = self._drive_series_map.get(spec, "")
                title_txt = f"{spec} • {series}" if series else spec
                if len(title_txt) > 32:
                    title_txt = title_txt[:29] + "..."
                card.update_status(title_txt, pct, st)

                if len(busy) == 1:
                    self.active_drives_grid.addWidget(card, 0, 0, 1, 2)
                else:
                    self.active_drives_grid.addWidget(card, idx // 2, idx % 2)

            rows = (len(busy) + 1) // 2 if len(busy) > 1 else 1
            target_h = min(88, rows * 38 + max(0, (rows - 1) * 6))
            self.active_drives_scroll.setMinimumHeight(target_h)
            self.active_drives_scroll.setMaximumHeight(target_h)
            self.active_drives_scroll.setVisible(True)
        else:
            self.active_drives_scroll.setVisible(False)
            self.rip_idle_label.setVisible(True)

        is_busy = self.queue_manager.has_active_work()
        self.cancel_btn.setEnabled(bool(busy) or is_busy or self._review_active)
        self._refresh_compress_footer()

    def _refresh_compress_footer(self) -> None:
        if not hasattr(self, "footer_compress_bar"):
            return
        enc_active, enc_waiting, detail = self.queue_manager.snapshot_encode_queue()
        show = (enc_active is not None) or bool(enc_waiting)
        for w in (self.footer_compress_label, self.footer_compress_bar, self.footer_compress_status):
            w.setVisible(show)
        if show and enc_active is not None:
            suffix = f"  •  {len(enc_waiting)} queued" if enc_waiting else ""
            self.footer_compress_status.setText(f"{enc_active.source_mkv.name} — {detail or 'Encoding...'}{suffix}")
        elif show and enc_waiting:
            self.footer_compress_status.setText(f"{len(enc_waiting)} file(s) queued for compression...")

    def _cancel_single_drive(self, disc_spec: str) -> None:
        if self.queue_manager.cancel_drive(disc_spec):
            for key, ranges in list(self.queued_episode_ranges.items()):
                kept = [r for r in ranges if r.disc_spec != disc_spec]
                if kept:
                    self.queued_episode_ranges[key] = kept
                else:
                    self.queued_episode_ranges.pop(key, None)
                    self._inflight_series_meta.pop(key, None)
                self._recompute_queued_max(key)

    def _recompute_queued_max(self, key: tuple[str, int]) -> None:
        ranges = self.queued_episode_ranges.get(key, [])
        if ranges:
            self.queued_max_episodes[key] = max(max(r.start_ep, r.end_ep) for r in ranges)
        else:
            self.queued_max_episodes.pop(key, None)

    def _active_scanning_drives(self) -> set[str]:
        return {spec for spec, w in self._disc_workers.items() if w is not None and w.isRunning()}

    def _refresh_drive_combo_labels(self, busy_drives: Optional[set[str]] = None) -> None:
        busy = busy_drives if busy_drives is not None else self.queue_manager.busy_drives()
        scanning = self._active_scanning_drives()
        model = self.drive_combo.model()
        if isinstance(model, QStandardItemModel):
            for idx in range(self.drive_combo.count()):
                spec = str(self.drive_combo.itemData(idx) or "")
                base_label = self._drive_base_label(spec)
                item = model.item(idx)
                if spec in busy:
                    self.drive_combo.setItemText(idx, f"{base_label}  [BUSY: Ripping]")
                    if item:
                        item.setEnabled(False)
                elif spec in scanning:
                    pct, _ = self._scan_progress_map.get(spec, (0, ""))
                    tag = f"[Scanning {pct}%]" if pct > 0 else "[Scanning...]"
                    self.drive_combo.setItemText(idx, f"{base_label}  {tag}")
                    if item:
                        item.setEnabled(True)
                elif spec in self.drive_states:
                    self.drive_combo.setItemText(idx, f"{base_label}  [Scanned]")
                    if item:
                        item.setEnabled(True)
                else:
                    self.drive_combo.setItemText(idx, base_label)
                    if item:
                        item.setEnabled(True)
                if spec not in busy:
                    self._active_drive_statuses.pop(spec, None)

    def _on_busy_drives_changed(self, busy_drives: set[str]) -> None:
        self._refresh_drive_combo_labels(busy_drives)

        cur_spec = str(self.drive_combo.currentData() or "")
        if cur_spec in busy_drives:
            for idx in range(self.drive_combo.count()):
                idle_spec = str(self.drive_combo.itemData(idx) or "")
                if idle_spec and idle_spec not in busy_drives:
                    self.drive_combo.setCurrentIndex(idx)
                    if self._active_drive_spec != idle_spec:
                        self._switch_to_drive(idle_spec, force=True)
                    break

        self._restore_scan_buttons()
        self._refresh_rip_footer()

    def _play_notification_sound(self, kind: str = "done") -> None:
        """Play a subtle Windows/Qt notification sound unless disabled in Settings."""
        if not getattr(self.config, "enable_notification_sounds", True):
            return
        try:
            import sys as _sys

            if _sys.platform == "win32":
                import winsound

                flag = winsound.MB_ICONEXCLAMATION if kind == "review" else winsound.MB_OK
                winsound.MessageBeep(flag)
            else:
                QApplication.beep()
        except Exception:
            pass

    def _on_drive_completed(self, disc_spec: str, was_cancelled: bool) -> None:
        if not was_cancelled:
            self._play_notification_sound("done")

    def _on_rip_queue_changed(self) -> None:
        self._refresh_jobs_button()
        self._refresh_jobs_tab()

    def _on_decryption_conflict_detected(self, disc_spec: str) -> None:
        msg = (
            f"On-the-fly decryption software (e.g. Xreveal / AnyDVD) was detected alongside MakeMKV LibreDrive "
            f"on {disc_spec} (MSG:3334). Exit or disable Xreveal/AnyDVD while using RipDeck to avoid stalls, "
            f"crawling speeds, and optical drive lockups."
        )
        self.append_log(f"[WARN:{disc_spec}] {msg}")
        if hasattr(self, "xreveal_banner_label") and hasattr(self, "xreveal_banner_frame"):
            self.xreveal_banner_label.setText(f"⚠️ {msg}")
            self.xreveal_banner_frame.setVisible(True)
        if self._prompt_on_close_allowed and not self._xreveal_popup_shown:
            self._xreveal_popup_shown = True
            QMessageBox.warning(
                self,
                "Xreveal / On-the-Fly Decryption Conflict",
                msg,
            )

    def _on_drive_aborted(self, disc_spec: str, error_msg: str) -> None:
        self._play_notification_sound("review")
        self.process_status_label.setText(f"[{disc_spec}] Rip aborted: {error_msg}")
        if self._active_drive_spec == disc_spec or not self.queue_manager.busy_drives():
            self.disc_badge_label.setText(f"⚠️ [{disc_spec}] Rip aborted: {error_msg}")
            self.disc_badge_label.setVisible(True)
        if self._prompt_on_close_allowed:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(f"Optical Drive Rip Aborted ({disc_spec})")
            box.setText(f"Rip on <b>{disc_spec}</b> was aborted:")
            box.setInformativeText(error_msg)
            low = error_msg.lower()
            detect_btn = None
            if "switched" in low or "refresh drives" in low or "disconnected" in low:
                detect_btn = box.addButton("Detect Drives Now", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Close)
            if detect_btn is not None:
                box.setDefaultButton(detect_btn)
            box.exec()
            if detect_btn is not None and box.clickedButton() == detect_btn:
                self._start_drive_scan()

    def _on_drives_remapped(self, live_drives: list[OpticalDrive]) -> None:
        if not live_drives:
            return
        self.discovered_drives = list(live_drives)
        self._refresh_drive_combo_labels()

    def _on_drive_cleared(self, disc_spec: str) -> None:
        ejected = self.queue_manager.was_drive_ejected(disc_spec)
        cancelled = self.queue_manager.was_drive_cancelled(disc_spec)
        abort_err = self.queue_manager.drive_abort_error(disc_spec)
        if ejected:
            self.drive_states.pop(disc_spec, None)
            self._drive_series_map.pop(disc_spec, None)
            for drv in self.discovered_drives:
                if drv.spec == disc_spec:
                    drv.disc_name = ""
                    drv.visible = 0
                    break
            if self._active_drive_spec == disc_spec:
                self._clear_mode_a_view()
        elif not cancelled:
            # Completed without eject: clear completed batch state as before
            self.drive_states.pop(disc_spec, None)
            self._drive_series_map.pop(disc_spec, None)
            if self._active_drive_spec == disc_spec:
                self._clear_mode_a_view()
        else:
            # Cancelled or aborted while disc is still in the drive: keep cached scan titles so user doesn't have to rescan
            self._drive_series_map.pop(disc_spec, None)
            cached = self.drive_states.get(disc_spec)
            if cached is not None and self._active_drive_spec == disc_spec:
                self._restore_drive_state(cached, is_fresh=False)
                if abort_err:
                    self.disc_badge_label.setText(f"⚠️ [{disc_spec}] Rip aborted: {abort_err}")
                    self.disc_badge_label.setVisible(True)
                    self.append_log(f"[scan] [{disc_spec}] Rip aborted on drive error — retained cached disc titles (no rescan needed).")
                else:
                    self.append_log(f"[scan] [{disc_spec}] Rip cancelled — retained cached disc titles (no rescan needed).")
        self._refresh_drive_combo_labels()

    def _drive_base_label(self, disc_spec: str) -> str:
        for drv in self.discovered_drives:
            if drv.spec == disc_spec:
                return drv.display_label
        return disc_spec

    def _on_drive_rip_progress(self, disc_spec: str, pct: int, status: str) -> None:
        if disc_spec in self.queue_manager.busy_drives():
            self._active_drive_statuses[disc_spec] = (pct, status)
        self._refresh_rip_footer()

    def _refresh_jobs_button(self) -> None:
        rip_snaps = self.queue_manager.snapshot_rip_queues()
        rip_count = sum((1 if act is not None else 0) + len(wait) for _, act, wait in rip_snaps)
        active_item, waiting, _stage = self.queue_manager.snapshot_queue()
        enc_active, enc_waiting, _ = self.queue_manager.snapshot_encode_queue()
        live_count = (
            rip_count
            + (1 if active_item is not None else 0)
            + len(waiting)
            + (1 if enc_active is not None else 0)
            + len(enc_waiting)
        )
        done_count = len(self.session_outcomes) + len(self.encode_outcomes)
        if live_count > 0:
            self.report_btn.setText(f"Jobs ({live_count} active / {done_count} done)")
            if hasattr(self, "mode_tabs") and self.mode_tabs.count() > self.TAB_JOBS:
                self.mode_tabs.setTabText(self.TAB_JOBS, f"6. Jobs && Log ({live_count})")
        else:
            self.report_btn.setText(f"Jobs ({done_count})")
            if hasattr(self, "mode_tabs") and self.mode_tabs.count() > self.TAB_JOBS:
                self.mode_tabs.setTabText(self.TAB_JOBS, "6. Jobs && Log")

    def _on_jobs_changed(self) -> None:
        self._refresh_jobs_button()
        self._refresh_rip_footer()
        self._refresh_jobs_tab()

    def _on_process_status(self, status: str) -> None:
        active_item, waiting, _stage = self.queue_manager.snapshot_queue()
        done_count = len(self.session_outcomes)
        if active_item is not None and (waiting or done_count):
            self.process_status_label.setText(f"{status}  •  {len(waiting)} queued  •  {done_count} done")
        else:
            self.process_status_label.setText(status)

    def _on_process_progress(self, pct: int) -> None:
        self.process_progress_bar.setValue(pct)

    def _on_queue_size_changed(self, _count: int) -> None:
        active_item, waiting, _stage = self.queue_manager.snapshot_queue()
        if active_item is None and not waiting:
            done_count = len(self.session_outcomes)
            if done_count:
                self.process_status_label.setText(f"Queue idle (0 pending  •  {done_count} done).")
            else:
                self.process_status_label.setText("Queue idle (0 pending).")
        self._refresh_jobs_button()
        self._refresh_rip_footer()

    def _on_outcome_recorded(self, outcome: TitleOutcome) -> None:
        self.session_outcomes.append(outcome)
        self._refresh_jobs_button()
        self._refresh_jobs_tab()
        if outcome.status == "succeeded":
            names = ", ".join(Path(p).name for p in outcome.output_files)
            self.append_log(f"[done] {outcome.title_label} -> {names}")
            should_auto = outcome.source_mode in ("disc", "mkv") and outcome.output_files and bool(outcome.compress)
            if should_auto:
                if _safe_is_file(self.config.handbrake_path):
                    preset_key = str(self.compress_preset_combo.currentData() or self.config.compress_preset)
                    audio_mode = str(self.compress_audio_combo.currentData() or self.config.compress_audio_mode)
                    enc_ov = str(self.compress_encoder_combo.currentData() or self.config.compress_encoder)
                    rf_val = self.compress_rf_spin.value()
                    json_preset = self.compress_json_preset_combo.currentText().strip()
                    if json_preset == "(Default preset in file)":
                        json_preset = ""
                    origin = "Auto (Extra)" if outcome.is_extra else ("Auto (Mode B)" if outcome.source_mode == "mkv" else "Auto (Rip)")
                    if outcome.staged_encode_pairs:
                        for local_src, final_dst in outcome.staged_encode_pairs:
                            job = EncodeJob(
                                job_id=f"enc_auto_{int(time.time() * 1000)}_{Path(local_src).stem[:16]}",
                                source_mkv=Path(local_src),
                                handbrake_exe=self.config.handbrake_path,
                                preset_key=preset_key,
                                audio_mode=audio_mode,
                                keep_all_subtitles=self.compress_keep_subs_cb.isChecked(),
                                custom_json_path=self.compress_json_edit.text().strip(),
                                custom_preset_name=json_preset,
                                encoder_override=enc_ov,
                                quality_rf=rf_val,
                                preserve_grain=self.compress_preserve_grain_cb.isChecked(),
                                output_dir=str(Path(final_dst).parent),
                                replace_original=False,
                                origin_label=origin,
                                final_target_path=final_dst,
                                cleanup_staging_dir=outcome.staging_dir_to_clean,
                            )
                            self.queue_manager.enqueue_encode_job(job)
                            self.append_log(
                                f"[compress] Auto-queued local encode -> {Path(final_dst).name} ({origin})"
                            )
                    else:
                        for out_file in outcome.output_files:
                            job = EncodeJob(
                                job_id=f"enc_auto_{int(time.time() * 1000)}_{Path(out_file).stem[:16]}",
                                source_mkv=Path(out_file),
                                handbrake_exe=self.config.handbrake_path,
                                preset_key=preset_key,
                                audio_mode=audio_mode,
                                keep_all_subtitles=self.compress_keep_subs_cb.isChecked(),
                                custom_json_path=self.compress_json_edit.text().strip(),
                                custom_preset_name=json_preset,
                                encoder_override=enc_ov,
                                quality_rf=rf_val,
                                preserve_grain=self.compress_preserve_grain_cb.isChecked(),
                                output_dir="",
                                replace_original=True,
                                origin_label=origin,
                            )
                            self.queue_manager.enqueue_encode_job(job)
                            self.append_log(f"[compress] Auto-queued {Path(out_file).name} ({origin})")
                else:
                    self.append_log(
                        f"[compress] Auto-compress enabled but {_HANDBRAKE_EXE_LABEL} is not configured in Settings — kept lossless file(s)."
                    )
        else:
            self.append_log(f"[{outcome.status}] {outcome.title_label}: {outcome.error_message}")

    def _open_session_report(self) -> None:
        self._refresh_jobs_tab()
        if self.mode_tabs.count() > self.TAB_JOBS:
            self.mode_tabs.setCurrentIndex(self.TAB_JOBS)

    def _refresh_jobs_tab(self) -> None:
        if not hasattr(self, "jobs_active_table"):
            return
        rip_snaps = self.queue_manager.snapshot_rip_queues()
        mux_active, mux_waiting, mux_stage = self.queue_manager.snapshot_queue()
        enc_active, enc_waiting, enc_detail = self.queue_manager.snapshot_encode_queue()

        # Build unified Active & Queued rows
        active_rows: list[tuple[str, str, str, str, str, tuple, str]] = []
        for disc_spec, act_job, wait_jobs in rip_snaps:
            series = self._drive_series_map.get(disc_spec, disc_spec)
            if act_job is not None:
                t = act_job.title
                comp_tag = " • Compress" if act_job.compress else ""
                active_rows.append(
                    (
                        "Rip",
                        "RIPPING",
                        disc_spec,
                        f"{series} — Title {t.title_id} ({act_job.role})",
                        f"{t.duration_str} • {t.size_gb:.2f} GB{comp_tag}",
                        ("rip_active", disc_spec, t.title_id),
                        "#38bdf8",
                    )
                )
            for idx, wjob in enumerate(wait_jobs, start=1):
                t = wjob.title
                comp_tag = " • Compress" if wjob.compress else ""
                active_rows.append(
                    (
                        "Rip",
                        f"QUEUED #{idx}",
                        disc_spec,
                        f"{series} — Title {t.title_id} ({wjob.role})",
                        f"{t.duration_str} • {t.size_gb:.2f} GB{comp_tag}",
                        ("rip_wait", disc_spec, t.title_id),
                        "#f59e0b",
                    )
                )

        if mux_active is not None:
            src_txt = mux_active.disc_spec or ("Tab 4" if mux_active.mode == "mkv" else mux_active.title_label)
            dest_root = str(mux_active.extras_output_dir if mux_active.role == "Extra" else mux_active.main_output_dir)
            detail_txt = f"Local Stage -> Compress -> {dest_root}" if mux_active.compress else dest_root
            active_rows.append(
                (
                    "Mux",
                    f"RUNNING ({mux_stage or 'Working...'})",
                    src_txt,
                    mux_active.target_summary,
                    detail_txt,
                    ("mux_active", mux_active.item_id, mux_active.batch_id),
                    "#38bdf8",
                )
            )
        for idx, it in enumerate(mux_waiting, start=1):
            src_txt = it.disc_spec or ("Tab 4" if it.mode == "mkv" else it.title_label)
            dest_root = str(it.extras_output_dir if it.role == "Extra" else it.main_output_dir)
            detail_txt = f"Local Stage -> Compress -> {dest_root}" if it.compress else dest_root
            active_rows.append(
                (
                    "Mux",
                    f"QUEUED #{idx}",
                    src_txt,
                    it.target_summary,
                    detail_txt,
                    ("mux_wait", it.item_id, it.batch_id),
                    "#f59e0b",
                )
            )

        if enc_active is not None:
            preset_lbl = enc_active.custom_preset_name or get_compression_preset(enc_active.preset_key).label.split("—")[0].strip()
            enc_dest_note = f" -> {Path(enc_active.final_target_path).parent}" if enc_active.final_target_path else ""
            active_rows.append(
                (
                    "Compress",
                    "ENCODING",
                    enc_active.origin_label,
                    enc_active.source_mkv.name,
                    f"{preset_lbl} • {enc_detail or 'Encoding...'}{enc_dest_note}",
                    ("enc_active", enc_active.job_id, ""),
                    "#38bdf8",
                )
            )
        for idx, ejob in enumerate(enc_waiting, start=1):
            preset_lbl = ejob.custom_preset_name or get_compression_preset(ejob.preset_key).label.split("—")[0].strip()
            enc_dest_note = f" -> {Path(ejob.final_target_path).parent}" if ejob.final_target_path else ""
            active_rows.append(
                (
                    "Compress",
                    f"QUEUED #{idx}",
                    ejob.origin_label,
                    ejob.source_mkv.name,
                    f"{preset_lbl} • Waiting in queue{enc_dest_note}",
                    ("enc_wait", ejob.job_id, ""),
                    "#f59e0b",
                )
            )

        self.jobs_active_table.setRowCount(len(active_rows))
        for r_idx, (stage, st_txt, src_txt, tgt_txt, detail_txt, meta, hex_c) in enumerate(active_rows):
            stage_item = QTableWidgetItem(stage)
            stage_item.setData(Qt.ItemDataRole.UserRole, meta)
            st_item = QTableWidgetItem(st_txt)
            st_item.setForeground(QColor(hex_c))
            self.jobs_active_table.setItem(r_idx, 0, stage_item)
            self.jobs_active_table.setItem(r_idx, 1, st_item)
            self.jobs_active_table.setItem(r_idx, 2, QTableWidgetItem(src_txt))
            self.jobs_active_table.setItem(r_idx, 3, QTableWidgetItem(tgt_txt))
            self.jobs_active_table.setItem(r_idx, 4, QTableWidgetItem(detail_txt))
        self.jobs_skip_btn.setEnabled(bool(active_rows))
        self.jobs_adjust_ep_btn.setEnabled(any(m[0] in ("mux_active", "mux_wait") and m[2] for _, _, _, _, _, m, _ in active_rows))

        # Build unified Completed / Session History rows (newest first)
        done_rows: list[tuple[str, str, str, str, str, str, str, str, str]] = []
        for o in self.session_outcomes:
            out_names = ", ".join(Path(p).name for p in o.output_files) if o.output_files else o.error_message
            dest_dir = str(Path(o.output_files[0]).parent) if o.output_files else (str(Path(o.staging_mkv_path).parent) if o.staging_mkv_path else "")
            hex_c = "#22c55e" if o.status == "succeeded" else ("#ef4444" if o.status == "failed" else "#f59e0b")
            done_rows.append((o.finished_at or "—", "Rip/Mux", o.title_label, o.status.upper(), out_names, dest_dir, dest_dir, o.staging_mkv_path, hex_c))
        for eo in self.encode_outcomes:
            res_txt = eo.savings_text or eo.error_message
            dest_p = Path(eo.output_mkv) if eo.output_mkv else Path(eo.source_mkv)
            dest_dir = str(dest_p.parent) if dest_p else ""
            hex_c = "#22c55e" if eo.status == "succeeded" else ("#ef4444" if eo.status == "failed" else "#f59e0b")
            done_rows.append((eo.finished_at or "—", "Compress", Path(eo.source_mkv).name, eo.status.upper(), res_txt, dest_dir, dest_dir, "", hex_c))

        done_rows.reverse()
        self.jobs_done_table.setRowCount(len(done_rows))
        for r_idx, (ts, stage, title_txt, st_txt, out_txt, dest_disp, dest_dir, staging_p, hex_c) in enumerate(done_rows):
            ts_item = QTableWidgetItem(ts)
            ts_item.setData(Qt.ItemDataRole.UserRole, (dest_dir, staging_p))
            st_item = QTableWidgetItem(st_txt)
            st_item.setForeground(QColor(hex_c))
            self.jobs_done_table.setItem(r_idx, 0, ts_item)
            self.jobs_done_table.setItem(r_idx, 1, QTableWidgetItem(stage))
            self.jobs_done_table.setItem(r_idx, 2, QTableWidgetItem(title_txt))
            self.jobs_done_table.setItem(r_idx, 3, st_item)
            self.jobs_done_table.setItem(r_idx, 4, QTableWidgetItem(out_txt))
            self.jobs_done_table.setItem(r_idx, 5, QTableWidgetItem(dest_disp))

        rip_n = sum((1 if a is not None else 0) + len(w) for _, a, w in rip_snaps)
        mux_n = (1 if mux_active is not None else 0) + len(mux_waiting)
        enc_n = (1 if enc_active is not None else 0) + len(enc_waiting)
        self.jobs_summary_label.setText(
            f"Active/Queued: {rip_n} Rip  •  {mux_n} Mux  •  {enc_n} Compress    |    "
            f"Completed: {len(self.session_outcomes)} Rip/Mux, {len(self.encode_outcomes)} Compress"
        )

    def _on_jobs_skip_selected(self) -> None:
        row = self.jobs_active_table.currentRow()
        if row < 0:
            return
        cell = self.jobs_active_table.item(row, 0)
        meta = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        if not isinstance(meta, tuple) or len(meta) < 3:
            return
        kind, arg1, arg2 = meta
        if kind == "rip_wait":
            self.queue_manager.skip_pending_rip_title(str(arg1), int(arg2))
        elif kind == "rip_active":
            self.queue_manager.skip_active_rip_title(str(arg1))
        elif kind == "mux_wait":
            self.queue_manager.remove_pending_item(str(arg1))
        elif kind == "mux_active":
            QMessageBox.information(self, "Mux Running", "An active mux cannot be removed individually — use Cancel All to stop it.")
        elif kind == "enc_wait":
            self.queue_manager.remove_pending_encode_job(str(arg1))
        elif kind == "enc_active":
            self.queue_manager.cancel_current_encode()
        self._refresh_jobs_tab()

    def _on_jobs_adjust_batch_episode(self) -> None:
        row = self.jobs_active_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "No Row Selected", "Select a Mux row in Active & Queued Work first.")
            return
        cell = self.jobs_active_table.item(row, 0)
        meta = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        if not isinstance(meta, tuple) or len(meta) < 3 or meta[0] not in ("mux_active", "mux_wait") or not meta[2]:
            QMessageBox.information(self, "Not a Mux Batch", "Select an active or queued Mux row to adjust its disc batch's next episode number.")
            return
        batch_id = str(meta[2])
        new_ep, ok = QInputDialog.getInt(
            self,
            "Adjust Next Episode Number",
            "Set the next episode number for queued titles in this disc batch:",
            max(1, self.start_ep_spin.value()),
            0,
            9999,
            1,
        )
        if not ok:
            return
        self.queue_manager.set_batch_episode_cursor(batch_id, new_ep)
        self.append_log(f"[batch] Updated next episode number for {batch_id} -> E{new_ep:02d}")
        self._refresh_jobs_tab()

    def _on_jobs_open_output_folder(self) -> None:
        row = self.jobs_done_table.currentRow()
        if row < 0:
            return
        cell = self.jobs_done_table.item(row, 0)
        meta = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        dest_dir = meta[0] if isinstance(meta, tuple) and meta else ""
        if not dest_dir or not Path(dest_dir).exists():
            QMessageBox.information(self, "Folder Not Found", "No existing output folder is associated with the selected row.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(dest_dir))

    def _on_jobs_load_staging(self) -> None:
        row = self.jobs_done_table.currentRow()
        if row < 0:
            return
        cell = self.jobs_done_table.item(row, 0)
        meta = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        staging_p = meta[1] if isinstance(meta, tuple) and len(meta) > 1 else ""
        if not staging_p or not Path(staging_p).is_file():
            QMessageBox.information(self, "No Staging MKV", "The selected row has no preserved staging .mkv file.")
            return
        self.load_existing_mkv(staging_p)

    def _cancel_active_work(self) -> None:
        self.append_log("[ui] Cancelling all active drives and queued post-processing...")
        if self._preflight_timer is not None:
            self._preflight_timer.stop()
            self._preflight_timer.deleteLater()
            self._preflight_timer = None
            self._preflight_active = False
        self._pending_scan_queue.clear()
        if self._drive_worker and self._drive_worker.isRunning():
            self._drive_worker.cancel()
        for worker in list(self._disc_workers.values()):
            if worker and worker.isRunning():
                worker.cancel()
        self.queued_episode_ranges.clear()
        self.queued_max_episodes.clear()
        self.queued_extra_max.clear()
        self._inflight_series_meta.clear()
        self.queue_manager.cancel_all()
        self._clear_review_banner()

    # ------------------------------------------------------------------ Per-Drive Scan Cache (Mode A)

    def _save_current_drive_state(self, disc_spec: str) -> None:
        if not disc_spec or not self.disc_titles:
            return
        existing = self.drive_states.get(disc_spec)
        self.drive_states[disc_spec] = DriveScanState(
            disc_spec=disc_spec,
            disc_name=existing.disc_name if existing else "",
            titles=list(self.disc_titles),
            checked_ids=set(self.title_checked_ids),
            roles=dict(self.title_roles),
            extra_types=dict(self.title_extra_types),
            extra_names=dict(self.title_extra_names),
            compress_ids=set(self.title_compress_ids),
            series_title=self.series_edit.text().strip(),
            season=self.season_spin.value(),
            start_ep=self.start_ep_spin.value(),
            start_extra=self.start_extra_spin.value(),
            start_extra_manual=self._start_extra_manual,
            movie_year=self.movie_year_edit.text().strip(),
            imdb_id=self.imdb_edit.text().strip(),
            episode_titles=dict(self.episode_titles),
            output_override=self.output_dir_edit.text().strip(),
            library_mode=self.library_mode_combo.currentText(),
            profile_name=self.profile_combo.currentText(),
            pause_chapters=self.pause_chapters_cb.isChecked(),
            badge_text=self.disc_badge_label.text() if self.disc_badge_label.isVisible() else "",
            manual_audio_sub_enabled=bool(self.manual_audio_sub_cb.isChecked()),
            manual_audio_sub_override=(
                self._read_manual_audio_sub_override() if self.manual_audio_sub_cb.isChecked() else None
            ),
        )

    def _clear_mode_a_view(self) -> None:
        self.disc_titles = []
        self.title_checked_ids.clear()
        self.title_compress_ids.clear()
        self.title_roles.clear()
        self.title_extra_types.clear()
        self.title_extra_names.clear()
        self.episode_titles.clear()
        self.titles_table.setRowCount(0)
        self.disc_badge_label.setVisible(False)
        for w in (self.series_edit, self.movie_year_edit, self.imdb_edit, self.output_dir_edit):
            w.blockSignals(True)
            w.clear()
            w.blockSignals(False)
        self._start_extra_manual = False
        self._start_extra_manual_dir = ""
        self.start_extra_spin.blockSignals(True)
        self.start_extra_spin.setValue(1)
        self.start_extra_spin.blockSignals(False)
        if hasattr(self, "manual_audio_sub_cb"):
            self._set_manual_audio_sub_state(False)
        self._sync_override_chip()
        self._update_empty_hint()
        self._update_extra_columns_visibility()
        self._update_selected_totals()
        self._update_mode_a_preview()

    def _restore_drive_state(self, state: DriveScanState, is_fresh: bool = False) -> None:
        self.disc_titles = list(state.titles)
        self.title_checked_ids = set(state.checked_ids)
        self.title_compress_ids = set(state.compress_ids)
        self.title_roles = dict(state.roles)
        self.title_extra_types = dict(state.extra_types)
        self.title_extra_names = dict(state.extra_names)
        self.episode_titles = dict(state.episode_titles)

        widgets = (
            self.library_mode_combo,
            self.profile_combo,
            self.series_edit,
            self.season_spin,
            self.start_ep_spin,
            self.start_extra_spin,
            self.movie_year_edit,
            self.imdb_edit,
            self.output_dir_edit,
            self.pause_chapters_cb,
        )
        for w in widgets:
            w.blockSignals(True)
        try:
            resolved_lib = self.config.get_library(state.library_mode).name
            self.library_mode_combo.setCurrentText(resolved_lib)
            self.profile_combo.setCurrentText(self.profile_manager.get(state.profile_name).name)
            self.series_edit.setText(state.series_title)
            self.season_spin.setValue(max(1, state.season))
            self.start_ep_spin.setValue(max(0, state.start_ep))
            self.start_extra_spin.setValue(max(1, state.start_extra))
            self._start_extra_manual = bool(state.start_extra_manual)
            self.movie_year_edit.setText(state.movie_year)
            self.imdb_edit.setText(state.imdb_id)
            self.output_dir_edit.setText(state.output_override)
            self.pause_chapters_cb.setChecked(state.pause_chapters)
        finally:
            for w in widgets:
                w.blockSignals(False)

        if self._start_extra_manual and self._has_real_mode_a_title():
            _, restored_extras_dir = self._mode_a_output_dirs()
            self._start_extra_manual_dir = self._normalized_extras_dir_key(restored_extras_dir)
        else:
            self._start_extra_manual_dir = ""

        self._apply_mode_a_visibility()
        self._sync_override_chip()
        if hasattr(self, "manual_audio_sub_cb"):
            self._set_manual_audio_sub_state(
                bool(state.manual_audio_sub_enabled),
                state.manual_audio_sub_override,
            )
        self._update_profile_summary()
        if state.badge_text:
            badge = state.badge_text if is_fresh else f"{state.badge_text}  [Cached]"
        else:
            badge = ""

        if not self._is_movie_library(resolved_lib) and state.series_title:
            matched_meta = self._matching_inflight_meta(state.series_title, state.season)
            if matched_meta:
                self.series_edit.blockSignals(True)
                self.series_edit.setText(matched_meta[0])
                self.series_edit.blockSignals(False)
                if matched_meta[1] and not self.episode_titles:
                    self.episode_titles = dict(matched_meta[1])
            effective_series = self.series_edit.text().strip() or state.series_title
            inflight = self._inflight_ranges_for(effective_series, state.season, exclude_disc_spec=state.disc_spec)
            ep_count = sum(1 for t in self.disc_titles if t.title_id in self.title_checked_ids and self._get_title_role(t) == "Episode")
            main_dir, _ = self._mode_a_output_dirs()
            _, existing = self._detect_next_episode_safe(main_dir, state.season)
            report = detect_episode_overlap(self.start_ep_spin.value(), max(1, ep_count), existing, inflight)
            if report.has_overlap:
                self.start_ep_spin.blockSignals(True)
                self.start_ep_spin.setValue(report.suggested_next_ep)
                self.start_ep_spin.blockSignals(False)
                bump_note = f"Auto-set Start Ep to E{report.suggested_next_ep:02d}"
                badge = f"{badge}  •  {bump_note}" if badge else bump_note

        if badge:
            self.disc_badge_label.setText(badge)
            self.disc_badge_label.setVisible(True)
        else:
            self.disc_badge_label.setVisible(False)
        self._populate_titles_table()

    def _switch_to_drive(self, new_spec: str, force: bool = False) -> None:
        if not new_spec:
            return
        if not force and new_spec == self._active_drive_spec:
            return
        self._switching_drive = True
        try:
            if self._active_drive_spec and self._active_drive_spec != new_spec:
                self._save_current_drive_state(self._active_drive_spec)
            self._active_drive_spec = new_spec
            if new_spec in self.drive_states:
                self._restore_drive_state(self.drive_states[new_spec])
            else:
                self._clear_mode_a_view()
        finally:
            self._switching_drive = False
        self._restore_scan_buttons()
        self._refresh_scan_bar()

    def _on_drive_selection_changed(self, _index: int) -> None:
        if self._switching_drive:
            return
        new_spec = str(self.drive_combo.currentData() or "")
        self._switch_to_drive(new_spec, force=False)

    def _on_drive_activated(self, _index: int) -> None:
        if self._switching_drive:
            return
        new_spec = str(self.drive_combo.currentData() or "")
        self._switch_to_drive(new_spec, force=True)

    # ------------------------------------------------------------------ Mode A Naming & Profile Handlers

    def _on_library_mode_changed(self, mode: str) -> None:
        self._apply_mode_a_visibility()
        if not self._syncing_profile_lib:
            self._syncing_profile_lib = True
            try:
                lib = self._get_library(mode)
                if lib.default_profile and lib.default_profile in [
                    self.profile_combo.itemText(i) for i in range(self.profile_combo.count())
                ]:
                    self.profile_combo.setCurrentText(lib.default_profile)
                elif lib.kind == "Movie":
                    self.profile_combo.setCurrentText("Feature Film / Movie")
                elif self.profile_combo.currentText() == "Feature Film / Movie":
                    default_prof = self.profile_manager.get(self.config.default_profile).name
                    if default_prof != "Feature Film / Movie":
                        self.profile_combo.setCurrentText(default_prof)
            finally:
                self._syncing_profile_lib = False
        self._save_ui_prefs()
        self._sync_start_extra_manual_for_target()
        if self.disc_titles:
            self._reset_title_roles_for_mode()
            self._auto_select_titles()
        self._auto_suggest_start_extras(force_refresh=True)
        self._update_mode_a_preview()

    def _resolve_target_library_for_profile(self, profile: PublisherProfile, current_lib_name: str) -> Optional[str]:
        """Return the matching library name when a profile requires a Movie or TV library switch."""
        libs = self.config.library_destinations()
        if not libs:
            return None
        if profile.default_library:
            for lib in libs:
                if lib.name.lower() == profile.default_library.lower():
                    return lib.name
        cur_lib = self._get_library(current_lib_name)
        if profile.title_strategy == "feature_preferred" and cur_lib.kind != "Movie":
            movie_lib = next((l for l in libs if l.kind == "Movie"), None)
            if movie_lib:
                return movie_lib.name
        elif profile.title_strategy in ("episodes_preferred", "mega_preferred") and cur_lib.kind == "Movie":
            tv_lib = next((l for l in libs if l.kind == "TV"), None)
            if tv_lib:
                return tv_lib.name
        return None

    def _on_profile_changed(self, name: str) -> None:
        profile = self.profile_manager.get(name)
        if not self._syncing_profile_lib:
            target_lib = self._resolve_target_library_for_profile(profile, self.library_mode_combo.currentText())
            if target_lib and self.library_mode_combo.currentText() != target_lib:
                self._syncing_profile_lib = True
                try:
                    self.library_mode_combo.setCurrentText(target_lib)
                    self._apply_mode_a_visibility()
                finally:
                    self._syncing_profile_lib = False
        self.manual_review_cb.blockSignals(True)
        self.manual_review_cb.setChecked(bool(profile.always_manual_review))
        self.manual_review_cb.blockSignals(False)
        if hasattr(self, "manual_audio_sub_cb"):
            self._set_manual_audio_sub_state(False)
        self._save_ui_prefs()
        self._refresh_tool_warnings()
        self._update_profile_summary()
        self._sync_direct_rip_availability()
        if self.disc_titles:
            self._reset_title_roles_for_mode()
            self._auto_select_titles()
        self._update_mode_a_preview()

    def _on_signs_toggle_changed(self, _checked: bool) -> None:
        self._save_ui_prefs()
        if self.mode_b_inspection is not None or self.mode_b_join_inspections:
            self._reapply_mode_b_triage()

    def _on_mode_a_imdb_changed(self, text: str) -> None:
        extracted = extract_imdb_id(text)
        if extracted and extracted != text.strip():
            self.imdb_edit.blockSignals(True)
            self.imdb_edit.setText(extracted)
            self.imdb_edit.blockSignals(False)
        self._on_mode_a_naming_changed()

    def _on_mode_a_season_changed(self) -> None:
        self._auto_suggest_start_episode()
        self._on_mode_a_naming_changed()

    def _on_mode_a_naming_changed(self) -> None:
        self._save_ui_prefs()
        self._sync_start_extra_manual_for_target()
        if self.disc_titles:
            self._populate_titles_table()
        self._update_mode_a_preview()

    def _on_mode_a_override_text_changed(self) -> None:
        self._sync_override_chip()
        self._on_mode_a_naming_changed()
        self._auto_suggest_start_extras(force_refresh=True)

    def _sync_override_chip(self) -> None:
        raw = self.output_dir_edit.text().strip()
        if raw:
            short = Path(raw).name or raw
            self.override_chip_label.setText(f"Folder: {short}")
            self.override_chip_label.setToolTip(raw)
            self.override_chip_label.setVisible(True)
            self.clear_override_btn.setVisible(True)
        else:
            self.override_chip_label.setVisible(False)
            self.clear_override_btn.setVisible(False)

    def _browse_mode_a_override(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Custom Output Folder", self.output_dir_edit.text())
        if path:
            self.output_dir_edit.setText(path)

    def _series_season_key(self, series: str, season: int) -> tuple[str, int]:
        return (sanitize_filename(series).lower(), season)

    def _inflight_ranges_for(
        self,
        series: str,
        season: int,
        exclude_disc_spec: str = "",
    ) -> list[QueuedEpisodeRange]:
        matched: list[QueuedEpisodeRange] = []
        for (k_series, k_season), ranges in self.queued_episode_ranges.items():
            if k_season == season and series_titles_match(k_series, series):
                for r in ranges:
                    if not exclude_disc_spec or r.disc_spec != exclude_disc_spec:
                        matched.append(r)
        return matched

    def _matching_inflight_meta(self, series: str, season: int) -> Optional[tuple[str, dict[int, str]]]:
        if not series.strip():
            return None
        for (k_series, k_season), meta in self._inflight_series_meta.items():
            if k_season == season and series_titles_match(k_series, series):
                return meta
        return None

    def _mode_a_output_dirs(self) -> tuple[Path, Path]:
        override = self.output_dir_edit.text().strip()
        title = self.series_edit.text().strip() or "Untitled"
        lib = self._get_library(self.library_mode_combo.currentText())
        if lib.kind == "Movie":
            m_dir = resolve_movie_output_dir(
                lib.root_dir,
                title,
                self.movie_year_edit.text().strip(),
                extract_imdb_id(self.imdb_edit.text()),
                self.config.media_server_format,
                custom_override=override,
            )
            return m_dir, m_dir
        return resolve_tv_output_dirs(
            lib.root_dir,
            title,
            self.season_spin.value(),
            custom_override=override,
        )

    def _detect_next_episode_safe(
        self,
        season_dir: str | Path,
        season: int,
        queued_max_episode: int = 0,
        timeout_s: float = 0.8,
    ) -> tuple[int, list[int]]:
        """Timeout-guarded episode folder scan so slow/busy NAS shares never freeze the UI."""
        fallback = (max(0, int(queued_max_episode or 0)) + 1, [])
        ok, res = run_with_timeout(
            lambda: detect_next_episode_number(season_dir, season, queued_max_episode=queued_max_episode),
            timeout_s=timeout_s,
            default=fallback,
        )
        if not ok:
            self.append_log(
                f"[preflight] Skipped slow episode folder scan ({season_dir}) after {timeout_s:.1f}s — NAS busy."
            )
        return res

    def _auto_suggest_start_episode(self) -> None:
        if self._is_movie_library(self.library_mode_combo.currentText()):
            return
        series = self.series_edit.text().strip()
        if not series:
            return
        season = self.season_spin.value()
        season_dir, _ = self._mode_a_output_dirs()
        queued_max = 0
        for (k_series, k_season), mx in self.queued_max_episodes.items():
            if k_season == season and series_titles_match(k_series, series):
                queued_max = max(queued_max, mx)
        inflight = self._inflight_ranges_for(series, season, exclude_disc_spec=self._active_drive_spec)
        if inflight:
            queued_max = max(queued_max, max(max(r.start_ep, r.end_ep) for r in inflight))
        next_ep, existing = self._detect_next_episode_safe(season_dir, season, queued_max_episode=queued_max)
        if existing or queued_max > 0:
            self.start_ep_spin.blockSignals(True)
            self.start_ep_spin.setValue(next_ep)
            self.start_ep_spin.blockSignals(False)
            note = f"Auto-set Start Ep to E{next_ep:02d}"
            if inflight:
                last_r = inflight[-1]
                note += f" ({last_r.disc_spec} queued E{last_r.start_ep:02d}-E{last_r.end_ep:02d})"
            elif existing:
                note += f" (found E{existing[0]:02d}-E{existing[-1]:02d} in {season_dir})"
            cur = self.disc_badge_label.text()
            self.disc_badge_label.setText(f"{cur}  •  {note}" if cur else note)
            self.disc_badge_label.setVisible(True)

    def _update_mode_a_preview(self) -> None:
        main_dir, _ = self._mode_a_output_dirs()
        title = self.series_edit.text().strip() or "Untitled"
        if self._is_movie_library(self.library_mode_combo.currentText()):
            _, mf = format_movie_folder_and_filename(
                title,
                self.movie_year_edit.text().strip(),
                extract_imdb_id(self.imdb_edit.text()),
                self.config.media_server_format,
            )
            self.preview_label.setText(f"Preview ({self.config.media_server_format} Movie): {main_dir / mf}")
            return

        season = self.season_spin.value()
        start_ep = self.start_ep_spin.value()
        ep_title = self.episode_titles.get(start_ep, "")
        first_file = format_episode_filename(title, season, start_ep, ep_title)
        meta_hint = f"  [{len(self.episode_titles)} ep titles loaded]" if self.episode_titles else ""
        self.preview_label.setText(f"Preview: {main_dir / first_file}{meta_hint}")

    # ------------------------------------------------------------------ Metadata Lookups (Isolated)

    def _finish_meta_fetch(self) -> None:
        self._meta_fetch_active = False
        self.fetch_eps_btn.setText("Fetch Ep Titles")
        self.fetch_eps_btn.setEnabled(True)
        self.mode_b_fetch_btn.setText("Fetch Ep Titles")
        self.mode_b_fetch_btn.setEnabled(True)
        if hasattr(self, "rename_lookup_tv_btn"):
            self.rename_lookup_tv_btn.setText("Lookup Episodes")
            self.rename_lookup_tv_btn.setEnabled(True)
        if not self._preflight_active:
            self.start_btn.setEnabled(True)

    def _offer_custom_search_fallback(self, title: str, message: str, target_mode: str) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(message)
        box.setInformativeText(
            "Open Custom Search to try an alternate title, switch metadata providers (OMDb/TVMaze/Jikan), or paste an episode list from any webpage?"
        )
        open_btn = box.addButton("Custom Search / Paste...", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(open_btn)
        box.exec()
        if box.clickedButton() == open_btn:
            self._open_custom_search(target_mode)

    def _open_custom_search(self, target_mode: str) -> None:
        is_b = target_mode == "mode_b"
        is_ren = target_mode == "rename"
        if is_ren:
            init_query = self.rename_series_edit.text().strip()
            init_season = self.rename_season_spin.value()
            init_start_ep = max(1, self.rename_start_ep_spin.value())
        elif is_b:
            init_query = self.mode_b_series_edit.text().strip()
            init_season = self.mode_b_season_spin.value()
            init_start_ep = max(1, self.mode_b_start_ep_spin.value())
        else:
            init_query = self.series_edit.text().strip()
            init_season = self.season_spin.value()
            init_start_ep = max(1, self.start_ep_spin.value())
        dlg = CustomSearchDialog(
            self.config,
            initial_query=init_query,
            initial_season=init_season,
            initial_start_episode=init_start_ep,
            log_cb=self.append_log,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if is_ren:
            self.rename_series_edit.setText(dlg.selected_series_title)
            self.rename_season_spin.setValue(dlg.selected_season)
            self._rename_episode_titles = dict(dlg.fetched_episodes)
            self.process_status_label.setText(
                f"[Batch Rename] Loaded {len(dlg.fetched_episodes)} episode title(s) from {dlg.selected_provider}."
            )
            self._refresh_rename_preview()
        elif is_b:
            self.mode_b_series_edit.setText(dlg.selected_series_title)
            self.mode_b_season_spin.setValue(dlg.selected_season)
            self.mode_b_episode_titles = dict(dlg.fetched_episodes)
            self.process_status_label.setText(
                f"[Mode B] Loaded {len(dlg.fetched_episodes)} episode title(s) from {dlg.selected_provider}."
            )
            self._update_mode_b_preview()
        else:
            self.series_edit.setText(dlg.selected_series_title)
            self.season_spin.setValue(dlg.selected_season)
            self.episode_titles = dict(dlg.fetched_episodes)
            self._auto_suggest_start_episode()
            self._auto_suggest_start_extras(force_refresh=True)
            self.process_status_label.setText(
                f"Loaded {len(dlg.fetched_episodes)} episode title(s) for Season {dlg.selected_season} ({dlg.selected_provider})."
            )
            if self.disc_titles:
                self._populate_titles_table()
                self._save_current_drive_state(self._active_drive_spec)
            self._update_mode_a_preview()

    def _start_tv_lookup(self, target_mode: str) -> None:
        if self._meta_fetch_active:
            return
        self._meta_target_mode = target_mode
        if target_mode == "rename":
            query = self.rename_series_edit.text().strip()
            season = self.rename_season_spin.value()
            btn = self.rename_lookup_tv_btn
        elif target_mode == "mode_b":
            query = self.mode_b_series_edit.text().strip()
            season = self.mode_b_season_spin.value()
            btn = self.mode_b_fetch_btn
        else:
            query = self.series_edit.text().strip()
            season = self.season_spin.value()
            btn = self.fetch_eps_btn
            self._meta_target_disc_spec = self._active_drive_spec

        if not query:
            QMessageBox.information(self, "Series Title Needed", "Enter a Series Title to search.")
            return
        provider = self.config.metadata_provider
        self.append_log(f"[meta] Searching {provider} for '{query}' (Season {season})...")
        self.process_status_label.setText(f"Searching {provider} for '{query}'...")
        self._meta_fetch_active = True
        btn.setText("Fetching...")
        btn.setEnabled(False)
        if target_mode == "mode_a":
            self.start_btn.setEnabled(False)

        self._meta_worker = MetadataLookupWorker(
            action="search_tv",
            provider=provider,
            query=query,
            season=season,
            tmdb_key=self.config.tmdb_api_key,
            omdb_key=self.config.omdb_api_key,
            parent=self,
        )
        self._meta_worker.shows_found.connect(self._on_tv_shows_found)
        self._meta_worker.error_occurred.connect(self._on_meta_error)
        self._meta_worker.start()

    def _on_tv_shows_found(self, shows: list[ShowSearchResult]) -> None:
        if not shows:
            self._finish_meta_fetch()
            self.append_log(f"[meta] {self.config.metadata_provider} returned 0 show matches.")
            self._offer_custom_search_fallback(
                "No Matching Shows Found",
                f"{self.config.metadata_provider} returned 0 matching TV shows.",
                self._meta_target_mode,
            )
            return
        chosen = shows[0]
        if len(shows) > 1:
            labels = [s.display_label for s in shows]
            picked, ok = QInputDialog.getItem(
                self, "Select TV Show", f"Choose matching show ({self.config.metadata_provider}):", labels, 0, False
            )
            if not ok:
                self._finish_meta_fetch()
                return
            chosen = shows[labels.index(picked)]

        is_b = self._meta_target_mode == "mode_b"
        is_ren = self._meta_target_mode == "rename"
        if is_ren:
            title_edit = self.rename_series_edit
            season_spin = self.rename_season_spin
            btn = self.rename_lookup_tv_btn
        elif is_b:
            title_edit = self.mode_b_series_edit
            season_spin = self.mode_b_season_spin
            btn = self.mode_b_fetch_btn
        else:
            title_edit = self.series_edit
            season_spin = self.season_spin
            btn = self.fetch_eps_btn

        self.append_log(
            f"[meta] {chosen.provider} returned {len(shows)} show match(es); selected '{chosen.title}' (ID {chosen.show_id})."
        )
        title_edit.setText(chosen.title)
        if not is_b and not is_ren:
            self._auto_suggest_start_episode()
            self._auto_suggest_start_extras(force_refresh=True)
        self.process_status_label.setText(f"Fetching Season {season_spin.value()} episodes for {chosen.title}...")
        btn.setText("Fetching...")
        btn.setEnabled(False)
        if not is_b and not is_ren:
            self.start_btn.setEnabled(False)

        self._meta_worker = MetadataLookupWorker(
            action="fetch_episodes",
            provider=chosen.provider,
            show_id=chosen.show_id,
            season=season_spin.value(),
            tmdb_key=self.config.tmdb_api_key,
            omdb_key=self.config.omdb_api_key,
            parent=self,
        )
        self._meta_worker.episodes_fetched.connect(self._on_episodes_fetched)
        self._meta_worker.error_occurred.connect(self._on_meta_error)
        self._meta_worker.start()

    def _on_episodes_fetched(self, episodes: dict[int, str]) -> None:
        self._finish_meta_fetch()
        is_b = self._meta_target_mode == "mode_b"
        is_ren = self._meta_target_mode == "rename"
        season_num = (
            self.rename_season_spin.value()
            if is_ren
            else (self.mode_b_season_spin.value() if is_b else self.season_spin.value())
        )
        self.append_log(
            f"[meta] {self.config.metadata_provider} returned {len(episodes)} episode title(s) for Season {season_num}."
        )
        if is_ren:
            self._rename_episode_titles = dict(episodes)
            self.process_status_label.setText(f"[Batch Rename] Loaded {len(episodes)} episode title(s).")
            if not episodes:
                self._offer_custom_search_fallback(
                    "No Episode Titles Found",
                    f"{self.config.metadata_provider} returned 0 episode titles for Season {season_num}.",
                    "rename",
                )
            elif are_placeholder_episode_titles(episodes):
                self.append_log(
                    f"[meta-warn] {self.config.metadata_provider} returned placeholder episode titles ('Episode 1', 'Episode 2', ...)."
                )
                self._offer_custom_search_fallback(
                    "Placeholder Episode Titles Returned",
                    f"{self.config.metadata_provider} returned generic placeholder titles ('Episode 1', 'Episode 2', ...) for Season {season_num}.",
                    "rename",
                )
            self._refresh_rename_preview()
        elif is_b:
            self.mode_b_episode_titles = dict(episodes)
            self.process_status_label.setText(f"[Mode B] Loaded {len(episodes)} episode title(s).")
            if not episodes:
                self._offer_custom_search_fallback(
                    "No Episode Titles Found",
                    f"{self.config.metadata_provider} returned 0 episode titles for Season {season_num}.",
                    "mode_b",
                )
            elif are_placeholder_episode_titles(episodes):
                self.append_log(
                    f"[meta-warn] {self.config.metadata_provider} returned placeholder episode titles ('Episode 1', 'Episode 2', ...)."
                )
                self._offer_custom_search_fallback(
                    "Placeholder Episode Titles Returned",
                    f"{self.config.metadata_provider} returned generic placeholder titles ('Episode 1', 'Episode 2', ...) for Season {season_num}.",
                    "mode_b",
                )
            self._update_mode_b_preview()
        else:
            target_spec = self._meta_target_disc_spec or self._active_drive_spec
            if target_spec in self.drive_states and target_spec != self._active_drive_spec:
                self.drive_states[target_spec].episode_titles = dict(episodes)
                self.process_status_label.setText(
                    f"[{target_spec}] Loaded {len(episodes)} episode title(s) for Season {season_num}."
                )
            else:
                self.episode_titles = dict(episodes)
                self.process_status_label.setText(
                    f"Loaded {len(episodes)} episode title(s) for Season {season_num}."
                )
                if self.disc_titles:
                    self._populate_titles_table()
                    if target_spec in self.drive_states:
                        self.drive_states[target_spec].episode_titles = dict(episodes)
                self._update_mode_a_preview()
            if not episodes:
                self._offer_custom_search_fallback(
                    "No Episode Titles Found",
                    f"{self.config.metadata_provider} returned 0 episode titles for Season {season_num}.",
                    "mode_a",
                )
            elif are_placeholder_episode_titles(episodes):
                self.append_log(
                    f"[meta-warn] {self.config.metadata_provider} returned placeholder episode titles ('Episode 1', 'Episode 2', ...)."
                )
                self._offer_custom_search_fallback(
                    "Placeholder Episode Titles Returned",
                    f"{self.config.metadata_provider} returned generic placeholder titles ('Episode 1', 'Episode 2', ...) for Season {season_num}.",
                    "mode_a",
                )

    def _start_movie_lookup(self, target_mode: str) -> None:
        self._meta_target_mode = target_mode
        if target_mode == "rename":
            query = self.rename_series_edit.text().strip()
            btn = self.rename_lookup_imdb_btn
        elif target_mode == "mode_b":
            query = self.mode_b_series_edit.text().strip()
            btn = self.mode_b_lookup_imdb_btn
        else:
            query = self.series_edit.text().strip()
            btn = self.lookup_imdb_btn
        if not query:
            QMessageBox.information(self, "Movie Title Needed", "Enter a Movie Title to search IMDb.")
            return
        self.process_status_label.setText(f"Looking up '{query}' on IMDb...")
        btn.setEnabled(False)
        self._meta_worker = MetadataLookupWorker(
            action="search_movie",
            provider="IMDb",
            query=query,
            tmdb_key=self.config.tmdb_api_key,
            omdb_key=self.config.omdb_api_key,
            parent=self,
        )
        self._meta_worker.movies_found.connect(self._on_movies_found)
        self._meta_worker.error_occurred.connect(self._on_meta_error)
        self._meta_worker.finished.connect(lambda: btn.setEnabled(True))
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

        if self._meta_target_mode == "rename":
            self.rename_series_edit.setText(chosen.title)
            if chosen.year:
                self.rename_year_edit.setText(chosen.year)
            if chosen.imdb_id:
                self.rename_imdb_edit.setText(chosen.imdb_id)
            self._refresh_rename_preview()
        elif self._meta_target_mode == "mode_b":
            self.mode_b_series_edit.setText(chosen.title)
            if chosen.year:
                self.mode_b_year_edit.setText(chosen.year)
            if chosen.imdb_id:
                self.mode_b_imdb_edit.setText(chosen.imdb_id)
        else:
            self.series_edit.setText(chosen.title)
            if chosen.year:
                self.movie_year_edit.setText(chosen.year)
            if chosen.imdb_id:
                self.imdb_edit.setText(chosen.imdb_id)
        self.process_status_label.setText(f"Matched {chosen.display_label}")

    def _open_imdb_in_browser(self, title_query: str) -> None:
        q = urllib.parse.quote(title_query.strip())
        webbrowser.open(f"https://www.imdb.com/find/?q={q}" if q else "https://www.imdb.com/")

    def _on_meta_error(self, msg: str) -> None:
        self._finish_meta_fetch()
        self.append_log(f"[meta-error] {msg}")
        self.process_status_label.setText(f"Metadata lookup failed: {msg}")
        is_tv_mode = (
            not (self._is_movie_library(self.mode_b_library_combo.currentText()) or self._is_mode_b_join_mode())
            if self._meta_target_mode == "mode_b"
            else not self._is_movie_library(self.library_mode_combo.currentText())
        )
        if is_tv_mode and self._meta_target_mode in ("mode_a", "mode_b"):
            self._offer_custom_search_fallback("Metadata Lookup Error", msg, self._meta_target_mode)
        else:
            QMessageBox.warning(self, "Metadata Lookup Error", msg)

    # ------------------------------------------------------------------ Mode A: Drive & Disc Scan

    def _ensure_makemkv_exists(self) -> bool:
        if _safe_is_file(self.config.makemkv_path):
            return True
        QMessageBox.warning(self, "MakeMKV Not Found", f"{_MAKEMKV_EXE_LABEL} not found at:\n{self.config.makemkv_path}\n\nOpen Settings to configure.")
        return False

    def _ensure_mkvmerge_exists(self) -> bool:
        if _safe_is_file(self.config.mkvmerge_path):
            return True
        QMessageBox.warning(self, "MKVToolNix Not Found", f"{_MKVMERGE_EXE_LABEL} not found at:\n{self.config.mkvmerge_path}\n\nOpen Settings to configure.")
        return False

    def _show_scan_bar(self, message: str, determinate: bool = False, pct: int = 0) -> None:
        self.scan_status_label.setText(message)
        if determinate:
            if self.scan_progress_bar.maximum() == 0:
                self.scan_progress_bar.setRange(0, 100)
            self.scan_progress_bar.setValue(max(0, min(100, pct)))
        else:
            if self.scan_progress_bar.maximum() != 0:
                self.scan_progress_bar.setRange(0, 0)
        self.cancel_scan_btn.setEnabled(True)
        self.scan_bar_frame.setVisible(True)

    def _hide_scan_bar_if_idle(self) -> None:
        self._refresh_scan_bar()

    def _refresh_scan_bar(self) -> None:
        drive_busy = bool(self._drive_worker and self._drive_worker.isRunning())
        if drive_busy:
            self.cancel_scan_btn.setText("Cancel Scan")
            return
        scanning = self._active_scanning_drives()
        if not scanning:
            self.scan_bar_frame.setVisible(False)
            self.cancel_scan_btn.setText("Cancel Scan")
            return
        focus_spec = self._active_drive_spec if self._active_drive_spec in scanning else sorted(scanning)[0]
        pct, st = self._scan_progress_map.get(focus_spec, (0, "Opening disc..."))
        extra = f"  ({len(scanning)} drives scanning)" if len(scanning) > 1 else ""
        self.cancel_scan_btn.setText(f"Cancel {focus_spec}" if len(scanning) > 1 else "Cancel Scan")
        self._show_scan_bar(f"[{focus_spec}] {st}{extra}", determinate=(pct > 0), pct=pct)

    def _restore_scan_buttons(self) -> None:
        drive_busy = bool(self._drive_worker and self._drive_worker.isRunning())
        scanning = self._active_scanning_drives()
        active_spec = str(self.drive_combo.currentData() or self._active_drive_spec or "disc:0")
        active_scanning = active_spec in scanning
        active_ripping = self.queue_manager.is_drive_busy(active_spec)

        self.detect_drives_btn.setText("Detecting..." if drive_busy else "Detect Drives")
        self.detect_drives_btn.setEnabled(not drive_busy and not scanning)
        self.scan_disc_btn.setText("Scanning..." if active_scanning else "Scan Disc")
        self.scan_disc_btn.setEnabled(not drive_busy and not active_scanning and not active_ripping)
        if hasattr(self, "scan_all_btn"):
            self.scan_all_btn.setEnabled(not drive_busy)
        self._refresh_drive_combo_labels()
        self._refresh_rip_footer()

    def _cancel_active_scan(self) -> None:
        self._pending_scan_queue.clear()
        if self._preflight_timer is not None:
            self._preflight_timer.stop()
            self._preflight_timer.deleteLater()
            self._preflight_timer = None
            self._preflight_active = False
        self._pending_scan_queue.clear()
        if self._drive_worker and self._drive_worker.isRunning():
            self._drive_worker.cancel()
            self.scan_status_label.setText("Cancelling drive detection...")
            self.cancel_scan_btn.setEnabled(False)
            self.append_log("[scan] Cancelling drive detection...")
            return
        scanning = self._active_scanning_drives()
        if not scanning:
            return
        target = self._active_drive_spec if self._active_drive_spec in scanning else sorted(scanning)[0]
        worker = self._disc_workers.get(target)
        if worker and worker.isRunning():
            worker.cancel()
        self.scan_status_label.setText(f"[{target}] Cancelling scan...")
        self.cancel_scan_btn.setEnabled(False)
        self.append_log(f"[scan] Cancelling active scan on {target}...")

    def _on_scan_cancelled(self, label: str, disc_spec: str = "") -> None:
        self._pending_scan_queue.clear()
        if disc_spec:
            self._scan_progress_map.pop(disc_spec, None)
        self.append_log(f"[scan] {label} cancelled.")
        self._restore_scan_buttons()
        self._refresh_scan_bar()

    def _on_drive_scan_finished(self) -> None:
        self._drive_worker = None
        self._restore_scan_buttons()
        self._refresh_scan_bar()

    def _on_disc_scan_finished(self, disc_spec: str) -> None:
        self._disc_workers.pop(disc_spec, None)
        self._scan_progress_map.pop(disc_spec, None)
        self._restore_scan_buttons()
        self._refresh_scan_bar()
        while self._pending_scan_queue:
            next_spec = self._pending_scan_queue.pop(0)
            if next_spec not in self.queue_manager.busy_drives() and next_spec not in self._active_scanning_drives():
                QTimer.singleShot(250, lambda ds=next_spec: self._launch_disc_scan(ds, prompt_duplicate=False))
                break

    def _on_disc_scan_progress(self, disc_spec: str, pct: int, status: str) -> None:
        self._scan_progress_map[disc_spec] = (pct, status)
        self._refresh_drive_combo_labels()
        self._refresh_scan_bar()

    def _start_drive_scan(self) -> None:
        if not self._ensure_makemkv_exists():
            return
        if (self._drive_worker and self._drive_worker.isRunning()) or self._active_scanning_drives():
            return
        use_noscan = bool(self.queue_manager.busy_drives())
        self.detect_drives_btn.setText("Detecting...")
        self.detect_drives_btn.setEnabled(False)
        self.scan_disc_btn.setEnabled(False)
        self.scan_all_btn.setEnabled(False)
        msg = "Detecting optical drives... (safe multi-drive mode)" if use_noscan else "Detecting optical drives..."
        self._show_scan_bar(msg, determinate=False)

        self._drive_worker = DriveScanWorker(self.config.makemkv_path, noscan=use_noscan, parent=self)
        self._drive_worker.log_line.connect(self.append_log)
        self._drive_worker.drives_found.connect(self._on_drives_found)
        self._drive_worker.cancelled.connect(lambda: self._on_scan_cancelled("Drive detection"))
        self._drive_worker.error_occurred.connect(lambda msg: self._on_scan_error(msg, ""))
        self._drive_worker.finished.connect(self._on_drive_scan_finished)
        self._drive_worker.start()

    def _on_drives_found(self, drives: list[OpticalDrive]) -> None:
        prev_spec = self._active_drive_spec
        self._save_current_drive_state(prev_spec)
        self.discovered_drives = drives
        self._switching_drive = True
        try:
            self.drive_combo.clear()
            if not drives:
                self.drive_combo.addItem("disc:0", "disc:0")
                self.drive_combo.addItem("disc:1", "disc:1")
                self._active_drive_spec = "disc:0"
                self.append_log("[scan] No optical drives reported; using default disc:0 / disc:1.")
                if self._active_drive_spec not in self.drive_states:
                    self.disc_badge_label.setText("No optical drives reported — using default disc:0 / disc:1.")
                    self.disc_badge_label.setVisible(True)
                return

            busy = self.queue_manager.busy_drives()
            best_idx = 0
            preserved_idx = -1
            for i, drv in enumerate(drives):
                self.drive_combo.addItem(drv.display_label, drv.spec)
                if drv.spec == prev_spec and drv.spec not in busy:
                    preserved_idx = i
                if drv.has_disc and drv.spec not in busy:
                    best_idx = i
            chosen_idx = preserved_idx if preserved_idx >= 0 else best_idx
            self.drive_combo.setCurrentIndex(chosen_idx)
            self._active_drive_spec = str(self.drive_combo.currentData() or "disc:0")
        finally:
            self._switching_drive = False

        self._on_busy_drives_changed(self.queue_manager.busy_drives())
        if self._active_drive_spec in self.drive_states:
            self._restore_drive_state(self.drive_states[self._active_drive_spec])
        else:
            if prev_spec != self._active_drive_spec:
                self._clear_mode_a_view()
            self.disc_badge_label.setText(f"Found {len(drives)} optical drive(s) — select a drive and click Scan Disc.")
            self.disc_badge_label.setVisible(True)
        self.append_log(f"[scan] Found {len(drives)} optical drive(s).")

    def _start_disc_scan(self) -> None:
        disc_spec = str(self.drive_combo.currentData() or "disc:0")
        self._launch_disc_scan(disc_spec, prompt_duplicate=True)

    def _start_scan_all_drives(self) -> None:
        if not self._ensure_makemkv_exists():
            return
        if self._preflight_timer is not None:
            self._preflight_timer.stop()
            self._preflight_timer.deleteLater()
            self._preflight_timer = None
            self._preflight_active = False
        if self._drive_worker and self._drive_worker.isRunning():
            return
        busy = self.queue_manager.busy_drives()
        scanning = self._active_scanning_drives()

        candidates: list[str] = []
        if self.discovered_drives:
            candidates = [
                d.spec
                for d in self.discovered_drives
                if d.has_disc and d.spec not in busy and d.spec not in scanning and d.spec not in self.drive_states
            ]
            if not candidates:
                candidates = [
                    d.spec
                    for d in self.discovered_drives
                    if d.has_disc and d.spec not in busy and d.spec not in scanning
                ]
        else:
            for idx in range(self.drive_combo.count()):
                spec = str(self.drive_combo.itemData(idx) or "")
                if spec and spec not in busy and spec not in scanning and spec not in self.drive_states:
                    candidates.append(spec)

        if not candidates:
            QMessageBox.information(
                self,
                "No Idle Drives to Scan",
                "No idle optical drives with loaded discs are ready to scan.\n"
                "Click 'Detect Drives' if you just inserted new discs.",
            )
            return

        self.append_log(f"[scan] Launching sequential scan across {len(candidates)} drive(s): {', '.join(candidates)}")
        self._pending_scan_queue = list(candidates[1:])
        self._launch_disc_scan(candidates[0], prompt_duplicate=False)

    def _launch_disc_scan(self, disc_spec: str, prompt_duplicate: bool = True) -> None:
        if not self._ensure_makemkv_exists():
            return
        if self._preflight_timer is not None:
            self._preflight_timer.stop()
            self._preflight_timer.deleteLater()
            self._preflight_timer = None
            self._preflight_active = False
        if self._drive_worker and self._drive_worker.isRunning():
            return
        if disc_spec in self._active_scanning_drives():
            return
        if self.queue_manager.is_drive_busy(disc_spec):
            if prompt_duplicate:
                QMessageBox.warning(self, "Drive Busy", f"{disc_spec} is currently ripping a disc. Pick an idle drive.")
            return

        # Duplicate Scan Guard: only prompt if this drive currently has a non-empty cached scan loaded
        cached_state = self.drive_states.get(disc_spec)
        if prompt_duplicate and cached_state is not None and cached_state.titles:
            prev_name = cached_state.disc_name or disc_spec
            ans = QMessageBox.question(
                self,
                "Already Scanned",
                f"You already scanned {disc_spec} ({prev_name}) in this session.\n\nScan again?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        self._scan_progress_map[disc_spec] = (0, "Opening disc...")
        device_path = ""
        for drv in self.discovered_drives:
            if drv.spec == disc_spec:
                device_path = drv.device_path
                break
        worker = DiscInfoWorker(
            self.config.makemkv_path,
            disc_spec,
            directio=False,
            device_path=device_path,
            parent=self,
        )
        self._disc_workers[disc_spec] = worker
        worker.log_line.connect(self.append_log)
        worker.progress_updated.connect(
            lambda pct, st, ds=disc_spec: self._on_disc_scan_progress(ds, pct, st)
        )
        worker.disc_scanned.connect(lambda name, titles, ds=disc_spec: self._on_disc_scanned(ds, name, titles))
        worker.decryption_warning_detected.connect(self._on_decryption_conflict_detected)
        worker.cancelled.connect(lambda ds=disc_spec: self._on_scan_cancelled(f"Disc scan ({ds})", ds))
        worker.error_occurred.connect(lambda msg, ds=disc_spec: self._on_scan_error(msg, ds))
        worker.finished.connect(lambda ds=disc_spec: self._on_disc_scan_finished(ds))
        worker.start()

        self._restore_scan_buttons()
        self._refresh_scan_bar()

    def _default_compress_for_role(self, role: str) -> bool:
        if self.auto_compress_all_cb.isChecked():
            return True
        if self.auto_compress_extras_cb.isChecked() and role == "Extra":
            return True
        return False

    def _default_role_for_title(self, title: DiscTitle) -> str:
        is_movie = self._is_movie_library(self.library_mode_combo.currentText())
        if title.duration_seconds > MEGA_TITLE_MIN_SECONDS:
            return "Feature Film" if is_movie else "Multi-Episode"
        if not is_movie and EPISODE_MIN_SECONDS <= title.duration_seconds <= EPISODE_MAX_SECONDS:
            return "Episode"
        return "Extra"

    def _reset_title_roles_for_mode(self) -> None:
        self.title_roles.clear()
        self.title_extra_types.clear()
        self.title_extra_names.clear()
        self.title_compress_ids.clear()
        extra_idx = 1
        for t in self.disc_titles:
            role = self._default_role_for_title(t)
            self.title_roles[t.title_id] = role
            self.title_extra_types[t.title_id] = "Featurettes"
            if self._default_compress_for_role(role):
                self.title_compress_ids.add(t.title_id)
            if role == "Extra":
                self.title_extra_names[t.title_id] = f"Extra {extra_idx}"
                extra_idx += 1
            else:
                self.title_extra_names[t.title_id] = f"Extra Title {t.title_id}"

    def _get_title_role(self, title: DiscTitle) -> str:
        role = self.title_roles.get(title.title_id, self._default_role_for_title(title))
        if self._is_movie_library(self.library_mode_combo.currentText()) and role in ("Episode", "Multi-Episode"):
            return "Extra"
        return role

    def _build_scanned_drive_state(self, disc_spec: str, disc_name: str, titles: list[DiscTitle]) -> DriveScanState:
        lib = self._get_library(self.library_mode_combo.currentText())
        lib_mode = lib.name
        is_movie = lib.kind == "Movie"
        profile_name = self.profile_combo.currentText()
        profile = self.profile_manager.get(profile_name)

        roles: dict[int, str] = {}
        extra_types: dict[int, str] = {}
        extra_names: dict[int, str] = {}
        compress_ids: set[int] = set()
        extra_idx = 1
        for t in titles:
            if t.duration_seconds > MEGA_TITLE_MIN_SECONDS:
                role = "Feature Film" if is_movie else "Multi-Episode"
            elif not is_movie and EPISODE_MIN_SECONDS <= t.duration_seconds <= EPISODE_MAX_SECONDS:
                role = "Episode"
            else:
                role = "Extra"
            roles[t.title_id] = role
            extra_types[t.title_id] = "Featurettes"
            if self._default_compress_for_role(role):
                compress_ids.add(t.title_id)
            if role == "Extra":
                extra_names[t.title_id] = f"Extra {extra_idx}"
                extra_idx += 1
            else:
                extra_names[t.title_id] = f"Extra Title {t.title_id}"

        selected_ids, should_pause = select_recommended_titles(titles, strategy=profile.title_strategy)
        checked_ids = set(selected_ids)
        pause_chapters = False if (is_movie or profile.title_strategy == "feature_preferred") else bool(should_pause and profile.pause_chapters_for_mega)

        parsed = parse_disc_label(disc_name)
        season_val = parsed.season if parsed.season is not None else 1
        matched_meta = None
        if not is_movie and parsed.series_title:
            matched_meta = self._matching_inflight_meta(parsed.series_title, season_val)

        series_title = matched_meta[0] if matched_meta else parsed.series_title
        ep_titles = dict(matched_meta[1]) if (matched_meta and matched_meta[1]) else {}

        badge_parts = []
        if matched_meta:
            badge_parts.append(f"Matched active rip: {matched_meta[0]}")
        if parsed.season is not None:
            badge_parts.append(f"Season {parsed.season}")
        if parsed.disc_number is not None:
            badge_parts.append(f"Disc {parsed.disc_number}")
        if parsed.raw_label:
            badge_parts.append(f"Raw: {parsed.raw_label}")
        badge_parts.append(f"{len(titles)} title(s)")
        badge_text = "Detected: " + "  •  ".join(badge_parts)

        start_ep = 1
        if not is_movie and series_title:
            season_dir, _ = resolve_tv_output_dirs(lib.root_dir, series_title, season_val)
            queued_max = 0
            for (k_series, k_season), mx in self.queued_max_episodes.items():
                if k_season == season_val and series_titles_match(k_series, series_title):
                    queued_max = max(queued_max, mx)
            inflight = self._inflight_ranges_for(series_title, season_val, exclude_disc_spec=disc_spec)
            if inflight:
                queued_max = max(queued_max, max(max(r.start_ep, r.end_ep) for r in inflight))
            next_ep, existing = self._detect_next_episode_safe(season_dir, season_val, queued_max_episode=queued_max)
            if existing or queued_max > 0:
                start_ep = next_ep
                note = f"Auto-set Start Ep to E{next_ep:02d}"
                if inflight:
                    last_r = inflight[-1]
                    note += f" ({last_r.disc_spec} queued E{last_r.start_ep:02d}-E{last_r.end_ep:02d})"
                elif existing:
                    note += f" (found E{existing[0]:02d}-E{existing[-1]:02d} in {season_dir})"
                badge_text = f"{badge_text}  •  {note}"

        return DriveScanState(
            disc_spec=disc_spec,
            disc_name=disc_name,
            titles=list(titles),
            checked_ids=checked_ids,
            roles=roles,
            extra_types=extra_types,
            extra_names=extra_names,
            compress_ids=compress_ids,
            series_title=series_title,
            season=season_val,
            start_ep=start_ep,
            movie_year="",
            imdb_id="",
            episode_titles=ep_titles,
            output_override="",
            library_mode=lib_mode,
            profile_name=profile_name,
            pause_chapters=pause_chapters,
            badge_text=badge_text,
        )

    def _on_disc_scanned(self, disc_spec: str, disc_name: str, titles: list[DiscTitle]) -> None:
        if not titles:
            self.drive_states.pop(disc_spec, None)
            self._refresh_drive_combo_labels()
            if self._active_drive_spec == disc_spec:
                self._clear_mode_a_view()
                self.disc_badge_label.setText(
                    f"[{disc_spec}] Scan returned 0 titles — disc may not be ready or MakeMKV could not open it."
                )
                self.disc_badge_label.setVisible(True)
            self.append_log(
                f"[scan] [{disc_spec}] Scan returned 0 titles (not cached) — check that the disc is mounted and readable."
            )
            return

        for drv in self.discovered_drives:
            if drv.spec == disc_spec:
                drv.disc_name = disc_name
                drv.visible = 2
                break
        state = self._build_scanned_drive_state(disc_spec, disc_name, titles)
        self.drive_states[disc_spec] = state
        self._refresh_drive_combo_labels()

        if self._active_drive_spec == disc_spec:
            self._restore_drive_state(state, is_fresh=True)
            self._save_ui_prefs()
            self.append_log(f"[scan] [{disc_spec}] Scanned {disc_name or 'Disc'}: {len(titles)} title(s) found.")
        else:
            # Background scan finished while user is working on another drive: cache quietly without yanking focus!
            self.process_status_label.setText(
                f"[{disc_spec}] Background scan complete ({len(titles)} title(s)) — switch to {disc_spec} when ready."
            )
            self.append_log(
                f"[scan] [{disc_spec}] Scanned {disc_name or 'Disc'} in background: {len(titles)} title(s) cached."
            )

    def _on_scan_error(self, msg: str, disc_spec: str = "") -> None:
        if disc_spec:
            self._scan_progress_map.pop(disc_spec, None)
        self._restore_scan_buttons()
        self._refresh_scan_bar()
        prefix = f"[{disc_spec}] " if disc_spec else ""
        if msg.startswith("XREVEAL_CONFLICT:"):
            clean_msg = msg[len("XREVEAL_CONFLICT:") :].strip()
            self.append_log(f"[error] {prefix}{clean_msg}")
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("On-the-Fly Decryption Conflict Detected")
            box.setText(f"{prefix}{clean_msg}")
            box.setInformativeText(
                "Pause or disable Xreveal / AnyDVD for this drive, then click Retry Scan — or click Close to dismiss."
            )
            retry_btn = box.addButton("Retry Scan", QMessageBox.ButtonRole.AcceptRole) if disc_spec else None
            box.addButton(QMessageBox.StandardButton.Close)
            if retry_btn is not None:
                box.setDefaultButton(retry_btn)
            box.exec()
            if retry_btn is not None and box.clickedButton() == retry_btn:
                self._launch_disc_scan(disc_spec, prompt_duplicate=False)
            return
        self.append_log(f"[error] {prefix}{msg}")
        QMessageBox.warning(self, "Scan Error", f"{prefix}{msg}")

    def _auto_select_titles(self) -> None:
        profile = self.profile_manager.get(self.profile_combo.currentText())
        is_movie = self._is_movie_library(self.library_mode_combo.currentText())
        selected_ids, should_pause = select_recommended_titles(self.disc_titles, strategy=profile.title_strategy)
        self.title_checked_ids = set(selected_ids)
        self.pause_chapters_cb.setChecked(
            False if (is_movie or profile.title_strategy == "feature_preferred") else (should_pause and profile.pause_chapters_for_mega)
        )
        self._populate_titles_table()

    def _set_all_titles_checked(self, checked: bool) -> None:
        self.title_checked_ids = {t.title_id for t in self.disc_titles} if checked else set()
        self._update_pause_checkbox_from_selection()
        self._populate_titles_table()

    def _update_pause_checkbox_from_selection(self) -> None:
        checked = [t for t in self.disc_titles if t.title_id in self.title_checked_ids]
        non_extras = [t for t in checked if self._get_title_role(t) != "Extra"]
        profile = self.profile_manager.get(self.profile_combo.currentText())
        if self._is_movie_library(self.library_mode_combo.currentText()) or profile.title_strategy == "feature_preferred":
            self.pause_chapters_cb.setChecked(False)
            return
        if any(self._get_title_role(t) == "Multi-Episode" for t in non_extras):
            self.pause_chapters_cb.setChecked(profile.pause_chapters_for_mega)
        elif non_extras:
            self.pause_chapters_cb.setChecked(False)

    def _update_empty_hint(self) -> None:
        self.empty_hint_frame.setVisible(len(self.disc_titles) == 0)

    def _update_extra_columns_visibility(self) -> None:
        has_checked_extra = any(
            t.title_id in self.title_checked_ids and self._get_title_role(t) == "Extra"
            for t in self.disc_titles
        )
        show = self.show_extras_cols_cb.isChecked() or has_checked_extra
        self.titles_table.setColumnHidden(4, not show)
        self.titles_table.setColumnHidden(5, not show)
        show_compress = _safe_is_file(self.config.handbrake_path) or bool(self.title_compress_ids)
        self.titles_table.setColumnHidden(1, not show_compress)

    def _update_selected_totals(self) -> None:
        if not hasattr(self, "selected_totals_label"):
            return
        selected = [t for t in self.disc_titles if t.title_id in self.title_checked_ids]
        if not selected:
            self.selected_totals_label.setText("Selected: 0 titles")
            return
        total_sec = sum(max(0, t.duration_seconds) for t in selected)
        total_gb = sum(max(0.0, t.size_gb) for t in selected)
        hrs, rem = divmod(total_sec, 3600)
        mins = rem // 60
        dur_txt = f"{hrs}h {mins:02d}m" if hrs else f"{mins}m"
        comp_n = sum(1 for t in selected if t.title_id in self.title_compress_ids)
        comp_txt = f" • {comp_n} compress" if comp_n else ""
        noun = "title" if len(selected) == 1 else "titles"
        self.selected_totals_label.setText(f"Selected: {len(selected)} {noun} • {dur_txt} • {total_gb:.1f} GB{comp_txt}")

    def _on_title_role_changed(self, title_id: int, new_role: str) -> None:
        if self._updating_tables:
            return
        self.title_roles[title_id] = new_role
        if new_role == "Extra":
            self.title_checked_ids.add(title_id)
            if self.auto_compress_extras_cb.isChecked():
                self.title_compress_ids.add(title_id)
        elif new_role == "Feature Film":
            # A disc with a Feature Film should never tag other titles as TV Episodes
            for t in self.disc_titles:
                if t.title_id != title_id and self.title_roles.get(t.title_id) in ("Episode", "Multi-Episode"):
                    self.title_roles[t.title_id] = "Extra"
                    self.title_extra_types.setdefault(t.title_id, "Featurettes")
                    if self.auto_compress_extras_cb.isChecked():
                        self.title_compress_ids.add(t.title_id)
        self._update_pause_checkbox_from_selection()
        self._populate_titles_table()

    def _on_title_extra_type_changed(self, title_id: int, new_type: str) -> None:
        if self._updating_tables:
            return
        self.title_extra_types[title_id] = new_type
        self._populate_titles_table()

    def _normalized_extras_dir_key(self, extras_dir: Path) -> str:
        return str(extras_dir).strip().replace("/", "\\").rstrip("\\").lower()

    def _extras_queue_key(self, extras_dir: Path, extra_type: str) -> tuple[str, str]:
        folder = extra_type if extra_type in PLEX_EXTRA_TYPES else "Other"
        return (self._normalized_extras_dir_key(extras_dir), folder)

    def _has_real_mode_a_title(self) -> bool:
        return bool(self.series_edit.text().strip() or self.output_dir_edit.text().strip())

    def _primary_extra_type(self) -> str:
        for t in self.disc_titles:
            if t.title_id in self.title_checked_ids and self._get_title_role(t) == "Extra":
                return self.title_extra_types.get(t.title_id, "Featurettes")
        return "Featurettes"

    def _sync_start_extra_manual_for_target(self) -> None:
        if not self._start_extra_manual or not self._has_real_mode_a_title():
            return
        _, extras_dir = self._mode_a_output_dirs()
        cur_key = self._normalized_extras_dir_key(extras_dir)
        if self._start_extra_manual_dir and cur_key != self._start_extra_manual_dir:
            self._start_extra_manual = False
            self._start_extra_manual_dir = ""

    def _on_mode_a_start_extra_changed(self, _value: int) -> None:
        self._start_extra_manual = True
        if self._has_real_mode_a_title():
            _, extras_dir = self._mode_a_output_dirs()
            self._start_extra_manual_dir = self._normalized_extras_dir_key(extras_dir)
        else:
            self._start_extra_manual_dir = ""
        if self.disc_titles:
            self._populate_titles_table()
        self._update_mode_a_preview()

    def _detect_auto_extra_next(self, extras_dir: Path, etype: str, *, force_refresh: bool = False) -> int:
        ekey = self._extras_queue_key(extras_dir, etype)
        q_max = self.queued_extra_max.get(ekey, 0)
        if not self._has_real_mode_a_title():
            return max(0, q_max) + 1
        now = time.monotonic()
        cached = None if force_refresh else self._extra_disk_max_cache.get(ekey)
        if cached is not None and (now - cached[0]) < 10.0:
            disk_max = cached[1]
        else:
            ok, next_on_disk = run_with_timeout(
                lambda d=extras_dir, et=etype: detect_next_extra_number(d, et, queued_max=0),
                timeout_s=0.4,
                default=1,
            )
            disk_max = max(0, int(next_on_disk) - 1) if ok else 0
            if ok:
                self._extra_disk_max_cache[ekey] = (now, disk_max)
        return max(disk_max, q_max) + 1

    def _auto_suggest_start_extras(self, *, force_refresh: bool = False) -> None:
        self._sync_start_extra_manual_for_target()
        if self._start_extra_manual:
            return
        if self._has_real_mode_a_title():
            _, extras_dir = self._mode_a_output_dirs()
            next_num = self._detect_auto_extra_next(extras_dir, self._primary_extra_type(), force_refresh=force_refresh)
        else:
            next_num = 1
        self.start_extra_spin.blockSignals(True)
        self.start_extra_spin.setValue(max(1, next_num))
        self.start_extra_spin.blockSignals(False)
        if self.disc_titles:
            self._populate_titles_table()

    def _renumber_auto_extras(self, precomputed_next: Optional[dict[str, int]] = None) -> None:
        _, extras_dir = self._mode_a_output_dirs()
        primary_etype = self._primary_extra_type()
        cursors: dict[str, int] = {}
        initial_starts: dict[str, int] = {}
        for t in self.disc_titles:
            if self._get_title_role(t) != "Extra":
                continue
            cur_name = self.title_extra_names.get(t.title_id, "")
            if not is_auto_extra_name(cur_name):
                continue
            if t.title_id in self.title_checked_ids:
                etype = self.title_extra_types.get(t.title_id, "Featurettes")
                if etype not in cursors:
                    if precomputed_next is not None and etype in precomputed_next:
                        start_val = max(1, int(precomputed_next[etype]))
                    elif self._start_extra_manual:
                        start_val = max(1, self.start_extra_spin.value())
                    else:
                        start_val = self._detect_auto_extra_next(extras_dir, etype)
                    cursors[etype] = start_val
                    initial_starts[etype] = start_val
                self.title_extra_names[t.title_id] = f"Extra {cursors[etype]}"
                cursors[etype] += 1
            else:
                self.title_extra_names[t.title_id] = ""
        if not self._start_extra_manual:
            if primary_etype in initial_starts:
                display_start = initial_starts[primary_etype]
            elif self._has_real_mode_a_title():
                display_start = self._detect_auto_extra_next(extras_dir, primary_etype)
            else:
                display_start = 1
            self.start_extra_spin.blockSignals(True)
            self.start_extra_spin.setValue(max(1, display_start))
            self.start_extra_spin.blockSignals(False)

    def _populate_titles_table(self) -> None:
        self._renumber_auto_extras()
        self._updating_tables = True
        try:
            self.titles_table.setRowCount(len(self.disc_titles))
            season = self.season_spin.value()
            ep_cursor = self.start_ep_spin.value()
            is_movie_mode = self._is_movie_library(self.library_mode_combo.currentText())
            title_text = self.series_edit.text().strip() or "Untitled"

            for row, t in enumerate(self.disc_titles):
                checked = t.title_id in self.title_checked_ids
                compress_on = t.title_id in self.title_compress_ids
                role = self._get_title_role(t)
                extra_type = self.title_extra_types.get(t.title_id, "Featurettes")
                extra_name = self.title_extra_names.get(t.title_id, f"Extra Title {t.title_id}")
                is_extra = role == "Extra"

                keep_item = QTableWidgetItem()
                keep_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                keep_item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                keep_item.setData(Qt.ItemDataRole.UserRole, t.title_id)
                self.titles_table.setItem(row, 0, keep_item)

                comp_item = QTableWidgetItem()
                comp_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                comp_item.setCheckState(Qt.CheckState.Checked if compress_on else Qt.CheckState.Unchecked)
                comp_item.setData(Qt.ItemDataRole.UserRole, t.title_id)
                self.titles_table.setItem(row, 1, comp_item)

                tid_item = QTableWidgetItem(f"{t.title_id}")
                tid_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.titles_table.setItem(row, 2, tid_item)

                role_combo = QComboBox()
                role_choices = ["Feature Film", "Extra"] if is_movie_mode else ["Episode", "Multi-Episode", "Feature Film", "Extra"]
                role_combo.addItems(role_choices)
                if role not in role_choices:
                    role = "Extra"
                    self.title_roles[t.title_id] = role
                role_combo.setCurrentText(role)
                role_combo.currentTextChanged.connect(lambda val, tid=t.title_id: self._on_title_role_changed(tid, val))
                self.titles_table.setCellWidget(row, 3, role_combo)

                if is_extra:
                    type_combo = QComboBox()
                    type_combo.addItems(list(PLEX_EXTRA_TYPES))
                    type_combo.setCurrentText(extra_type)
                    type_combo.currentTextChanged.connect(lambda val, tid=t.title_id: self._on_title_extra_type_changed(tid, val))
                    self.titles_table.setCellWidget(row, 4, type_combo)

                    name_item = QTableWidgetItem(extra_name)
                    name_item.setData(Qt.ItemDataRole.UserRole, t.title_id)
                    name_item.setFlags(Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    self.titles_table.setItem(row, 5, name_item)
                else:
                    self.titles_table.removeCellWidget(row, 4)
                    blank_type = QTableWidgetItem("")
                    blank_type.setFlags(Qt.ItemFlag.ItemIsSelectable)
                    self.titles_table.setItem(row, 4, blank_type)
                    blank_name = QTableWidgetItem("")
                    blank_name.setFlags(Qt.ItemFlag.ItemIsSelectable)
                    self.titles_table.setItem(row, 5, blank_name)

                for col, text in (
                    (6, f"{t.chapter_count}"),
                    (7, t.duration_str),
                    (8, f"{t.size_gb:.2f}"),
                    (9, t.audio_summary()),
                    (10, t.subtitle_summary()),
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
                self.titles_table.setItem(row, 11, out_item)
        finally:
            self._updating_tables = False
        self._update_empty_hint()
        self._update_extra_columns_visibility()
        self._update_selected_totals()
        self._update_mode_a_preview()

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
        elif item.column() == 1:
            if item.checkState() == Qt.CheckState.Checked:
                self.title_compress_ids.add(int(tid))
            else:
                self.title_compress_ids.discard(int(tid))
            self._update_selected_totals()
        elif item.column() == 5:
            self.title_extra_names[int(tid)] = item.text().strip()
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

    def _confirm_missing_metadata_before_queue(
        self,
        lib_mode: str,
        series: str,
        checked_titles: list[DiscTitle],
    ) -> bool:
        if not self.config.remind_metadata_lookup:
            return True

        is_movie = self._is_movie_library(lib_mode)
        needs_tv_lookup = (
            not is_movie
            and any(self._get_title_role(t) in ("Episode", "Multi-Episode") for t in checked_titles)
            and not self.episode_titles
        )
        needs_movie_lookup = (
            is_movie
            and any(self._get_title_role(t) == "Feature Film" for t in checked_titles)
            and not extract_imdb_id(self.imdb_edit.text())
        )
        if not needs_tv_lookup and not needs_movie_lookup:
            return True

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        if needs_tv_lookup:
            box.setWindowTitle("Series / Episode Titles Not Looked Up")
            box.setText(f"You haven't clicked <b>Fetch Ep Titles</b> for <b>{series or 'this disc'}</b> yet.")
            box.setInformativeText(
                "Looking up the series first confirms the exact show title, updates Start Ep #, and appends episode names.\n\n"
                "Did you mean to skip lookup and queue the rip as-is?"
            )
            lookup_label = "Look Up Series Now"
        else:
            box.setWindowTitle("Movie IMDb Metadata Not Looked Up")
            box.setText(f"You haven't clicked <b>Lookup IMDb</b> for <b>{series or 'this movie'}</b> yet.")
            box.setInformativeText(
                "Looking up IMDb first verifies the movie title, year, and {imdb-...} folder tag.\n\n"
                "Did you mean to skip lookup and queue the rip as-is?"
            )
            lookup_label = "Look Up IMDb Now"

        dont_ask_cb = QCheckBox("Don't show this reminder again (can be re-enabled in Settings)")
        box.setCheckBox(dont_ask_cb)

        lookup_btn = box.addButton(lookup_label, QMessageBox.ButtonRole.AcceptRole)
        proceed_btn = box.addButton("Queue Rip Anyway", QMessageBox.ButtonRole.ActionRole)
        cancel_btn = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(lookup_btn)
        box.exec()

        clicked = box.clickedButton()
        if clicked == cancel_btn or clicked not in (lookup_btn, proceed_btn):
            return False

        if dont_ask_cb.isChecked():
            self.config.remind_metadata_lookup = False
            self.config_manager.save(self.config)

        if clicked == lookup_btn:
            if needs_tv_lookup:
                self._start_tv_lookup("mode_a")
            else:
                self._start_movie_lookup("mode_a")
            return False
        return True

    def _queue_mode_a_rip(self) -> None:
        if self._preflight_active:
            return
        if not self._ensure_makemkv_exists() or not self._ensure_mkvmerge_exists():
            return
        if self.pcm_to_flac_cb.isChecked() and not _safe_is_file(self.config.ffmpeg_path):
            QMessageBox.warning(
                self,
                f"{_FFMPEG_EXE_LABEL} Not Configured",
                f"PCM -> FLAC is enabled, but {_FFMPEG_EXE_LABEL} was not found.\nOpen Settings to configure {_FFMPEG_EXE_LABEL} or uncheck PCM -> FLAC.",
            )
            return

        disc_spec = str(self.drive_combo.currentData() or "disc:0")
        if self.queue_manager.is_drive_busy(disc_spec):
            QMessageBox.warning(self, "Drive Busy", f"{disc_spec} is already ripping. Choose another drive.")
            return

        checked_titles = [t for t in self.disc_titles if t.title_id in self.title_checked_ids]
        if not checked_titles:
            QMessageBox.warning(self, "No Titles Selected", "Check at least one disc title to rip.")
            return

        series = self.series_edit.text().strip()
        has_non_extras = any(self._get_title_role(t) != "Extra" for t in checked_titles)
        if has_non_extras and not series:
            QMessageBox.warning(self, "Title Required", "Please enter a Series/Movie Title before queueing.")
            self.series_edit.setFocus()
            return

        self._save_ui_prefs()
        if hasattr(self, "manual_audio_sub_cb") and self.manual_audio_sub_cb.isChecked():
            if not self._validate_manual_audio_sub_pickers():
                return
        profile = self._effective_mode_a_profile()
        lib = self._get_library(self.library_mode_combo.currentText())
        lib_mode = lib.name
        is_movie_lib = lib.kind == "Movie"
        season = self.season_spin.value()
        start_ep = self.start_ep_spin.value()
        main_out_dir, extras_out_dir = self._mode_a_output_dirs()

        ep_count = sum(1 for t in checked_titles if self._get_title_role(t) == "Episode")
        has_multi = any(self._get_title_role(t) == "Multi-Episode" for t in checked_titles)
        if not is_movie_lib and profile.title_strategy == "feature_preferred":
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Movie Profile with TV Library Selected")
            box.setText(
                f"Active profile <b>{profile.name}</b> is a Movie profile, but destination library "
                f"<b>{lib.name}</b> is a TV library."
            )
            box.setInformativeText("Switch to a Movie library so the feature film is not split or named like TV episodes.")
            cancel_btn = box.addButton("Cancel & Switch Library", QMessageBox.ButtonRole.RejectRole)
            proceed_btn = box.addButton("Queue Rip Anyway", QMessageBox.ButtonRole.AcceptRole)
            box.setDefaultButton(cancel_btn)
            box.exec()
            if box.clickedButton() != proceed_btn:
                return

        if any(t.title_id in self.title_compress_ids for t in checked_titles) and not _safe_is_file(self.config.handbrake_path):
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(f"{_HANDBRAKE_EXE_LABEL} Not Configured")
            box.setText(f"One or more selected titles are marked for compression, but {_HANDBRAKE_EXE_LABEL} is not configured in Settings.")
            box.setInformativeText(f"Configure {_HANDBRAKE_EXE_LABEL} now, or continue to keep lossless files without compressing.")
            open_btn = box.addButton("Open Settings...", QMessageBox.ButtonRole.ActionRole)
            proceed_btn = box.addButton("Queue Lossless Anyway", QMessageBox.ButtonRole.AcceptRole)
            cancel_btn = box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(open_btn)
            box.exec()
            clicked = box.clickedButton()
            if clicked == open_btn:
                self._open_settings()
                return
            if clicked != proceed_btn:
                return

        # Instant in-memory metadata & audio language sanity checks before touching NAS
        if not self._confirm_missing_metadata_before_queue(lib_mode, series, checked_titles):
            return

        non_extra_with_audio = [
            t for t in checked_titles
            if self._get_title_role(t) != "Extra"
            and any((s.stream_type or "").lower() == "audio" for s in t.streams.values())
        ]
        prim_lang = normalize_language_code(profile.audio_primary_lang) if (profile.audio_primary_lang or "").strip() else ""
        if non_extra_with_audio and profile.audio_mode != "all_non_commentary":
            disc_langs = sorted({
                normalize_language_code(s.lang_code)
                for t in non_extra_with_audio
                for s in t.streams.values()
                if (s.stream_type or "").lower() == "audio" and (s.lang_code or "").strip()
            })
            if profile.audio_mode == "custom_langs":
                wanted_langs = [
                    normalize_language_code(c) for c in profile.audio_keep_languages if c and c != "*"
                ]
                missing_audio = bool(disc_langs and wanted_langs and not any(c in disc_langs for c in wanted_langs))
                expected_label = ", ".join(c.upper() for c in wanted_langs)
            else:
                missing_audio = bool(disc_langs and prim_lang and prim_lang not in disc_langs)
                expected_label = prim_lang.upper()
            if missing_audio:
                langs_txt = ", ".join(c.upper() for c in disc_langs)
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Warning)
                box.setWindowTitle("Profile Audio Language Not Found on Disc")
                box.setText(
                    f"Active profile <b>{profile.name}</b> expects <b>{expected_label}</b> audio, "
                    f"but the selected title(s) on this disc only report: <b>{langs_txt}</b>."
                )
                box.setInformativeText(
                    "Did you forget to switch your Profile for this disc (e.g. from Anime to Movies or Live-Action TV)?"
                )
                cancel_btn = box.addButton("Cancel & Switch Profile", QMessageBox.ButtonRole.RejectRole)
                proceed_btn = box.addButton("Queue Rip Anyway", QMessageBox.ButtonRole.AcceptRole)
                box.setDefaultButton(cancel_btn)
                box.exec()
                if box.clickedButton() != proceed_btn:
                    return

        # Snapshot all inputs so NAS preflight runs off the Qt UI thread without freezing VNC/desktop
        override_dir = self.output_dir_edit.text().strip()
        dest_root = Path(override_dir) if override_dir else Path(lib.root_dir)
        direct_rip_on = self.direct_rip_cb.isEnabled() and self.direct_rip_cb.isChecked()
        needed_bytes = sum(max(0, t.size_bytes) for t in checked_titles)
        check_episodes = bool(not is_movie_lib and series and (ep_count > 0 or has_multi))

        roles_snap = {t.title_id: self._get_title_role(t) for t in checked_titles}
        extra_types_snap = {t.title_id: self.title_extra_types.get(t.title_id, "Featurettes") for t in checked_titles}
        extra_names_snap = {t.title_id: self.title_extra_names.get(t.title_id, "") for t in checked_titles}
        compress_ids_snap = {t.title_id for t in checked_titles if t.title_id in self.title_compress_ids}

        auto_extra_types: list[str] = []
        queued_extra_max_by_type: dict[str, int] = {}
        for t in checked_titles:
            if roles_snap[t.title_id] == "Extra" and is_auto_extra_name(extra_names_snap[t.title_id]):
                etype = extra_types_snap[t.title_id]
                if etype not in queued_extra_max_by_type:
                    auto_extra_types.append(etype)
                    queued_extra_max_by_type[etype] = self.queued_extra_max.get(
                        self._extras_queue_key(extras_out_dir, etype),
                        0,
                    )

        device_path = ""
        for drv in self.discovered_drives:
            if drv.spec == disc_spec:
                device_path = drv.device_path
                break

        ctx = {
            "disc_spec": disc_spec,
            "device_path": device_path,
            "checked_titles": list(checked_titles),
            "series": series,
            "profile": profile,
            "lib": lib,
            "lib_mode": lib_mode,
            "is_movie_lib": is_movie_lib,
            "season": season,
            "start_ep": start_ep,
            "start_extra": self.start_extra_spin.value(),
            "start_extra_manual": self._start_extra_manual,
            "main_out_dir": main_out_dir,
            "extras_out_dir": extras_out_dir,
            "override_dir": override_dir,
            "dest_root": dest_root,
            "direct_rip_on": direct_rip_on,
            "needed_bytes": needed_bytes,
            "ep_count": ep_count,
            "has_multi": has_multi,
            "check_episodes": check_episodes,
            "roles": roles_snap,
            "extra_types": extra_types_snap,
            "extra_names": extra_names_snap,
            "compress_ids": compress_ids_snap,
            "auto_extra_types": auto_extra_types,
            "queued_extra_max_by_type": queued_extra_max_by_type,
            "auto_eject": self.auto_eject_cb.isChecked(),
            "movie_year": self.movie_year_edit.text().strip(),
            "imdb_id": extract_imdb_id(self.imdb_edit.text()),
            "episode_titles": dict(self.episode_titles),
            "keep_signs": self.keep_signs_cb.isChecked(),
            "force_manual_review": self.manual_review_cb.isChecked(),
            "pause_chapters": False if (is_movie_lib or profile.title_strategy == "feature_preferred") else self.pause_chapters_cb.isChecked(),
            "convert_pcm_to_flac": self.pcm_to_flac_cb.isChecked(),
            "staging_dir": Path(self.config.staging_dir),
            "media_server": self.config.media_server_format,
        }

        preflight_timeout_s = 4.0
        done_event = threading.Event()
        result_box: dict[str, PreRipPreflightResult] = {}

        def _worker() -> None:
            try:
                result_box["res"] = run_prerip_preflight(
                    dest_root=dest_root,
                    override_dir=override_dir,
                    staging_dir=ctx["staging_dir"],
                    main_out_dir=main_out_dir,
                    extras_out_dir=extras_out_dir,
                    direct_rip_on=direct_rip_on,
                    needed_bytes=needed_bytes,
                    check_episodes=check_episodes,
                    season=season,
                    extra_types=auto_extra_types,
                    queued_extra_max_by_type=queued_extra_max_by_type,
                    episode_detector=detect_next_episode_number,
                    extra_detector=None,
                    extra_existing_detector=detect_existing_extra_numbers,
                )
            finally:
                done_event.set()

        t = threading.Thread(target=_worker, name="ripdeck-prerip-preflight", daemon=True)
        t.start()

        # Fast-path for local disks / snappy shares: finishes in <15ms with zero button flicker
        if done_event.wait(0.015) and "res" in result_box:
            self._finish_queue_mode_a_rip(ctx, result_box["res"])
            return

        # Slow / busy NAS path: yield to Qt event loop so VNC/window repaints stay responsive
        self._preflight_active = True
        self.start_btn.setEnabled(False)
        self.start_btn.setText("Checking NAS...")
        self.process_status_label.setText(f"Checking destination folder ({dest_root})...")

        deadline = time.monotonic() + preflight_timeout_s
        timer = QTimer(self)
        timer.setInterval(40)
        self._preflight_timer = timer

        def _poll_preflight() -> None:
            finished = done_event.is_set()
            timed_out = not finished and time.monotonic() >= deadline
            if not finished and not timed_out:
                return
            timer.stop()
            timer.deleteLater()
            if self._preflight_timer is timer:
                self._preflight_timer = None
            self._preflight_active = False
            self.start_btn.setText("Queue Rip")
            self.start_btn.setEnabled(not self._meta_fetch_active)

            if finished and "res" in result_box:
                preflight = result_box["res"]
            else:
                preflight = PreRipPreflightResult(
                    dest_probe_path=str(dest_root),
                    dest_timed_out=True,
                    extra_next_numbers={
                        et: max(0, int(queued_extra_max_by_type.get(et, 0) or 0)) + 1
                        for et in auto_extra_types
                    },
                    elapsed_s=preflight_timeout_s,
                )
            self._finish_queue_mode_a_rip(ctx, preflight)

        timer.timeout.connect(_poll_preflight)
        timer.start()

    def _finish_queue_mode_a_rip(self, ctx: dict, preflight: PreRipPreflightResult) -> None:
        disc_spec: str = ctx["disc_spec"]
        if self.queue_manager.is_drive_busy(disc_spec):
            QMessageBox.warning(self, "Drive Busy", f"{disc_spec} is already ripping. Choose another drive.")
            return

        checked_titles: list[DiscTitle] = ctx["checked_titles"]
        series: str = ctx["series"]
        profile: PublisherProfile = ctx["profile"]
        lib: LibraryDestination = ctx["lib"]
        lib_mode: str = ctx["lib_mode"]
        is_movie_lib: bool = ctx["is_movie_lib"]
        season: int = ctx["season"]
        start_ep: int = ctx["start_ep"]
        main_out_dir: Path = ctx["main_out_dir"]
        extras_out_dir: Path = ctx["extras_out_dir"]
        dest_root: Path = ctx["dest_root"]
        has_multi: bool = ctx["has_multi"]
        roles_snap: dict[int, str] = ctx["roles"]
        extra_types_snap: dict[int, str] = ctx["extra_types"]
        extra_names_snap: dict[int, str] = dict(ctx["extra_names"])
        compress_ids_snap: set[int] = ctx["compress_ids"]

        # Destination & mount sanity check result (computed off-thread)
        dest_issues: list[str] = []
        if preflight.dest_timed_out:
            dest_issues.append(
                f"• Library Output ({preflight.dest_probe_path or dest_root}): did not respond within "
                f"{preflight.elapsed_s:.0f} seconds — NAS share may be busy copying, spinning up, or disconnected."
            )
            self.append_log(
                f"[preflight] Destination check timed out after {preflight.elapsed_s:.1f}s for {preflight.dest_probe_path or dest_root}."
            )
        elif preflight.dest_status is not None:
            st = preflight.dest_status
            if not st.exists:
                reason = st.error or "directory does not exist."
                dest_issues.append(f"• Library Output ({st.path or dest_root}): {reason}")
                self.append_log(f"[preflight] Destination check failed for {st.path or dest_root}: {reason}")
            elif not st.writable:
                reason = st.error or "permission denied"
                dest_issues.append(f"• Library Output ({st.path}): not writable ({reason}).")
                self.append_log(f"[preflight] Destination not writable for {st.path}: {reason}")
            elif st.suspicious_empty_mount:
                dest_issues.append(
                    f"• Library Output ({st.path}): 0 subfolders visible and not a mountpoint — if this is a NAS/NFS share, it may be unmounted."
                )
                self.append_log(
                    f"[preflight] Destination looks like an unmounted share (0 subfolders, not a mountpoint): {st.path}"
                )

        if dest_issues:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Destination / Mount Check")
            box.setText("There may be an issue with your destination folder:\n\n" + "\n".join(dest_issues))
            if preflight.dest_timed_out:
                box.setInformativeText(
                    "If your NAS is just busy with another copy, you can safely click 'Rip Anyway' — "
                    "MakeMKV will rip to local staging first."
                )
            elif preflight.dest_status is not None and preflight.dest_status.stale_mount:
                box.setInformativeText(
                    "The host/NAS mount handle went stale. Remount the share on your host, then recreate the container "
                    "(docker compose up -d --force-recreate ripdeck)."
                )
            else:
                box.setInformativeText("Fix the folder/mount in Settings (or on your host), or continue anyway?")
            cancel_btn = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            proceed_btn = box.addButton("Rip Anyway", QMessageBox.ButtonRole.AcceptRole)
            box.setDefaultButton(cancel_btn)
            box.exec()
            if box.clickedButton() != proceed_btn:
                return

        if preflight.low_space_warnings:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Low Disk Space Warning")
            box.setText("Available free space looks tight for the selected titles:\n\n" + "\n".join(preflight.low_space_warnings))
            box.setInformativeText("Free up space or deselect some titles before ripping?")
            cancel_btn = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            proceed_btn = box.addButton("Rip Anyway", QMessageBox.ButtonRole.AcceptRole)
            box.setDefaultButton(cancel_btn)
            box.exec()
            if box.clickedButton() != proceed_btn:
                return

        est_span = sum(
            1
            if roles_snap[t.title_id] == "Episode"
            else (max(1, round(t.duration_seconds / (24 * 60))) if roles_snap[t.title_id] == "Multi-Episode" else 0)
            for t in checked_titles
        )
        if ctx["check_episodes"]:
            inflight = self._inflight_ranges_for(series, season, exclude_disc_spec=disc_spec)
            overlap = detect_episode_overlap(start_ep, max(1, est_span), preflight.existing_episodes, inflight)
            if overlap.has_overlap:
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Warning)
                box.setWindowTitle("Episode Number Overlap Detected")
                box.setText(
                    f"<b>{series} — Season {season:02d}</b> starting at <b>E{start_ep:02d}</b> may overwrite episodes:\n"
                    f"{overlap.reason}."
                )
                box.setInformativeText(f"Recommended next available episode: E{overlap.suggested_next_ep:02d}")
                use_next_btn = box.addButton(
                    f"Use Next Available (E{overlap.suggested_next_ep:02d})",
                    QMessageBox.ButtonRole.AcceptRole,
                )
                overwrite_btn = box.addButton("Queue Anyway (Overwrite)", QMessageBox.ButtonRole.DestructiveRole)
                cancel_btn = box.addButton(QMessageBox.StandardButton.Cancel)
                box.setDefaultButton(use_next_btn)
                box.exec()
                clicked = box.clickedButton()
                if clicked == cancel_btn or clicked not in (use_next_btn, overwrite_btn):
                    return
                if clicked == use_next_btn:
                    start_ep = overlap.suggested_next_ep
                    if self._active_drive_spec == disc_spec:
                        self.start_ep_spin.blockSignals(True)
                        self.start_ep_spin.setValue(start_ep)
                        self.start_ep_spin.blockSignals(False)
                        self._populate_titles_table()
                        self._save_ui_prefs()

        # Refresh local extra-disk-max cache from off-thread preflight scan
        now_ts = time.monotonic()
        for etype, existing_nums in preflight.extra_existing_numbers.items():
            ekey = self._extras_queue_key(extras_out_dir, etype)
            self._extra_disk_max_cache[ekey] = (now_ts, max(existing_nums, default=0))

        # Assign sequential auto-extra numbers using off-thread preflight results (0 NAS I/O on UI thread)
        auto_extra_types: list[str] = list(ctx["auto_extra_types"])
        if not ctx["start_extra_manual"]:
            effective_extra_starts: dict[str, int] = dict(preflight.extra_next_numbers)
        else:
            manual_start = max(1, int(ctx["start_extra"]))
            auto_counts: dict[str, int] = {}
            for t in checked_titles:
                if roles_snap[t.title_id] == "Extra" and is_auto_extra_name(extra_names_snap.get(t.title_id, "")):
                    etype = extra_types_snap[t.title_id]
                    auto_counts[etype] = auto_counts.get(etype, 0) + 1

            conflict_lines: list[str] = []
            for etype in auto_extra_types:
                count = auto_counts.get(etype, 0)
                if count <= 0:
                    continue
                target_nums = set(range(manual_start, manual_start + count))
                existing_disk = set(preflight.extra_existing_numbers.get(etype, []))
                disk_hits = sorted(target_nums & existing_disk)
                q_max = int(ctx["queued_extra_max_by_type"].get(etype, 0) or 0)
                queue_hit = q_max > 0 and manual_start <= q_max
                if disk_hits or queue_hit:
                    parts: list[str] = []
                    if disk_hits:
                        span = (
                            f"Extra {disk_hits[0]}"
                            if len(disk_hits) == 1
                            else f"Extra {disk_hits[0]}-Extra {disk_hits[-1]}"
                        )
                        parts.append(f"{span} already exist on disk")
                    if queue_hit:
                        parts.append(f"queued drive up to Extra {q_max}")
                    conflict_lines.append(f"• {etype}: {'; '.join(parts)}")

            if conflict_lines:
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Warning)
                box.setWindowTitle("Extra Number Overlap Detected")
                box.setText(
                    f"Manual <b>Start Extra # {manual_start}</b> collides with existing extras:\n\n"
                    + "\n".join(conflict_lines)
                )
                box.setInformativeText(
                    "Use the next available extra number(s), or queue anyway (existing files are never overwritten — duplicates get ' (2)', ' (3)', etc.)."
                )
                if len(auto_extra_types) == 1:
                    only_et = auto_extra_types[0]
                    only_next = max(1, int(preflight.extra_next_numbers.get(only_et, manual_start)))
                    use_next_label = f"Use Next Available (Extra {only_next})"
                else:
                    use_next_label = "Use Next Available"
                use_next_btn = box.addButton(use_next_label, QMessageBox.ButtonRole.AcceptRole)
                queue_anyway_btn = box.addButton("Queue Anyway (Keep Unique)", QMessageBox.ButtonRole.DestructiveRole)
                cancel_btn = box.addButton(QMessageBox.StandardButton.Cancel)
                box.setDefaultButton(use_next_btn)
                box.exec()
                clicked = box.clickedButton()
                if clicked == cancel_btn or clicked not in (use_next_btn, queue_anyway_btn):
                    return
                if clicked == use_next_btn:
                    effective_extra_starts = dict(preflight.extra_next_numbers)
                    if self._active_drive_spec == disc_spec:
                        self._start_extra_manual = False
                        self._start_extra_manual_dir = ""
                        primary_et = auto_extra_types[0] if auto_extra_types else "Featurettes"
                        self.start_extra_spin.blockSignals(True)
                        self.start_extra_spin.setValue(max(1, int(effective_extra_starts.get(primary_et, 1))))
                        self.start_extra_spin.blockSignals(False)
                else:
                    effective_extra_starts = {et: manual_start for et in auto_extra_types}
            else:
                effective_extra_starts = {et: manual_start for et in auto_extra_types}

        extra_cursors: dict[str, int] = dict(effective_extra_starts)
        for t in checked_titles:
            if roles_snap[t.title_id] != "Extra":
                continue
            cur_name = extra_names_snap.get(t.title_id, "")
            if not is_auto_extra_name(cur_name):
                continue
            etype = extra_types_snap[t.title_id]
            next_num = extra_cursors.get(
                etype,
                self.queued_extra_max.get(self._extras_queue_key(extras_out_dir, etype), 0) + 1,
            )
            extra_names_snap[t.title_id] = f"Extra {next_num}"
            extra_cursors[etype] = next_num + 1

        if self._active_drive_spec == disc_spec:
            self._renumber_auto_extras(precomputed_next=effective_extra_starts)
            self._save_current_drive_state(disc_spec)

        jobs: list[ModeAJob] = []
        ep_cursor = start_ep
        for t in checked_titles:
            role = roles_snap[t.title_id]
            etype = extra_types_snap[t.title_id]
            ename = extra_names_snap.get(t.title_id, "").strip() or f"Extra Title {t.title_id}"
            jobs.append(
                ModeAJob(
                    title=t,
                    assigned_start_episode=ep_cursor,
                    role=role,
                    extra_type=etype,
                    extra_name=ename,
                    compress=(t.title_id in compress_ids_snap),
                )
            )
            if role == "Episode":
                ep_cursor += 1
            elif role == "Multi-Episode":
                ep_cursor += max(1, round(t.duration_seconds / (24 * 60)))
            elif role == "Extra" and is_auto_extra_name(ename):
                parts = ename.split()
                if parts and parts[-1].isdigit():
                    ekey = self._extras_queue_key(extras_out_dir, etype)
                    self.queued_extra_max[ekey] = max(self.queued_extra_max.get(ekey, 0), int(parts[-1]))

        if not is_movie_lib and series and (ep_cursor > start_ep or has_multi):
            key = self._series_season_key(series, season)
            end_ep = max(start_ep, ep_cursor - 1)
            existing_ranges = [r for r in self.queued_episode_ranges.get(key, []) if r.disc_spec != disc_spec]
            existing_ranges.append(
                QueuedEpisodeRange(
                    disc_spec=disc_spec,
                    start_ep=start_ep,
                    end_ep=end_ep,
                    is_multi_ep=has_multi,
                )
            )
            self.queued_episode_ranges[key] = existing_ranges
            self.queued_max_episodes[key] = max(self.queued_max_episodes.get(key, 0), end_ep)
            self._inflight_series_meta[key] = (series, dict(ctx["episode_titles"]))

        self._drive_series_map[disc_spec] = series or "Untitled"

        batch = DiscRipBatch(
            batch_id=f"batch_{int(time.time())}_{disc_spec.replace(':', '_')}",
            disc_spec=disc_spec,
            device_path=ctx["device_path"],
            makemkv_exe=self.config.makemkv_path,
            mkvmerge_exe=self.config.mkvmerge_path,
            ffmpeg_exe=self.config.ffmpeg_path,
            makemkv_profile_path=self.config.makemkv_profile_path,
            makemkv_directio=False,
            staging_dir=ctx["staging_dir"],
            auto_eject=ctx["auto_eject"],
            library_mode=lib_mode,
            library_kind=lib.kind,
            direct_rip=ctx["direct_rip_on"],
            media_server=ctx["media_server"],
            series_title=series or "Untitled",
            season=season,
            movie_year=ctx["movie_year"],
            imdb_id=ctx["imdb_id"],
            episode_titles=dict(ctx["episode_titles"]),
            main_output_dir=main_out_dir,
            extras_output_dir=extras_out_dir,
            profile=profile,
            keep_signs_and_songs=ctx["keep_signs"],
            force_manual_review=ctx["force_manual_review"],
            pause_chapters_on_multi=ctx["pause_chapters"],
            convert_pcm_to_flac=ctx["convert_pcm_to_flac"],
            jobs=jobs,
            handbrake_exe=self.config.handbrake_path,
        )
        if self._active_drive_spec == disc_spec:
            self._save_current_drive_state(disc_spec)
        self.queue_manager.enqueue_disc_batch(batch)
        self.append_log(f"[queue] Started rip on {disc_spec} ({len(jobs)} title(s)) -> {main_out_dir}")
        if self._active_drive_spec == disc_spec:
            self.disc_badge_label.setText(
                f"Queued {len(jobs)} title(s) from {disc_spec} — switch to an idle drive to scan another disc."
            )
            self.disc_badge_label.setVisible(True)
        else:
            self.process_status_label.setText(
                f"Queued {len(jobs)} title(s) on {disc_spec} — now viewing {self._active_drive_spec}."
            )
        self._refresh_rip_footer()

    # ------------------------------------------------------------------ Tab 2: Review Queue

    def _on_review_requested(
        self,
        inspection: MkvInspection,
        tracks: list[TrackInfo],
        suggested_splits: list[int],
        reasons: list[str],
        title_label: str,
        target_episode: int,
        item: Optional[PostProcessItem] = None,
    ) -> None:
        self._review_active = True
        self._review_inspection = inspection
        self._review_item = item
        self._review_target_episode = target_episode
        self._review_season = item.season if item is not None else self.season_spin.value()
        self._review_title = (
            (item.series_title.strip() if item and item.series_title else "")
            or self.series_edit.text().strip()
            or Path(inspection.file_path).stem
        )

        split_set = set(suggested_splits)
        for idx, ch in enumerate(inspection.chapters):
            ch.split_before = (idx > 0) and (ch.chapter_number in split_set)

        self.review_track_widget.set_tracks(tracks)
        self.review_chapter_widget.set_chapters(
            inspection.chapters,
            series_title=self._review_title,
            season=self._review_season,
            start_episode=target_episode,
        )

        _, waiting, _ = self.queue_manager.snapshot_queue()
        is_extra = item is not None and item.role == "Extra"
        is_movie = item is not None and item.is_movie_library and not is_extra
        has_audit = any(r.startswith("Audit:") for r in reasons)
        is_multi = (
            bool(suggested_splits)
            or has_audit
            or (item is not None and item.role == "Multi-Episode")
            or (item is None and (inspection.duration_ns / 1_000_000_000) >= MEGA_TITLE_MIN_SECONDS)
        )

        self.review_naming_row.setVisible(not is_extra)
        self.review_series_edit.blockSignals(True)
        self.review_season_spin.blockSignals(True)
        self.review_start_ep_spin.blockSignals(True)
        self.review_series_edit.setText(self._review_title)
        self.review_season_spin.setValue(max(1, self._review_season))
        self.review_start_ep_spin.setValue(max(0, target_episode))
        self.review_season_lbl.setVisible(not is_movie)
        self.review_season_spin.setVisible(not is_movie)
        self.review_start_ep_lbl.setVisible(not is_movie)
        self.review_start_ep_spin.setVisible(not is_movie)
        self.review_update_batch_cb.setVisible((not is_movie) and (item is not None and item.mode == "disc"))
        self.review_update_batch_cb.setChecked(True)
        self.review_series_edit.blockSignals(False)
        self.review_season_spin.blockSignals(False)
        self.review_start_ep_spin.blockSignals(False)

        formatted_reasons: list[str] = []
        for r in reasons:
            if r.startswith("Audit:"):
                formatted_reasons.append(f"<span style='color:#fbbf24;'><b>{r}</b></span>")
            else:
                formatted_reasons.append(r)
        reason_text = " • ".join(formatted_reasons)

        if item is not None:
            if is_extra:
                target_hdr = f"{self._review_title} — Extra: {item.extra_type} / {item.extra_name}"
                dest_disp = str(item.extras_output_dir)
            elif is_movie:
                yr = f" ({item.movie_year})" if item.movie_year else ""
                target_hdr = f"{self._review_title}{yr}  [Movie]"
                dest_disp = str(item.main_output_dir)
            elif is_multi:
                target_hdr = f"{self._review_title} — Season {item.season:02d} (starting S{item.season:02d}E{target_episode:02d})"
                dest_disp = str(item.main_output_dir)
            else:
                target_hdr = f"{self._review_title} — S{item.season:02d}E{target_episode:02d}"
                dest_disp = str(item.main_output_dir)
            src_tag = f"{item.disc_spec} ({item.device_path})" if item.disc_spec else item.title_label
            ch_count = len(inspection.chapters)
            waiting_note = f"  •  Waiting: {len(waiting)} in FIFO" if waiting else ""
            self.review_banner_label.setText(
                f"<b>{target_hdr}</b><br>"
                f"Source: {src_tag}  •  {title_label}  •  {ch_count} chapters{waiting_note}<br>"
                f"Profile: {item.profile.name}  •  Dest: {dest_disp}<br>"
                f"Paused because: {reason_text}"
            )
            can_apply_rest = (item.mode == "disc") and (not is_extra) and (not is_movie)
            self.apply_review_to_disc_cb.setVisible(can_apply_rest)
            if can_apply_rest:
                drv_label = item.disc_spec or "this disc"
                self.apply_review_to_disc_cb.setText(
                    f"Apply these track choices to remaining episodes from {drv_label} ({self._review_title})"
                )
        else:
            ep_tag = (
                f"(starting S{self._review_season:02d}E{target_episode:02d})"
                if is_multi
                else f"(S{self._review_season:02d}E{target_episode:02d})"
            )
            self.review_banner_label.setText(
                f"Review Required for {title_label} {ep_tag}: {reason_text}"
            )
            self.apply_review_to_disc_cb.setVisible(True)
            self.apply_review_to_disc_cb.setText("Apply track choices to remaining matching titles on this disc")

        if is_multi:
            self.review_tip_label.setText(
                "Tip: Pick tracks to keep & set Default/Forced on the left, adjust chapter split points on the right, then click Approve & Continue."
            )
            self.review_chapters_toggle_btn.blockSignals(True)
            self.review_chapters_toggle_btn.setChecked(True)
            self.review_chapters_toggle_btn.setVisible(False)
            self.review_chapters_toggle_btn.blockSignals(False)
            self.review_chapter_widget.setVisible(True)
        else:
            self.review_tip_label.setText(
                "Tip: Pick tracks to keep & set Default/Forced below, then click Approve & Continue. No chapter splits scheduled — single file output."
            )
            self.review_chapters_toggle_btn.blockSignals(True)
            self.review_chapters_toggle_btn.setChecked(False)
            self.review_chapters_toggle_btn.setText("Chapters / Trim End (Optional) ▸")
            self.review_chapters_toggle_btn.setVisible(True)
            self.review_chapters_toggle_btn.blockSignals(False)
            self.review_chapter_widget.setVisible(False)

        self.apply_review_to_disc_cb.setChecked(False)
        self.review_idle_frame.setVisible(False)
        self.review_idle_label.setVisible(False)
        self.review_banner.setVisible(True)
        self.mode_tabs.setTabText(1, "2. Review Queue (1)")
        self.mode_tabs.setCurrentIndex(1)
        self._refresh_rip_footer()
        self._play_notification_sound("review")
        self.raise_()
        self.activateWindow()

    def _on_review_naming_changed(self) -> None:
        if not self._review_active:
            return
        self._review_title = self.review_series_edit.text().strip() or self._review_title or "Untitled"
        self._review_season = self.review_season_spin.value()
        self._review_target_episode = self.review_start_ep_spin.value()
        self.review_chapter_widget.update_naming(
            self._review_title,
            self._review_season,
            self._review_target_episode,
        )

    def _on_review_chapters_toggled(self, checked: bool) -> None:
        self.review_chapter_widget.setVisible(checked)
        self.review_chapters_toggle_btn.setText(
            "Hide Chapters / Trim End ▾" if checked else "Chapters / Trim End (Optional) ▸"
        )

    def _reapply_review_triage(self) -> None:
        if self._review_inspection is None:
            return
        if self._review_item is not None:
            profile = self._review_item.profile
            keep_signs = self._review_item.keep_signs_and_songs
            is_extra = self._review_item.role == "Extra"
        else:
            profile = self.profile_manager.get(self.profile_combo.currentText())
            keep_signs = self.keep_signs_cb.isChecked()
            is_extra = False
        triage = triage_tracks(
            self._review_inspection.tracks,
            profile=profile,
            keep_signs_and_songs=keep_signs,
            is_extra=is_extra,
        )
        self.review_track_widget.set_tracks(triage.tracks)

    def _clear_review_banner(self) -> None:
        self.review_banner.setVisible(False)
        self.review_banner_label.clear()
        self.review_chapters_toggle_btn.blockSignals(True)
        self.review_chapters_toggle_btn.setChecked(False)
        self.review_chapters_toggle_btn.setVisible(False)
        self.review_chapters_toggle_btn.blockSignals(False)
        self.review_chapter_widget.setVisible(True)
        self.review_idle_frame.setVisible(True)
        self.review_idle_label.setVisible(True)
        self.review_track_widget.clear()
        self.review_chapter_widget.clear()
        self._review_inspection = None
        self._review_active = False
        self._review_item = None
        self.mode_tabs.setTabText(1, "2. Review Queue")
        self._refresh_rip_footer()

    def _on_approve_review(self) -> None:
        if not self._review_active:
            return
        tracks = self.review_track_widget.tracks()
        if not any(t.keep for t in tracks):
            QMessageBox.warning(self, "No Tracks Kept", "Please keep at least one track before continuing.")
            return
        splits = self.review_chapter_widget.split_chapters()
        trim_end = self.review_chapter_widget.trim_end_chapter()
        apply_rest = self.apply_review_to_disc_cb.isChecked()
        edited_title = self.review_series_edit.text().strip() if self.review_naming_row.isVisible() else None
        edited_season = self.review_season_spin.value() if self.review_season_spin.isVisible() else None
        edited_ep = self.review_start_ep_spin.value() if self.review_start_ep_spin.isVisible() else None
        update_batch = self.review_update_batch_cb.isChecked() if self.review_update_batch_cb.isVisible() else False
        self._clear_review_banner()
        self.queue_manager.submit_review(
            tracks,
            splits,
            apply_to_rest_of_disc=apply_rest,
            trim_end_chapter=trim_end,
            series_title=edited_title,
            season=edited_season,
            start_episode=edited_ep,
            update_batch_numbering=update_batch,
        )

    def _on_skip_review(self) -> None:
        if not self._review_active:
            return
        self._clear_review_banner()
        self.queue_manager.skip_current_review()

    # ------------------------------------------------------------------ Tab 3: Mode B (Isolated Existing MKV)

    def load_existing_mkv(self, mkv_path: str) -> None:
        if not self._ensure_mkvmerge_exists():
            return
        self.mode_tabs.setCurrentIndex(self.TAB_EXISTING)
        if self._is_mode_b_join_mode():
            self.mode_b_single_radio.setChecked(True)
        self.drop_zone.set_selected_file(mkv_path)
        self.mode_b_summary_label.setText(f"Inspecting {Path(mkv_path).name}...")
        self.process_status_label.setText(f"[Mode B] Inspecting {Path(mkv_path).name}...")
        self._inspect_worker = MkvInspectWorker(self.config.mkvmerge_path, mkv_path, self)
        self._inspect_worker.inspected.connect(self._on_mode_b_inspected)
        self._inspect_worker.error_occurred.connect(self._on_mode_b_inspect_error)
        self._inspect_worker.start()

    def _on_drop_zone_multi_files(self, paths: list[str]) -> None:
        self.mode_tabs.setCurrentIndex(self.TAB_EXISTING)
        self.mode_b_join_radio.setChecked(True)
        self._add_join_parts(paths)

    def _sync_mode_b_input_stack_height(self) -> None:
        if self._is_mode_b_join_mode():
            self.mode_b_input_stack.setMaximumHeight(190)
        else:
            self.mode_b_input_stack.setMaximumHeight(60)

    def _sync_mode_b_override_chip(self) -> None:
        raw = self.mode_b_override_edit.text().strip()
        if raw:
            short = Path(raw).name or raw
            self.mode_b_override_chip_label.setText(f"Folder: {short}")
            self.mode_b_override_chip_label.setToolTip(raw)
            self.mode_b_override_chip_label.setVisible(True)
            self.mode_b_clear_override_btn.setVisible(True)
        else:
            self.mode_b_override_chip_label.setVisible(False)
            self.mode_b_clear_override_btn.setVisible(False)

    def _on_mode_b_mode_toggled(self, _checked: bool = False) -> None:
        is_join = self._is_mode_b_join_mode()
        if is_join:
            if self.mode_b_inspection is not None:
                self._mode_b_single_tracks = self.mode_b_track_widget.tracks()
        else:
            if self.mode_b_join_inspections:
                self.mode_b_join_pairs = self.mode_b_join_align_widget.current_pairs()

        self.mode_b_input_stack.setCurrentIndex(1 if is_join else 0)
        self.mode_b_right_stack.setCurrentIndex(1 if is_join else 0)
        self._sync_mode_b_input_stack_height()
        if is_join:
            if not self._is_movie_library(self.mode_b_library_combo.currentText()):
                for lib_name in self.config.library_names():
                    if self._is_movie_library(lib_name) and self.mode_b_library_combo.findText(lib_name) >= 0:
                        self.mode_b_library_combo.blockSignals(True)
                        try:
                            self.mode_b_library_combo.setCurrentText(lib_name)
                        finally:
                            self.mode_b_library_combo.blockSignals(False)
                        if not self.mode_b_join_pairs:
                            lib = self._get_library(lib_name)
                            target_prof = ""
                            if lib.default_profile and self.mode_b_profile_combo.findText(lib.default_profile) >= 0:
                                target_prof = lib.default_profile
                            elif self.mode_b_profile_combo.findText("Feature Film / Movie") >= 0:
                                target_prof = "Feature Film / Movie"
                            if target_prof:
                                self.mode_b_profile_combo.blockSignals(True)
                                try:
                                    self.mode_b_profile_combo.setCurrentText(target_prof)
                                finally:
                                    self.mode_b_profile_combo.blockSignals(False)
                        break
            if self.mode_b_extra_cb.isChecked():
                self.mode_b_extra_cb.setChecked(False)
            self.mode_b_extra_cb.setEnabled(False)
            self.mode_b_extra_type_combo.setEnabled(False)
            self.mode_b_extra_name_edit.setEnabled(False)
            self.mode_b_extra_type_pair.setVisible(False)
            self.mode_b_extra_name_pair.setVisible(False)
            self.mode_b_queue_btn.setText("Queue Joined Movie")
            self._apply_mode_b_visibility()
            if self.mode_b_join_inspections:
                if self.mode_b_join_pairs:
                    self.mode_b_track_widget.blockSignals(True)
                    try:
                        self.mode_b_track_widget.set_tracks([p.part1_track for p in self.mode_b_join_pairs])
                    finally:
                        self.mode_b_track_widget.blockSignals(False)
                    self.mode_b_join_align_widget.set_data(
                        self.mode_b_join_inspections,
                        self.mode_b_join_pairs,
                        clean_chapters=self.mode_b_join_parts_widget.clean_chapters_cb.isChecked(),
                    )
                    total_dur = sum(i.duration_ns for i in self.mode_b_join_inspections)
                    self.mode_b_summary_label.setText(
                        f"Join Mode: {len(self.mode_b_join_inspections)} part(s) loaded — Combined runtime {format_ns(total_dur)}."
                    )
                else:
                    self.load_join_inspections(self.mode_b_join_inspections)
            else:
                self.mode_b_track_widget.clear()
                self.mode_b_join_align_widget.clear()
                self.mode_b_summary_label.setText(
                    "Join mode ready. Add 2 or more MKV parts in playback order (Disc 1, Disc 2, ...)."
                )
        else:
            self.mode_b_extra_cb.setEnabled(True)
            ex_on = self.mode_b_extra_cb.isChecked()
            self.mode_b_extra_type_combo.setEnabled(ex_on)
            self.mode_b_extra_name_edit.setEnabled(ex_on)
            self.mode_b_extra_type_pair.setVisible(ex_on)
            self.mode_b_extra_name_pair.setVisible(ex_on)
            self.mode_b_queue_btn.setText("Queue MKV")
            self._apply_mode_b_visibility()
            if self.mode_b_inspection is not None:
                if self._mode_b_single_tracks:
                    self.mode_b_track_widget.blockSignals(True)
                    try:
                        self.mode_b_track_widget.set_tracks(self._mode_b_single_tracks)
                    finally:
                        self.mode_b_track_widget.blockSignals(False)
                else:
                    self._reapply_mode_b_triage()
                dur_str = format_ns(self.mode_b_inspection.duration_ns)
                self.mode_b_summary_label.setText(
                    f"Loaded {Path(self.mode_b_inspection.file_path).name} — Runtime {dur_str}, "
                    f"{len(self.mode_b_inspection.tracks)} tracks, {len(self.mode_b_inspection.chapters)} chapters."
                )
            else:
                self.mode_b_track_widget.clear()
                self.mode_b_summary_label.setText(
                    "No MKV loaded yet. Drop an .mkv file above to inspect tracks and chapters."
                )
        self._update_mode_b_preview()

    def _add_join_parts(self, paths: list[str]) -> None:
        if not self._ensure_mkvmerge_exists():
            return
        existing_norms = {str(Path(i.file_path)) for i in self.mode_b_join_inspections}
        to_inspect: list[str] = []
        for raw in paths:
            norm = str(Path(raw))
            if norm not in existing_norms and Path(norm).is_file():
                existing_norms.add(norm)
                to_inspect.append(norm)
        if not to_inspect:
            return
        if self._multi_inspect_worker is not None and self._multi_inspect_worker.isRunning():
            QMessageBox.information(self, "Inspection Running", "Already inspecting MKV parts; please wait a moment.")
            return
        self.mode_b_summary_label.setText(f"Inspecting {len(to_inspect)} MKV part(s)...")
        self.process_status_label.setText(f"[Mode B Join] Inspecting {len(to_inspect)} MKV part(s)...")
        self._multi_inspect_worker = MultiMkvInspectWorker(self.config.mkvmerge_path, to_inspect, self)
        self._multi_inspect_worker.progress_text.connect(
            lambda txt: self.mode_b_summary_label.setText(txt) if self._is_mode_b_join_mode() else None
        )
        self._multi_inspect_worker.inspected.connect(self._on_join_parts_inspected)
        self._multi_inspect_worker.error_occurred.connect(self._on_mode_b_inspect_error)
        self._multi_inspect_worker.start()

    def _on_join_parts_inspected(self, new_inspections: list[MkvInspection]) -> None:
        existing_paths = {str(Path(i.file_path)) for i in self.mode_b_join_inspections}
        combined = list(self.mode_b_join_inspections)
        for insp in new_inspections:
            if str(Path(insp.file_path)) not in existing_paths:
                combined.append(insp)
                existing_paths.add(str(Path(insp.file_path)))
        if not self._is_mode_b_join_mode():
            self.mode_b_join_inspections = combined
            self.mode_b_join_parts_widget.set_inspections(combined)
            self.mode_b_join_pairs = []
            self.append_log(f"[mode-b join] Finished inspecting {len(new_inspections)} part(s) in background.")
            return
        self.load_join_inspections(combined)

    def load_join_inspections(self, inspections: list[MkvInspection], select_row: int = -1) -> None:
        self.mode_b_join_inspections = list(inspections)
        self.mode_b_join_parts_widget.set_inspections(self.mode_b_join_inspections, select_row=select_row)
        for insp in self.mode_b_join_inspections:
            for w in insp.warnings:
                self.append_log(f"[warn] {Path(insp.file_path).name}: {w}")

        if not self.mode_b_join_inspections:
            self.mode_b_join_pairs = []
            self.mode_b_track_widget.clear()
            self.mode_b_join_align_widget.clear()
            self.mode_b_summary_label.setText(
                "Join mode ready. Add 2 or more MKV parts in playback order (Disc 1, Disc 2, ...)."
            )
            self._update_mode_b_preview()
            return

        if hasattr(self, "mode_b_compress_cb"):
            hb_ok = _safe_is_file(self.config.handbrake_path)
            self.mode_b_compress_cb.setEnabled(hb_ok)
            if not hb_ok:
                self.mode_b_compress_cb.setChecked(False)

        part1 = self.mode_b_join_inspections[0]
        if not self.mode_b_series_edit.text().strip():
            parsed = parse_disc_label(Path(part1.file_path).stem)
            if parsed.series_title:
                self.mode_b_series_edit.blockSignals(True)
                self.mode_b_series_edit.setText(parsed.series_title)
                self.mode_b_series_edit.blockSignals(False)

        profile = self.profile_manager.get(self.mode_b_profile_combo.currentText())
        triage = triage_tracks(
            part1.tracks,
            profile=profile,
            keep_signs_and_songs=self.keep_signs_cb.isChecked(),
            is_extra=False,
        )
        self.mode_b_track_widget.blockSignals(True)
        try:
            self.mode_b_track_widget.set_tracks(triage.tracks)
        finally:
            self.mode_b_track_widget.blockSignals(False)

        self.mode_b_join_pairs = auto_match_join_tracks(
            self.mode_b_track_widget.tracks(),
            self.mode_b_join_inspections,
        )
        self.mode_b_join_align_widget.set_data(
            self.mode_b_join_inspections,
            self.mode_b_join_pairs,
            clean_chapters=self.mode_b_join_parts_widget.clean_chapters_cb.isChecked(),
        )

        total_dur = sum(i.duration_ns for i in self.mode_b_join_inspections)
        self.mode_b_summary_label.setText(
            f"Join Mode: {len(self.mode_b_join_inspections)} part(s) loaded — Combined runtime {format_ns(total_dur)}."
        )
        self.process_status_label.setText(
            f"[Mode B Join] Loaded {len(self.mode_b_join_inspections)} part(s)."
        )
        self._update_mode_b_preview()

    def _reorder_join_parts(self, from_idx: int, to_idx: int) -> None:
        if not (0 <= from_idx < len(self.mode_b_join_inspections) and 0 <= to_idx < len(self.mode_b_join_inspections)):
            return
        self.mode_b_join_inspections[from_idx], self.mode_b_join_inspections[to_idx] = (
            self.mode_b_join_inspections[to_idx],
            self.mode_b_join_inspections[from_idx],
        )
        self.load_join_inspections(self.mode_b_join_inspections, select_row=to_idx)

    def _remove_join_part(self, row: int) -> None:
        if 0 <= row < len(self.mode_b_join_inspections):
            self.mode_b_join_inspections.pop(row)
            next_sel = min(row, len(self.mode_b_join_inspections) - 1)
            self.load_join_inspections(self.mode_b_join_inspections, select_row=next_sel)

    def _clear_join_parts(self) -> None:
        self.load_join_inspections([])

    def _on_join_options_changed(self) -> None:
        if self._is_mode_b_join_mode() and self.mode_b_join_inspections:
            self.mode_b_join_align_widget.set_data(
                self.mode_b_join_inspections,
                self.mode_b_join_pairs,
                clean_chapters=self.mode_b_join_parts_widget.clean_chapters_cb.isChecked(),
            )
            self._update_mode_b_preview()

    def _on_mode_b_tracks_changed(self) -> None:
        if self._is_mode_b_join_mode() and self.mode_b_join_inspections:
            self.mode_b_join_align_widget.sync_part1_tracks(
                self.mode_b_track_widget.tracks(),
                clean_chapters=self.mode_b_join_parts_widget.clean_chapters_cb.isChecked(),
            )
            self.mode_b_join_pairs = self.mode_b_join_align_widget.current_pairs()
            self._update_mode_b_preview()

    def _auto_match_join_tracks_ui(self) -> None:
        if not self.mode_b_join_inspections:
            return
        self.mode_b_join_pairs = auto_match_join_tracks(
            self.mode_b_track_widget.tracks(),
            self.mode_b_join_inspections,
        )
        self.mode_b_join_align_widget.set_data(
            self.mode_b_join_inspections,
            self.mode_b_join_pairs,
            clean_chapters=self.mode_b_join_parts_widget.clean_chapters_cb.isChecked(),
        )
        self._update_mode_b_preview()

    def _on_mode_b_inspect_error(self, msg: str) -> None:
        self.append_log(f"[mode-b error] {msg}")
        self.mode_b_summary_label.setText(f"Inspection failed: {msg}")
        QMessageBox.warning(self, "MKV Inspection Failed", msg)

    def _on_mode_b_inspected(self, inspection: MkvInspection) -> None:
        self.mode_b_inspection = inspection
        self._mode_b_single_tracks = []
        if self._is_mode_b_join_mode():
            self.append_log(
                f"[mode-b] Finished inspecting {Path(inspection.file_path).name} in background "
                "(switch back to Single MKV mode to review)."
            )
            return

        # Restore original rip job context (library, profile, Movie/Extra role, naming) if staged by RipDeck
        restored_meta = read_staging_job_meta(inspection.file_path)
        meta_note = ""
        if restored_meta:
            b_widgets = (
                self.mode_b_library_combo,
                self.mode_b_profile_combo,
                self.mode_b_series_edit,
                self.mode_b_season_spin,
                self.mode_b_start_ep_spin,
                self.mode_b_year_edit,
                self.mode_b_imdb_edit,
                self.mode_b_extra_cb,
                self.mode_b_extra_type_combo,
                self.mode_b_extra_name_edit,
            )
            for w in b_widgets:
                w.blockSignals(True)
            try:
                lib_name = str(restored_meta.get("library_mode") or "").strip()
                if lib_name:
                    resolved_lib = self.config.get_library(lib_name).name
                    if self.mode_b_library_combo.findText(resolved_lib) >= 0:
                        self.mode_b_library_combo.setCurrentText(resolved_lib)
                prof_name = str(restored_meta.get("profile_name") or "").strip()
                if prof_name and self.mode_b_profile_combo.findText(prof_name) >= 0:
                    self.mode_b_profile_combo.setCurrentText(prof_name)
                series_t = str(restored_meta.get("series_title") or "").strip()
                if series_t:
                    self.mode_b_series_edit.setText(series_t)
                if restored_meta.get("season") is not None:
                    self.mode_b_season_spin.setValue(max(0, min(99, int(restored_meta["season"]))))
                if restored_meta.get("start_episode") is not None:
                    self.mode_b_start_ep_spin.setValue(max(0, min(999, int(restored_meta["start_episode"]))))
                self.mode_b_year_edit.setText(str(restored_meta.get("movie_year") or "").strip())
                self.mode_b_imdb_edit.setText(str(restored_meta.get("imdb_id") or "").strip())

                role = str(restored_meta.get("role") or "Episode")
                is_extra_meta = role == "Extra"
                self.mode_b_extra_cb.setChecked(is_extra_meta)
                if is_extra_meta:
                    ex_type = str(restored_meta.get("extra_type") or "Featurettes")
                    if self.mode_b_extra_type_combo.findText(ex_type) >= 0:
                        self.mode_b_extra_type_combo.setCurrentText(ex_type)
                    self.mode_b_extra_name_edit.setText(str(restored_meta.get("extra_name") or "").strip())

                raw_eps = restored_meta.get("episode_titles")
                if isinstance(raw_eps, dict):
                    self.mode_b_episode_titles = {
                        int(k): str(v) for k, v in raw_eps.items() if str(k).isdigit()
                    }
            finally:
                for w in b_widgets:
                    w.blockSignals(False)
            self._apply_mode_b_visibility()
            role_disp = (
                f"Extra: {self.mode_b_extra_type_combo.currentText()} / {self.mode_b_extra_name_edit.text() or 'Extra'}"
                if self.mode_b_extra_cb.isChecked()
                else str(restored_meta.get("role") or "Episode")
            )
            meta_note = f"  |  Restored original job ({self.mode_b_library_combo.currentText()}, {role_disp})"
            self.append_log(f"[mode-b] Restored staged job_meta.json ({self.mode_b_library_combo.currentText()}, {role_disp}).")

        if hasattr(self, "mode_b_compress_cb"):
            hb_ok = _safe_is_file(self.config.handbrake_path)
            self.mode_b_compress_cb.setEnabled(hb_ok)
            if restored_meta and "compress" in restored_meta and hb_ok:
                self.mode_b_compress_cb.setChecked(bool(restored_meta.get("compress")))
            elif not hb_ok:
                self.mode_b_compress_cb.setChecked(False)

        profile = self.profile_manager.get(self.mode_b_profile_combo.currentText())
        triage = triage_tracks(
            inspection.tracks,
            profile=profile,
            keep_signs_and_songs=self.keep_signs_cb.isChecked(),
            is_extra=self.mode_b_extra_cb.isChecked(),
        )
        self.mode_b_track_widget.set_tracks(triage.tracks)

        chapters = inspection.chapters
        is_movie_b = self._is_movie_library(self.mode_b_library_combo.currentText())
        sidecar_note = ""
        if not is_movie_b and len(chapters) >= 2:
            sidecar = read_split_sidecar(inspection.file_path)
            loaded_splits: list[int] = []
            if sidecar is not None:
                loaded_splits, src_desc = resolve_splits_from_sidecar(chapters, sidecar)
                if loaded_splits:
                    sidecar_note = f"  |  Playlist splits loaded from {src_desc}"
                    self.append_log(f"[mode-b] Auto-loaded playlist splits ({loaded_splits}) from {src_desc}.")
            if not loaded_splits and inspection.duration_ns > MEGA_TITLE_MIN_SECONDS * 1_000_000_000:
                loaded_splits = suggest_episode_splits(chapters)
            suggested = set(loaded_splits)
            for idx, ch in enumerate(chapters):
                ch.split_before = (idx > 0) and (ch.chapter_number in suggested)

        if not self.mode_b_series_edit.text().strip():
            parsed = parse_disc_label(Path(inspection.file_path).stem)
            if parsed.series_title:
                self.mode_b_series_edit.blockSignals(True)
                self.mode_b_series_edit.setText(parsed.series_title)
                self.mode_b_series_edit.blockSignals(False)
            if parsed.season is not None and not is_movie_b:
                self.mode_b_season_spin.blockSignals(True)
                self.mode_b_season_spin.setValue(parsed.season)
                self.mode_b_season_spin.blockSignals(False)

        self.mode_b_chapter_widget.set_chapters(
            chapters,
            series_title=self.mode_b_series_edit.text().strip() or "Untitled",
            season=self.mode_b_season_spin.value(),
            start_episode=self.mode_b_start_ep_spin.value(),
        )

        for w in inspection.warnings:
            self.append_log(f"[warn] {w}")

        dur_str = format_ns(inspection.duration_ns)
        drift_note = f"  |  Review flagged: {'; '.join(triage.drift_reasons)}" if triage.drift_detected else "  |  Track auto-triage clean."
        self.mode_b_summary_label.setText(
            f"Loaded {Path(inspection.file_path).name} — Runtime {dur_str}, "
            f"{len(inspection.tracks)} tracks, {len(chapters)} chapters{drift_note}{meta_note}{sidecar_note}"
        )
        self._update_mode_b_preview()

    def _on_mode_b_profile_changed(self, name: str) -> None:
        profile = self.profile_manager.get(name)
        if not self._syncing_profile_lib:
            target_lib = self._resolve_target_library_for_profile(profile, self.mode_b_library_combo.currentText())
            if self._is_mode_b_join_mode() and target_lib and not self._is_movie_library(target_lib):
                target_lib = None
            if target_lib and self.mode_b_library_combo.currentText() != target_lib:
                self._syncing_profile_lib = True
                try:
                    self.mode_b_library_combo.setCurrentText(target_lib)
                    self._apply_mode_b_visibility()
                finally:
                    self._syncing_profile_lib = False
        self._reapply_mode_b_triage()
        self._update_mode_b_preview()

    def _reapply_mode_b_triage(self) -> None:
        if self._is_mode_b_join_mode():
            if not self.mode_b_join_inspections:
                return
            profile = self.profile_manager.get(self.mode_b_profile_combo.currentText())
            triage = triage_tracks(
                self.mode_b_join_inspections[0].tracks,
                profile=profile,
                keep_signs_and_songs=self.keep_signs_cb.isChecked(),
                is_extra=False,
            )
            self.mode_b_track_widget.blockSignals(True)
            try:
                self.mode_b_track_widget.set_tracks(triage.tracks)
            finally:
                self.mode_b_track_widget.blockSignals(False)
            self.mode_b_join_pairs = auto_match_join_tracks(
                self.mode_b_track_widget.tracks(),
                self.mode_b_join_inspections,
            )
            self.mode_b_join_align_widget.set_data(
                self.mode_b_join_inspections,
                self.mode_b_join_pairs,
                clean_chapters=self.mode_b_join_parts_widget.clean_chapters_cb.isChecked(),
            )
            self._update_mode_b_preview()
            return
        if self.mode_b_inspection is None:
            return
        profile = self.profile_manager.get(self.mode_b_profile_combo.currentText())
        triage = triage_tracks(
            self.mode_b_inspection.tracks,
            profile=profile,
            keep_signs_and_songs=self.keep_signs_cb.isChecked(),
            is_extra=self.mode_b_extra_cb.isChecked(),
        )
        self.mode_b_track_widget.set_tracks(triage.tracks)

    def _on_mode_b_library_changed(self, mode: str) -> None:
        self._apply_mode_b_visibility()
        if not self._syncing_profile_lib:
            self._syncing_profile_lib = True
            try:
                lib = self._get_library(mode)
                if lib.default_profile and lib.default_profile in [
                    self.mode_b_profile_combo.itemText(i) for i in range(self.mode_b_profile_combo.count())
                ]:
                    self.mode_b_profile_combo.setCurrentText(lib.default_profile)
                elif lib.kind == "Movie":
                    self.mode_b_profile_combo.setCurrentText("Feature Film / Movie")
                elif self.mode_b_profile_combo.currentText() == "Feature Film / Movie":
                    self.mode_b_profile_combo.setCurrentText(self.profile_combo.currentText())
            finally:
                self._syncing_profile_lib = False
        self._reapply_mode_b_triage()
        self._update_mode_b_preview()

    def _on_mode_b_extra_toggled(self, checked: bool) -> None:
        self.mode_b_extra_type_combo.setEnabled(checked)
        self.mode_b_extra_name_edit.setEnabled(checked)
        self.mode_b_extra_type_pair.setVisible(checked)
        self.mode_b_extra_name_pair.setVisible(checked)
        if checked and not self.mode_b_extra_name_edit.text().strip() and self.mode_b_inspection:
            self.mode_b_extra_name_edit.setText(Path(self.mode_b_inspection.file_path).stem)
        self._update_mode_b_preview()

    def _on_mode_b_imdb_changed(self, text: str) -> None:
        extracted = extract_imdb_id(text)
        if extracted and extracted != text.strip():
            self.mode_b_imdb_edit.blockSignals(True)
            self.mode_b_imdb_edit.setText(extracted)
            self.mode_b_imdb_edit.blockSignals(False)
        self._on_mode_b_naming_changed()

    def _on_mode_b_naming_changed(self) -> None:
        self.mode_b_chapter_widget.update_naming(
            self.mode_b_series_edit.text().strip() or "Untitled",
            self.mode_b_season_spin.value(),
            self.mode_b_start_ep_spin.value(),
        )
        self._update_mode_b_preview()

    def _browse_mode_b_override(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Custom Output Override (Mode B)", self.mode_b_override_edit.text())
        if path:
            self.mode_b_override_edit.setText(path)

    def _mode_b_output_dirs(self) -> tuple[Path, Path]:
        override = self.mode_b_override_edit.text().strip()
        title = self.mode_b_series_edit.text().strip() or "Untitled"
        lib = self._get_library(self.mode_b_library_combo.currentText())
        if lib.kind == "Movie" or self._is_mode_b_join_mode():
            m_dir = resolve_movie_output_dir(
                lib.root_dir,
                title,
                self.mode_b_year_edit.text().strip(),
                extract_imdb_id(self.mode_b_imdb_edit.text()),
                self.config.media_server_format,
                custom_override=override,
            )
            return m_dir, m_dir
        return resolve_tv_output_dirs(
            lib.root_dir,
            title,
            self.mode_b_season_spin.value(),
            custom_override=override,
        )

    def _update_mode_b_preview(self) -> None:
        main_dir, extras_dir = self._mode_b_output_dirs()
        if self._is_mode_b_join_mode():
            title = self.mode_b_series_edit.text().strip() or "Untitled"
            _, mf = format_movie_folder_and_filename(
                title,
                self.mode_b_year_edit.text().strip(),
                extract_imdb_id(self.mode_b_imdb_edit.text()),
                self.config.media_server_format,
            )
            n_parts = len(self.mode_b_join_inspections)
            dur_hint = f"  [{format_ns(sum(i.duration_ns for i in self.mode_b_join_inspections))}]" if n_parts else ""
            ch_hint = "  [Clean chapters]" if self.mode_b_join_parts_widget.clean_chapters_cb.isChecked() else ""
            self.mode_b_preview_label.setText(
                f"Preview (Join {n_parts} Parts -> {self.config.media_server_format} Movie): {main_dir / mf}{dur_hint}{ch_hint}"
            )
            return
        trim_ch = self.mode_b_chapter_widget.trim_end_chapter()
        trim_hint = f"  [Trim Ch {trim_ch}+]" if trim_ch else ""
        if self.mode_b_extra_cb.isChecked():
            ex_type = self.mode_b_extra_type_combo.currentText()
            ex_name = self.mode_b_extra_name_edit.text().strip() or "Extra"
            rel = format_extra_relative_path(ex_type, ex_name)
            self.mode_b_preview_label.setText(f"Preview (Extra): {extras_dir / rel}{trim_hint}")
            return

        title = self.mode_b_series_edit.text().strip() or "Untitled"
        if self._is_movie_library(self.mode_b_library_combo.currentText()):
            _, mf = format_movie_folder_and_filename(
                title,
                self.mode_b_year_edit.text().strip(),
                extract_imdb_id(self.mode_b_imdb_edit.text()),
                self.config.media_server_format,
            )
            self.mode_b_preview_label.setText(f"Preview ({self.config.media_server_format} Movie): {main_dir / mf}{trim_hint}")
            return

        season = self.mode_b_season_spin.value()
        start_ep = self.mode_b_start_ep_spin.value()
        splits = self.mode_b_chapter_widget.split_chapters()
        count = 1 + len(splits)
        ep_title = self.mode_b_episode_titles.get(start_ep, "")
        first_file = format_episode_filename(title, season, start_ep, ep_title)
        meta_hint = f"  [{len(self.mode_b_episode_titles)} ep titles loaded]" if self.mode_b_episode_titles else ""
        if count > 1:
            last_ep = start_ep + count - 1
            last_file = format_episode_filename(title, season, last_ep, self.mode_b_episode_titles.get(last_ep, ""))
            self.mode_b_preview_label.setText(f"Preview ({count} files): {main_dir / first_file} ... {last_file}{meta_hint}{trim_hint}")
        else:
            self.mode_b_preview_label.setText(f"Preview: {main_dir / first_file}{meta_hint}{trim_hint}")

    def _queue_mode_b_mkv(self) -> None:
        if not self._ensure_mkvmerge_exists():
            return
        if self._is_mode_b_join_mode():
            self._queue_mode_b_join()
            return
        if self.pcm_to_flac_cb.isChecked() and not _safe_is_file(self.config.ffmpeg_path):
            QMessageBox.warning(
                self,
                f"{_FFMPEG_EXE_LABEL} Not Configured",
                f"PCM -> FLAC is enabled, but {_FFMPEG_EXE_LABEL} was not found.\nOpen Settings to configure {_FFMPEG_EXE_LABEL} or uncheck PCM -> FLAC.",
            )
            return
        if self.mode_b_inspection is None or not Path(self.mode_b_inspection.file_path).is_file():
            QMessageBox.warning(self, "No MKV Loaded", "Load an existing .mkv file in Mode B first.")
            return
        tracks = self.mode_b_track_widget.tracks()
        if not any(t.keep for t in tracks):
            QMessageBox.warning(self, "No Tracks Kept", "Keep at least one track before muxing.")
            return

        is_extra = self.mode_b_extra_cb.isChecked()
        series = self.mode_b_series_edit.text().strip()
        if not is_extra and not series:
            QMessageBox.warning(self, "Title Required", "Please enter a Series/Movie Title in Mode B before queueing.")
            self.mode_b_series_edit.setFocus()
            return

        lib = self._get_library(self.mode_b_library_combo.currentText())
        lib_mode = lib.name
        is_movie_lib = lib.kind == "Movie"
        profile = self.profile_manager.get(self.mode_b_profile_combo.currentText())
        splits = self.mode_b_chapter_widget.split_chapters()
        trim_end = self.mode_b_chapter_widget.trim_end_chapter()
        role = "Extra" if is_extra else ("Feature Film" if is_movie_lib else ("Multi-Episode" if splits else "Episode"))
        main_out_dir, extras_out_dir = self._mode_b_output_dirs()
        src = Path(self.mode_b_inspection.file_path)

        compress_after = bool(
            hasattr(self, "mode_b_compress_cb")
            and self.mode_b_compress_cb.isEnabled()
            and self.mode_b_compress_cb.isChecked()
        )
        if compress_after and not _safe_is_file(self.config.handbrake_path):
            QMessageBox.warning(
                self,
                f"{_HANDBRAKE_EXE_LABEL} Not Configured",
                f"Compress after mux is checked, but {_HANDBRAKE_EXE_LABEL} was not found.\n"
                f"Open Settings to configure {_HANDBRAKE_EXE_LABEL} or uncheck Compress after mux.",
            )
            return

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
            library_kind=lib.kind,
            media_server=self.config.media_server_format,
            series_title=series or "Untitled",
            season=self.mode_b_season_spin.value(),
            assigned_start_episode=self.mode_b_start_ep_spin.value(),
            movie_year=self.mode_b_year_edit.text().strip(),
            imdb_id=extract_imdb_id(self.mode_b_imdb_edit.text()),
            episode_titles=dict(self.mode_b_episode_titles),
            main_output_dir=main_out_dir,
            extras_output_dir=extras_out_dir,
            profile=profile,
            keep_signs_and_songs=self.keep_signs_cb.isChecked(),
            force_manual_review=self.manual_review_cb.isChecked(),
            pause_chapters_on_multi=False,
            convert_pcm_to_flac=self.pcm_to_flac_cb.isChecked(),
            mkvmerge_exe=self.config.mkvmerge_path,
            ffmpeg_exe=self.config.ffmpeg_path,
            pre_tracks=tracks,
            pre_all_tracks=list(self.mode_b_inspection.tracks),
            pre_duration_ns=self.mode_b_inspection.duration_ns,
            pre_splits=splits,
            trim_end_chapter=trim_end,
            compress=compress_after,
            handbrake_exe=self.config.handbrake_path,
            temp_work_root=Path(self.config.staging_dir) if self.config.staging_dir else None,
        )
        self.queue_manager.enqueue_mode_b(item)
        if self._review_active:
            self.append_log(
                f"[queue] Enqueued Mode B MKV: {src.name} -> {main_out_dir} "
                "(waiting behind paused Review Queue item)"
            )
            self.process_status_label.setText(
                f"[Mode B] Queued {src.name} (waiting behind paused Review Queue item)."
            )
        else:
            self.append_log(f"[queue] Enqueued Mode B MKV: {src.name} -> {main_out_dir}")
            self.process_status_label.setText(f"[Mode B] Queued {src.name} for post-processing.")

    def _queue_mode_b_join(self) -> None:
        inspections = list(self.mode_b_join_inspections)
        if len(inspections) < 2:
            QMessageBox.warning(self, "Need 2+ MKV Parts", "Add at least 2 MKV files in playback order before joining.")
            return
        missing = [i.file_path for i in inspections if not Path(i.file_path).is_file()]
        if missing:
            QMessageBox.warning(
                self,
                "Missing Source File",
                "One or more selected MKV parts could not be found on disk:\n" + "\n".join(missing),
            )
            return

        tracks = self.mode_b_track_widget.tracks()
        if not any(t.keep for t in tracks):
            QMessageBox.warning(self, "No Tracks Kept", "Keep at least one track from Part 1 before joining.")
            return
        if self.pcm_to_flac_cb.isChecked() and has_kept_pcm_audio(tracks) and not _safe_is_file(self.config.ffmpeg_path):
            QMessageBox.warning(
                self,
                f"{_FFMPEG_EXE_LABEL} Not Configured",
                f"PCM -> FLAC is enabled, but {_FFMPEG_EXE_LABEL} was not found.\nOpen Settings to configure {_FFMPEG_EXE_LABEL} or uncheck PCM -> FLAC.",
            )
            return

        movie_title = self.mode_b_series_edit.text().strip()
        if not movie_title:
            QMessageBox.warning(self, "Movie Title Required", "Please enter a Movie Title in Tab 4 before joining.")
            self.mode_b_series_edit.setFocus()
            return

        self.mode_b_join_align_widget.sync_part1_tracks(
            tracks,
            clean_chapters=self.mode_b_join_parts_widget.clean_chapters_cb.isChecked(),
        )
        pairs = self.mode_b_join_align_widget.current_pairs()
        errors, warnings = validate_join_mappings(inspections, pairs)
        if errors:
            QMessageBox.warning(
                self,
                "Track Alignment Errors",
                "Please resolve the following track alignment errors before joining:\n\n• " + "\n• ".join(errors),
            )
            return
        if warnings:
            reply = QMessageBox.question(
                self,
                "Join Alignment Warnings",
                "Proceed with joining despite these track warnings?\n\n• " + "\n• ".join(warnings),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        compress_after = bool(
            hasattr(self, "mode_b_compress_cb")
            and self.mode_b_compress_cb.isEnabled()
            and self.mode_b_compress_cb.isChecked()
        )
        if compress_after and not _safe_is_file(self.config.handbrake_path):
            QMessageBox.warning(
                self,
                f"{_HANDBRAKE_EXE_LABEL} Not Configured",
                f"Compress after mux is checked, but {_HANDBRAKE_EXE_LABEL} was not found.\n"
                f"Open Settings to configure {_HANDBRAKE_EXE_LABEL} or uncheck Compress after mux.",
            )
            return

        lib = self._get_library(self.mode_b_library_combo.currentText())
        profile = self.profile_manager.get(self.mode_b_profile_combo.currentText())
        main_out_dir, extras_out_dir = self._mode_b_output_dirs()
        part1_path = Path(inspections[0].file_path)
        ts_ms = int(time.time() * 1000)

        item = PostProcessItem(
            item_id=f"modeb_join_{ts_ms}",
            batch_id=f"modeb_join_{ts_ms}",
            mode="mkv",
            source_mkv=part1_path,
            staging_dir_to_clean=None,  # NEVER delete Mode B source files
            title_label=f"{movie_title} ({len(inspections)} parts)",
            role="Feature Film",
            extra_type=self.mode_b_extra_type_combo.currentText(),
            extra_name="",
            library_mode=lib.name,
            library_kind="Movie",
            media_server=self.config.media_server_format,
            series_title=movie_title,
            season=1,
            assigned_start_episode=1,
            movie_year=self.mode_b_year_edit.text().strip(),
            imdb_id=extract_imdb_id(self.mode_b_imdb_edit.text()),
            episode_titles={},
            main_output_dir=main_out_dir,
            extras_output_dir=extras_out_dir,
            profile=profile,
            keep_signs_and_songs=self.keep_signs_cb.isChecked(),
            force_manual_review=self.manual_review_cb.isChecked(),
            pause_chapters_on_multi=False,
            convert_pcm_to_flac=self.pcm_to_flac_cb.isChecked(),
            mkvmerge_exe=self.config.mkvmerge_path,
            ffmpeg_exe=self.config.ffmpeg_path,
            pre_tracks=tracks,
            pre_all_tracks=list(inspections[0].tracks),
            pre_duration_ns=sum(i.duration_ns for i in inspections),
            pre_splits=[],
            trim_end_chapter=None,
            compress=compress_after,
            handbrake_exe=self.config.handbrake_path,
            join_source_mkvs=[Path(i.file_path) for i in inspections],
            join_track_pairs=pairs,
            join_inspections=inspections,
            join_clean_chapters=self.mode_b_join_parts_widget.clean_chapters_cb.isChecked(),
            temp_work_root=Path(self.config.staging_dir) if self.config.staging_dir else None,
        )
        self.queue_manager.enqueue_mode_b(item)
        if self._review_active:
            self.append_log(
                f"[queue] Enqueued Join ({len(inspections)} parts): {movie_title} -> {main_out_dir} "
                "(waiting behind paused Review Queue item)"
            )
            self.process_status_label.setText(
                f"[Mode B Join] Queued {movie_title} (waiting behind paused Review Queue item)."
            )
        else:
            self.append_log(f"[queue] Enqueued Join ({len(inspections)} parts): {movie_title} -> {main_out_dir}")
            self.process_status_label.setText(f"[Mode B Join] Queued {movie_title} for joining.")

    # ------------------------------------------------------------------ Tab 4: Compress Video (HandBrakeCLI)

    def _check_orphaned_staged_rips(self) -> None:
        if self.queue_manager.has_active_work():
            return
        orphans = find_orphaned_staged_rips(self.config.staging_dir)
        if not orphans:
            return
        dlg = StagedRipsDialog(orphans, self)
        dlg.load_in_mode_b_requested.connect(self.load_existing_mkv)
        dlg.exec()

    def _on_auto_compress_toggled(self, which: str, checked: bool, from_top: bool = False) -> None:
        pairs = (
            (self.top_compress_extras_cb, self.auto_compress_extras_cb)
            if which == "extras"
            else (self.top_compress_all_cb, self.auto_compress_all_cb)
        )
        for cb in pairs:
            cb.blockSignals(True)
            cb.setChecked(checked)
            cb.blockSignals(False)
        self._save_ui_prefs()

        if self.disc_titles:
            self.title_compress_ids = {
                t.title_id
                for t in self.disc_titles
                if self._default_compress_for_role(self._get_title_role(t))
            }
            self._populate_titles_table()

        if checked:
            if not _safe_is_file(self.config.handbrake_path):
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Warning)
                box.setWindowTitle(f"{_HANDBRAKE_EXE_LABEL} Not Configured")
                box.setText(f"Auto-compression is enabled, but {_HANDBRAKE_EXE_LABEL} is not configured yet.")
                box.setInformativeText(f"Open Settings to point to {_HANDBRAKE_EXE_LABEL} (or click Auto-Detect Tools).")
                open_btn = box.addButton("Open Settings...", QMessageBox.ButtonRole.AcceptRole)
                box.addButton(QMessageBox.StandardButton.Ok)
                box.exec()
                if box.clickedButton() == open_btn:
                    self._open_settings()
                return

            if from_top and self.config.remind_compress_settings:
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Information)
                box.setWindowTitle("Check Compression Settings")
                preset_name = self.compress_preset_combo.currentText()
                enc_name = self.compress_encoder_combo.currentText()
                box.setText(
                    f"Auto-compression is enabled.\n\nCurrent settings: {preset_name}\nEncoder: {enc_name} (RF {self.compress_rf_spin.value()})"
                )
                box.setInformativeText("Make sure your compression preset, GPU encoder, and audio settings in Tab 3 look right before starting a rip.")
                dont_cb = QCheckBox("Don't show this reminder again")
                box.setCheckBox(dont_cb)
                tab_btn = box.addButton("Open Compress Video Tab", QMessageBox.ButtonRole.AcceptRole)
                box.addButton("OK, Keep Current", QMessageBox.ButtonRole.RejectRole)
                box.exec()
                if dont_cb.isChecked():
                    self.config.remind_compress_settings = False
                    self.config_manager.save(self.config)
                if box.clickedButton() == tab_btn:
                    self.mode_tabs.setCurrentIndex(self.TAB_COMPRESS)

    def _sync_compress_preset_ui(self) -> None:
        key = str(self.compress_preset_combo.currentData() or "balanced_1080p_hevc")
        is_custom = key == CUSTOM_JSON_PRESET_KEY
        _set_form_row_visible(self._compress_cfg_form, self.compress_custom_row, is_custom)
        _set_form_row_visible(self._compress_cfg_form, self.compress_enc_row, not is_custom)
        _set_form_row_visible(self._compress_cfg_form, self.compress_preserve_grain_cb, not is_custom)
        if is_custom:
            self.compress_preset_desc.setText(
                "Uses an exported HandBrake .json preset file (or HandBrake GUI's saved presets.json)."
            )
        else:
            self.compress_preset_desc.setText(get_compression_preset(key).description)

    def _load_handbrake_gui_presets(self) -> None:
        gui_json = detect_handbrake_gui_presets_json()
        if gui_json is None:
            QMessageBox.information(
                self,
                "HandBrake GUI Presets Not Found",
                "Could not find HandBrake GUI's presets.json in %APPDATA%\\HandBrake\\presets.json.\n"
                "Export your preset from HandBrake GUI (Presets -> Export to File) and click Browse .json...",
            )
            return
        self.compress_json_edit.setText(str(gui_json))
        self._reload_compress_json_presets()
        self._save_ui_prefs()

    def _on_compress_preset_changed(self) -> None:
        self._sync_compress_preset_ui()
        self._on_rename_library_changed()
        self._save_ui_prefs()

    def _on_compress_json_path_changed(self) -> None:
        self._reload_compress_json_presets(self.config.compress_custom_preset_name)
        self._save_ui_prefs()

    def _reload_compress_json_presets(self, preferred_name: str = "") -> None:
        path_str = self.compress_json_edit.text().strip()
        names = parse_handbrake_preset_json(path_str) if path_str else []
        self.compress_json_preset_combo.blockSignals(True)
        self.compress_json_preset_combo.clear()
        if names:
            self.compress_json_preset_combo.addItems(names)
            if preferred_name and preferred_name in names:
                self.compress_json_preset_combo.setCurrentText(preferred_name)
        else:
            self.compress_json_preset_combo.addItem("(Default preset in file)")
        self.compress_json_preset_combo.blockSignals(False)

    def _browse_compress_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select HandBrake Preset JSON File", "", "HandBrake Presets (*.json);;All Files (*.*)")
        if path:
            self.compress_json_edit.setText(path)

    def _browse_compress_output(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Compressed MKV Output Folder", self.compress_output_edit.text())
        if path:
            self.compress_output_edit.setText(path)

    def _on_compress_replace_toggled(self, checked: bool) -> None:
        self.compress_output_edit.setEnabled(not checked)
        self._save_ui_prefs()

    def _refresh_compress_staged_table(self) -> None:
        self.compress_staged_table.setRowCount(len(self._compress_staged_files))
        for row, p in enumerate(self._compress_staged_files):
            try:
                size_bytes = p.stat().st_size if p.is_file() else 0
                size_str = f"{size_bytes / (1024**3):.2f} GB" if size_bytes >= 1024**3 else f"{size_bytes / (1024**2):.1f} MB"
            except OSError:
                size_str = "—"
            self.compress_staged_table.setItem(row, 0, QTableWidgetItem(p.name))
            self.compress_staged_table.setItem(row, 1, QTableWidgetItem(size_str))
            self.compress_staged_table.setItem(row, 2, QTableWidgetItem(str(p.parent)))

    def _add_compress_files(self, paths: list[str]) -> None:
        existing = {str(p).lower() for p in self._compress_staged_files}
        added = 0
        for raw in paths:
            p = Path(raw)
            if str(p).lower() not in existing and p.suffix.lower() == ".mkv" and p.is_file():
                existing.add(str(p).lower())
                self._compress_staged_files.append(p)
                added += 1
        if added:
            self._refresh_compress_staged_table()

    def _browse_compress_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Select MKV Files to Compress", "", "Matroska Video (*.mkv);;All Files (*.*)")
        if files:
            self._add_compress_files(files)

    def _browse_compress_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Folder Containing MKV Files")
        if folder:
            found = MultiMkvDropZone._collect_mkvs([folder])
            if not found:
                QMessageBox.information(self, "No MKV Files Found", f"No .mkv files were found inside:\n{folder}")
                return
            self._add_compress_files(found)

    def _remove_selected_staged_compress(self) -> None:
        rows = sorted({idx.row() for idx in self.compress_staged_table.selectedIndexes()}, reverse=True)
        if not rows:
            return
        for r in rows:
            if 0 <= r < len(self._compress_staged_files):
                del self._compress_staged_files[r]
        self._refresh_compress_staged_table()

    def _clear_staged_compress(self) -> None:
        self._compress_staged_files.clear()
        self._refresh_compress_staged_table()

    def _start_batch_compression(self) -> None:
        if not _safe_is_file(self.config.handbrake_path):
            QMessageBox.warning(
                self,
                f"{_HANDBRAKE_EXE_LABEL} Not Configured",
                f"Open Settings and select your {_HANDBRAKE_EXE_LABEL} executable (or click Auto-Detect Tools) before compressing video.",
            )
            return
        if not self._compress_staged_files:
            QMessageBox.information(self, "No Files Selected", "Add or drop at least one .mkv file to compress.")
            return

        preset_key = str(self.compress_preset_combo.currentData() or "balanced_1080p_hevc")
        if preset_key == CUSTOM_JSON_PRESET_KEY and not _safe_is_file(self.compress_json_edit.text()):
            QMessageBox.warning(self, "Preset JSON Missing", "Select a valid HandBrake .json preset file or pick a built-in preset.")
            return

        self._save_ui_prefs()
        audio_mode = str(self.compress_audio_combo.currentData() or "copy_all")
        enc_ov = str(self.compress_encoder_combo.currentData() or "")
        rf_val = self.compress_rf_spin.value()
        keep_subs = self.compress_keep_subs_cb.isChecked()
        json_path = self.compress_json_edit.text().strip()
        json_preset = self.compress_json_preset_combo.currentText().strip()
        if json_preset == "(Default preset in file)":
            json_preset = ""
        out_dir = self.compress_output_edit.text().strip()
        replace_orig = self.compress_replace_cb.isChecked()

        count = len(self._compress_staged_files)
        for idx, src in enumerate(list(self._compress_staged_files), start=1):
            job = EncodeJob(
                job_id=f"enc_batch_{int(time.time() * 1000)}_{idx}",
                source_mkv=src,
                handbrake_exe=self.config.handbrake_path,
                preset_key=preset_key,
                audio_mode=audio_mode,
                keep_all_subtitles=keep_subs,
                custom_json_path=json_path,
                custom_preset_name=json_preset,
                encoder_override=enc_ov,
                quality_rf=rf_val,
                preserve_grain=self.compress_preserve_grain_cb.isChecked(),
                output_dir=out_dir,
                replace_original=replace_orig,
                origin_label="Batch",
            )
            self.queue_manager.enqueue_encode_job(job)

        self.append_log(f"[compress] Queued {count} MKV file(s) for background compression.")
        self._clear_staged_compress()

    def _refresh_compress_queue_table(self) -> None:
        active, waiting, detail = self.queue_manager.snapshot_encode_queue()
        rows: list[tuple[str, str, str, str, str, str, str]] = []
        if active is not None:
            preset_lbl = active.custom_preset_name or get_compression_preset(active.preset_key).label.split("—")[0].strip()
            rows.append(("RUNNING", active.source_mkv.name, active.origin_label, preset_lbl, detail or "Encoding...", "", "#38bdf8"))
        for idx, job in enumerate(waiting, start=1):
            preset_lbl = job.custom_preset_name or get_compression_preset(job.preset_key).label.split("—")[0].strip()
            rows.append((f"QUEUED #{idx}", job.source_mkv.name, job.origin_label, preset_lbl, "Waiting in queue", job.job_id, "#f59e0b"))
        for out in reversed(self.encode_outcomes):
            res_txt = out.savings_text or out.error_message
            color = "#22c55e" if out.status == "succeeded" else ("#ef4444" if out.status == "failed" else "#f59e0b")
            rows.append((out.status.upper(), Path(out.source_mkv).name, out.origin_label, out.preset_label, res_txt, "", color))

        self.compress_queue_table.setRowCount(len(rows))
        for r_idx, (st, fname, origin, preset_lbl, res_txt, jid, hex_c) in enumerate(rows):
            st_item = QTableWidgetItem(st)
            st_item.setForeground(QColor(hex_c))
            st_item.setData(Qt.ItemDataRole.UserRole, jid)
            self.compress_queue_table.setItem(r_idx, 0, st_item)
            self.compress_queue_table.setItem(r_idx, 1, QTableWidgetItem(fname))
            self.compress_queue_table.setItem(r_idx, 2, QTableWidgetItem(origin))
            self.compress_queue_table.setItem(r_idx, 3, QTableWidgetItem(preset_lbl))
            self.compress_queue_table.setItem(r_idx, 4, QTableWidgetItem(res_txt))

        self.remove_compress_btn.setEnabled(bool(waiting))
        has_any_live = (active is not None) or bool(waiting)
        self.cancel_compress_one_btn.setEnabled(active is not None)
        self.cancel_compress_all_btn.setEnabled(has_any_live)

    def _remove_selected_queued_compress(self) -> None:
        row = self.compress_queue_table.currentRow()
        if row < 0:
            return
        cell = self.compress_queue_table.item(row, 0)
        job_id = str(cell.data(Qt.ItemDataRole.UserRole) or "") if cell else ""
        if not job_id:
            QMessageBox.information(self, "Select a Waiting Job", "Select a QUEUED row to remove it (use Cancel Current for the active encode).")
            return
        self.queue_manager.remove_pending_encode_job(job_id)

    def _on_encode_status(self, status: str) -> None:
        self.compress_status_label.setText(status)
        if hasattr(self, "footer_compress_status"):
            self.footer_compress_status.setText(status)

    def _on_encode_progress(self, pct: int) -> None:
        self.compress_progress_bar.setValue(pct)
        if hasattr(self, "footer_compress_bar"):
            self.footer_compress_bar.setValue(pct)
        self._refresh_compress_queue_table()
        self._refresh_compress_footer()
        self._refresh_jobs_tab()

    def _on_encode_queue_changed(self) -> None:
        self._refresh_compress_queue_table()
        self._refresh_jobs_button()
        self._refresh_rip_footer()
        self._refresh_jobs_tab()

    def _on_encode_outcome_recorded(self, outcome: EncodeOutcome) -> None:
        self.encode_outcomes.append(outcome)
        self._refresh_compress_queue_table()
        self._refresh_jobs_button()
        self._refresh_rip_footer()
        self._refresh_jobs_tab()

    # ------------------------------------------------------------------ Tab 5: Batch Rename (FileBot-Style Drop & Name)

    def _on_rename_library_changed(self) -> None:
        is_movie = self._is_movie_library(self.rename_library_combo.currentText())
        self.rename_title_label.setText("Movie:" if is_movie else "Series:")
        self.rename_season_pair.setVisible(not is_movie)
        self.rename_start_ep_pair.setVisible(not is_movie)
        self.rename_lookup_tv_btn.setVisible(not is_movie)
        self.rename_custom_search_btn.setVisible(not is_movie)
        self.rename_autodetect_cb.setVisible(not is_movie)
        self.rename_year_pair.setVisible(is_movie)
        self.rename_imdb_pair.setVisible(is_movie)
        self.rename_lookup_imdb_btn.setVisible(is_movie)
        for item in self._rename_items:
            if is_movie and item.role == "Episode":
                item.role = "Movie"
            elif not is_movie and item.role == "Movie":
                item.role = "Episode"
        self._refresh_rename_preview()

    def _add_rename_files(self, raw_paths: list[str]) -> None:
        files = collect_video_files([Path(p) for p in raw_paths])
        if not files:
            return
        existing = {str(it.source_path).lower() for it in self._rename_items}
        added: list[Path] = []
        is_movie = self._is_movie_library(self.rename_library_combo.currentText())
        next_ep = self.rename_start_ep_spin.value() + len(self._rename_items)
        use_auto = self.rename_autodetect_cb.isChecked() and not is_movie

        for p in files:
            if str(p).lower() in existing:
                continue
            existing.add(str(p).lower())
            added.append(p)
            ep_num = next_ep
            if use_auto:
                det = detect_episode_from_filename(p.name)
                if det is not None:
                    ep_num = det[1]
            self._rename_items.append(
                RenamePlanItem(
                    source_path=p,
                    checked=True,
                    role="Movie" if is_movie else "Episode",
                    episode_number=ep_num,
                    extra_name=p.stem,
                )
            )
            next_ep = ep_num + 1

        if added and not self.rename_series_edit.text().strip():
            guessed_series, guessed_season = guess_series_and_season(added)
            if guessed_series:
                self.rename_series_edit.setText(guessed_series)
            if guessed_season is not None and not is_movie:
                self.rename_season_spin.setValue(max(0, min(99, guessed_season)))

        self._refresh_rename_preview()

    def _browse_rename_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Video Files to Rename",
            str(Path.home()),
            "Video Files (*.mkv *.mp4 *.m4v *.avi *.ts *.mov);;All Files (*)",
        )
        if files:
            self._add_rename_files(files)

    def _browse_rename_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Folder of Videos to Rename", str(Path.home()))
        if folder:
            self._add_rename_files([folder])

    def _remove_selected_rename_rows(self) -> None:
        rows = sorted({idx.row() for idx in self.rename_table.selectionModel().selectedRows()}, reverse=True)
        for r in rows:
            if 0 <= r < len(self._rename_items):
                del self._rename_items[r]
        self._refresh_rename_preview()

    def _clear_rename_list(self) -> None:
        self._rename_items.clear()
        self._refresh_rename_preview()

    def _reapply_rename_episode_numbers(self) -> None:
        if self._is_movie_library(self.rename_library_combo.currentText()):
            self._refresh_rename_preview()
            return
        use_auto = self.rename_autodetect_cb.isChecked()
        next_ep = self.rename_start_ep_spin.value()
        for item in self._rename_items:
            if item.role != "Episode":
                continue
            ep_num = next_ep
            if use_auto:
                det = detect_episode_from_filename(item.source_path.name)
                if det is not None:
                    ep_num = det[1]
            item.episode_number = ep_num
            next_ep = ep_num + 1
        self._refresh_rename_preview()

    def _refresh_rename_preview(self) -> None:
        if not hasattr(self, "rename_table"):
            return
        lib = self._get_library(self.rename_library_combo.currentText())
        is_movie = lib.kind == "Movie"
        for item in self._rename_items:
            if item.role == "Episode":
                item.episode_title = self._rename_episode_titles.get(item.episode_number, "")

        compute_rename_plan(
            self._rename_items,
            is_movie_library=is_movie,
            library_root=lib.root_dir,
            series_or_movie_title=self.rename_series_edit.text().strip(),
            season=self.rename_season_spin.value(),
            movie_year=self.rename_year_edit.text().strip(),
            imdb_id=extract_imdb_id(self.rename_imdb_edit.text().strip()),
            media_server=self.config.media_server_format,
            move_to_library=self.rename_move_cb.isChecked(),
        )

        self._rename_updating_table = True
        try:
            self.rename_table.setRowCount(len(self._rename_items))
            ready = unchanged = conflicts = 0
            for row, item in enumerate(self._rename_items):
                chk = QTableWidgetItem("")
                chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                chk.setCheckState(Qt.CheckState.Checked if item.checked else Qt.CheckState.Unchecked)
                self.rename_table.setItem(row, 0, chk)

                src_it = QTableWidgetItem(item.source_path.name)
                src_it.setToolTip(str(item.source_path))
                src_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.rename_table.setItem(row, 1, src_it)

                role_combo = QComboBox()
                role_combo.addItems(["Movie", "Extra"] if is_movie else ["Episode", "Extra"])
                if item.role in ("Episode", "Movie", "Extra"):
                    role_combo.setCurrentText(item.role)
                role_combo.currentTextChanged.connect(lambda val, r=row: self._on_rename_role_changed(r, val))
                self.rename_table.setCellWidget(row, 2, role_combo)

                if item.role == "Extra":
                    edit_val = item.extra_name
                elif item.role == "Movie":
                    edit_val = ""
                else:
                    edit_val = str(item.episode_number)
                ep_it = QTableWidgetItem(edit_val)
                if item.role == "Movie":
                    ep_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                else:
                    ep_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable)
                self.rename_table.setItem(row, 3, ep_it)

                if item.target_path is not None:
                    if self.rename_move_cb.isChecked():
                        disp = str(item.target_path)
                    else:
                        disp = item.target_path.name
                else:
                    disp = "—"
                tgt_it = QTableWidgetItem(disp)
                if item.target_path is not None:
                    tgt_it.setToolTip(str(item.target_path))
                tgt_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.rename_table.setItem(row, 4, tgt_it)

                st_text = f"{item.status}: {item.status_detail}" if item.status_detail else item.status
                st_it = QTableWidgetItem(st_text)
                st_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                if item.status == "Ready":
                    st_it.setForeground(QColor("#4ade80"))
                    ready += 1
                elif item.status == "Conflict" or item.status == "Error":
                    st_it.setForeground(QColor("#f87171"))
                    conflicts += 1
                elif item.status == "Renamed":
                    st_it.setForeground(QColor("#38bdf8"))
                else:
                    unchanged += 1
                self.rename_table.setItem(row, 5, st_it)
        finally:
            self._rename_updating_table = False

        self.rename_apply_btn.setEnabled(ready > 0)
        if not self._rename_items:
            self.rename_summary_label.setText("Drop video files or folders above to preview clean Plex/Jellyfin filenames.")
        else:
            ep_hint = f"  •  {len(self._rename_episode_titles)} episode titles loaded" if self._rename_episode_titles and not is_movie else ""
            self.rename_summary_label.setText(
                f"{len(self._rename_items)} file(s): {ready} ready, {unchanged} unchanged/disabled, {conflicts} conflict(s).{ep_hint}"
            )

    def _on_rename_role_changed(self, row: int, role: str) -> None:
        if 0 <= row < len(self._rename_items):
            self._rename_items[row].role = role
            self._refresh_rename_preview()

    def _on_rename_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._rename_updating_table:
            return
        row = item.row()
        col = item.column()
        if not (0 <= row < len(self._rename_items)):
            return
        plan = self._rename_items[row]
        if col == 0:
            plan.checked = item.checkState() == Qt.CheckState.Checked
            self._refresh_rename_preview()
        elif col == 3:
            text = item.text().strip()
            if plan.role == "Extra":
                plan.extra_name = text or plan.source_path.stem
            elif plan.role == "Episode":
                digits = re.sub(r"[^0-9]", "", text)
                if digits:
                    plan.episode_number = int(digits)
            self._refresh_rename_preview()

    def _apply_rename_batch(self) -> None:
        ready_items = [it for it in self._rename_items if it.checked and it.status == "Ready"]
        if not ready_items:
            return
        action_word = "move and rename" if self.rename_move_cb.isChecked() else "rename"
        ans = QMessageBox.question(
            self,
            "Confirm Batch Rename",
            f"Ready to {action_word} {len(ready_items)} file(s)?\n\nExisting files will never be overwritten, and you can click 'Undo Last Batch' afterward.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        completed, errors = execute_rename_plan(self._rename_items)
        if completed:
            self._rename_last_undo = list(completed)
            self.rename_undo_btn.setEnabled(True)
            self.append_log(f"[rename] Renamed {len(completed)} file(s).")
        if errors:
            for err in errors:
                self.append_log(f"[rename-err] {err}")
            QMessageBox.warning(self, "Batch Rename Completed With Warnings", "\n".join(errors[:10]))
        self._refresh_rename_preview()

    def _undo_last_rename_batch(self) -> None:
        if not self._rename_last_undo:
            return
        reverted, errors = undo_rename_batch(self._rename_last_undo)
        if reverted:
            rev_map = {str(new_p).lower(): old_p for old_p, new_p in self._rename_last_undo}
            for item in self._rename_items:
                old_p = rev_map.get(str(item.source_path).lower())
                if old_p is not None and old_p.is_file():
                    item.source_path = old_p
            self.append_log(f"[rename] Undid last batch ({reverted} file(s) restored).")
        self._rename_last_undo.clear()
        self.rename_undo_btn.setEnabled(False)
        if errors:
            QMessageBox.warning(self, "Undo Completed With Warnings", "\n".join(errors[:10]))
        self._refresh_rename_preview()
