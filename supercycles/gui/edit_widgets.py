"""
Widgets used to edit: the cycle palette (drag source, grouped by destination, with a search box)
and the dialogs for a new scenario and a new supercycle.
"""
from typing import Optional

from matplotlib.backends.qt_compat import QtCore, QtGui, QtWidgets

from supercycles.gui.common import Qt, Signal, colour_icon

KEY_ROLE = Qt.ItemDataRole.UserRole              # palette items carry the cycle key, e.g. 'SPS.SFTPRO'


def palette_group(cycle) -> str:
    """Heading of a cycle in the palette: where its beam goes."""
    if cycle.downtime:
        return 'Downtime'
    if cycle.beam is None:
        return 'No beam out'
    return cycle.beam.destination


class CyclePalette(QtWidgets.QListWidget):
    """
    Cycle types of one machine, under a heading per destination. Dragging an item carries its
    key (e.g. 'SPS.SFTPRO') as text; double-click emits `activated_key` (append the cycle).
    """
    activated_key = Signal(str)

    def __init__(self, catalogue, machine: str):
        super().__init__()
        self.setDragEnabled(True)
        self.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DragOnly)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.itemDoubleClicked.connect(self._double_clicked)

        groups = {}
        for cycle in catalogue.cycles_of(machine):
            groups.setdefault(palette_group(cycle), []).append(cycle)
        bold = QtGui.QFont()
        bold.setBold(True)
        for group, cycles in groups.items():
            heading = QtWidgets.QListWidgetItem(group)
            heading.setFlags(Qt.ItemFlag.ItemIsEnabled)        # not selectable, not draggable
            heading.setFont(bold)
            self.addItem(heading)
            for cycle in cycles:
                item = QtWidgets.QListWidgetItem(colour_icon(cycle.colour), f'{cycle.id}  ({cycle.length_bp} BP)')
                item.setData(KEY_ROLE, cycle.key)
                injections = ', '.join(f'{i.cycle} @ {i.bp_offset:+d} BP' for i in cycle.injections) or 'none'
                beam = ', '.join(f'{b.destination} {b.intensity:.3g} p' if b.intensity else b.destination
                                 for b in cycle.beams) or 'no beam out'
                power = f'{cycle.average_power_MW:.1f} MW' if cycle.average_power_MW is not None else 'not known'
                item.setToolTip(f'{cycle.key}: {cycle.length_bp} BP ({catalogue.length_s(cycle):.1f} s)\n'
                                f'beam: {beam}\npower: {power}\ninjections: {injections}\n\n'
                                f'Drag onto the grid, or double-click to append')
                self.addItem(item)

    def filter(self, text: str) -> None:
        """Show the cycles whose key contains text (case ignored), with their headings."""
        text = text.strip().lower()
        heading, heading_has_match = None, False
        for row in range(self.count()):
            item = self.item(row)
            key = item.data(KEY_ROLE)
            if key is None:                                    # heading: shown if a cycle below matches
                if heading is not None:
                    heading.setHidden(not heading_has_match)
                heading, heading_has_match = item, False
                continue
            match = text in key.lower()
            item.setHidden(not match)
            heading_has_match = heading_has_match or match
        if heading is not None:
            heading.setHidden(not heading_has_match)

    def _double_clicked(self, item) -> None:
        key = item.data(KEY_ROLE)
        if key:
            self.activated_key.emit(key)

    def mimeTypes(self):
        return ['text/plain']

    def mimeData(self, items):
        data = QtCore.QMimeData()
        data.setText(items[0].data(KEY_ROLE) or '')
        return data


