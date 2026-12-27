"""Theme engine for RipDeck (System Follow-OS, Dark, Light, High Contrast, 7 Accents + Custom Picker)."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


THEME_MODES: tuple[str, ...] = (
    "System (Follow OS)",
    "Dark",
    "Light",
    "High Contrast Dark",
    "High Contrast Light",
)

ACCENT_PRESETS: dict[str, str] = {
    "Ocean Blue": "#3b82f6",
    "Indigo": "#6366f1",
    "Sakura": "#f472b6",
    "Emerald": "#10b981",
    "Amber": "#f59e0b",
    "Teal": "#14b8a6",
    "Crimson": "#ef4444",
}

_HEX_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")


def normalize_hex_color(hex_str: str, fallback: str = "#3b82f6") -> str:
    """Normalize a 6-digit hex color string to '#rrggbb', returning fallback if invalid."""
    cleaned = (hex_str or "").strip()
    if not _HEX_RE.match(cleaned):
        return fallback
    if not cleaned.startswith("#"):
        cleaned = f"#{cleaned}"
    return cleaned.lower()


def resolve_accent_hex(accent_name: str, custom_hex: str = "#3b82f6") -> str:
    """Resolve a preset accent name or 'Custom' to a normalized '#rrggbb' hex string."""
    if accent_name == "Custom":
        return normalize_hex_color(custom_hex, "#3b82f6")
    return ACCENT_PRESETS.get(accent_name, normalize_hex_color(custom_hex, "#3b82f6"))


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    c = normalize_hex_color(hex_color)
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def relative_luminance(hex_color: str) -> float:
    """Compute WCAG 2.x relative luminance in [0.0, 1.0]."""
    r, g, b = _hex_to_rgb(hex_color)

    def _chan(v: int) -> float:
        srgb = v / 255.0
        return srgb / 12.92 if srgb <= 0.03928 else ((srgb + 0.055) / 1.055) ** 2.4

    return 0.2126 * _chan(r) + 0.7152 * _chan(g) + 0.0722 * _chan(b)


def contrast_text_color(bg_hex: str) -> str:
    """Return high-contrast text color ('#090d16' or '#ffffff') against bg_hex."""
    return "#090d16" if relative_luminance(bg_hex) > 0.32 else "#ffffff"


def shift_hex_lightness(hex_color: str, factor: float) -> str:
    """Adjust hex brightness toward black (factor < 1.0) or white (factor > 1.0)."""
    r, g, b = _hex_to_rgb(hex_color)
    if factor < 1.0:
        f = max(0.0, factor)
        nr = int(round(r * f))
        ng = int(round(g * f))
        nb = int(round(b * f))
    else:
        f = min(1.0, factor - 1.0)
        nr = int(round(r + (255 - r) * f))
        ng = int(round(g + (255 - g) * f))
        nb = int(round(b + (255 - b) * f))
    return f"#{max(0, min(255, nr)):02x}{max(0, min(255, ng)):02x}{max(0, min(255, nb)):02x}"


def blend_hex(base_hex: str, tint_hex: str, weight: float) -> str:
    """Linearly blend base_hex toward tint_hex by weight in [0.0, 1.0]."""
    w = max(0.0, min(1.0, float(weight)))
    r1, g1, b1 = _hex_to_rgb(base_hex)
    r2, g2, b2 = _hex_to_rgb(tint_hex)
    nr = int(round(r1 + (r2 - r1) * w))
    ng = int(round(g1 + (g2 - g1) * w))
    nb = int(round(b1 + (b2 - b1) * w))
    return f"#{max(0, min(255, nr)):02x}{max(0, min(255, ng)):02x}{max(0, min(255, nb)):02x}"


def readable_accent_for_bg(accent_hex: str, is_light_bg: bool) -> str:
    """Ensure accent text tint has clear contrast on dark or light surfaces."""
    lum = relative_luminance(accent_hex)
    if is_light_bg:
        if lum > 0.28:
            return shift_hex_lightness(accent_hex, 0.58)
        return accent_hex
    if lum < 0.22:
        return shift_hex_lightness(accent_hex, 1.45)
    return accent_hex


def resolve_theme_mode(theme_mode: str, os_is_light: bool) -> str:
    """Map user THEME_MODES selection + OS state to one of 'dark', 'light', 'hc_dark', 'hc_light'."""
    if theme_mode == "Light":
        return "light"
    if theme_mode == "Dark":
        return "dark"
    if theme_mode == "High Contrast Dark":
        return "hc_dark"
    if theme_mode == "High Contrast Light":
        return "hc_light"
    return "light" if os_is_light else "dark"


def detect_os_is_light(app: Optional[QApplication] = None) -> bool:
    """Return True if the host OS color scheme is currently Light."""
    target = app or QApplication.instance()
    if target is None:
        return False
    try:
        hints = target.styleHints()
        if hints is not None and hasattr(hints, "colorScheme"):
            return hints.colorScheme() == Qt.ColorScheme.Light
    except Exception:
        pass
    return False


_THEME_TOKENS: dict[str, dict[str, str]] = {
    "dark": {
        "window": "#14171d",
        "surface": "#1b1f27",
        "surface_alt": "#222733",
        "input": "#11141a",
        "border": "#2b3240",
        "border_strong": "#3b4559",
        "text": "#e6e9ef",
        "muted": "#9ba3b4",
        "title_tint": "#9bb4e8",
        "alt_row": "#161a22",
        "button": "#252b37",
        "button_hover": "#2e3646",
        "button_pressed": "#1f2430",
        "button_disabled_bg": "#1a1d24",
        "button_disabled_fg": "#5f6778",
        "header_bg": "#1f2430",
        "header_fg": "#b7c2d6",
        "tab_bg": "#171a21",
        "tab_fg": "#9ba3b4",
        "approve_bg": "#15803d",
        "approve_hover": "#166534",
        "approve_border": "#22c55e",
        "danger_bg": "#7f1d1d",
        "danger_hover": "#991b1b",
        "danger_border": "#dc2626",
        "process_chunk": "#10b981",
        "success_fg": "#4ade80",
        "error_fg": "#f87171",
        "review_bg": "#36260b",
        "review_border": "#d97706",
        "review_fg": "#fde68a",
        "scan_bg": "#182030",
        "scan_border": "#2b4166",
        "scan_fg": "#bae6fd",
        "scan_chunk": "#0284c7",
        "border_width": "1px",
        "focus_width": "1px",
        "is_light": "0",
    },
    "light": {
        "window": "#f3f5f9",
        "surface": "#ffffff",
        "surface_alt": "#eef2f7",
        "input": "#ffffff",
        "border": "#cbd5e1",
        "border_strong": "#94a3b8",
        "text": "#0f172a",
        "muted": "#475569",
        "title_tint": "#1e3a8a",
        "alt_row": "#f8fafc",
        "button": "#e2e8f0",
        "button_hover": "#cbd5e1",
        "button_pressed": "#94a3b8",
        "button_disabled_bg": "#f1f5f9",
        "button_disabled_fg": "#94a3b8",
        "header_bg": "#e2e8f0",
        "header_fg": "#1e293b",
        "tab_bg": "#e2e8f0",
        "tab_fg": "#475569",
        "approve_bg": "#15803d",
        "approve_hover": "#166534",
        "approve_border": "#16a34a",
        "danger_bg": "#dc2626",
        "danger_hover": "#b91c1c",
        "danger_border": "#b91c1c",
        "process_chunk": "#059669",
        "success_fg": "#15803d",
        "error_fg": "#b91c1c",
        "review_bg": "#fef3c7",
        "review_border": "#d97706",
        "review_fg": "#78350f",
        "scan_bg": "#e0f2fe",
        "scan_border": "#0284c7",
        "scan_fg": "#0c4a6e",
        "scan_chunk": "#0284c7",
        "border_width": "1px",
        "focus_width": "1px",
        "is_light": "1",
    },
    "hc_dark": {
        "window": "#000000",
        "surface": "#0a0a0a",
        "surface_alt": "#141414",
        "input": "#000000",
        "border": "#ffffff",
        "border_strong": "#ffffff",
        "text": "#ffffff",
        "muted": "#e5e7eb",
        "title_tint": "#fef08a",
        "alt_row": "#141414",
        "button": "#1a1a1a",
        "button_hover": "#2d2d2d",
        "button_pressed": "#404040",
        "button_disabled_bg": "#0a0a0a",
        "button_disabled_fg": "#737373",
        "header_bg": "#141414",
        "header_fg": "#ffffff",
        "tab_bg": "#0a0a0a",
        "tab_fg": "#e5e7eb",
        "approve_bg": "#166534",
        "approve_hover": "#14532d",
        "approve_border": "#4ade80",
        "danger_bg": "#991b1b",
        "danger_hover": "#7f1d1d",
        "danger_border": "#f87171",
        "process_chunk": "#22c55e",
        "success_fg": "#4ade80",
        "error_fg": "#fca5a5",
        "review_bg": "#3b2f00",
        "review_border": "#facc15",
        "review_fg": "#fef08a",
        "scan_bg": "#002233",
        "scan_border": "#38bdf8",
        "scan_fg": "#ffffff",
        "scan_chunk": "#38bdf8",
        "border_width": "1px",
        "focus_width": "2px",
        "is_light": "0",
    },
    "hc_light": {
        "window": "#ffffff",
        "surface": "#ffffff",
        "surface_alt": "#f1f5f9",
        "input": "#ffffff",
        "border": "#000000",
        "border_strong": "#000000",
        "text": "#000000",
        "muted": "#1f2937",
        "title_tint": "#000000",
        "alt_row": "#f1f5f9",
        "button": "#e5e7eb",
        "button_hover": "#d1d5db",
        "button_pressed": "#9ca3af",
        "button_disabled_bg": "#f3f4f6",
        "button_disabled_fg": "#6b7280",
        "header_bg": "#e5e7eb",
        "header_fg": "#000000",
        "tab_bg": "#e5e7eb",
        "tab_fg": "#000000",
        "approve_bg": "#14532d",
        "approve_hover": "#052e16",
        "approve_border": "#000000",
        "danger_bg": "#991b1b",
        "danger_hover": "#7f1d1d",
        "danger_border": "#000000",
        "process_chunk": "#15803d",
        "success_fg": "#14532d",
        "error_fg": "#991b1b",
        "review_bg": "#fef08a",
        "review_border": "#92400e",
        "review_fg": "#000000",
        "scan_bg": "#dbeafe",
        "scan_border": "#1d4ed8",
        "scan_fg": "#000000",
        "scan_chunk": "#1d4ed8",
        "border_width": "1px",
        "focus_width": "2px",
        "is_light": "1",
    },
}


def resolve_theme_tokens(resolved_mode: str, accent_hex: str) -> dict[str, str]:
    """Return theme color tokens with subtle accent-tinted backgrounds in Dark and Light modes."""
    base = dict(_THEME_TOKENS.get(resolved_mode, _THEME_TOKENS["dark"]))
    accent = normalize_hex_color(accent_hex)
    if resolved_mode == "dark":
        base["window"] = blend_hex("#131417", accent, 0.08)
        base["surface"] = blend_hex("#1a1b1f", accent, 0.09)
        base["surface_alt"] = blend_hex("#222429", accent, 0.11)
        base["input"] = blend_hex("#101114", accent, 0.06)
        base["alt_row"] = blend_hex("#16171b", accent, 0.07)
        base["border"] = blend_hex("#2c2e34", accent, 0.15)
        base["border_strong"] = blend_hex("#3c3f48", accent, 0.18)
        base["button"] = blend_hex("#25272d", accent, 0.12)
        base["button_hover"] = blend_hex("#2f323a", accent, 0.16)
        base["button_pressed"] = blend_hex("#1f2127", accent, 0.10)
        base["button_disabled_bg"] = blend_hex("#191a1e", accent, 0.06)
        base["header_bg"] = blend_hex("#1f2127", accent, 0.11)
        base["tab_bg"] = blend_hex("#16171b", accent, 0.08)
        base["title_tint"] = blend_hex(readable_accent_for_bg(accent, is_light_bg=False), "#ffffff", 0.30)
        base["scan_bg"] = blend_hex("#17191f", accent, 0.16)
        base["scan_border"] = blend_hex("#2c2e34", accent, 0.45)
        base["scan_fg"] = blend_hex(readable_accent_for_bg(accent, is_light_bg=False), "#ffffff", 0.55)
        base["scan_chunk"] = accent
    elif resolved_mode == "light":
        base["window"] = blend_hex("#f5f6f8", accent, 0.07)
        base["surface"] = blend_hex("#ffffff", accent, 0.025)
        base["surface_alt"] = blend_hex("#eff1f5", accent, 0.09)
        base["alt_row"] = blend_hex("#f8f9fb", accent, 0.05)
        base["border"] = blend_hex("#cfd4dc", accent, 0.15)
        base["border_strong"] = blend_hex("#9aa2b0", accent, 0.18)
        base["button"] = blend_hex("#e5e7ec", accent, 0.11)
        base["button_hover"] = blend_hex("#d4d8e0", accent, 0.16)
        base["button_pressed"] = blend_hex("#b8beca", accent, 0.18)
        base["header_bg"] = blend_hex("#e6e8ed", accent, 0.11)
        base["tab_bg"] = blend_hex("#e6e8ed", accent, 0.09)
        base["title_tint"] = readable_accent_for_bg(accent, is_light_bg=True)
        base["scan_bg"] = blend_hex("#f2f4f8", accent, 0.16)
        base["scan_border"] = accent
        base["scan_fg"] = readable_accent_for_bg(accent, is_light_bg=True)
        base["scan_chunk"] = accent
    return base


def build_palette(resolved_mode: str, accent_hex: str) -> QPalette:
    """Create a matching QPalette for the resolved theme mode and accent color."""
    t = resolve_theme_tokens(resolved_mode, accent_hex)
    accent = normalize_hex_color(accent_hex)
    accent_fg = contrast_text_color(accent)

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(t["window"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(t["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(t["input"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(t["alt_row"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(t["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(t["button"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(t["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(accent))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(accent_fg))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(t["muted"]))
    return palette


def build_stylesheet(resolved_mode: str, accent_hex: str) -> str:
    """Generate the full Qt stylesheet with transparent labels, crisp arrows, and semantic object classes."""
    t = resolve_theme_tokens(resolved_mode, accent_hex)
    is_light = t["is_light"] == "1"
    accent = normalize_hex_color(accent_hex)
    accent_fg = contrast_text_color(accent)
    accent_hover = shift_hex_lightness(accent, 0.85 if is_light else 0.88)
    accent_text = readable_accent_for_bg(accent, is_light)
    accent_soft = shift_hex_lightness(accent, 1.85) if is_light else shift_hex_lightness(accent, 0.25)
    assets_dir = Path(__file__).resolve().parent / "assets"
    check_svg_path = assets_dir / ("check_white.svg" if accent_fg == "#ffffff" else "check_dark.svg")
    check_svg_url = check_svg_path.as_posix()

    return f"""
