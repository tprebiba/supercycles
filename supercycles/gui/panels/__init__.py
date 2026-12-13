"""
The views of the window. Each panel shows one aspect of the scenario held by the
ScenarioController and redraws itself when the controller signals a change.

Panel (base class): a panel that is hidden (e.g. in another tab) is only marked as out of date
and redraws when it is shown, so an edit only costs the drawing of what is on screen.

    run_panel.py         RunPanel            run length, availability, downtime
    supercycle_list.py   SupercycleListPanel the supercycles of the scenario, shares, averages
    supercycle_view.py   SupercycleView      palette + grid + magnet current + issues of the selected supercycle
    facilities.py        FacilitiesPanel     per supercycle and over the run
    beams.py             BeamsPanel          intensity assumptions (editable when unlocked)
    time_sharing.py      TimeSharingPanel    share of the run per supercycle
    compare.py           ComparePanel        two scenarios side by side
    scenario_list.py     ScenarioList        the open scenarios
"""
from matplotlib.backends.qt_compat import QtWidgets


class Panel(QtWidgets.QWidget):
    """Base of the panels: redraw now if visible, otherwise when shown (see the module docstring)."""

    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self._out_of_date = True

    def update_view(self) -> None:
        """Call when what the panel shows has changed."""
        if self.isVisible():
            self.refresh()
            self._out_of_date = False
        else:
            self._out_of_date = True

    def showEvent(self, event):
        super().showEvent(event)
        if self._out_of_date:
            self.refresh()
            self._out_of_date = False

    def refresh(self) -> None:
        """Redraw everything the panel shows from the controller."""
        raise NotImplementedError
