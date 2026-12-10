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


def _instrument_parameters(extra_settings: str) -> dict:
    """Pull exposure, binning, gain and stage position out of ExtraSettings."""
    params = {'exposure_time': None, 'binning': '1x255', 'gain': 1.0,
              'readout_rate': 3e6, 'detector_id': 'Detector:3',
              'position_x': 0.0, 'position_y': 0.0}
    if not extra_settings:
        return params

    import json
    try:
        data = json.loads(extra_settings)
    except Exception:
        return params

    camera = data.get('Spectral Camera', {})

    exposure = camera.get('exposureTime')
    if isinstance(exposure, list) and exposure and exposure[0] is not None:
        try:
            params['exposure_time'] = float(exposure[0])
        except (TypeError, ValueError):
            pass

    binning = camera.get('binning')
    if isinstance(binning, list) and binning and isinstance(binning[0], list):
        try:
            params['binning'] = f'{int(binning[0][0])}x{int(binning[0][1])}'
        except (TypeError, ValueError, IndexError):
            pass

    gain = camera.get('gain')
    if isinstance(gain, list) and gain and gain[0] is not None:
        try:
            params['gain'] = float(gain[0])
        except (TypeError, ValueError):
            pass

    rate = camera.get('readoutRate')
    if isinstance(rate, list) and rate and rate[0] is not None:
        try:
            params['readout_rate'] = float(rate[0])
        except (TypeError, ValueError):
            pass

    stage = data.get('Sample Stage', {})
    position = stage.get('position')
    if isinstance(position, list) and position and isinstance(position[0], dict):
        for axis, key in (('x', 'position_x'), ('y', 'position_y')):
            value = position[0].get(axis)
            if value is not None:
                try:
                    params[key] = float(value)
                except (TypeError, ValueError):
                    pass

    return params

def _channel_block(image_index: int, channel_index: int, image_name: str,
                   wavelength: float, detector_id: str, binning: str,
                   gain: float, readout_rate: float, mode: str = '') -> str:
    """One spectral channel carrying its filter and detector settings."""
    mode_attr = f' AcquisitionMode="{mode}"' if mode else ''
    return (
        f'<Channel{mode_attr} EmissionWavelength="{wavelength:.15f}" '
        f'ID="Channel:{image_index}:{channel_index}" Name="{image_name}">'
        f'<Filter ID="Filter:{image_index}:{channel_index}" Type="pass-through" />'
        f'<DetectorSettings Binning="{binning}" Gain="{gain:.15f}" '
        f'ID="{detector_id}" ReadOutRate="{readout_rate:.15f}" />'
        '</Channel>')


def _simple_channel_block(image_index: int, image_name: str, samples: int,
                          detector_id: str, binning: str, gain: float,
                          readout_rate: float, color_space: str = '',
                          colour: str = '') -> str:
    extra = f' ColorSpace="{color_space}"' if color_space else ''
    colour_attr = f' Color="{colour}"' if colour else ''
    return (
        f'<Channel ID="Channel:{image_index}:0" Name="{image_name}" '
        f'SamplesPerPixel="{samples}"{extra}{colour_attr} />')


def _planes_xml(count: int, position_x: float, position_y: float,
                exposure_time: float | None) -> str:
    """One Plane per channel, as ODEMIS writes it."""
    parts = []
    for k in range(count):
        exposure = f' ExposureTime="{exposure_time:.15f}"' if exposure_time else ''
        parts.append(f'<Plane{exposure} PositionX="{position_x:.15f}" '
                     f'PositionY="{position_y:.15f}" TheC="{k}" '
                     'TheT="0" TheZ="0" />')
    return ''.join(parts)


def _tiffdata_xml(count: int, offset: int, with_channel: bool = True) -> str:
    """Every IFD must declare which channel it belongs to."""
    parts = []
    for k in range(count):
        channel = k if with_channel else 0
        parts.append(f'<TiffData FirstC="{channel}" FirstT="0" FirstZ="0" '
                     f'IFD="{offset + k}" PlaneCount="1"/>')
    return ''.join(parts)

