"""
Main window of the scenario generator.

    +----------------------------------------------------------------------------------------------+
    | menus                                                                                         |
    | Problem: [name]  start: <scenario> [Change…]  reference: [▾]  compare with: [▾]  [▶ Generate] |
    | message bar · progress of a run                                                               |
    +-------------------------------------------------------+--------------------------------------+
    | tabs: 1 Limits & beams | 2 Supercycles | 3 Targets |   | Checklist: everything the generator  |
    |       4 Rules & fairness | 5 Freedom | Result          | respects, grouped, with the result   |
    +-------------------------------------------------------+--------------------------------------+

The window holds a Specification (what is asked). The pages edit it; after every edit the checklist
is redrawn. Generate builds the Problem and runs optimize() in a background thread; the result goes
to the Result page and to the checklist, and can be saved or opened in the scenario viewer.
"""
import copy
import os
import re
import tempfile
import traceback

from matplotlib.backends.qt_compat import QtCore, QtGui, QtWidgets

from supercycles.gui.widgets import QAction, MessageBar
from supercycles.optimizer.gui.editors import note, status_colour, tint
from supercycles.optimizer.gui.pages import FreedomPage, LimitsPage, RulesPage, SupercyclesPage, TargetsPage
from supercycles.optimizer.gui.results import ResultsPage
from supercycles.optimizer.gui.summary import FAIL, INFO, OK, WARN, checklist
from supercycles.optimizer.optimize import Infeasible, Stopped, optimize
from supercycles.optimizer.specification import (PRESETTINGS_DIR, Specification, load_scenario, package_scenarios,
                                                 presets, presetting_path)

Qt = QtCore.Qt
Signal = QtCore.Signal if hasattr(QtCore, 'Signal') else QtCore.pyqtSignal          # PySide / PyQt
REPOSITORY = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

HISTORY_LENGTH = 200                    # undo steps kept
STATUS_MARKS = {OK: '✓', FAIL: '✗', WARN: '!', INFO: ''}
# colour of the title row of each checklist group (tint() makes it pale or dark with the palette)
GROUP_COLOURS = {'limits': '#378add', 'requests': '#378add', 'targets': '#e24b4a', 'rules': '#888780',
                 'fairness': '#888780', 'freedom': '#7f77dd'}


class _Run(QtCore.QThread):
    """optimize() in the background. Signals: progress(text), done(result), failed(kind, lines)."""
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str, object)

    def __init__(self, problem, time_limit_s: float, placement_time_limit_s: float):
        super().__init__()
        self.problem = problem
        self.time_limit_s = time_limit_s
        self.placement_time_limit_s = placement_time_limit_s
        self.stop_requested = False

    def run(self):
        try:
            result = optimize(self.problem, time_limit_s=self.time_limit_s,
                              placement_time_limit_s=self.placement_time_limit_s,
                              progress=self.progress.emit, should_stop=lambda: self.stop_requested)
            self.done.emit(result)
        except Infeasible as error:
            self.failed.emit('infeasible', error.reasons)
        except Stopped:
            self.failed.emit('stopped', [])
        except Exception as error:                     # shown to the user, with the traceback in a tooltip
            self.failed.emit('error', [f'{type(error).__name__}: {error}', traceback.format_exc()])


