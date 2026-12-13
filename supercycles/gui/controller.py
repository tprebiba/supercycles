"""
State of the GUI, without any widget: the open scenarios, what is selected, the edit history and
the locks. The panels only read from here and redraw when told to; every change of a scenario
goes through ScenarioController.apply_edit().

Signals (each action emits one of them, so each panel redraws once):
    scenario_changed    the content of the scenario shown changed (edit, undo, redo, revert)
    current_changed     another scenario is shown
    selection_changed   another supercycle is selected
    placement_changed   another cycle is selected in the grid (or none)
    state_changed       names, unsaved marks or locks of the open scenarios changed
    message(text, level) result of an action, for the message bar ('info', 'warning', 'error')
"""
import os
from dataclasses import dataclass, field
from typing import Callable, Optional

from matplotlib.backends.qt_compat import QtCore

from supercycles.gui.common import MAX_UNDO, Signal
from supercycles.schedule import Schedule
from supercycles.supercycle import PlacementError


@dataclass
class OpenScenario:
    """A scenario open in the GUI, with its origin, its lock and its edit history."""
    schedule: Schedule
    source: str                       # 'module' (scenarios package), 'file' (YAML) or 'new'
    module: object = None             # scenarios package module, for source == 'module'
    path: Optional[str] = None        # YAML file, for source == 'file'
    dirty: bool = False               # changed since loaded / saved
    locked: bool = False              # True: no edit is possible (default for what comes from disk)
    overwrite_confirmed: bool = False # the user already agreed to overwrite its file once
    undo: list = field(default_factory=list)   # [(label, Schedule before the edit)]
    redo: list = field(default_factory=list)

    def saved_version(self) -> Optional[Schedule]:
        """The scenario as on disk (None for a new, never saved one)."""
        if self.source == 'module':
            return Schedule.from_scenario(self.module)
        if self.source == 'file':
            return Schedule.load(self.path)
        return None

    @property
    def origin(self) -> str:
        return {'module': 'scenarios package', 'file': self.path or '', 'new': 'not saved yet'}[self.source]


