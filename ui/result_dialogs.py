"""Result windows: ROI average spectrum and line-scan profile."""

from __future__ import annotations

import numpy as np
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QPlainTextEdit,
                             QPushButton, QVBoxLayout)

from core.fitting import fit_multi_peak
from .theme import PLOT_ACCENT, PLOT_RAW
from .widgets import PlotCanvas


def _decode_axis_label(axis_label: str) -> tuple[str, str]:
    if 'channel' in axis_label.lower():
        return axis_label, 'Intensity'
    return axis_label, 'Intensity'


class RoiAverageDialog(QDialog):
    """ROI mean spectrum with the multi-peak fit drawn on top."""

    def __init__(self, wavelengths, mean_spectrum, min_spectrum, max_spectrum,
                 bounds, axis_label, parent=None):
        super().__init__(parent)
        self.setWindowTitle('ROI average spectrum')
        self.resize(900, 700)

        layout = QVBoxLayout(self)

        header = QLabel(f'ROI {bounds.rows} x {bounds.cols} px   |   '
                        f'{len(wavelengths)} bands')
        header.setObjectName('sectionTitle')
        layout.addWidget(header)

        self.canvas = PlotCanvas(self, height=380)
        layout.addWidget(self.canvas, 3)

        x = np.asarray(wavelengths, dtype=float)
        y = np.asarray(mean_spectrum, dtype=float)

        axes = self.canvas.axes
        axes.fill_between(x, np.asarray(min_spectrum, dtype=float),
                          np.asarray(max_spectrum, dtype=float),
                          color=PLOT_RAW, alpha=0.25, label='min-max band')
        axes.plot(x, y, color=PLOT_ACCENT, linewidth=1.8, label='ROI mean')

        fit = fit_multi_peak(x, y, 'gaussian', 4)
        lines: list[str] = [f'ROI {bounds.rows} x {bounds.cols} px',
                            f'Bands: {len(x)}',
                            f'Axis: {x.min():.2f} - {x.max():.2f}']

        if fit.valid:
            axes.plot(x, fit.fitted, '--', color='#dce5ee', linewidth=1.3,
                      label=f'fit ({len(fit.peaks)} peaks, R2 {fit.rsquare:.4f})')

            palette = ['#ffd166', '#06d6a0', '#ef476f', '#118ab2', '#c77dff']
            base = float(y.min())
            top = float(y.max())
            span_height = max(top - base, 1.0)

            ordered = sorted(fit.peaks, key=lambda p: p.centre)
            previous = None
            level = 0
            for index, peak in enumerate(ordered):
                colour = palette[index % len(palette)]
                sigma = peak.fwhm / (2.0 * np.sqrt(2.0 * np.log(2.0)))
                if sigma > 0:
                    component = peak.amplitude * np.exp(
                        -((x - peak.centre) ** 2) / (2.0 * sigma ** 2)) + fit.baseline
                    axes.plot(x, component, ':', color=colour, linewidth=1.0,
                              label=f'P{index + 1} {peak.centre:.0f} nm')

                if previous is not None and (peak.centre - previous) < (x.max() - x.min()) * 0.10:
                    level = (level + 1) % 3
                else:
                    level = 0
                previous = peak.centre

                peak_height = peak.amplitude + fit.baseline
                axes.plot([peak.centre, peak.centre], [base, peak_height], ':',
                          color=colour, linewidth=0.9)
                axes.annotate(f'{peak.centre:.1f} nm\nFWHM {peak.fwhm:.1f}',
                              xy=(peak.centre, peak_height + span_height * (0.04 + 0.12 * level)),
                              fontsize=7, color=colour, ha='center', va='bottom',
                              bbox=dict(boxstyle='round,pad=0.2', facecolor='#0b1016',
                                        edgecolor=colour, alpha=0.85))

                lines.append(f'  P{index + 1}: {peak.centre:.1f} nm, '
                             f'FWHM {peak.fwhm:.1f} nm, amp {peak.amplitude:.0f}')

            lines.insert(3, f'Fit: {len(fit.peaks)} peaks, R2 {fit.rsquare:.4f}')
            axes.set_title(f'{len(fit.peaks)} peaks, R2 = {fit.rsquare:.4f}',
                           color=PLOT_ACCENT)
        else:
            lines.insert(3, 'Fit failed for this spectrum.')
            axes.set_title('Fit failed', color='#ff8a8a')

        centroid = float(np.sum(x * y) / np.sum(y)) if np.sum(y) > 0 else float('nan')
        peak_axis = float(x[int(np.argmax(y))])
        lines.insert(2, f'Centroid: {centroid:.2f}')
        lines.insert(3, f'Peak: {peak_axis:.2f}')

        axes.set_xlabel(axis_label)
        axes.set_ylabel('Intensity')
        axes.set_xlim(float(x.min()), float(x.max()))
        axes.legend(loc='upper right', fontsize=7)
        self.canvas.redraw()

        info = QPlainTextEdit()
        info.setReadOnly(True)
        info.setPlainText('\n'.join(lines))
        info.setMinimumHeight(160)
        layout.addWidget(info, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        save = QPushButton('Save figure...')
        save.clicked.connect(self._save)
        buttons.addButton(save, QDialogButtonBox.ButtonRole.ActionRole)
        layout.addWidget(buttons)

    def _save(self) -> None:
        from PyQt6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getSaveFileName(
            self, 'Save ROI average', 'roi_average.png',
            'PNG (*.png);;PDF (*.pdf);;TIFF (*.tif)')
        if not path:
            return
        figure = self.canvas.figure
        figure.savefig(path, dpi=300, facecolor=figure.get_facecolor())


class LineScanDialog(QDialog):
    """Intensity, peak and centroid traces along a scanned line."""

    def __init__(self, profile, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Line scan')
        self.resize(980, 820)
        self._profile = profile

        layout = QVBoxLayout(self)

        header = QLabel(f"Length {profile['length']:.1f} nm   |   "
                        f"{profile['profiles'].shape[0]} samples")
        header.setObjectName('sectionTitle')
        layout.addWidget(header)

        distance = profile['distance']
        axis = profile['axis']

        trace_canvas = PlotCanvas(self, height=260)
        axes = trace_canvas.axes
        axes.plot(distance, profile['total'], color=PLOT_ACCENT, linewidth=1.6)
        axes.set_xlabel('Distance (nm)')
        axes.set_ylabel('Integrated intensity')
        axes.set_title('Intensity along the line', color=PLOT_ACCENT)
        trace_canvas.redraw()
        layout.addWidget(trace_canvas, 2)

        peak_canvas = PlotCanvas(self, height=260)
        axes2 = peak_canvas.axes
        axes2.plot(distance, profile['peak_axis'], color='#ffd166', linewidth=1.5,
                   label='peak')
        axes2.plot(distance, profile['centroid'], ':', color='#06d6a0', linewidth=1.4,
                   label='centroid')
        axes2.set_xlabel('Distance (nm)')
        axes2.set_ylabel(profile['axis_label'])
        axes2.set_title('Peak and centroid drift', color=PLOT_ACCENT)
        axes2.legend(loc='best', fontsize=8)
        peak_canvas.redraw()
        layout.addWidget(peak_canvas, 2)

        water_canvas = PlotCanvas(self, height=260)
        axes3 = water_canvas.axes
        mesh = axes3.pcolormesh(distance, axis, profile['profiles'].T,
                                shading='auto', cmap='turbo')
        axes3.set_xlabel('Distance (nm)')
        axes3.set_ylabel(profile['axis_label'])
        axes3.set_title('Spectral waterfall', color=PLOT_ACCENT)
        water_canvas.figure.colorbar(mesh, ax=axes3, label='Intensity')
        water_canvas.redraw()
        layout.addWidget(water_canvas, 3)

        self._canvases = [trace_canvas, peak_canvas, water_canvas]

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        save = QPushButton('Save figure...')
        save.clicked.connect(self._save)
        buttons.addButton(save, QDialogButtonBox.ButtonRole.ActionRole)
        layout.addWidget(buttons)

    def _save(self) -> None:
        from PyQt6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getSaveFileName(
            self, 'Save line scan', 'line_scan.png',
            'PNG (*.png);;PDF (*.pdf)')
        if not path:
            return
        figure = self._canvases[0].figure
        figure.savefig(path, dpi=300, facecolor=figure.get_facecolor())