class GeneratorWindow(QtWidgets.QMainWindow):

    def __init__(self, spec: Specification, path: str = None):
        super().__init__()
        self.spec = spec
        self.path = path                       # problem file, None if never saved
        self.dirty = False
        self.result = None                     # last Result
        self.result_is_stale = False           # the problem changed after the run
        self.run = None                        # _Run while generating
        self.viewers = []                      # scenario viewers opened from here (kept alive)
        self._scenarios = {}                   # loaded scenarios, by name (start / reference)
        # undo / redo: the problem after every edit (Specification.to_dict()), and where we are in it
        self._history, self._position = [], 0
        self._saved_state = spec.to_dict() if path else None      # as in the problem file
        self._generated_state = None           # the problem of the last Generate
        self.messages = MessageBar()
        self._build_menus()
        self._build_window()
        self.show_spec()
        self._reset_history()
        screen = QtWidgets.QApplication.primaryScreen().availableGeometry()
        self.resize(min(1500, int(0.96 * screen.width())), min(920, int(0.92 * screen.height())))

    # ================================================================== building
    def _action(self, menu, text: str, slot, shortcut: str = '') -> QAction:
        action = QAction(text, self)
        if shortcut:
            action.setShortcut(QtGui.QKeySequence(shortcut))
        action.triggered.connect(lambda checked=False: slot())
        menu.addAction(action)
        return action

    def _build_menus(self) -> None:
        file = self.menuBar().addMenu('&File')
        self._action(file, 'New problem from a scenario…', self.new_from_scenario, 'Ctrl+N')
        self._action(file, 'Open problem…', self.open_problem_dialog, 'Ctrl+O')
        self.presettings_menu = file.addMenu('Open a presetting')
        self.presettings_menu.aboutToShow.connect(self._fill_presettings_menu)     # saved ones appear at once
        self._fill_presettings_menu()
        self._action(file, 'Save problem', self.save_problem, 'Ctrl+S')
        self._action(file, 'Save problem as…', self.save_problem_as, 'Ctrl+Shift+S')
        self._action(file, 'Save as presetting…', self.save_as_presetting)
        file.addSeparator()
        self._action(file, 'Save generated scenario…', self.save_scenario, 'Ctrl+E')
        self._action(file, 'Open generated scenario in the scenario viewer', self.open_in_viewer, 'Ctrl+K')
        file.addSeparator()
        self._action(file, 'Close', self.close, 'Ctrl+W')
        edit = self.menuBar().addMenu('&Edit')
        self.undo_action = self._action(edit, 'Undo', self.undo, 'Ctrl+Z')
        self.redo_action = self._action(edit, 'Redo', self.redo, 'Ctrl+Shift+Z')
        self.redo_action.setShortcuts([QtGui.QKeySequence('Ctrl+Shift+Z'), QtGui.QKeySequence('Ctrl+Y')])
        run = self.menuBar().addMenu('&Generate')
        self._action(run, 'Generate', self.generate, 'F5')
        self._action(run, 'Stop', self.stop, 'Esc')

    def _build_window(self) -> None:
        # header
        self.name = QtWidgets.QLineEdit()
        self.name.setMinimumWidth(260)
        self.name.editingFinished.connect(self._name_changed)
        self.start = QtWidgets.QLabel()
        change_start = QtWidgets.QPushButton('Change…')
        change_start.setToolTip('Start again from another scenario (its supercycles and their requests)')
        change_start.clicked.connect(self.new_from_scenario)
        self.reference = QtWidgets.QComboBox()
        self.reference.setToolTip('Scenario of the "× reference" values of the targets (e.g. never fewer '
                                  'LHC cycles than in Run 3)')
        self.reference.activated.connect(lambda index: self._scenario_chosen(self.reference, 'reference', index))
        self.compare = QtWidgets.QComboBox()
        self.compare.setToolTip('Scenario the result is compared with (e.g. a hand-made sheet). The checklist '
                                'also shows, line by line, whether it respects the problem.')
        self.compare.activated.connect(lambda index: self._scenario_chosen(self.compare, 'compare_with', index))
        self.generate_button = QtWidgets.QPushButton('▶  Generate')
        self.generate_button.setStyleSheet('QPushButton { background: #1d9e75; color: white; font-weight: 600; '
                                           'padding: 5px 16px; border-radius: 4px; } '
                                           'QPushButton:disabled { background: #b4b2a9; }')
        self.generate_button.setToolTip('Generate a scenario that respects the checklist (F5)')
        self.generate_button.clicked.connect(self.generate)
        self.undo_button = QtWidgets.QToolButton()
        self.undo_button.setDefaultAction(self.undo_action)
        self.redo_button = QtWidgets.QToolButton()
        self.redo_button.setDefaultAction(self.redo_action)
        self.stop_button = QtWidgets.QPushButton('Stop')
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop)
        header = QtWidgets.QHBoxLayout()
        header.addWidget(QtWidgets.QLabel('Problem:'))
        header.addWidget(self.name, stretch=2)
        header.addSpacing(12)
        header.addWidget(QtWidgets.QLabel('Start from:'))
        header.addWidget(self.start)
        header.addWidget(change_start)
        header.addSpacing(12)
        header.addWidget(QtWidgets.QLabel('Reference:'))
        header.addWidget(self.reference, stretch=1)
        header.addWidget(QtWidgets.QLabel('Compare with:'))
        header.addWidget(self.compare, stretch=1)
        header.addSpacing(12)
        header.addWidget(self.undo_button)
        header.addWidget(self.redo_button)
        header.addWidget(self.generate_button)
        header.addWidget(self.stop_button)
        self.description = QtWidgets.QLineEdit()
        self.description.setPlaceholderText('Description of the problem (saved with it and with the generated scenario)')
        self.description.editingFinished.connect(self._description_changed)

        # progress of a run
        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setMaximumWidth(160)
        self.progress_text = QtWidgets.QLabel()
        progress = QtWidgets.QHBoxLayout()
        progress.addWidget(self.progress_bar)
        progress.addWidget(self.progress_text, stretch=1)
        self.progress_row = QtWidgets.QWidget()
        self.progress_row.setLayout(progress)
        self.progress_row.hide()

        # pages and checklist
        self.pages = [LimitsPage(self), SupercyclesPage(self), TargetsPage(self), RulesPage(self), FreedomPage(self)]
        self.results = ResultsPage(self)
        self.tabs = QtWidgets.QTabWidget()
        for page, title in zip(self.pages, ['1  Limits && beams', '2  Supercycles', '3  Targets',
                                            '4  Rules && fairness', '5  Freedom']):
            self.tabs.addTab(page, title)
        self.tabs.addTab(self.results, 'Result')
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setColumnCount(6)
        self.tree.setHeaderLabels(['What the generator respects', 'Asked', 'Generated', '', 'Compared', ''])
        self.tree.setAlternatingRowColors(False)
        self.tree.setRootIsDecorated(True)
        self.tree.setWordWrap(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        checklist_box = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(checklist_box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QtWidgets.QLabel('<b>Checklist</b>'))
        layout.addWidget(note('Everything the generator takes into account, from the most binding to the most free. '
                              'After Generate: what the scenario achieves (✓ met, ✗ not met, ! short of an aim). '
                              'Last columns: the same for the scenario it is compared with.'))
        layout.addWidget(self.tree)
        splitter = QtWidgets.QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.tabs)
        splitter.addWidget(checklist_box)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([780, 720])
        self.splitter = splitter

        central = QtWidgets.QWidget()
        page = QtWidgets.QVBoxLayout(central)
        page.addLayout(header)
        page.addWidget(self.description)
        page.addWidget(self.messages)
        page.addWidget(self.progress_row)
        page.addWidget(splitter, stretch=1)
        self.setCentralWidget(central)

    # ================================================================== state
    @property
    def catalogue(self):
        """Catalogue of the problem (beam changes and limits included)."""
        return self.spec.catalogue()

    def scenario(self, name: str):
        """A scenario by name or path, loaded once (None if it cannot be loaded)."""
        key = (name, self.spec.directory)
        if key not in self._scenarios:
            try:
                self._scenarios[key] = load_scenario(name, package_scenarios(), self.spec.directory)
            except Exception as error:          # unknown name, unreadable file
                self.notify(f'cannot load scenario {name!r}: {error}', 'error')
                self._scenarios[key] = None
        return self._scenarios[key]

    @property
    def reference_schedule(self):
        return self.scenario(self.spec.reference or self.spec.start)

    @property
    def compared_schedule(self):
        return self.scenario(self.spec.compared_name)

    def reference_value(self, facility: str, quantity: str):
        """Value of facility.quantity in the reference scenario (None if there is none)."""
        reference = self.reference_schedule
        if reference is None:
            return None
        table = reference.facility_table().set_index('facility')
        return float(table.loc[facility, quantity]) if facility in table.index else 0.0

    def notify(self, text: str, level: str = 'info') -> None:
        self.messages.show_message(text, level)

    def show_spec(self) -> None:
        """Fill every widget from the specification."""
        self.name.setText(self.spec.name)
        self.description.setText(self.spec.description)
        self.description.setCursorPosition(0)          # the beginning of a long description
        self.start.setText(f'<b>{self.spec.start}</b>')
        self._fill_scenario_lists()
        for page in self.pages:
            page.show_spec()
        self.refresh_checklist()
        self._update_title()

    def changed(self) -> None:
        """Called by the pages after every edit."""
        self._record()
        self.dirty = True
        if self.result is not None and not self.result_is_stale:
            self.result_is_stale = True
            self.results.clear('The problem changed after this scenario was generated: press Generate again '
                               'to update it.', 'warning')
        self.refresh_checklist()
        self._update_title()

    def _update_title(self) -> None:
        where = os.path.basename(self.path) if self.path else 'not saved'
        self.setWindowTitle(f'Scenario generator — {self.spec.name} ({where}){" *" if self.dirty else ""}')

    def _name_changed(self) -> None:
        name = self.name.text().strip()
        if name and name != self.spec.name:
            self.spec.name = name
            self.changed()

    def _description_changed(self) -> None:
        if self.description.text() != self.spec.description:
            self.spec.description = self.description.text()
            self.changed()

    def _fill_scenario_lists(self) -> None:
        """The reference and compare-with drop-downs: the package scenarios, the chosen file, a browser."""
        defaults = {'reference': f'same as start ({self.spec.start})',
                    'compare_with': f'same as reference ({self.spec.reference or self.spec.start})'}
        for combo, field in ((self.reference, 'reference'), (self.compare, 'compare_with')):
            current = getattr(self.spec, field)
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(defaults[field], None)
            for name in package_scenarios():
                combo.addItem(name, name)
            if current and combo.findData(current) < 0:
                combo.addItem(current, current)
            combo.addItem('Other scenario file…', '__browse__')
            combo.setCurrentIndex(max(combo.findData(current), 0))
            combo.blockSignals(False)

    def _scenario_chosen(self, combo, field: str, index: int) -> None:
        data = combo.itemData(index)
        if data == '__browse__':
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Scenario', REPOSITORY, 'Scenario files (*.yaml *.yml)')
            if not path:
                self._fill_scenario_lists()
                return
            data = path
        setattr(self.spec, field, data)
        self._fill_scenario_lists()
        if field == 'reference':
            for page in self.pages:            # reference values of the targets
                page.show_spec()
            self.changed()
        else:                                  # only what the result is compared with
            self._record()
            self.dirty = True
            if self.result is not None and not self.result_is_stale:
                self.results.show_result(self.result, self.compared_schedule)
            self.refresh_checklist()
            self._update_title()

    # ================================================================== undo / redo
    def _reset_history(self) -> None:
        """A new problem (opened, new): its history starts here."""
        self._history, self._position = [copy.deepcopy(self.spec.to_dict())], 0
        self._update_undo_actions()

    def _record(self) -> None:
        """After an edit: the new problem goes on the history; what could be redone is dropped."""
        state = self.spec.to_dict()
        if not self._history or state == self._history[self._position]:
            return                             # nothing changed (e.g. a field left as it was)
        del self._history[self._position + 1:]
        self._history.append(copy.deepcopy(state))
        if len(self._history) > HISTORY_LENGTH:
            del self._history[0]
        self._position = len(self._history) - 1
        self._update_undo_actions()

    def undo(self) -> None:
        if self._position > 0:
            self._position -= 1
            self._restore()

    def redo(self) -> None:
        if self._position < len(self._history) - 1:
            self._position += 1
            self._restore()

    def _restore(self) -> None:
        """Show the problem at the current position of the history."""
        state = self._history[self._position]
        self.spec = Specification.from_dict(copy.deepcopy(state), directory=self.spec.directory)
        self.dirty = state != self._saved_state
        if self.result is not None:            # back to the problem that was generated: its result is valid
            self.result_is_stale = state != self._generated_state
            if self.result_is_stale:
                self.results.clear('The problem changed after this scenario was generated: press Generate '
                                   'again to update it.', 'warning')
            else:
                self.results.show_result(self.result, self.compared_schedule)
        self.show_spec()
        self._update_undo_actions()

    def _update_undo_actions(self) -> None:
        self.undo_action.setEnabled(self._position > 0)
        self.redo_action.setEnabled(self._position < len(self._history) - 1)
        self.undo_action.setToolTip(f'Undo the last change of the problem (Ctrl+Z), {self._position} step(s)')
        self.redo_action.setToolTip(f'Redo (Ctrl+Shift+Z), {len(self._history) - 1 - self._position} step(s)')

    # ================================================================== checklist
    def refresh_checklist(self) -> None:
        problem = None
        try:
            problem = self.spec.build(package_scenarios())
            self.generate_button.setToolTip('Generate a scenario that respects the checklist (F5)')
        except Exception as error:               # incomplete problem: the checklist is still shown
            self.generate_button.setToolTip(f'The problem is not complete: {error}')
        result = None if self.result_is_stale else self.result
        compared = self.compared_schedule
        groups = checklist(self.spec, problem, result, compared)
        self.tree.headerItem().setText(4, self.spec.compared_name if compared is not None else 'Compared')
        expanded = {self.tree.topLevelItem(i).text(0): self.tree.topLevelItem(i).isExpanded()
                    for i in range(self.tree.topLevelItemCount())}
        self.tree.clear()
        for group in groups:
            top = QtWidgets.QTreeWidgetItem([f'{group.title} ({len(group.items)})', '', '', '', '', ''])
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            top.setToolTip(0, group.explanation)
            for column in range(6):
                top.setBackground(column, tint(GROUP_COLOURS.get(group.key, '#888780')))
            failed = [i for i in group.items if i.status == FAIL]
            short = [i for i in group.items if i.status == WARN]
            if result is not None and group.items and group.key not in ('freedom',):
                status = FAIL if failed else (WARN if short else OK)
                top.setText(3, STATUS_MARKS[status])
                top.setForeground(3, status_colour(status))
            if compared is not None and group.items and group.key not in ('freedom',):
                marks = [i.compared_status for i in group.items]
                status = FAIL if FAIL in marks else (WARN if WARN in marks else OK)
                top.setText(5, STATUS_MARKS[status])
                top.setForeground(5, status_colour(status))
            for item in group.items:
                child = QtWidgets.QTreeWidgetItem([item.text, item.asked, item.achieved, STATUS_MARKS[item.status],
                                                   item.compared, STATUS_MARKS[item.compared_status]])
                child.setToolTip(0, item.detail or item.text)
                for column, value in ((1, item.asked), (2, item.achieved), (4, item.compared)):
                    child.setToolTip(column, value)
                for value, mark, status in ((2, 3, item.status), (4, 5, item.compared_status)):
                    child.setForeground(mark, status_colour(status))
                    if status in (FAIL, WARN):
                        child.setForeground(value, status_colour(status))
                top.addChild(child)
            self.tree.addTopLevelItem(top)
            top.setExpanded(expanded.get(top.text(0), group.key != 'freedom'))
        for column in (1, 2, 3, 4, 5):
            self.tree.resizeColumnToContents(column)
        for column, widest in ((1, 165), (2, 125), (4, 125)):      # the rest in the tooltips
            self.tree.setColumnWidth(column, min(self.tree.columnWidth(column), widest))

    # ================================================================== generate
    def generate(self) -> None:
        if self.run is not None:
            return
        try:
            problem = self.spec.build(package_scenarios())
        except Exception as error:
            self.notify(f'The problem is not complete: {error}', 'error')
            return
        self._generated_state = copy.deepcopy(self.spec.to_dict())
        freedom = self.pages[4]
        self.run = _Run(problem, freedom.milp_time.value(), freedom.place_time.value())
        self.run.progress.connect(self._progress)
        self.run.done.connect(self._done)
        self.run.failed.connect(self._failed)
        self.run.finished.connect(self._finished)
        self.generate_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.progress_row.show()
        self.progress_text.setText('starting…')
        self.messages.hide()
        self.run.start()

    def stop(self) -> None:
        if self.run is not None:
            self.run.stop_requested = True
            self.progress_text.setText('stopping after the current step…')

    def _progress(self, text: str) -> None:
        self.progress_text.setText(text)

    def _done(self, result) -> None:
        self.result = result
        self.result_is_stale = False
        self.results.show_result(result, self.compared_schedule)
        self.refresh_checklist()
        self.tabs.setCurrentWidget(self.results)
        self.notify(f'Scenario generated in {result.seconds:.0f} s. Save it (Ctrl+E) or open it in the '
                    f'scenario viewer (Ctrl+K).', 'ok')

    def _failed(self, kind: str, lines: list) -> None:
        if kind == 'infeasible':
            self.notify('No scenario meets every hard requirement:\n• ' + '\n• '.join(lines), 'error')
        elif kind == 'stopped':
            self.notify('Stopped.', 'warning')
        else:
            self.notify(f'The generation failed: {lines[0]}', 'error')
            self.messages.setToolTip(lines[-1])

    def _finished(self) -> None:
        self.run = None
        self.generate_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.progress_row.hide()

    # ================================================================== files
    def new_from_scenario(self) -> None:
        dialog = NewProblemDialog(self, self.spec)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        if not self._may_discard():
            return
        try:
            spec = dialog.specification()
        except Exception as error:
            self.notify(f'Cannot start from this scenario: {error}', 'error')
            return
        self._set_spec(spec, path=None, dirty=True)
        self.notify(f'New problem from {spec.start}: check the requests (page 2) and the targets (page 3).')

    def open_problem_dialog(self) -> None:
        start = os.path.dirname(self.path) if self.path else os.path.dirname(next(iter(presets().values()), REPOSITORY))
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Open problem', start, 'Problem files (*.yaml *.yml)')
        if path:
            self.open_problem(path)

    def open_problem(self, path: str) -> None:
        if not self._may_discard():
            return
        try:
            spec = Specification.load(path)
        except Exception as error:
            self.notify(f'Cannot open {path}: {error}', 'error')
            return
        self._set_spec(spec, path=path, dirty=False)
        self.notify(f'Opened {os.path.basename(path)}')

    def _set_spec(self, spec: Specification, path, dirty: bool) -> None:
        self.spec, self.path, self.dirty = spec, path, dirty
        self._saved_state = None if dirty else spec.to_dict()
        self.result, self.result_is_stale = None, False
        self.results.setEnabled(False)
        self.results.clear('Nothing generated yet for this problem: press Generate (F5).')
        self.show_spec()
        self._reset_history()

    def _fill_presettings_menu(self) -> None:
        self.presettings_menu.clear()
        for name, path in presets().items():
            self._action(self.presettings_menu, name, lambda p=path: self.open_problem(p))

    def _is_presetting(self, path) -> bool:
        return path is not None and os.path.dirname(os.path.abspath(path)) == PRESETTINGS_DIR

    def _may_overwrite_presetting(self, path: str) -> bool:
        name = os.path.splitext(os.path.basename(path))[0]
        answer = QtWidgets.QMessageBox.question(self, 'Overwrite presetting',
                                                f'Replace the presetting "{name}" with this problem?')
        return answer == QtWidgets.QMessageBox.StandardButton.Yes

    def save_problem(self) -> bool:
        if self.path is None:
            return self.save_problem_as()
        if self._is_presetting(self.path) and not self._may_overwrite_presetting(self.path):
            return False
        return self._write_problem(self.path)

    def save_as_presetting(self) -> bool:
        """Save the problem in presettings/ under a name: it appears in File > Open a presetting."""
        suggestion = re.sub(r'[^A-Za-z0-9_-]+', '_', self.spec.name).strip('_').lower()
        name, ok = QtWidgets.QInputDialog.getText(self, 'Save as presetting',
                                                  'Name (letters, digits, _ and -):', text=suggestion)
        if not ok or not name.strip():
            return False
        try:
            path = presetting_path(name.strip())
        except ValueError as error:
            self.notify(str(error), 'error')
            return False
        if os.path.exists(path) and not self._may_overwrite_presetting(path):
            return False
        return self._write_problem(path)

    def save_problem_as(self) -> bool:
        default = os.path.join(REPOSITORY, f'{self.spec.name}.yaml'.replace(' ', '_').replace(',', ''))
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, 'Save problem as', default, 'Problem files (*.yaml)')
        return bool(path) and self._write_problem(path)

    def _write_problem(self, path: str) -> bool:
        try:
            self.spec.save(path)
        except Exception as error:
            self.notify(f'Cannot save {path}: {error}', 'error')
            return False
        self.path, self.dirty = path, False
        self._saved_state = copy.deepcopy(self.spec.to_dict())
        self._update_title()
        self.notify(f'Problem saved: {path}')
        return True

    def save_scenario(self) -> None:
        if self.result is None:
            self.notify('Nothing generated yet: press Generate (F5).', 'warning')
            return
        default = os.path.join(REPOSITORY, 'scenarios', f'{self.result.schedule.name}.yaml'.replace(' ', '_').replace(',', ''))
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, 'Save generated scenario', default, 'Scenario files (*.yaml)')
        if path:
            path = path if path.endswith(('.yaml', '.yml')) else path + '.yaml'
            self.result.schedule.name = os.path.splitext(os.path.basename(path))[0]    # as the viewer's Save as
            self.result.schedule.save(path)
            self.notify(f'Scenario saved: {path} (opens in the scenario viewer: File > Open)', 'ok')

    def open_in_viewer(self) -> None:
        """The generated scenario in the scenario viewer (same application, its own window)."""
        if self.result is None:
            self.notify('Nothing generated yet: press Generate (F5).', 'warning')
            return
        from supercycles.gui.window import ScenarioViewer        # the viewer is only needed here
        name = ''.join(c if c.isalnum() or c in '-_' else '_' for c in self.result.schedule.name)
        path = os.path.join(tempfile.gettempdir(), f'{name}.yaml')
        self.result.schedule.save(path)
        viewer = ScenarioViewer(package_scenarios(), initial=self.result.schedule.name, files=[path])
        viewer.show()
        self.viewers.append(viewer)
        self.notify('Opened in the scenario viewer (locked; Ctrl+D there for an editable copy).', 'ok')

    def _may_discard(self) -> bool:
        if not self.dirty:
            return True
        answer = QtWidgets.QMessageBox.question(
            self, 'Unsaved problem', f'Save the changes of "{self.spec.name}" first?',
            QtWidgets.QMessageBox.StandardButton.Save | QtWidgets.QMessageBox.StandardButton.Discard
            | QtWidgets.QMessageBox.StandardButton.Cancel)
        if answer == QtWidgets.QMessageBox.StandardButton.Save:
            return self.save_problem()
        return answer == QtWidgets.QMessageBox.StandardButton.Discard

    def closeEvent(self, event):
        if self.run is not None:
            self.run.stop_requested = True
            self.run.wait(30000)
        if self._may_discard():
            event.accept()
        else:
            event.ignore()


