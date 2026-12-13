"""
Compare tab: scenario B against scenario A (change = B − A, change % relative to A).

    Key numbers     the numbers of the strip (kpi.py) for A and B
    Facilities      one quantity per facility (rows empty in both scenarios are hidden) + bar chart
    Supercycles / Cycles / Run   the tables of supercycles.schedule.compare_schedules
    Beams           the intensity assumptions that differ between A and B
    Supercycle diff two supercycles one above the other; BPs where they differ are marked in red

All numbers come from compare_schedules and kpi.py; this file only shows them.
"""
import math

import matplotlib
import numpy as np
import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.backends.qt_compat import QtWidgets
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle

from supercycles.gui.common import DECREASE_COLOUR, FIGURE_STYLE, INCREASE_COLOUR, PREVIEW_BLOCKED_COLOUR, Qt
from supercycles.gui.kpi import kpi_values
from supercycles.gui.panels import Panel
from supercycles.gui.panels.beams import beam_table
from supercycles.gui.panels.supercycle_view import compact_toolbar
from supercycles.gui.tables import DataTable
from supercycles.plotting import plot_supercycle
from supercycles.schedule import compare_schedules

QUANTITIES = {'Protons per run': 'protons_per_run', 'Cycles per run': 'cycles_per_run',
              'Average flux [p/s]': 'average_flux_p_per_s', 'Average current [µA]': 'average_current_uA'}