def build_full_ome_xml(preview_shape, survey_shape, concurrent_shape, cube_shape,
                       wavelengths, pixel_size_um, acquisition_date,
                       instrument_xml, extra_settings,
                       detector_id='Detector:3', binning='1x255', gain=1.0,
                       readout_rate=3e6, exposure_time=None,
                       position_x=0.0, position_y=0.0) -> str:
    """Four-image OME-XML mirroring what ODEMIS writes on page 0."""
    preview_rows, preview_cols = preview_shape[0], preview_shape[1]
    survey_rows, survey_cols = survey_shape
    concurrent_rows, concurrent_cols = concurrent_shape
    rows, cols, bands = cube_shape

    date = acquisition_date or datetime.now().strftime('%Y-%m-%dT%H:%M:%S')
    instrument = instrument_xml or DEFAULT_INSTRUMENT
    pixel = pixel_size_um if pixel_size_um and pixel_size_um > 0 else 0.02

    head = '<?xml version="1.0" encoding="UTF-8"?>'
    omen = (
        '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2012-06" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:schemaLocation="http://www.openmicroscopy.org/Schemas/OME/2012-06 '
        'http://www.openmicroscopy.org/Schemas/OME/2012-06/ome.xsd">')

    preview_block = (
        '<Image ID="Image:0" Name="Composited image preview">'
        f'<AcquisitionDate>{date}</AcquisitionDate>'
        '<ObjectiveSettings ID="Objective:1" />'
        f'<Pixels DimensionOrder="CXYZT" ID="Pixels:0" SizeX="{preview_cols}" '
        f'SizeY="{preview_rows}" SizeC="3" SizeZ="1" SizeT="1" Type="uint8" '
        f'PhysicalSizeX="{pixel:.15g}" PhysicalSizeY="{pixel:.15g}">'
        f'{_simple_channel_block(0, "Composited image preview", 3, detector_id, binning, gain, readout_rate, "RGB")}'
        f'{_planes_xml(1, position_x, position_y, exposure_time)}'
        '<TiffData FirstC="0" FirstT="0" FirstZ="0" IFD="0" PlaneCount="1"/>'
        '</Pixels></Image>')

    survey_block = (
        '<Image ID="Image:1" Name="Secondary electrons survey">'
        f'<AcquisitionDate>{date}</AcquisitionDate>'
        '<ObjectiveSettings ID="Objective:2" />'
        f'<Pixels DimensionOrder="XYZTC" ID="Pixels:1" SizeX="{survey_cols}" '
        f'SizeY="{survey_rows}" SizeC="1" SizeZ="1" SizeT="1" Type="uint16" '
        f'PhysicalSizeX="{pixel:.15g}" PhysicalSizeY="{pixel:.15g}">'
        f'{_simple_channel_block(1, "Secondary electrons survey", 1, detector_id, binning, gain, readout_rate)}'
        f'{_planes_xml(1, position_x, position_y, exposure_time)}'
        '<TiffData FirstC="0" FirstT="0" FirstZ="0" IFD="1" PlaneCount="1"/>'
        '</Pixels></Image>')

    concurrent_block = (
        '<Image ID="Image:2" Name="Secondary electrons concurrent">'
        f'<AcquisitionDate>{date}</AcquisitionDate>'
        '<ObjectiveSettings ID="Objective:2" />'
        f'<Pixels DimensionOrder="XYZTC" ID="Pixels:2" SizeX="{concurrent_cols}" '
        f'SizeY="{concurrent_rows}" SizeC="1" SizeZ="1" SizeT="1" Type="uint16" '
        f'PhysicalSizeX="{pixel:.15g}" PhysicalSizeY="{pixel:.15g}">'
        f'{_simple_channel_block(2, "Secondary electrons concurrent", 1, detector_id, binning, gain, readout_rate, "", "#ffffffff")}'
        f'{_planes_xml(1, position_x, position_y, exposure_time)}'
        '<TiffData FirstC="0" FirstT="0" FirstZ="0" IFD="2" PlaneCount="1"/>'
        '</Pixels></Image>')

    safe_extra = (extra_settings.replace('&', '&amp;').replace('<', '&lt;')
                  .replace('>', '&gt;') if extra_settings else '')
    extra_block = f'<ExtraSettings>{safe_extra}</ExtraSettings>' if safe_extra else ''

    ordered = np.sort(np.asarray(wavelengths, dtype=float))
    channel_parts = []
    for k, value in enumerate(ordered):
        channel_parts.append(_channel_block(3, k, SPECTRUM_PAGE, value,
                                            detector_id, binning, gain,
                                            readout_rate, 'SpectralImaging'))

    spectrum_block = (
        f'<Image ID="Image:3" Name="{SPECTRUM_PAGE}">'
        f'<AcquisitionDate>{date}</AcquisitionDate>'
        '<ObjectiveSettings ID="Objective:3" />'
        f'{extra_block}'
        f'<Pixels DimensionOrder="XYZTC" ID="Pixels:3" SizeX="{cols}" SizeY="{rows}" '
        f'SizeC="{bands}" SizeZ="1" SizeT="1" Type="uint16" SignificantBits="16" '
        f'PhysicalSizeX="{pixel:.15g}" PhysicalSizeY="{pixel:.15g}">'
        f'{"".join(channel_parts)}'
        f'{_planes_xml(bands, position_x, position_y, exposure_time)}'
        f'{_tiffdata_xml(bands, 3)}'
        '</Pixels></Image>')

    return head + omen + instrument + preview_block + survey_block + \
        concurrent_block + spectrum_block + '</OME>'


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

    params = _instrument_parameters(extra_settings)

    xml = build_full_ome_xml(rgb.shape, survey_map.shape, concurrent_map.shape,
                             data.shape, wavelengths, pixel_size_um,
                             acquisition_date, instrument_xml, extra_settings,
                             detector_id=params['detector_id'],
                             binning=params['binning'],
                             gain=params['gain'],
                             readout_rate=params['readout_rate'],
                             exposure_time=params['exposure_time'],
                             position_x=params['position_x'],
                             position_y=params['position_y'])

    res = 1e4 / pixel_size_um if pixel_size_um and pixel_size_um > 0 else 1e4 / 0.02

    with tifffile.TiffWriter(path) as tif:
        tif.write(rgb, photometric='rgb', description=xml,
                  resolution=(res, res), resolutionunit='CENTIMETER',
                  compression='lzw', subfiletype=1,
                  extratags=_page_name_tag('Composited image'))
        tif.write(survey_map, photometric='minisblack', description=None,
                  resolution=(res, res), resolutionunit='CENTIMETER',
                  compression='lzw',
                  extratags=_page_name_tag('Secondary electrons survey'))
        tif.write(concurrent_map, photometric='minisblack', description=None,
                  resolution=(res, res), resolutionunit='CENTIMETER',
                  compression='lzw',
                  extratags=_page_name_tag('Secondary electrons concurrent'))
        stack = np.ascontiguousarray(np.moveaxis(data, -1, 0))
        tif.write(stack, photometric='minisblack', description=None,
                  resolution=(res, res), resolutionunit='CENTIMETER',
                  compression='lzw',
                  extratags=_page_name_tag(SPECTRUM_PAGE))

    size = path.stat().st_size if path.exists() else 0
    return WriteSummary(path=path, pages=3 + bands, size_bytes=size, warnings=warnings)