class NewProblemDialog(QtWidgets.QDialog):
    """A new problem from a scenario: its supercycles become the requests."""

    def __init__(self, parent, current: Specification):
        super().__init__(parent)
        self.setWindowTitle('New problem from a scenario')
        self.current = current
        self.scenario = QtWidgets.QComboBox()
        for name in package_scenarios():
            self.scenario.addItem(name, name)
        self.scenario.addItem('Scenario file…', '__browse__')
        self.scenario.setCurrentIndex(max(self.scenario.findData(current.start), 0))
        self.scenario.activated.connect(self._browse)
        self.drop = QtWidgets.QLineEdit()
        self.drop.setPlaceholderText('e.g. SPS.SFTPRO, SPS.deGauss')
        self.keep = QtWidgets.QLineEdit('Downtime, Dedicated MD')
        self.keep_length = QtWidgets.QCheckBox('Supercycles other than Physics may not get longer '
                                               '(they keep the rate of their LHC / AWAKE / MD cycles)')
        self.keep_length.setChecked(True)
        self.reuse = QtWidgets.QCheckBox('Keep the beam changes, limits, targets, rules and freedom of the current problem')
        self.reuse.setChecked(True)
        form = QtWidgets.QFormLayout(self)
        form.addRow('Start from', self.scenario)
        form.addRow('Remove these cycles', self.drop)
        form.addRow('Keep these supercycles as they are', self.keep)
        form.addRow('', self.keep_length)
        form.addRow('', self.reuse)
        form.addRow(note('The shares of the run, the in / out of the averages and the cycles of each supercycle '
                         '(except those the generator decides) become the requests.'))
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                             | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _browse(self, index: int) -> None:
        if self.scenario.itemData(index) != '__browse__':
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Start from', REPOSITORY, 'Scenario files (*.yaml *.yml)')
        if path:
            self.scenario.insertItem(index, os.path.basename(path), path)
            self.scenario.setCurrentIndex(index)
        else:
            self.scenario.setCurrentIndex(0)

    def specification(self) -> Specification:
        current = self.current
        fields = {}
        if self.reuse.isChecked():
            fields = dict(targets=list(current.targets), rules=list(current.rules), regularity=dict(current.regularity),
                          min_fill=dict(current.min_fill), fill=tuple(current.fill), fillers=dict(current.fillers),
                          max_extra_bps=current.max_extra_bps, power_limits_MW=dict(current.power_limits_MW),
                          max_supercycle_length_s=current.max_supercycle_length_s)
        start = self.scenario.currentData()
        spec = Specification.from_scenario(
            start, choices=dict(current.choices) if self.reuse.isChecked() else {'SPS.SFTLONG': (0, 3), 'SPS.SHiP': (0, 12)},
            drop=[k.strip() for k in self.drop.text().split(',') if k.strip()],
            keep=[k.strip() for k in self.keep.text().split(',') if k.strip()],
            keep_length=self.keep_length.isChecked(), scenario_modules=package_scenarios(), **fields)
        if self.reuse.isChecked() and current.beam_changes:
            spec.beam_changes = {**spec.beam_changes, **current.beam_changes}
        return spec
