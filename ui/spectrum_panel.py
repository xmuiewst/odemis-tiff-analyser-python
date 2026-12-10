"""Spectrum panel with click-to-fit mode."""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core.fitting import fit_multi_peak
from .theme import PLOT_ACCENT, PLOT_RAW
from .widgets import PlotCanvas

SPECTRUM_EXPORT_OPTIONS = [
    ('none', '-- Export --'),
    ('image', 'Image...'),
    ('excel', 'Data (CSV)...'),
]


class SpectrumPanel(QWidget):
    """Point or ROI spectrum. Clicking toggles a persistent fit mode."""

    exportRequested = pyqtSignal(str)
    fitModeChanged = pyqtSignal(bool)

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self._wavelengths: np.ndarray | None = None
        self._intensities: np.ndarray | None = None
        self._raw: tuple[np.ndarray, np.ndarray] | None = None
        self._fit_mode = False
        self._max_peaks = 4
        self._caption = title

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        self.title_label = QLabel(title)
        self.title_label.setObjectName('sectionTitle')
        root.addWidget(self.title_label)

        self.canvas = PlotCanvas(self, height=240)
        self.canvas.mpl_connect('button_press_event', self._on_click)
        root.addWidget(self.canvas, 1)

        bottom = QHBoxLayout()
        from PyQt6.QtWidgets import QComboBox

        self.export_combo = QComboBox()
        for key, label in SPECTRUM_EXPORT_OPTIONS:
            self.export_combo.addItem(label, key)
        self.export_combo.activated.connect(self._on_export)
        bottom.addWidget(self.export_combo, 1)

        self.hint_label = QLabel('Click the plot to toggle fitting')
        self.hint_label.setObjectName('statusHint')
        bottom.addWidget(self.hint_label, 2)

        root.addLayout(bottom)

    def _on_export(self, _index: int) -> None:
        from PyQt6.QtWidgets import QComboBox

        combo: QComboBox = self.export_combo
        key = combo.currentData()
        index = combo.findData('none')
        if index >= 0:
            combo.setCurrentIndex(index)
        if key and key != 'none':
            self.exportRequested.emit(key)

    @property
    def fit_mode(self) -> bool:
        return self._fit_mode

    def set_max_peaks(self, count: int) -> None:
        self._max_peaks = max(1, int(count))

    def set_spectrum(self, wavelengths: np.ndarray, intensities: np.ndarray,
                     raw: tuple[np.ndarray, np.ndarray] | None = None,
                     caption: str = '') -> None:
        self._wavelengths = np.asarray(wavelengths, dtype=float)
        self._intensities = np.asarray(intensities, dtype=float)
        self._raw = raw
        if caption:
            self._caption = caption
        self._render()

    def clear_spectrum(self) -> None:
        self._wavelengths = None
        self._intensities = None
        self._raw = None
        axes = self.canvas.axes
        axes.set_title('No data', color=PLOT_ACCENT)
        self.canvas.redraw()

    def _render(self) -> None:
        if self._wavelengths is None or self._intensities is None:
            return

        axes = self.canvas.axes

        if self._fit_mode:
            self._render_fit(axes)
        else:
            if self._raw is not None:
                axes.plot(self._raw[0], self._raw[1], ':', color=PLOT_RAW,
                          linewidth=1.2, label='Raw (before processing)')
            axes.plot(self._wavelengths, self._intensities, color=PLOT_ACCENT,
                      linewidth=1.8, label='Processed' if self._raw is not None else 'Measured')
            axes.set_title(self._caption, color=PLOT_ACCENT)
            axes.legend(loc='best', fontsize=8)

        axes.set_xlabel('Wavelength (nm)')
        axes.set_ylabel('Intensity')
        axes.set_xlim(float(self._wavelengths.min()), float(self._wavelengths.max()))
        self.canvas.redraw()

    def _render_fit(self, axes) -> None:
        fit = fit_multi_peak(self._wavelengths, self._intensities, 'gaussian',
                             self._max_peaks)

        axes.plot(self._wavelengths, self._intensities, color=PLOT_ACCENT,
                  linewidth=1.8, label='Measured')

        if not fit.valid:
            axes.set_title('Fit failed for this spectrum', color='#ff8a8a')
            axes.legend(loc='best', fontsize=8)
            return

        axes.plot(self._wavelengths, fit.fitted, '--', color='#dce5ee',
                  linewidth=1.4,
                  label=f'fit ({len(fit.peaks)} peaks, R2 {fit.rsquare:.3f})')

        palette = ['#ffd166', '#06d6a0', '#ef476f', '#118ab2', '#c77dff']
        span = float(self._wavelengths.max() - self._wavelengths.min())
        top = float(self._intensities.max())
        base = float(self._intensities.min())
        height = max(top - base, 1.0)

        centres = sorted(fit.peaks, key=lambda p: p.centre)
        levels = {}
        previous = None
        level = 0
        for peak in centres:
            if previous is not None and (peak.centre - previous) < span * 0.10:
                level = (level + 1) % 3
            else:
                level = 0
            levels[peak.centre] = level
            previous = peak.centre

        for index, peak in enumerate(centres):
            colour = palette[index % len(palette)]
            sigma = peak.fwhm / (2.0 * np.sqrt(2.0 * np.log(2.0)))
            if sigma > 0:
                component = peak.amplitude * np.exp(
                    -((self._wavelengths - peak.centre) ** 2) / (2.0 * sigma ** 2)) + fit.baseline
                axes.plot(self._wavelengths, component, ':', color=colour,
                          linewidth=1.0, label=f'P{index + 1} {peak.centre:.0f} nm')

            peak_height = peak.amplitude + fit.baseline
            axes.plot([peak.centre, peak.centre], [base, peak_height], ':',
                      color=colour, linewidth=0.9)

            y_position = peak_height + height * (0.05 + 0.13 * levels.get(peak.centre, 0))
            axes.annotate(f'{peak.centre:.1f} nm\nFWHM {peak.fwhm:.1f}',
                          xy=(peak.centre, y_position),
                          fontsize=7, color=colour, ha='center', va='bottom',
                          bbox=dict(boxstyle='round,pad=0.2', facecolor='#0b1016',
                                    edgecolor=colour, alpha=0.85))

        axes.set_title(f'{len(fit.peaks)} peaks, R2 = {fit.rsquare:.4f}', color=PLOT_ACCENT)
        axes.legend(loc='upper right', fontsize=7)

    def _on_click(self, event) -> None:
        if self._wavelengths is None:
            return
        if event.inaxes is None:
            return

        self._fit_mode = not self._fit_mode
        self.hint_label.setText('Fit mode ON - click again to stop'
                                if self._fit_mode else 'Click the plot to toggle fitting')
        self.fitModeChanged.emit(self._fit_mode)
        self._render()