def build_cropped_ome_xml(rows, cols, bands, wavelengths, pixel_size_um) -> str:
    """Minimal single-image OME-XML so this package can re-import the file."""
    pixel = pixel_size_um if pixel_size_um and pixel_size_um > 0 else 0.02
    head = '<?xml version="1.0" encoding="UTF-8"?>'
    omen = ('<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2012-06" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">')

    ordered = np.sort(np.asarray(wavelengths, dtype=float))
    channels = ''.join(_channel_block(0, k, 'Cropped ROI', value, 'Detector:1',
                                      '1x1', 1.0, 3e6, 'SpectralImaging')
                       for k, value in enumerate(ordered))

    body = (
        '<Image ID="Image:0" Name="Cropped ROI">'
        f'<Pixels DimensionOrder="XYZTC" ID="Pixels:0" SizeX="{cols}" SizeY="{rows}" '
        f'SizeC="{bands}" SizeZ="1" SizeT="1" Type="uint16" '
        f'PhysicalSizeX="{pixel:.6f}" PhysicalSizeY="{pixel:.6f}">'
        f'{channels}'
        f'{_tiffdata_xml(bands, 0)}'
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
        stack = np.ascontiguousarray(np.moveaxis(data, -1, 0))
        tif.write(stack, photometric='minisblack',
                  resolution=(res, res), resolutionunit='CENTIMETER',
                  compression='lzw', description=xml,
                  extratags=_page_name_tag(SPECTRUM_PAGE))

    size = path.stat().st_size if path.exists() else 0
    return WriteSummary(path=path, pages=bands, size_bytes=size, warnings=warnings)