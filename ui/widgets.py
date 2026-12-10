"""Reusable widgets: an image view with pixel picking and a plot canvas."""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import QPointF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure

from .theme import PLOT_BACKGROUND


def render_scalar(values: np.ndarray, colormap: str = 'gray') -> np.ndarray:
    """Map a scalar array through a colormap, returning uint8 RGB."""
    from matplotlib import colormaps as mpl_colormaps

    data = np.asarray(values, dtype=float)
    finite = data[np.isfinite(data)]

    if finite.size == 0:
        return np.zeros(data.shape + (3,), dtype=np.uint8)

    low = float(finite.min())
    high = float(finite.max())
    if high > low:
        normalised = np.clip((data - low) / (high - low), 0.0, 1.0)
    else:
        normalised = np.zeros_like(data)

    normalised = np.nan_to_num(normalised, nan=0.0)

    key = 'viridis' if colormap == 'parula' else colormap
    try:
        cmap = mpl_colormaps[key]
    except KeyError:
        cmap = mpl_colormaps['gray']

    rgba = cmap(normalised)
    return (rgba[..., :3] * 255.0).astype(np.uint8)


def _short(value: float) -> str:
    """Compact axis label for the colour bar."""
    magnitude = abs(value)
    if magnitude >= 1e6:
        return f'{value / 1e6:.2f}M'
    if magnitude >= 1e3:
        return f'{value / 1e3:.1f}k'
    if magnitude >= 100:
        return f'{value:.0f}'
    if magnitude >= 1:
        return f'{value:.2f}'
    return f'{value:.3g}'


