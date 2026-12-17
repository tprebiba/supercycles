"""
The editing pages of the scenario generator, one per kind of input:

    LimitsPage        run length, machine limits, beam assumptions
    SupercyclesPage   the requests: one supercycle per row, details of the selected one below
    TargetsPage       one target per deliverable: at least / aim / at most / maximize
    RulesPage         order rules, fairness bands, minimum PS users per supercycle
    FreedomPage       what the generator may add or choose, solver time limits

Every page reads and writes the Specification of the window (window.spec) and calls
window.changed() after each edit; window.show_spec() calls show() on every page.
"""
import dataclasses

from matplotlib.backends.qt_compat import QtCore, QtGui, QtWidgets

from supercycles.catalogue import load_catalogue
from supercycles.optimizer import rules as rule_types
from supercycles.optimizer.gui.editors import (CountsEditor, bold_font, combo, note, number_text, parse_number,
                                               section, spin, status_colour)
from supercycles.optimizer.gui.summary import QUANTITY_NAMES, number
from supercycles.optimizer.problem import Target
from supercycles.optimizer.specification import RULE_SETS, TARGET_SETS, SupercycleRequest, with_targets

Qt = QtCore.Qt


def _table(headers: list) -> QtWidgets.QTableWidget:
    table = QtWidgets.QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
    table.setAlternatingRowColors(True)
    return table


def _buttons(*pairs) -> QtWidgets.QHBoxLayout:
    """A row of buttons from (text, callback) pairs, left-aligned."""
    row = QtWidgets.QHBoxLayout()
    for text, callback in pairs:
        button = QtWidgets.QPushButton(text)
        button.clicked.connect(lambda checked=False, c=callback: c())
        row.addWidget(button)
    row.addStretch()
    return row


def _keys(text: str) -> list:
    """'SPS.SHiP, PS.TOF' -> ['SPS.SHiP', 'PS.TOF']."""
    return [part.strip() for part in text.replace(';', ',').split(',') if part.strip()]


