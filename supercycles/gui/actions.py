"""
Every command of the window in one table (ACTIONS): text, menu, keyboard shortcut, tooltip,
toolbar or not, and the method of the window it calls. build_actions() makes the menus and the
toolbar from it, and ShortcutSheet (F1) lists the shortcuts and the mouse gestures.

To add a command: write the method in main_window.py (or editing.py, as 'editor.<method>') and
add one line here.
"""
from dataclasses import dataclass

from matplotlib.backends.qt_compat import QtGui, QtWidgets

from supercycles.gui.common import QAction


@dataclass(frozen=True)
class ActionSpec:
    key: str                  # name in window.actions
    text: str
    menu: str                 # menu title ('' = no menu, e.g. toolbar-only)
    slot: str                 # method of the window, or 'editor.<method>' / 'controller.<method>'
    shortcut: str = ''
    tip: str = ''
    toolbar: bool = False
    separator: bool = False   # separator in the menu before this action
    checkable: bool = False


ACTIONS = [
    # File
    ActionSpec('new', 'New scenario…', 'File', 'new_scenario', 'Ctrl+N', 'Empty, or a copy of an open scenario'),
    ActionSpec('open', 'Open…', 'File', 'open_file_dialog', 'Ctrl+O', 'Open a scenario saved as YAML (locked)'),
    ActionSpec('save', 'Save', 'File', 'save', 'Ctrl+S', 'Save the scenario (package scenarios: Save as)',
               toolbar=True, separator=True),
    ActionSpec('save_as', 'Save as…', 'File', 'save_as', 'Ctrl+Shift+S'),
    ActionSpec('duplicate', 'Duplicate scenario', 'File', 'duplicate_scenario', 'Ctrl+D',
               'Editable copy next to the original, e.g. to compare them', separator=True),
    ActionSpec('revert', 'Revert to saved', 'File', 'revert'),
    ActionSpec('close', 'Close scenario', 'File', 'close_scenario', 'Ctrl+W'),
    # Edit
    ActionSpec('lock', 'Lock / unlock scenario', 'Edit', 'toggle_lock', 'Ctrl+E',
               'Locked: nothing can change. Unlock to edit (files are only written by Save)',
               toolbar=True, checkable=True),
    ActionSpec('undo', 'Undo', 'Edit', 'controller.undo', 'Ctrl+Z', toolbar=True, separator=True),
    ActionSpec('redo', 'Redo', 'Edit', 'controller.redo', 'Ctrl+Shift+Z', toolbar=True),
    # Supercycle
    ActionSpec('sc_new', 'Add supercycle…', 'Supercycle', 'new_supercycle', 'Ctrl+Shift+N',
               'Empty, or a copy of any supercycle of any open scenario'),
    ActionSpec('sc_duplicate', 'Duplicate supercycle', 'Supercycle', 'editor.duplicate_supercycle', '',
               'Copy of the selected supercycle, with 0 % of the run'),
    ActionSpec('sc_remove', 'Remove supercycle', 'Supercycle', 'editor.remove_supercycle'),
    ActionSpec('sc_up', 'Move up', 'Supercycle', 'editor.move_supercycle_up', 'Alt+Up', separator=True),
    ActionSpec('sc_down', 'Move down', 'Supercycle', 'editor.move_supercycle_down', 'Alt+Down'),
    ActionSpec('rescale', 'Rescale shares to 100 %', 'Supercycle', 'editor.rescale_shares', '',
               "Scale all shares except 'Downtime' so that they sum to 100 %", separator=True),
    # View
    ActionSpec('compare', 'Compare scenarios', 'View', 'show_compare', 'Ctrl+K',
               'Compare tab: two scenarios side by side', toolbar=True),
    ActionSpec('scenario_list', 'Scenario list', 'View', 'toggle_scenario_list', 'Ctrl+B',
               'Show or hide the list of open scenarios', checkable=True),
    # Help
    ActionSpec('shortcuts', 'Shortcuts and mouse', 'Help', 'show_shortcuts', 'F1', toolbar=True),
]

# mouse and keyboard on the grid (listed in the shortcut sheet; handled in grid.py)
GESTURES = [
    ('Hover a cycle', 'outline of the cycle and its injections, details in a tooltip'),
    ('Click a cycle', 'select it (with its injections)'),
    ('Drag a cycle', 'move it; green: where it lands, red: what it replaces'),
    ('Left / Right', 'move the selected cycle by one BP'),
    ('Delete / Backspace', 'remove the selected cycle with its injections'),
    ('Escape', 'clear the selection'),
    ('Drag from the palette', 'place the cycle (replacing what is shown in red)'),
    ('Shift + drop', 'insert the cycle: the supercycle gets longer'),
    ('Double-click in the palette', 'append the cycle after the last one of its machine'),
    ('Right-click the grid', 'all other operations: insert / remove BPs, fill, clear, ...'),
    ('Double-click a name or share', 'edit it in the supercycles table'),
]


def _resolve(window, slot: str):
    """'save' -> window.save; 'editor.fill' -> window.editor.fill."""
    target = window
    for part in slot.split('.'):
        target = getattr(target, part)
    return target


def build_actions(window) -> dict:
    """Create the menus and the toolbar of window from ACTIONS. Returns key -> QAction."""
    actions, menus = {}, {}
    toolbar = window.addToolBar('Main')
    toolbar.setObjectName('main_toolbar')
    toolbar.setMovable(False)
    for spec in ACTIONS:
        action = QAction(spec.text, window)
        if spec.shortcut:
            action.setShortcut(QtGui.QKeySequence(spec.shortcut))
        tip = spec.tip or spec.text
        action.setToolTip(f'{tip}  ({spec.shortcut})' if spec.shortcut else tip)
        action.setStatusTip(tip)
        action.setCheckable(spec.checkable)
        slot = _resolve(window, spec.slot)
        if spec.checkable:
            action.triggered.connect(lambda checked, slot=slot: slot(checked))
        else:
            action.triggered.connect(lambda checked=False, slot=slot: slot())
        if spec.menu:
            if spec.menu not in menus:
                menus[spec.menu] = window.menuBar().addMenu('&' + spec.menu)
            if spec.separator:
                menus[spec.menu].addSeparator()
            menus[spec.menu].addAction(action)
        if spec.toolbar:
            toolbar.addAction(action)
        actions[spec.key] = action
    window.menus = menus
    window.toolbar = toolbar
    return actions


class ShortcutSheet(QtWidgets.QDialog):
    """F1: every shortcut of ACTIONS and the mouse gestures of the grid."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('Shortcuts and mouse')
        table = QtWidgets.QTableWidget()
        rows = [(spec.shortcut, f'{spec.menu}: {spec.text}') for spec in ACTIONS if spec.shortcut]
        rows += [('', '')] + [(gesture, what) for gesture, what in GESTURES]
        table.setRowCount(len(rows))
        table.setColumnCount(2)
        table.setHorizontalHeaderLabels(['Key / mouse', 'What it does'])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        for row, (key, text) in enumerate(rows):
            table.setItem(row, 0, QtWidgets.QTableWidgetItem(
                QtGui.QKeySequence(key).toString(QtGui.QKeySequence.SequenceFormat.NativeText) if key in
                [s.shortcut for s in ACTIONS] else key))
            table.setItem(row, 1, QtWidgets.QTableWidgetItem(text))
        table.resizeColumnsToContents()
        table.horizontalHeader().setStretchLastSection(True)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(table)
        self.resize(640, 560)
