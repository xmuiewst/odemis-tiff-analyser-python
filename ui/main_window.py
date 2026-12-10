"""Main window: four panels plus the shared control column."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QApplication, QComboBox, QFileDialog, QGridLayout,
                             QGroupBox, QHBoxLayout, QLabel, QMainWindow,
                             QMessageBox, QProgressDialog, QPushButton, QSlider,
                             QSplitter, QVBoxLayout, QWidget)

from core.colormaps import COLORMAP_OPTIONS, palette, visible_rgb
from core.fitting import fit_multi_peak
from core.geometry import clamp_bounds, crop_cube, line_scan_profile
from core.mappings import (FWHM_METHODS, MAPPING_MODES, OperationCancelled,
                           compute_mapping, is_band_dependent, is_fwhm_mode)
from core.processing import (DENOISE_OPTIONS, SMOOTHING_OPTIONS, apply_denoise,
                             denoise_statistics, hann_smooth)
from core.reader import OdemisError, read_odemis_tiff
from core.writer import write_cropped_tiff, write_full_odemis_tiff

from .result_dialogs import LineScanDialog, RoiAverageDialog
from .map_panel import MapPanel
from .spectrum_panel import SpectrumPanel
from .trend_dialog import TrendDialog
from .widgets import MetricLabel

DISPLAY_MODES = [
    ('clband', 'CL Band Intensity'),
    ('survey', 'SEM Survey (as acquired)'),
    ('concurrent', 'SEM Concurrent'),
    ('composited', 'Composited Preview'),
]

ANALYSIS_OPTIONS = [
    ('roiaverage', 'ROI average spectrum'),
    ('linescan', 'Line scan'),
    ('trend', 'Trend / fit panel'),
]


SLOW_MODES = {'fwhm', 'fwhm_gauss', 'fwhm_lorentz', 'fit_rsquare'}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('ODEMIS TIFF Analyser')
        self.resize(1500, 900)

        self.data = None
        self.denoised_cube = None
        self.denoise_mode = 'off'
        self.smooth_window = 1

        self.selected_pixel = (1, 1)
        self.roi_points: list[tuple[int, int]] = []
        self.total_view = 'mapping'
        self.total_mapping = 'intensity'
        self.total_fwhm = 'fwhm'
        self.total_colormap = 'parula'
        self.roi_mapping = 'intensity'
        self.roi_fwhm = 'fwhm'
        self.roi_colormap = 'parula'
        self.picking_mode = 'pixel'

        self._band_timer = QTimer(self)
        self._band_timer.setSingleShot(True)
        self._band_timer.setInterval(120)
        self._band_timer.timeout.connect(self._refresh_band_maps)

        self._build_ui()
        self._connect_signals()

    # ---------------------------------------------------------------- layout

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)

        outer = QHBoxLayout(central)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        grid_host = QWidget()
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)

        self.total_map = MapPanel('Total / Import Intensity Mapping', show_import=True)
        self.total_spectrum = SpectrumPanel('Total / Import Spectrum')
        self.roi_map = MapPanel('ROI Mapping')
        self.roi_spectrum = SpectrumPanel('ROI Spectrum')

        grid.addWidget(self.total_map, 0, 0)
        grid.addWidget(self.total_spectrum, 0, 1)
        grid.addWidget(self.roi_map, 1, 0)
        grid.addWidget(self.roi_spectrum, 1, 1)
        grid.setRowStretch(0, 1)
        grid.setRowStretch(1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        splitter.addWidget(grid_host)
        splitter.addWidget(self._build_control_column())
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)

        outer.addWidget(splitter)

        self.status_label = QLabel('Ready. Import an ODEMIS TIFF to begin.')
        self.statusBar().addWidget(self.status_label, 1)

    def _build_control_column(self) -> QWidget:
        host = QWidget()
        column = QVBoxLayout(host)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)

        display_box = QGroupBox('Visualization Options')
        display_layout = QVBoxLayout(display_box)
        display_layout.setSpacing(6)

        display_layout.addWidget(QLabel('Display Mode'))
        self.display_combo = QComboBox()
        for key, label in DISPLAY_MODES:
            self.display_combo.addItem(label, key)
        display_layout.addWidget(self.display_combo)

        display_layout.addWidget(QLabel('Smoothing'))
        self.smooth_combo = QComboBox()
        for window, label in SMOOTHING_OPTIONS:
            self.smooth_combo.addItem(label, window)
        display_layout.addWidget(self.smooth_combo)

        display_layout.addWidget(QLabel('Denoise'))
        self.denoise_combo = QComboBox()
        for key, label in DENOISE_OPTIONS:
            self.denoise_combo.addItem(label, key)
        display_layout.addWidget(self.denoise_combo)

        self.wl_min_label = QLabel('Min WL: -')
        display_layout.addWidget(self.wl_min_label)
        self.wl_min_slider = QSlider(Qt.Orientation.Horizontal)
        self.wl_min_slider.setRange(200, 800)
        self.wl_min_slider.setValue(200)
        display_layout.addWidget(self.wl_min_slider)

        self.wl_max_label = QLabel('Max WL: -')
        display_layout.addWidget(self.wl_max_label)
        self.wl_max_slider = QSlider(Qt.Orientation.Horizontal)
        self.wl_max_slider.setRange(200, 800)
        self.wl_max_slider.setValue(800)
        display_layout.addWidget(self.wl_max_slider)

        self.roi_button = QPushButton('Select ROI')
        self.roi_button.setObjectName('primaryButton')
        display_layout.addWidget(self.roi_button)

        self.roi_status = MetricLabel('ROI: not set')
        display_layout.addWidget(self.roi_status)

        display_layout.addStretch(1)
        column.addWidget(display_box)

        analysis_box = QGroupBox('Analysis')
        analysis_layout = QVBoxLayout(analysis_box)
        analysis_layout.setSpacing(6)

        self.analysis_combo = QComboBox()
        for key, label in ANALYSIS_OPTIONS:
            self.analysis_combo.addItem(label, key)
        analysis_layout.addWidget(self.analysis_combo)

        self.analysis_button = QPushButton('Open')
        analysis_layout.addWidget(self.analysis_button)

        self.export_combo = QComboBox()
        self.export_combo.addItem('Analysis report (CSV)', 'report')
        self.export_combo.addItem('Publication figure', 'figure')
        analysis_layout.addWidget(self.export_combo)

        self.export_button = QPushButton('Export')
        analysis_layout.addWidget(self.export_button)

        self.metrics_label = MetricLabel('')
        analysis_layout.addWidget(self.metrics_label)

        column.addWidget(analysis_box)
        column.addStretch(1)

        return host

    def _connect_signals(self) -> None:
        self.total_map.importRequested.connect(self._import)
        self.total_map.mappingRequested.connect(
            lambda key: self._set_mapping('total', key))
        self.total_map.fwhmChanged.connect(lambda key: self._set_mapping('total', key))
        self.total_map.colormapChanged.connect(lambda key: self._set_colormap('total', key))
        self.total_map.exportRequested.connect(lambda key: self._export('total', key))
        self.total_map.pixelClicked.connect(lambda r, c: self._pick_pixel(r, c, 'total'))
        self.total_map.roiCornerPicked.connect(lambda r, c: self._on_view_corner(r, c, 'total'))

        self.roi_map.mappingRequested.connect(lambda key: self._set_mapping('roi', key))
        self.roi_map.fwhmChanged.connect(lambda key: self._set_mapping('roi', key))
        self.roi_map.colormapChanged.connect(lambda key: self._set_colormap('roi', key))
        self.roi_map.exportRequested.connect(lambda key: self._export('roi', key))
        self.roi_map.pixelClicked.connect(lambda r, c: self._pick_pixel(r, c, 'roi'))
        self.roi_map.roiCornerPicked.connect(lambda r, c: self._on_view_corner(r, c, 'roi'))

        self.total_spectrum.exportRequested.connect(
            lambda key: self._export_spectrum('total', key))
        self.roi_spectrum.exportRequested.connect(
            lambda key: self._export_spectrum('roi', key))

        self.display_combo.activated.connect(lambda _: self._on_display_mode())
        self.smooth_combo.activated.connect(lambda _: self._on_smoothing())
        self.denoise_combo.activated.connect(lambda _: self._on_denoise())

        self.wl_min_slider.valueChanged.connect(self._on_band_slider)
        self.wl_max_slider.valueChanged.connect(self._on_band_slider)

        self.roi_button.clicked.connect(self._start_roi)
        self.analysis_button.clicked.connect(self._run_analysis)
        self.export_button.clicked.connect(self._run_export)

    # ------------------------------------------------------------- utilities

    def _status(self, text: str) -> None:
        self.status_label.setText(text)

    def _band(self) -> tuple[float, float]:
        low = float(self.wl_min_slider.value())
        high = float(self.wl_max_slider.value())
        if low >= high:
            high = low + 1.0
        return low, high

    def _working_cube(self) -> np.ndarray:
        if self.denoised_cube is not None:
            return self.denoised_cube
        return self.data.spectral_cube

    # ---------------------------------------------------------------- import

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, 'Select ODEMIS TIFF', '',
            'TIFF files (*.tif *.tiff *.ome.tiff);;All files (*)')
        if not path:
            return

        try:
            data = read_odemis_tiff(path)
        except OdemisError as error:
            QMessageBox.critical(self, 'Import failed', str(error))
            return
        except Exception as error:
            QMessageBox.critical(self, 'Import failed', f'{type(error).__name__}: {error}')
            return

        self.data = data
        self.denoised_cube = None
        self.denoise_mode = 'off'
        self.roi_points = []
        self.selected_pixel = (1, 1)
        self.total_view = 'mapping'
        self.total_mapping = 'intensity'
        self.roi_mapping = 'intensity'

        self.denoise_combo.setCurrentIndex(0)
        self.smooth_combo.setCurrentIndex(0)
        self.smooth_window = 1

        low = int(np.floor(float(data.wavelengths.min())))
        high = int(np.ceil(float(data.wavelengths.max())))
        if high <= low:
            high = low + 1
        for slider in (self.wl_min_slider, self.wl_max_slider):
            slider.blockSignals(True)
            slider.setRange(low, high)
            slider.blockSignals(False)
        self.wl_min_slider.setValue(low)
        self.wl_max_slider.setValue(high)
        self.wl_min_label.setText(f'Min WL: {low}')
        self.wl_max_label.setText(f'Max WL: {high}')

        self.total_map.view.set_roi(None)
        self.roi_map.view.set_roi(None)
        self.roi_status.setText('ROI: not set')
        self.total_map.view.clear()
        self.roi_map.view.clear()
        self.roi_spectrum.clear_spectrum()

        self._refresh_all()

        message = (f"Imported {len(data.page_names)} pages, {data.num_wavelengths} bands "
                   f"({data.wavelengths.min():.1f}-{data.wavelengths.max():.1f} nm).")
        if data.warnings:
            message += ' ' + ' '.join(data.warnings)
        message += ' Any previous ROI was cleared.'
        self._status(message)

    # -------------------------------------------------------------- refresh

    def _refresh_all(self) -> None:
        if self.data is None:
            return
        self._render_total()
        self._render_point_spectrum()
        self._render_roi()
        self._update_metrics()

    def _render_total(self) -> None:
        if self.data is None:
            return

        if self.total_view == 'raw':
            self._render_raw_total()
            return

        mode = self.total_fwhm if is_fwhm_mode(self.total_mapping) else self.total_mapping
        cube = self._working_cube()
        cropped = self._with_cube(self.data, cube)

        result = self._compute_mapping(cropped, mode, self._band())
        if result is None:
            return
        values, info = result

        self._apply_map(self.total_map, values, info, self.total_colormap, mode)
        self.total_map.set_active_mapping(self.total_mapping)
        self.total_map.set_fwhm_method(self.total_fwhm)

    def _compute_mapping(self, data, mode: str, band):
        """Run compute_mapping, showing progress for the slow per-pixel fits."""
        if mode not in SLOW_MODES:
            return compute_mapping(data, mode, band, smooth_window=self.smooth_window)

        import time

        dialog = QProgressDialog('Preparing FWHM fit...', 'Cancel', 0, 100, self)
        dialog.setWindowTitle('FWHM mapping')
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(250)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setValue(0)

        started = time.perf_counter()

        def progress(done: int, total: int) -> bool:
            dialog.setMaximum(total)
            dialog.setValue(done)
            elapsed = time.perf_counter() - started
            if done > 2:
                remaining = elapsed / done * (total - done)
                text = (f'Fitting {mode}: {done}/{total} rows\n'
                        f'{elapsed:.0f} s elapsed, about {remaining:.0f} s left')
            else:
                text = f'Fitting {mode}: {done}/{total} rows'
            dialog.setLabelText(text)
            QApplication.processEvents()
            return dialog.wasCanceled()

        try:
            return compute_mapping(data, mode, band,
                                   smooth_window=self.smooth_window,
                                   progress=progress)
        except OperationCancelled:
            self._status('FWHM mapping cancelled.')
            return None
        finally:
            dialog.close()
    def _sem_colormap(self) -> str:
        """Visible-light ramps encode wavelength, so they cannot map grayscale data.

        When the previous choice was the wavelength ramp the dropdown is moved to
        gray as well, so the control always shows what is actually drawn.
        """
        if self.total_colormap != 'visible':
            return self.total_colormap

        self.total_colormap = 'gray'
        combo = self.total_map.colormap_combo
        index = combo.findData('gray')
        if index >= 0:
            combo.blockSignals(True)
            combo.setCurrentIndex(index)
            combo.blockSignals(False)
        return 'gray'

    def _render_raw_total(self) -> None:
        layer = self.display_combo.currentData()
        if layer == 'clband':
            values = self._working_cube().astype(np.float64).sum(axis=2)
            low, high = self._band()
            caption = f'Band Intensity ({round(low)}-{round(high)} nm)'
            self._show_scalar(self.total_map, values, self.total_colormap,
                              caption, 'counts')
            return

        if layer == 'survey' and self.data.survey_map is not None:
            self._show_scalar(self.total_map, self.data.survey_map,
                              self._sem_colormap(),
                              'SEM Survey (as acquired)', 'counts')
            return

        if layer == 'concurrent' and self.data.concurrent_map is not None:
            self._show_scalar(self.total_map, self.data.concurrent_map,
                              self._sem_colormap(),
                              'SEM Concurrent', 'counts')
            return

        if layer == 'composited' and self.data.preview_image is not None:
            preview = self.data.preview_image
            if preview.ndim == 3:
                self.total_map.view.set_image(preview)
            else:
                self._show_scalar(self.total_map, preview, 'gray',
                                  'Composited Preview', '')
            self.total_map.title_label.setText('Composited Preview')
            return

        self._show_scalar(self.total_map, self._working_cube().astype(np.float64).sum(axis=2),
                          self.total_colormap, 'Layer not available in this file', 'counts')

    def _render_roi(self) -> None:
        if self.data is None or len(self.roi_points) != 2:
            self.roi_map.view.clear()
            self.roi_map.title_label.setText('ROI Mapping')
            self.roi_spectrum.clear_spectrum()
            return

        cube = self._working_cube()
        bounds = clamp_bounds(self.roi_points[0], self.roi_points[1],
                              cube.shape[0], cube.shape[1])
        if not bounds.valid:
            self.roi_map.view.clear()
            self.roi_map.title_label.setText('ROI outside image - please reselect')
            return

        sub = crop_cube(cube, bounds)
        cropped = self._with_cube(self.data, sub)
        cropped.wavelengths = self.data.wavelengths

        mode = self.roi_fwhm if is_fwhm_mode(self.roi_mapping) else self.roi_mapping
        result = self._compute_mapping(cropped, mode, self._band())
        if result is None:
            return
        values, info = result

        self._apply_map(self.roi_map, values, info, self.roi_colormap, mode)
        self.roi_map.set_active_mapping(self.roi_mapping)
        self.roi_map.set_fwhm_method(self.roi_fwhm)
        self.roi_map.view.set_roi(None)

        self._render_roi_spectrum(bounds)

    def _render_roi_spectrum(self, bounds) -> None:
        """Average over the ROI, or one pixel inside it when one is selected."""
        cube = self._working_cube()
        sub = crop_cube(cube, bounds).astype(np.float64)
        if sub.size == 0:
            return

        average = sub.mean(axis=(0, 1))

        suffix = ''
        if self.smooth_window > 1:
            suffix += f' | smoothed {self.smooth_window} pt'
        if self.denoise_mode != 'off':
            suffix += ' | denoised'

        if self.roi_selected_pixel is None:
            spectrum = average
            raw = None
            if self.data is not None and (self.smooth_window > 1 or self.denoise_mode != 'off'):
                raw_sub = self.data.spectral_cube[bounds.row_start - 1:bounds.row_end,
                                                  bounds.col_start - 1:bounds.col_end, :]
                raw = (self.data.wavelengths,
                       raw_sub.astype(np.float64).mean(axis=(0, 1)))
            caption = f'ROI Average Spectrum{suffix}'
        else:
            local_row, local_col = self.roi_selected_pixel
            local_row = max(1, min(sub.shape[0], local_row))
            local_col = max(1, min(sub.shape[1], local_col))
            self.roi_selected_pixel = (local_row, local_col)
            spectrum = sub[local_row - 1, local_col - 1, :]
            raw = None
            if self.data is not None and (self.smooth_window > 1 or self.denoise_mode != 'off'):
                raw = (self.data.wavelengths,
                       self.data.spectral_cube[bounds.row_start - 1 + local_row - 1,
                                               bounds.col_start - 1 + local_col - 1,
                                               :].astype(np.float64))
            if self.smooth_window > 1:
                spectrum = hann_smooth(spectrum, self.smooth_window)
            caption = f'ROI pixel [{local_row}, {local_col}]{suffix}'

        self.roi_spectrum.set_spectrum(self.data.wavelengths, spectrum, raw,
                                       caption=caption)

    def _render_point_spectrum(self) -> None:
        if self.data is None:
            return

        row, col = self.selected_pixel
        cube = self._working_cube()
        row = max(1, min(cube.shape[0], row))
        col = max(1, min(cube.shape[1], col))
        self.selected_pixel = (row, col)

        spectrum = cube[row - 1, col - 1, :].astype(np.float64)
        raw = None
        if self.smooth_window > 1 or self.denoise_mode != 'off':
            raw = (self.data.wavelengths,
                   self.data.spectral_cube[row - 1, col - 1, :].astype(np.float64))

        if self.smooth_window > 1:
            spectrum = hann_smooth(spectrum, self.smooth_window)

        suffix = ''
        if self.smooth_window > 1:
            suffix += f' | smoothed {self.smooth_window} pt'
        if self.denoise_mode != 'off':
            suffix += ' | denoised'

        self.total_spectrum.set_spectrum(self.data.wavelengths, spectrum, raw,
                                         caption=f'Spectrum at pixel [{row}, {col}]{suffix}')
        self.total_map.view.set_marker(row, col)

    def _with_cube(self, data, cube):
        clone = type(data)(**{**data.__dict__})
        clone.spectral_cube = cube
        return clone

    def _apply_map(self, panel: MapPanel, values: np.ndarray, info, colormap: str,
                   mode: str) -> None:
        """Render a mapping, keeping the dropdown and the drawing consistent."""
        if colormap == 'visible' and info.kind == 'peak_wl' and self.data.axis_is_wavelength:
            rgb, counts = visible_rgb(values)
            panel.view.set_image(rgb)
            caption = info.label
            if counts['uv'] or counts['ir']:
                caption += (f" | out of 380-780 nm: {counts['uv']} UV px, "
                            f"{counts['ir']} IR px")
            panel.set_caption(caption)
            self._sync_panel_colormap(panel, 'visible')
            return

        resolved = colormap
        if colormap == 'visible':
            resolved = 'turbo' if not self.data.axis_is_wavelength else 'gray'
            self._sync_panel_colormap(panel, resolved)

        self._show_scalar(panel, values, resolved, info.label, info.units)

    def _sync_panel_colormap(self, panel: MapPanel, key: str) -> None:
        """Move the dropdown without re-entering the change handler."""
        combo = panel.colormap_combo
        index = combo.findData(key)
        if index < 0:
            return
        combo.blockSignals(True)
        combo.setCurrentIndex(index)
        combo.blockSignals(False)

        if panel is self.total_map:
            self.total_colormap = key
        elif panel is self.roi_map:
            self.roi_colormap = key

    def _show_scalar(self, panel: MapPanel, values: np.ndarray, colormap: str,
                     caption: str, units: str) -> None:
        panel.view.set_image(values, colormap)
        panel.set_caption(caption)
        self._sync_panel_colormap(panel, colormap)

    # --------------------------------------------------------------- actions

    def _set_mapping(self, which: str, key: str) -> None:
        if self.data is None:
            QMessageBox.information(self, 'No data', 'Import a TIFF file first.')
            return

        if which == 'total':
            if is_fwhm_mode(key):
                self.total_fwhm = key
                self.total_mapping = key
            else:
                self.total_mapping = key
            self.total_view = 'mapping'
            self._render_total()
        else:
            if len(self.roi_points) != 2:
                QMessageBox.information(
                    self, 'No ROI',
                    'Select an ROI first (Select ROI, then two clicks on the main map).')
                return
            if is_fwhm_mode(key):
                self.roi_fwhm = key
                self.roi_mapping = key
            else:
                self.roi_mapping = key
            self._render_roi()

    def _set_colormap(self, which: str, key: str) -> None:
        if which == 'total':
            self.total_colormap = key
            if self.total_view == 'mapping':
                self._render_total()
            else:
                self._render_raw_total()
        else:
            self.roi_colormap = key
            self._render_roi()

    def _pick_pixel(self, row: int, col: int, which: str) -> None:
        """The two maps keep independent selections and independent spectra."""
        if self.data is None:
            return

        cube = self._working_cube()

        if which == 'roi':
            if len(self.roi_points) != 2:
                return
            bounds = clamp_bounds(self.roi_points[0], self.roi_points[1],
                                  cube.shape[0], cube.shape[1])
            if not bounds.valid:
                return
            row = max(1, min(bounds.rows, row))
            col = max(1, min(bounds.cols, col))

            self.roi_selected_pixel = (row, col)
            self.roi_map.view.set_marker(row, col)
            self._render_roi_spectrum(bounds)

            global_row = bounds.row_start + row - 1
            global_col = bounds.col_start + col - 1
            self._status(f'ROI pixel [{row}, {col}] -> image [{global_row}, {global_col}]')
            return

        row = max(1, min(cube.shape[0], row))
        col = max(1, min(cube.shape[1], col))
        self.selected_pixel = (row, col)
        self._render_point_spectrum()
        self._update_metrics()

    def _start_roi(self) -> None:
        if self.data is None:
            QMessageBox.information(self, 'No data', 'Import a TIFF file first.')
            return
        if self.total_view != 'mapping' and self.display_combo.currentData() != 'clband':
            self.total_view = 'mapping'
            self._render_total()
        self.roi_points = []
        self.picking_mode = 'roi'
        self.total_map.view.set_pick_mode('roi')
        self.total_map.view.set_roi(None)
        self.roi_map.view.clear()
        self.roi_spectrum.clear_spectrum()
        self.roi_status.setText('ROI: click two opposite corners on the main map')
        self._status('Select ROI: click two opposite corners on the main map.')

    def _on_view_corner(self, row: int, col: int, which: str = 'total') -> None:
        if self.picking_mode != 'linescan':
            if which == 'total':
                self._roi_corner(row, col)
            return

        if which == 'roi':
            if len(self.roi_points) != 2:
                return
            bounds = clamp_bounds(self.roi_points[0], self.roi_points[1],
                                  self._working_cube().shape[0],
                                  self._working_cube().shape[1])
            if not bounds.valid:
                return
            row = bounds.row_start + row - 1
            col = bounds.col_start + col - 1

        self._line_scan_corner(row, col)

    def _line_scan_corner(self, row: int, col: int) -> None:
        self.line_scan_points.append((row, col))
        if len(self.line_scan_points) > 2:
            self.line_scan_points = self.line_scan_points[-2:]

        if len(self.line_scan_points) == 1:
            self.total_map.view.set_pending_corner(row, col)
            self.total_map.view.set_scan_line((row, col))
            self.roi_map.view.set_scan_line(self._to_roi_point(row, col))
            self._status('Line scan: start (' + str(row) + ', ' + str(col) + '). Click the end point.')
            return

        self.picking_mode = 'pixel'
        self.total_map.view.set_pick_mode('pixel')
        self.roi_map.view.set_pick_mode('pixel')
        self.total_map.view.set_pending_corner(None, None)

        start, end = self.line_scan_points
        self.line_scan_points = []

        self.total_map.view.set_pending_corner(None, None)
        self.total_map.view.set_scan_line(start, end)
        self.roi_map.view.set_scan_line(self._to_roi_point(*start),
                                        self._to_roi_point(*end))

        try:
            profile = line_scan_profile(self.data, start, end, samples=200)
        except Exception as error:
            QMessageBox.warning(self, 'Line scan failed', str(error))
            return

        self._status('Line scan ' + str(start) + ' -> ' + str(end) +
                     ': length ' + format(profile['length'], '.1f') + ' nm')
        LineScanDialog(profile, self).exec()

    def _to_roi_point(self, row: int, col: int):
        """Image coordinates to ROI-local coordinates, or None when outside."""
        if len(self.roi_points) != 2:
            return None
        cube = self._working_cube()
        bounds = clamp_bounds(self.roi_points[0], self.roi_points[1],
                              cube.shape[0], cube.shape[1])
        if not bounds.valid:
            return None
        if not (bounds.row_start <= row <= bounds.row_end and
                bounds.col_start <= col <= bounds.col_end):
            return None
        return (row - bounds.row_start + 1, col - bounds.col_start + 1)

    def _roi_corner(self, row: int, col: int) -> None:
        self.roi_points.append((row, col))
        if len(self.roi_points) > 2:
            self.roi_points = self.roi_points[-2:]

        if len(self.roi_points) == 1:
            self.total_map.view.set_pending_corner(row, col)
            self.roi_status.setText(f'ROI: first corner ({row}, {col}) - click the opposite corner')
            self._status(f'First corner ({row}, {col}). Click the opposite corner.')
            return

        self.picking_mode = 'pixel'
        self.total_map.view.set_pick_mode('pixel')
        self.total_map.view.set_pending_corner(None, None)
        bounds = clamp_bounds(self.roi_points[0], self.roi_points[1],
                              self._working_cube().shape[0], self._working_cube().shape[1])
        if not bounds.valid:
            self.roi_status.setText('ROI: invalid, please reselect')
            return

        self.roi_selected_pixel = None
        self.roi_map.view.set_marker(None, None)
        self.roi_status.setText(f'ROI: {bounds.rows} x {bounds.cols} px')
        self.total_map.view.set_roi(bounds)
        self._render_roi()
        self._status(f'ROI set: {bounds.rows} x {bounds.cols} pixels.')

    def _on_display_mode(self) -> None:
        if self.data is None:
            return
        self.total_view = 'raw'
        self._render_raw_total()

    def _on_smoothing(self) -> None:
        window = self.smooth_combo.currentData()
        self.smooth_window = int(window) if window else 1
        if self.data is None:
            return
        self._refresh_all()
        self._status('Smoothing off' if self.smooth_window <= 1 else
                     f'Smoothing {self.smooth_window} pt applied to displayed spectra '
                     f'and to FWHM/R2 fits')

    def _on_denoise(self) -> None:
        mode = self.denoise_combo.currentData()
        if self.data is None:
            QMessageBox.information(self, 'No data', 'Import a TIFF file first.')
            return

        if mode == 'off':
            self.denoised_cube = None
            self.denoise_mode = 'off'
            self._refresh_all()
            self._status('Denoise off')
            return

        self._status('Denoising...')
        QApplication_process = None
        try:
            from PyQt6.QtWidgets import QApplication
            QApplication.processEvents()
            cube, label, explained = apply_denoise(self.data.spectral_cube, mode)
        except Exception as error:
            QMessageBox.critical(self, 'Denoise failed', str(error))
            return

        stats = denoise_statistics(self.data.spectral_cube, cube)
        self.denoised_cube = cube
        self.denoise_mode = mode
        self._refresh_all()
        self._status(
            f'Denoise {label}: mean change {stats["mean_delta"]:.2f} counts, '
            f'max {stats["max_delta"]:.0f}, {stats["changed_pct"]:.1f}% of samples altered')

    def _on_band_slider(self) -> None:
        self.wl_min_label.setText(f'Min WL: {self.wl_min_slider.value()}')
        self.wl_max_label.setText(f'Max WL: {self.wl_max_slider.value()}')
        if self.data is None:
            return

        if self.wl_min_slider.value() >= self.wl_max_slider.value():
            self.wl_max_slider.blockSignals(True)
            self.wl_max_slider.setValue(self.wl_min_slider.value() + 1)
            self.wl_max_slider.blockSignals(False)

        self._band_timer.start()

    def _refresh_band_maps(self) -> None:
        if self.data is None:
            return
        if is_band_dependent(self.total_mapping) or self.total_view == 'raw':
            if self.total_view == 'mapping' and is_band_dependent(self.total_mapping):
                self._render_total()
            elif self.total_view == 'raw' and self.display_combo.currentData() == 'clband':
                self._render_raw_total()
        if len(self.roi_points) == 2 and is_band_dependent(self.roi_mapping):
            self._render_roi()

    def _update_metrics(self) -> None:
        if self.data is None:
            return
        row, col = self.selected_pixel
        cube = self._working_cube()
        row = max(1, min(cube.shape[0], row))
        col = max(1, min(cube.shape[1], col))
        spectrum = cube[row - 1, col - 1, :].astype(np.float64)

        fit = fit_multi_peak(self.data.wavelengths, spectrum, 'gaussian', 4)
        if fit.valid and fit.peaks:
            main = max(fit.peaks, key=lambda p: p.amplitude)
            text = (f'pixel [{row}, {col}]  '
                    f'peak {main.centre:.1f} nm  FWHM {main.fwhm:.1f} nm  '
                    f'R2 {fit.rsquare:.3f}')
        else:
            peak = float(self.data.wavelengths[int(np.argmax(spectrum))])
            text = f'pixel [{row}, {col}]  raw peak {peak:.1f} nm  (fit failed)'
        self.metrics_label.setText(text)

    # ---------------------------------------------------------------- export

    def _export(self, which: str, key: str) -> None:
        if self.data is None:
            return

        if key == 'imagedata':
            self._export_image(self.total_map if which == 'total' else self.roi_map,
                               which)
            return

        cube = self._working_cube()
        bounds = clamp_bounds(self.roi_points[0], self.roi_points[1],
                              cube.shape[0], cube.shape[1]) if len(self.roi_points) == 2 \
            else clamp_bounds((1, 1), (cube.shape[0], cube.shape[1]),
                              cube.shape[0], cube.shape[1])

        if key == 'croppedtiff':
            if not bounds.valid:
                QMessageBox.warning(self, 'No ROI', 'Select an ROI first.')
                return
            sub = crop_cube(cube, bounds)
            default = self.data.fullpath.with_name(
                f'{self.data.fullpath.stem}_roi_{bounds.rows}x{bounds.cols}.tif')
            path, _ = QFileDialog.getSaveFileName(
                self, 'Save cropped ROI cube', str(default), 'TIFF files (*.tif *.tiff)')
            if not path:
                return
            try:
                summary = write_cropped_tiff(path, sub, self.data.wavelengths,
                                             self.data.pixel_size_um)
            except Exception as error:
                QMessageBox.critical(self, 'Save failed', str(error))
                return
            QMessageBox.information(
                self, 'Saved',
                f'{summary.pages} pages, {summary.size_bytes / 1024 / 1024:.2f} MB\n{path}')
            self._status(f'Cropped TIFF saved: {path}')
            return

        if key == 'odemistiff':
            default = self.data.fullpath.with_name(
                f'{self.data.fullpath.stem}_odemis.tif')
            path, _ = QFileDialog.getSaveFileName(
                self, 'Save ODEMIS-compatible OME-TIFF', str(default),
                'TIFF files (*.tif *.tiff)')
            if not path:
                return

            sub = crop_cube(cube, bounds)
            survey = None
            concurrent = None
            preview = None
            if self.roi_points and bounds.valid:
                survey = self.data.survey_map
                concurrent = self.data.concurrent_map
                preview = self.data.preview_image

            try:
                summary = write_full_odemis_tiff(
                    path, sub, self.data.wavelengths,
                    survey=survey, concurrent=concurrent, preview=preview,
                    pixel_size_um=self.data.pixel_size_um,
                    acquisition_date=self.data.acquisition_date,
                    instrument_xml=self.data.instrument_xml,
                    extra_settings=self.data.extra_settings)
            except Exception as error:
                QMessageBox.critical(self, 'Save failed', str(error))
                return
            QMessageBox.information(
                self, 'Saved',
                f'{summary.pages} pages, {summary.size_bytes / 1024 / 1024:.2f} MB\n{path}')
            self._status(f'ODEMIS OME-TIFF saved: {path}')

    def _export_image(self, panel: MapPanel, which: str) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, 'Export image',
            str(self.data.fullpath.with_name(f'{which}_map.png')),
            'PNG (*.png);;TIFF (*.tif);;PDF (*.pdf)')
        if not path:
            return
        if panel.view._pixmap is not None:
            panel.view._pixmap.save(path)
            self._status(f'Image saved: {path}')

    def _export_spectrum(self, which: str, key: str) -> None:
        if self.data is None:
            return
        panel = self.total_spectrum if which == 'total' else self.roi_spectrum
        path, _ = QFileDialog.getSaveFileName(
            self, 'Export spectrum',
            str(self.data.fullpath.with_name(f'{which}_spectrum'
                                             f'{".png" if key == "image" else ".csv"}')),
            'PNG (*.png)' if key == 'image' else 'CSV (*.csv)')
        if not path:
            return

        if key == 'image':
            panel.canvas.figure.savefig(path, dpi=300,
                                        facecolor=panel.canvas.figure.get_facecolor())
        else:
            wavelengths = panel._wavelengths
            intensities = panel._intensities
            if wavelengths is None:
                return
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write('wavelength_nm,intensity\n')
                for x, y in zip(wavelengths, intensities):
                    handle.write(f'{x:.4f},{y:.6f}\n')
        self._status(f'Spectrum saved: {path}')

    # -------------------------------------------------------------- analysis

    def _run_analysis(self) -> None:
        key = self.analysis_combo.currentData()
        if key == 'trend':
            dialog = TrendDialog(self)
            dialog.exec()
            return

        if key == 'roiaverage':
            if len(self.roi_points) != 2:
                QMessageBox.information(self, 'No ROI', 'Select an ROI first.')
                return
            cube = self._working_cube()
            bounds = clamp_bounds(self.roi_points[0], self.roi_points[1],
                                  cube.shape[0], cube.shape[1])
            if not bounds.valid:
                QMessageBox.warning(self, 'Invalid ROI', 'The ROI lies outside the image.')
                return
            sub = crop_cube(cube, bounds).astype(np.float64)
            mean_spectrum = sub.mean(axis=(0, 1))
            min_spectrum = sub.min(axis=(0, 1))
            max_spectrum = sub.max(axis=(0, 1))
            RoiAverageDialog(self.data.wavelengths, mean_spectrum,
                             min_spectrum, max_spectrum, bounds,
                             self.data.axis_label, self).exec()
            return
            cube = self._working_cube()
            bounds = clamp_bounds(self.roi_points[0], self.roi_points[1],
                                  cube.shape[0], cube.shape[1])
            sub = crop_cube(cube, bounds).astype(np.float64)
            mean_spectrum = sub.mean(axis=(0, 1))
            fit = fit_multi_peak(self.data.wavelengths, mean_spectrum, 'gaussian', 4)
            lines = [f'ROI {bounds.rows} x {bounds.cols} px',
                     f'Bands: {self.data.num_wavelengths}',
                     f'Axis: {self.data.wavelengths.min():.2f} - '
                     f'{self.data.wavelengths.max():.2f} nm']
            if fit.valid:
                lines.append(f'Fit: {len(fit.peaks)} peaks, R2 {fit.rsquare:.4f}')
                for index, peak in enumerate(fit.peaks):
                    lines.append(f'  P{index + 1}: {peak.centre:.1f} nm, '
                                 f'FWHM {peak.fwhm:.1f} nm, amp {peak.amplitude:.0f}')
            else:
                lines.append('Fit failed for this spectrum.')
            QMessageBox.information(self, 'ROI average spectrum', '\n'.join(lines))
            return

        if key == 'linescan':
            if self.data is None:
                QMessageBox.information(self, 'No data', 'Import a TIFF file first.')
                return
            self.picking_mode = 'linescan'
            self.line_scan_points = []
            self.total_map.view.set_scan_line(None)
            self.roi_map.view.set_scan_line(None)
            self.total_map.view.set_pick_mode('linescan')
            self.roi_map.view.set_pick_mode('linescan')
            self.total_map.view.set_pending_corner(None, None)
            self.roi_status.setText('Line scan: click two points on either map')
            self._status('Line scan: click the start and the end point on either map.')

    def _run_export(self) -> None:
        key = self.export_combo.currentData()
        if self.data is None:
            QMessageBox.information(self, 'No data', 'Import a TIFF file first.')
            return

        if key == 'report':
            path, _ = QFileDialog.getSaveFileName(
                self, 'Save analysis report',
                str(self.data.fullpath.with_name('analysis_report.csv')),
                'CSV (*.csv)')
            if not path:
                return
            wavelengths = self.data.wavelengths
            cube = self._working_cube()
            row, col = self.selected_pixel
            spectrum = cube[row - 1, col - 1, :].astype(np.float64)
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write('# ODEMIS TIFF Analyser report\n')
                handle.write(f'# source,{self.data.fullpath}\n')
                handle.write(f'# axis,{self.data.axis_label}\n')
                handle.write(f'# bands,{self.data.num_wavelengths}\n')
                handle.write(f'# pixel_size_um,{self.data.pixel_size_um}\n')
                handle.write('wavelength_nm,intensity\n')
                for x, y in zip(wavelengths, spectrum):
                    handle.write(f'{x:.4f},{y:.6f}\n')
            self._status(f'Report saved: {path}')
            return

        path, _ = QFileDialog.getSaveFileName(
            self, 'Save publication figure',
            str(self.data.fullpath.with_name('figure.png')),
            'PNG (*.png);;PDF (*.pdf);;TIFF (*.tif)')
        if not path:
            return
        figure = self.total_spectrum.canvas.figure
        figure.savefig(path, dpi=300, facecolor=figure.get_facecolor())
        self._status(f'Figure saved: {path}')