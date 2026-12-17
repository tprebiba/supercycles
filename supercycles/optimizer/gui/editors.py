"""
Small editing widgets of the scenario generator: numbers, cycle pickers, tables of counts.

They hold no state of their own beyond what is shown: every change calls on_change(), and the page
reads the values back (counts(), ...) and writes them into the Specification.
"""
from typing import Callable, Optional

from matplotlib.backends.qt_compat import QtCore, QtGui, QtWidgets

Qt = QtCore.Qt

# Text colours of the statuses of summary.py that read on a light and on a dark palette (macOS dark mode)
STATUS_COLOURS = {'light': {'ok': '#27500a', 'fail': '#a32d2d', 'warn': '#854f0b', 'info': '#5f5e5a'},
                  'dark': {'ok': '#97c459', 'fail': '#f09595', 'warn': '#fac775', 'info': '#b4b2a9'}}


def dark_palette() -> bool:
    """True when the application has a dark palette (e.g. macOS dark mode): light text on dark."""
    return QtWidgets.QApplication.palette().color(QtGui.QPalette.ColorRole.Window).lightness() < 128


def status_colour(status: str) -> QtGui.QColor:
    """Text colour of a status ('ok', 'fail', 'warn', 'info') for the current palette."""
    return QtGui.QColor(STATUS_COLOURS['dark' if dark_palette() else 'light'][status])


def tint(colour: str) -> QtGui.QColor:
    """
    A background tinted with ``colour``: the palette's base colour with a little of it (pale on a
    light palette, dark on a dark one), so that the palette's own text colour stays readable.
    """
    base = QtWidgets.QApplication.palette().color(QtGui.QPalette.ColorRole.Base)
    hue = QtGui.QColor(colour)
    amount = 0.3 if dark_palette() else 0.12
    return QtGui.QColor(*(round(b + amount * (h - b)) for b, h in zip(base.getRgb()[:3], hue.getRgb()[:3])))


def parse_number(text: str) -> float:
    """'4e19', '4.0e+19', '93 216', '1,47' -> float. Raises ValueError with a readable message."""
    cleaned = text.strip().replace(' ', '').replace(' ', '').replace(',', '.')
    try:
        return float(cleaned)
    except ValueError:
        raise ValueError(f'{text!r} is not a number (write e.g. 4e19, 2.065e12 or 1.47)') from None


def number_text(value: Optional[float]) -> str:
    """Text of a number in an editor: 4e+19 style for large / small values."""
    if value is None:
        return ''
    if value != 0 and (abs(value) >= 1e6 or abs(value) < 1e-3):
        return f'{value:.6g}'
    return f'{value:g}'


def spin(minimum: float, maximum: float, value: float, decimals: int = 0, suffix: str = '',
         step: float = 1.0) -> QtWidgets.QAbstractSpinBox:
    """A spin box that reports only finished edits (not every key stroke)."""
    box = QtWidgets.QSpinBox() if decimals == 0 else QtWidgets.QDoubleSpinBox()
    if decimals:
        box.setDecimals(decimals)
    box.setRange(int(minimum) if decimals == 0 else minimum, int(maximum) if decimals == 0 else maximum)
    box.setSingleStep(int(step) if decimals == 0 else step)
    box.setValue(int(value) if decimals == 0 else value)
    box.setSuffix(suffix)
    box.setKeyboardTracking(False)
    return box


class CycleCombo(QtWidgets.QComboBox):
    """Editable list of the cycle types of the catalogue ('SPS.SHiP', ...), with completion."""

    def __init__(self, keys: list, current: str = ''):
        super().__init__()
        self.setEditable(True)
        self.addItems(keys)
        self.setCurrentText(current)
        self.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        self.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer().setCompletionMode(QtWidgets.QCompleter.CompletionMode.PopupCompletion)
        self.setMinimumContentsLength(16)


class CountsEditor(QtWidgets.QWidget):
    """
    Table of cycle types with a count ({'SPS.AWAKE': 2}) or a range ({'SPS.SHiP': (0, 12)}).
    ranges=False: columns cycle | count;  ranges=True: columns cycle | min | max.
    """

    def __init__(self, keys: list, on_change: Callable[[], None], ranges: bool = False, add_text: str = 'Add cycle'):
        super().__init__()
        self.keys = keys
        self.ranges = ranges
        self.on_change = on_change
        self._filling = False
        self.table = QtWidgets.QTableWidget(0, 3 if ranges else 2)
        self.table.setHorizontalHeaderLabels(['Cycle', 'Min', 'Max'] if ranges else ['Cycle', 'Count'])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        add = QtWidgets.QPushButton(add_text)
        add.clicked.connect(self._add)
        remove = QtWidgets.QPushButton('Remove')
        remove.clicked.connect(self._remove)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch()
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    # ------------------------------------------------------------------ values
    def set_values(self, values: dict) -> None:
        self._filling = True
        self.table.setRowCount(0)
        for key, value in values.items():
            self._append(key, value)
        self._filling = False

    def values(self) -> dict:
        """{key: count} or {key: (min, max)}; rows without a cycle are left out."""
        result = {}
        for row in range(self.table.rowCount()):
            key = self.table.cellWidget(row, 0).currentText().strip()
            if not key:
                continue
            if self.ranges:
                result[key] = (self.table.cellWidget(row, 1).value(), self.table.cellWidget(row, 2).value())
            else:
                result[key] = self.table.cellWidget(row, 1).value()
        return result

    # ------------------------------------------------------------------ rows
    def _append(self, key: str, value) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        combo = CycleCombo(self.keys, key)
        combo.currentTextChanged.connect(self._changed)
        self.table.setCellWidget(row, 0, combo)
        numbers = list(value) if self.ranges else [value]
        for column, number in enumerate(numbers, start=1):
            box = spin(0, 99, number)
            box.valueChanged.connect(self._changed)
            self.table.setCellWidget(row, column, box)

    def _add(self) -> None:
        self._append('', (0, 1) if self.ranges else 1)
        self.table.setCurrentCell(self.table.rowCount() - 1, 0)
        self.table.cellWidget(self.table.rowCount() - 1, 0).setFocus()

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            self._changed()

    def _changed(self, *_) -> None:
        if not self._filling:
            self.on_change()


def note(text: str) -> QtWidgets.QLabel:
    """A short grey explanation under a title."""
    label = QtWidgets.QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet(f'color: {status_colour("info").name()};')
    return label


def section(title: str, explanation: str, widget: QtWidgets.QWidget) -> QtWidgets.QGroupBox:
    """A titled box: explanation, then the widget."""
    box = QtWidgets.QGroupBox(title)
    layout = QtWidgets.QVBoxLayout(box)
    if explanation:
        layout.addWidget(note(explanation))
    layout.addWidget(widget)
    return box


def combo(items: list, current: str = '', data: Optional[list] = None) -> QtWidgets.QComboBox:
    """A plain drop-down; data: values stored with the items (default: the texts)."""
    box = QtWidgets.QComboBox()
    for i, text in enumerate(items):
        box.addItem(text, data[i] if data else text)
    index = box.findData(current)
    box.setCurrentIndex(max(index, 0))
    return box


def bold_font(widget: QtWidgets.QWidget) -> QtGui.QFont:
    font = widget.font()
    font.setBold(True)
    return font
