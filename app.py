"""Entry point for the ODEMIS CL TIFF analyser."""

from __future__ import annotations

import sys

from PyQt6.QtWidgets import QApplication

from ui import APP_STYLESHEET, apply_dark_plot_style
from ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setOrganizationName('XMU')
    app.setApplicationName('ODEMIS TIFF Analyser')
    app.setStyle('Fusion')
    app.setStyleSheet(APP_STYLESHEET)
    apply_dark_plot_style()

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
