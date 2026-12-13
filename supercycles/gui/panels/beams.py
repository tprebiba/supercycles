"""
Beams tab: the intensity assumptions of the scenario, one row per beam of every cycle type
(main beams and parasitic ones, e.g. the nTOF bunch of the EAST cycles).

Unlocked: double-click an intensity or a transmission to change it, right-click a row to go back
to the value of the catalogue files. A change applies to the whole scenario (every supercycle
using that cycle type) and is saved with it ('catalogue_changes' in the YAML file). Changed
values are shown in bold on an amber background; the tooltip gives the catalogue value.
"""
import math

import pandas as pd
from matplotlib.backends.qt_compat import QtGui, QtWidgets

from supercycles.catalogue import load_catalogue
from supercycles.gui.common import LEVEL_COLOURS, Qt
from supercycles.gui.panels import Panel
from supercycles.gui.tables import format_value

# (header, column of beam_table(), format, editable, tooltip)
COLUMNS = [('Cycle', 'cycle', 'text', False, ''),
           ('Destination', 'destination', 'text', False, ''),
           ('Beam', 'kind', 'text', False, 'main beam of the cycle, or a parasitic bunch sent elsewhere'),
           ('Intensity [p]', 'intensity', 'sci', True, 'Particles per cycle. Double-click to change it (unlocked)'),
           ('Transmission', 'transmission', 'sig3', True, 'Fraction reaching the destination. Double-click to change it (unlocked)'),
           ('Delivered [p]', 'delivered', 'sci', False, 'Intensity × transmission, per cycle'),
           ('Cycles / run', 'cycles_per_run', 'count', False, 'Cycles of this type over the run, in this scenario')]
INTENSITY, TRANSMISSION = 3, 4


def beam_table(schedule) -> pd.DataFrame:
    """One row per beam of every cycle type, with the value of the catalogue files next to it."""
    files = load_catalogue(schedule.catalogue.directory)
    played = schedule.cycle_table().set_index('cycle')['cycles_per_run'].to_dict()
    rows = []
    for cycle in schedule.catalogue.cycles.values():
        for beam in cycle.beams:
            original = files.cycle(cycle.key).beam_to(beam.destination)
            rows.append({'cycle': cycle.key, 'machine': cycle.machine, 'destination': beam.destination,
                         'kind': 'main' if beam is cycle.beam else 'parasitic',
                         'intensity': beam.intensity, 'transmission': beam.transmission,
                         'delivered': beam.delivered, 'cycles_per_run': played.get(cycle.key, 0.0),
                         'file_intensity': original.intensity, 'file_transmission': original.transmission})
    return pd.DataFrame(rows)


class BeamsPanel(Panel):

    def __init__(self, controller, editor):
        super().__init__(controller)
        self.editor = editor
        self.rows = []
        self._filling = False
        self.only_used = QtWidgets.QCheckBox('Only cycles played in this scenario')
        self.only_used.setChecked(True)
        self.only_used.toggled.connect(self.update_view)
        self.hint = QtWidgets.QLabel()
        self.hint.setStyleSheet('color: grey')
        self.table = QtWidgets.QTableWidget()
        self.table.setColumnCount(len(COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        for col, (header, _, _, _, tip) in enumerate(COLUMNS):
            item = QtWidgets.QTableWidgetItem(header)
            item.setToolTip(tip)
            self.table.setHorizontalHeaderItem(col, item)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(self.only_used)
        top.addWidget(self.hint, stretch=1)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        layout.addWidget(self.table, stretch=1)

        self.table.itemChanged.connect(self._item_changed)
        self.table.customContextMenuRequested.connect(self._context_menu)
        for signal in (controller.scenario_changed, controller.current_changed, controller.state_changed):
            signal.connect(self.update_view)

    def refresh(self) -> None:
        locked = self.controller.entry.locked
        table = beam_table(self.controller.schedule)
        if self.only_used.isChecked():
            table = table[table['cycles_per_run'] > 0]
        self.rows = table.to_dict('records')
        self.hint.setText('Locked: Ctrl+E to change the intensities' if locked else
                          'Double-click an intensity or a transmission to change it; right-click to reset. '
                          'Bold: differs from the catalogue files')
        changed_background = QtGui.QColor(LEVEL_COLOURS['warning'][0])
        self._filling = True
        self.table.setRowCount(len(self.rows))
        for row, record in enumerate(self.rows):
            for col, (_, column, kind, editable, _) in enumerate(COLUMNS):
                item = QtWidgets.QTableWidgetItem(format_value(record[column], kind))
                flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
                if editable and not locked:
                    flags |= Qt.ItemFlag.ItemIsEditable
                item.setFlags(flags)
                if kind != 'text':
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if column in ('intensity', 'transmission'):
                    original = record[f'file_{column}']
                    if not _same(record[column], original):
                        font = item.font()
                        font.setBold(True)
                        item.setFont(font)
                        item.setBackground(changed_background)
                    item.setToolTip(f'catalogue files: {format_value(original, kind)}')
                self.table.setItem(row, col, item)
        self.table.resizeColumnsToContents()
        self._filling = False

    # ------------------------------------------------------------------ editing
    def _item_changed(self, item: QtWidgets.QTableWidgetItem) -> None:
        if self._filling or item.column() not in (INTENSITY, TRANSMISSION):
            return
        record = self.rows[item.row()]
        field = 'intensity' if item.column() == INTENSITY else 'transmission'
        kind = COLUMNS[item.column()][2]
        if item.text() == format_value(record[field], kind):
            return                                         # not changed
        try:
            value = float(item.text())
        except ValueError:
            self.controller.message.emit(f'{item.text()!r} is not a number (e.g. 8.2e12)', 'error')
            self.update_view()
            return
        if value < 0 or (field == 'transmission' and value > 1):
            self.controller.message.emit(f'{field} must be ≥ 0' + (' and ≤ 1' if field == 'transmission' else ''), 'error')
            self.update_view()
            return
        self.editor.set_beam(record['cycle'], record['destination'], **{field: value})
        self.update_view()                                 # also after a refused edit

    def _context_menu(self, position) -> None:
        row = self.table.rowAt(position.y())
        if row < 0:
            return
        record = self.rows[row]
        menu = QtWidgets.QMenu(self)
        action = menu.addAction(f'Reset {record["cycle"]} → {record["destination"]} to the catalogue values')
        action.triggered.connect(lambda: self.editor.reset_beam(record['cycle'], record['destination']))
        menu.exec(self.table.viewport().mapToGlobal(position))


def _same(a, b) -> bool:
    """Equal numbers, or both unknown."""
    if a is None or b is None or (isinstance(a, float) and math.isnan(a)) or (isinstance(b, float) and math.isnan(b)):
        return (a is None or a != a) == (b is None or b != b)
    return a == b
