"""Trend and dependence fit dialog."""

from __future__ import annotations

import numpy as np
from PyQt6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QHBoxLayout,
                             QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                             QVBoxLayout)

from core.fitting import fit_multi_peak
from core.geometry import clamp_bounds, crop_cube
from core.trends import fit_by_kind

from .theme import PLOT_ACCENT
from .widgets import PlotCanvas

FIT_KINDS = [
    ('varshni', 'Varshni (E vs T)'),
    ('arrhenius', 'Arrhenius (I vs T)'),
    ('linear', 'Linear'),
    ('quadratic', 'Quadratic'),
    ('power', 'Power law'),
]


class TrendDialog(QDialog):
    def __init__(self, main_window, parent=None):
        super().__init__(parent or main_window)
        self.setWindowTitle('Trend and dependence fit')
        self.resize(860, 620)
        self.main = main_window
        self.points: list[list[float]] = []

        layout = QVBoxLayout(self)

        controls = QHBoxLayout()
        controls.addWidget(QLabel('Excitation (V or K):'))
        self.excitation = QDoubleSpinBox()
        self.excitation.setRange(0.0, 5000.0)
        self.excitation.setDecimals(2)
        self.excitation.setValue(5.0)
        controls.addWidget(self.excitation)

        self.add_button = QPushButton('Add current ROI')
        self.add_button.clicked.connect(self._add_point)
        controls.addWidget(self.add_button)

        self.fit_combo = QComboBox()
        for key, label in FIT_KINDS:
            self.fit_combo.addItem(label, key)
        controls.addWidget(self.fit_combo, 1)

        self.fit_button = QPushButton('Fit')
        self.fit_button.setObjectName('primaryButton')
        self.fit_button.clicked.connect(self._refresh)
        controls.addWidget(self.fit_button)

        self.clear_button = QPushButton('Clear')
        self.clear_button.clicked.connect(self._clear)
        controls.addWidget(self.clear_button)

        layout.addLayout(controls)

        self.canvas = PlotCanvas(self, height=320)
        layout.addWidget(self.canvas, 3)

        self.info = QPlainTextEdit()
        self.info.setReadOnly(True)
        self.info.setMinimumHeight(180)
        layout.addWidget(self.info, 2)

        self._refresh()

    def _add_point(self) -> None:
        main = self.main
        if main.data is None:
            QMessageBox.information(self, 'No data', 'Import a TIFF file first.')
            return
        if len(main.roi_points) != 2:
            QMessageBox.information(self, 'No ROI', 'Select an ROI on the main window first.')
            return

        cube = main._working_cube()
        bounds = clamp_bounds(main.roi_points[0], main.roi_points[1],
                              cube.shape[0], cube.shape[1])
        if not bounds.valid:
            QMessageBox.warning(self, 'Invalid ROI', 'The ROI lies outside the image.')
            return

        sub = crop_cube(cube, bounds).astype(np.float64)
        mean_spectrum = sub.mean(axis=(0, 1))

        fit = fit_multi_peak(main.data.wavelengths, mean_spectrum, 'gaussian', 4)
        if fit.valid and fit.peaks:
            dominant = max(fit.peaks, key=lambda p: p.amplitude)
            peak_nm = dominant.centre
            fwhm_nm = dominant.fwhm
            source = 'single/multi Gaussian fit'
        else:
            peak_nm = float(main.data.wavelengths[int(np.argmax(mean_spectrum))])
            fwhm_nm = float('nan')
            source = 'raw peak + half-max width'

        intensity = float(mean_spectrum.max())
        energy = 1239.841984 / peak_nm if peak_nm > 0 else float('nan')

        self.points.append([self.excitation.value(), peak_nm, fwhm_nm, energy,
                            intensity])
        self._refresh()
        self.info.appendPlainText(f'Added point from {source}')

    def _clear(self) -> None:
        self.points = []
        self._refresh()

    def _refresh(self) -> None:
        axes = self.canvas.axes
        lines: list[str] = [f'Points: {len(self.points)}', '']

        if not self.points:
            axes.set_title('No points yet - set an excitation and press Add current ROI',
                           color=PLOT_ACCENT)
            axes.set_xlabel('Excitation')
            axes.set_ylabel('Peak energy (eV)')
            self.canvas.redraw()
            lines.append('Measurements:')
            lines.append('  excitation | peak nm | FWHM nm | peak eV | intensity')
            self.info.setPlainText('\n'.join(lines))
            return

        array = np.asarray(self.points, dtype=float)
        x_values = array[:, 0]
        peak_nm = array[:, 1]
        fwhm_nm = array[:, 2]
        energy = array[:, 3]
        intensity = array[:, 4]

        axes.plot(x_values, energy, 'o', markersize=7, color=PLOT_ACCENT,
                  label='measured')

        kind = self.fit_combo.currentData()
        fit = fit_by_kind(x_values, energy, kind)

        if kind == 'arrhenius':
            fit = fit_by_kind(x_values, intensity, kind)

        if fit.valid:
            lines.extend(fit.detail)
            if kind in ('varshni',):
                grid = np.linspace(x_values.min(), x_values.max(), 200)
                params = fit.params
                curve = params['E0'] - params['alpha'] * grid ** 2 / (grid + params['beta'])
                axes.plot(grid, curve, '-', color='#ffd166', linewidth=1.6,
                          label='Varshni fit')
            elif kind == 'arrhenius':
                grid = np.linspace(x_values.min(), x_values.max(), 200)
                params = fit.params
                kB = 8.617333262e-5
                curve = params['I0'] / (1.0 + params['C'] * np.exp(
                    -params['Ea'] / (kB * grid)))
                axes.plot(grid, curve, '-', color='#ffd166', linewidth=1.6,
                          label='Arrhenius fit')
                axes.set_ylabel('Peak intensity (counts)')
        else:
            lines.extend(fit.detail or ['Fit failed (not enough valid points).'])

        if kind == 'arrhenius':
            axes.set_xlabel('Temperature (K)')
            if not fit.valid:
                axes.set_ylabel('Peak intensity (counts)')
        elif kind == 'varshni':
            axes.set_xlabel('Temperature (K)')
            axes.set_ylabel('Peak energy (eV)')
        else:
            axes.set_xlabel('Excitation (V or K)')
            axes.set_ylabel('Peak energy (eV)')

        axes.set_title(f'Trend fit ({len(self.points)} points)', color=PLOT_ACCENT)
        axes.legend(loc='best', fontsize=8)

        lines.append('')
        lines.append('Measurements:')
        lines.append('  excitation | peak nm | FWHM nm | peak eV | intensity')
        for row in self.points:
            lines.append(f'  {row[0]:8.4g} | {row[1]:8.2f} | {row[2]:8.2f} | '
                         f'{row[3]:8.5f} | {row[4]:.0f}')

        self.canvas.redraw()
        self.info.setPlainText('\n'.join(lines))
