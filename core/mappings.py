"""Per-pixel mapping quantities and FWHM algorithms."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from .fitting import nonlinear_spectrum_fit


MAPPING_MODES: list[tuple[str, str]] = [
    ('intensity', 'Intensity'),
    ('peak_wl', 'Peak WL'),
    ('peak_intensity', 'Peak Int'),
    ('centroid', 'Centroid'),
    ('band_ratio', 'Ratio'),
    ('integrated_top', 'Integ'),
    ('fit_rsquare', 'R2'),
]

FWHM_METHODS: list[tuple[str, str]] = [
    ('fwhm', 'Half-max'),
    ('fwhm_gauss', 'Gaussian'),
    ('fwhm_lorentz', 'Lorentzian'),
]

BAND_DEPENDENT_MODES = {'intensity', 'band_ratio'}


@dataclass
class MappingInfo:
    kind: str
    label: str
    units: str
    lower: float = float('nan')
    upper: float = float('nan')


def half_max_width(x: np.ndarray, y: np.ndarray) -> float:
    """FWHM from the half-maximum crossings, no line shape assumed."""
    if y.size < 3:
        return 0.0

    peak_index = int(np.argmax(y))
    peak_value = float(y[peak_index])
    floor = float(np.percentile(y, 5))
    half_level = floor + 0.5 * (peak_value - floor)

    if peak_value <= half_level:
        return 0.0

    left = peak_index
    while left > 0 and y[left] > half_level:
        left -= 1

    right = peak_index
    while right < y.size - 1 and y[right] > half_level:
        right += 1

    if left == 0 and y[0] > half_level:
        return 0.0
    if right == y.size - 1 and y[-1] > half_level:
        return 0.0

    def crossing(i0: int, i1: int) -> float:
        y0, y1 = float(y[i0]), float(y[i1])
        if y1 == y0:
            return float(x[i1])
        fraction = (half_level - y0) / (y1 - y0)
        return float(x[i0] + fraction * (x[i1] - x[i0]))

    left_cross = crossing(left, left + 1) if left + 1 < y.size else float(x[left])
    right_cross = crossing(right - 1, right) if right - 1 >= 0 else float(x[right])

    width = right_cross - left_cross
    return float(width) if np.isfinite(width) and width > 0 else 0.0


class OperationCancelled(Exception):
    """Raised when the caller cancels a long per-pixel pass."""


def _per_pixel(x: np.ndarray, cube: np.ndarray,
               compute: Callable[[np.ndarray], float],
               smooth_window: int = 1,
               progress: Callable[[int, int], bool] | None = None) -> np.ndarray:
    rows, cols, _ = cube.shape
    out = np.zeros((rows, cols), dtype=float)

    kernel = None
    if smooth_window and smooth_window > 1:
        size = int(smooth_window)
        if size % 2 == 0:
            size += 1
        kernel = np.hanning(size)
        kernel = kernel / kernel.sum()

    for i in range(rows):
        for j in range(cols):
            spectrum = cube[i, j, :].astype(np.float64)
            if kernel is not None:
                spectrum = np.convolve(spectrum, kernel, mode='same')
            out[i, j] = compute(spectrum)

        if progress is not None and progress(i + 1, rows):
            raise OperationCancelled('Mapping cancelled by user')

    return out


def compute_mapping(data, mode: str, band: tuple[float, float] | None = None,
                    ratio_bands: tuple[tuple[float, float], tuple[float, float]] | None = None,
                    smooth_window: int = 1,
                    progress: Callable[[int, int], bool] | None = None,
                    ) -> tuple[np.ndarray, MappingInfo]:
    """One mapping over the whole cube."""
    x = np.asarray(data.wavelengths, dtype=float)
    cube = data.spectral_cube

    if band is None:
        band = (float(x.min()), float(x.max()))

    low, high = float(min(band)), float(max(band))
    in_band = (x >= low) & (x <= high)
    if not in_band.any():
        in_band = np.ones_like(x, dtype=bool)

    if mode == 'intensity':
        values = cube[:, :, in_band].astype(np.float64).sum(axis=2)
        return values, MappingInfo('intensity',
                                   f'Band Intensity ({round(low)}-{round(high)} nm)', 'counts')

    if mode == 'integrated_top':
        values = cube.astype(np.float64).sum(axis=2)
        return values, MappingInfo('integrated', 'Integrated Counts (full band)', 'counts')

    if mode == 'band_ratio':
        if ratio_bands is None:
            mid = 0.5 * (low + high)
            ratio_bands = ((low, mid), (mid, high))
        (a0, a1), (b0, b1) = ratio_bands
        mask_a = (x >= a0) & (x <= a1)
        mask_b = (x >= b0) & (x <= b1)
        if not mask_a.any() or not mask_b.any():
            return np.zeros(cube.shape[:2]), MappingInfo('ratio', 'Band Ratio', 'ratio')
        sum_a = cube[:, :, mask_a].astype(np.float64).sum(axis=2)
        sum_b = cube[:, :, mask_b].astype(np.float64).sum(axis=2)
        with np.errstate(divide='ignore', invalid='ignore'):
            values = np.where(sum_b > 0, sum_a / sum_b, 0.0)
        return values, MappingInfo('ratio',
                                   f'Band Ratio {round(a0)}-{round(a1)} / {round(b0)}-{round(b1)}',
                                   'ratio')

    if mode == 'peak_wl':
        indices = np.argmax(cube, axis=2)
        values = x[indices]
        return values, MappingInfo('peak_wl', 'Peak Wavelength', 'nm',
                                   float(x.min()), float(x.max()))

    if mode == 'peak_intensity':
        values = cube.astype(np.float64).max(axis=2)
        return values, MappingInfo('peak_intensity', 'Peak Intensity', 'counts')

    if mode == 'centroid':
        weights = cube.astype(np.float64)
        total = weights.sum(axis=2)
        weighted = (weights * x).sum(axis=2)
        with np.errstate(divide='ignore', invalid='ignore'):
            values = np.where(total > 0, weighted / total, 0.0)
        return values, MappingInfo('centroid', 'Spectral Centroid', 'nm',
                                   float(x.min()), float(x.max()))

    if mode in ('fwhm', 'fwhm_gauss', 'fwhm_lorentz'):
        if mode == 'fwhm':
            values = _per_pixel(x, cube, lambda s: half_max_width(x, s),
                                smooth_window, progress)
            return values, MappingInfo('fwhm', 'FWHM (half-maximum)', 'nm')

        model = 'gaussian' if mode == 'fwhm_gauss' else 'lorentzian'

        def compute(spectrum: np.ndarray) -> float:
            fit = nonlinear_spectrum_fit(x, spectrum, model)
            return fit.fwhm if fit.valid else 0.0

        values = _per_pixel(x, cube, compute, smooth_window, progress)
        label = 'FWHM (Gaussian fit)' if model == 'gaussian' else 'FWHM (Lorentzian fit)'
        return values, MappingInfo('fwhm_fit', label, 'nm')

    if mode == 'fit_rsquare':
        def compute(spectrum: np.ndarray) -> float:
            fit = nonlinear_spectrum_fit(x, spectrum, 'gaussian')
            return fit.rsquare if fit.valid else 0.0

        values = _per_pixel(x, cube, compute, smooth_window, progress)
        return values, MappingInfo('rsquare', 'Gaussian Fit R2', '', 0.0, 1.0)

    raise ValueError(f'Unknown mapping mode: {mode}')


def is_band_dependent(mode: str) -> bool:
    return mode in BAND_DEPENDENT_MODES


def is_fwhm_mode(mode: str) -> bool:
    return mode in {'fwhm', 'fwhm_gauss', 'fwhm_lorentz'}