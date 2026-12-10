"""Single-peak and multi-peak spectral fitting.

Separable least squares: for fixed centres and widths the amplitudes and the
constant baseline come from the normal equations, so only shape parameters are
searched. Peaks are seeded by matching pursuit on the residual, then all centres
and widths are refined by coordinate descent on a shrinking grid. Everything is
numpy, which keeps per-pixel cost low and avoids an optimiser call per pixel.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

MIN_RSQUARE = 0.4
MAX_WIDTH_FRACTION = 0.5


@dataclass
class PeakFit:
    centre: float = float('nan')
    fwhm: float = float('nan')
    amplitude: float = float('nan')
    baseline: float = float('nan')
    rsquare: float = float('nan')
    valid: bool = False


@dataclass
class MultiPeakFit:
    peaks: list[PeakFit] = field(default_factory=list)
    baseline: float = 0.0
    fitted: np.ndarray = field(default_factory=lambda: np.array([]))
    rsquare: float = float('nan')
    valid: bool = False


def _gaussian(x: np.ndarray, centre: float, fwhm: float) -> np.ndarray:
    sigma = max(fwhm, 1e-9) / (2.0 * np.sqrt(2.0 * np.log(2.0)))
    return np.exp(-((x - centre) ** 2) / (2.0 * sigma ** 2))


def _lorentzian(x: np.ndarray, centre: float, fwhm: float) -> np.ndarray:
    half = max(fwhm, 1e-9) / 2.0
    return 1.0 / (1.0 + ((x - centre) / half) ** 2)


def _shape(model: str):
    return _lorentzian if model == 'lorentzian' else _gaussian


def _solve_closed_form(basis: np.ndarray, y: np.ndarray) -> tuple[float, float, float]:
    count = float(y.size)
    aa = float(basis @ basis)
    ab = float(basis.sum())
    ay = float(basis @ y)
    by = float(y.sum())
    yy = float(y @ y)

    det = aa * count - ab * ab
    if abs(det) < 1e-12:
        return 0.0, float(y.mean()), yy

    amplitude = (ay * count - by * ab) / det
    baseline = (aa * by - ab * ay) / det
    residual = yy - amplitude * ay - baseline * by
    return amplitude, baseline, max(residual, 0.0)


def _rss_for(x, y, shape, centres, widths) -> tuple[float, np.ndarray | None]:
    count = len(centres)
    basis = np.empty((x.size, count), dtype=float)
    for k in range(count):
        basis[:, k] = shape(x, centres[k], widths[k])

    design = np.column_stack([basis, np.ones_like(y)])
    try:
        gram = design.T @ design
        rhs = design.T @ y
        coeffs = np.linalg.solve(gram, rhs)
    except np.linalg.LinAlgError:
        try:
            coeffs = np.linalg.lstsq(design, y, rcond=None)[0]
        except np.linalg.LinAlgError:
            return float('inf'), None

    fitted = design @ coeffs
    residual = float(np.sum((fitted - y) ** 2))
    return residual, coeffs


def _initial_width(x: np.ndarray, y: np.ndarray, span: float, nearest: int) -> float:
    local_peak = float(y[nearest])
    local_floor = float(np.percentile(y, 5))
    half = local_floor + 0.5 * (local_peak - local_floor)
    above = np.where(y >= half)[0]
    if above.size >= 2 and above[-1] > above[0]:
        width = float(x[above[-1]] - x[above[0]])
    else:
        width = span * 0.08
    step = span / max(1, x.size - 1)
    return max(width, step * 2.0)


def nonlinear_spectrum_fit(x: np.ndarray, y: np.ndarray, model: str = 'gaussian') -> PeakFit:
    """One peak: centre and width searched, amplitude and baseline analytic."""
    fit = PeakFit()

    x = np.asarray(x, dtype=float).ravel()
    y = np.asarray(y, dtype=float).ravel()
    if x.size != y.size or x.size < 8:
        return fit

    span = float(x.max() - x.min())
    if span <= 0:
        return fit

    shape = _shape(model)
    min_width = span / max(1, x.size)
    max_width = span * MAX_WIDTH_FRACTION

    centre = float(x[int(np.argmax(y))])
    width = min(max(_initial_width(x, y, span, int(np.argmax(y))), min_width), max_width)

    best_residual = float(np.sum((y - y.mean()) ** 2))
    amplitude = 0.0
    baseline = float(y.mean())

    centre_step = span * 0.08
    width_step = width * 0.35

    for _ in range(14):
        improved = False

        for delta_c in (-centre_step, 0.0, centre_step):
            candidate_centre = float(np.clip(centre + delta_c, x.min(), x.max()))
            for delta_w in (-width_step, 0.0, width_step):
                candidate_width = float(np.clip(width + delta_w, min_width, max_width))
                basis = shape(x, candidate_centre, candidate_width)
                amp, base, residual = _solve_closed_form(basis, y)
                if residual < best_residual - 1e-12:
                    best_residual = residual
                    amplitude, baseline = amp, base
                    centre = candidate_centre
                    width = candidate_width
                    improved = True

        if not improved:
            centre_step *= 0.5
            width_step *= 0.5
            if centre_step < span * 1e-5 and width_step < min_width * 1e-3:
                break

    if not np.isfinite(centre) or not np.isfinite(width):
        return fit
    if width >= max_width or amplitude <= 0:
        return fit

    total = float(np.sum((y - y.mean()) ** 2))
    rsquare = 1.0 - best_residual / total if total > 0 else float('nan')
    if not np.isfinite(rsquare) or rsquare < MIN_RSQUARE:
        return fit

    fit.centre = centre
    fit.fwhm = width
    fit.amplitude = amplitude
    fit.baseline = baseline
    fit.rsquare = rsquare
    fit.valid = True
    return fit


def _smooth(y: np.ndarray, window: int) -> np.ndarray:
    if window < 3:
        return y
    size = int(window)
    if size % 2 == 0:
        size += 1
    if size >= y.size:
        return y
    kernel = np.hanning(size)
    kernel = kernel / kernel.sum()
    return np.convolve(y, kernel, mode='same')


def _matching_pursuit(x, y, shape, count, min_width, max_width):
    """Seed centres on the residual so overlapping peaks keep sane widths."""
    residual = y.astype(float).copy()
    centres: list[float] = []
    widths: list[float] = []

    span = float(x.max() - x.min())
    excluded = span * 0.03

    for _ in range(count):
        index = int(np.argmax(residual))
        centre = float(x[index])

        if centres and min(abs(centre - c) for c in centres) < excluded:
            masked = residual.copy()
            for c in centres:
                masked[np.abs(x - c) < excluded] = -np.inf
            index = int(np.argmax(masked))
            if not np.isfinite(masked[index]):
                break
            centre = float(x[index])

        width = min(max(_initial_width(x, residual, span, index), min_width), max_width)
        centres.append(centre)
        widths.append(width)

        basis = shape(x, centre, width)
        amplitude, baseline, _ = _solve_closed_form(basis, residual)
        if amplitude <= 0:
            centres.pop()
            widths.pop()
            break
        residual = residual - (amplitude * basis + baseline)

    if not centres:
        centres = [float(x[int(np.argmax(y))])]
        widths = [min(max(_initial_width(x, y, span, int(np.argmax(y))),
                          min_width), max_width)]

    order = np.argsort(centres)
    return [centres[i] for i in order], [widths[i] for i in order]


def _refine(x, y, shape, centres, widths, min_width, max_width):
    """Joint coordinate descent over every centre and width."""
    span = float(x.max() - x.min())
    centres = list(centres)
    widths = list(widths)

    best_residual, coeffs = _rss_for(x, y, shape, centres, widths)
    if coeffs is None:
        return centres, widths, float('inf'), None

    centre_step = span * 0.03
    width_step = max(widths) * 0.25 if widths else span * 0.05

    for _ in range(10):
        improved = False

        for k in range(len(centres)):
            for delta_c in (-centre_step, 0.0, centre_step):
                trial_centre = float(np.clip(centres[k] + delta_c, x.min(), x.max()))
                for delta_w in (-width_step, 0.0, width_step):
                    trial_width = float(np.clip(widths[k] + delta_w, min_width, max_width))

                    saved = centres[k], widths[k]
                    centres[k], widths[k] = trial_centre, trial_width
                    residual, trial_coeffs = _rss_for(x, y, shape, centres, widths)
                    if residual < best_residual - 1e-12:
                        best_residual = residual
                        coeffs = trial_coeffs
                        improved = True
                    else:
                        centres[k], widths[k] = saved

        if not improved:
            centre_step *= 0.5
            width_step *= 0.5
            if centre_step < span * 1e-5 and width_step < min_width * 1e-3:
                break

    return centres, widths, best_residual, coeffs


def _build_result(x, y, shape, centres, widths, residual, coeffs):
    if coeffs is None:
        return None

    count = len(centres)
    amplitudes = coeffs[:count]
    baseline = float(coeffs[-1])

    total = float(np.sum((y - y.mean()) ** 2))
    rsquare = 1.0 - residual / total if total > 0 else float('nan')
    if not np.isfinite(rsquare):
        return None

    fitted = np.zeros_like(y)
    peaks = []
    for k in range(count):
        component = amplitudes[k] * shape(x, centres[k], widths[k])
        fitted += component
        peaks.append(PeakFit(centre=float(centres[k]), fwhm=float(widths[k]),
                             amplitude=float(amplitudes[k]), baseline=baseline,
                             rsquare=rsquare, valid=True))

    fitted += baseline
    peaks.sort(key=lambda p: p.centre)

    return MultiPeakFit(peaks=peaks, baseline=baseline, fitted=fitted,
                        rsquare=rsquare, valid=True)


def _has_redundant_peaks(candidate: MultiPeakFit, span: float,
                         factor: float = 0.025) -> bool:
    """Reject models that split one feature into two nearly coincident peaks."""
    centres = [peak.centre for peak in candidate.peaks]
    for first, second in zip(centres, centres[1:]):
        if (second - first) < span * factor:
            return True

    for peak in candidate.peaks:
        if not np.isfinite(peak.amplitude) or peak.amplitude <= 0:
            return True

    return False


def fit_multi_peak(x: np.ndarray, y: np.ndarray, model: str = 'gaussian',
                   max_peaks: int = 4) -> MultiPeakFit:
    """Peak count chosen by BIC so a single peak is not split in two."""
    x = np.asarray(x, dtype=float).ravel()
    y = np.asarray(y, dtype=float).ravel()

    if x.size != y.size or x.size < 8:
        return MultiPeakFit()

    span = float(x.max() - x.min())
    if span <= 0:
        return MultiPeakFit()

    shape = _shape(model)
    min_width = span / max(1, x.size)
    max_width = span * MAX_WIDTH_FRACTION

    span_total = max(float(np.sum((y - y.mean()) ** 2)), np.finfo(float).eps)
    n = x.size

    best = None
    best_bic = float('inf')

    for count in range(1, max_peaks + 1):
        centres, widths = _matching_pursuit(x, y, shape, count, min_width, max_width)
        if len(centres) != count:
            continue

        centres, widths, residual, coeffs = _refine(
            x, y, shape, centres, widths, min_width, max_width)
        candidate = _build_result(x, y, shape, centres, widths, residual, coeffs)
        if candidate is None:
            continue

        if _has_redundant_peaks(candidate, span):
            continue

        rss = max(residual, np.finfo(float).eps)
        num_params = 3 * count + 1
        bic = n * np.log(rss / n) + num_params * np.log(n)
        if bic < best_bic:
            best_bic = bic
            best = candidate

    if best is not None:
        return best

    single = nonlinear_spectrum_fit(x, y, model)
    if not single.valid:
        return MultiPeakFit()

    peak = PeakFit(centre=single.centre, fwhm=single.fwhm, amplitude=single.amplitude,
                   baseline=single.baseline, rsquare=single.rsquare, valid=True)
    fitted = single.amplitude * shape(x, single.centre, single.fwhm) + single.baseline
    return MultiPeakFit(peaks=[peak], baseline=single.baseline, fitted=fitted,
                        rsquare=single.rsquare, valid=True)