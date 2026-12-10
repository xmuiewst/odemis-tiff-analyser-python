"""OME-TIFF writers: full ODEMIS layout and a cropped cube."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import tifffile

SPECTRUM_PAGE = 'Spectrum with Spectrometer'


@dataclass
class WriteSummary:
    path: Path
    pages: int
    size_bytes: int
    warnings: list[str]


DEFAULT_INSTRUMENT = (
    '<Instrument ID="Instrument:0">'
    '<Microscope Manufacturer="Delmic" Model="SPARC" />'
    '<Detector ID="Detector:3" Model="Andor Newton" />'
    '</Instrument>'
)


def _page_name_tag(name: str) -> list:
    """TIFF PageName tag (285) so page classification works on re-import."""
    return [(285, 's', 0, name, False)]


def _normalise_cube(cube: np.ndarray, warnings: list[str]) -> np.ndarray:
    data = np.asarray(cube, dtype=np.float64)
    peak = float(data.max()) if data.size else 0.0
    if peak > 65535:
        scale = 65535.0 / peak
        data = data * scale
        warnings.append(f'Data exceeded uint16 range and was scaled by {scale:.6f}.')
    return np.clip(data, 0, 65535).astype(np.uint16)


def _channels_xml(wavelengths: np.ndarray) -> str:
    parts = []
    for index, value in enumerate(np.sort(np.asarray(wavelengths, dtype=float))):
        parts.append(
            f'<Channel ID="Channel:0:{index}" SamplesPerPixel="1" '
            f'EmissionWavelength="{value:.4f}" EmissionWavelengthUnit="nm"/>')
    return ''.join(parts)


def _tiffdata_xml(count: int, offset: int = 0) -> str:
    return ''.join(f'<TiffData IFD="{offset + k}" PlaneCount="1"/>' for k in range(count))


def build_full_ome_xml(preview_shape, survey_shape, concurrent_shape, cube_shape,
                       wavelengths, pixel_size_um, acquisition_date,
                       instrument_xml, extra_settings) -> str:
    preview_rows, preview_cols = preview_shape[0], preview_shape[1]
    survey_rows, survey_cols = survey_shape
    concurrent_rows, concurrent_cols = concurrent_shape
    rows, cols, bands = cube_shape

    date = acquisition_date or datetime.now().strftime('%Y-%m-%dT%H:%M:%S')
    instrument = instrument_xml or DEFAULT_INSTRUMENT
    extra = f' ExtraSettings="{extra_settings}"' if extra_settings else ''
    pixel = pixel_size_um if pixel_size_um and pixel_size_um > 0 else 0.02

    head = '<?xml version="1.0" encoding="UTF-8"?>'
    omen = '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'

    preview_block = (
        f'<Image ID="Image:0" Name="Composited image preview">{extra}'
        f'<AcquisitionDate>{date}</AcquisitionDate>'
        f'<Pixels DimensionOrder="XYCZT" ID="Pixels:0" SizeX="{preview_cols}" '
        f'SizeY="{preview_rows}" SizeC="3" SizeZ="1" SizeT="1" Type="uint8" '
        f'PhysicalSizeX="{pixel:.6f}" PhysicalSizeY="{pixel:.6f}" '
        'PhysicalSizeXUnit="um" PhysicalSizeYUnit="um">'
        '<Channel ID="Channel:0:0" SamplesPerPixel="3" ColorSpace="RGB"/>'
        '<TiffData IFD="0" PlaneCount="1"/>'
        '</Pixels></Image>')

    survey_block = (
        '<Image ID="Image:1" Name="Secondary electrons survey">'
        f'<AcquisitionDate>{date}</AcquisitionDate>'
        f'<Pixels DimensionOrder="XYCZT" ID="Pixels:1" SizeX="{survey_cols}" '
        f'SizeY="{survey_rows}" SizeC="1" SizeZ="1" SizeT="1" Type="uint16" '
        f'PhysicalSizeX="{pixel:.6f}" PhysicalSizeY="{pixel:.6f}" '
        'PhysicalSizeXUnit="um" PhysicalSizeYUnit="um">'
        '<Channel ID="Channel:1:0" SamplesPerPixel="1"/>'
        '<TiffData IFD="1" PlaneCount="1"/>'
        '</Pixels></Image>')

    concurrent_block = (
        '<Image ID="Image:2" Name="Secondary electrons concurrent">'
        f'<AcquisitionDate>{date}</AcquisitionDate>'
        f'<Pixels DimensionOrder="XYCZT" ID="Pixels:2" SizeX="{concurrent_cols}" '
        f'SizeY="{concurrent_rows}" SizeC="1" SizeZ="1" SizeT="1" Type="uint16" '
        f'PhysicalSizeX="{pixel:.6f}" PhysicalSizeY="{pixel:.6f}" '
        'PhysicalSizeXUnit="um" PhysicalSizeYUnit="um">'
        '<Channel ID="Channel:2:0" SamplesPerPixel="1"/>'
        '<TiffData IFD="2" PlaneCount="1"/>'
        '</Pixels></Image>')

    spectrum_block = (
        f'<Image ID="Image:3" Name="{SPECTRUM_PAGE}">'
        f'<AcquisitionDate>{date}</AcquisitionDate>'
        f'<Pixels DimensionOrder="XYCZT" ID="Pixels:3" SizeX="{cols}" SizeY="{rows}" '
        f'SizeC="{bands}" SizeZ="1" SizeT="1" Type="uint16" '
        f'PhysicalSizeX="{pixel:.6f}" PhysicalSizeY="{pixel:.6f}" '
        'PhysicalSizeXUnit="um" PhysicalSizeYUnit="um">'
        f'{_channels_xml(wavelengths)}'
        f'{_tiffdata_xml(bands, 3)}'
        '</Pixels></Image>')

    return head + omen + preview_block + survey_block + concurrent_block + \
        spectrum_block + instrument + '</OME>'


def write_full_odemis_tiff(path, cube, wavelengths, survey=None, concurrent=None,
                           preview=None, pixel_size_um=0.02, acquisition_date='',
                           instrument_xml='', extra_settings='') -> WriteSummary:
    """Four-image stack that ODEMIS can reopen."""
    path = Path(path)
    warnings: list[str] = []

    data = _normalise_cube(cube, warnings)
    rows, cols, bands = data.shape

    if preview is None:
        band = data.astype(np.float64).sum(axis=2)
        peak = float(band.max()) if band.size else 0.0
        scaled = (band / peak * 255.0) if peak > 0 else band
        rgb = np.repeat(scaled.astype(np.uint8)[:, :, None], 3, axis=2)
    elif preview.ndim == 2:
        peak = float(preview.max()) if preview.size else 0.0
        scaled = (preview / peak * 255.0) if peak > 0 else preview
        rgb = np.repeat(np.clip(scaled, 0, 255).astype(np.uint8)[:, :, None], 3, axis=2)
    else:
        rgb = np.clip(preview, 0, 255).astype(np.uint8)

    if survey is None:
        survey_map = np.zeros(data.shape[:2], dtype=np.uint16)
    else:
        survey_map = np.clip(survey, 0, 65535).astype(np.uint16)

    if concurrent is None:
        concurrent_map = np.zeros(data.shape[:2], dtype=np.uint16)
    else:
        concurrent_map = np.clip(concurrent, 0, 65535).astype(np.uint16)

    xml = build_full_ome_xml(rgb.shape, survey_map.shape, concurrent_map.shape,
                             data.shape, wavelengths, pixel_size_um,
                             acquisition_date, instrument_xml, extra_settings)

    res = 1e4 / pixel_size_um if pixel_size_um and pixel_size_um > 0 else 1e4 / 0.02

    with tifffile.TiffWriter(path) as tif:
        tif.write(rgb, photometric='rgb', description=xml,
                  resolution=(res, res), resolutionunit='CENTIMETER',
                  extratags=_page_name_tag('Composited image'))
        tif.write(survey_map, photometric='minisblack', description=None,
                  resolution=(res, res), resolutionunit='CENTIMETER',
                  extratags=_page_name_tag('Secondary electrons survey'))
        tif.write(concurrent_map, photometric='minisblack', description=None,
                  resolution=(res, res), resolutionunit='CENTIMETER',
                  extratags=_page_name_tag('Secondary electrons concurrent'))
        for index in range(bands):
            tif.write(data[:, :, index], photometric='minisblack', description=None,
                      resolution=(res, res), resolutionunit='CENTIMETER',
                      extratags=_page_name_tag(SPECTRUM_PAGE))

    size = path.stat().st_size if path.exists() else 0
    return WriteSummary(path=path, pages=3 + bands, size_bytes=size, warnings=warnings)


def build_cropped_ome_xml(rows, cols, bands, wavelengths, pixel_size_um) -> str:
    """Minimal OME-XML so this package can re-import the cropped file."""
    pixel = pixel_size_um if pixel_size_um and pixel_size_um > 0 else 0.02
    head = '<?xml version="1.0" encoding="UTF-8"?>'
    omen = '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
    body = (
        '<Image ID="Image:0" Name="Cropped ROI">'
        f'<Pixels DimensionOrder="XYCZT" ID="Pixels:0" SizeX="{cols}" SizeY="{rows}" '
        f'SizeC="{bands}" SizeZ="1" SizeT="1" Type="uint16" '
        f'PhysicalSizeX="{pixel:.6f}" PhysicalSizeY="{pixel:.6f}" '
        'PhysicalSizeXUnit="um" PhysicalSizeYUnit="um">'
        f'{_channels_xml(wavelengths)}'
        f'{_tiffdata_xml(bands)}'
        '</Pixels></Image>')
    return head + omen + body + '</OME>'


def write_cropped_tiff(path, cube, wavelengths, pixel_size_um=0.02) -> WriteSummary:
    """Spectral pages only, no SEM layers; re-importable by this package."""
    path = Path(path)
    warnings: list[str] = []

    data = _normalise_cube(cube, warnings)
    rows, cols, bands = data.shape

    if len(wavelengths) != bands:
        raise ValueError(
            f'Wavelength count ({len(wavelengths)}) does not match cube depth ({bands}).')

    xml = build_cropped_ome_xml(rows, cols, bands, wavelengths, pixel_size_um)
    res = 1e4 / pixel_size_um if pixel_size_um and pixel_size_um > 0 else 1e4 / 0.02

    with tifffile.TiffWriter(path) as tif:
        for index in range(bands):
            tif.write(data[:, :, index], photometric='minisblack',
                      resolution=(res, res), resolutionunit='CENTIMETER',
                      description=xml if index == 0 else None,
                      extratags=_page_name_tag(SPECTRUM_PAGE))

    size = path.stat().st_size if path.exists() else 0
    return WriteSummary(path=path, pages=bands, size_bytes=size, warnings=warnings)