# =============================================================================== limits and beams
class LimitsPage(QtWidgets.QWidget):

    def __init__(self, window):
        super().__init__()
        self.window = window
        self._filling = False
        files = load_catalogue()

        # run and machine limits
        self.run_length = spin(1, 20000, 5148, decimals=1, suffix=' h', step=24)
        self.power = spin(1, 200, 41.1, decimals=2, suffix=' MW', step=0.1)
        self.longest = spin(1.2, 300, 90, decimals=1, suffix=' s', step=1.2)
        for box in (self.run_length, self.power, self.longest):
            box.valueChanged.connect(self._limits_changed)
            box.setMaximumWidth(160)
        form = QtWidgets.QFormLayout()
        form.addRow('Run length', self.run_length)
        form.addRow('SPS power limit (average over a supercycle)', self.power)
        form.addRow('Longest supercycle', self.longest)
        reset = QtWidgets.QPushButton('Catalogue values')
        reset.setMaximumWidth(160)
        reset.setToolTip(f'SPS {files.machines["SPS"].average_power_limit_MW:g} MW, '
                         f'{files.max_supercycle_length_s:g} s')
        reset.clicked.connect(self._reset_limits)
        form.addRow('', reset)
        limits = QtWidgets.QWidget()
        limits.setLayout(form)

        # beams
        self.filter = QtWidgets.QLineEdit()
        self.filter.setPlaceholderText('Filter (e.g. SHiP, nTOF)')
        self.filter.textChanged.connect(self._filter)
        self.beams = _table(['Cycle', 'Beam to', 'Kind', 'Intensity [p]', 'Transmission', 'Delivered [p]'])
        self.beams.itemChanged.connect(self._beam_edited)
        self.beams.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.DoubleClicked)
        beams = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(beams)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.filter)
        layout.addWidget(self.beams)
        layout.addLayout(_buttons(('Reset selected beam', self._reset_beam)))

        page = QtWidgets.QVBoxLayout(self)
        page.addWidget(section('Run and machine limits',
                               'Never exceeded by a generated scenario. Scenario files keep only the beam '
                               'changes: a scenario opened in the viewer is checked against the catalogue limits.',
                               limits))
        page.addWidget(section('Beam assumptions',
                               'Intensity and transmission of every beam (double-click to change). Changes are '
                               'part of the problem (and of the generated scenario); in bold: different from the '
                               'catalogue files.', beams), stretch=1)

    # ------------------------------------------------------------------ show
    def show_spec(self) -> None:
        spec = self.window.spec
        files = load_catalogue()
        self._filling = True
        self.run_length.setValue(spec.run_length_hours or 0)
        self.power.setValue(spec.power_limits_MW.get('SPS', files.machines['SPS'].average_power_limit_MW))
        self.longest.setValue(spec.max_supercycle_length_s or files.max_supercycle_length_s)
        catalogue = files.with_beams(spec.beam_changes)
        self.beams.setRowCount(0)
        for cycle in catalogue.cycles.values():
            for beam in cycle.beams:
                original = files.cycle(cycle.key).beam_to(beam.destination)
                row = self.beams.rowCount()
                self.beams.insertRow(row)
                kind = 'main' if beam is cycle.beam else 'parasitic'
                values = [cycle.key, beam.destination, kind, number_text(beam.intensity),
                          f'{beam.transmission:g}', number(beam.delivered) if beam.delivered else '–']
                for column, text in enumerate(values):
                    item = QtWidgets.QTableWidgetItem(text)
                    if column not in (3, 4):
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if beam != original and column in (3, 4):
                        item.setFont(bold_font(self.beams))
                    item.setData(Qt.ItemDataRole.UserRole, (cycle.key, beam.destination, kind))
                    self.beams.setItem(row, column, item)
        self.beams.resizeColumnsToContents()
        self._filter(self.filter.text())
        self._filling = False

    # ------------------------------------------------------------------ edits
    def _limits_changed(self, *_) -> None:
        if self._filling:
            return
        spec = self.window.spec
        files = load_catalogue()
        spec.run_length_hours = self.run_length.value()
        power = round(self.power.value(), 6)
        spec.power_limits_MW = {} if power == files.machines['SPS'].average_power_limit_MW else {'SPS': power}
        longest = round(self.longest.value(), 6)
        spec.max_supercycle_length_s = None if longest == files.max_supercycle_length_s else longest
        self.window.changed()

    def _reset_limits(self) -> None:
        self.window.spec.power_limits_MW = {}
        self.window.spec.max_supercycle_length_s = None
        self.show_spec()
        self.window.changed()

    def _beam_edited(self, item) -> None:
        if self._filling:
            return
        key, destination, kind = item.data(Qt.ItemDataRole.UserRole)
        spec = self.window.spec
        try:
            value = parse_number(item.text())
            catalogue = load_catalogue().with_beams(spec.beam_changes)
            field = 'intensity' if item.column() == 3 else 'transmission'
            changed = catalogue.with_beam(key, destination=None if kind == 'main' else destination, **{field: value})
            spec.beam_changes = changed.beam_changes()
        except ValueError as error:
            self.window.notify(str(error), 'error')
        self.show_spec()
        self.window.changed()

    def _reset_beam(self) -> None:
        row = self.beams.currentRow()
        if row < 0:
            return
        key, destination, kind = self.beams.item(row, 0).data(Qt.ItemDataRole.UserRole)
        catalogue = load_catalogue().with_beams(self.window.spec.beam_changes)
        catalogue = catalogue.without_beam_change(key, None if kind == 'main' else destination)
        self.window.spec.beam_changes = catalogue.beam_changes()
        self.show_spec()
        self.window.changed()

    def _filter(self, text: str) -> None:
        text = text.strip().lower()
        for row in range(self.beams.rowCount()):
            words = ' '.join(self.beams.item(row, c).text().lower() for c in (0, 1))
            self.beams.setRowHidden(row, bool(text) and text not in words)


