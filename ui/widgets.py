"""Reusable widgets: an image view with pixel picking and a plot canvas."""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import QPointF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure

from .theme import PLOT_BACKGROUND


class ImageView(QWidget):
    """Renders an array and reports clicks in image coordinates."""

    pixelClicked = pyqtSignal(int, int)
    roiCornerPicked = pyqtSignal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._array: np.ndarray | None = None
        self._rgb = False
        self._pixmap: QPixmap | None = None
        self._marker = None
        self._roi = None
        self._roi_corners: list[tuple[int, int]] = []
        self._pick_mode = 'pixel'
        self._origin = QPointF(0, 0)
        self._scale = 1.0

        self._label = QLabel()
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setMinimumSize(260, 200)
        self._label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._label)

    def set_pick_mode(self, mode: str) -> None:
        self._pick_mode = mode

    def clear(self) -> None:
        self._array = None
        self._pixmap = None
        self._marker = None
        self._roi = None
        self._roi_corners = []
        self._label.clear()

    def set_roi(self, bounds=None) -> None:
        if bounds is None:
            self._roi = None
        else:
            self._roi = ((bounds.row_start, bounds.col_start),
                         (bounds.row_end, bounds.col_end))
        self._redraw()

    def set_marker(self, row: int, col: int) -> None:
        self._marker = (row, col)
        self._redraw()

    def set_image(self, array: np.ndarray, rgb: bool = False) -> None:
        self._array = np.asarray(array)
        self._rgb = rgb
        self._rebuild_pixmap()
        self._redraw()

    def _rebuild_pixmap(self) -> None:
        if self._array is None:
            self._pixmap = None
            return

        data = self._array
        if self._rgb:
            rgb = np.clip(data, 0, 255).astype(np.uint8)
            height, width, _ = rgb.shape
            image = QImage(rgb.data, width, height, 3 * width,
                           QImage.Format.Format_RGB888).copy()
        else:
            values = data.astype(np.float64)
            finite = values[np.isfinite(values)]
            if finite.size and finite.max() > finite.min():
                low, high = float(finite.min()), float(finite.max())
                scaled = (values - low) / (high - low) * 255.0
            else:
                scaled = np.zeros_like(values)
            gray = np.clip(scaled, 0, 255).astype(np.uint8)
            height, width = gray.shape
            image = QImage(gray.data, width, height, width,
                           QImage.Format.Format_Grayscale8).copy()

        self._pixmap = QPixmap.fromImage(image)

    def _redraw(self) -> None:
        if self._pixmap is None:
            return

        label_size = self._label.size()
        scaled = self._pixmap.scaled(label_size,
                                     Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)

        self._scale = scaled.width() / max(1, self._pixmap.width())
        self._origin = QPointF((label_size.width() - scaled.width()) / 2.0,
                               (label_size.height() - scaled.height()) / 2.0)

        canvas = QPixmap(label_size)
        canvas.fill(QColor(PLOT_BACKGROUND))

        painter = QPainter(canvas)
        painter.drawPixmap(int(self._origin.x()), int(self._origin.y()), scaled)

        if self._array is not None and not self._rgb:
            height, width = self._array.shape[:2]
            sx = scaled.width() / max(1, width)
            sy = scaled.height() / max(1, height)

            def to_screen(row: int, col: int) -> QPointF:
                return QPointF(self._origin.x() + (col - 0.5) * sx,
                               self._origin.y() + (row - 0.5) * sy)

            if self._roi is not None:
                (r0, c0), (r1, c1) = self._roi
                top_left = to_screen(min(r0, r1), min(c0, c1))
                bottom_right = to_screen(max(r0, r1) + 1, max(c0, c1) + 1)
                pen = QPen(QColor('#ffd166'))
                pen.setWidth(2)
                pen.setStyle(Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.drawRect(int(top_left.x()), int(top_left.y()),
                                 int(bottom_right.x() - top_left.x()),
                                 int(bottom_right.y() - top_left.y()))

            if self._marker is not None:
                row, col = self._marker
                centre = to_screen(row, col)
                pen = QPen(QColor('#ff5c5c'))
                pen.setWidth(2)
                painter.setPen(pen)
                painter.drawRect(int(centre.x() - sx / 2), int(centre.y() - sy / 2),
                                 max(2, int(sx)), max(2, int(sy)))

        painter.end()
        self._label.setPixmap(canvas)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._pixmap is None or event.button() != Qt.MouseButton.LeftButton:
            return

        position = event.position()
        if self._scale <= 0:
            return

        col = int((position.x() - self._origin.x()) / self._scale) + 1
        row = int((position.y() - self._origin.y()) / self._scale) + 1

        height, width = self._pixmap.height(), self._pixmap.width()
        if not (1 <= row <= height and 1 <= col <= width):
            return

        if self._pick_mode == 'roi':
            self._roi_corners.append((row, col))
            if len(self._roi_corners) > 2:
                self._roi_corners = self._roi_corners[-2:]
            self.roiCornerPicked.emit(row, col)
        else:
            self.pixelClicked.emit(row, col)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._redraw()


class PlotCanvas(FigureCanvasQTAgg):
    """Matplotlib canvas styled for the dark theme."""

    def __init__(self, parent=None, height: int = 240):
        self._figure = Figure(figsize=(5, 3), dpi=100, facecolor=PLOT_BACKGROUND)
        super().__init__(self._figure)
        self.setParent(parent)
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    @property
    def axes(self):
        self._figure.clear()
        return self._figure.add_subplot(111)

    def redraw(self) -> None:
        self._figure.tight_layout()
        self.draw_idle()


class MetricLabel(QLabel):
    """Small metric readout used in the side panel."""

    def __init__(self, text: str = '', parent=None):
        super().__init__(text, parent)
        self.setObjectName('statusHint')
        self.setWordWrap(True)