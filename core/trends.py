"""Excitation and temperature dependence fits."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import curve_fit

BOLTZMANN_EV = 8.617333262e-5


@dataclass
class TrendFit:
    kind: str
    equation: str
    rsquare: float = float('nan')
    valid: bool = False
    params: dict[str, float] = field(default_factory=dict)
    detail: list[str] = field(default_factory=list)


def _rsquare(y: np.ndarray, predicted: np.ndarray) -> float:
    total = float(np.sum((y - y.mean()) ** 2))
    if total <= 0:
        return float('nan')
    residual = float(np.sum((y - predicted) ** 2))
    return 1.0 - residual / total


def fit_varshni(temperature: np.ndarray, energy: np.ndarray) -> TrendFit:
    """E(T) = E0 - alpha * T^2 / (T + beta)."""
    x = np.asarray(temperature, dtype=float)
    y = np.asarray(energy, dtype=float)
    result = TrendFit('varshni', 'E(T) = E0 - alpha*T^2/(T+beta)')

    mask = np.isfinite(x) & np.isfinite(y) & (x > 0)
    x, y = x[mask], y[mask]
    if x.size < 4:
        result.detail.append('Varshni fit failed (need >= 4 points with temperature in K).')
        return result

    def model(t, e0, alpha, beta):
        return e0 - alpha * t ** 2 / (t + beta)

    try:
        params, _ = curve_fit(model, x, y,
                              p0=[float(y.max()), 7.7e-4, 600.0],
                              bounds=([0.0, 0.0, 1.0], [10.0, 1e-2, 5000.0]),
                              maxfev=20000)
    except Exception as error:
        result.detail.append(f'Varshni fit failed ({error}).')
        return result

    e0, alpha, beta = (float(v) for v in params)
    rsq = _rsquare(y, model(x, e0, alpha, beta))

    result.params = {'E0': e0, 'alpha': alpha, 'beta': beta}
    result.rsquare = rsq
    result.valid = True
    result.detail = [
        'Varshni: E(T) = E0 - alpha*T^2/(T+beta)',
        f'  E0 = {e0:.4f} eV',
        f'  alpha = {alpha:.4g} eV/K',
        f'  beta = {beta:.1f} K',
        f'  R^2 = {rsq:.5f}',
    ]
    return result


def fit_arrhenius(temperature: np.ndarray, intensity: np.ndarray) -> TrendFit:
    """I(T) = I0 / (1 + C * exp(-Ea / kT))."""
    x = np.asarray(temperature, dtype=float)
    y = np.asarray(intensity, dtype=float)
    result = TrendFit('arrhenius', 'I(T) = I0 / (1 + C*exp(-Ea/kT))')

    mask = np.isfinite(x) & np.isfinite(y) & (x > 0)
    x, y = x[mask], y[mask]
    if x.size < 4:
        result.detail.append('Arrhenius fit failed (need >= 4 points with T > 0).')
        return result

    scale = float(np.max(y)) if np.max(y) > 0 else 1.0

    def model(t, i0, c, ea):
        return i0 / (1.0 + c * np.exp(-ea / (BOLTZMANN_EV * t)))

    try:
        params, _ = curve_fit(model, x, y,
                              p0=[scale, 100.0, 0.05],
                              bounds=([0.0, 0.0, 1e-4], [scale * 10.0, 1e6, 2.0]),
                              maxfev=20000)
    except Exception as error:
        result.detail.append(f'Arrhenius fit failed ({error}).')
        return result

    i0, c, ea = (float(v) for v in params)
    rsq = _rsquare(y, model(x, i0, c, ea))

    result.params = {'I0': i0, 'C': c, 'Ea': ea}
    result.rsquare = rsq
    result.valid = True
    result.detail = [
        'Arrhenius: I(T) = I0 / (1 + C*exp(-Ea/kT))',
        f'  I0 = {i0:.4g}',
        f'  C = {c:.4g}',
        f'  Ea = {ea:.4f} eV',
        f'  R^2 = {rsq:.5f}',
    ]
    return result


def fit_trend(x_values: np.ndarray, y_values: np.ndarray, kind: str) -> TrendFit:
    """Linear, quadratic or power-law trend for excitation series."""
    x = np.asarray(x_values, dtype=float)
    y = np.asarray(y_values, dtype=float)
    result = TrendFit(kind, '')

    mask = np.isfinite(x) & np.isfinite(y)
    x, y = x[mask], y[mask]
    if x.size < 2:
        result.detail.append('Fit failed (not enough valid points).')
        return result

    try:
        if kind == 'quadratic' and x.size >= 3:
            coefficients = np.polyfit(x, y, 2)
            predicted = np.polyval(coefficients, x)
            result.equation = (f'y = {coefficients[0]:.4g} x^2 + '
                               f'{coefficients[1]:.4g} x + {coefficients[2]:.4g}')
            result.params = {'a': float(coefficients[0]), 'b': float(coefficients[1]),
                             'c': float(coefficients[2])}
        elif kind == 'power' and np.all(x > 0) and np.all(y > 0):
            slope, intercept = np.polyfit(np.log(x), np.log(y), 1)
            predicted = np.exp(intercept) * x ** slope
            result.equation = f'y = {np.exp(intercept):.4g} x^{slope:.4g}'
            result.params = {'a': float(np.exp(intercept)), 'b': float(slope)}
        else:
            slope, intercept = np.polyfit(x, y, 1)
            predicted = slope * x + intercept
            result.equation = f'y = {slope:.4g} x + {intercept:.4g}'
            result.params = {'a': float(slope), 'b': float(intercept)}
    except Exception as error:
        result.detail.append(f'Fit failed ({error}).')
        return result

    rsq = _rsquare(y, predicted)
    result.rsquare = rsq
    result.valid = True
    result.detail = [f'Fit: {result.equation}', f'R^2 = {rsq:.5f}']
    return result


def fit_by_kind(x_values, y_values, kind: str) -> TrendFit:
    if kind == 'varshni':
        return fit_varshni(x_values, y_values)
    if kind == 'arrhenius':
        return fit_arrhenius(x_values, y_values)
    return fit_trend(x_values, y_values, kind)
