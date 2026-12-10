"""ODEMIS / Delmic SPARC CL spectral OME-TIFF reader."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import tifffile


OME_NS = '{http://www.openmicroscopy.org/Schemas/OME/2016-06}'

SPECTRUM_TOKENS = ('spectrum',)
ANGLE_TOKENS = ('angle-resolved', 'angle resolved')


class OdemisError(Exception):
    """Base error for this package."""


class NoSpectralData(OdemisError):
    """The file carries no spectral pages."""


class NotSpectralStack(OdemisError):
    """Page names match neither a spectrum nor an angle-resolved stack."""


class NoWavelengthAxis(OdemisError):
    """Spectral pages exist but no consistent wavelength axis can be recovered."""


@dataclass
class OdemisData:
    """Everything the UI needs from one acquisition."""

    spectral_cube: np.ndarray
    wavelengths: np.ndarray
    spectra: np.ndarray
    total_intensity_map: np.ndarray
    rows: int
    cols: int
    num_wavelengths: int
    fullpath: Path
    page_names: list[str] = field(default_factory=list)
    survey_map: np.ndarray | None = None
    concurrent_map: np.ndarray | None = None
    preview_image: np.ndarray | None = None
    mode: str = 'spectral'
    axis_label: str = 'Wavelength (nm)'
    axis_is_wavelength: bool = True
    pixel_size_um: float = 0.0
    acquisition_date: str = ''
    instrument_xml: str = ''
    extra_settings: str = ''
    subsampled: bool = False
    wavelength_stride: int = 1
    spatial_scale: int = 1
    warnings: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def spectrum_at(self, row: int, col: int) -> np.ndarray:
        """Intensity values along the axis for one pixel."""
        return self.spectral_cube[row, col, :].astype(np.float64)

    def band_map(self, low: float, high: float) -> np.ndarray:
        """Integrate the cube between two axis values."""
        mask = (self.wavelengths >= low) & (self.wavelengths <= high)
        if not mask.any():
            mask = np.ones_like(self.wavelengths, dtype=bool)
        return self.spectral_cube[:, :, mask].astype(np.float64).sum(axis=2)


def _lower_name(info: Any) -> str:
    name = getattr(info, 'name', '') or ''
    return str(name).lower()


def classify_pages(page_names: list[str]) -> dict[str, Any]:
    """Locate the preview, survey, concurrent and spectral pages by name."""
    preview = None
    survey = None
    concurrent = None
    spectral: list[int] = []
    is_ar = False

    for index, raw in enumerate(page_names):
        name = raw.lower()

        if any(token in name for token in ANGLE_TOKENS):
            spectral.append(index)
            is_ar = True
            continue

        if 'composited' in name or 'preview' in name:
            if preview is None:
                preview = index
            continue

        if 'survey' in name:
            if survey is None:
                survey = index
            continue

        if 'concurrent' in name:
            if concurrent is None:
                concurrent = index
            continue

        if any(token in name for token in SPECTRUM_TOKENS):
            spectral.append(index)
            continue

    spectral.sort()

    confident = bool(spectral) and not is_ar
    if spectral and not is_ar:
        gaps = np.diff(spectral)
        confident = bool(np.all(gaps == 1))

    return {
        'preview': preview,
        'survey': survey,
        'concurrent': concurrent,
        'spectral': spectral,
        'is_angle_resolved': is_ar,
        'confident': confident,
    }


def parse_channel_wavelengths(xml_text: str) -> np.ndarray:
    """One EmissionWavelength per Channel, sorted ascending."""
    if not xml_text:
        return np.array([])

    tokens = re.findall(r'<Channel[^>]*EmissionWavelength="([^"]+)"', xml_text)
    if not tokens:
        return np.array([])

    values = []
    for token in tokens:
        try:
            values.append(float(token))
        except ValueError:
            continue

    if not values:
        return np.array([])

    return np.sort(np.asarray(values, dtype=float))


def parse_physical_size(xml_text: str) -> float:
    """Pixel size in micrometres from PhysicalSizeX, preferring the spectral image."""
    if not xml_text:
        return 0.0

    sizes = re.findall(r'PhysicalSizeX="([0-9.eE+\-]+)"', xml_text)
    parsed = []
    for token in sizes:
        try:
            value = float(token)
        except ValueError:
            continue
        if np.isfinite(value) and value > 0:
            parsed.append(value)

    if not parsed:
        return 0.0

    return float(parsed[-1])


def parse_acquisition_date(xml_text: str) -> str:
    match = re.search(r'<AcquisitionDate>([^<]+)</AcquisitionDate>', xml_text)
    return match.group(1).strip() if match else ''


def parse_instrument_block(xml_text: str) -> str:
    match = re.search(r'<Instrument\b.*?</Instrument>', xml_text, re.S)
    return match.group(0) if match else ''


def parse_extra_settings(xml_text: str) -> str:
    """ODEMIS writes ExtraSettings as an element holding a JSON document."""
    match = re.search(r'<ExtraSettings>(.*?)</ExtraSettings>', xml_text, re.S)
    if match:
        return match.group(1).strip()
    match = re.search(r'ExtraSettings="([^"]*)"', xml_text)
    return match.group(1) if match else ''


def fallback_wavelengths(xml_text: str, count: int) -> tuple[np.ndarray, list[str]]:
    """Ordered fallbacks used only when the per-channel axis does not fit."""
    warnings: list[str] = []

    match = re.search(r'Spectrograph[^>]*wavelength="([0-9.eE+\-]+)"', xml_text)
    if match:
        try:
            centre = float(match.group(1))
        except ValueError:
            centre = 0.0
        if centre > 0:
            warnings.append('Axis rebuilt from Spectrograph/@wavelength.')
            return np.linspace(centre - 100.0, centre + 100.0, count), warnings

    match = re.search(r'([0-9.]+)\s*(?:-|to|~)\s*([0-9.]+)\s*nm', xml_text)
    if match:
        try:
            start = float(match.group(1))
            stop = float(match.group(2))
        except ValueError:
            start = stop = 0.0
        if start > 0 and stop > start:
            warnings.append('Axis rebuilt from an explicit start-end nm range.')
            return np.linspace(start, stop, count), warnings

    warnings.append(
        'No wavelength calibration found; using a default 400-800 nm axis.')
    return np.linspace(400.0, 800.0, count), warnings


def _page_description(page: tifffile.TiffPage) -> str:
    if 'ImageDescription' not in page.tags:
        return ''
    value = page.tags['ImageDescription'].value
    if isinstance(value, bytes):
        return value.decode('utf-8', 'replace')
    return str(value)


def _page_meta(page: tifffile.TiffPage) -> dict[str, Any]:
    tags = page.tags
    meta: dict[str, Any] = {}
    for key in ('XResolution', 'YResolution', 'XPosition', 'YPosition', 'Make', 'Model'):
        if key in tags:
            meta[key] = tags[key].value
    return meta


def read_odemis_tiff(path: str | Path) -> OdemisData:
    """Read one ODEMIS CL acquisition into a spectral cube plus side layers."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(str(path))

    with tifffile.TiffFile(path) as tif:
        pages = list(tif.pages)
        if len(pages) < 2:
            raise NoSpectralData('File has too few pages to hold a spectral stack.')

        page_names = [str(p.tags['PageName'].value) if 'PageName' in p.tags else ''
                      for p in pages]

        info = classify_pages(page_names)
        spectral = info['spectral']

        no_names = not any(page_names)
        if not spectral and no_names:
            spectral = list(range(len(pages)))
            info['spectral'] = spectral
            info['confident'] = True

        if not spectral:
            raise NotSpectralStack(
                'No page is named Spectrum or Angle-resolved; this looks like imaging-only data.')

        first = pages[spectral[0]]

        description = _page_description(pages[0])
        if not description:
            description = _page_description(first)

        if not description:
            for page in pages:
                text = _page_description(page)
                if text and '<OME' in text:
                    description = text
                    break

        rows = int(first.imagewidth)
        cols = int(first.imagelength)
        count = len(spectral)

        cube = np.zeros((cols, rows, count), dtype=np.uint16)
        for slot, page_index in enumerate(spectral):
            page = pages[page_index]
            array = page.asarray()
            if array.ndim == 3:
                array = array[..., 0]
            cube[:, :, slot] = array.astype(np.uint16, copy=False)

        survey = None
        if info['survey'] is not None:
            survey = pages[info['survey']].asarray()

        concurrent = None
        if info['concurrent'] is not None:
            concurrent = pages[info['concurrent']].asarray()

        preview = None
        if info['preview'] is not None:
            preview = pages[info['preview']].asarray()

        page_meta = _page_meta(first)

    wavelengths = parse_channel_wavelengths(description)
    warnings: list[str] = []

    axis_is_wavelength = True
    if info['is_angle_resolved']:
        axis_is_wavelength = False
    elif wavelengths.size != count:
        wavelengths, warnings = fallback_wavelengths(description, count)
        if warnings and 'default 400-800' in warnings[-1]:
            raise NoWavelengthAxis(
                'Spectral pages found but the wavelength axis could not be recovered.')

    if not axis_is_wavelength:
        wavelengths = np.arange(1, count + 1, dtype=float)
        warnings.append(
            'Angle-resolved data carries no wavelength calibration; using the channel index.')

    total_intensity = cube.astype(np.float64).sum(axis=2)

    pixel_size = parse_physical_size(description)

    mode = 'angle-resolved' if not axis_is_wavelength else 'spectral'
    axis_label = 'Spectral channel' if not axis_is_wavelength else 'Wavelength (nm)'

    return OdemisData(
        spectral_cube=cube,
        wavelengths=wavelengths,
        spectra=np.empty((0, 0), dtype=np.uint16),
        total_intensity_map=total_intensity,
        rows=cols,
        cols=rows,
        num_wavelengths=count,
        fullpath=path,
        page_names=page_names,
        survey_map=survey,
        concurrent_map=concurrent,
        preview_image=preview,
        mode=mode,
        axis_label=axis_label,
        axis_is_wavelength=axis_is_wavelength,
        pixel_size_um=pixel_size,
        acquisition_date=parse_acquisition_date(description),
        instrument_xml=parse_instrument_block(description),
        extra_settings=parse_extra_settings(description),
        warnings=warnings,
        meta={'page_meta': page_meta},
    )