class ImageView(QWidget):
    """Renders an array with a colormap and reports clicks in image coordinates."""

    pixelClicked = pyqtSignal(int, int)
    roiCornerPicked = pyqtSignal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pixmap: QPixmap | None = None
        self._shape = (0, 0)
        self._marker = None
        self._roi = None
        self._pending_corner = None
        self._pick_mode = 'pixel'
        self._origin = QPointF(0, 0)
        self._scale = 1.0
        self._vmin = 0.0
        self._vmax = 1.0
        self._colormap = 'gray'
        self._show_bar = True
        self._scan_line = None

        self._label = QLabel()
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setMinimumSize(220, 180)
        self._label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._label)

    def set_pick_mode(self, mode: str) -> None:
        self._pick_mode = mode

    def clear(self) -> None:
        self._pixmap = None
        self._shape = (0, 0)
        self._marker = None
        self._roi = None
        self._pending_corner = None
        self._scan_line = None
        self._label.clear()

    def set_roi(self, bounds) -> None:
        """Draw an ROI rectangle; accepts RoiBounds or a flat tuple."""
        if bounds is None:
            self._roi = None
        elif hasattr(bounds, 'row_start'):
            self._roi = ((bounds.row_start, bounds.col_start),
                         (bounds.row_end, bounds.col_end))
        else:
            self._roi = ((bounds[0], bounds[1]), (bounds[2], bounds[3]))
        self._redraw()

    def set_pending_corner(self, row: int | None, col: int | None) -> None:
        self._pending_corner = None if row is None else (row, col)
        self._redraw()

    def set_scan_line(self, start=None, end=None) -> None:
        """Show the line-scan path; pass None to clear it."""
        if start is None:
            self._scan_line = None
        elif end is None:
            self._scan_line = (start, start)
        else:
            self._scan_line = (start, end)
        self._redraw()

    def set_marker(self, row: int | None, col: int | None) -> None:
        self._marker = None if row is None else (row, col)
        self._redraw()

    def image_shape(self) -> tuple[int, int]:
        return self._shape

    def set_image(self, array: np.ndarray, colormap: str = 'gray') -> None:
        """Accepts an RGB array or a scalar array plus a colormap name."""
        data = np.asarray(array)

        if data.ndim == 3 and data.shape[2] == 3:
            rgb = np.clip(data, 0, 255).astype(np.uint8)
            self._show_bar = False
        elif data.ndim == 2:
            rgb = render_scalar(data, colormap)
            finite = data[np.isfinite(data)]
            if finite.size:
                self._vmin = float(finite.min())
                self._vmax = float(finite.max())
            self._colormap = colormap
            self._show_bar = True
        else:
            return

        height, width = rgb.shape[:2]
        self._shape = (height, width)

        rgb = np.ascontiguousarray(rgb)
        image = QImage(rgb.data, width, height, 3 * width,
                       QImage.Format.Format_RGB888).copy()
        self._pixmap = QPixmap.fromImage(image)
        self._redraw()

    def _redraw(self) -> None:
        if self._pixmap is None:
            return

        label_size = self._label.size()
        if label_size.width() < 4 or label_size.height() < 4:
            return

        bar_width = 58 if self._show_bar else 0
        usable = label_size
        if bar_width:
            usable = QSize(max(4, label_size.width() - bar_width),
                           label_size.height())

        scaled = self._pixmap.scaled(usable,
                                     Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)

        self._scale = scaled.width() / max(1, self._pixmap.width())
        self._origin = QPointF((usable.width() - scaled.width()) / 2.0,
                               (usable.height() - scaled.height()) / 2.0)

        canvas = QPixmap(label_size)
        canvas.fill(QColor(PLOT_BACKGROUND))

        painter = QPainter(canvas)
        painter.drawPixmap(int(self._origin.x()), int(self._origin.y()), scaled)

        sx = scaled.width() / max(1, self._shape[1])
        sy = scaled.height() / max(1, self._shape[0])

        def to_screen(row: float, col: float) -> QPointF:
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

        if self._pending_corner is not None:
            row, col = self._pending_corner
            centre = to_screen(row, col)
            pen = QPen(QColor('#8be9fd'))
            pen.setWidth(2)
            painter.setPen(pen)
            painter.drawEllipse(int(centre.x() - 5), int(centre.y() - 5), 10, 10)

        if self._scan_line is not None:
            start, end = self._scan_line
            p0 = to_screen(start[0], start[1])
            p1 = to_screen(end[0], end[1])

            if start != end:
                pen = QPen(QColor('#8be9fd'))
                pen.setWidth(2)
                pen.setStyle(Qt.PenStyle.SolidLine)
                painter.setPen(pen)
                painter.drawLine(int(p0.x()), int(p0.y()), int(p1.x()), int(p1.y()))

            pen = QPen(QColor('#8be9fd'))
            pen.setWidth(2)
            painter.setPen(pen)
            for point in {start, end}:
                centre = to_screen(point[0], point[1])
                painter.drawEllipse(int(centre.x() - 5), int(centre.y() - 5), 10, 10)

        if self._marker is not None:
            row, col = self._marker
            centre = to_screen(row, col)
            pen = QPen(QColor('#ff5c5c'))
            pen.setWidth(2)
            painter.setPen(pen)
            painter.drawRect(int(centre.x() - sx / 2), int(centre.y() - sy / 2),
                             max(3, int(sx)), max(3, int(sy)))

        if self._show_bar and scaled.height() > 30:
            bar_x = int(self._origin.x() + scaled.width() + 12)
            bar_top = int(self._origin.y())
            bar_height = int(scaled.height())
            bar_w = 14

            gradient = self._bar_brush(bar_w, bar_height)
            painter.fillRect(bar_x, bar_top, bar_w, bar_height, gradient)

            pen = QPen(QColor('#3a4a5c'))
            pen.setWidth(1)
            painter.setPen(pen)
            painter.drawRect(bar_x, bar_top, bar_w, bar_height)

            painter.setPen(QColor('#aab8c8'))
            painter.drawText(bar_x + bar_w + 4, bar_top + 9,
                             _short(self._vmax))
            painter.drawText(bar_x + bar_w + 4, bar_top + bar_height,
                             _short(self._vmin))

        painter.end()
        self._label.setPixmap(canvas)

    def _bar_brush(self, width: int, height: int):
        """Vertical gradient matching the current colormap."""
        from matplotlib import colormaps as mpl_colormaps
        from PyQt6.QtGui import QLinearGradient

        key = 'viridis' if self._colormap == 'parula' else self._colormap
        try:
            cmap = mpl_colormaps[key]
        except KeyError:
            cmap = mpl_colormaps['gray']

        gradient = QLinearGradient(0, 0, 0, height)
        for step in range(11):
            t = step / 10.0
            r, g, b, _ = cmap(t)
            gradient.setColorAt(1.0 - t, QColor(int(r * 255), int(g * 255), int(b * 255)))
        return gradient

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._pixmap is None or event.button() != Qt.MouseButton.LeftButton:
            return

        position = event.position()
        if self._scale <= 0:
            return

        col = int((position.x() - self._origin.x()) / self._scale) + 1
        row = int((position.y() - self._origin.y()) / self._scale) + 1

        rows, cols = self._shape
        if not (1 <= row <= rows and 1 <= col <= cols):
            return

        if self._pick_mode == 'roi':
            self.roiCornerPicked.emit(row, col)
        elif self._pick_mode == 'linescan':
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