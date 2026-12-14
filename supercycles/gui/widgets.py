"""
Building blocks of the window: tables, key numbers, cycle palette, dialogs, message bar.

Places to edit:
    COLUMNS      header, number format and tooltip of each table column
    KEY_COLUMNS  the values shown in bold for each facility (its figures of merit)
    KPIS         the key numbers of the strip at the top (and of the comparison)
"""
import math
from dataclasses import dataclass
from typing import Callable

import pandas as pd
from matplotlib.backends.qt_compat import QtCore, QtGui, QtWidgets
from matplotlib.colors import to_hex

from supercycles.schedule import Schedule

Qt = QtCore.Qt
QAction = QtGui.QAction if hasattr(QtGui, 'QAction') else QtWidgets.QAction       # Qt 6 / Qt 5
SORT_ROLE = Qt.ItemDataRole.UserRole          # raw value of a cell, to sort numbers as numbers

# background and text colour of each message level
LEVEL_COLOURS = {'info': ('#e8f1fb', '#0c447c'), 'ok': ('#eaf3de', '#27500a'),
                 'warning': ('#faeeda', '#633806'), 'error': ('#fcebeb', '#791f1f')}


def set_level(widget: QtWidgets.QWidget, level: str) -> None:
    background, text = LEVEL_COLOURS[level]
    widget.setStyleSheet(f'background: {background}; color: {text}; border-radius: 4px; padding: 3px 8px;')


def colour_icon(colour: str) -> QtGui.QIcon:
    pixmap = QtGui.QPixmap(12, 12)
    pixmap.fill(QtGui.QColor(to_hex(colour)))
    return QtGui.QIcon(pixmap)


# =============================================================================== numbers
def format_value(value, kind: str = 'auto') -> str:
    """
    Text of a number: 'int' 12 · 'count' 1 013 488 · 'sci' 4.01e19 · 'fixed1' 62.4 · 'sig3' 0.00986
    · 'text' as is · 'auto' chosen from the value. Unknown (NaN / None) is shown as '–'.
    """
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return '–'
    if isinstance(value, str) or kind == 'text':
        return str(value)
    value = float(value)
    if kind == 'int':
        return f'{value:.0f}'
    if kind == 'count':
        return f'{value:,.0f}'.replace(',', ' ')
    if kind == 'sci' or (kind == 'auto' and value != 0 and (abs(value) >= 1e6 or abs(value) < 1e-3)):
        mantissa, exponent = f'{value:.2e}'.split('e')
        return f'{mantissa}e{int(exponent)}' if value else '0'
    if kind.startswith('fixed'):
        return f'{value:.{int(kind[5:])}f}'
    if kind.startswith('sig'):
        return f'{value:.{int(kind[3:])}g}'
    return f'{value:.0f}' if value.is_integer() else f'{value:.4g}'


# column of a DataFrame -> (header, format, tooltip)
COLUMNS = {
    'supercycle': ('Supercycle', 'text', ''),
    'facility': ('Facility', 'text', ''),
    'machine': ('Machine', 'text', 'Machine that delivers the beam'),
    'cycle': ('Cycle', 'text', ''),
    'destination': ('Destination', 'text', ''),
    'kind': ('Beam', 'text', 'main beam of the cycle, or a parasitic bunch sent elsewhere'),
    'share_%': ('Share [%]', 'sig4', 'Share of the run. Double-click to change it (unlocked)'),
    'length_s': ('Length [s]', 'fixed1', ''),
    'repetitions': ('Played', 'count', 'Times the supercycle is played over the run'),
    'cycles_per_supercycle': ('Cycles', 'int', 'Cycles per repetition of the supercycle'),
    'protons_per_supercycle': ('Protons', 'sci', 'Protons per repetition of the supercycle'),
    'flux_p_per_s': ('Flux [p/s]', 'sci', 'While the delivering machine has beam'),
    'current_uA': ('Current [µA]', 'sig3', 'While the delivering machine has beam'),
    'cycles_per_run': ('Cycles / run', 'count', ''),
    'cycles_per_day': ('Cycles / day', 'count', ''),
    'protons_per_run': ('Protons / run', 'sci', ''),
    'average_flux_p_per_s': ('Avg. flux [p/s]', 'sci', 'Averaged over the supercycles included in the averages'),
    'average_current_uA': ('Avg. current [µA]', 'sig3', 'Averaged over the supercycles included in the averages'),
    'intensity': ('Intensity [p]', 'sci', 'Particles per cycle. Double-click to change it (unlocked)'),
    'transmission': ('Transmission', 'sig3', 'Fraction reaching the destination. Double-click to change it (unlocked)'),
    'delivered': ('Delivered [p]', 'sci', 'Intensity × transmission, per cycle'),
}

