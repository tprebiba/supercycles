"""
Main window.

    +---------------------------------------------------------------------------------+
    | menus, toolbar                                                                   |
    | scenario: [drop-down]  origin, description                       [lock button]  |
    | message bar (result of the last action)                                          |
    | key numbers                                                                      |
    +--------------------------+------------------------------------------------------+
    | Run                      | tabs: Supercycle | Facilities | Beams |               |
    | Supercycles (list)       |       Time sharing | Compare                          |
    +--------------------------+------------------------------------------------------+

The window only shows the Editor (editor.py) and forwards what the user does to it. After every
change the Editor calls refresh(): the header, the key numbers and the left column are redrawn,
and the tab on screen; the other tabs are redrawn when they are opened.
"""
import os

import matplotlib
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.backends.qt_compat import QtCore, QtGui, QtWidgets
from matplotlib.figure import Figure

from supercycles.catalogue import load_catalogue
from supercycles.gui.compare import ComparePanel
from supercycles.gui.editor import Editor
from supercycles.gui.grid import Grid
from supercycles.gui.widgets import (QAction, DataTable, KpiStrip, MessageBar, Palette, Qt, ask_new_scenario,
                                     ask_new_supercycle, beam_table, colour_icon, set_level)
from supercycles.plotting import plot_magnet_current

REPOSITORY = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def toolbar_for(canvas, parent) -> NavigationToolbar2QT:
    """matplotlib toolbar (zoom, pan, save the figure) with small icons."""
    toolbar = NavigationToolbar2QT(canvas, parent, coordinates=False)
    toolbar.setIconSize(QtCore.QSize(16, 16))
    return toolbar


def group(title: str, widget: QtWidgets.QWidget) -> QtWidgets.QGroupBox:
    box = QtWidgets.QGroupBox(title)
    QtWidgets.QVBoxLayout(box).addWidget(widget)
    return box


