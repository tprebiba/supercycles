"""
The supercycle grid: drawing (plotting.plot_supercycle) plus everything the mouse and the
keyboard can do on it.

GridCanvas   matplotlib canvas that accepts cycles dragged from the palette.
GridInteractor
    hover       outline of the cycle under the mouse and of its injections, tooltip with details
    click       select a cycle (its tree: the cycle and its injections)
    drag        move the selected cycle; a preview shows where it lands (green) and what is in
                the way (red, replaced on release)
    palette     the same preview while a cycle is dragged from the palette;
                drop = place (replacing what is red), Shift+drop = insert (the supercycle gets longer)
    keys        Delete/Backspace remove, Left/Right move by one BP, Escape clear the selection
    right-click menu of all the other operations

The overlays are drawn with blitting (only the overlay artists are redrawn on the saved
background), so hovering and dragging stay fast even on long supercycles.
"""
import math
from typing import Optional

import matplotlib
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.backends.qt_compat import QtGui, QtWidgets
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle

from supercycles.gui.common import (FIGURE_STYLE, HOVER_COLOUR, PREVIEW_BLOCKED_COLOUR, PREVIEW_OK_COLOUR,
                                    SELECT_COLOUR, Qt, colour_icon, describe)
from supercycles.plotting import plot_supercycle
from supercycles.supercycle import PlacementError, Supercycle


class GridCanvas(FigureCanvasQTAgg):
    """Figure canvas of the grid; forwards palette drags to drag_callbacks (set by GridInteractor)."""

    def __init__(self):
        super().__init__(Figure(figsize=(10, 2.6), dpi=100, layout='constrained'))
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)     # receives the keys once clicked
        self.on_drag_move = None    # f(cycle_key, x, y, shift) -> None   (preview)
        self.on_drag_leave = None   # f() -> None
        self.on_drop = None         # f(cycle_key, x, y, shift) -> None

    def _event_position(self, event):
        position = event.position() if hasattr(event, 'position') else event.pos()
        return self.mouseEventCoords(position)               # matplotlib display coordinates

    @staticmethod
    def _shift() -> bool:
        return bool(QtWidgets.QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)

    def dragEnterEvent(self, event):
        if self.on_drop and event.mimeData().hasText():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if self.on_drop and event.mimeData().hasText():
            event.acceptProposedAction()
            x, y = self._event_position(event)
            self.on_drag_move(event.mimeData().text(), x, y, self._shift())

    def dragLeaveEvent(self, event):
        if self.on_drag_leave:
            self.on_drag_leave()

    def dropEvent(self, event):
        x, y = self._event_position(event)
        event.acceptProposedAction()
        self.on_drop(event.mimeData().text(), x, y, self._shift())


