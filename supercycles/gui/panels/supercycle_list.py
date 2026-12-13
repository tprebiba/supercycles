"""
The supercycles of the scenario: click a row to show it. Unlocked: double-click a name or a share
to change it, tick 'Avg.' to include it in the averages, and the buttons / right-click menu add,
duplicate, remove, reorder and rescale.
"""
from matplotlib.backends.qt_compat import QtGui, QtWidgets

from supercycles.gui.common import LEVEL_COLOURS, Qt, set_level
from supercycles.gui.panels import Panel
from supercycles.gui.tables import format_value

# (header, column of Schedule.supercycle_table(), format, tooltip)
COLUMNS = [('Supercycle', 'supercycle', 'text', 'Double-click to rename (unlocked)'),
           ('Share [%]', 'share_%', 'sig4', 'Share of the run. Double-click to change it (unlocked)'),
           ('Length [s]', 'length_s', 'fixed1', ''),
           ('BP', 'period_bp', 'int', 'Length in basic periods'),
           ('Played', 'repetitions', 'count', 'Times played over the run'),
           ('Hours', 'hours', 'fixed0', 'Hours of the run'),
           ('Avg.', 'in_averages', 'check', 'Included in the averaged fluxes and currents')]
NAME, SHARE, AVERAGES = 0, 1, 6


class SupercycleListPanel(Panel):

    def __init__(self, controller, editor, window):
        super().__init__(controller)
        self.editor = editor
        self.window = window                       # for the 'Add supercycle' dialog and the actions
        self._filling = False
        self._names = []

        self.table = QtWidgets.QTableWidget()
        self.table.setColumnCount(len(COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        for col, (header, _, _, tip) in enumerate(COLUMNS):
            item = QtWidgets.QTableWidgetItem(header)
            item.setToolTip(tip)
            self.table.setHorizontalHeaderItem(col, item)
        self.table.horizontalHeader().setSectionResizeMode(NAME, QtWidgets.QHeaderView.ResizeMode.Stretch)

        self.total = QtWidgets.QLabel()
        self.buttons = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.buttons)
        row.setContentsMargins(0, 0, 0, 0)
        for key, text in [('sc_new', 'Add…'), ('sc_duplicate', 'Duplicate'), ('sc_remove', 'Remove'),
                          ('sc_up', '↑'), ('sc_down', '↓'), ('rescale', 'Rescale to 100 %')]:
            button = QtWidgets.QToolButton()
            button.setDefaultAction(window.actions[key])
            button.setText(text)                       # shorter than the menu text
            row.addWidget(button)
        row.addStretch()

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table, stretch=1)
        layout.addWidget(self.total)
        layout.addWidget(self.buttons)

        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.itemChanged.connect(self._item_changed)
        self.table.customContextMenuRequested.connect(self._context_menu)
        for signal in (controller.scenario_changed, controller.current_changed, controller.state_changed):
            signal.connect(self.update_view)
        controller.selection_changed.connect(self._select_row)

    # ------------------------------------------------------------------ drawing
    def refresh(self) -> None:
        s = self.controller.schedule
        locked = self.controller.entry.locked
        table = s.supercycle_table()
        self._names = list(table['supercycle'])
        limit = s.catalogue.max_supercycle_length_s
        self._filling = True
        self.table.setRowCount(len(table))
        for row, record in enumerate(table.to_dict('records')):
            name = record['supercycle']
            for col, (_, column, kind, _) in enumerate(COLUMNS):
                if kind == 'check':
                    item = QtWidgets.QTableWidgetItem()
                    item.setCheckState(Qt.CheckState.Checked if record[column] else Qt.CheckState.Unchecked)
                    flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
                    if not locked:
                        flags |= Qt.ItemFlag.ItemIsUserCheckable
                    item.setFlags(flags)
                else:
                    item = QtWidgets.QTableWidgetItem(format_value(record[column], kind))
                    if kind != 'text':
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
                    if not locked and col in (NAME, SHARE):
                        flags |= Qt.ItemFlag.ItemIsEditable
                    item.setFlags(flags)
                if col == SHARE:
                    item.setToolTip(f'{s.time_shares[name]:.10g} %')       # full precision
                if column == 'length_s' and record[column] > limit:
                    item.setForeground(QtGui.QColor(LEVEL_COLOURS['error'][1]))
                    item.setToolTip(f'longer than the {limit:g} s limit')
                self.table.setItem(row, col, item)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(NAME, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self._filling = False
        self._select_row()

        total = s.total_share
        good = abs(total - 100) < 1e-6
        self.total.setText(f'Total {total:.6g} %' + ('' if good else '  – the shares do not sum to 100 %'))
        set_level(self.total, 'ok' if good else 'error')
        self.buttons.setVisible(not locked)
        triggers = QtWidgets.QAbstractItemView.EditTrigger
        self.table.setEditTriggers(triggers.NoEditTriggers if locked
                                   else triggers.DoubleClicked | triggers.EditKeyPressed)

    def _select_row(self) -> None:
        name = self.controller.selected_name
        if name in self._names:
            self._filling = True
            self.table.selectRow(self._names.index(name))
            self._filling = False

    # ------------------------------------------------------------------ user actions
    def _selection_changed(self) -> None:
        if self._filling:
            return
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.controller.select_supercycle(self._names[rows[0].row()])

    def _item_changed(self, item: QtWidgets.QTableWidgetItem) -> None:
        """Edited cell: name, share or the 'Avg.' tick."""
        if self._filling:
            return
        name = self._names[item.row()]
        if item.column() == NAME:
            self.editor.rename_supercycle(name, item.text().strip())
        elif item.column() == SHARE:
            if item.text() == format_value(self.controller.schedule.time_shares[name], 'sig4'):
                return                  # not changed (the cell shows the share rounded to 4 digits)
            try:
                share = float(item.text().replace('%', ''))
            except ValueError:
                self.controller.message.emit(f'{item.text()!r} is not a share in %', 'error')
                self.update_view()
                return
            self.editor.set_share(name, share)
        elif item.column() == AVERAGES:
            checked = item.checkState() == Qt.CheckState.Checked
            if checked != (name not in self.controller.schedule.not_in_averages):
                self.editor.set_in_averages(name, checked)
        self.update_view()          # also after a refused edit: show the values of the scenario again

    def _context_menu(self, position) -> None:
        menu = QtWidgets.QMenu(self)
        for key in ['sc_new', 'sc_duplicate', 'sc_remove', None, 'sc_up', 'sc_down', None, 'rescale']:
            if key is None:
                menu.addSeparator()
            else:
                menu.addAction(self.window.actions[key])
        menu.exec(self.table.viewport().mapToGlobal(position))