# =============================================================================== supercycles (requests)
class SupercyclesPage(QtWidgets.QWidget):
    """Overview of the requests on top; the selected supercycle in detail below."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self._filling = False
        keys = list(load_catalogue().cycles)

        self.overview = _table(['Supercycle', 'Share of the run', 'Must contain', 'Longest', 'Generated'])
        self.overview.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.overview.currentCellChanged.connect(lambda row, *_: self._show_detail(row))
        self.total = QtWidgets.QLabel()

        # detail of the selected supercycle
        self.name = QtWidgets.QLineEdit()
        self.name.editingFinished.connect(self._detail_changed)
        self.keep = QtWidgets.QCheckBox('Keep as it is in the start scenario (not generated)')
        self.share = spin(0, 100, 0, decimals=3, suffix=' %', step=0.5)
        self.share_free = QtWidgets.QCheckBox('Free: the generator chooses between')     # share_range
        self.share_min = spin(0, 100, 0, decimals=2, suffix=' %')
        self.share_max = spin(0, 100, 100, decimals=2, suffix=' %')
        self.in_averages = QtWidgets.QCheckBox('Counted in the averaged fluxes and currents')
        self.max_length = spin(0, 300, 0, suffix=' BP')
        self.max_length.setSpecialValueText('no limit')
        self.max_length.setToolTip('A supercycle that may not get longer keeps the rate of its LHC / AWAKE / MD cycles')
        self.required = CountsEditor(keys, self._detail_changed)
        self.own_choices = QtWidgets.QCheckBox('Own list of cycles the generator may add (else: the general list '
                                               'of the Freedom page)')
        self.choices = CountsEditor(keys, self._detail_changed, ranges=True)
        for box in (self.keep, self.share_free, self.in_averages, self.own_choices):
            box.toggled.connect(self._detail_changed)
        for box in (self.share, self.share_min, self.share_max, self.max_length):
            box.valueChanged.connect(self._detail_changed)
            box.setMaximumWidth(120)

        share_row = QtWidgets.QHBoxLayout()
        for widget in (self.share, self.share_free, self.share_min, QtWidgets.QLabel('and'), self.share_max):
            share_row.addWidget(widget)
        share_row.addStretch()
        form = QtWidgets.QFormLayout()
        form.addRow('Name', self.name)
        form.addRow('', self.keep)
        form.addRow('Share of the run', share_row)
        form.addRow('', self.in_averages)
        form.addRow('Longest', self.max_length)
        contents = QtWidgets.QHBoxLayout()
        contents.addWidget(section('Must contain', 'Top-level cycles; their injections follow.', self.required))
        choices_box = QtWidgets.QWidget()
        choices_layout = QtWidgets.QVBoxLayout(choices_box)
        choices_layout.setContentsMargins(0, 0, 0, 0)
        choices_layout.addWidget(self.own_choices)
        choices_layout.addWidget(self.choices)
        contents.addWidget(section('May add', '', choices_box))
        detail = QtWidgets.QGroupBox('Selected supercycle')
        detail_layout = QtWidgets.QVBoxLayout(detail)
        detail_layout.addLayout(form)
        detail_layout.addLayout(contents)
        self.detail = detail

        page = QtWidgets.QVBoxLayout(self)
        page.addWidget(note('Every supercycle of the scenario and what is asked of it. A fixed share, the cycles '
                            'it must contain and its longest length are requests: never changed by the generator.'))
        page.addWidget(self.overview, stretch=2)
        bottom = QtWidgets.QHBoxLayout()
        bottom.addLayout(_buttons(('Add', self._add), ('Duplicate', self._duplicate), ('Remove', self._remove),
                                  ('↑', lambda: self._move(-1)), ('↓', lambda: self._move(+1)),
                                  ('Scale the shares to 100 %', self._rescale)))
        bottom.addWidget(self.total)
        page.addLayout(bottom)
        page.addWidget(detail, stretch=3)

    # ------------------------------------------------------------------ show
    def show_spec(self, select: int = None) -> None:
        spec = self.window.spec
        row = self.overview.currentRow() if select is None else select
        self._filling = True
        self.overview.setRowCount(0)
        for request in spec.supercycles:
            self._overview_row(request)
        self.overview.resizeColumnsToContents()
        self.overview.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        total = sum(r.share for r in spec.supercycles if r.share_range is None)
        free = any(r.share_range is not None for r in spec.supercycles)
        self.total.setText(f'Fixed shares: {total:.3g} %' + (' (+ free shares)' if free else ''))
        self.total.setStyleSheet('' if free or abs(total - 100) < 0.05
                                 else f'color: {status_colour("fail").name()}; font-weight: 600;')
        self._filling = False
        row = min(max(row, 0), len(spec.supercycles) - 1)
        self.overview.setCurrentCell(row, 0)
        self._show_detail(row)

    def _overview_row(self, request: SupercycleRequest) -> None:
        row = self.overview.rowCount()
        self.overview.insertRow(row)
        if request.share_range is not None:
            share = f'{request.share_range[0]:g}-{request.share_range[1]:g} % (free)'
        else:
            share = f'🔒 {request.share:g} %'
        contents = 'kept as in the start scenario' if request.keep else (
            ', '.join(f'{n} {k}' if n != 1 else k for k, n in request.required.items()) or '–')
        longest = f'≤ {request.max_length_bp} BP' if request.max_length_bp and not request.keep else ''
        values = [request.name, share, contents, longest, 'no' if request.keep else 'yes']
        for column, text in enumerate(values):
            item = QtWidgets.QTableWidgetItem(text)
            if not request.in_averages:
                item.setForeground(QtGui.QColor('#888780'))
            self.overview.setItem(row, column, item)

    def _show_detail(self, row: int) -> None:
        spec = self.window.spec
        if not 0 <= row < len(spec.supercycles):
            self.detail.setEnabled(False)
            return
        request = spec.supercycles[row]
        self._filling = True
        self.detail.setEnabled(True)
        self.detail.setTitle(f'Selected supercycle: {request.name}')
        self.name.setText(request.name)
        self.keep.setChecked(request.keep)
        self.share.setValue(request.share)
        low, high = request.share_range or (0.0, 100.0)
        self.share_free.setChecked(request.share_range is not None)
        self.share_min.setValue(low)
        self.share_max.setValue(high)
        self.in_averages.setChecked(request.in_averages)
        self.max_length.setValue(request.max_length_bp or 0)
        self.required.set_values(request.required)
        self.own_choices.setChecked(request.choices is not None)
        self.choices.set_values(request.choices if request.choices is not None else spec.choices)
        self._enable_detail(request)
        self._filling = False

    def _enable_detail(self, request: SupercycleRequest) -> None:
        generated = not request.keep
        for widget in (self.max_length, self.required, self.own_choices):
            widget.setEnabled(generated)
        self.choices.setEnabled(generated and request.choices is not None)
        free = request.share_range is not None
        self.share.setEnabled(not free)
        self.share_min.setEnabled(free)
        self.share_max.setEnabled(free)

    # ------------------------------------------------------------------ edits
    def _current(self):
        row = self.overview.currentRow()
        spec = self.window.spec
        return (row, spec.supercycles[row]) if 0 <= row < len(spec.supercycles) else (row, None)

    def _detail_changed(self, *_) -> None:
        if self._filling:
            return
        row, request = self._current()
        if request is None:
            return
        name = self.name.text().strip()
        if name and name != request.name:
            if any(r.name == name for r in self.window.spec.supercycles):
                self.window.notify(f'there is already a supercycle called {name!r}', 'error')
            else:
                request.name = name
        request.keep = self.keep.isChecked()
        request.share = round(self.share.value(), 6)
        request.share_range = ((self.share_min.value(), self.share_max.value()) if self.share_free.isChecked()
                               else None)
        request.in_averages = self.in_averages.isChecked()
        request.max_length_bp = self.max_length.value() or None
        request.required = self.required.values()
        request.choices = self.choices.values() if self.own_choices.isChecked() else None
        self._enable_detail(request)
        self.show_spec(select=row)                     # the overview row shows the change
        self.window.changed()

    def _add(self) -> None:
        spec = self.window.spec
        names = {r.name for r in spec.supercycles}
        name, n = 'New supercycle', 2
        while name in names:
            name, n = f'New supercycle ({n})', n + 1
        spec.supercycles.append(SupercycleRequest(name=name, share=0.0))
        self.show_spec(select=len(spec.supercycles) - 1)
        self.window.changed()

    def _duplicate(self) -> None:
        row, request = self._current()
        if request is None:
            return
        copy = dataclasses.replace(request, name=f'{request.name} (copy)', required=dict(request.required),
                                   choices=None if request.choices is None else dict(request.choices))
        self.window.spec.supercycles.insert(row + 1, copy)
        self.show_spec(select=row + 1)
        self.window.changed()

    def _remove(self) -> None:
        row, request = self._current()
        if request is None:
            return
        del self.window.spec.supercycles[row]
        self.show_spec(select=row)
        self.window.changed()

    def _move(self, step: int) -> None:
        row, request = self._current()
        requests = self.window.spec.supercycles
        new = row + step
        if request is None or not 0 <= new < len(requests):
            return
        requests.insert(new, requests.pop(row))
        self.show_spec(select=new)
        self.window.changed()

    def _rescale(self) -> None:
        """Scale the fixed shares (all but Downtime) so that the total is 100 %."""
        requests = [r for r in self.window.spec.supercycles if r.share_range is None]
        kept = sum(r.share for r in requests if r.name == 'Downtime')
        scaled = [r for r in requests if r.name != 'Downtime']
        total = sum(r.share for r in scaled)
        if total <= 0:
            return
        for request in scaled:
            request.share = round(request.share * (100 - kept) / total, 6)
        self.show_spec()
        self.window.changed()


# =============================================================================== targets
class TargetsPage(QtWidgets.QWidget):
    """One target per row (one row per deliverable), edited in place."""

    COLUMNS = ['Facility', 'Quantity', 'At least', 'Aim (at least)', 'At most', 'Maximize', 'Weight', '× reference',
               'Reference']

    def __init__(self, window):
        super().__init__()
        self.window = window
        self._filling = False
        self.table = _table(self.COLUMNS)
        sets = QtWidgets.QToolButton()
        sets.setText('Add a set of targets ▾')
        sets.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QtWidgets.QMenu(sets)
        for name in TARGET_SETS:
            menu.addAction(name, lambda name=name: self._add_set(name))
        sets.setMenu(menu)
        buttons = _buttons(('Add target', self._add), ('Remove', self._remove))
        buttons.insertWidget(2, sets)

        page = QtWidgets.QVBoxLayout(self)
        page.addWidget(note('One line per deliverable. At least / at most: never crossed (no scenario is generated '
                            'if they cannot hold; the generator then says which ones are out of reach). Aim: at '
                            'least this if possible, each 1 % short costs weight / 100. Maximize: each 1 % more (of '
                            'the reference value) is worth weight / 100. So an aim of weight 10 is given up by 1 % '
                            'only for 10 % more of a maximized quantity of weight 1. Empty: not asked. '
                            '"× reference": the values are factors of the reference scenario.'))
        page.addWidget(self.table)
        page.addLayout(buttons)

    WIDTHS = [150, 140, 80, 95, 80, 70, 70, 80]                # the last column stretches

    def show_spec(self) -> None:
        self._filling = True
        self.table.setRowCount(0)
        for target in self.window.spec.targets:
            self._append(target)
        for column, width in enumerate(self.WIDTHS):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(len(self.COLUMNS) - 1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self._filling = False

    def _append(self, target: Target) -> None:
        catalogue = self.window.catalogue
        row = self.table.rowCount()
        self.table.insertRow(row)
        facilities = list(catalogue.facilities)
        facility = combo([catalogue.facilities[f].name for f in facilities], target.facility, data=facilities)
        quantities = list(QUANTITY_NAMES)
        quantity = combo([QUANTITY_NAMES[q] for q in quantities], target.quantity, data=quantities)
        values = [QtWidgets.QLineEdit(number_text(v)) for v in (target.minimum, target.aim, target.maximum)]
        maximize = QtWidgets.QCheckBox()
        maximize.setChecked(target.maximize)
        weight = spin(0, 1000, target.weight, decimals=2, step=1)
        relative = QtWidgets.QCheckBox()
        relative.setChecked(target.relative)
        for column, widget in enumerate([facility, quantity, *values, maximize, weight, relative]):
            self.table.setCellWidget(row, column, widget)
        for widget in (facility, quantity):
            widget.currentIndexChanged.connect(lambda *_, r=row: self._row_changed(r))
        for widget in values:
            widget.setPlaceholderText('–')
            widget.editingFinished.connect(lambda r=row: self._row_changed(r))
        for widget in (maximize, relative):
            widget.toggled.connect(lambda *_, r=row: self._row_changed(r))
        weight.valueChanged.connect(lambda *_, r=row: self._row_changed(r))
        self._describe(row, target)

    def _describe(self, row: int, target: Target) -> None:
        """Weight enabled for an aim or maximize only; the reference value."""
        self.table.cellWidget(row, 6).setEnabled(target.aim is not None or target.maximize)
        reference = self.window.reference_value(target.facility, target.quantity)
        item = QtWidgets.QTableWidgetItem(number(reference) if reference is not None else '–')
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.table.setItem(row, 8, item)

    def _row_target(self, row: int) -> Target:
        """The target of a table row (raises ValueError if a value is not a number)."""
        widget = self.table.cellWidget
        minimum, aim, maximum = (parse_number(widget(row, column).text()) if widget(row, column).text().strip()
                                 else None for column in (2, 3, 4))
        return Target(widget(row, 0).currentData(), widget(row, 1).currentData(), minimum=minimum, aim=aim,
                      maximum=maximum, maximize=widget(row, 5).isChecked(), weight=widget(row, 6).value(),
                      relative=widget(row, 7).isChecked())

    def _row_changed(self, row: int) -> None:
        if self._filling:
            return
        try:
            target = self._row_target(row)
        except ValueError as error:
            self.window.notify(str(error), 'error')
            return
        self.window.spec.targets[row] = target
        self._filling = True
        self._describe(row, target)
        self._filling = False
        self.window.changed()

    def _add(self) -> None:
        self.window.spec.targets.append(Target('SHiP', 'protons_per_run', minimum=4e19))
        self.show_spec()
        self.table.setCurrentCell(self.table.rowCount() - 1, 0)
        self.window.changed()

    def _remove(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self.window.spec.targets):
            del self.window.spec.targets[row]
            self.show_spec()
            self.window.changed()

    def _add_set(self, name: str) -> None:
        """Add a ready-made set: a target on a deliverable already there replaces it."""
        before = {(t.facility, t.quantity) for t in self.window.spec.targets}
        added = TARGET_SETS[name]
        self.window.spec.targets = with_targets(self.window.spec.targets, added)
        replaced = sum((t.facility, t.quantity) in before for t in added)
        self.show_spec()
        self.window.notify(f'{len(added) - replaced} target(s) added' + (f', {replaced} replaced' if replaced else ''))
        self.window.changed()


# =============================================================================== rules and fairness
# rule kind -> (label, class, how the columns 'cycles', 'other', 'number' are used)
RULES = {
    'preceded_by': ('Every block of … starts right after …', rule_types.PrecededBy, ('cycles', 'by', None)),
    'followed_by': ('Every block of … ends right before …', rule_types.FollowedBy, ('cycles', 'by', None)),
    'just_after': ('… starts right after one of …', rule_types.JustAfter, ('cycle', 'after', None)),
    'just_before': ('… ends right before one of …', rule_types.JustBefore, ('cycle', 'before', None)),
    'never_after': ('… never within N BP after …', rule_types.NeverAfter, ('cycle', 'other', 'gap')),
    'never_before': ('… never within N BP before …', rule_types.NeverBefore, ('cycle', 'other', 'gap')),
    'max_in_a_row': ('At most N … back to back', rule_types.MaxInARow, ('cycle', None, 'n')),
    'min_distance': ('… at least N BP apart', rule_types.MinDistance, ('cycle', None, 'bps')),
    'at_the_end': ('… together at the end', rule_types.AtTheEnd, ('cycles', None, None)),
}
_PLURAL = {'cycles', 'after', 'before'}          # fields holding several cycles


def rule_kind(rule) -> str:
    return next(kind for kind, (_, cls, _) in RULES.items() if isinstance(rule, cls))


class RulesPage(QtWidgets.QWidget):

    def __init__(self, window):
        super().__init__()
        self.window = window
        self._filling = False
        keys = list(load_catalogue().cycles)

        self.rules = _table(['Rule', 'Cycles', 'Other cycle(s)', 'N', 'Means'])
        rules = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(rules)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.rules)
        sets = QtWidgets.QToolButton()
        sets.setText('Add a set of rules ▾')
        sets.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QtWidgets.QMenu(sets)
        for name in RULE_SETS:
            menu.addAction(name, lambda n=name: self._add_rule_set(n))
        sets.setMenu(menu)
        buttons = _buttons(('Add rule', self._add_rule), ('Remove', self._remove_rule))
        buttons.insertWidget(2, sets)
        layout.addLayout(buttons)

        self.bands = _table(['Facility', 'From (× average)', 'To (× average)'])
        bands = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(bands)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.bands)
        layout.addLayout(_buttons(('Add band', self._add_band), ('Remove', self._remove_band)))

        self.min_fill = CountsEditor(keys, self._min_fill_changed)

        page = QtWidgets.QVBoxLayout(self)
        page.addWidget(section('Order rules', 'Respected in every generated supercycle. Several cycles: separate '
                               'them with commas (e.g. PS.LHC_filling, PS.LHC_pilot). The rules have the meaning '
                               'of the timing-lic constraints (JUST_AFTER, NEVER_BEFORE, ...). "In a row" counts '
                               'cycles back to back; how many a supercycle may contain in total is the Max of '
                               'page 5 (Freedom).', rules), stretch=2)
        fairness = QtWidgets.QHBoxLayout()
        fairness.addWidget(section('Fairness bands', 'Hard limits, no weight: in every generated supercycle, the '
                                   'flux of the facility stays within these factors of its run average (users get '
                                   'beam in every supercycle, not all of it in a few).', bands))
        fairness.addWidget(section('Minimum per supercycle', 'Cycles of the PS users that every generated '
                                   'supercycle contains at least.', self.min_fill))
        page.addLayout(fairness, stretch=1)

    def show_spec(self) -> None:
        spec = self.window.spec
        self._filling = True
        self.rules.setRowCount(0)
        for rule in spec.rules:
            self._append_rule(rule)
        header = self.rules.horizontalHeader()
        for column, width in enumerate([230, 0, 130, 50, 260]):
            if width:
                header.setSectionResizeMode(column, QtWidgets.QHeaderView.ResizeMode.Interactive)
                self.rules.setColumnWidth(column, width)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.bands.setRowCount(0)
        for facility, band in spec.regularity.items():
            self._append_band(facility, band)
        self.bands.resizeColumnsToContents()
        self.min_fill.set_values(spec.min_fill)
        self._filling = False

    # ------------------------------------------------------------------ rules
    def _append_rule(self, rule) -> None:
        kind = rule_kind(rule)
        _, _, (first, second, third) = RULES[kind]
        values = dataclasses.asdict(rule)
        row = self.rules.rowCount()
        self.rules.insertRow(row)
        kinds = combo([label for label, _, _ in RULES.values()], kind, data=list(RULES))
        cycles = QtWidgets.QLineEdit(', '.join(values[first]) if first in _PLURAL else values[first])
        other = QtWidgets.QLineEdit('' if second is None else (', '.join(values[second]) if second in _PLURAL
                                                               else values[second]))
        n = spin(0, 99, values[third] if third else 0)
        for column, widget in enumerate([kinds, cycles, other, n]):
            self.rules.setCellWidget(row, column, widget)
        kinds.currentIndexChanged.connect(lambda *_, r=row: self._rule_changed(r))
        cycles.editingFinished.connect(lambda r=row: self._rule_changed(r))
        other.editingFinished.connect(lambda r=row: self._rule_changed(r))
        n.valueChanged.connect(lambda *_, r=row: self._rule_changed(r))
        self._describe_rule(row, rule)

    def _describe_rule(self, row: int, rule) -> None:
        _, _, (_, second, third) = RULES[rule_kind(rule)]
        self.rules.cellWidget(row, 2).setEnabled(second is not None)
        self.rules.cellWidget(row, 3).setEnabled(third is not None)
        item = QtWidgets.QTableWidgetItem(str(rule))
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setToolTip(str(rule))
        self.rules.setItem(row, 4, item)
        self.rules.cellWidget(row, 1).setToolTip(self.rules.cellWidget(row, 1).text())

    def _row_rule(self, row: int):
        """The rule of a table row; raises ValueError with a readable message."""
        widget = self.rules.cellWidget
        kind = widget(row, 0).currentData()
        _, cls, (first, second, third) = RULES[kind]
        cycles, others = _keys(widget(row, 1).text()), _keys(widget(row, 2).text())
        catalogue = self.window.catalogue
        unknown = [k for k in cycles + (others if second else []) if k not in catalogue.cycles]
        if unknown:
            raise ValueError(f'unknown cycle(s) {unknown}: write them as MACHINE.id, e.g. PS.TOF')
        if not cycles or (second and not others):
            raise ValueError('a rule needs its cycles (and the other cycles)')
        values = {first: tuple(cycles) if first in _PLURAL else cycles[0]}
        if second:
            values[second] = tuple(others) if second in _PLURAL else others[0]
        if third:
            values[third] = widget(row, 3).value()
        return cls(**values)

    def _rule_changed(self, row: int) -> None:
        if self._filling:
            return
        try:
            rule = self._row_rule(row)
        except ValueError as error:
            self.window.notify(str(error), 'warning')
            return
        self.window.spec.rules[row] = rule
        self._filling = True
        self._describe_rule(row, rule)
        self._filling = False
        self.window.changed()

    def _add_rule(self) -> None:
        self.window.spec.rules.append(rule_types.MaxInARow('PS.TOF', 2))
        self.show_spec()
        self.window.changed()

    def _add_rule_set(self, name: str) -> None:
        """Add the rules of a ready-made set that the problem does not have yet."""
        new = [rule for rule in RULE_SETS[name] if rule not in self.window.spec.rules]
        self.window.spec.rules.extend(new)
        self.show_spec()
        self.window.changed()

    def _remove_rule(self) -> None:
        row = self.rules.currentRow()
        if 0 <= row < len(self.window.spec.rules):
            del self.window.spec.rules[row]
            self.show_spec()
            self.window.changed()

    # ------------------------------------------------------------------ fairness bands
    def _append_band(self, facility: str, band) -> None:
        catalogue = self.window.catalogue
        row = self.bands.rowCount()
        self.bands.insertRow(row)
        facilities = list(catalogue.facilities)
        name = combo([catalogue.facilities[f].name for f in facilities], facility, data=facilities)
        low = spin(0, 1, band[0], decimals=2, step=0.05)
        high = spin(1, 10, band[1], decimals=2, step=0.05)
        for column, widget in enumerate([name, low, high]):
            self.bands.setCellWidget(row, column, widget)
        name.currentIndexChanged.connect(self._bands_changed)
        low.valueChanged.connect(self._bands_changed)
        high.valueChanged.connect(self._bands_changed)

    def _bands_changed(self, *_) -> None:
        if self._filling:
            return
        bands = {}
        for row in range(self.bands.rowCount()):
            widget = self.bands.cellWidget
            bands[widget(row, 0).currentData()] = (widget(row, 1).value(), widget(row, 2).value())
        self.window.spec.regularity = bands
        self.window.changed()

    def _add_band(self) -> None:
        used = set(self.window.spec.regularity)
        facility = next((f for f in ['nTOF', 'EAST_T8', 'EAST_T9', 'EAST_TN', 'ISOLDE'] if f not in used), 'ISOLDE')
        self.window.spec.regularity[facility] = (0.8, 1.2)
        self.show_spec()
        self.window.changed()

    def _remove_band(self) -> None:
        row = self.bands.currentRow()
        if row >= 0:
            facility = self.bands.cellWidget(row, 0).currentData()
            self.window.spec.regularity.pop(facility, None)
            self.show_spec()
            self.window.changed()

    def _min_fill_changed(self) -> None:
        if not self._filling:
            self.window.spec.min_fill = self.min_fill.values()
            self.window.changed()


# =============================================================================== freedom
class FreedomPage(QtWidgets.QWidget):

    def __init__(self, window):
        super().__init__()
        self.window = window
        self._filling = False
        catalogue = load_catalogue()
        keys = list(catalogue.cycles)

        self.choices = CountsEditor(keys, self._changed, ranges=True)
        self.fill = QtWidgets.QListWidget()
        options = [c.key for c in catalogue.cycles_of('PS') if c.beams and not c.downtime]
        options += [key for key in ('PSB.ZERO',) if key in catalogue.cycles]      # an empty PSB BP
        for key in options:
            item = QtWidgets.QListWidgetItem(key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.fill.addItem(item)
        self.fill.itemChanged.connect(self._changed)
        self.fillers = {}
        fillers = QtWidgets.QFormLayout()
        for machine in reversed(list(catalogue.machines)):
            one_bp = [c.key for c in catalogue.cycles_of(machine) if c.length_bp == 1 and not c.downtime
                      and not c.injections]
            box = combo(one_bp)
            box.currentIndexChanged.connect(self._changed)
            self.fillers[machine] = box
            fillers.addRow(f'{machine}: what is left goes to', box)
        self.extra = spin(0, 30, 6, suffix=' BP')
        self.extra.valueChanged.connect(self._changed)
        fillers.addRow('Longer than the shortest possible by at most', self.extra)
        lower = QtWidgets.QWidget()
        lower.setLayout(fillers)

        self.milp_time = spin(5, 3600, 60, suffix=' s', step=10)
        self.place_time = spin(1, 600, 10, suffix=' s')
        self.extra.setMaximumWidth(120)
        for box in (self.milp_time, self.place_time):
            box.setMaximumWidth(120)
        solver = QtWidgets.QFormLayout()
        solver.addRow('Time limit of each run-level solve', self.milp_time)
        solver.addRow('Time limit of each supercycle placement', self.place_time)
        solver_box = QtWidgets.QWidget()
        solver_box.setLayout(solver)

        page = QtWidgets.QGridLayout(self)
        page.addWidget(section('Cycles the generator may add', 'To every generated supercycle, between min and '
                               'max of each per supercycle (Max = at most N in a supercycle; a supercycle can '
                               'have its own list, Supercycles page). The SPS free BPs are filled with the SPS '
                               'filler.', self.choices), 0, 0, 2, 1)
        page.addWidget(section('PS users', 'They share the PS BPs left by the SPS injections; each takes a PSB BP '
                               'from ISOLDE. PSB.ZERO lets a PSB BP stay empty (e.g. with the ISOLDE current '
                               'capped).', self.fill), 0, 1)
        page.addWidget(section('Fillers and lengths', '', lower), 1, 1)
        page.addWidget(section('Solver', 'Not saved in the problem file.', solver_box), 2, 0, 1, 2)
        page.setColumnStretch(0, 1)
        page.setColumnStretch(1, 1)

    def show_spec(self) -> None:
        spec = self.window.spec
        self._filling = True
        self.choices.set_values(spec.choices)
        for row in range(self.fill.count()):
            item = self.fill.item(row)
            item.setCheckState(Qt.CheckState.Checked if item.text() in spec.fill else Qt.CheckState.Unchecked)
        for machine, box in self.fillers.items():
            box.setCurrentIndex(max(box.findData(spec.fillers.get(machine, '')), 0))
        self.extra.setValue(spec.max_extra_bps)
        self._filling = False

    def _changed(self, *_) -> None:
        if self._filling:
            return
        spec = self.window.spec
        spec.choices = self.choices.values()
        spec.fill = tuple(self.fill.item(r).text() for r in range(self.fill.count())
                          if self.fill.item(r).checkState() == Qt.CheckState.Checked)
        spec.fillers = {machine: box.currentData() for machine, box in self.fillers.items()}
        spec.max_extra_bps = self.extra.value()
        self.window.changed()