QMainWindow, QDialog {{
    background-color: {t["window"]};
    color: {t["text"]};
    font-family: "Segoe UI", -apple-system, "SF Pro Text", "Helvetica Neue", sans-serif;
    font-size: 13px;
}}
QTabWidget::pane {{
    border: {t["border_width"]} solid {t["border"]};
    background-color: {t["surface"]};
    border-radius: 6px;
}}
QTabBar::tab {{
    background-color: {t["tab_bg"]};
    color: {t["tab_fg"]};
    border: {t["border_width"]} solid {t["border"]};
    border-bottom: none;
    padding: 7px 15px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 600;
}}
QTabBar::tab:selected {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border-bottom: 2px solid {accent};
}}
QGroupBox {{
    background-color: {t["surface"]};
    border: {t["border_width"]} solid {t["border"]};
    border-radius: 6px;
    margin-top: 10px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
    color: {t["text"]};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    color: {t["title_tint"]};
}}
QLabel, QCheckBox, QRadioButton, QWidget#pairWrap {{
    background-color: transparent;
    color: {t["text"]};
}}
QCheckBox, QRadioButton {{
    spacing: 7px;
}}
QCheckBox::indicator, QTableWidget::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 2px solid {t["border_strong"]};
    background-color: {t["input"]};
}}
QCheckBox::indicator:hover, QTableWidget::indicator:hover {{
    border-color: {accent};
}}
QCheckBox::indicator:checked, QTableWidget::indicator:checked {{
    background-color: {accent};
    border-color: {accent};
    image: url("{check_svg_url}");
}}
QCheckBox::indicator:disabled, QTableWidget::indicator:disabled {{
    background-color: {t["button_disabled_bg"]};
    border-color: {t["border"]};
}}
QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 8px;
    border: 2px solid {t["border_strong"]};
    background-color: {t["input"]};
}}
QRadioButton::indicator:hover {{
    border-color: {accent};
}}
QRadioButton::indicator:checked {{
    background-color: {accent};
    border: 4px solid {t["input"]};
}}
QRadioButton::indicator:disabled {{
    background-color: {t["button_disabled_bg"]};
    border-color: {t["border"]};
}}
QLabel#appTitle {{
    font-size: 18px;
    font-weight: 700;
    color: {t["text"]};
}}
QLabel#dialogTitle {{
    font-size: 17px;
    font-weight: 700;
    color: {t["text"]};
}}
QLabel#mutedText {{
    color: {t["muted"]};
}}
QLabel#mutedSmall {{
    color: {t["muted"]};
    font-size: 11px;
}}
QLabel#accentText {{
    color: {accent_text};
    font-size: 12px;
    font-weight: 600;
}}
QLabel#previewText {{
    color: {accent_text};
    font-weight: 600;
}}
QLabel#successText {{
    color: {t["success_fg"]};
    font-weight: 600;
}}
QLabel#errorText {{
    color: {t["error_fg"]};
    font-weight: 600;
}}
QLabel#warningBanner {{
    color: {t["review_fg"]};
    background-color: {t["review_bg"]};
    border: 1px solid {t["review_border"]};
    padding: 6px 8px;
    border-radius: 4px;
}}
QLabel#reviewBannerText {{
    background-color: transparent;
    color: {t["review_fg"]};
    font-weight: 600;
}}
QCheckBox#reviewBannerCheck {{
    background-color: transparent;
    color: {t["review_fg"]};
    font-weight: 600;
}}
QLabel#overrideChip {{
    background-color: {accent_soft};
    color: {t["text"]};
    border: 1px solid {accent};
    border-radius: 4px;
    padding: 2px 7px;
    font-size: 12px;
}}
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QListWidget {{
    background-color: {t["input"]};
    border: {t["border_width"]} solid {t["border_strong"]};
    border-radius: 4px;
    padding: 5px 8px;
    color: {t["text"]};
    selection-background-color: {accent};
    selection-color: {accent_fg};
}}
QSpinBox {{
    padding-right: 22px;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QListWidget:focus, QPlainTextEdit:focus {{
    border: {t["focus_width"]} solid {accent};
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 22px;
    border-left: 1px solid {t["border"]};
    background-color: {t["surface_alt"]};
    border-top-right-radius: 4px;
    border-bottom-right-radius: 4px;
}}
QComboBox::down-arrow {{
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {t["text"]};
}}
QComboBox QAbstractItemView {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1px solid {t["border_strong"]};
    selection-background-color: {accent};
    selection-color: {accent_fg};
}}
QSpinBox::up-button, QSpinBox::down-button {{
    subcontrol-origin: border;
    width: 18px;
    background-color: {t["surface_alt"]};
    border-left: 1px solid {t["border"]};
}}
QSpinBox::up-button {{
    subcontrol-position: top right;
    border-top-right-radius: 4px;
    border-bottom: 1px solid {t["border"]};
}}
QSpinBox::down-button {{
    subcontrol-position: bottom right;
    border-bottom-right-radius: 4px;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    background-color: {t["button_hover"]};
}}
QSpinBox::up-arrow {{
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-bottom: 5px solid {t["text"]};
}}
QSpinBox::down-arrow {{
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {t["text"]};
}}
QPushButton, QToolButton {{
    background-color: {t["button"]};
    border: {t["border_width"]} solid {t["border_strong"]};
    border-radius: 5px;
    padding: 5px 11px;
    color: {t["text"]};
    font-weight: 600;
}}
QPushButton:hover, QToolButton:hover {{
    background-color: {t["button_hover"]};
    border-color: {accent};
}}
QPushButton:pressed, QToolButton:pressed {{
    background-color: {t["button_pressed"]};
}}
QPushButton:disabled, QToolButton:disabled {{
    background-color: {t["button_disabled_bg"]};
    color: {t["button_disabled_fg"]};
    border-color: {t["border"]};
}}
QPushButton#primaryBtn {{
    background-color: {accent};
    border-color: {accent};
    color: {accent_fg};
}}
QPushButton#primaryBtn:hover {{
    background-color: {accent_hover};
}}
QPushButton#primaryBtn:disabled {{
    background-color: {t["button_disabled_bg"]};
    border-color: {t["border"]};
    color: {t["button_disabled_fg"]};
}}
QPushButton#dangerBtn {{
    background-color: {t["danger_bg"]};
    border-color: {t["danger_border"]};
    color: #ffffff;
}}
QPushButton#dangerBtn:hover {{
    background-color: {t["danger_hover"]};
}}
QPushButton#approveBtn {{
    background-color: {t["approve_bg"]};
    border-color: {t["approve_border"]};
    color: #ffffff;
}}
QPushButton#approveBtn:hover {{
    background-color: {t["approve_hover"]};
}}
QToolButton#driveCancelBtn {{
    background-color: {t["danger_bg"]};
    border: 1px solid {t["danger_border"]};
    color: #ffffff;
    border-radius: 4px;
    padding: 2px 6px;
    font-weight: 700;
}}
QToolButton#driveCancelBtn:hover {{
    background-color: {t["danger_hover"]};
}}
QTableWidget {{
    background-color: {t["input"]};
    alternate-background-color: {t["alt_row"]};
    border: {t["border_width"]} solid {t["border"]};
    gridline-color: {t["border"]};
    color: {t["text"]};
    selection-background-color: {accent};
    selection-color: {accent_fg};
}}
QHeaderView::section {{
    background-color: {t["header_bg"]};
    color: {t["header_fg"]};
    padding: 5px 8px;
    border: none;
    border-right: 1px solid {t["border"]};
    border-bottom: 1px solid {t["border"]};
    font-weight: 600;
}}
QScrollArea {{
    background-color: transparent;
    border: none;
}}
QWidget#scrollContent {{
    background-color: transparent;
}}
QProgressBar {{
    background-color: {t["input"]};
    border: {t["border_width"]} solid {t["border"]};
    border-radius: 5px;
    text-align: center;
    height: 18px;
    color: {t["text"]};
    font-weight: 600;
}}
QProgressBar::chunk {{
    background-color: {accent};
    border-radius: 4px;
}}
QProgressBar#processBar::chunk {{
    background-color: {t["process_chunk"]};
    border-radius: 4px;
}}
QFrame#ripOptionsBar {{
    background-color: {t["surface"]};
    border: {t["border_width"]} solid {t["border"]};
    border-radius: 5px;
}}
QFrame#manualRulesBar {{
    background-color: {t["surface"]};
    border: {t["border_width"]} solid {t["border"]};
    border-radius: 5px;
}}
QFrame#manualRulesBarActive {{
    background-color: {t["surface_alt"]};
    border: {t["border_width"]} solid {accent};
    border-radius: 5px;
}}
QFrame#emptyHintFrame {{
    background-color: {t["surface_alt"]};
    border: 1px dashed {t["border_strong"]};
    border-radius: 6px;
}}
QFrame#driveCard {{
    background-color: {t["surface"]};
    border: {t["border_width"]} solid {t["border"]};
    border-radius: 5px;
}}
QFrame#scanBar {{
    background-color: {t["scan_bg"]};
    border: 1px solid {t["scan_border"]};
    border-radius: 5px;
}}
QFrame#scanBar QLabel {{
    background-color: transparent;
    color: {t["scan_fg"]};
    font-weight: 600;
}}
QProgressBar#scanProgressBar {{
    background-color: {t["input"]};
    border: 1px solid {t["scan_border"]};
    border-radius: 4px;
    height: 16px;
    font-size: 11px;
}}
QProgressBar#scanProgressBar::chunk {{
    background-color: {t["scan_chunk"]};
    border-radius: 3px;
}}
QFrame#reviewBanner {{
    background-color: {t["review_bg"]};
    border: 1px solid {t["review_border"]};
    border-radius: 6px;
}}
QFrame#dropZone {{
    background-color: {t["surface_alt"]};
    border: 2px dashed {t["border_strong"]};
    border-radius: 8px;
}}
QFrame#dropZone:hover {{
    border-color: {accent};
}}
QLabel#dropZoneLabel {{
    background-color: transparent;
    color: {t["muted"]};
}}
QLabel#dropZoneLabelActive {{
    background-color: transparent;
    color: {t["text"]};
    font-weight: 600;
}}
QFrame#vSep {{
    background-color: {t["border"]};
    min-width: 1px;
    max-width: 1px;
    margin: 2px 4px;
}}
QFrame#hSep {{
    background-color: {t["border"]};
    min-height: 1px;
    max-height: 1px;
    margin: 4px 0px;
}}
QLabel#clusterTag {{
    background-color: transparent;
    color: {t["muted"]};
    font-size: 11px;
    font-weight: 700;
}}
QToolButton#menuBtn {{
    background-color: {t["button"]};
    border: {t["border_width"]} solid {t["border_strong"]};
    border-radius: 5px;
    padding: 5px 22px 5px 11px;
    color: {t["text"]};
    font-weight: 600;
}}
QToolButton#menuBtn:hover {{
    background-color: {t["button_hover"]};
    border-color: {accent};
}}
QToolButton#menuBtn:pressed {{
    background-color: {t["button_pressed"]};
}}
QToolButton#menuBtn::menu-indicator {{
    subcontrol-origin: padding;
    subcontrol-position: right center;
    right: 7px;
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {t["text"]};
}}
QMenu {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 6px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px 6px 12px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: {accent};
    color: {accent_fg};
}}
QMenu::separator {{
    height: 1px;
    background-color: {t["border"]};
    margin: 4px 6px;
}}
"""


def apply_theme(
    app: QApplication,
    theme_mode: str = "System (Follow OS)",
    accent_name: str = "Ocean Blue",
    custom_accent_hex: str = "#3b82f6",
) -> str:
    """Apply the Fusion style, palette, and stylesheet to app; return the resolved mode string."""
    os_is_light = detect_os_is_light(app)
    resolved_mode = resolve_theme_mode(theme_mode, os_is_light)
    accent_hex = resolve_accent_hex(accent_name, custom_accent_hex)
    app.setStyle("Fusion")
    app.setPalette(build_palette(resolved_mode, accent_hex))
    app.setStyleSheet(build_stylesheet(resolved_mode, accent_hex))
    return resolved_mode
