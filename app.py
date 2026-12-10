"""Entry point for the ODEMIS CL TIFF analyser."""

from __future__ import annotations

import sys
import traceback

from PyQt6.QtWidgets import QApplication, QMessageBox

from ui import APP_STYLESHEET, apply_dark_plot_style
from ui.main_window import MainWindow


def _install_exception_hook() -> None:
    """Report an error instead of letting PyQt abort on a slot exception."""
    def hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        detail = ''.join(traceback.format_exception(exc_type, exc_value, exc_tb))
        print(detail, file=sys.stderr)
        try:
            QMessageBox.critical(None, 'Unexpected error', detail[-1500:])
        except Exception:
            pass

    sys.excepthook = hook


def main() -> int:
    _install_exception_hook()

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
