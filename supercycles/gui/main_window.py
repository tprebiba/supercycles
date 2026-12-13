"""
Main window: puts the panels together, runs the File menu and the lock, and remembers the layout.

    +-----------------------------------------------------------------------------------+
    | menus / toolbar (actions.py)                                                       |
    | header: scenario name, origin, lock                                                |
    | message bar (result of the last action)                                            |
    | key numbers (kpi.py)                                                               |
    +----------------------------+------------------------------------------------------+
    | Scenarios  (ScenarioList)  | tabs: Supercycle (SupercycleView)                     |
    | Run        (RunPanel)      |       Facilities (FacilitiesPanel)                    |
    | Supercycles                |       Time sharing (TimeSharingPanel)                 |
    |  (SupercycleListPanel)     |       Beams (BeamsPanel)                              |
    |                            |       Compare (ComparePanel)                          |
    +----------------------------+------------------------------------------------------+

All the state is in the ScenarioController and every edit goes through the ScenarioEditor; this
file only builds the window and answers the commands of the File / Edit / View menus.
"""
import json
import os

from matplotlib.backends.qt_compat import QtCore, QtWidgets

from supercycles.catalogue import load_catalogue
from supercycles.gui.actions import ShortcutSheet, build_actions
from supercycles.gui.common import MAX_RECENT_FILES, REPOSITORY, MessageBar, QMessageBox, Qt, set_level, styled_label, titled
from supercycles.gui.controller import ScenarioController
from supercycles.gui.edit_widgets import NewScenarioDialog, NewSupercycleDialog
from supercycles.gui.editing import ScenarioEditor
from supercycles.gui.kpi import KpiStrip
from supercycles.gui.panels.beams import BeamsPanel
from supercycles.gui.panels.compare import ComparePanel
from supercycles.gui.panels.facilities import FacilitiesPanel
from supercycles.gui.panels.run_panel import RunPanel
from supercycles.gui.panels.scenario_list import ScenarioList
from supercycles.gui.panels.supercycle_list import SupercycleListPanel
from supercycles.gui.panels.supercycle_view import SupercycleView
from supercycles.gui.panels.time_sharing import TimeSharingPanel

SETTINGS = ('CERN', 'supercycles-gui')       # QSettings organisation / application
DEFAULT_SIZE = (1440, 860)                   # laptop screen; restored size wins if there is one