class ScenarioViewer(QtWidgets.QMainWindow):

    def __init__(self, scenario_modules: dict, initial: str = None, files=()):
        super().__init__()
        self.messages = MessageBar()
        self.editor = Editor(scenario_modules, notify=self.messages.show_message, changed=self.refresh,
                             ask=self._ask)
        self.stale = set()                      # tabs to redraw when opened
        self._filling = False                   # True while widgets are filled (their signals are ignored)
        self._build_menus()
        self._build_window()
        for path in files:
            self.open_file(path)
        self.editor.show(initial if initial in self.editor.open else next(iter(self.editor.open)))
        screen = QtWidgets.QApplication.primaryScreen().availableGeometry()
        self.resize(min(1440, int(0.96 * screen.width())), min(880, int(0.92 * screen.height())))

    # ================================================================== building
    def _action(self, menu, text: str, slot, shortcut: str = '', toolbar: bool = False) -> QAction:
        action = QAction(text, self)
        if shortcut:
            action.setShortcut(QtGui.QKeySequence(shortcut))
            action.setToolTip(f'{text}  ({shortcut})')
        action.triggered.connect(lambda checked=False: slot())
        menu.addAction(action)
        if toolbar:
            self.toolbar.addAction(action)
        return action

    def _build_menus(self) -> None:
        e = self.editor
        self.toolbar = self.addToolBar('Main')
        self.toolbar.setMovable(False)
        file = self.menuBar().addMenu('&File')
        self._action(file, 'New scenario…', self.new_scenario, 'Ctrl+N')
        self._action(file, 'Open…', self.open_file_dialog, 'Ctrl+O')
        self._action(file, 'Save', self.save, 'Ctrl+S', toolbar=True)
        self._action(file, 'Save as…', self.save_as, 'Ctrl+Shift+S')
        file.addSeparator()
        self._action(file, 'Duplicate scenario (editable copy)', e.duplicate, 'Ctrl+D')
        self._action(file, 'Revert to saved', self.revert)
        self._action(file, 'Close scenario', self.close_scenario, 'Ctrl+W')
        edit = self.menuBar().addMenu('&Edit')
        self.lock_action = self._action(edit, 'Lock / unlock', lambda: e.set_locked(not e.entry.locked), 'Ctrl+E', True)
        self.undo_action = self._action(edit, 'Undo', e.undo, 'Ctrl+Z', toolbar=True)
        self.redo_action = self._action(edit, 'Redo', e.redo, 'Ctrl+Shift+Z', toolbar=True)
        sc = self.menuBar().addMenu('&Supercycle')
        self.list_actions = [
            self._action(sc, 'Add…', self.add_supercycle, 'Ctrl+Shift+N'),
            self._action(sc, 'Duplicate', e.duplicate_supercycle),
            self._action(sc, 'Remove', e.remove_supercycle),
            self._action(sc, '↑', lambda: e.move_supercycle(-1), 'Alt+Up'),
            self._action(sc, '↓', lambda: e.move_supercycle(+1), 'Alt+Down'),
            self._action(sc, 'Rescale to 100 %', e.rescale_shares)]
        view = self.menuBar().addMenu('&View')
        self._action(view, 'Compare scenarios', lambda: self.tabs.setCurrentWidget(self.compare), 'Ctrl+K', True)

    def _build_window(self) -> None:
        # header
        self.scenario = QtWidgets.QComboBox()
        self.scenario.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.scenario.activated.connect(lambda index: self.editor.show(self.scenario.itemData(index)))
        self.description = QtWidgets.QLabel()
        self.lock = QtWidgets.QPushButton()
        self.lock.clicked.connect(self.lock_action.trigger)
        header = QtWidgets.QHBoxLayout()
        header.addWidget(QtWidgets.QLabel('Scenario:'))
        header.addWidget(self.scenario)
        header.addWidget(self.description, stretch=1)
        header.addWidget(self.lock)
        self.kpis = KpiStrip()

        # left column: run (its natural height) and the list of supercycles (the rest)
        self.run_length = QtWidgets.QDoubleSpinBox()
        self.run_length.setRange(1, 20000)
        self.run_length.setSuffix(' h')
        self.run_length.setKeyboardTracking(False)
        self.run_length.editingFinished.connect(lambda: self.editor.set_run_length(self.run_length.value()))
        self.run_info = {key: QtWidgets.QLabel() for key in ['days', 'availability', 'averages', 'reference']}
        run = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(run)
        form.setContentsMargins(0, 0, 0, 0)
        length = QtWidgets.QHBoxLayout()
        length.addWidget(self.run_length)
        length.addWidget(self.run_info['days'], stretch=1)
        form.addRow('Run length:', length)
        form.addRow('Availability:', self.run_info['availability'])
        form.addRow('Not in averages:', self.run_info['averages'])
        form.addRow('Reference:', self.run_info['reference'])
        for label in self.run_info.values():
            label.setWordWrap(True)
        run_box = group('Run', run)
        run_box.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Maximum)

        self.supercycles = DataTable(sortable=False)
        self.supercycles.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.supercycles.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.supercycles.itemSelectionChanged.connect(self._supercycle_clicked)
        self.supercycles.itemChanged.connect(self._supercycle_edited)
        self.total = QtWidgets.QLabel()
        self.list_buttons = QtWidgets.QWidget()
        buttons = QtWidgets.QHBoxLayout(self.list_buttons)
        buttons.setContentsMargins(0, 0, 0, 0)
        for action in self.list_actions:
            button = QtWidgets.QToolButton()
            button.setDefaultAction(action)
            buttons.addWidget(button)
        buttons.addStretch()
        sc_list = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(sc_list)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in [self.supercycles, self.total, self.list_buttons]:
            layout.addWidget(widget)
        left = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(left)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(run_box)
        layout.addWidget(group('Supercycles', sc_list), stretch=1)

        # tabs
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._build_supercycle_tab(), 'Supercycle')
        self.facilities = DataTable()
        self.tabs.addTab(self.facilities, 'Facilities')
        self.beams = DataTable(sortable=False)
        self.beams.itemChanged.connect(self._beam_edited)
        self.beams.extra_actions = self._beam_menu
        self.only_played = QtWidgets.QCheckBox('Only cycles played in this scenario')
        self.only_played.setChecked(True)
        self.only_played.toggled.connect(self.draw_beams)
        beams = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(beams)
        layout.addWidget(self.only_played)
        layout.addWidget(self.beams)
        self.tabs.addTab(beams, 'Beams')
        self.sharing = Figure(figsize=(10, 6), dpi=100, layout='constrained')
        self.tabs.addTab(FigureCanvasQTAgg(self.sharing), 'Time sharing')
        self.compare = ComparePanel(self.editor)
        self.tabs.addTab(self.compare, 'Compare')
        self.tabs.currentChanged.connect(self._draw_current_tab)

        split = QtWidgets.QSplitter()
        split.addWidget(left)
        split.addWidget(self.tabs)
        split.setSizes([400, 1040])
        central = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(central)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.addLayout(header)
        layout.addWidget(self.messages)
        layout.addWidget(self.kpis)
        layout.addWidget(split, stretch=1)
        self.setCentralWidget(central)

    def _build_supercycle_tab(self) -> QtWidgets.QWidget:
        """Palette | period and fill above the grid, validate() banner, SPS current, what one repetition delivers."""
        self.palette = Palette(on_double_click=self.editor.append_cycle)
        self.period = QtWidgets.QSpinBox()
        self.period.setRange(1, 500)
        self.period.setSuffix(' BP')
        self.period.setKeyboardTracking(False)
        self.period.editingFinished.connect(lambda: self.editor.set_period(self.period.value()))
        self.fill = QtWidgets.QToolButton()
        self.fill.setText('Fill free BPs')
        self.fill.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.edit_bar = QtWidgets.QWidget()
        bar = QtWidgets.QHBoxLayout(self.edit_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        hint = QtWidgets.QLabel('Drag: place · Shift+drop: insert · Del: remove · ←/→: move · right-click: more')
        hint.setStyleSheet('color: grey')
        for widget in [QtWidgets.QLabel('Period:'), self.period, self.fill, hint]:
            bar.addWidget(widget)
        bar.addStretch()

        self.grid = Grid(self.editor)
        self.grid.toolbar = toolbar_for(self.grid, self)
        self.issues = QtWidgets.QLabel()
        self.issues.setWordWrap(True)
        self.current = Figure(figsize=(10, 2), dpi=100, layout='constrained')
        current_canvas = FigureCanvasQTAgg(self.current)
        self.delivered = DataTable()

        top = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(top)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in [self.edit_bar, self.grid, self.grid.toolbar, self.issues]:
            layout.addWidget(widget, stretch=1 if widget is self.grid else 0)
        middle = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(middle)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(current_canvas, stretch=1)
        layout.addWidget(toolbar_for(current_canvas, self))
        right = QtWidgets.QSplitter(Qt.Orientation.Vertical)
        for widget in [top, middle, self.delivered]:
            right.addWidget(widget)
        right.setSizes([330, 190, 150])
        tab = QtWidgets.QSplitter()
        tab.addWidget(self.palette)
        tab.addWidget(right)
        tab.setSizes([180, 840])
        return tab

    # ================================================================== redrawing
    def refresh(self) -> None:
        """Redraw after any change of the Editor."""
        e = self.editor
        locked, entry = e.entry.locked, e.entry
        self._filling = True
        # header
        self.scenario.clear()
        for name in e.open:
            self.scenario.addItem(name + (' *' if e.is_dirty(name) else ''), name)
        self.scenario.setCurrentIndex(list(e.open).index(e.current_name))
        description = (entry.schedule.description or '').strip().splitlines()
        origin = {'module': 'scenarios package', 'file': entry.path, 'new': 'not saved'}[entry.source]
        self.description.setText(f'<span style="color:grey">{origin}</span>   {description[0] if description else ""}')
        self.lock.setText('🔒 Locked: Ctrl+E to edit' if locked else '✎ Editing: Ctrl+E to lock')
        set_level(self.lock, 'info' if locked else 'warning')
        self.undo_action.setEnabled(bool(entry.undo) and not locked)
        self.redo_action.setEnabled(bool(entry.redo) and not locked)
        self.setWindowTitle(f'Supercycles – {e.current_name}{" *" if entry.dirty else ""}')
        self.kpis.show_schedule(e.schedule)
        self._draw_run()
        self._draw_supercycle_list()
        self._filling = False
        self.stale = set(range(self.tabs.count()))
        self._draw_current_tab()

    def _draw_run(self) -> None:
        s = self.editor.schedule
        self.run_length.setValue(s.run_length_hours)
        self.run_length.setReadOnly(self.editor.entry.locked)
        self.run_info['days'].setText(f'= {s.run_length_days:.1f} days')
        self.run_info['availability'].setText('   '.join(
            f"{m['machine']} {m['availability_%']:.0f} % ({m['downtime_hours']:.0f} h down)"
            for m in s.availability_table().to_dict('records')))
        self.run_info['averages'].setText(', '.join(s.not_in_averages) or '–')
        self.run_info['reference'].setText(s.reference or '–')

    def _draw_supercycle_list(self) -> None:
        s, locked = self.editor.schedule, self.editor.entry.locked
        table = s.supercycle_table()[['supercycle', 'share_%', 'length_s', 'repetitions', 'in_averages']]
        self.supercycles.set_frame(table, ['Supercycle', 'Share [%]', 'Length [s]', 'Played', 'Avg.'],
                                   editable=() if locked else ('supercycle', 'share_%'), bold=lambda r, c: False)
        limit = s.catalogue.max_supercycle_length_s
        for row, record in enumerate(self.supercycles.records):
            average = self.supercycles.item(row, 4)                  # 'Avg.': a tick box
            average.setText('')
            average.setCheckState(Qt.CheckState.Checked if record['in_averages'] else Qt.CheckState.Unchecked)
            if not locked:
                average.setFlags(average.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            if record['length_s'] > limit:
                self.supercycles.item(row, 2).setForeground(QtGui.QColor('red'))
                self.supercycles.item(row, 2).setToolTip(f'longer than the {limit:g} s limit')
            if record['supercycle'] == self.editor.selected_name:
                self.supercycles.selectRow(row)
        self.supercycles.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        good = abs(s.total_share - 100) < 1e-6
        self.total.setText(f'Total {s.total_share:.6g} %' + ('' if good else ': the shares do not sum to 100 %'))
        set_level(self.total, 'ok' if good else 'error')
        self.list_buttons.setVisible(not locked)

    def _draw_current_tab(self, *_) -> None:
        index = self.tabs.currentIndex()
        if index in self.stale:
            self.stale.discard(index)
            [self.draw_supercycle, self.draw_facilities, self.draw_beams, self.draw_time_sharing,
             self.compare.refresh][index]()

    def draw_supercycle(self) -> None:
        e, sc = self.editor, self.editor.supercycle
        self.palette.set_catalogue(e.schedule.catalogue)
        self.palette.setVisible(not e.entry.locked)
        self.edit_bar.setVisible(not e.entry.locked)
        self.grid.draw_supercycle(sc)
        self.current.clear()
        if sc is None:
            self.current.canvas.draw()
            self.delivered.set_frame(self.delivered.frame.iloc[0:0])
            self.issues.setText('No supercycle: unlock (Ctrl+E) and add one (Ctrl+Shift+N)')
            return set_level(self.issues, 'info')
        self.period.setValue(sc.period_bp)
        self.fill.setMenu(self._fill_menu(sc))
        issues = sc.validate()
        errors = [i.message for i in issues if i.level == 'error']
        warnings = [i.message for i in issues if i.level == 'warning']
        self.issues.setText(('Limits exceeded: ' + '; '.join(errors) if errors else 'Within the limits.')
                            + (f'  {len(warnings)} warning(s): ' + '; '.join(warnings) if warnings else ''))
        set_level(self.issues, 'error' if errors else 'warning' if warnings else 'ok')
        with matplotlib.rc_context({'font.size': 8}):
            ax = self.current.add_subplot()
            plot_magnet_current(sc, 'SPS', ax=ax)
            power, limit = sc.average_power_MW('SPS'), sc.catalogue.machines['SPS'].average_power_limit_MW
            ax.set_title(f'SPS magnet current: average power {power:.1f} MW (limit {limit:g} MW)', fontsize=9,
                         color='red' if power > limit else 'black')
        self.current.canvas.draw()
        self.delivered.set_frame(sc.facility_table())

    def draw_facilities(self) -> None:
        self.facilities.set_frame(self.editor.schedule.facility_table())

    def draw_beams(self) -> None:
        s, locked = self.editor.schedule, self.editor.entry.locked
        files = load_catalogue(s.catalogue.directory)
        table = beam_table(s)
        if self.only_played.isChecked():
            table = table[table['cycles_per_run'] > 0]

        def changed(record, column):          # bold: differs from the catalogue files
            original = files.cycle(record['cycle']).beam_to(record['destination'])
            return column in ('intensity', 'transmission') and record[column] != getattr(original, column)
        self.beams.set_frame(table, editable=() if locked else ('intensity', 'transmission'), bold=changed)

    def draw_time_sharing(self) -> None:
        table = self.editor.schedule.supercycle_table()[::-1]
        self.sharing.clear()
        with matplotlib.rc_context({'font.size': 8}):
            ax = self.sharing.add_subplot()
            bars = ax.barh(table['supercycle'], table['share_%'],
                           color=['tab:blue' if a else 'lightgrey' for a in table['in_averages']])
            ax.bar_label(bars, [f'{p:.1f} %  ({h:.0f} h)' for p, h in zip(table['share_%'], table['hours'])], padding=3)
            ax.set(xlabel='share of the run [%]  (grey: not in the averages)',
                   xlim=(0, max(list(table['share_%']) + [1]) * 1.35))
        self.sharing.canvas.draw()

    def _fill_menu(self, sc) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        for machine in reversed(sc.machines):
            submenu = menu.addMenu(machine)
            for cycle in sc.catalogue.cycles_of(machine):
                action = submenu.addAction(colour_icon(cycle.colour), cycle.id)
                action.triggered.connect(lambda _=False, key=cycle.key: self.editor.fill(key))
        return menu

    # ================================================================== table edits
    def _supercycle_clicked(self) -> None:
        rows = self.supercycles.selectionModel().selectedRows()
        if not self._filling and rows:
            self.editor.select_supercycle(self.supercycles.record(rows[0].row())['supercycle'])

    def _supercycle_edited(self, item) -> None:
        if self._filling:
            return
        record, e = self.supercycles.record(item.row()), self.editor
        name, column = record['supercycle'], self.supercycles.columns[item.column()]
        if column == 'supercycle':
            e.rename_supercycle(name, item.text().strip())
        elif column == 'share_%':
            e.set_share(name, self._number(item.text(), record['share_%']))
        elif column == 'in_averages':
            e.set_in_averages(name, item.checkState() == Qt.CheckState.Checked)
        self.refresh()                          # also after a refused edit: show the values of the scenario

    def _beam_edited(self, item) -> None:
        record = self.beams.record(item.row())
        column = self.beams.columns[item.column()]
        value = self._number(item.text(), record[column])
        if value != record[column]:
            self.editor.set_beam(record['cycle'], record['destination'], **{column: value})
        self.draw_beams()

    def _beam_menu(self, row: int) -> list:
        record = self.beams.record(row)
        return [(f'Reset {record["cycle"]} → {record["destination"]} to the catalogue values',
                 lambda: self.editor.reset_beam(record['cycle'], record['destination']))]

    @staticmethod
    def _number(text: str, unchanged: float) -> float:
        """The number typed in a cell; the old value if the text is the one shown or not a number."""
        try:
            return float(text.replace('%', '').replace(' ', ''))
        except ValueError:
            return unchanged

    # ================================================================== files and dialogs
    def _ask(self, title: str, text: str) -> bool:
        return QtWidgets.QMessageBox.question(self, title, text) == QtWidgets.QMessageBox.StandardButton.Yes

    def new_scenario(self) -> None:
        answer = ask_new_scenario(self, self.editor.comparison_choices(), self.editor.schedule.run_length_hours)
        if answer:
            self.editor.new_scenario(*answer, catalogue=load_catalogue())

    def add_supercycle(self) -> None:
        if self.editor.entry.locked:
            return self.editor.notify(self.editor.locked_message(), 'warning')
        templates = {f'{scenario} / {name}': sc for scenario, schedule in self.editor.comparison_choices().items()
                     for name, sc in schedule.supercycles.items()}
        answer = ask_new_supercycle(self, templates, self.editor.schedule.catalogue.basic_period_s)
        if answer:
            self.editor.add_supercycle(*answer)

    def open_file_dialog(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Open scenario', os.path.join(REPOSITORY, 'scenarios'),
                                                        'Scenario files (*.yaml *.yml)')
        if path:
            self.open_file(path)

    def open_file(self, path: str) -> None:
        try:
            self.editor.open_file(path)
        except Exception as error:                     # any problem in the file: say it, do not crash
            self.editor.notify(f'Cannot open {path}: {error}', 'error')

    def save(self) -> None:
        entry = self.editor.entry
        if entry.source != 'file':                     # package modules are never written
            return self.save_as()
        if entry.overwrite_confirmed or self._ask('Overwrite', f'Overwrite {entry.path}?'):
            entry.overwrite_confirmed = True
            self.editor.save_to(entry.path)

    def save_as(self) -> None:
        default = self.editor.entry.path or os.path.join(REPOSITORY, 'scenarios', f'{self.editor.current_name}.yaml')
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, 'Save scenario as', default, 'Scenario files (*.yaml)')
        if path:
            self.editor.save_to(path if path.endswith(('.yaml', '.yml')) else path + '.yaml')

    def revert(self) -> None:
        if self.editor.entry.dirty and self.editor.entry.source != 'new' and self._ask('Revert', 'Discard the unsaved changes?'):
            self.editor.revert()

    def close_scenario(self) -> None:
        e = self.editor
        if len(e.open) > 1 and (not e.entry.dirty or self._ask('Close', f'Discard the changes of {e.current_name}?')):
            e.close()

    def closeEvent(self, event):
        dirty = [name for name in self.editor.open if self.editor.is_dirty(name)]
        if dirty and not self._ask('Unsaved changes', 'Unsaved changes in: ' + ', '.join(dirty) + '\nQuit anyway?'):
            event.ignore()
