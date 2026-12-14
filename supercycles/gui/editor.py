"""
State of the GUI and every edit of a scenario, without any widget.

Editor keeps the open scenarios, which one is shown, the selected supercycle and cycle, the locks
and the undo history. Every edit goes through Editor.apply(), which calls the editing methods of
Supercycle / Schedule: if the scenario is locked or the change is refused, nothing changes.

The window passes three functions:
    notify(text, level)  show the result of an action ('info', 'warning' or 'error')
    changed()            redraw: called after every change of state
    ask(title, text)     yes / no question, before an edit that removes more than pointed at
"""
import os
from dataclasses import dataclass, field
from typing import Callable, Optional

from supercycles.schedule import Schedule
from supercycles.supercycle import PlacementError, Supercycle

MAX_UNDO = 100


@dataclass
class OpenScenario:
    """A scenario open in the GUI, with its origin, its lock and its edit history."""
    schedule: Schedule
    source: str                       # 'module' (scenarios package), 'file' (YAML) or 'new'
    module: object = None             # for source == 'module'
    path: Optional[str] = None        # for source == 'file'
    dirty: bool = False               # changed since loaded / saved
    locked: bool = False              # nothing can change (default for what comes from disk)
    overwrite_confirmed: bool = False # the user already agreed to overwrite its file
    undo: list = field(default_factory=list)   # [(label, Schedule before the edit)]
    redo: list = field(default_factory=list)

    def saved_version(self) -> Optional[Schedule]:
        if self.source == 'module':
            return Schedule.from_scenario(self.module)
        if self.source == 'file':
            return Schedule.load(self.path)
        return None