class ComparePanel(Panel):

    def __init__(self, controller):
        super().__init__(controller)
        self.choices = {}                                   # label -> Schedule
        self.combo_a, self.combo_b = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        for combo in (self.combo_a, self.combo_b):
            combo.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        swap = QtWidgets.QToolButton()
        swap.setText('⇄ Swap')
        swap.setToolTip('Swap A and B')
        swap.clicked.connect(self.swap)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(QtWidgets.QLabel('A:'))
        top.addWidget(self.combo_a)
        top.addWidget(swap)
        top.addWidget(QtWidgets.QLabel('B:'))
        top.addWidget(self.combo_b)
        top.addWidget(QtWidgets.QLabel('   change = B − A,  change % relative to A'), stretch=1)

        # key numbers
        self.kpi_table = DataTable(sortable=False)
        # facilities: quantity, table, bar chart
        self.quantity = QtWidgets.QComboBox()
        self.quantity.addItems(list(QUANTITIES))
        self.facility_table = DataTable()
        self.bar_figure = Figure(figsize=(5, 4), dpi=100, layout='constrained')
        self.bar_canvas = FigureCanvasQTAgg(self.bar_figure)
        facilities = QtWidgets.QWidget()
        facility_layout = QtWidgets.QGridLayout(facilities)
        facility_layout.setContentsMargins(0, 0, 0, 0)
        quantity_row = QtWidgets.QHBoxLayout()
        quantity_row.addWidget(QtWidgets.QLabel('Quantity:'))
        quantity_row.addWidget(self.quantity)
        quantity_row.addStretch()
        split = QtWidgets.QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.facility_table)
        split.addWidget(self.bar_canvas)
        split.setSizes([520, 440])
        facility_layout.addLayout(quantity_row, 0, 0)
        facility_layout.addWidget(split, 1, 0)
        # other tables
        self.supercycle_table, self.cycle_table, self.run_table = DataTable(), DataTable(), DataTable()
        self.beam_table = DataTable()
        # supercycle diff
        self.sc_a, self.sc_b = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        self.diff_figure = Figure(figsize=(10, 4), dpi=100, layout='constrained')
        self.diff_canvas = FigureCanvasQTAgg(self.diff_figure)
        diff = QtWidgets.QWidget()
        diff_layout = QtWidgets.QVBoxLayout(diff)
        diff_layout.setContentsMargins(0, 0, 0, 0)
        diff_row = QtWidgets.QHBoxLayout()
        for label, combo in [('Supercycle of A:', self.sc_a), ('of B:', self.sc_b)]:
            diff_row.addWidget(QtWidgets.QLabel(label))
            diff_row.addWidget(combo)
        diff_row.addWidget(QtWidgets.QLabel('   red: BPs where the cycles differ'), stretch=1)
        diff_layout.addLayout(diff_row)
        diff_layout.addWidget(self.diff_canvas, stretch=1)
        diff_layout.addWidget(compact_toolbar(self.diff_canvas, self))

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self.kpi_table, 'Key numbers')
        self.tabs.addTab(facilities, 'Facilities')
        self.tabs.addTab(self.supercycle_table, 'Supercycles')
        self.tabs.addTab(self.cycle_table, 'Cycles')
        self.tabs.addTab(self.run_table, 'Run')
        self.tabs.addTab(self.beam_table, 'Beams')
        self.tabs.addTab(diff, 'Supercycle diff')

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        layout.addWidget(self.tabs, stretch=1)

        self._filling = False
        for combo in (self.combo_a, self.combo_b):
            combo.currentIndexChanged.connect(self._scenarios_chosen)
        self.quantity.currentIndexChanged.connect(self._show_facilities)
        self.sc_a.currentIndexChanged.connect(self._sc_a_chosen)
        self.sc_b.currentIndexChanged.connect(self._draw_diff)
        for signal in (controller.scenario_changed, controller.current_changed, controller.state_changed):
            signal.connect(self.update_view)

    # ------------------------------------------------------------------ choosing A and B
    def select(self, name_a: str, name_b: str) -> None:
        """Choose the scenarios by name (their label may carry ' *')."""
        self.refresh()
        for combo, name in [(self.combo_a, name_a), (self.combo_b, name_b)]:
            for label in [name, name + ' *']:
                if label in self.choices:
                    combo.setCurrentText(label)

    def swap(self) -> None:
        a, b = self.combo_a.currentText(), self.combo_b.currentText()
        self._filling = True
        self.combo_a.setCurrentText(b)
        self.combo_b.setCurrentText(a)
        self._filling = False
        self._scenarios_chosen()

    def refresh(self) -> None:
        """Re-read the open scenarios (they may have changed), keep A and B, redraw."""
        self.choices = self.controller.comparison_choices()
        labels = list(self.choices)
        current = self.controller.current_name
        default_a = current + (' *' if self.controller.is_dirty(current) else '')
        self._filling = True
        for combo, default in [(self.combo_a, default_a), (self.combo_b, None)]:
            previous = combo.currentText()
            combo.clear()
            combo.addItems(labels)
            if previous in labels:
                combo.setCurrentText(previous)
            elif default in labels:
                combo.setCurrentText(default)
            else:   # B: the first scenario that is not A
                others = [label for label in labels if label != self.combo_a.currentText()]
                combo.setCurrentText(others[0] if others else labels[0])
        self._filling = False
        self._scenarios_chosen()

    def _scenarios(self):
        return self.choices.get(self.combo_a.currentText()), self.choices.get(self.combo_b.currentText())

    def _scenarios_chosen(self, *_) -> None:
        if self._filling:
            return
        a, b = self._scenarios()
        if a is None or b is None:
            return
        self.tables = compare_schedules(a, b)
        self._show_kpis(a, b)
        self._show_facilities()
        self.supercycle_table.set_frame(self.tables['supercycles'])
        self.cycle_table.set_frame(self.tables['cycles'])
        self.run_table.set_frame(self.tables['run'], ['Quantity', 'A', 'B', 'Change', 'Change [%]'])
        self._show_beams(a, b)
        self._fill_supercycle_choices(a, b)

    # ------------------------------------------------------------------ key numbers
    def _show_kpis(self, a, b) -> None:
        rows = []
        for (kpi, value_a), (_, value_b) in zip(kpi_values(a), kpi_values(b)):
            change = value_b.value - value_a.value
            percent = 100 * change / value_a.value if value_a.value not in (0,) and not math.isnan(value_a.value) else math.nan
            rows.append({'Key number': kpi.label, 'A': value_a.text, 'B': value_b.text,
                         'Change': change, 'Change [%]': percent})
        self.kpi_table.set_frame(pd.DataFrame(rows))
        for row, record in enumerate(rows):
            if not math.isnan(record['Change [%]']) and abs(record['Change [%]']) > 1e-9:
                colour = INCREASE_COLOUR if record['Change [%]'] > 0 else DECREASE_COLOUR
                self.kpi_table.colour_cell(row, 4, colour)

    # ------------------------------------------------------------------ beams
    def _show_beams(self, a, b) -> None:
        """Beams whose intensity or transmission differ between A and B."""
        keys = ['cycle', 'destination']
        fields = ['intensity', 'transmission']
        merged = beam_table(a)[keys + fields].merge(beam_table(b)[keys + fields], on=keys, suffixes=(' A', ' B'))
        differ = pd.Series(False, index=merged.index)
        for field in fields:
            differ |= ~(merged[f'{field} A'].fillna(-1) == merged[f'{field} B'].fillna(-1))
        table = merged[differ].reset_index(drop=True)
        self.beam_table.set_frame(table, ['Cycle', 'Destination', 'Intensity A', 'Transmission A',
                                          'Intensity B', 'Transmission B'])
        self.tabs.setTabText(self.tabs.indexOf(self.beam_table), f'Beams ({len(table)} differ)')

    # ------------------------------------------------------------------ facilities
    def _show_facilities(self, *_) -> None:
        if not hasattr(self, 'tables'):
            return
        quantity_label = self.quantity.currentText()
        quantity = QUANTITIES[quantity_label]
        facilities = self.tables['facilities']
        columns = ['facility', 'machine'] + [f'{quantity} {s}' for s in ['A', 'B', 'change', 'change %']]
        table = facilities[columns]
        a, b = table[f'{quantity} A'].astype(float), table[f'{quantity} B'].astype(float)
        empty = (a.isna() | (a == 0)) & (b.isna() | (b == 0))        # nothing in either scenario
        table = table[~empty].reset_index(drop=True)
        self.facility_table.set_frame(table, ['Facility', 'Machine', 'A', 'B', 'Change', 'Change [%]'])
        self._plot_changes(table['facility'], table[f'{quantity} change %'], quantity_label)

    def _plot_changes(self, facilities, changes, quantity_label) -> None:
        """Horizontal bars of the relative change per facility (blue: more in B, red: less)."""
        keep = ~np.isnan(changes.to_numpy(float))
        names, values = list(facilities[keep])[::-1], changes[keep].to_numpy(float)[::-1]
        self.bar_figure.clear()
        with matplotlib.rc_context(FIGURE_STYLE):
            ax = self.bar_figure.add_subplot()
            if len(values):
                colours = [INCREASE_COLOUR if v >= 0 else DECREASE_COLOUR for v in values]
                bars = ax.barh(names, values, color=colours, height=0.6)
                ax.bar_label(bars, [f'{v:+.1f} %' for v in values], padding=3, fontsize=7)
                span = max(abs(values).max(), 1) * 1.3
                ax.set_xlim(-span, span)
            ax.axvline(0, color='#888888', lw=0.8)
            ax.set(xlabel='change of B relative to A [%]', title=f'{quantity_label}: B vs A')
            ax.grid(axis='x', color='#e5e5e5', lw=0.6)
            ax.set_axisbelow(True)
            for side in ['top', 'right']:
                ax.spines[side].set_visible(False)
        self.bar_canvas.draw()

    # ------------------------------------------------------------------ supercycle diff
    def _fill_supercycle_choices(self, a, b) -> None:
        self._filling = True
        for combo, schedule in [(self.sc_a, a), (self.sc_b, b)]:
            previous = combo.currentText()
            combo.clear()
            combo.addItems(list(schedule.supercycles))
            if previous in schedule.supercycles:
                combo.setCurrentText(previous)
        self._filling = False
        self._sc_a_chosen()

    def _sc_a_chosen(self, *_) -> None:
        """Same name in B by default."""
        if self._filling:
            return
        name = self.sc_a.currentText()
        if self.sc_b.findText(name) >= 0:
            self.sc_b.blockSignals(True)
            self.sc_b.setCurrentText(name)
            self.sc_b.blockSignals(False)
        self._draw_diff()

    def _draw_diff(self, *_) -> None:
        if self._filling:
            return
        a, b = self._scenarios()
        sc_a = a.supercycles.get(self.sc_a.currentText()) if a else None
        sc_b = b.supercycles.get(self.sc_b.currentText()) if b else None
        self.diff_figure.clear()
        if sc_a is None or sc_b is None:
            self.diff_canvas.draw()
            return
        with matplotlib.rc_context(FIGURE_STYLE):
            ax_a, ax_b = self.diff_figure.subplots(2, 1, sharex=False)
            for ax, sc, label in [(ax_a, sc_a, 'A'), (ax_b, sc_b, 'B')]:
                plot_supercycle(sc, ax=ax, fontsize=6)
                ax.set_title(f'{label}: {sc.name}  ({sc.period_bp} BP = {sc.length_s:.1f} s)', fontsize=9)
            width = max(sc_a.period_bp, sc_b.period_bp)
            for ax in (ax_a, ax_b):
                ax.set_xlim(0, width)
            for row, machine in enumerate(sc_b.machines):     # BPs where the two differ (or exist only in one)
                timeline_a, timeline_b = sc_a.timeline(machine), sc_b.timeline(machine)
                for bp in range(1, width + 1):
                    key_a = timeline_a[bp - 1].cycle.key if bp <= len(timeline_a) and timeline_a[bp - 1] else None
                    key_b = timeline_b[bp - 1].cycle.key if bp <= len(timeline_b) and timeline_b[bp - 1] else None
                    if key_a != key_b or bp > min(sc_a.period_bp, sc_b.period_bp):
                        ax_b.add_patch(Rectangle((bp - 1, row), 1, 1, facecolor=PREVIEW_BLOCKED_COLOUR, alpha=0.35,
                                                 edgecolor='none'))
        self.diff_canvas.draw()