# figures of merit of each facility: these cells are shown in bold
_FLUX = {'flux_p_per_s', 'average_flux_p_per_s'}
_COUNTS = {'cycles_per_supercycle', 'cycles_per_run', 'cycles_per_day'}
_COUNTS_AND_PROTONS = _COUNTS | {'protons_per_supercycle', 'protons_per_run'}
KEY_COLUMNS = {
    'ISOLDE': {'current_uA', 'average_current_uA'},
    'nTOF': _FLUX, 'EAST_T8': _FLUX, 'EAST_T9': _FLUX, 'EAST_TN': _FLUX,
    'NorthArea': _COUNTS_AND_PROTONS, 'SHiP': _COUNTS_AND_PROTONS,
    'AWAKE': _COUNTS_AND_PROTONS, 'HiRadMat': _COUNTS_AND_PROTONS, 'LHC': _COUNTS,
}


def is_key_value(record: dict, column: str) -> bool:
    """Is this cell a figure of merit of the facility of its row?"""
    return column in KEY_COLUMNS.get(record.get('facility'), ())


def beam_table(schedule) -> pd.DataFrame:
    """One row per beam of every cycle type (main and parasitic), with the cycles played per run."""
    played = schedule.cycle_table().set_index('cycle')['cycles_per_run'].to_dict()
    rows = []
    for cycle in schedule.catalogue.cycles.values():
        for beam in cycle.beams:
            rows.append({'cycle': cycle.key, 'destination': beam.destination,
                         'kind': 'main' if beam is cycle.beam else 'parasitic',
                         'intensity': beam.intensity, 'transmission': beam.transmission,
                         'delivered': beam.delivered, 'cycles_per_run': played.get(cycle.key, 0.0)})
    return pd.DataFrame(rows)


class _Item(QtWidgets.QTableWidgetItem):
    """Table cell that sorts by its raw value (numbers as numbers, unknown first)."""

    def __lt__(self, other):
        return self.data(SORT_ROLE) < other.data(SORT_ROLE)


