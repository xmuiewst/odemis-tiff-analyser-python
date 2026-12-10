"""Dark theme shared with the reference acquisition app."""

from __future__ import annotations

APP_STYLESHEET = r"""
QMainWindow, QWidget {
    background: #0f141b;
    color: #dce5ee;
    font-family: "Segoe UI", "Microsoft YaHei UI", "Noto Sans", sans-serif;
    font-size: 10pt;
}
QToolBar {
    background: #151c25;
    border: 0;
    border-bottom: 1px solid #273241;
    spacing: 8px;
    padding: 7px;
}
QToolButton, QPushButton {
    background: #202a36;
    border: 1px solid #344253;
    border-radius: 6px;
    padding: 6px 10px;
    color: #e8eef5;
}
QToolButton:hover, QPushButton:hover { background: #293647; }
QToolButton:pressed, QPushButton:pressed { background: #18212c; }
QPushButton#primaryButton {
    background: #2e7dff;
    border-color: #2e7dff;
    font-weight: 600;
}
QPushButton#dangerButton {
    background: #7f2e38;
    border-color: #a44450;
}
QPushButton:disabled { color: #687483; background: #171d25; border-color: #252e39; }
QGroupBox {
    border: 1px solid #273241;
    border-radius: 8px;
    margin-top: 11px;
    padding: 12px 9px 9px 9px;
    font-weight: 600;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; color: #9fb4ca; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #121922;
    border: 1px solid #334052;
    border-radius: 5px;
    padding: 4px 6px;
    selection-background-color: #2e7dff;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border-color: #4c8dff; }
QComboBox QAbstractItemView {
    background: #121922;
    border: 1px solid #334052;
    selection-background-color: #2e7dff;
}
QTabWidget::pane { border: 1px solid #273241; border-radius: 7px; top: -1px; }
QTabBar::tab { background: #151c25; padding: 8px 15px; border: 1px solid #273241; }
QTabBar::tab:selected { background: #202a36; color: white; border-bottom: 2px solid #4c8dff; }
QProgressBar { border: 1px solid #344253; border-radius: 5px; text-align: center; background: #121922; }
QProgressBar::chunk { background: #2e7dff; border-radius: 4px; }
QPlainTextEdit, QTextEdit { background: #0b1016; border: 1px solid #273241; border-radius: 6px; font-family: Consolas, monospace; }
QStatusBar { background: #111821; border-top: 1px solid #273241; }
QSplitter::handle { background: #1b2430; }
QScrollArea { border: 0; }
QSlider::groove:horizontal { height: 4px; background: #273241; border-radius: 2px; }
QSlider::handle:horizontal {
    background: #2e7dff; width: 14px; margin: -6px 0; border-radius: 7px;
}
QSlider::sub-page:horizontal { background: #2e7dff; border-radius: 2px; }
QLabel#muted { color: #8190a0; }
QLabel#sectionTitle { font-size: 12pt; font-weight: 700; color: #f0f5fa; }
QLabel#bigMetric { font-size: 14pt; font-weight: 700; color: #f0f5fa; }
QLabel#statusHint { color: #9fb4ca; }
QFrame#card { background: #151c25; border: 1px solid #273241; border-radius: 8px; }
QCheckBox { spacing: 6px; }
QCheckBox::indicator { width: 14px; height: 14px; border-radius: 3px; border: 1px solid #344253; background: #121922; }
QCheckBox::indicator:checked { background: #2e7dff; border-color: #2e7dff; }
"""


PLOT_BACKGROUND = '#121922'
PLOT_FOREGROUND = '#dce5ee'
PLOT_GRID = '#273241'
PLOT_ACCENT = '#4c8dff'
PLOT_RAW = '#8c98a6'


def apply_dark_plot_style() -> None:
    """Make matplotlib blend into the dark theme."""
    import matplotlib

    matplotlib.rcParams.update({
        'figure.facecolor': PLOT_BACKGROUND,
        'axes.facecolor': PLOT_BACKGROUND,
        'savefig.facecolor': PLOT_BACKGROUND,
        'axes.edgecolor': PLOT_GRID,
        'axes.labelcolor': PLOT_FOREGROUND,
        'axes.titlecolor': PLOT_FOREGROUND,
        'xtick.color': PLOT_FOREGROUND,
        'ytick.color': PLOT_FOREGROUND,
        'text.color': PLOT_FOREGROUND,
        'grid.color': PLOT_GRID,
        'legend.facecolor': '#151c25',
        'legend.edgecolor': PLOT_GRID,
        'axes.grid': True,
        'grid.alpha': 0.45,
    })