class ScenarioController(QtCore.QObject):
    scenario_changed = Signal()
    current_changed = Signal()
    selection_changed = Signal()
    placement_changed = Signal()
    state_changed = Signal()
    message = Signal(str, str)

    def __init__(self, scenario_modules: dict):
        super().__init__()
        self.modules = dict(scenario_modules)          # name -> module of the scenarios package
        self.open = {name: None for name in self.modules}   # name -> OpenScenario (built when first used)
        self.current_name: Optional[str] = None
        self.selected_name: Optional[str] = None       # selected supercycle
        self.selected_placement: Optional[int] = None  # id of the selected cycle in the grid

    # ================================================================== access
    def entry_of(self, name: str) -> OpenScenario:
        """The open scenario called name (modules of the scenarios package are built when first used)."""
        if self.open[name] is None:
            module = self.modules[name]
            self.open[name] = OpenScenario(Schedule.from_scenario(module), 'module', module=module, locked=True)
        return self.open[name]

    @property
    def entry(self) -> OpenScenario:
        return self.entry_of(self.current_name)

    @property
    def schedule(self) -> Schedule:
        return self.entry.schedule

    @property
    def supercycle(self):
        """The selected supercycle of the scenario shown (None if there is none)."""
        return self.schedule.supercycles.get(self.selected_name)

    def is_dirty(self, name: str) -> bool:
        return self.open[name] is not None and self.open[name].dirty

    def is_locked(self, name: str) -> bool:
        return self.open[name] is None or self.open[name].locked     # not built yet = package = locked

    def unique_name(self, name: str) -> str:
        candidate, n = name, 2
        while candidate in self.open:
            candidate, n = f'{name} ({n})', n + 1
        return candidate

    def comparison_choices(self) -> dict:
        """Open scenarios for the comparison (+ the saved version of those with unsaved changes)."""
        choices = {}
        for name in self.open:
            entry = self.entry_of(name)
            choices[name + (' *' if entry.dirty else '')] = entry.schedule
            if entry.dirty and entry.source != 'new':
                choices[f'{name} (as saved)'] = entry.saved_version()
        return choices

    # ================================================================== showing and selecting
    def show(self, name: str) -> None:
        self.current_name = name
        names = list(self.schedule.supercycles)
        self.selected_name = names[0] if names else None
        self.selected_placement = None
        self.current_changed.emit()
        self.state_changed.emit()

    def select_supercycle(self, name: Optional[str]) -> None:
        if name != self.selected_name:
            self.selected_name = name
            self.selected_placement = None
            self.selection_changed.emit()

    def select_placement(self, placement_id: Optional[int]) -> None:
        if placement_id != self.selected_placement:
            self.selected_placement = placement_id
            self.placement_changed.emit()

    def _fix_selection(self) -> None:
        """After an edit or undo: keep the selection only if it still exists."""
        if self.selected_name not in self.schedule.supercycles:
            names = list(self.schedule.supercycles)
            self.selected_name = names[0] if names else None
        sc = self.supercycle
        if sc is None or self.selected_placement not in sc.placements:
            self.selected_placement = None

    # ================================================================== open scenarios
    def add_open(self, entry: OpenScenario, show: bool = True) -> str:
        name = self.unique_name(entry.schedule.name or 'scenario')
        entry.schedule.name = name
        self.open[name] = entry
        if show:
            self.show(name)
        else:
            self.state_changed.emit()
        return name

    def open_file(self, path: str, show: bool = True) -> str:
        """Open a YAML scenario (locked). Raises if the file cannot be read."""
        return self.add_open(OpenScenario(Schedule.load(path), 'file', path=path, locked=True), show)

    def new_scenario(self, name: str, hours: float, template: Optional[Schedule], catalogue) -> str:
        """A new scenario (editable): empty, or a copy of an open one."""
        if template is None:
            schedule = Schedule.empty(name, hours, catalogue=catalogue)
        else:
            schedule = template.copy(name)
            schedule.run_length_hours = float(hours)
        return self.add_open(OpenScenario(schedule, 'new', dirty=True))

    def duplicate(self) -> str:
        """Editable copy of the scenario shown, next to it (e.g. to compare them)."""
        copy = self.schedule.copy(f'{self.current_name} (copy)')
        return self.add_open(OpenScenario(copy, 'new', dirty=True))

    def save_to(self, path: str) -> None:
        """Write the scenario shown to a YAML file; it is then known by the name of the file."""
        entry = self.entry
        old_name = self.current_name
        was_module = entry.source == 'module'
        new_name = os.path.splitext(os.path.basename(path))[0]
        if new_name != old_name:
            new_name = self.unique_name(new_name)
            self.open = {(new_name if n == old_name else n): e for n, e in self.open.items()}
            if was_module:                           # keep the original of the package in the list
                self.open[old_name] = None
            entry.schedule.name = new_name
            self.current_name = new_name
        entry.schedule.save(path)
        if entry.source != 'file' or entry.path != path:
            entry.overwrite_confirmed = True         # chosen in a Save as dialog
        entry.source, entry.path, entry.module, entry.dirty = 'file', path, None, False
        self.state_changed.emit()
        self.message.emit(f'Saved to {path}', 'info')

    def close(self, name: str) -> None:
        names = list(self.open)
        if len(names) == 1:
            return
        index = names.index(name)
        del self.open[name]
        if name == self.current_name:
            self.show(list(self.open)[max(index - 1, 0)])
        else:
            self.state_changed.emit()

    def revert(self) -> None:
        entry = self.entry
        saved = entry.saved_version()
        if saved is None or not entry.dirty:
            return
        entry.undo.append(('revert', entry.schedule))
        saved.name = self.current_name
        entry.schedule, entry.dirty = saved, False
        self._fix_selection()
        self.scenario_changed.emit()
        self.state_changed.emit()

    # ================================================================== lock
    def set_locked(self, locked: bool) -> None:
        entry = self.entry
        if entry.locked != locked:
            entry.locked = locked
            self.state_changed.emit()
            self.message.emit(f'{self.current_name}: ' + ('locked' if locked else
                              'editing. Package and files are only written by Save / Save as'), 'info')

    def locked_message(self) -> str:
        return (f'{self.current_name} is locked. Press Ctrl+E (or the lock button) to edit it, '
                f'or Ctrl+D to edit a copy.')

    # ================================================================== edits
    def apply_edit(self, label: str, change: Callable[[], object]) -> bool:
        """
        Run an edit of the scenario shown. change() uses the methods of Supercycle / Schedule.
        Locked scenario or failure: nothing changes and the reason goes to the message bar.
        Success: undo point, unsaved mark, one scenario_changed signal, and a warning if the
        edit created new errors (length / power limit) in the selected supercycle.
        """
        entry = self.entry
        if entry.locked:
            self.message.emit(self.locked_message(), 'warning')
            return False
        before, placement_before = entry.schedule.copy(), self.selected_placement
        errors_before = self._errors_of_selected()
        try:
            change()
        except (PlacementError, ValueError, KeyError) as error:
            entry.schedule = before                   # whatever happened, back to the start
            self.selected_placement = placement_before
            self.message.emit(f'Cannot {label}: {error}', 'error')
            return False
        entry.undo = (entry.undo + [(label, before)])[-MAX_UNDO:]
        entry.redo.clear()
        entry.dirty = True
        self._fix_selection()
        self.scenario_changed.emit()
        self.state_changed.emit()
        new_errors = [e for e in self._errors_of_selected() if e not in errors_before]
        if new_errors:
            self.message.emit(f'{label}: done, but {self.selected_name}: ' + '; '.join(new_errors)
                              + '  (Ctrl+Z to undo)', 'warning')
        else:
            self.message.emit(f'Done: {label}  (Ctrl+Z to undo)', 'info')
        return True

    def _errors_of_selected(self) -> list:
        sc = self.supercycle
        return [issue.message for issue in sc.validate() if issue.level == 'error'] if sc else []

    def undo(self) -> None:
        self._step_history(self.entry.undo, self.entry.redo, 'Undone')

    def redo(self) -> None:
        self._step_history(self.entry.redo, self.entry.undo, 'Redone')

    def _step_history(self, source: list, target: list, verb: str) -> None:
        if self.entry.locked:
            self.message.emit(self.locked_message(), 'warning')
            return
        if not source:
            self.message.emit(f'Nothing to {verb[:-2].lower()}', 'info')
            return
        label, schedule = source.pop()
        target.append((label, self.entry.schedule))
        self.entry.schedule = schedule
        self.entry.dirty = True
        self._fix_selection()
        self.scenario_changed.emit()
        self.state_changed.emit()
        self.message.emit(f'{verb}: {label}', 'info')
