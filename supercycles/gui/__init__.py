"""
Scenario viewer and editor: browse scenarios, build or modify them, save them and compare them.
A step-by-step guide is in GUI_WALKTHROUGH.md (same folder).

Run from the repository root:
    python -m supercycles.gui                        # last scenario shown (or the first of the package)
    python -m supercycles.gui run4_ship_ft9p6        # a given scenario of the package
    python -m supercycles.gui my_scenario.yaml       # a scenario file saved from the GUI

Locks
-----
Every scenario read from disk (scenarios package or YAML file) opens locked: nothing can change.
Ctrl+E (or the lock button) unlocks the scenario shown; new scenarios and duplicates (Ctrl+D) are
editable from the start. Files are only written by File > Save / Save as; the modules of the
scenarios package are never written (Save goes to Save as), and saving over a YAML file asks once.

Files
-----
    __init__.py        main(): start the GUI
    main_window.py     ScenarioViewer: builds the window, File menu, lock, remembered layout
    controller.py      ScenarioController + OpenScenario: open scenarios, selection, undo/redo, locks
    editing.py         ScenarioEditor: every edit, through ScenarioController.apply_edit()
    actions.py         ACTIONS: every command (menu, shortcut, toolbar) in one table; F1 sheet
    kpi.py             KPIS: the key numbers of the strip and of the comparison
    tables.py          COLUMNS (headers, units, formats) + DataTable (sortable, copy, CSV)
    grid.py            GridCanvas + GridInteractor: hover, select, drag, drop preview, keys
    edit_widgets.py    cycle palette (grouped, searchable) and the New scenario / supercycle dialogs
    common.py          constants, colours, Qt 5/6 names, message bar
    panels/            one file per view (see panels/__init__.py)

Qt is imported through matplotlib, so any installed binding works (PyQt5, PyQt6, PySide6).
The GUI only displays and forwards edits: all numbers and all changes go through Supercycle and
Schedule (see their editing methods).
"""
import os
import sys

from matplotlib.backends.qt_compat import QtWidgets

from supercycles.gui.common import REPOSITORY
from supercycles.gui.main_window import ScenarioViewer


# ---------------------------------------------------------------------------
def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    # the scenarios package lives next to the supercycles package, in the repository root
    if REPOSITORY not in sys.path:
        sys.path.insert(0, REPOSITORY)
    import scenarios

    files = [a for a in argv if a.endswith(('.yaml', '.yml'))]
    names = [a for a in argv if a not in files]
    initial = names[0] if names else (os.path.splitext(os.path.basename(files[0]))[0] if files else None)

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    window = ScenarioViewer(scenarios.ALL, initial=initial, files=files)
    window.show()
    app.exec()
