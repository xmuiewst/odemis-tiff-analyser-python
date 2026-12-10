"""Core algorithms for ODEMIS CL spectral data."""

from .reader import (
    OdemisData,
    OdemisError,
    NoSpectralData,
    NoWavelengthAxis,
    NotSpectralStack,
    read_odemis_tiff,
)
from .mappings import (
    MAPPING_MODES,
    FWHM_METHODS,
    MappingInfo,
    compute_mapping,
    half_max_width,
    is_band_dependent,
    is_fwhm_mode,
)
from .fitting import (
    MultiPeakFit,
    PeakFit,
    fit_multi_peak,
    nonlinear_spectrum_fit,
)

__all__ = [
    'OdemisData',
    'OdemisError',
    'NoSpectralData',
    'NoWavelengthAxis',
    'NotSpectralStack',
    'read_odemis_tiff',
    'MAPPING_MODES',
    'FWHM_METHODS',
    'MappingInfo',
    'compute_mapping',
    'half_max_width',
    'is_band_dependent',
    'is_fwhm_mode',
    'MultiPeakFit',
    'PeakFit',
    'fit_multi_peak',
    'nonlinear_spectrum_fit',
]
