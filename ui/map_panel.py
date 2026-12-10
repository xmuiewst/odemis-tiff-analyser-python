"""Map panel: image view plus its own mapping, colormap and export controls."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLabel,
                             QPushButton, QVBoxLayout, QWidget)

from core.colormaps import COLORMAP_OPTIONS
from core.mappings import FWHM_METHODS, MAPPING_MODES

from .widgets import ImageView

EXPORT_PLACEHOLDER = '-- Export --'

MAP_EXPORT_OPTIONS = [
    ('none', EXPORT_PLACEHOLDER),
    ('imagedata', 'Image or data...'),
    ('odemistiff', 'ODEMIS OME-TIFF...'),
    ('croppedtiff', 'Cropped TIFF...'),
]

SPECTRUM_EXPORT_OPTIONS = [
    ('none', EXPORT_PLACEHOLDER),
    ('image', 'Image...'),
    ('excel', 'Data (CSV)...'),
]


class MapPanel(QWidget):
    """One map: 7 mapping buttons, FWHM and colormap dropdowns, export menu."""

    mappingRequested = pyqtSignal(str)
    fwhmChanged = pyqtSignal(str)
    colormapChanged = pyqtSignal(str)
    exportRequested = pyqtSignal(str)
    importRequested = pyqtSignal()
    pixelClicked = pyqtSignal(int, int)
    roiCornerPicked = pyqtSignal(int, int)

    def __init__(self, title: str, show_import: bool = False, parent=None):
        super().__init__(parent)
        self._buttons: dict[str, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(6)

        self.title_label = QLabel(title)
        self.title_label.setObjectName('sectionTitle')
        root.addWidget(self.title_label)

        self.view = ImageView()
        self.view.pixelClicked.connect(self.pixelClicked)
        self.view.roiCornerPicked.connect(self.roiCornerPicked)
        root.addWidget(self.view, 1)

        button_grid = QGridLayout()
        button_grid.setSpacing(4)
        for index, (key, label) in enumerate(MAPPING_MODES):
            button = QPushButton(label)
            button.setMinimumHeight(26)
            button.clicked.connect(lambda _=False, k=key: self.mappingRequested.emit(k))
            button_grid.addWidget(button, index // 4, index % 4)
            self._buttons[key] = button

        self.fwhm_combo = QComboBox()
        for key, label in FWHM_METHODS:
            self.fwhm_combo.addItem(label, key)
        self.fwhm_combo.activated.connect(
            lambda _: self.fwhmChanged.emit(self.fwhm_combo.currentData()))
        button_grid.addWidget(self.fwhm_combo, 1, 3)

        root.addLayout(button_grid)

        bottom = QHBoxLayout()
        bottom.setSpacing(6)

        self.colormap_combo = QComboBox()
        for key, label in COLORMAP_OPTIONS:
            self.colormap_combo.addItem(label, key)
        self.colormap_combo.activated.connect(
            lambda _: self.colormapChanged.emit(self.colormap_combo.currentData()))
        bottom.addWidget(self.colormap_combo, 1)

        if show_import:
            self.import_button = QPushButton('ImportTIFF')
            self.import_button.clicked.connect(self.importRequested)
            bottom.addWidget(self.import_button)

        self.export_combo = QComboBox()
        for key, label in MAP_EXPORT_OPTIONS:
            self.export_combo.addItem(label, key)
        self.export_combo.activated.connect(self._on_export)
        bottom.addWidget(self.export_combo, 2)

        root.addLayout(bottom)

    def _on_export(self, _index: int) -> None:
        key = self.export_combo.currentData()
        index = self.export_combo.findData('none')
        if index >= 0:
            self.export_combo.setCurrentIndex(index)
        if key and key != 'none':
            self.exportRequested.emit(key)

    def set_active_mapping(self, key: str) -> None:
        for name, button in self._buttons.items():
            button.setProperty('active', name == key)
            button.style().unpolish(button)
            button.style().polish(button)

    def set_colormap(self, key: str) -> None:
        index = self.colormap_combo.findData(key)
        if index >= 0:
            self.colormap_combo.setCurrentIndex(index)

    def lock_colormap(self, locked: bool) -> None:
        """Grayscale SEM layers have no palette to choose."""
        self.colormap_combo.setEnabled(not locked)
        if locked:
            index = self.colormap_combo.findData('gray')
            if index >= 0:
                self.colormap_combo.setCurrentIndex(index)

    def set_fwhm_method(self, key: str) -> None:
        index = self.fwhm_combo.findData(key)
        if index >= 0:
            self.fwhm_combo.setCurrentIndex(index)

    def set_caption(self, text: str) -> None:
        self.title_label.setText(text)