class DataTable(QtWidgets.QTableWidget):
    """
    Table of a DataFrame. Click a header to sort (sortable tables); Ctrl+C copies the selected
    cells; right-click for Copy table / Export CSV. Cells of `editable` columns can be edited:
    connect itemChanged and read the row with record(row).
    """

    def __init__(self, sortable: bool = True):
        super().__init__()
        self.sortable = sortable
        self.records = []
        self.columns = []
        self.frame = pd.DataFrame()
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(22)
        self.setAlternatingRowColors(True)
        self.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.DoubleClicked)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self.extra_actions = None       # optional: function(row) -> [(menu text, callback)] for the right-click menu

    def set_frame(self, frame: pd.DataFrame, headers=None, editable=(), bold: Callable = is_key_value) -> None:
        """Show frame. headers: list replacing those of COLUMNS; bold(record, column) -> bool."""
        self.blockSignals(True)
        self.setSortingEnabled(False)                 # filling a sorted table scrambles the rows
        self.frame = frame.reset_index(drop=True)
        self.columns = list(self.frame.columns)
        self.records = self.frame.to_dict('records')
        self.setColumnCount(len(self.columns))
        self.setRowCount(len(self.records))
        for col, name in enumerate(self.columns):
            header, _, tip = COLUMNS.get(name, (name, 'auto', ''))
            item = QtWidgets.QTableWidgetItem(headers[col] if headers else header)
            item.setToolTip(tip)
            self.setHorizontalHeaderItem(col, item)
        for row, record in enumerate(self.records):
            for col, name in enumerate(self.columns):
                value = record[name]
                kind = COLUMNS.get(name, (name, 'auto', ''))[1]
                item = _Item(format_value(value, kind))
                numeric = not isinstance(value, str) and value is not None
                number = float(value) if numeric else math.nan
                item.setData(SORT_ROLE, (-math.inf if math.isnan(number) else number) if numeric else str(value))
                if numeric:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
                if name in editable:
                    flags |= Qt.ItemFlag.ItemIsEditable
                item.setFlags(flags)
                if bold(record, name):
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.setItem(row, col, item)
        self.resizeColumnsToContents()
        self.setSortingEnabled(self.sortable)
        self.blockSignals(False)

    def record(self, row: int) -> dict:
        """The DataFrame row shown at a table row (tables that can be edited are not sortable)."""
        return self.records[row]

    def keyPressEvent(self, event):
        if event.matches(QtGui.QKeySequence.StandardKey.Copy):
            self.copy(selection=True)
        else:
            super().keyPressEvent(event)

    def copy(self, selection: bool = False) -> None:
        """Copy the selected cells (or the whole table) as tab-separated text."""
        cells = self.selectedIndexes() if selection else []
        rows = sorted({i.row() for i in cells}) or range(self.rowCount())
        cols = sorted({i.column() for i in cells}) or range(self.columnCount())
        lines = ['\t'.join(self.horizontalHeaderItem(c).text() for c in cols)]
        lines += ['\t'.join(self.item(r, c).text() for c in cols) for r in rows]
        QtWidgets.QApplication.clipboard().setText('\n'.join(lines))

    def _context_menu(self, position) -> None:
        menu = QtWidgets.QMenu(self)
        row = self.rowAt(position.y())
        if self.extra_actions is not None and row >= 0:
            for text, callback in self.extra_actions(row):
                menu.addAction(text).triggered.connect(callback)
            menu.addSeparator()
        menu.addAction('Copy selection').triggered.connect(lambda: self.copy(selection=True))
        menu.addAction('Copy table').triggered.connect(lambda: self.copy())
        menu.addAction('Export CSV…').triggered.connect(self._export_csv)
        menu.exec(self.viewport().mapToGlobal(position))

    def _export_csv(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, 'Export table', 'table.csv', 'CSV (*.csv)')
        if path:
            self.frame.to_csv(path, index=False)


# =============================================================================== key numbers
@dataclass
class KpiValue:
    value: float          # NaN if unknown
    text: str
    level: str = 'info'   # 'info' or 'ok' / 'error' against a limit
    detail: str = ''      # added to the tooltip


def facility_number(facility: str, column: str, kind: str, unit: str = '') -> Callable:
    """A value of Schedule.facility_table() for one facility (0 if the scenario does not deliver to it)."""
    def compute(schedule: Schedule) -> KpiValue:
        table = schedule.facility_table().set_index('facility')
        value = float(table.loc[facility, column]) if facility in table.index else 0.0
        return KpiValue(value, f'{format_value(value, kind)} {unit}'.strip())
    return compute


def sps_power(schedule: Schedule) -> KpiValue:
    """Highest supercycle-averaged SPS magnet power, against the limit of the catalogue."""
    powers = {name: sc.average_power_MW('SPS') for name, sc in schedule.supercycles.items()}
    if not powers:
        return KpiValue(math.nan, '–')
    worst = max(powers, key=powers.get)
    limit = schedule.catalogue.machines['SPS'].average_power_limit_MW
    detail = '\n'.join(f'{name}: {p:.1f} MW' for name, p in powers.items())
    return KpiValue(powers[worst], f'{powers[worst]:.1f} / {limit:g} MW',
                    'error' if powers[worst] > limit else 'ok', f'highest: {worst}\n{detail}')


