"""Time sharing: share of the run of each supercycle (grey: not in the averages)."""
import matplotlib
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.backends.qt_compat import QtWidgets
from matplotlib.figure import Figure

from supercycles.gui.common import FIGURE_STYLE
from supercycles.gui.panels import Panel
from supercycles.gui.panels.supercycle_view import compact_toolbar


class TimeSharingPanel(Panel):

    def __init__(self, controller):
        super().__init__(controller)
        self.figure = Figure(figsize=(10, 6), dpi=100, layout='constrained')
        self.canvas = FigureCanvasQTAgg(self.figure)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.canvas, stretch=1)
        layout.addWidget(compact_toolbar(self.canvas, self))
        for signal in (controller.scenario_changed, controller.current_changed):
            signal.connect(self.update_view)

    def refresh(self) -> None:
        s = self.controller.schedule
        table = s.supercycle_table()[::-1]                     # first supercycle on top
        self.figure.clear()
        if not table.empty:
            colours = ['tab:blue' if averaged else 'lightgrey' for averaged in table['in_averages']]
            availability = '  '.join(f'{m} {100 * s.availability(m):.0f} %' for m in reversed(list(s.catalogue.machines)))
            with matplotlib.rc_context(FIGURE_STYLE):
                ax = self.figure.add_subplot()
                bars = ax.barh(table['supercycle'], table['share_%'], color=colours)
                ax.bar_label(bars, [f'{p:.1f} %  ({h:.0f} h)' for p, h in zip(table['share_%'], table['hours'])], padding=3)
                ax.set(xlabel='share of the run [%]  (grey: not in the averages)',
                       xlim=(0, max(table['share_%'].max(), 1) * 1.35),
                       title=f'{s.name}: {s.run_length_hours:.0f} h run;  availability {availability};  '
                             f'shares sum to {s.total_share:.4g} %')
                for side in ['top', 'right']:
                    ax.spines[side].set_visible(False)
        self.canvas.draw()
