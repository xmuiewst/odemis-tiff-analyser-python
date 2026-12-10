"""Visible-light wavelength colormap plus the standard alternatives."""

from __future__ import annotations

import numpy as np

VISIBLE_LOW = 380.0
VISIBLE_HIGH = 780.0

UV_FLOOR = 250.0
IR_CEILING = 1100.0


COLORMAP_OPTIONS: list[tuple[str, str]] = [
    ('visible', 'Visible (380-780)'),
    ('parula', 'Parula'),
    ('turbo', 'Turbo'),
    ('jet', 'Jet'),
    ('hsv', 'HSV'),
    ('gray', 'Gray'),
    ('hot', 'Hot'),
    ('bone', 'Bone'),
]


def wavelength_to_rgb(nm: np.ndarray) -> np.ndarray:
    """Physically based wavelength to RGB, clamped to the visible window."""
    x = np.clip(np.asarray(nm, dtype=float), VISIBLE_LOW, VISIBLE_HIGH)
    r = np.zeros_like(x)
    g = np.zeros_like(x)
    b = np.zeros_like(x)

    mask = (x >= 380) & (x < 440)
    r[mask] = -(x[mask] - 440) / 60.0
    b[mask] = 1.0

    mask = (x >= 440) & (x < 490)
    g[mask] = (x[mask] - 440) / 50.0
    b[mask] = 1.0

    mask = (x >= 490) & (x < 510)
    g[mask] = 1.0
    b[mask] = -(x[mask] - 510) / 20.0

    mask = (x >= 510) & (x < 580)
    r[mask] = (x[mask] - 510) / 70.0
    g[mask] = 1.0

    mask = (x >= 580) & (x < 645)
    r[mask] = 1.0
    g[mask] = -(x[mask] - 645) / 65.0

    mask = (x >= 645) & (x <= 780)
    r[mask] = 1.0

    return np.clip(np.stack([r, g, b], axis=-1), 0.0, 1.0)


def visible_rgb(values: np.ndarray) -> tuple[np.ndarray, dict[str, int]]:
    """Map wavelengths to RGB with a UV and an IR end band."""
    data = np.asarray(values, dtype=float)
    rgb = np.zeros(data.shape + (3,), dtype=float)

    inside = (data >= VISIBLE_LOW) & (data <= VISIBLE_HIGH)
    if inside.any():
        rgb[inside] = wavelength_to_rgb(data[inside])

    below = data < VISIBLE_LOW
    uv_count = int(below.sum())
    if below.any():
        low = max(float(data[below].min()), UV_FLOOR)
        span = max(VISIBLE_LOW - low, 1e-6)
        ramp = np.clip((data[below] - low) / span, 0.0, 1.0)
        rgb[below] = np.stack([ramp, np.zeros_like(ramp), ramp], axis=-1)

    above = data > VISIBLE_HIGH
    ir_count = int(above.sum())
    if above.any():
        high = min(float(data[above].max()), IR_CEILING)
        span = max(high - VISIBLE_HIGH, 1e-6)
        ramp = np.clip((data[above] - VISIBLE_HIGH) / span, 0.0, 1.0)
        rgb[above] = np.stack([0.35 + 0.45 * ramp, 0.10 * ramp, 0.15 * ramp], axis=-1)

    return np.clip(rgb * 255.0, 0, 255).astype(np.uint8), {'uv': uv_count, 'ir': ir_count}


def visible_lookup(levels: int = 256) -> np.ndarray:
    """Colour bar ramp including both end bands, for reference or export."""
    uv = np.linspace(0.0, 1.0, 16)
    uv_band = np.stack([uv, np.zeros_like(uv), uv], axis=-1)
    visible = wavelength_to_rgb(np.linspace(VISIBLE_LOW, VISIBLE_HIGH, levels))
    ir = np.linspace(0.0, 1.0, 16)
    ir_band = np.stack([0.35 + 0.45 * ir, 0.10 * ir, 0.15 * ir], axis=-1)
    return np.vstack([uv_band, visible, ir_band])


def palette(name: str, levels: int = 256) -> np.ndarray:
    """Standard matplotlib colormap by name."""
    from matplotlib import colormaps as mpl_colormaps

    mapping = {
        'turbo': 'turbo',
        'jet': 'jet',
        'hsv': 'hsv',
        'gray': 'gray',
        'hot': 'hot',
        'bone': 'bone',
        'parula': 'viridis',
    }

    key = mapping.get(name.lower(), 'viridis')
    try:
        cmap = mpl_colormaps[key]
    except KeyError:
        cmap = mpl_colormaps['viridis']

    return cmap(np.linspace(0.0, 1.0, levels))[:, :3]
