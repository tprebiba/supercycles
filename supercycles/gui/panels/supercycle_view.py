"""
The selected supercycle: cycle palette (unlocked only), grid, issues, SPS magnet current with the
power against its limit, and what one repetition delivers.
"""
import matplotlib
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.backends.qt_compat import QtCore, QtWidgets
from matplotlib.figure import Figure

from supercycles.gui.common import FIGURE_STYLE, LEVEL_COLOURS, Qt, colour_icon, set_level, styled_label
from supercycles.gui.edit_widgets import PaletteWidget
from supercycles.gui.grid import GridCanvas, GridInteractor
from supercycles.gui.panels import Panel
from supercycles.gui.tables import DataTable
from supercycles.plotting import plot_magnet_current

CURRENT_MACHINE = 'SPS'          # only the SPS has magnet current profiles in the catalogue


def compact_toolbar(canvas, parent) -> NavigationToolbar2QT:
    """matplotlib toolbar (zoom, pan, save the figure) with small icons."""
    toolbar = NavigationToolbar2QT(canvas, parent, coordinates=False)
    toolbar.setIconSize(QtCore.QSize(16, 16))
    return toolbar


class SupercycleView(Panel):

    def __init__(self, controller, editor):
        super().__init__(controller)
        self.editor = editor

        # palette (left, unlocked only)
        self.palette = PaletteWidget()
        self.palette.setMinimumWidth(170)
        self.palette.activated_key.connect(self.editor.append_cycle)

        # edit bar above the grid (unlocked only)
        self.period = QtWidgets.QSpinBox()
        self.period.setRange(1, 500)
        self.period.setSuffix(' BP')
        self.period.setKeyboardTracking(False)
        self.period.setToolTip('Period of the supercycle, applied on Enter: BPs are added or removed at the '
                               'end (before the injections that wrap around)')
        self.period.editingFinished.connect(lambda: self.editor.set_period(self.period.value()))
        self.fill_button = QtWidgets.QToolButton()
        self.fill_button.setText('Fill free BPs')
        self.fill_button.setToolTip('Place a cycle at every free BP of a machine where it fits')
        self._menu_catalogue = None
        self.fill_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        hint = QtWidgets.QLabel('Drag: place · Shift+drop: insert · Del: remove · ←/→: move · right-click: more · F1: all')
        hint.setStyleSheet('color: grey')
        self.edit_bar = QtWidgets.QWidget()
        bar = QtWidgets.QHBoxLayout(self.edit_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        for widget in [QtWidgets.QLabel('Period:'), self.period, self.fill_button]:
            bar.addWidget(widget)
        bar.addWidget(hint, stretch=1)

        # grid, issues
        self.grid_canvas = GridCanvas()
        self.grid_canvas.setMinimumHeight(170)
        self.grid_toolbar = compact_toolbar(self.grid_canvas, self)
        self.grid = GridInteractor(self.grid_canvas, controller, editor, self.grid_toolbar)
        self.issues = styled_label()
        self.issues.setWordWrap(True)

        # magnet current
        self.current_figure = Figure(figsize=(10, 2.2), dpi=100, layout='constrained')
        self.current_canvas = FigureCanvasQTAgg(self.current_figure)
        self.current_canvas.setMinimumHeight(120)
        self.current_toolbar = compact_toolbar(self.current_canvas, self)

        # delivered per repetition
        self.delivered = DataTable()

        grid_area = QtWidgets.QWidget()
        grid_layout = QtWidgets.QVBoxLayout(grid_area)
        grid_layout.setContentsMargins(0, 0, 0, 0)
        grid_layout.setSpacing(2)
        grid_layout.addWidget(self.edit_bar)
        grid_layout.addWidget(self.grid_canvas, stretch=1)
        grid_layout.addWidget(self.grid_toolbar)
        grid_layout.addWidget(self.issues)

        current_area = QtWidgets.QWidget()
        current_layout = QtWidgets.QVBoxLayout(current_area)
        current_layout.setContentsMargins(0, 0, 0, 0)
        current_layout.setSpacing(0)
        current_layout.addWidget(self.current_canvas, stretch=1)
        current_layout.addWidget(self.current_toolbar)

        self.splitter = QtWidgets.QSplitter(Qt.Orientation.Vertical)
        self.splitter.setObjectName('supercycle_view_splitter')
        self.splitter.addWidget(grid_area)
        self.splitter.addWidget(current_area)
        self.splitter.addWidget(self.delivered)
        self.splitter.setSizes([330, 200, 140])
        self.splitter.setChildrenCollapsible(True)

        self.outer = QtWidgets.QSplitter(Qt.Orientation.Horizontal)
        self.outer.setObjectName('supercycle_view_outer')
        self.outer.addWidget(self.palette)
        self.outer.addWidget(self.splitter)
        self.outer.setStretchFactor(1, 1)
        self.outer.setSizes([180, 820])
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.outer)

        for signal in (controller.scenario_changed, controller.current_changed, controller.selection_changed):
            signal.connect(self.update_view)
        controller.placement_changed.connect(self.grid.refresh_selection)
        controller.state_changed.connect(self.update_lock)

    # ------------------------------------------------------------------ lock
    def update_lock(self) -> None:
        unlocked = not self.controller.entry.locked
        self.palette.setVisible(unlocked)
        self.edit_bar.setVisible(unlocked)

    # ------------------------------------------------------------------ drawing
    def refresh(self) -> None:
        schedule = self.controller.schedule
        sc = self.controller.supercycle
        self.update_lock()
        self.palette.set_catalogue(schedule.catalogue)
        if self.fill_button.menu() is None or self._menu_catalogue is not schedule.catalogue:
            self.fill_button.setMenu(self._fill_menu(schedule.catalogue))
            self._menu_catalogue = schedule.catalogue
        if sc is None:
            self.grid.draw(None)
            self.current_figure.clear()
            self.current_canvas.draw()
            self.delivered.set_frame(self.delivered.model_.frame.iloc[0:0])
            self.issues.setText('No supercycle yet: unlock the scenario (Ctrl+E) and add one (Ctrl+Shift+N).'
                                if self.controller.entry.locked else
                                'No supercycle yet: add one with Add… under the list (Ctrl+Shift+N).')
            set_level(self.issues, 'info')
            return

        name = sc.name
        title = (f'{name}  –  {sc.period_bp} BP = {sc.length_s:.1f} s,  {schedule.time_shares[name]:.4g} % of the run,  '
                 f'played {schedule.repetitions(name):,.0f} times')
        self.grid.draw(sc, title)
        self.period.blockSignals(True)
        self.period.setValue(sc.period_bp)
        self.period.blockSignals(False)
        self._draw_current(sc)
        self._show_issues(sc)
        self.delivered.set_frame(sc.facility_table())

    def _draw_current(self, sc) -> None:
        self.current_figure.clear()
        with matplotlib.rc_context(FIGURE_STYLE):
            ax = self.current_figure.add_subplot()
            plot_magnet_current(sc, CURRENT_MACHINE, ax=ax)
            ax.set_title(f'{CURRENT_MACHINE} magnet current', fontsize=9)
            power = sc.average_power_MW(CURRENT_MACHINE)
            limit = sc.catalogue.machines[CURRENT_MACHINE].average_power_limit_MW
            if limit is not None:
                level = 'error' if power > limit else 'ok'
                background, foreground = LEVEL_COLOURS[level]
                ax.text(0.995, 0.97, f'average power {power:.1f} MW  (limit {limit:g} MW)', transform=ax.transAxes,
                        ha='right', va='top', color=foreground,
                        bbox=dict(facecolor=background, edgecolor='none', boxstyle='round,pad=0.3'))
            for side in ['top', 'right']:
                ax.spines[side].set_visible(False)
        self.current_canvas.draw()

    def _show_issues(self, sc) -> None:
        issues = sc.validate()
        errors = [i.message for i in issues if i.level == 'error']
        warnings = [i.message for i in issues if i.level == 'warning']
        if errors:
            text = '<b>Limits exceeded:</b> ' + '; '.join(errors)
            level = 'error'
        elif warnings:
            text = 'Within the limits.'
            level = 'ok'
        else:
            text = 'Within the limits, no warnings.'
            level = 'ok'
        if warnings:
            text += f'  {len(warnings)} warning(s): ' + '; '.join(warnings[:2]) + ('; …' if len(warnings) > 2 else '')
            if not errors:
                level = 'warning'
        self.issues.setText(text)
        self.issues.setToolTip('\n'.join(f'[{i.level}] {i.message}' for i in issues) or 'No issues')
        set_level(self.issues, level)

    def _fill_menu(self, catalogue) -> QtWidgets.QMenu:
        """Menu of the 'Fill free BPs' button: machine > cycle type."""
        menu = QtWidgets.QMenu(self)
        for machine in reversed(list(catalogue.machines)):
            submenu = menu.addMenu(machine)
            for cycle in catalogue.cycles_of(machine):
                act = submenu.addAction(colour_icon(cycle.colour), cycle.id)
                act.triggered.connect(lambda _=False, key=cycle.key: self.editor.fill(key))
        return menu
