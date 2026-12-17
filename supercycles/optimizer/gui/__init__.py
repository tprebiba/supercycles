"""
Scenario generator: write down what a new scenario must respect, generate it, compare it, hand it
over to the scenario viewer.

    python -m supercycles.optimizer.gui                         # the default presetting
    python -m supercycles.optimizer.gui no_awake                # a presetting by name (presettings/)
    python -m supercycles.optimizer.gui my_problem.yaml         # a problem file
    python -m supercycles.optimizer.gui --start run3            # a new problem from a scenario

Files
    window.py    GeneratorWindow: header, pages, checklist, background run, files
    pages.py     the editing pages: limits & beams, supercycles, targets, rules & fairness, freedom
    results.py   the Result page: key numbers against the reference, supercycles, plot
    summary.py   the checklist in words (no Qt)
    editors.py   small widgets: numbers, cycle pickers, tables of counts

The generator edits a Specification (supercycles/optimizer/specification.py, a YAML problem file)
and calls optimize(); it computes nothing itself. The scenario viewer (supercycles.gui) is not
modified: its widgets are reused, and the generated scenario opens in it. Needs OR-tools and one Qt
binding (PyQt5, PyQt6 or PySide6).
"""
import os
import sys

# Qt is imported in main() only, so that summary.py (the checklist, no Qt) can be used without it
REPOSITORY = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if REPOSITORY not in sys.path:              # the scenarios package is in the repository root
        sys.path.insert(0, REPOSITORY)
    from matplotlib.backends.qt_compat import QtWidgets
    from supercycles.optimizer.gui.window import GeneratorWindow
    from supercycles.optimizer.specification import DEFAULT_PRESETTING, Specification, presets

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    examples = presets()
    if '--start' in argv:                       # a new problem from a scenario
        start = argv[argv.index('--start') + 1]
        spec = Specification.from_scenario(start, choices={'SPS.SFTLONG': (0, 3), 'SPS.SHiP': (0, 12)},
                                           keep_length=True)
        window = GeneratorWindow(spec)
        window.dirty = True
    else:
        names = [a for a in argv if not a.startswith('-')]
        path = names[0] if names else DEFAULT_PRESETTING
        path = examples.get(path, path)           # a presetting by name
        window = GeneratorWindow(Specification.load(path), path=os.path.abspath(path))
    window.show()
    app.exec()
