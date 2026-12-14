"""
Compare tab: scenario B against scenario A (change = B − A, change % relative to A).

    Key numbers      the numbers of the strip (widgets.KPIS)
    Facilities       one quantity per facility (rows empty in both scenarios hidden) + bar chart
    Supercycles      shares, lengths, repetitions (from compare_schedules)
    Beams            intensity assumptions that differ
    Supercycle diff  one supercycle of A above one of B; red: BPs whose cycle differs
"""
import math

import matplotlib
import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.backends.qt_compat import QtWidgets
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle

from supercycles.gui.widgets import KPIS, DataTable, beam_table, format_value, is_key_value
from supercycles.plotting import plot_supercycle
from supercycles.schedule import compare_schedules

QUANTITIES = {'Protons per run': 'protons_per_run', 'Cycles per run': 'cycles_per_run',
              'Average flux [p/s]': 'average_flux_p_per_s', 'Average current [µA]': 'average_current_uA'}
MORE, LESS = '#257de0', '#ec4647'          # bars: more / less in B


class ComparePanel(QtWidgets.QWidget):

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.choices = {}                                          # label -> Schedule
        self.combo_a, self.combo_b = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        swap = QtWidgets.QPushButton('⇄ Swap')
        swap.clicked.connect(self.swap)
        top = QtWidgets.QHBoxLayout()
        for widget in [QtWidgets.QLabel('A:'), self.combo_a, swap, QtWidgets.QLabel('B:'), self.combo_b]:
            top.addWidget(widget)
        top.addStretch()

        self.kpis = DataTable(sortable=False)
        self.quantity = QtWidgets.QComboBox()
        self.quantity.addItems(list(QUANTITIES))
        self.facilities = DataTable()
        self.bars = Figure(figsize=(5, 4), dpi=100, layout='constrained')
        self.supercycles = DataTable()
        self.beams = DataTable()
        self.sc_a, self.sc_b = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        self.diff = Figure(figsize=(10, 4), dpi=100, layout='constrained')

        facilities = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(facilities)
        layout.addWidget(self.quantity)
        split = QtWidgets.QSplitter()
        split.addWidget(self.facilities)
        split.addWidget(FigureCanvasQTAgg(self.bars))
        layout.addWidget(split)
        diff = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(diff)
        row = QtWidgets.QHBoxLayout()
        for widget in [QtWidgets.QLabel('Supercycle of A:'), self.sc_a, QtWidgets.QLabel('of B:'), self.sc_b]:
            row.addWidget(widget)
        row.addStretch()
        layout.addLayout(row)
        layout.addWidget(FigureCanvasQTAgg(self.diff))

        self.tabs = QtWidgets.QTabWidget()
        for widget, title in [(self.kpis, 'Key numbers'), (facilities, 'Facilities'), (self.supercycles, 'Supercycles'),
                              (self.beams, 'Beams'), (diff, 'Supercycle diff')]:
            self.tabs.addTab(widget, title)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        layout.addWidget(self.tabs)

        self.combo_a.activated.connect(self.show_comparison)
        self.combo_b.activated.connect(self.show_comparison)
        self.quantity.currentIndexChanged.connect(self._show_facilities)
        self.sc_a.activated.connect(self._same_name_in_b)
        self.sc_b.activated.connect(self._draw_diff)

    # ------------------------------------------------------------------ A and B
    def refresh(self, name_a: str = None, name_b: str = None) -> None:
        """Re-read the open scenarios (they may have changed); keep A and B unless names are given."""
        self.choices = self.editor.comparison_choices()
        labels = list(self.choices)
        a = self._label(name_a) or self.combo_a.currentText() or self._label(self.editor.current_name)
        b = self._label(name_b) or self.combo_b.currentText()
        if b not in labels or b == a:
            b = next((label for label in labels if label != a), labels[0])
        for combo, label in [(self.combo_a, a), (self.combo_b, b)]:
            combo.clear()
            combo.addItems(labels)
            combo.setCurrentText(label if label in labels else labels[0])
        self.show_comparison()

    def _label(self, name):
        """Label of a scenario in the choices ('name' or 'name *'), or None."""
        for label in [name, f'{name} *']:
            if name and label in self.choices:
                return label
        return None

    def swap(self) -> None:
        a, b = self.combo_a.currentText(), self.combo_b.currentText()
        self.combo_a.setCurrentText(b)
        self.combo_b.setCurrentText(a)
        self.show_comparison()

    def show_comparison(self, *_) -> None:
        a, b = self.choices[self.combo_a.currentText()], self.choices[self.combo_b.currentText()]
        self.tables = compare_schedules(a, b)
        self._show_kpis(a, b)
        self._show_facilities()
        self.supercycles.set_frame(self.tables['supercycles'])
        self._show_beams(a, b)
        for combo, schedule in [(self.sc_a, a), (self.sc_b, b)]:
            previous = combo.currentText()
            combo.clear()
            combo.addItems(list(schedule.supercycles))
            if previous in schedule.supercycles:
                combo.setCurrentText(previous)
        self._same_name_in_b()

    # ------------------------------------------------------------------ sub-tabs
    def _show_kpis(self, a, b) -> None:
        rows = []
        for label, compute, _ in KPIS:
            value_a, value_b = compute(a), compute(b)
            change = value_b.value - value_a.value
            percent = 100 * change / value_a.value if value_a.value else math.nan
            rows.append({'Key number': label, 'A': value_a.text, 'B': value_b.text,
                         'Change (B − A)': format_value(change), 'Change [%]': format_value(percent, 'fixed1')})
        self.kpis.set_frame(pd.DataFrame(rows), bold=lambda record, column: False)

    def _show_facilities(self, *_) -> None:
        quantity = QUANTITIES[self.quantity.currentText()]
        table = self.tables['facilities'][['facility'] + [f'{quantity} {s}' for s in ['A', 'B', 'change', 'change %']]]
        a, b = table[f'{quantity} A'].astype(float), table[f'{quantity} B'].astype(float)
        table = table[~((a.isna() | (a == 0)) & (b.isna() | (b == 0)))].reset_index(drop=True)   # nothing in A or B
        self.facilities.set_frame(table, ['Facility', 'A', 'B', 'Change', 'Change [%]'],
                                  bold=lambda record, column: column != 'facility' and is_key_value(record, quantity))
        changes = table[f'{quantity} change %'].astype(float)
        keep = ~changes.isna()
        names, values = list(table['facility'][keep])[::-1], list(changes[keep])[::-1]
        self.bars.clear()
        with matplotlib.rc_context({'font.size': 8}):
            ax = self.bars.add_subplot()
            bars = ax.barh(names, values, color=[MORE if v >= 0 else LESS for v in values])
            ax.bar_label(bars, [f'{v:+.1f} %' for v in values], padding=3)
            span = max([abs(v) for v in values] + [1]) * 1.3
            ax.set(xlim=(-span, span), xlabel='change of B relative to A [%]')
            ax.axvline(0, color='grey', lw=0.8)
        self.bars.canvas.draw()

    def _show_beams(self, a, b) -> None:
        keys, fields = ['cycle', 'destination'], ['intensity', 'transmission']
        merged = beam_table(a)[keys + fields].merge(beam_table(b)[keys + fields], on=keys, suffixes=(' A', ' B'))
        differ = (merged['intensity A'].fillna(-1) != merged['intensity B'].fillna(-1)) | \
                 (merged['transmission A'] != merged['transmission B'])
        self.beams.set_frame(merged[differ], ['Cycle', 'Destination', 'Intensity A', 'Transmission A',
                                              'Intensity B', 'Transmission B'])
        self.tabs.setTabText(self.tabs.indexOf(self.beams), f'Beams ({int(differ.sum())} differ)')

    def _same_name_in_b(self, *_) -> None:
        if self.sc_b.findText(self.sc_a.currentText()) >= 0:
            self.sc_b.setCurrentText(self.sc_a.currentText())
        self._draw_diff()

    def _draw_diff(self, *_) -> None:
        a, b = self.choices[self.combo_a.currentText()], self.choices[self.combo_b.currentText()]
        sc_a, sc_b = a.supercycles.get(self.sc_a.currentText()), b.supercycles.get(self.sc_b.currentText())
        self.diff.clear()
        if sc_a is not None and sc_b is not None:
            with matplotlib.rc_context({'font.size': 8}):
                axes = self.diff.subplots(2, 1)
                for ax, sc, label in [(axes[0], sc_a, 'A'), (axes[1], sc_b, 'B')]:
                    plot_supercycle(sc, ax=ax, fontsize=6)
                    ax.set_title(f'{label}: {sc.name}  ({sc.period_bp} BP)', fontsize=9)
                    ax.set_xlim(0, max(sc_a.period_bp, sc_b.period_bp))
                for row, machine in enumerate(sc_b.machines):            # BP by BP
                    keys_a = [p.cycle.key if p else None for p in sc_a.timeline(machine)]
                    keys_b = [p.cycle.key if p else None for p in sc_b.timeline(machine)]
                    for bp in range(max(len(keys_a), len(keys_b))):
                        if bp >= len(keys_a) or bp >= len(keys_b) or keys_a[bp] != keys_b[bp]:
                            axes[1].add_patch(Rectangle((bp, row), 1, 1, color=LESS, alpha=0.35, lw=0))
        self.diff.canvas.draw()

