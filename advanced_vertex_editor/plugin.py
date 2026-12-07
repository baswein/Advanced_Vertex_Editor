# -*- coding: utf-8 -*-
"""Main QGIS plugin class for Advanced Vertex Editor."""

import os

from qgis.PyQt import QtGui

from .qt_compat import DOCK_RIGHT, QAction
from .vertex_editor_dock import VertexEditorDockWidget


class AdvancedVertexEditorPlugin:
    """QGIS plugin providing a companion Vertex Editor with bulk edit & field calculations."""

    MENU_NAME = "&Advanced Vertex Editor"

    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.action = None
        self.dock_widget = None

    def initGui(self):
        icon_path = os.path.join(self.plugin_dir, "icon.svg")
        icon = QtGui.QIcon(icon_path)

        self.action = QAction(icon, "Advanced Vertex Editor", self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.setToolTip(
            "Open Advanced Vertex Editor panel for bulk vertex editing and field calculations"
        )
        self.action.toggled.connect(self._on_action_toggled)

        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToVectorMenu(self.MENU_NAME, self.action)

        self.dock_widget = VertexEditorDockWidget(self.iface, self.iface.mainWindow())
        self.dock_widget.visibilityChanged.connect(self._on_dock_visibility_changed)
        self.iface.addDockWidget(DOCK_RIGHT, self.dock_widget)
        self.dock_widget.hide()

    def unload(self):
        if self.dock_widget is not None:
            self.dock_widget.cleanup()
            self.iface.removeDockWidget(self.dock_widget)
            self.dock_widget.deleteLater()
            self.dock_widget = None

        if self.action is not None:
            self.iface.removePluginVectorMenu(self.MENU_NAME, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action.deleteLater()
            self.action = None

    def _on_action_toggled(self, checked: bool):
        if self.dock_widget is not None:
            self.dock_widget.setVisible(checked)
            if checked:
                self.dock_widget.raise_()

    def _on_dock_visibility_changed(self, visible: bool):
        if self.action is not None and self.action.isChecked() != visible:
            self.action.blockSignals(True)
            self.action.setChecked(visible)
            self.action.blockSignals(False)
