"""
Tables of the GUI: how each column is shown (COLUMNS), and a read-only table widget for any
pandas DataFrame (DataTable): sortable, with copy (Ctrl+C) and CSV export in its right-click menu.

To change a header, a unit, a number format or a tooltip, edit COLUMNS: every table of the GUI
that shows that column follows.
"""
import math
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from matplotlib.backends.qt_compat import QtCore, QtGui, QtWidgets

from supercycles.gui.common import Qt, enum_value


# ---------------------------------------------------------------------------
# Number formats
# ---------------------------------------------------------------------------
def format_value(value, kind: str = 'auto') -> str:
    """
    Text of a table cell. kind:
        'text'      as is
        'int'       12
        'count'     1 013 488      (thousands separated by thin spaces)
        'sci'       4.01e19        (protons, fluxes)
        'fixed0/1/2' 62 / 62.4 / 62.40
        'sig3/sig4' 3 or 4 significant digits (0.00986, 16.64)
        'auto'      a reasonable choice from the value itself
    NaN / None is shown as '–' (unknown, e.g. a beam without intensity in the catalogue).
    """
    if value is None or (isinstance(value, float) and math.isnan(value)) or value is pd.NA:
        return '–'
    if isinstance(value, str) or kind == 'text':
        return str(value)
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    value = float(value)
    if kind == 'int':
        return f'{value:.0f}'
    if kind == 'count':
        return f'{value:,.0f}'.replace(',', ' ')
    if kind == 'sci':
        if value == 0:
            return '0'
        mantissa, exponent = f'{value:.2e}'.split('e')
        return f'{mantissa}e{int(exponent)}'
    if kind.startswith('fixed'):
        return f'{value:.{int(kind[5:])}f}'
    if kind.startswith('sig'):
        return f'{value:.{int(kind[3:])}g}'
    # auto
    if value.is_integer() and abs(value) < 1e6:
        return f'{value:.0f}'
    if abs(value) >= 1e6 or abs(value) < 1e-3:
        return format_value(value, 'sci')
    return f'{value:.4g}'


@dataclass(frozen=True)
class Column:
    header: str
    kind: str = 'auto'          # see format_value
    tooltip: str = ''


# Columns of the tables of Supercycle / Schedule / compare_schedules, by DataFrame column name.
# Columns that are not here are shown with their own name and the 'auto' format.
COLUMNS = {
    # supercycles
    'supercycle': Column('Supercycle', 'text'),
    'share_%': Column('Share [%]', 'sig4', 'Share of the run given to the supercycle'),
    'share of run [%]': Column('Share [%]', 'sig4', 'Share of the run given to the supercycle'),
    'length_s': Column('Length [s]', 'fixed1'),
    'period_bp': Column('BP', 'int', 'Length in basic periods (1.2 s)'),
    'repetitions': Column('Played', 'count', 'Times the supercycle is played over the run'),
    'hours': Column('Hours', 'fixed0', 'Hours of the run given to the supercycle'),
    'in_averages': Column('Avg.', 'text', 'Included in the averaged fluxes and currents'),
    # facilities
    'facility': Column('Facility', 'text'),
    'machine': Column('Machine', 'text', 'Machine that delivers the beam'),
    'cycle': Column('Cycle', 'text'),
    'cycles_per_supercycle': Column('Cycles', 'int', 'Cycles per repetition of the supercycle'),
    'protons_per_supercycle': Column('Protons', 'sci', 'Protons delivered per repetition of the supercycle'),
    'flux_p_per_s': Column('Flux [p/s]', 'sci', 'While the delivering machine has beam'),
    'current_uA': Column('Current [µA]', 'sig3', 'While the delivering machine has beam'),
    'cycles_per_run': Column('Cycles / run', 'count'),
    'cycles_per_day': Column('Cycles / day', 'count'),
    'protons_per_run': Column('Protons / run', 'sci'),
    'average_flux_p_per_s': Column('Avg. flux [p/s]', 'sci',
                                   'Averaged over the supercycles included in the averages'),
    'average_current_uA': Column('Avg. current [µA]', 'sig3',
                                 'Averaged over the supercycles included in the averages'),
    # key numbers (Compare tab)
    'Key number': Column('Key number', 'text'),
    'A': Column('A', 'text'),
    'B': Column('B', 'text'),
    'Change': Column('Change (B − A)', 'auto'),
    'Change [%]': Column('Change [%]', 'fixed1'),
    # run
    'quantity': Column('Quantity', 'text'),
    'value': Column('Value', 'sig4'),
    'availability_%': Column('Availability [%]', 'fixed1'),
    'downtime_hours': Column('Downtime [h]', 'fixed0'),
}
# suffixes added by compare_schedules: '<column> A', '<column> B', '<column> change', '<column> change %'
COMPARE_SUFFIXES = {' A': 'A', ' B': 'B', ' change %': 'Change [%]', ' change': 'Change'}


def column_spec(name: str) -> Column:
    """How to show a DataFrame column (also the A / B / change columns of a comparison)."""
    if name in COLUMNS:
        return COLUMNS[name]
    for suffix, label in COMPARE_SUFFIXES.items():
        if name.endswith(suffix) and name[:-len(suffix)] in COLUMNS:
            base = COLUMNS[name[:-len(suffix)]]
            kind = 'fixed1' if suffix == ' change %' else base.kind
            return Column(f'{base.header}: {label}' if label not in ('A', 'B') else f'{base.header} {label}',
                          kind, base.tooltip)
    return Column(name)


