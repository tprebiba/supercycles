"""
Edit operations of the GUI: every change a user can make to a scenario, in one class.

ScenarioEditor turns a user action (button, menu, drop on the grid, key) into a call of the
editing methods of Supercycle / Schedule, run through ScenarioController.apply_edit(): if the
scenario is locked or the change is refused (PlacementError, ...), nothing changes and the
reason goes to the message bar. The only pop-ups left are questions before an edit that removes
more than what was pointed at.
"""
from typing import Optional

from matplotlib.backends.qt_compat import QtWidgets

from supercycles.gui.common import ask, describe
from supercycles.gui.controller import ScenarioController
from supercycles.supercycle import PlacementError, Supercycle


class ScenarioEditor:

    def __init__(self, controller: ScenarioController, parent: QtWidgets.QWidget):
        self.controller = controller
        self.parent = parent                  # for the few questions asked in a dialog

    # ------------------------------------------------------------------ helpers
    @property
    def schedule(self):
        return self.controller.schedule

    def _sc(self) -> Supercycle:
        """The selected supercycle of the current schedule (looked up again inside each edit:
        apply_edit may have replaced the schedule since the action started)."""
        return self.controller.schedule.supercycles[self.controller.selected_name]

    def _selected_or_tell(self) -> Optional[Supercycle]:
        sc = self.controller.supercycle
        if sc is None:
            self.controller.message.emit('Select a supercycle first (or add one)', 'warning')
        return sc

    def _apply(self, label: str, change) -> bool:
        return self.controller.apply_edit(label, change)

    def _locked(self) -> bool:
        """True (and a message) if the scenario shown is locked: checked before asking questions."""
        if self.controller.entry.locked:
            self.controller.message.emit(self.controller.locked_message(), 'warning')
            return True
        return False

    def unique_supercycle_name(self, name: str) -> str:
        candidate, n = name, 2
        while candidate in self.schedule.supercycles:
            candidate, n = f'{name} {n}', n + 1
        return candidate

    # ================================================================== run and list of supercycles
    def set_run_length(self, hours: float) -> None:
        if hours != self.schedule.run_length_hours:
            self._apply('change the run length', lambda: setattr(self.schedule, 'run_length_hours', float(hours)))

    def add_supercycle(self, name: str, period_bp: int, share: float, template: Optional[Supercycle]) -> None:
        """New supercycle: empty, or a copy of any supercycle of any open scenario."""
        def change():
            if template is None:
                self.schedule.new_supercycle(name, period_bp, share)
            else:   # rebuilt with the catalogue of this scenario (beams may differ between scenarios)
                data = dict(template.to_dict(), name=name)
                self.schedule.add_supercycle(Supercycle.from_dict(data, self.schedule.catalogue), share)
        if self._apply(f'add supercycle {name!r}', change):
            self.controller.select_supercycle(name)

    def duplicate_supercycle(self) -> None:
        sc = self._selected_or_tell()
        if sc is None:
            return
        name = self.unique_supercycle_name(f'{sc.name} (copy)')
        in_averages = sc.name not in self.schedule.not_in_averages
        if self._apply(f'duplicate {sc.name!r}', lambda: self.schedule.add_supercycle(sc.copy(name), 0.0, in_averages)):
            self.controller.select_supercycle(name)

    def remove_supercycle(self) -> None:
        sc = self._selected_or_tell()
        if sc is not None:
            self._apply(f'remove supercycle {sc.name!r}', lambda: self.schedule.remove_supercycle(sc.name))

    def move_supercycle(self, step: int) -> None:
        sc = self._selected_or_tell()
        if sc is not None:
            self._apply(f'move {sc.name!r} {"up" if step < 0 else "down"}',
                        lambda: self.schedule.move_supercycle(sc.name, step))

    def move_supercycle_up(self) -> None:
        self.move_supercycle(-1)

    def move_supercycle_down(self) -> None:
        self.move_supercycle(+1)

    def set_in_averages(self, name: str, in_averages: bool) -> None:
        self._apply(f'{"include" if in_averages else "leave out"} {name!r} {"in" if in_averages else "of"} the averages',
                    lambda: self.schedule.set_in_averages(name, in_averages))

    def rescale_shares(self) -> None:
        self._apply('rescale the shares to 100 %', lambda: self.schedule.rescale_shares(keep=('Downtime',)))

    def rename_supercycle(self, old: str, new: str) -> None:
        if new and new != old and self._apply(f'rename {old!r}', lambda: self.schedule.rename_supercycle(old, new)):
            self.controller.select_supercycle(new)

    def set_share(self, name: str, share: float) -> None:
        if share != self.schedule.time_shares[name]:
            self._apply(f'set the share of {name!r}', lambda: self.schedule.set_share(name, share))

    # ================================================================== beams (intensity assumptions)
    def set_beam(self, cycle_key: str, destination: str, intensity: Optional[float] = None,
                 transmission: Optional[float] = None) -> None:
        """Change the intensity or transmission of one beam of a cycle type, for the whole scenario."""
        what = 'intensity' if intensity is not None else 'transmission'
        self._apply(f'set the {what} of {cycle_key} → {destination}',
                    lambda: self.schedule.set_beam(cycle_key, intensity, transmission, destination))

    def reset_beam(self, cycle_key: str, destination: str) -> None:
        self._apply(f'reset {cycle_key} → {destination} to the catalogue',
                    lambda: self.schedule.reset_beam(cycle_key, destination))

    # ================================================================== one supercycle: structure
    def set_period(self, new: int) -> None:
        sc = self._selected_or_tell()
        if sc is None or new == sc.period_bp:
            return
        old = sc.period_bp
        if new > old:   # BPs added at the end, before the injections that wrap around
            self._apply(f'lengthen {sc.name!r} to {new} BP', lambda: self._sc().insert_bps(old + 1, new - old))
        else:
            self._apply(f'shorten {sc.name!r} to {new} BP', lambda: self._sc().remove_bps(new + 1, old - new))

    def insert_bps(self, bp: int) -> None:
        if self._locked():
            return
        n, ok = QtWidgets.QInputDialog.getInt(self.parent, 'Insert BPs', f'Number of empty BPs to insert before BP {bp}:', 1, 1, 100)
        if ok:
            self._apply(f'insert {n} BP(s) at BP {bp}', lambda: self._sc().insert_bps(bp, n))

    def remove_bp(self, bp: int) -> None:
        self._apply(f'remove BP {bp}', lambda: self._sc().remove_bps(bp, 1))

    # ================================================================== one supercycle: cycles
    def place_cycle(self, key: str, bp: int, replace: bool = False) -> None:
        """
        Place a cycle (with its injections) at a BP. replace=True removes what is in the way
        (the drop preview shows it in red); otherwise a collision is refused.
        """
        if self._selected_or_tell() is None:
            return
        machine, cycle_id = key.split('.', 1)
        if replace:
            self._apply(f'place {key} at BP {bp}', lambda: self._select(self._sc().replace(machine, cycle_id, bp)))
        else:
            self._apply(f'place {key} at BP {bp}', lambda: self._select(self._sc().add(machine, cycle_id, bp)))

    def insert_cycle(self, key: str, bp: Optional[int]) -> None:
        """Insert a cycle at a BP (or after the last one of its machine if bp is None): the supercycle gets longer."""
        sc = self._selected_or_tell()
        if sc is None or self._locked():
            return
        machine, cycle_id = key.split('.', 1)
        where = 'at the end' if bp is None else f'at BP {bp}'
        trial = sc.copy()
        try:
            trial.insert(machine, cycle_id, bp)
            replace = False
        except PlacementError as error:
            if ask(self.parent, f'Insert {key}', f'Even after lengthening the supercycle:\n\n{error}\n\n'
                                                 f'Remove the cycles in the way?', ['Remove them and insert']) is None:
                return
            replace = True
        self._apply(f'insert {key} {where}',
                    lambda: self._select(self._sc().insert(machine, cycle_id, bp, replace_conflicts=replace)))

    def append_cycle(self, key: str) -> None:
        """After the last cycle of its machine: in the free BPs there if it fits, otherwise lengthening the supercycle."""
        sc = self._selected_or_tell()
        if sc is None:
            return
        machine, cycle_id = key.split('.', 1)
        at_bp = sc.end_slot(machine, cycle_id)
        if at_bp is None:
            self.insert_cycle(key, None)
        else:
            self.place_cycle(key, at_bp)

    def move_placement(self, placement_id: int, new_bp: int, replace: bool = False) -> None:
        """
        Move a cycle with its injections so that it starts at new_bp. The injections are placed
        again at their catalogue offsets. replace=True removes what is in the way.
        """
        sc = self._selected_or_tell()
        if sc is None:
            return
        root = sc.root(placement_id)
        new_bp = sc.wrap(new_bp)
        if new_bp == root.start_bp:
            return
        machine, cycle_id = root.machine, root.cycle.id

        def change():
            self._sc().remove(root.id)
            placed = (self._sc().replace(machine, cycle_id, new_bp) if replace
                      else self._sc().add(machine, cycle_id, new_bp))
            self._select(placed)
        self._apply(f'move {root.cycle.key} from BP {root.start_bp} to BP {new_bp}', change)

    def nudge(self, step: int) -> None:
        """Move the selected cycle by step BPs (arrow keys)."""
        sc = self.controller.supercycle
        placement_id = self.controller.selected_placement
        if sc is None or placement_id is None:
            self.controller.message.emit('Click a cycle of the grid first', 'warning')
            return
        root = sc.root(placement_id)
        self.move_placement(root.id, root.start_bp + step)

    def remove_placement(self, placement_id: Optional[int] = None) -> None:
        """Remove a cycle (default: the selected one) with its injections."""
        sc = self.controller.supercycle
        placement_id = self.controller.selected_placement if placement_id is None else placement_id
        if sc is None or placement_id is None:
            self.controller.message.emit('Click a cycle of the grid first', 'warning')
            return
        root = sc.root(placement_id)
        self._apply(f'remove {root.cycle.key} at BP {root.start_bp}', lambda: self._sc().remove(root.id))

    def remove_and_close(self, placement_id: int) -> None:
        """Remove a cycle and shorten the supercycle by its length (cycles starting in the gap go too)."""
        if self._locked():
            return
        sc = self._sc()
        root = sc.root(placement_id)
        start, n = root.start_bp, root.cycle.length_bp
        trial = sc.copy()
        trial.remove(root.id)
        also = list(trial.cycles_starting_in(start, n))
        if also and ask(self.parent, 'Close the gap', f'Removing BP {start}–{start + n - 1} also removes the cycles '
                                                      f'starting there:\n\n  {describe(also)}', ['Remove them too']) is None:
            return

        def change():
            self._sc().remove(root.id)
            self._sc().remove_bps(start, n, remove_cycles=True)
        self._apply(f'remove {root.cycle.key} at BP {start} and close the gap', change)

    def fill(self, key: str) -> None:
        if self._selected_or_tell() is None:
            return
        machine, cycle_id = key.split('.', 1)
        self._apply(f'fill the free {machine} BPs with {cycle_id}', lambda: self._sc().fill(machine, cycle_id))

    def clear_machine(self, machine: str) -> None:
        def change():
            sc = self._sc()
            for placement in [p for p in sc.placements_on(machine) if p.parent is None]:
                sc.remove(placement.id)
        self._apply(f'clear {machine}', change)

    def _select(self, placement) -> None:
        """Inside an edit: the new cycle becomes the selected one (no signal: the edit sends one)."""
        self.controller.selected_placement = placement.id
