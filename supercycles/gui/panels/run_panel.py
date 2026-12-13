"""Run summary: run length (editable when unlocked), availability and downtime per machine."""
from matplotlib.backends.qt_compat import QtWidgets

from supercycles.gui.panels import Panel


class RunPanel(Panel):

    def __init__(self, controller, editor):
        super().__init__(controller)
        self.editor = editor
        self.hours = QtWidgets.QDoubleSpinBox()
        self.hours.setRange(1, 20000)
        self.hours.setDecimals(1)
        self.hours.setSuffix(' h')
        self.hours.setKeyboardTracking(False)
        self.hours.setToolTip('Run length: applied on Enter or when leaving the box (unlocked scenarios)')
        self.hours.editingFinished.connect(lambda: self.editor.set_run_length(self.hours.value()))
        self.run_length = QtWidgets.QLabel()
        self.availability = QtWidgets.QLabel()
        self.downtime = QtWidgets.QLabel()
        self.not_averaged = QtWidgets.QLabel()
        self.not_averaged.setWordWrap(True)
        self.reference = QtWidgets.QLabel()
        self.reference.setWordWrap(True)

        length_row = QtWidgets.QHBoxLayout()
        length_row.addWidget(self.hours)
        length_row.addWidget(self.run_length, stretch=1)
        form = QtWidgets.QFormLayout(self)
        form.setContentsMargins(4, 4, 4, 4)
        form.setVerticalSpacing(3)
        form.addRow('Run length:', length_row)
        form.addRow('Availability:', self.availability)
        form.addRow('Downtime:', self.downtime)
        form.addRow('Not in averages:', self.not_averaged)
        form.addRow('Reference:', self.reference)

        for signal in (controller.scenario_changed, controller.current_changed, controller.state_changed):
            signal.connect(self.update_view)

    def refresh(self) -> None:
        s = self.controller.schedule
        machines = s.availability_table().to_dict('records')
        self.hours.blockSignals(True)
        self.hours.setValue(s.run_length_hours)
        self.hours.blockSignals(False)
        self.hours.setReadOnly(self.controller.entry.locked)
        self.hours.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons if self.controller.entry.locked
                                    else QtWidgets.QAbstractSpinBox.ButtonSymbols.UpDownArrows)
        self.run_length.setText(f'= {s.run_length_days:.1f} days = {s.run_length_days / 7:.1f} weeks')
        self.availability.setText('    '.join(f"{m['machine']} {m['availability_%']:.0f} %" for m in machines))
        self.downtime.setText('    '.join(f"{m['machine']} {m['downtime_hours']:.0f} h" for m in machines))
        self.not_averaged.setText(', '.join(s.not_in_averages) or '–')
        self.reference.setText(s.reference or '–')
