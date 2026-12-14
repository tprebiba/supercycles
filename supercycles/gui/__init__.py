"""
Scenario viewer and editor: look at scenarios, build or modify them, save them, compare them.

    python -m supercycles.gui                        # first scenario of the package
    python -m supercycles.gui run4_ship_ft9p6        # a scenario of the package
    python -m supercycles.gui my_scenario.yaml       # a scenario file saved from the GUI

Files
    editor.py    Editor: open scenarios, locks, undo / redo and every edit (no widgets)
    window.py    ScenarioViewer: the main window and its tabs
    grid.py      Grid: the supercycle plot with mouse and keyboard editing
    compare.py   ComparePanel: the Compare tab
    widgets.py   tables (with the values in bold per facility), key numbers, palette, dialogs

The GUI shows and forwards edits only: every number and every change goes through Supercycle and
Schedule. Qt comes through matplotlib, so any binding works (PyQt5, PyQt6, PySide6).
"""
import os
import sys

from matplotlib.backends.qt_compat import QtWidgets

from supercycles.gui.window import REPOSITORY, ScenarioViewer


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if REPOSITORY not in sys.path:              # the scenarios package is in the repository root
        sys.path.insert(0, REPOSITORY)
    import scenarios

    files = [a for a in argv if a.endswith(('.yaml', '.yml'))]
    names = [a for a in argv if a not in files]
    initial = names[0] if names else (os.path.splitext(os.path.basename(files[0]))[0] if files else None)

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    window = ScenarioViewer(scenarios.ALL, initial=initial, files=files)
    window.show()
    app.exec()
