# -*- coding: utf-8 -*-
"""Main QGIS plugin class for Advanced Vertex Editor."""

import os

from qgis.PyQt import QtCore, QtGui

from .qt_compat import DOCK_RIGHT, QAction
from .vertex_editor_dock import VertexEditorDockWidget


class AdvancedVertexEditorPlugin:
    """QGIS plugin providing a companion Vertex Editor with bulk edit & field calculations."""

    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.translator = None
        self._install_translator()
        self.action = None
        self.dock_widget = None

    def tr(self, message: str) -> str:
        """Translate a string using Qt's translation system."""
        return QtCore.QCoreApplication.translate("AdvancedVertexEditorPlugin", message)

    def _install_translator(self):
        locale = QtCore.QSettings().value("locale/userLocale", "")
        if not locale:
            locale = QtCore.QLocale.system().name()
        locale_str = str(locale).strip()
        lang_code = locale_str.split("_")[0] if locale_str else ""
        i18n_dir = os.path.join(self.plugin_dir, "i18n")

        candidates = []
        for c in (locale_str, lang_code):
            if c and c not in candidates:
                candidates.append(c)

        for candidate in candidates:
            qm_path = os.path.join(i18n_dir, f"advanced_vertex_editor_{candidate}.qm")
            if os.path.exists(qm_path):
                translator = QtCore.QTranslator()
                if translator.load(qm_path):
                    QtCore.QCoreApplication.installTranslator(translator)
                    self.translator = translator
                    break

    def initGui(self):
        icon_path = os.path.join(self.plugin_dir, "icon.svg")
        icon = QtGui.QIcon(icon_path)

        title = self.tr("Advanced Vertex Editor")
        self._menu_name = self.tr("&Advanced Vertex Editor")
        self.action = QAction(icon, title, self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.setToolTip(
            self.tr("Open Advanced Vertex Editor panel for bulk vertex editing and field calculations")
        )
        self.action.toggled.connect(self._on_action_toggled)

        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToVectorMenu(self._menu_name, self.action)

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
            menu_name = getattr(self, "_menu_name", self.tr("&Advanced Vertex Editor"))
            self.iface.removePluginVectorMenu(menu_name, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action.deleteLater()
            self.action = None

        if self.translator is not None:
            QtCore.QCoreApplication.removeTranslator(self.translator)
            self.translator = None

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
