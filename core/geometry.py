"""ROI clamping and line-scan sampling."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class RoiBounds:
    row_start: int = 1
    row_end: int = 0
    col_start: int = 1
    col_end: int = 0
    valid: bool = False

    @property
    def rows(self) -> int:
        return max(0, self.row_end - self.row_start + 1)

    @property
    def cols(self) -> int:
        return max(0, self.col_end - self.col_start + 1)

    @property
    def pixel_count(self) -> int:
        return self.rows * self.cols


def clamp_bounds(point_a, point_b, cube_rows: int, cube_cols: int) -> RoiBounds:
    """Clamp a two-corner ROI to the image extent."""
    if point_a is None or point_b is None:
        return RoiBounds()

    row_a, col_a = int(point_a[0]), int(point_a[1])
    row_b, col_b = int(point_b[0]), int(point_b[1])

    bounds = RoiBounds(
        row_start=max(1, min(row_a, row_b)),
        row_end=max(1, min(cube_rows, max(row_a, row_b))),
        col_start=max(1, min(col_a, col_b)),
        col_end=max(1, min(cube_cols, max(col_a, col_b))),
    )

    bounds.row_start = min(bounds.row_start, cube_rows)
    bounds.col_start = min(bounds.col_start, cube_cols)
    bounds.valid = bounds.row_end >= bounds.row_start and bounds.col_end >= bounds.col_start
    return bounds


def crop_cube(cube: np.ndarray, bounds: RoiBounds) -> np.ndarray:
    if not bounds.valid:
        return np.empty((0, 0, 0), dtype=cube.dtype)
    return cube[bounds.row_start - 1:bounds.row_end,
                bounds.col_start - 1:bounds.col_end, :]


def line_scan_profile(data, start, end, samples: int = 200) -> dict:
    """Sample the cube along a straight line between two pixels."""
    row_0, col_0 = int(start[0]) - 1, int(start[1]) - 1
    row_1, col_1 = int(end[0]) - 1, int(end[1]) - 1

    rows, cols = data.spectral_cube.shape[:2]
    if not (0 <= row_0 < rows and 0 <= col_0 < cols and 0 <= row_1 < rows and 0 <= col_1 < cols):
        raise ValueError('Line endpoints lie outside the image.')

    count = max(int(samples), 2)
    row_positions = np.linspace(row_0, row_1, count)
    col_positions = np.linspace(col_0, col_1, count)

    rows_idx = np.clip(np.round(row_positions).astype(int), 0, rows - 1)
    cols_idx = np.clip(np.round(col_positions).astype(int), 0, cols - 1)

    cube = data.spectral_cube
    profiles = cube[rows_idx, cols_idx, :].astype(np.float64)

    x = np.asarray(data.wavelengths, dtype=float)
    total = profiles.sum(axis=1)
    peak_index = np.argmax(profiles, axis=1)
    peak_axis = x[peak_index]

    weight = profiles.sum(axis=1)
    with np.errstate(divide='ignore', invalid='ignore'):
        centroid = np.where(weight > 0, (profiles * x).sum(axis=1) / weight, 0.0)

    pixel_size = data.pixel_size_um if data.pixel_size_um > 0 else 0.02
    step = float(np.hypot(row_1 - row_0, col_1 - col_0)) / (count - 1) if count > 1 else 0.0
    distance_nm = np.arange(count) * step * pixel_size * 1000.0

    unit = 'nm' if data.axis_is_wavelength else 'channel'

    return {
        'distance': distance_nm,
        'profiles': profiles,
        'total': total,
        'peak_axis': peak_axis,
        'centroid': centroid,
        'axis': x,
        'axis_label': data.axis_label,
        'length': float(distance_nm[-1]) if count else 0.0,
        'unit': unit,
        'angle_units': not data.axis_is_wavelength,
    }
