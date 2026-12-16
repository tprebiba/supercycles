"""
The Result page of the scenario generator: what the generated scenario delivers against the
scenario it is compared with (Specification.compared_name), its supercycles, and one supercycle drawn
(with the compared one of the same name).
"""
import math

import matplotlib
import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.backends.qt_compat import QtCore, QtWidgets
from matplotlib.figure import Figure

from supercycles.gui.widgets import KPIS, DataTable, set_level
from supercycles.optimizer.gui.editors import note
from supercycles.optimizer.gui.summary import number
from supercycles.optimizer.optimize import counts_text, sequence
from supercycles.plotting import plot_supercycle

Qt = QtCore.Qt

# key numbers of the comparison: those of the scenario viewer, plus the cycles of the requested users
EXTRA_NUMBERS = [('LHC cycles / run', 'LHC'), ('AWAKE cycles / run', 'AWAKE'), ('HiRadMat cycles / run', 'HiRadMat'),
                 ('MD cycles / run', 'MD')]


def comparison_table(reference, generated) -> pd.DataFrame:
    """Key numbers of the reference and the generated scenario (as text), with the change in %."""
    rows = []

    def add(label, before, after):
        change = 100 * (after - before) / before if before and not math.isnan(before) else math.nan
        rows.append({'quantity': label, 'reference': number(before), 'generated': number(after),
                     'change_%': '' if math.isnan(change) else f'{change:+.1f}'})

    for label, compute, _ in KPIS:
        add(label, compute(reference).value if reference is not None else math.nan, compute(generated).value)
    tables = [s.facility_table().set_index('facility') if s is not None else None for s in (reference, generated)]
    for label, facility in EXTRA_NUMBERS:
        before, after = [float(t.loc[facility, 'cycles_per_run']) if t is not None and facility in t.index else
                         (math.nan if t is None else 0.0) for t in tables]
        add(label, before, after)
    return pd.DataFrame(rows)