class GridInteractor:
    """Mouse and keyboard on the grid (see the module docstring). Edits go through the ScenarioEditor."""

    def __init__(self, canvas: GridCanvas, controller, editor, toolbar=None):
        self.canvas = canvas
        self.controller = controller
        self.editor = editor
        self.toolbar = toolbar               # matplotlib toolbar: no editing while it zooms / pans
        self.ax = None
        self.sc: Optional[Supercycle] = None
        self.background = None
        self.overlay = []                    # artists redrawn by blitting
        self.hover_id = None                 # root placement under the mouse
        self.press = None                    # (root placement, BP pressed) while the button is down
        self.dragging = False

        canvas.mpl_connect('draw_event', self._on_draw)
        canvas.mpl_connect('motion_notify_event', self._on_motion)
        canvas.mpl_connect('button_press_event', self._on_press)
        canvas.mpl_connect('button_release_event', self._on_release)
        canvas.mpl_connect('key_press_event', self._on_key)
        canvas.mpl_connect('axes_leave_event', lambda event: self._set_hover(None))
        canvas.on_drag_move = self._palette_drag
        canvas.on_drag_leave = self.clear_preview
        canvas.on_drop = self._palette_drop

    # ================================================================== drawing
    def draw(self, sc: Optional[Supercycle], title: str = '') -> None:
        """Full redraw of the grid of sc (after an edit or when another supercycle is selected)."""
        self.sc = sc
        self.hover_id, self.press, self.dragging = None, None, False
        figure = self.canvas.figure
        figure.clear()
        self.ax = None
        self.overlay = []
        if sc is not None:
            with matplotlib.rc_context(FIGURE_STYLE):
                self.ax = figure.add_subplot()
                plot_supercycle(sc, ax=self.ax, fontsize=7)
                self.ax.set_title(title, fontsize=9)
        self.canvas.draw()

    def _on_draw(self, event) -> None:
        """
        After every full draw: keep the background, then draw the overlays (selection) into the
        image being drawn. No blit here: a full draw can happen inside a paint event of Qt.
        """
        self.background = self.canvas.copy_from_bbox(self.canvas.figure.bbox)
        self._refresh_overlay(blit=False)

    def _blit(self) -> None:
        if self.background is None:
            return
        self.canvas.restore_region(self.background)
        for artist in self.overlay:
            self.ax.draw_artist(artist)
        self.canvas.blit(self.canvas.figure.bbox)

    def _clear_overlay(self) -> None:
        for artist in self.overlay:
            artist.remove()
        self.overlay = []

    def _boxes(self, machine: str, start_bp: int, length_bp: int, **style) -> None:
        """Overlay rectangle(s) over BPs start..start+length-1 of a machine (split where it wraps)."""
        row = self.sc.machines.index(machine)
        first = min(length_bp, self.sc.period_bp - start_bp + 1)
        pieces = [(start_bp, first)] + ([(1, length_bp - first)] if first < length_bp else [])
        for start, width in pieces:
            patch = Rectangle((start - 1, row), width, 1, animated=True, **style)
            self.ax.add_patch(patch)
            self.overlay.append(patch)

    def _tree(self, sc: Supercycle, root_id: int) -> list:
        """A placement and, recursively, the cycles injecting into it."""
        tree = [sc.placements[root_id]]
        for placement in sc.placements.values():
            if placement.parent == root_id:
                tree += self._tree(sc, placement.id)
        return tree

    def _outline_tree(self, root_id: int, colour: str, lw: float) -> None:
        for p in self._tree(self.sc, root_id):
            self._boxes(p.machine, p.start_bp, p.cycle.length_bp, facecolor='none', edgecolor=colour, lw=lw)

    def _refresh_overlay(self, preview=None, blit: bool = True) -> None:
        """Selection + hover (+ preview: (footprint placements, blocking root placements))."""
        if self.ax is None or self.sc is None:
            return
        self._clear_overlay()
        selected = self.controller.selected_placement
        if selected is not None and selected in self.sc.placements:
            self._outline_tree(self.sc.root(selected).id, SELECT_COLOUR, 2.5)
        if self.hover_id is not None and self.hover_id in self.sc.placements and preview is None:
            self._outline_tree(self.hover_id, HOVER_COLOUR, 2)
        if preview is not None:
            footprint, blocking = preview
            for root in blocking:
                for p in self._tree(self.sc, root.id):
                    self._boxes(p.machine, p.start_bp, p.cycle.length_bp, facecolor=PREVIEW_BLOCKED_COLOUR,
                                alpha=0.6, edgecolor=PREVIEW_BLOCKED_COLOUR, lw=2)
            for p in footprint:
                self._boxes(p.machine, p.start_bp, p.cycle.length_bp, facecolor='none',
                            edgecolor=PREVIEW_OK_COLOUR, lw=3, linestyle='--')
        if blit:
            self._blit()
        else:
            for artist in self.overlay:
                self.ax.draw_artist(artist)

    # ================================================================== positions
    def position(self, x: float, y: float):
        """(machine, BP) under the display position (x, y), or None outside the grid."""
        if self.ax is None or self.sc is None or not self.ax.bbox.contains(x, y):
            return None
        xdata, ydata = self.ax.transData.inverted().transform((x, y))
        bp = int(min(max(math.floor(xdata) + 1, 1), self.sc.period_bp))
        row = int(min(max(math.floor(ydata), 0), len(self.sc.machines) - 1))
        return self.sc.machines[row], bp

    def placement_at(self, machine: str, bp: int):
        return self.sc.timeline(machine)[bp - 1]

    def _busy(self) -> bool:
        """True while the matplotlib toolbar zooms or pans (the grid is then not edited)."""
        return self.toolbar is not None and bool(str(self.toolbar.mode))

    # ================================================================== preview
    def preview(self, key: str, bp: int, moving_root_id: Optional[int] = None) -> Optional[tuple]:
        """
        Where cycle `key` would go at bp (with its injections), and the cycles in the way.
        moving_root_id: a cycle being moved (it does not count as in the way of itself).
        Returns (footprint placements, blocking root placements) or None if it cannot be placed at all.
        """
        machine, cycle_id = key.split('.', 1)
        alone = Supercycle('preview', self.sc.period_bp, self.sc.catalogue)
        try:
            alone.add(machine, cycle_id, bp)
            footprint = list(alone.placements.values())
            base = self.sc
            if moving_root_id is not None:
                base = self.sc.copy()
                base.remove(moving_root_id)
            blocking = base.conflicts(machine, cycle_id, bp)
        except PlacementError:
            return None
        return footprint, blocking

    def _show_preview(self, key: str, bp: int, shift: bool, moving_root_id: Optional[int] = None) -> None:
        result = self.preview(key, bp, moving_root_id)
        if result is None:
            QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), f'{key} does not fit in this supercycle')
            self._refresh_overlay()
            return
        footprint, blocking = result
        if shift and moving_root_id is None:
            text = f'Shift+drop: insert {key} at BP {bp} (supercycle +{footprint[0].cycle.length_bp} BP)'
            self._refresh_overlay(preview=(footprint[:1], []))
        else:
            what = 'move' if moving_root_id is not None else 'place'
            text = f'{what} {key} at BP {bp}'
            if blocking:
                text += f'\nreplaces: {describe(blocking)}'
                if moving_root_id is None:
                    text += '\n(Shift+drop: insert instead)'
            self._refresh_overlay(preview=(footprint, blocking))
        QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), text, self.canvas)

    def refresh_selection(self) -> None:
        """Redraw the selection outline only (another cycle was selected)."""
        self._refresh_overlay()

    def clear_preview(self) -> None:
        QtWidgets.QToolTip.hideText()
        self._refresh_overlay()

    # ================================================================== palette drag and drop
    def _palette_drag(self, key: str, x: float, y: float, shift: bool) -> None:
        position = self.position(x, y)
        if position is None:
            self.clear_preview()
            return
        self._show_preview(key, position[1], shift)

    def _palette_drop(self, key: str, x: float, y: float, shift: bool) -> None:
        self.clear_preview()
        position = self.position(x, y)
        if position is None:
            self.controller.message.emit('Drop the cycle on the supercycle grid', 'warning')
            return
        bp = position[1]
        if shift:
            self.editor.insert_cycle(key, bp)
        else:
            result = self.preview(key, bp)
            self.editor.place_cycle(key, bp, replace=bool(result and result[1]))

    # ================================================================== mouse
    def _set_hover(self, root_id: Optional[int]) -> None:
        if root_id != self.hover_id:
            self.hover_id = root_id
            if not self.dragging:
                self._refresh_overlay()

    def _describe(self, machine: str, bp: int, placement) -> str:
        if placement is None:
            return f'{machine} BP {bp}: free'
        sc = self.sc
        root = sc.root(placement)
        end = sc.wrap(placement.start_bp + placement.cycle.length_bp - 1)
        text = f'{placement.cycle.key}  BP {placement.start_bp}–{end}  ({placement.cycle.length_bp} BP)'
        if root is not placement:
            text += f'\ninjection for {root.cycle.key} at BP {root.start_bp}'
        for beam in placement.cycle.beams:
            kind = 'beam' if beam is placement.cycle.beam else 'parasitic beam'
            text += f'\n{kind} to {beam.destination}' + (f', {beam.intensity:.3g} p' if beam.intensity else '')
        injections = [p for p in sc.placements.values() if p.parent == placement.id]
        if injections:
            text += '\ninjections: ' + describe(injections)
        return text

    def _on_motion(self, event) -> None:
        if self._busy():
            return
        position = self.position(event.x, event.y) if event.inaxes is self.ax else None
        if self.press is not None:                   # moving a cycle
            if position is None:
                return
            root, bp_pressed = self.press
            if position[1] != bp_pressed or self.dragging:
                self.dragging = True
                new_bp = self.sc.wrap(root.start_bp + position[1] - bp_pressed)
                self._show_preview(root.cycle.key, new_bp, False, moving_root_id=root.id)
            return
        if position is None:
            self._set_hover(None)
            return
        machine, bp = position
        placement = self.placement_at(machine, bp)
        self._set_hover(self.sc.root(placement).id if placement is not None else None)
        QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), self._describe(machine, bp, placement), self.canvas)

    def _on_press(self, event) -> None:
        if self._busy() or event.inaxes is not self.ax or self.sc is None:
            return
        self.canvas.setFocus()
        machine, bp = self.position(event.x, event.y)
        placement = self.placement_at(machine, bp)
        if event.button == 1:
            root = self.sc.root(placement) if placement is not None else None
            self.controller.select_placement(root.id if root else None)
            self.press = (root, bp) if root is not None else None
            self.dragging = False
        elif event.button == 3:
            self._menu(machine, bp, placement).exec(QtGui.QCursor.pos())

    def _on_release(self, event) -> None:
        press, dragging = self.press, self.dragging
        self.press, self.dragging = None, False
        if press is None or not dragging:
            return
        self.clear_preview()
        position = self.position(event.x, event.y) if event.inaxes is self.ax else None
        if position is None:
            return
        root, bp_pressed = press
        new_bp = self.sc.wrap(root.start_bp + position[1] - bp_pressed)
        result = self.preview(root.cycle.key, new_bp, moving_root_id=root.id)
        self.editor.move_placement(root.id, new_bp, replace=bool(result and result[1]))

    def _on_key(self, event) -> None:
        if event.key in ('delete', 'backspace'):
            self.editor.remove_placement()
        elif event.key == 'left':
            self.editor.nudge(-1)
        elif event.key == 'right':
            self.editor.nudge(+1)
        elif event.key == 'escape':
            self.press, self.dragging = None, False
            self.controller.select_placement(None)
            self.clear_preview()

    # ================================================================== right-click menu
    def _menu(self, machine: str, bp: int, placement) -> QtWidgets.QMenu:
        sc, editor = self.sc, self.editor
        menu = QtWidgets.QMenu(self.canvas)
        title = menu.addAction(f'{machine} BP {bp}' + (f' – {placement.cycle.key}' if placement else ' – free'))
        title.setEnabled(False)
        cycles = sc.catalogue.cycles_of(machine)

        def cycle_submenu(text, slot):
            submenu = menu.addMenu(text)
            for cycle in cycles:
                act = submenu.addAction(colour_icon(cycle.colour), f'{cycle.id}  ({cycle.length_bp} BP)')
                act.triggered.connect(lambda _=False, key=cycle.key: slot(key))
            return submenu

        cycle_submenu('Place cycle here', lambda key: editor.place_cycle(key, bp))
        cycle_submenu('Place here, replacing what is in the way', lambda key: editor.place_cycle(key, bp, replace=True))
        cycle_submenu('Insert cycle here (lengthens the supercycle)', lambda key: editor.insert_cycle(key, bp))
        cycle_submenu(f'Append after the last {machine} cycle', editor.append_cycle)
        menu.addSeparator()
        if placement is not None:
            root = sc.root(placement)
            what = root.cycle.key if root is placement else f'{root.cycle.key} at BP {root.start_bp} (this is its injection)'
            menu.addAction(f'Remove {what}, with its injections   [Del]').triggered.connect(
                lambda: editor.remove_placement(root.id))
            menu.addAction(f'Remove {root.cycle.key} and close the gap').triggered.connect(
                lambda: editor.remove_and_close(root.id))
            menu.addSeparator()
        menu.addAction('Insert empty BP(s) before this BP…').triggered.connect(lambda: editor.insert_bps(bp))
        menu.addAction('Remove this BP (all machines)').triggered.connect(lambda: editor.remove_bp(bp))
        cycle_submenu(f'Fill the free {machine} BPs with', editor.fill)
        menu.addAction(f'Clear {machine} (remove its cycles that are not injections)').triggered.connect(
            lambda: editor.clear_machine(machine))
        return menu
