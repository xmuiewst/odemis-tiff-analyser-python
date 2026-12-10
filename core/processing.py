"""Smoothing and denoising applied to a working copy of the cube."""

from __future__ import annotations

import numpy as np
from scipy.signal import savgol_filter


DENOISE_OPTIONS: list[tuple[str, str]] = [
    ('off', 'Off'),
    ('sg11', 'Savitzky-Golay 11 pt'),
    ('sg21', 'Savitzky-Golay 21 pt'),
    ('pca4', 'PCA 4 components'),
    ('pca8', 'PCA 8 components'),
    ('pca16', 'PCA 16 components'),
]

SMOOTHING_OPTIONS: list[tuple[int, str]] = [
    (1, 'None'),
    (5, '5 pt'),
    (9, '9 pt'),
    (15, '15 pt'),
    (25, '25 pt'),
]


def hann_kernel(window: int) -> np.ndarray | None:
    """Normalised Hann kernel, or None when no smoothing is requested."""
    if not window or window <= 1:
        return None
    size = int(window)
    if size % 2 == 0:
        size += 1
    kernel = np.hanning(size)
    total = kernel.sum()
    if total <= 0:
        return None
    return kernel / total


def hann_smooth(values: np.ndarray, window: int) -> np.ndarray:
    kernel = hann_kernel(window)
    array = np.asarray(values, dtype=float)
    if kernel is None or array.size < kernel.size:
        return array
    return np.convolve(array, kernel, mode='same')


def savitzky_golay(values: np.ndarray, window: int = 11, order: int = 3) -> np.ndarray:
    array = np.asarray(values, dtype=float).ravel()
    size = int(window)
    if size % 2 == 0:
        size += 1
    if size <= order:
        return array.copy()
    if size >= array.size:
        size = array.size - 1 if array.size % 2 == 0 else array.size
        if size <= order:
            return array.copy()
    try:
        return savgol_filter(array, size, order, mode='interp')
    except Exception:
        return array.copy()


def pca_denoise(cube: np.ndarray, components: int) -> tuple[np.ndarray, np.ndarray]:
    """Reconstruct the cube from its leading principal components across the axis."""
    rows, cols, bands = cube.shape
    matrix = cube.reshape(rows * cols, bands).astype(np.float64)

    mean = matrix.mean(axis=0, keepdims=True)
    centred = matrix - mean

    keep = max(1, min(int(components), min(centred.shape)))

    u, s, vt = np.linalg.svd(centred, full_matrices=False)
    reconstruction = (u[:, :keep] * s[:keep]) @ vt[:keep, :] + mean

    variance = s ** 2
    total_variance = variance.sum()
    explained = variance[:keep] / total_variance if total_variance > 0 else np.zeros(keep)

    clipped = np.clip(reconstruction, 0, np.iinfo(np.uint16).max)
    return clipped.reshape(rows, cols, bands).astype(np.uint16), explained


def apply_denoise(cube: np.ndarray, mode: str) -> tuple[np.ndarray, str, np.ndarray | None]:
    """Return the denoised cube, a label and PCA explained variance when relevant."""
    if mode == 'off':
        return cube.copy(), 'Off', None

    if mode in ('sg11', 'sg21'):
        window = 11 if mode == 'sg11' else 21
        rows, cols, bands = cube.shape
        out = np.empty_like(cube)
        for i in range(rows):
            for j in range(cols):
                out[i, j, :] = np.clip(
                    savitzky_golay(cube[i, j, :], window, 3), 0,
                    np.iinfo(np.uint16).max).astype(np.uint16)
        return out, f'Savitzky-Golay {window} pt', None

    components = 8
    if mode == 'pca4':
        components = 4
    elif mode == 'pca16':
        components = 16

    denoised, explained = pca_denoise(cube, components)
    label = f'PCA {components} comp ({100.0 * explained.sum():.2f}% var)'
    return denoised, label, explained


def denoise_statistics(original: np.ndarray, processed: np.ndarray) -> dict[str, float]:
    delta = np.abs(processed.astype(np.float64) - original.astype(np.float64))
    return {
        'mean_delta': float(delta.mean()),
        'max_delta': float(delta.max()),
        'changed_pct': float(100.0 * np.mean(delta > 0)),
    }