class ResultsPage(QtWidgets.QWidget):

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.result = None
        self.reference = None

        self.status = QtWidgets.QLabel('Nothing generated yet: press Generate (F5).')
        self.status.setWordWrap(True)
        set_level(self.status, 'info')

        self.numbers = DataTable(sortable=False)
        self.supercycles = DataTable(sortable=False)
        self.supercycles.currentCellChanged.connect(lambda row, *_: self.draw(row))
        self.with_reference = QtWidgets.QCheckBox('Draw the supercycle of the same name of the compared scenario below')
        self.with_reference.setChecked(True)
        self.with_reference.toggled.connect(lambda *_: self.draw(self.supercycles.currentRow()))
        self.figure = Figure(figsize=(10, 4), dpi=100, layout='constrained')      # as the scenario viewer
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumHeight(240)
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(54)

        save = QtWidgets.QPushButton('Save scenario…')
        save.clicked.connect(self.window.save_scenario)
        viewer = QtWidgets.QPushButton('Open in the scenario viewer')
        viewer.setToolTip('Opens the generated scenario (locked) in the scenario viewer: look at it, '
                          'duplicate it (Ctrl+D) to edit it, compare it with any other scenario.')
        viewer.clicked.connect(self.window.open_in_viewer)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addWidget(save)
        buttons.addWidget(viewer)
        buttons.addStretch()

        top = QtWidgets.QHBoxLayout()
        numbers = QtWidgets.QVBoxLayout()
        numbers.addWidget(QtWidgets.QLabel('<b>Key numbers</b>'))
        numbers.addWidget(self.numbers)
        top.addLayout(numbers, stretch=0)
        self.numbers.setMinimumWidth(330)
        supercycles = QtWidgets.QVBoxLayout()
        supercycles.addWidget(QtWidgets.QLabel('<b>Supercycles</b> (click one to draw it)'))
        supercycles.addWidget(self.supercycles)
        top.addLayout(supercycles, stretch=5)

        tables = QtWidgets.QWidget()
        tables.setLayout(top)
        drawing = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(drawing)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.with_reference)
        layout.addWidget(self.canvas, stretch=1)
        layout.addWidget(note('Notes of the run'))
        layout.addWidget(self.log)
        split = QtWidgets.QSplitter(Qt.Orientation.Vertical)         # drag to give more room to the plot
        split.addWidget(tables)
        split.addWidget(drawing)
        split.setSizes([290, 480])

        page = QtWidgets.QVBoxLayout(self)
        page.addWidget(self.status)
        page.addLayout(buttons)
        page.addWidget(split, stretch=1)
        self.setEnabled(False)

    # ------------------------------------------------------------------ show
    def show_result(self, result, reference) -> None:
        self.result, self.reference = result, reference
        self.setEnabled(True)
        table = result.targets_table()
        hard = [str(t) for t in result.problem.targets if getattr(t, 'hard', False)]
        missed = table[table['target'].isin(hard) & (table['met'] == False)]          # noqa: E712
        wishes = table[~table['target'].isin(hard) & (table['met'] == False)]        # noqa: E712
        text = (f'<b>{result.schedule.name}</b> generated in {result.seconds:.0f} s from '
                f'{sum(result.plan.n_candidates.values())} possible compositions; at most {100 * result.gap:.2g} % '
                f'from the best possible plan. ')
        if len(missed):
            text += f'{len(missed)} hard target(s) missed after the placement (see the checklist).'
            set_level(self.status, 'error')
        elif len(wishes):
            text += f'Every hard target met; {len(wishes)} wish(es) not fully met.'
            set_level(self.status, 'warning')
        else:
            text += 'Every target met.'
            set_level(self.status, 'ok')
        self.status.setText(text)

        numbers = comparison_table(reference, result.schedule)
        compared = reference.name if reference is not None else 'Compared'
        self.numbers.set_frame(numbers, headers=['', compared, 'Generated', 'Change [%]'], bold=lambda r, c: False)
        rows = []
        for name, sc in result.schedule.supercycles.items():
            rows.append({'supercycle': name, 'share_%': result.schedule.time_shares[name], 'period_bp': sc.period_bp,
                         'length_s': sc.length_s, 'SPS': sequence(sc, 'SPS'), 'SPS_MW': sc.average_power_MW('SPS'),
                         'PS': counts_text(sc, 'PS'), 'PSB': counts_text(sc, 'PSB')})
        self.supercycles.set_frame(pd.DataFrame(rows), headers=['Supercycle', 'Share [%]', 'BP', 'Length [s]', 'SPS',
                                                                'SPS [MW]', 'PS', 'PSB'], bold=lambda r, c: False)
        self.log.setPlainText('\n'.join(result.log) or 'Nothing to report.')
        self.supercycles.setCurrentCell(0, 0)
        self.draw(0)

    def clear(self, text: str, level: str = 'info') -> None:
        """No result (or an outdated one): say why."""
        self.status.setText(text)
        set_level(self.status, level)

    def draw(self, row: int) -> None:
        self.figure.clear()
        if self.result is None or row < 0 or row >= len(self.result.schedule.supercycles):
            self.canvas.draw_idle()
            return
        name = list(self.result.schedule.supercycles)[row]
        generated = self.result.schedule.supercycles[name]
        reference = None
        if self.with_reference.isChecked() and self.reference is not None:
            reference = self.reference.supercycles.get(name)
        with matplotlib.rc_context({'font.size': 8}):
            self._draw(name, generated, reference)
        self.canvas.draw_idle()

    def _draw(self, name, generated, reference) -> None:
        """The generated supercycle, and the reference one of the same name below it."""
        axes = self.figure.subplots(2 if reference is not None else 1, 1, squeeze=False, sharex=True)[:, 0]
        plot_supercycle(generated, ax=axes[0], fontsize=6)
        axes[0].set_title(f'Generated: {name} ({generated.period_bp} BP = {generated.length_s:.1f} s, '
                          f'SPS {generated.average_power_MW("SPS"):.1f} MW)', fontsize=9)
        if reference is not None:
            axes[0].set_xlabel('')
            plot_supercycle(reference, ax=axes[1], fontsize=6)
            axes[1].set_title(f'{self.reference.name}: {name} ({reference.period_bp} BP = '
                              f'{reference.length_s:.1f} s, SPS {reference.average_power_MW("SPS"):.1f} MW)', fontsize=9)
            axes[1].set_xlim(0, max(generated.period_bp, reference.period_bp))
        for ax in axes:
            ax.tick_params(labelsize=7)