class PaletteWidget(QtWidgets.QWidget):
    """Search box + one CyclePalette per machine (SPS first: supercycles are usually built from the SPS down)."""
    activated_key = Signal(str)

    def __init__(self):
        super().__init__()
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText('Search cycles')
        self.search.setClearButtonEnabled(True)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.search)
        layout.addWidget(self.tabs, stretch=1)
        self.palettes = {}
        self.catalogue = None
        self.search.textChanged.connect(self._filter)

    def set_catalogue(self, catalogue) -> None:
        if catalogue is self.catalogue:
            return
        self.catalogue = catalogue
        current = self.tabs.currentIndex()
        self.tabs.clear()
        self.palettes = {}
        for machine in reversed(list(catalogue.machines)):
            palette = CyclePalette(catalogue, machine)
            palette.activated_key.connect(self.activated_key)
            self.palettes[machine] = palette
            self.tabs.addTab(palette, machine)
        self.tabs.setCurrentIndex(max(current, 0))
        self._filter(self.search.text())

    def _filter(self, text: str) -> None:
        for palette in self.palettes.values():
            palette.filter(text)


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------
def _ok_cancel(dialog: QtWidgets.QDialog) -> QtWidgets.QDialogButtonBox:
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                         | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons


class NewScenarioDialog(QtWidgets.QDialog):
    """Name, run length and starting point (empty or a copy of an open scenario) of a new scenario."""

    def __init__(self, parent, templates: dict, hours: float):
        super().__init__(parent)
        self.setWindowTitle('New scenario')
        self.templates = templates                           # label -> Schedule
        self.name = QtWidgets.QLineEdit('new scenario')
        self.template = QtWidgets.QComboBox()
        self.template.addItems(['(empty)'] + list(templates))
        self.hours = QtWidgets.QDoubleSpinBox()
        self.hours.setRange(1, 20000)
        self.hours.setDecimals(1)
        self.hours.setSuffix(' h')
        self.hours.setValue(hours)
        form = QtWidgets.QFormLayout(self)
        form.addRow('Name:', self.name)
        form.addRow('Start from:', self.template)
        form.addRow('Run length:', self.hours)
        form.addRow(_ok_cancel(self))
        self.template.currentTextChanged.connect(self._template_changed)

    def _template_changed(self, label: str) -> None:
        template = self.templates.get(label)
        if template is not None:
            self.hours.setValue(template.run_length_hours)

    def chosen_template(self):
        return self.templates.get(self.template.currentText())


class NewSupercycleDialog(QtWidgets.QDialog):
    """Name, period and share of a new supercycle; empty or a copy of any open supercycle."""

    def __init__(self, parent, templates: dict, max_length_s: float, basic_period_s: float):
        super().__init__(parent)
        self.setWindowTitle('New supercycle')
        self.templates = templates                      # label -> Supercycle
        self.basic_period_s, self.max_length_s = basic_period_s, max_length_s
        self.name = QtWidgets.QLineEdit('New supercycle')
        self.template = QtWidgets.QComboBox()
        self.template.addItems(['(empty)'] + list(templates))
        self.period = QtWidgets.QSpinBox()
        self.period.setRange(1, 500)
        self.period.setValue(int(max_length_s // basic_period_s // 2))
        self.period_label = QtWidgets.QLabel()
        self.share = QtWidgets.QDoubleSpinBox()
        self.share.setRange(0, 100)
        self.share.setDecimals(3)
        self.share.setSuffix(' %')

        form = QtWidgets.QFormLayout(self)
        form.addRow('Name:', self.name)
        form.addRow('Start from:', self.template)
        form.addRow('Period [BP]:', self.period)
        form.addRow('', self.period_label)
        form.addRow('Share of the run:', self.share)
        form.addRow(_ok_cancel(self))

        self.period.valueChanged.connect(self._update_period_label)
        self.template.currentTextChanged.connect(self._template_changed)
        self._update_period_label()

    def _update_period_label(self) -> None:
        length = self.period.value() * self.basic_period_s
        limit = '' if length <= self.max_length_s else f'  – longer than the {self.max_length_s:g} s limit!'
        self.period_label.setText(f'= {length:.1f} s{limit}')

    def _template_changed(self, label: str) -> None:
        template = self.templates.get(label)
        self.period.setEnabled(template is None)
        if template is not None:
            self.period.setValue(template.period_bp)
            self.name.setText(template.name)

    def chosen_template(self) -> Optional[object]:
        return self.templates.get(self.template.currentText())
