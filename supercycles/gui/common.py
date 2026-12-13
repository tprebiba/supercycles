"""
Shared pieces of the GUI: constants, Qt compatibility names, small dialog helpers and the
message bar shown under the header of the window.

Qt is imported through matplotlib, so any installed binding works (PyQt5, PyQt6, PySide6).
The few names that moved between Qt 5 and Qt 6 (QAction, QShortcut) are resolved here once.
"""
import os
from typing import Optional

from matplotlib.backends.qt_compat import QtCore, QtGui, QtWidgets
from matplotlib.colors import to_hex

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
FIGURE_STYLE = {'font.size': 8}   # figures are embedded in panels: smaller fonts than default
# facilities shown as columns of the per-supercycle table (others are added after them)
FACILITY_ORDER = ['NorthArea', 'SHiP', 'LHC', 'AWAKE', 'HiRadMat', 'nTOF', 'EAST_T8', 'EAST_T9',
                  'EAST_TN', 'AD', 'ISOLDE', 'MD']
# repository root (contains the scenarios package): supercycles/gui/common.py -> 3 levels up
REPOSITORY = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAX_UNDO = 100                    # undo points kept per scenario
MAX_RECENT_FILES = 8              # File > Open recent
INCREASE_COLOUR, DECREASE_COLOUR = '#257de0', '#ec4647'   # comparison bars: B above / below A

# status colours (background, text), used by the message bar, the issue banner and the key numbers
LEVEL_COLOURS = {
    'info':    ('#e8f1fb', '#0c447c'),
    'ok':      ('#eaf3de', '#27500a'),
    'warning': ('#faeeda', '#633806'),
    'error':   ('#fcebeb', '#791f1f'),
}
# overlay colours of the grid: hover, selection, drop preview (free / in the way)
HOVER_COLOUR, SELECT_COLOUR = '#378add', '#185fa5'
PREVIEW_OK_COLOUR, PREVIEW_BLOCKED_COLOUR = '#1d9e75', '#e24b4a'

# ---------------------------------------------------------------------------
# Qt names (Qt 5 / Qt 6)
# ---------------------------------------------------------------------------
Qt = QtCore.Qt
QMessageBox = QtWidgets.QMessageBox
QAction = QtGui.QAction if hasattr(QtGui, 'QAction') else QtWidgets.QAction
QShortcut = QtGui.QShortcut if hasattr(QtGui, 'QShortcut') else QtWidgets.QShortcut
Signal = QtCore.Signal            # matplotlib's qt_compat also provides it for PyQt


def enum_value(member) -> int:
    """Integer value of a Qt enum member (PyQt6 passes plain ints where the others pass enums)."""
    return getattr(member, 'value', member)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def colour_icon(colour: str, size: int = 12) -> QtGui.QIcon:
    """Small square of a cycle colour, for the palette and the menus."""
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtGui.QColor(to_hex(colour)))
    return QtGui.QIcon(pixmap)


def ask(parent, title: str, text: str, buttons: list) -> Optional[str]:
    """Question with custom buttons (+ Cancel). Returns the text of the button clicked, or None."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.Icon.Question)
    for label in buttons:
        box.addButton(label, QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    clicked = box.clickedButton()
    return None if clicked is cancel or clicked is None else clicked.text()


def describe(placements) -> str:
    """'SPS.deGauss at BP 10, PS.ZERO at BP 9' (for messages)."""
    return ', '.join(f'{p.cycle.key} at BP {p.start_bp}' for p in placements)


def styled_label(text: str = '', level: str = 'info') -> QtWidgets.QLabel:
    """A label with the background and text colours of a status level (see LEVEL_COLOURS)."""
    label = QtWidgets.QLabel(text)
    set_level(label, level)
    return label


def set_level(label: QtWidgets.QLabel, level: str) -> None:
    background, foreground = LEVEL_COLOURS[level]
    label.setStyleSheet(f'background: {background}; color: {foreground}; '
                        f'border-radius: 4px; padding: 4px 8px;')


def titled(title: str, widget: QtWidgets.QWidget) -> QtWidgets.QGroupBox:
    box = QtWidgets.QGroupBox(title)
    layout = QtWidgets.QVBoxLayout(box)
    layout.setContentsMargins(4, 4, 4, 4)
    layout.addWidget(widget)
    return box


# ---------------------------------------------------------------------------
# Message bar
# ---------------------------------------------------------------------------
class MessageBar(QtWidgets.QFrame):
    """
    One line under the header for the result of the last action: what was done (info, fades
    after a few seconds) or why it was not possible (error, stays until the next message or ×).
    Replaces the pop-ups of the previous version: the work is never interrupted.
    """
    TIMEOUT_MS = {'info': 4000, 'ok': 4000, 'warning': 10000, 'error': 0}   # 0 = stays

    def __init__(self):
        super().__init__()
        self.label = QtWidgets.QLabel()
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        close = QtWidgets.QToolButton()
        close.setText('×')
        close.setAutoRaise(True)
        close.setToolTip('Hide this message')
        close.clicked.connect(self.hide)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 2, 2)
        layout.addWidget(self.label, stretch=1)
        layout.addWidget(close)
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text: str, level: str = 'info') -> None:
        background, foreground = LEVEL_COLOURS[level]
        self.setStyleSheet(f'MessageBar {{ background: {background}; border-radius: 4px; }}'
                           f'QLabel {{ color: {foreground}; }}')
        self.label.setText(text)
        self.show()
        self.timer.stop()
        if self.TIMEOUT_MS[level]:
            self.timer.start(self.TIMEOUT_MS[level])
