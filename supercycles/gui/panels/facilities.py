"""Facilities: cycles per repetition of each supercycle, and the totals and averages over the run."""
from matplotlib.backends.qt_compat import QtWidgets

from supercycles.gui.common import FACILITY_ORDER, Qt, titled
from supercycles.gui.panels import Panel
from supercycles.gui.tables import DataTable


def facility_sort_key(facility: str) -> int:
    return FACILITY_ORDER.index(facility) if facility in FACILITY_ORDER else len(FACILITY_ORDER)


class FacilitiesPanel(Panel):

    def __init__(self, controller):
        super().__init__(controller)
        self.per_supercycle = DataTable()
        self.per_run = DataTable()
        self.per_run_box = titled('Over the run', self.per_run)
        splitter = QtWidgets.QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(titled('Cycles per repetition of each supercycle, and ISOLDE current while the PSB has beam',
                                  self.per_supercycle))
        splitter.addWidget(self.per_run_box)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(splitter)
        for signal in (controller.scenario_changed, controller.current_changed):
            signal.connect(self.update_view)

    def refresh(self) -> None:
        s = self.controller.schedule
        cycles = s.per_supercycle_table('cycles_per_supercycle')
        if not cycles.empty:
            cycles = cycles[sorted(cycles.columns, key=facility_sort_key)]
            currents = s.per_supercycle_table('current_uA')
            if 'ISOLDE' in currents.columns:
                cycles['ISOLDE [µA]'] = currents['ISOLDE']
            cycles.insert(0, 'share_%', [s.time_shares[name] for name in cycles.index])
            cycles = cycles.reset_index()
        self.per_supercycle.set_frame(cycles)

        excluded = ', '.join(s.not_in_averages) or 'nothing'
        self.per_run_box.setTitle(f'Over the run: cycles and protons from all supercycles; '
                                  f'flux and current averaged without {excluded}')
        per_run = s.facility_table()
        per_run = per_run.iloc[sorted(range(len(per_run)), key=lambda i: facility_sort_key(per_run['facility'].iloc[i]))]
        self.per_run.set_frame(per_run)