class Editor:

    def __init__(self, scenario_modules: dict, notify: Callable = None, changed: Callable = None,
                 ask: Callable = None):
        self.modules = dict(scenario_modules)
        self.open = {name: None for name in self.modules}    # name -> OpenScenario, built when first shown
        self.current_name = None
        self.selected_name = None                            # selected supercycle
        self.selected_placement = None                       # id of the selected cycle in the grid
        self.notify = notify or (lambda text, level='info': None)
        self.changed = changed or (lambda: None)
        self.ask = ask or (lambda title, text: True)

    # ================================================================== access
    def entry_of(self, name: str) -> OpenScenario:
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
    def supercycle(self) -> Optional[Supercycle]:
        return self.schedule.supercycles.get(self.selected_name)

    def is_dirty(self, name: str) -> bool:
        return self.open[name] is not None and self.open[name].dirty

    def unique_name(self, name: str) -> str:
        candidate, n = name, 2
        while candidate in self.open:
            candidate, n = f'{name} ({n})', n + 1
        return candidate

    def comparison_choices(self) -> dict:
        """label -> Schedule: the open scenarios, and the saved version of those with unsaved changes."""
        choices = {}
        for name in self.open:
            entry = self.entry_of(name)
            choices[name + (' *' if entry.dirty else '')] = entry.schedule
            if entry.dirty and entry.source != 'new':
                choices[f'{name} (as saved)'] = entry.saved_version()
        return choices

    # ================================================================== showing, selecting
    def show(self, name: str) -> None:
        self.current_name = name
        names = list(self.schedule.supercycles)
        self.selected_name = names[0] if names else None
        self.selected_placement = None
        self.changed()

    def select_supercycle(self, name: str) -> None:
        if name != self.selected_name:
            self.selected_name = name
            self.selected_placement = None
            self.changed()

    def _fix_selection(self) -> None:
        """After an edit or undo: keep the selection only if it still exists."""
        if self.selected_name not in self.schedule.supercycles:
            names = list(self.schedule.supercycles)
            self.selected_name = names[0] if names else None
        if self.supercycle is None or self.selected_placement not in self.supercycle.placements:
            self.selected_placement = None

    # ================================================================== open, save, close
    def add_open(self, entry: OpenScenario) -> str:
        name = self.unique_name(entry.schedule.name or 'scenario')
        entry.schedule.name = name
        self.open[name] = entry
        self.show(name)
        return name

    def open_file(self, path: str) -> str:
        """Open a YAML scenario (locked). Raises if the file cannot be read."""
        return self.add_open(OpenScenario(Schedule.load(path), 'file', path=path, locked=True))

    def new_scenario(self, name: str, hours: float, template: Optional[Schedule], catalogue) -> str:
        """A new, editable scenario: empty or a copy of an open one."""
        if template is None:
            schedule = Schedule.empty(name, hours, catalogue=catalogue)
        else:
            schedule = template.copy(name)
            schedule.run_length_hours = float(hours)
        return self.add_open(OpenScenario(schedule, 'new', dirty=True))

    def duplicate(self) -> str:
        """Editable copy of the scenario shown (e.g. to compare it with the original)."""
        return self.add_open(OpenScenario(self.schedule.copy(f'{self.current_name} (copy)'), 'new', dirty=True))

    def save_to(self, path: str) -> None:
        """Write the scenario shown to a YAML file; it then takes the name of the file."""
        entry, old_name = self.entry, self.current_name
        new_name = os.path.splitext(os.path.basename(path))[0]
        if new_name != old_name:
            new_name = self.unique_name(new_name)
            self.open = {(new_name if n == old_name else n): e for n, e in self.open.items()}
            if entry.source == 'module':           # the package original stays in the list
                self.open[old_name] = None
            entry.schedule.name = self.current_name = new_name
        entry.schedule.save(path)
        if entry.source != 'file' or entry.path != path:
            entry.overwrite_confirmed = True       # chosen in a Save as dialog
        entry.source, entry.path, entry.module, entry.dirty = 'file', path, None, False
        self.notify(f'Saved to {path}', 'info')
        self.changed()

    def close(self) -> None:
        names = list(self.open)
        index = names.index(self.current_name)
        del self.open[self.current_name]
        self.show(list(self.open)[max(index - 1, 0)])

    def revert(self) -> None:
        entry = self.entry
        saved = entry.saved_version()
        entry.undo.append(('revert', entry.schedule))
        saved.name = self.current_name
        entry.schedule, entry.dirty = saved, False
        self._fix_selection()
        self.changed()

    def set_locked(self, locked: bool) -> None:
        self.entry.locked = locked
        self.notify(f'{self.current_name}: ' + ('locked' if locked else
                    'editing (files are only written by Save / Save as)'), 'info')
        self.changed()

    def locked_message(self) -> str:
        return f'{self.current_name} is locked: Ctrl+E to edit it, or Ctrl+D to edit a copy'

    # ================================================================== edits and history
    def apply(self, label: str, change: Callable) -> bool:
        """
        Run change() on the scenario shown. Locked or refused: nothing changes, the reason is
        notified. Done: undo point, unsaved mark, redraw, and a warning if the selected supercycle
        now exceeds a limit (length, power) it did not exceed before.
        """
        entry = self.entry
        if entry.locked:
            self.notify(self.locked_message(), 'warning')
            return False
        before, placement_before = entry.schedule.copy(), self.selected_placement
        errors_before = self._errors()
        try:
            change()
        except (PlacementError, ValueError, KeyError) as error:
            entry.schedule, self.selected_placement = before, placement_before
            self.notify(f'Cannot {label}: {error}', 'error')
            return False
        entry.undo = (entry.undo + [(label, before)])[-MAX_UNDO:]
        entry.redo.clear()
        entry.dirty = True
        self._fix_selection()
        new_errors = [e for e in self._errors() if e not in errors_before]
        if new_errors:
            self.notify(f'{label}: done, but ' + '; '.join(new_errors) + '  (Ctrl+Z to undo)', 'warning')
        else:
            self.notify(f'Done: {label}  (Ctrl+Z to undo)', 'info')
        self.changed()
        return True

    def _errors(self) -> list:
        sc = self.supercycle
        return [issue.message for issue in sc.validate() if issue.level == 'error'] if sc else []

    def undo(self) -> None:
        self._step(self.entry.undo, self.entry.redo, 'Undone')

    def redo(self) -> None:
        self._step(self.entry.redo, self.entry.undo, 'Redone')

    def _step(self, source: list, target: list, verb: str) -> None:
        if self.entry.locked:
            self.notify(self.locked_message(), 'warning')
            return
        if not source:
            return
        label, schedule = source.pop()
        target.append((label, self.entry.schedule))
        self.entry.schedule, self.entry.dirty = schedule, True
        self._fix_selection()
        self.notify(f'{verb}: {label}', 'info')
        self.changed()

    def _no_supercycle(self) -> bool:
        """True (and a message) if no supercycle is selected."""
        if self.supercycle is None:
            self.notify('Add or select a supercycle first', 'warning')
            return True
        return False

    # ================================================================== the run and the list of supercycles
    def set_run_length(self, hours: float) -> None:
        if hours != self.schedule.run_length_hours:
            self.apply('change the run length', lambda: setattr(self.schedule, 'run_length_hours', float(hours)))

    def add_supercycle(self, name: str, period_bp: int, share: float, template: Optional[Supercycle]) -> None:
        """New supercycle: empty, or a copy of any supercycle of any open scenario."""
        def change():
            if template is None:
                self.schedule.new_supercycle(name, period_bp, share)
            else:   # rebuilt with the catalogue of this scenario (beams may differ between scenarios)
                data = dict(template.to_dict(), name=name)
                self.schedule.add_supercycle(Supercycle.from_dict(data, self.schedule.catalogue), share)
            self.selected_name = name
        self.apply(f'add supercycle {name!r}', change)

    def duplicate_supercycle(self) -> None:
        if self._no_supercycle():
            return
        sc = self.supercycle
        name = f'{sc.name} (copy)'
        while name in self.schedule.supercycles:
            name += "'"
        in_averages = sc.name not in self.schedule.not_in_averages

        def change():
            self.schedule.add_supercycle(sc.copy(name), 0.0, in_averages)
            self.selected_name = name
        self.apply(f'duplicate {sc.name!r}', change)

    def remove_supercycle(self) -> None:
        if self._no_supercycle():
            return
        name = self.selected_name
        self.apply(f'remove {name!r}', lambda: self.schedule.remove_supercycle(name))

    def move_supercycle(self, step: int) -> None:
        if self._no_supercycle():
            return
        name = self.selected_name
        self.apply(f'move {name!r}', lambda: self.schedule.move_supercycle(name, step))

    def rename_supercycle(self, old: str, new: str) -> None:
        def change():
            self.schedule.rename_supercycle(old, new)
            self.selected_name = new
        if new and new != old:
            self.apply(f'rename {old!r}', change)

    def set_share(self, name: str, share: float) -> None:
        if share != self.schedule.time_shares[name]:
            self.apply(f'set the share of {name!r}', lambda: self.schedule.set_share(name, share))

    def set_in_averages(self, name: str, in_averages: bool) -> None:
        self.apply(f'{"include" if in_averages else "exclude"} {name!r} in the averages',
                   lambda: self.schedule.set_in_averages(name, in_averages))

    def rescale_shares(self) -> None:
        self.apply('rescale the shares to 100 %', lambda: self.schedule.rescale_shares(keep=('Downtime',)))

    # ================================================================== beams (intensity assumptions)
    def set_beam(self, cycle_key: str, destination: str, intensity=None, transmission=None) -> None:
        """Change one beam of a cycle type, for every supercycle of the scenario."""
        self.apply(f'change {cycle_key} → {destination}',
                   lambda: self.schedule.set_beam(cycle_key, intensity, transmission, destination))

    def reset_beam(self, cycle_key: str, destination: str) -> None:
        self.apply(f'reset {cycle_key} → {destination}', lambda: self.schedule.reset_beam(cycle_key, destination))

    # ================================================================== the selected supercycle
    def _sc(self) -> Supercycle:
        """The selected supercycle, looked up inside each change (apply may restore a copy)."""
        return self.schedule.supercycles[self.selected_name]

    def _select(self, placement) -> None:
        self.selected_placement = placement.id

    def set_period(self, new: int) -> None:
        if self._no_supercycle():
            return
        old = self.supercycle.period_bp
        if new > old:      # BPs added at the end, before the injections that wrap around
            self.apply(f'lengthen to {new} BP', lambda: self._sc().insert_bps(old + 1, new - old))
        elif new < old:
            self.apply(f'shorten to {new} BP', lambda: self._sc().remove_bps(new + 1, old - new))

    def insert_bps(self, bp: int, n: int) -> None:
        self.apply(f'insert {n} BP at BP {bp}', lambda: self._sc().insert_bps(bp, n))

    def remove_bp(self, bp: int) -> None:
        self.apply(f'remove BP {bp}', lambda: self._sc().remove_bps(bp, 1))

    def place_cycle(self, key: str, bp: int, replace: bool = False) -> None:
        """Place a cycle (with its injections) at a BP; replace=True removes what is in the way."""
        if self._no_supercycle():
            return
        machine, cycle_id = key.split('.', 1)
        if replace:
            self.apply(f'place {key} at BP {bp}', lambda: self._select(self._sc().replace(machine, cycle_id, bp)))
        else:
            self.apply(f'place {key} at BP {bp}', lambda: self._select(self._sc().add(machine, cycle_id, bp)))

    def insert_cycle(self, key: str, bp: Optional[int]) -> None:
        """Insert a cycle at a BP (None: after the last one of its machine); the supercycle gets longer."""
        if self._no_supercycle():
            return
        machine, cycle_id = key.split('.', 1)
        replace = False
        try:
            self.supercycle.copy().insert(machine, cycle_id, bp)
        except PlacementError as error:
            if self.entry.locked or not self.ask(f'Insert {key}', f'Even after lengthening:\n\n{error}\n\n'
                                                                  f'Remove the cycles in the way?'):
                return self.apply(f'insert {key}', lambda: self._sc().insert(machine, cycle_id, bp))
            replace = True
        self.apply(f'insert {key}', lambda: self._select(self._sc().insert(machine, cycle_id, bp, replace_conflicts=replace)))

    def append_cycle(self, key: str) -> None:
        """After the last cycle of its machine: in the free BPs if it fits, otherwise lengthening the supercycle."""
        if self._no_supercycle():
            return
        machine, cycle_id = key.split('.', 1)
        at_bp = self.supercycle.end_slot(machine, cycle_id)
        if at_bp is None:
            self.insert_cycle(key, None)
        else:
            self.place_cycle(key, at_bp)

    def move_placement(self, placement_id: int, new_bp: int, replace: bool = False) -> None:
        """Move a cycle with its injections (placed again at their catalogue offsets)."""
        sc = self.supercycle
        root = sc.root(placement_id)
        new_bp = sc.wrap(new_bp)
        if new_bp == root.start_bp:
            return
        machine, cycle_id = root.machine, root.cycle.id

        def change():
            self._sc().remove(root.id)
            if replace:
                self._select(self._sc().replace(machine, cycle_id, new_bp))
            else:
                self._select(self._sc().add(machine, cycle_id, new_bp))
        self.apply(f'move {root.cycle.key} to BP {new_bp}', change)

    def nudge(self, step: int) -> None:
        """Move the selected cycle by step BPs (arrow keys)."""
        if self.selected_placement is not None:
            root = self.supercycle.root(self.selected_placement)
            self.move_placement(root.id, root.start_bp + step)

    def remove_placement(self, placement_id: Optional[int] = None) -> None:
        """Remove a cycle (default: the selected one) with its injections."""
        placement_id = self.selected_placement if placement_id is None else placement_id
        if placement_id is not None:
            root = self.supercycle.root(placement_id)
            self.apply(f'remove {root.cycle.key} at BP {root.start_bp}', lambda: self._sc().remove(root.id))

    def remove_and_close(self, placement_id: int) -> None:
        """Remove a cycle and shorten the supercycle by its length (cycles starting in the gap go too)."""
        root = self.supercycle.root(placement_id)
        start, n = root.start_bp, root.cycle.length_bp
        trial = self.supercycle.copy()
        trial.remove(root.id)
        also = list(trial.cycles_starting_in(start, n))
        if also and not self.entry.locked and not self.ask(
                'Close the gap', f'This also removes: {", ".join(p.cycle.key for p in also)}. Continue?'):
            return

        def change():
            self._sc().remove(root.id)
            self._sc().remove_bps(start, n, remove_cycles=True)
        self.apply(f'remove {root.cycle.key} and close the gap', change)

    def fill(self, key: str) -> None:
        if self._no_supercycle():
            return
        machine, cycle_id = key.split('.', 1)
        self.apply(f'fill the free {machine} BPs with {cycle_id}', lambda: self._sc().fill(machine, cycle_id))

    def clear_machine(self, machine: str) -> None:
        if self._no_supercycle():
            return
        def change():
            for placement in [p for p in self._sc().placements_on(machine) if p.parent is None]:
                self._sc().remove(placement.id)
        self.apply(f'clear {machine}', change)
