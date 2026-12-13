"""
The open scenarios, grouped by origin (scenarios package, files, new). Click to show one;
right-click for compare / duplicate / lock / close. '*' marks unsaved changes.
"""
from matplotlib.backends.qt_compat import QtGui, QtWidgets

from supercycles.gui.common import Qt
from supercycles.gui.panels import Panel

GROUPS = {'module': 'Scenarios package', 'file': 'Files', 'new': 'New (not saved)'}
NAME_ROLE = Qt.ItemDataRole.UserRole


class ScenarioList(Panel):

    def __init__(self, controller, window):
        super().__init__(controller)
        self.window = window
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(8)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tree)
        self._filling = False
        self.tree.currentItemChanged.connect(self._clicked)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        controller.state_changed.connect(self.update_view)
        controller.current_changed.connect(self.update_view)

    def refresh(self) -> None:
        self._filling = True
        self.tree.clear()
        groups = {}
        current_item = None
        for name, entry in self.controller.open.items():
            source = 'module' if entry is None else entry.source
            if source not in groups:
                group = QtWidgets.QTreeWidgetItem([GROUPS[source], ''])
                group.setFlags(Qt.ItemFlag.ItemIsEnabled)
                font = group.font(0)
                font.setBold(True)
                group.setFont(0, font)
                groups[source] = group
            state = 'locked' if self.controller.is_locked(name) else 'editing'
            item = QtWidgets.QTreeWidgetItem([name + (' *' if self.controller.is_dirty(name) else ''), state])
            item.setData(0, NAME_ROLE, name)
            item.setToolTip(0, entry.origin if entry is not None else 'scenarios package')
            item.setForeground(1, QtGui.QBrush(QtGui.QColor('grey')))
            groups[source].addChild(item)
            if name == self.controller.current_name:
                current_item = item
        for source in GROUPS:                                  # always the same order of groups
            if source in groups:
                self.tree.addTopLevelItem(groups[source])
                groups[source].setExpanded(True)
        if current_item is not None:
            self.tree.setCurrentItem(current_item)
        self._filling = False

    def _clicked(self, item, previous=None) -> None:
        if self._filling or item is None:
            return
        name = item.data(0, NAME_ROLE)
        if name is not None and name != self.controller.current_name:
            self.controller.show(name)

    def _context_menu(self, position) -> None:
        item = self.tree.itemAt(position)
        name = item.data(0, NAME_ROLE) if item is not None else None
        if name is None:
            return
        menu = QtWidgets.QMenu(self)
        shown = self.controller.current_name
        if name != shown:
            menu.addAction(f'Compare with {shown}').triggered.connect(lambda: self.window.show_compare(shown, name))
        menu.addAction('Show').triggered.connect(lambda: self.controller.show(name))
        menu.addAction('Duplicate (editable copy)').triggered.connect(lambda: self._on(name, self.window.duplicate_scenario))
        locked = self.controller.is_locked(name)
        menu.addAction('Unlock (edit)' if locked else 'Lock').triggered.connect(
            lambda: self._on(name, lambda: self.window.toggle_lock(not locked)))
        menu.addAction('Close').triggered.connect(lambda: self._on(name, self.window.close_scenario))
        menu.exec(self.tree.viewport().mapToGlobal(position))

    def _on(self, name: str, action) -> None:
        """Show the scenario, then run the action of the window on it."""
        if name != self.controller.current_name:
            self.controller.show(name)
        action()
