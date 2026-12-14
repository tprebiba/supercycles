"""
The supercycle grid: the drawing of plotting.plot_supercycle, plus the mouse and the keyboard.

    hover       outline of the cycle and its injections, details in a tooltip
    click       select a cycle (with its injections)
    drag        move it; a preview shows where it lands (green) and what it replaces (red)
    palette     the same preview while dragging a cycle from the palette:
                drop = place (replacing what is red), Shift+drop = insert (the supercycle gets longer)
    keys        Delete / Backspace remove, Left / Right move by one BP, Escape clear the selection
    right-click every other operation

Outlines and previews are drawn by blitting: only these few rectangles are redrawn on a saved
image of the grid, so moving the mouse stays fast.
"""
import math

import matplotlib
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.backends.qt_compat import QtGui, QtWidgets
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle

from supercycles.gui.widgets import Qt, colour_icon
from supercycles.plotting import plot_supercycle
from supercycles.supercycle import PlacementError, Supercycle

HOVER, SELECTED, LANDS, REPLACED = '#378add', '#185fa5', '#1d9e75', '#e24b4a'


class Grid(FigureCanvasQTAgg):

    def __init__(self, editor):
        super().__init__(Figure(figsize=(10, 2.6), dpi=100, layout='constrained'))
        self.editor = editor
        self.toolbar = None             # matplotlib toolbar, set by the window: no editing while it zooms
        self.sc = None
        self.ax = None
        self.background = None          # image of the grid without outlines
        self.overlay = []               # outline rectangles, redrawn by blitting
        self.hover_id = None            # root cycle under the mouse
        self.press = None               # (root placement, BP) while the mouse button is down on a cycle
        self.dragging = False
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.mpl_connect('draw_event', self._on_draw)
        self.mpl_connect('motion_notify_event', self._on_motion)
        self.mpl_connect('button_press_event', self._on_press)
        self.mpl_connect('button_release_event', self._on_release)
        self.mpl_connect('key_press_event', self._on_key)

    # ================================================================== drawing
    def draw_supercycle(self, sc: Supercycle) -> None:
        self.sc, self.hover_id, self.press, self.dragging = sc, None, None, False
        self.figure.clear()
        self.ax, self.overlay = None, []
        if sc is not None:
            with matplotlib.rc_context({'font.size': 8}):
                self.ax = self.figure.add_subplot()
                plot_supercycle(sc, ax=self.ax, fontsize=7)
                self.ax.set_title(sc.name, fontsize=9)
        self.draw()

    def _on_draw(self, event) -> None:
        """After a full draw: keep the image, then draw the outlines into it (no blit inside a Qt paint)."""
        self.background = self.copy_from_bbox(self.figure.bbox)
        self.draw_outlines(blit=False)

    def _boxes(self, placement, **style) -> None:
        """Rectangles over the BPs of a placement (two if it wraps around the end)."""
        row = self.sc.machines.index(placement.machine)
        start, length = placement.start_bp, placement.cycle.length_bp
        first = min(length, self.sc.period_bp - start + 1)
        for x, width in [(start - 1, first), (0, length - first)]:
            if width > 0:
                patch = Rectangle((x, row), width, 1, animated=True, **style)
                self.ax.add_patch(patch)
                self.overlay.append(patch)

    def _tree(self, sc: Supercycle, root_id: int) -> list:
        """A placement and, recursively, the cycles injecting into it."""
        tree = [sc.placements[root_id]]
        for p in sc.placements.values():
            if p.parent == root_id:
                tree += self._tree(sc, p.id)
        return tree

    def draw_outlines(self, lands=(), replaced=(), blit: bool = True) -> None:
        """Selection and hover outlines, or a preview: `lands` (placements) and `replaced` (root placements)."""
        if self.ax is None:
            return
        for patch in self.overlay:
            patch.remove()
        self.overlay = []
        selected = self.editor.selected_placement
        if selected in self.sc.placements:
            for p in self._tree(self.sc, self.sc.root(selected).id):
                self._boxes(p, facecolor='none', edgecolor=SELECTED, lw=2.5)
        if self.hover_id in self.sc.placements and not lands:
            for p in self._tree(self.sc, self.hover_id):
                self._boxes(p, facecolor='none', edgecolor=HOVER, lw=2)
        for root in replaced:
            for p in self._tree(self.sc, root.id):
                self._boxes(p, facecolor=REPLACED, alpha=0.6, edgecolor=REPLACED, lw=2)
        for p in lands:
            self._boxes(p, facecolor='none', edgecolor=LANDS, lw=3, linestyle='--')
        if blit and self.background is not None:
            self.restore_region(self.background)
        for patch in self.overlay:
            self.ax.draw_artist(patch)
        if blit:
            self.blit(self.figure.bbox)

    # ================================================================== positions and preview
    def position(self, x: float, y: float):
        """(machine, BP) under display position (x, y), or None outside the grid."""
        if self.ax is None or not self.ax.bbox.contains(x, y):
            return None
        xdata, ydata = self.ax.transData.inverted().transform((x, y))
        bp = int(min(max(math.floor(xdata) + 1, 1), self.sc.period_bp))
        row = int(min(max(math.floor(ydata), 0), len(self.sc.machines) - 1))
        return self.sc.machines[row], bp

    def preview(self, key: str, bp: int, moving_id: int = None):
        """
        Where cycle `key` would land at bp (with its injections), and the cycles in its way
        (a cycle being moved is not in its own way). None if it cannot be placed at all.
        """
        machine, cycle_id = key.split('.', 1)
        alone = Supercycle('preview', self.sc.period_bp, self.sc.catalogue)
        base = self.sc
        try:
            alone.add(machine, cycle_id, bp)
            if moving_id is not None:
                base = self.sc.copy()
                base.remove(moving_id)
            return list(alone.placements.values()), base.conflicts(machine, cycle_id, bp)
        except PlacementError:
            return None

    def _show_preview(self, key: str, bp: int, shift: bool = False, moving_id: int = None) -> None:
        result = self.preview(key, bp, moving_id)
        if result is None:
            self.draw_outlines()
            return QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), f'{key} does not fit here')
        lands, replaced = result
        if shift:
            self.draw_outlines(lands=lands[:1])
            text = f'insert {key} at BP {bp} (the supercycle gets longer)'
        else:
            self.draw_outlines(lands=lands, replaced=replaced)
            text = f'{"move" if moving_id else "place"} {key} at BP {bp}'
            if replaced:
                text += '\nreplaces: ' + ', '.join(f'{p.cycle.key} at BP {p.start_bp}' for p in replaced)
                text += '' if moving_id else '\n(Shift+drop: insert instead)'
        QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), text, self)

    # ================================================================== drag and drop from the palette
    def _drop_position(self, event):
        point = event.position() if hasattr(event, 'position') else event.pos()      # Qt 6 / Qt 5
        x, y = self.mouseEventCoords(point)
        return self.position(x, y)

    @staticmethod
    def _shift() -> bool:
        return bool(QtWidgets.QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)

    def dragEnterEvent(self, event):
        if event.mimeData().hasText():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        event.acceptProposedAction()
        position = self._drop_position(event)
        if position is not None:
            self._show_preview(event.mimeData().text(), position[1], self._shift())

    def dragLeaveEvent(self, event):
        self.draw_outlines()

    def dropEvent(self, event):
        event.acceptProposedAction()
        self.drop(event.mimeData().text(), self._drop_position(event), self._shift())

    def drop(self, key: str, position, shift: bool) -> None:
        """A cycle dropped from the palette at position (machine, BP)."""
        QtWidgets.QToolTip.hideText()
        self.draw_outlines()
        if position is None:
            return
        bp = position[1]
        if shift:
            self.editor.insert_cycle(key, bp)
        else:
            result = self.preview(key, bp)
            self.editor.place_cycle(key, bp, replace=bool(result and result[1]))

    # ================================================================== mouse and keys
    def _busy(self) -> bool:
        return self.toolbar is not None and bool(str(self.toolbar.mode))

    def _tooltip(self, machine: str, bp: int, placement) -> str:
        if placement is None:
            return f'{machine} BP {bp}: free'
        root = self.sc.root(placement)
        end = self.sc.wrap(placement.start_bp + placement.cycle.length_bp - 1)
        text = f'{placement.cycle.key}  BP {placement.start_bp}–{end}'
        if root is not placement:
            text += f'\ninjection for {root.cycle.key} at BP {root.start_bp}'
        for beam in placement.cycle.beams:
            text += f'\n{"beam" if beam is placement.cycle.beam else "parasitic beam"} to {beam.destination}'
        return text

    def _on_motion(self, event) -> None:
        if self._busy() or self.ax is None:
            return
        position = self.position(event.x, event.y) if event.inaxes is self.ax else None
        if self.press is not None:                                 # moving a cycle
            root, bp_pressed = self.press
            if position is not None and (position[1] != bp_pressed or self.dragging):
                self.dragging = True
                self._show_preview(root.cycle.key, self.sc.wrap(root.start_bp + position[1] - bp_pressed),
                                   moving_id=root.id)
            return
        placement = self.sc.timeline(position[0])[position[1] - 1] if position else None
        hover_id = self.sc.root(placement).id if placement is not None else None
        if hover_id != self.hover_id:
            self.hover_id = hover_id
            self.draw_outlines()
        if position is not None:
            QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), self._tooltip(*position, placement), self)

    def _on_press(self, event) -> None:
        if self._busy() or self.ax is None or event.inaxes is not self.ax:
            return
        self.setFocus()
        machine, bp = self.position(event.x, event.y)
        placement = self.sc.timeline(machine)[bp - 1]
        root = self.sc.root(placement) if placement is not None else None
        if event.button == 1:
            self.editor.selected_placement = root.id if root is not None else None
            self.press = (root, bp) if root is not None else None
            self.dragging = False
            self.draw_outlines()
        elif event.button == 3:
            self._menu(machine, bp, root).exec(QtGui.QCursor.pos())

    def _on_release(self, event) -> None:
        press, dragging = self.press, self.dragging
        self.press, self.dragging = None, False
        position = self.position(event.x, event.y) if event.inaxes is self.ax else None
        if press is None or not dragging or position is None:
            return
        QtWidgets.QToolTip.hideText()
        root, bp_pressed = press
        new_bp = self.sc.wrap(root.start_bp + position[1] - bp_pressed)
        result = self.preview(root.cycle.key, new_bp, moving_id=root.id)
        self.editor.move_placement(root.id, new_bp, replace=bool(result and result[1]))

    def _on_key(self, event) -> None:
        if event.key in ('delete', 'backspace'):
            self.editor.remove_placement()
        elif event.key in ('left', 'right'):
            self.editor.nudge(-1 if event.key == 'left' else +1)
        elif event.key == 'escape':
            self.editor.selected_placement = None
            self.draw_outlines()

    def _menu(self, machine: str, bp: int, root) -> QtWidgets.QMenu:
        """Right-click menu at a BP of a machine (root: the cycle there, or None)."""
        editor = self.editor
        menu = QtWidgets.QMenu(self)
        menu.addAction(f'{machine} BP {bp}').setEnabled(False)

        def cycles_menu(text, action):
            submenu = menu.addMenu(text)
            for cycle in self.sc.catalogue.cycles_of(machine):
                item = submenu.addAction(colour_icon(cycle.colour), f'{cycle.id}  ({cycle.length_bp} BP)')
                item.triggered.connect(lambda _=False, key=cycle.key: action(key))

        cycles_menu('Place cycle here', lambda key: editor.place_cycle(key, bp))
        cycles_menu('Place here, replacing what is in the way', lambda key: editor.place_cycle(key, bp, replace=True))
        cycles_menu('Insert cycle here (lengthens the supercycle)', lambda key: editor.insert_cycle(key, bp))
        cycles_menu(f'Fill the free {machine} BPs with', editor.fill)
        menu.addSeparator()
        if root is not None:
            menu.addAction(f'Remove {root.cycle.key} at BP {root.start_bp} with its injections').triggered.connect(
                lambda: editor.remove_placement(root.id))
            menu.addAction(f'Remove {root.cycle.key} and close the gap').triggered.connect(
                lambda: editor.remove_and_close(root.id))
        menu.addAction('Insert empty BPs before this BP…').triggered.connect(lambda: self._insert_bps(bp))
        menu.addAction('Remove this BP (all machines)').triggered.connect(lambda: editor.remove_bp(bp))
        menu.addAction(f'Clear {machine}').triggered.connect(lambda: editor.clear_machine(machine))
        return menu

    def _insert_bps(self, bp: int) -> None:
        n, ok = QtWidgets.QInputDialog.getInt(self, 'Insert BPs', f'Empty BPs to insert before BP {bp}:', 1, 1, 100)
        if ok:
            self.editor.insert_bps(bp, n)