class ScenarioViewer(QtWidgets.QMainWindow):

    def __init__(self, scenario_modules: dict, initial: str = None, files=(), settings: QtCore.QSettings = None):
        """settings: where the layout and the recent files are kept (default: the user's settings;
        the tests pass a temporary file)."""
        super().__init__()
        self.settings = settings if settings is not None else QtCore.QSettings(*SETTINGS)
        self.controller = ScenarioController(scenario_modules)
        self.editor = ScenarioEditor(self.controller, self)
        self.actions = build_actions(self)
        self._build_recent_menu()
        self._build_window()

        self.controller.message.connect(self.messages.show_message)
        self.controller.state_changed.connect(self._update_state)
        self.controller.current_changed.connect(self._update_state)
        self.controller.scenario_changed.connect(self._update_kpis)
        self.controller.current_changed.connect(self._update_kpis)

        for path in files:
            self.open_file(path, show=False)
        last = self.settings.value('last_scenario', '')
        first = next(name for name in [initial, last, next(iter(self.controller.open))]
                     if name and name in self.controller.open)
        self.controller.show(first)
        self._restore_layout()

    # ================================================================== building the window
    def _build_window(self) -> None:
        self.setWindowTitle('Supercycles')
        # header
        self.title = QtWidgets.QLabel()
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lock_badge = styled_label()
        self.lock_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lock_badge.mousePressEvent = lambda event: self.actions['lock'].trigger()
        header = QtWidgets.QHBoxLayout()
        header.addWidget(self.title, stretch=1)
        header.addWidget(self.lock_badge)
        self.messages = MessageBar()
        self.kpis = KpiStrip()

        # left column
        self.scenario_list = ScenarioList(self.controller, self)
        self.scenario_box = titled('Scenarios', self.scenario_list)
        self.run_panel = RunPanel(self.controller, self.editor)
        self.supercycle_list = SupercycleListPanel(self.controller, self.editor, self)
        self.left = QtWidgets.QSplitter(Qt.Orientation.Vertical)
        self.left.setObjectName('left_splitter')
        self.left.addWidget(self.scenario_box)
        self.left.addWidget(titled('Run', self.run_panel))
        self.left.addWidget(titled('Supercycles', self.supercycle_list))
        self.left.setSizes([150, 150, 500])
        self.left.setStretchFactor(2, 1)

        # tabs
        self.supercycle_view = SupercycleView(self.controller, self.editor)
        self.compare_panel = ComparePanel(self.controller)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self.supercycle_view, 'Supercycle')
        self.tabs.addTab(FacilitiesPanel(self.controller), 'Facilities')
        self.tabs.addTab(BeamsPanel(self.controller, self.editor), 'Beams')
        self.tabs.addTab(TimeSharingPanel(self.controller), 'Time sharing')
        self.tabs.addTab(self.compare_panel, 'Compare')

        self.main_splitter = QtWidgets.QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setObjectName('main_splitter')
        self.main_splitter.addWidget(self.left)
        self.main_splitter.addWidget(self.tabs)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setSizes([440, 1000])

        central = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(central)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(4)
        layout.addLayout(header)
        layout.addWidget(self.messages)
        layout.addWidget(self.kpis)
        layout.addWidget(self.main_splitter, stretch=1)
        self.setCentralWidget(central)
        self.statusBar()

    def _build_recent_menu(self) -> None:
        self.recent_menu = QtWidgets.QMenu('Open recent', self)
        file_menu = self.menus['File']
        separator = file_menu.actions()[file_menu.actions().index(self.actions['save']) - 1]
        file_menu.insertMenu(separator, self.recent_menu)
        self._fill_recent_menu()

    # ================================================================== header, lock, key numbers
    def _update_state(self) -> None:
        """Header, window title, lock button and undo / redo after any change of state."""
        c = self.controller
        entry = c.entry
        description = (entry.schedule.description or '').strip().splitlines()
        self.title.setText(f'<b>{c.current_name}</b>{" *" if entry.dirty else ""}   '
                           f'<span style="color:grey">{entry.origin}</span>   '
                           + (description[0] if description else ''))
        self.title.setToolTip(entry.schedule.description or '')
        self.setWindowTitle(f'Supercycles – {c.current_name}{" *" if entry.dirty else ""}')
        locked = entry.locked
        self.actions['lock'].setChecked(locked)
        self.actions['lock'].setText('Locked' if locked else 'Editing')
        self.lock_badge.setText('🔒 Locked: Ctrl+E to edit' if locked else '✎ Editing: Ctrl+E to lock')
        set_level(self.lock_badge, 'info' if locked else 'warning')
        self.actions['undo'].setEnabled(bool(entry.undo) and not locked)
        self.actions['redo'].setEnabled(bool(entry.redo) and not locked)

    def _update_kpis(self) -> None:
        self.kpis.show_schedule(self.controller.schedule)

    def toggle_lock(self, locked: bool) -> None:
        self.controller.set_locked(locked)

    # ================================================================== File menu
    def new_scenario(self) -> None:
        dialog = NewScenarioDialog(self, self.controller.comparison_choices(), self.controller.schedule.run_length_hours)
        if not dialog.exec() or not dialog.name.text().strip():
            return
        self.controller.new_scenario(dialog.name.text().strip(), dialog.hours.value(), dialog.chosen_template(),
                                     load_catalogue())

    def open_file_dialog(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Open scenario', self._scenario_folder(),
                                                        'Scenario files (*.yaml *.yml)')
        if path:
            self.open_file(path)

    def open_file(self, path: str, show: bool = True) -> None:
        try:
            self.controller.open_file(path, show)
        except Exception as error:                        # any problem in the file: tell, do not crash
            self.controller.message.emit(f'Cannot open {path}: {error}', 'error')
            return
        self._add_recent(path)

    def save(self) -> bool:
        entry = self.controller.entry
        if entry.source != 'file':
            return self.save_as()
        if not entry.overwrite_confirmed:
            if QMessageBox.question(self, 'Overwrite file', f'Overwrite {entry.path}\nwith the changes of '
                                    f'{self.controller.current_name}?') != QMessageBox.StandardButton.Yes:
                return False
            entry.overwrite_confirmed = True
        self.controller.save_to(entry.path)
        return True

    def save_as(self) -> bool:
        entry = self.controller.entry
        default = entry.path or os.path.join(self._scenario_folder(), f'{self.controller.current_name}.yaml')
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, 'Save scenario as', default, 'Scenario files (*.yaml *.yml)')
        if not path:
            return False
        if not path.endswith(('.yaml', '.yml')):
            path += '.yaml'
        self.controller.save_to(path)
        self._add_recent(path)
        return True

    def duplicate_scenario(self) -> None:
        self.controller.duplicate()

    def revert(self) -> None:
        entry = self.controller.entry
        if not entry.dirty or entry.source == 'new':
            self.controller.message.emit('Nothing to revert', 'info')
            return
        if QMessageBox.question(self, 'Revert', f'Discard the unsaved changes of {self.controller.current_name}?') \
                == QMessageBox.StandardButton.Yes:
            self.controller.revert()

    def close_scenario(self) -> None:
        name = self.controller.current_name
        if len(self.controller.open) == 1:
            self.controller.message.emit('The last open scenario cannot be closed', 'info')
            return
        if self.controller.is_dirty(name) and not self._confirm_discard([name]):
            return
        self.controller.close(name)

    def _confirm_discard(self, names) -> bool:
        return QMessageBox.question(self, 'Unsaved changes', 'Unsaved changes in: ' + ', '.join(names)
                                    + '\n\nDiscard them?') == QMessageBox.StandardButton.Yes

    def _scenario_folder(self) -> str:
        recent = self._recent_files()
        return os.path.dirname(recent[0]) if recent else os.path.join(REPOSITORY, 'scenarios')

    # ------------------------------------------------------------------ recent files
    def _recent_files(self) -> list:
        try:
            return json.loads(self.settings.value('recent_files', '[]'))
        except (TypeError, ValueError):
            return []

    def _add_recent(self, path: str) -> None:
        path = os.path.abspath(path)
        recent = [path] + [p for p in self._recent_files() if p != path]
        self.settings.setValue('recent_files', json.dumps(recent[:MAX_RECENT_FILES]))
        self._fill_recent_menu()

    def _fill_recent_menu(self) -> None:
        self.recent_menu.clear()
        recent = [p for p in self._recent_files() if os.path.exists(p)]
        for path in recent:
            self.recent_menu.addAction(os.path.basename(path)).triggered.connect(lambda _=False, p=path: self.open_file(p))
        self.recent_menu.setEnabled(bool(recent))

    # ================================================================== Supercycle menu
    def new_supercycle(self) -> None:
        if self.controller.entry.locked:
            self.controller.message.emit(self.controller.locked_message(), 'warning')
            return
        templates = {}
        for scenario_name, schedule in self.controller.comparison_choices().items():
            for name, sc in schedule.supercycles.items():
                templates[f'{scenario_name} / {name}'] = sc
        catalogue = self.controller.schedule.catalogue
        dialog = NewSupercycleDialog(self, templates, catalogue.max_supercycle_length_s, catalogue.basic_period_s)
        if dialog.exec():
            self.editor.add_supercycle(dialog.name.text().strip(), dialog.period.value(), dialog.share.value(),
                                       dialog.chosen_template())

    # ================================================================== View / Help menus
    def show_compare(self, name_a: str = None, name_b: str = None) -> None:
        self.tabs.setCurrentWidget(self.compare_panel)
        if name_a and name_b:
            self.compare_panel.select(name_a, name_b)

    def toggle_scenario_list(self, visible: bool) -> None:
        self.scenario_box.setVisible(visible)

    def show_shortcuts(self) -> None:
        ShortcutSheet(self).exec()

    # ================================================================== layout memory
    def _restore_layout(self) -> None:
        geometry = self.settings.value('geometry')
        if geometry is not None:
            self.restoreGeometry(geometry)
        else:
            screen = QtWidgets.QApplication.primaryScreen().availableGeometry()
            self.resize(min(DEFAULT_SIZE[0], int(screen.width() * 0.96)), min(DEFAULT_SIZE[1], int(screen.height() * 0.92)))
        for splitter in self._splitters():
            state = self.settings.value(f'splitter/{splitter.objectName()}')
            if state is not None:
                splitter.restoreState(state)
        self.tabs.setCurrentIndex(int(self.settings.value('tab', 0) or 0))
        visible = str(self.settings.value('scenario_list', 'true')).lower() == 'true'
        self.actions['scenario_list'].setChecked(visible)
        self.scenario_box.setVisible(visible)

    def _splitters(self) -> list:
        return [self.main_splitter, self.left, self.supercycle_view.splitter, self.supercycle_view.outer]

    def _save_layout(self) -> None:
        self.settings.setValue('geometry', self.saveGeometry())
        for splitter in self._splitters():
            self.settings.setValue(f'splitter/{splitter.objectName()}', splitter.saveState())
        self.settings.setValue('tab', self.tabs.currentIndex())
        self.settings.setValue('scenario_list', 'true' if self.scenario_box.isVisible() else 'false')
        self.settings.setValue('last_scenario', self.controller.current_name)

    def closeEvent(self, event):
        dirty = [name for name in self.controller.open if self.controller.is_dirty(name)]
        if dirty and not self._confirm_discard(dirty):
            event.ignore()
            return
        self._save_layout()
        event.accept()