AVERAGED = 'averaged over the supercycles included in the averages'
KPIS = [   # (label, function schedule -> KpiValue, tooltip)
    ('ISOLDE current', facility_number('ISOLDE', 'average_current_uA', 'fixed2', 'µA'), f'ISOLDE average current, {AVERAGED}'),
    ('nTOF flux', facility_number('nTOF', 'average_flux_p_per_s', 'sci', 'p/s'),
     f'nTOF average flux (dedicated TOF cycles + parasitic bunch of every EAST cycle), {AVERAGED}'),
    ('East T8 flux', facility_number('EAST_T8', 'average_flux_p_per_s', 'sci', 'p/s'), f'Average flux, {AVERAGED}'),
    ('East T9 flux', facility_number('EAST_T9', 'average_flux_p_per_s', 'sci', 'p/s'), f'Average flux, {AVERAGED}'),
    ('East TN flux', facility_number('EAST_TN', 'average_flux_p_per_s', 'sci', 'p/s'), f'Average flux, {AVERAGED}'),
    ('SHiP PoT / run', facility_number('SHiP', 'protons_per_run', 'sci'), 'Protons on the SHiP target over the run'),
    ('NA spills / run', facility_number('NorthArea', 'cycles_per_run', 'count'), 'North Area spills over the run'),
    ('SPS power', sps_power, 'Highest supercycle-averaged SPS magnet power, against the limit'),
]


class KpiStrip(QtWidgets.QWidget):
    """One small tile per key number."""

    def __init__(self):
        super().__init__()
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tiles = []
        for label, _, _ in KPIS:
            tile = QtWidgets.QLabel()
            tile.setTextFormat(Qt.TextFormat.RichText)
            layout.addWidget(tile, stretch=1)
            self.tiles.append(tile)

    def show_schedule(self, schedule: Schedule) -> None:
        for tile, (label, compute, tip) in zip(self.tiles, KPIS):
            result = compute(schedule)
            tile.setText(f'<span style="font-size:11px">{label}</span><br>'
                         f'<span style="font-size:14px; font-weight:600">{result.text}</span>')
            tile.setToolTip(tip + (f'\n\n{result.detail}' if result.detail else ''))
            set_level(tile, result.level)


# =============================================================================== palette of cycles
class _CycleList(QtWidgets.QListWidget):
    """Cycles of one machine; dragging an item carries its key (e.g. 'SPS.SFTPRO') as text."""

    def mimeData(self, items):
        data = QtCore.QMimeData()
        data.setText(items[0].data(SORT_ROLE) or '')
        return data