# ---------------------------------------------------------------------------
# Model and view
# ---------------------------------------------------------------------------
DISPLAY, ALIGN, TOOLTIP, FOREGROUND = (enum_value(Qt.ItemDataRole.DisplayRole),
                                       enum_value(Qt.ItemDataRole.TextAlignmentRole),
                                       enum_value(Qt.ItemDataRole.ToolTipRole),
                                       enum_value(Qt.ItemDataRole.ForegroundRole))
SORT = enum_value(Qt.ItemDataRole.UserRole)       # raw value, used to sort numbers as numbers
HORIZONTAL = enum_value(Qt.Orientation.Horizontal)


class DataFrameModel(QtCore.QAbstractTableModel):
    """Read-only Qt model of a DataFrame (the index is ignored)."""

    def __init__(self):
        super().__init__()
        self.frame = pd.DataFrame()
        self.specs = []
        self.headers = []
        self.cell_colours = {}            # (row, column) -> colour of the text

    def set_frame(self, frame: pd.DataFrame, headers: Optional[list] = None) -> None:
        self.beginResetModel()
        self.frame = frame.reset_index(drop=True)
        self.specs = [column_spec(str(c)) for c in self.frame.columns]
        self.headers = headers or [spec.header for spec in self.specs]
        self.cell_colours = {}
        self.endResetModel()

    def rowCount(self, parent=QtCore.QModelIndex()):
        return len(self.frame)

    def columnCount(self, parent=QtCore.QModelIndex()):
        return len(self.frame.columns)

    def data(self, index, role=DISPLAY):
        role = enum_value(role)
        value = self.frame.iat[index.row(), index.column()]
        numeric = not isinstance(value, str) and value is not None
        if role == DISPLAY:
            return format_value(value, self.specs[index.column()].kind)
        if role == SORT:
            if not numeric:
                return str(value)
            number = float(value) if value is not pd.NA else float('nan')
            return -math.inf if math.isnan(number) else number
        if role == ALIGN and numeric:
            return enum_value(Qt.AlignmentFlag.AlignRight) | enum_value(Qt.AlignmentFlag.AlignVCenter)
        if role == FOREGROUND and (index.row(), index.column()) in self.cell_colours:
            return QtGui.QBrush(QtGui.QColor(self.cell_colours[(index.row(), index.column())]))
        return None

    def headerData(self, section, orientation, role=DISPLAY):
        if enum_value(orientation) != HORIZONTAL:
            return None
        role = enum_value(role)
        if role == DISPLAY:
            return self.headers[section]
        if role == TOOLTIP and self.specs[section].tooltip:
            return self.specs[section].tooltip
        return None


class DataTable(QtWidgets.QTableView):
    """
    Read-only table of a DataFrame. Click a header to sort (when sortable); right-click for
    Copy / Copy table / Export CSV. Ctrl+C copies the selected cells (tab separated, pastes
    into a spreadsheet).
    """

    def __init__(self, sortable: bool = True):
        super().__init__()
        self.model_ = DataFrameModel()
        self.proxy = QtCore.QSortFilterProxyModel()
        self.proxy.setSourceModel(self.model_)
        self.proxy.setSortRole(SORT)
        self.setModel(self.proxy)
        self.setSortingEnabled(sortable)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(22)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectItems)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)

    def set_frame(self, frame: pd.DataFrame, headers: Optional[list] = None) -> None:
        self.model_.set_frame(frame, headers)
        self.proxy.sort(-1)                                   # back to the order of the DataFrame
        self.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.resizeColumnsToContents()

    def colour_cell(self, row: int, column: int, colour: str) -> None:
        """Text colour of one cell (row and column of the DataFrame)."""
        self.model_.cell_colours[(row, column)] = colour

    # ------------------------------------------------------------------ copy / export
    def keyPressEvent(self, event):
        if event.matches(QtGui.QKeySequence.StandardKey.Copy):
            self.copy_selection()
        else:
            super().keyPressEvent(event)

    def _as_text(self, rows, columns) -> str:
        lines = ['\t'.join(self.model_.headers[c] for c in columns)]
        for r in rows:
            lines.append('\t'.join(str(self.proxy.index(r, c).data()) for c in columns))
        return '\n'.join(lines)

    def copy_selection(self) -> None:
        indexes = self.selectedIndexes()
        if not indexes:
            return self.copy_all()
        rows = sorted({i.row() for i in indexes})
        columns = sorted({i.column() for i in indexes})
        QtWidgets.QApplication.clipboard().setText(self._as_text(rows, columns))

    def copy_all(self) -> None:
        QtWidgets.QApplication.clipboard().setText(
            self._as_text(range(self.proxy.rowCount()), range(self.proxy.columnCount())))

    def export_csv(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, 'Export table', 'table.csv', 'CSV files (*.csv)')
        if path:
            self.model_.frame.to_csv(path if path.endswith('.csv') else path + '.csv', index=False)

    def _context_menu(self, position) -> None:
        menu = QtWidgets.QMenu(self)
        menu.addAction('Copy selection', self.copy_selection)
        menu.addAction('Copy table', self.copy_all)
        menu.addAction('Export CSV…', self.export_csv)
        menu.exec(self.viewport().mapToGlobal(position))