class Palette(QtWidgets.QWidget):
    """
    Search box + one list per machine, cycles grouped under the destination of their beam.
    Drag a cycle onto the grid; double-click calls on_double_click(key).
    """

    def __init__(self, on_double_click: Callable):
        super().__init__()
        self.on_double_click = on_double_click
        self.catalogue = None
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText('Search cycles')
        self.search.textChanged.connect(self._filter)
        self.tabs = QtWidgets.QTabWidget()
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.search)
        layout.addWidget(self.tabs)

    def set_catalogue(self, catalogue) -> None:
        if catalogue is self.catalogue:
            return
        self.catalogue = catalogue
        self.tabs.clear()
        for machine in reversed(list(catalogue.machines)):       # SPS first
            cycles = _CycleList()
            cycles.setDragEnabled(True)
            cycles.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            cycles.itemDoubleClicked.connect(self._double_clicked)
            groups = {}
            for cycle in catalogue.cycles_of(machine):
                group = 'Downtime' if cycle.downtime else cycle.beam.destination if cycle.beam else 'No beam out'
                groups.setdefault(group, []).append(cycle)
            for group, members in groups.items():
                heading = QtWidgets.QListWidgetItem(group)
                heading.setFlags(Qt.ItemFlag.ItemIsEnabled)          # not selectable, not draggable
                font = heading.font()
                font.setBold(True)
                heading.setFont(font)
                cycles.addItem(heading)
                for cycle in members:
                    item = QtWidgets.QListWidgetItem(colour_icon(cycle.colour), f'{cycle.id}  ({cycle.length_bp} BP)')
                    item.setData(SORT_ROLE, cycle.key)
                    beams = ', '.join(f'{b.destination} {format_value(b.intensity, "sci")} p' for b in cycle.beams)
                    item.setToolTip(f'{cycle.key}: {cycle.length_bp} BP\nbeams: {beams or "none"}\n'
                                    f'injections: {", ".join(i.cycle for i in cycle.injections) or "none"}')
                    cycles.addItem(item)
            self.tabs.addTab(cycles, machine)
        self._filter(self.search.text())

    def _double_clicked(self, item) -> None:
        key = item.data(SORT_ROLE)
        if key:                                                  # not a heading
            self.on_double_click(key)

    def _filter(self, text: str) -> None:
        """Show the cycles whose key contains text (headings stay)."""
        for index in range(self.tabs.count()):
            cycles = self.tabs.widget(index)
            for row in range(cycles.count()):
                key = cycles.item(row).data(SORT_ROLE)
                cycles.item(row).setHidden(bool(key) and text.lower() not in key.lower())


# =============================================================================== dialogs
def _form_dialog(parent, title: str, rows: list) -> QtWidgets.QDialog:
    """Dialog with a form of (label, widget) rows and OK / Cancel."""
    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle(title)
    form = QtWidgets.QFormLayout(dialog)
    for label, widget in rows:
        form.addRow(label, widget)
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                         | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    return dialog


def ask_new_scenario(parent, templates: dict, hours: float):
    """(name, run length, template Schedule or None), or None if cancelled."""
    name = QtWidgets.QLineEdit('new scenario')
    template = QtWidgets.QComboBox()
    template.addItems(['(empty)'] + list(templates))
    length = QtWidgets.QDoubleSpinBox()
    length.setRange(1, 20000)
    length.setSuffix(' h')
    length.setValue(hours)
    dialog = _form_dialog(parent, 'New scenario', [('Name:', name), ('Start from:', template), ('Run length:', length)])
    if not dialog.exec() or not name.text().strip():
        return None
    return name.text().strip(), length.value(), templates.get(template.currentText())


def ask_new_supercycle(parent, templates: dict, basic_period_s: float):
    """(name, period in BP, share, template Supercycle or None), or None if cancelled."""
    name = QtWidgets.QLineEdit('New supercycle')
    template = QtWidgets.QComboBox()
    template.addItems(['(empty)'] + list(templates))
    period = QtWidgets.QSpinBox()
    period.setRange(1, 500)
    period.setValue(36)
    period.setSuffix(f' BP  (× {basic_period_s:g} s)')
    share = QtWidgets.QDoubleSpinBox()
    share.setRange(0, 100)
    share.setDecimals(3)
    share.setSuffix(' %')
    dialog = _form_dialog(parent, 'New supercycle', [('Name:', name), ('Start from:', template),
                                                     ('Period (empty only):', period), ('Share of the run:', share)])
    if not dialog.exec() or not name.text().strip():
        return None
    return name.text().strip(), period.value(), share.value(), templates.get(template.currentText())


# =============================================================================== message bar
class MessageBar(QtWidgets.QLabel):
    """Result of the last action. Info fades after 4 s; warnings and errors stay until the next message (click to hide)."""

    def __init__(self):
        super().__init__()
        self.setWordWrap(True)
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text: str, level: str = 'info') -> None:
        self.setText(text)
        set_level(self, level)
        self.show()
        self.timer.stop()
        if level == 'info':
            self.timer.start(4000)

    def mousePressEvent(self, event):
        self.hide()
