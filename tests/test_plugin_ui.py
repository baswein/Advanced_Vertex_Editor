# -*- coding: utf-8 -*-
"""UI smoke tests for AdvancedVertexEditorPlugin and VertexEditorDockWidget."""

import os
import sys
import unittest

from qgis.PyQt import QtCore, QtGui, QtWidgets
from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsRectangle, QgsVectorLayer
from qgis.gui import QgsMapCanvas

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TESTS_DIR)
for p in (TESTS_DIR, REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from _qgis_env import ensure_qgis  # noqa: E402
from advanced_vertex_editor import classFactory  # noqa: E402
from advanced_vertex_editor.vertex_model import VertexTableModel  # noqa: E402


def setUpModule():
    ensure_qgis()


class _DummyIface:
    currentLayerChanged = None

    class _Signals(QtCore.QObject):
        currentLayerChanged = QtCore.pyqtSignal(object)

    def __init__(self):
        self._signals = self._Signals()
        self.currentLayerChanged = self._signals.currentLayerChanged
        self._main_window = QtWidgets.QMainWindow()
        self._canvas = QgsMapCanvas()
        self._active_layer = None

    def mainWindow(self):
        return self._main_window

    def mapCanvas(self):
        return self._canvas

    def activeLayer(self):
        return self._active_layer

    def addToolBarIcon(self, action):
        pass

    def removeToolBarIcon(self, action):
        pass

    def addPluginToVectorMenu(self, name, action):
        pass

    def removePluginVectorMenu(self, name, action):
        pass

    def addDockWidget(self, area, dock):
        self._main_window.addDockWidget(area, dock)

    def removeDockWidget(self, dock):
        self._main_window.removeDockWidget(dock)


class TestPluginUI(unittest.TestCase):
    def test_plugin_lifecycle_preview_and_apply(self):
        iface = _DummyIface()
        plugin = classFactory(iface)
        plugin.initGui()

        layer = QgsVectorLayer("LineStringZ?crs=EPSG:3857&field=dz:double", "test_line", "memory")
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt("LineString Z (0 0 10, 10 0 20, 20 0 30)"))
        f.setAttributes([2.5])
        layer.dataProvider().addFeatures([f])
        layer.selectAll()
        layer.startEditing()

        dock = plugin.dock_widget
        dock.show()
        dock.set_active_layer(layer)

        # Default scope is Right-Clicked / Picked Feature with right-click hint visible
        self.assertEqual(dock.combo_scope.currentData(), dock.SCOPE_PICKED)
        self.assertEqual(dock.table_stack.currentIndex(), 0)
        self.assertIn("Right-click", dock.lbl_empty_hint.text())
        self.assertFalse(dock.btn_map_select.isEnabled())
        self.assertEqual(dock.lbl_feature_count.text(), "0 features")
        self.assertEqual(dock.lbl_vertex_count.text(), "0/0 sel")

        # Switching to Selected Features loads the selected feature's vertices
        idx_sel = dock.combo_scope.findData(dock.SCOPE_SELECTED)
        dock.combo_scope.setCurrentIndex(idx_sel)
        self.assertEqual(dock.table_stack.currentIndex(), 1)
        self.assertEqual(dock._model.rowCount(), 3)
        self.assertTrue(dock.btn_map_select.isEnabled())
        self.assertEqual(dock.lbl_feature_count.text(), "1 feature")
        self.assertEqual(dock.lbl_vertex_count.text(), "0/3 sel")

        # Select all rows and preview Quick Edit (+5 on Z)
        dock.table.selectAll()
        dock.combo_axis.setCurrentText("Z")
        dock.tabs.setCurrentIndex(0)
        dock.spin_q_val1.setValue(5.0)
        idx_add = dock.combo_quick_op.findData("add")
        dock.combo_quick_op.setCurrentIndex(idx_add)
        dock._on_preview()
        self.assertEqual(len(dock._preview_results), 3)

        # Apply changes
        dock._on_apply()
        feat = next(layer.getFeatures())
        self.assertEqual([v.z() for v in feat.geometry().vertices()], [15.0, 25.0, 35.0])

        # Switch to Expression tab and evaluate field + vertex variable
        dock.tabs.setCurrentIndex(2)
        dock.expr_edit.setExpression('@vertex_z + "dz"')
        dock.combo_target_rows.setCurrentIndex(1)  # All listed rows
        dock._on_apply()
        feat2 = next(layer.getFeatures())
        self.assertEqual([v.z() for v in feat2.geometry().vertices()], [17.5, 27.5, 37.5])

        # Invert selection & clear preview
        dock._invert_selection()
        dock._clear_preview()

        # Map rectangle selection (selects vertex at (10, 0) -> row 1, then Shift+add (20, 0) -> row 2)
        dock.select_vertices_in_map_rect(QgsRectangle(9, -1, 11, 1))
        self.assertEqual(dock._selected_row_indices(), [1])
        dock.select_vertices_in_map_rect(QgsRectangle(19, -1, 21, 1), add_mode=True)
        self.assertEqual(dock._selected_row_indices(), [1, 2])
        self.assertEqual(dock.lbl_vertex_count.text(), "2/3 sel")

        # Collapsible Bulk Edit group box (QgsCollapsibleGroupBox) expands table and restores cleanly
        iface._main_window.resize(900, 700)
        iface._main_window.show()
        QtWidgets.QApplication.processEvents()
        expanded_h = dock.splitter.sizes()[1]
        self.assertGreater(expanded_h, 40)
        self.assertFalse(dock.bulk_group.isCollapsed())
        dock.bulk_group.setCollapsed(True)
        QtWidgets.QApplication.processEvents()
        self.assertTrue(dock.bulk_group.isCollapsed())
        self.assertLess(dock.splitter.sizes()[1], expanded_h)
        dock.bulk_group.setCollapsed(False)
        QtWidgets.QApplication.processEvents()
        self.assertFalse(dock.bulk_group.isCollapsed())
        self.assertGreater(dock.splitter.sizes()[1], 40)

        # Column visibility controls
        dock._reset_default_columns()
        self.assertTrue(dock.is_column_visible(VertexTableModel.COL_SLOPE_BEHIND))
        self.assertTrue(dock.is_column_visible(VertexTableModel.COL_SLOPE_AHEAD))
        dock.set_column_visible(VertexTableModel.COL_PART, False)
        self.assertFalse(dock.is_column_visible(VertexTableModel.COL_PART))
        dock._show_all_columns()
        self.assertTrue(dock.is_column_visible(VertexTableModel.COL_PART))
        dock._reset_default_columns()

        # Inline Slope Ahead edit + Bulk Slope Behind (%) edit
        dock.table.selectAll()
        dock._set_target_axis_key("Z")
        dock.tabs.setCurrentIndex(0)
        dock.combo_quick_op.setCurrentIndex(dock.combo_quick_op.findData("set"))
        dock.spin_q_val1.setValue(100.0)
        dock._on_apply()

        # Set Slope Behind (%) = 10% on rows 1 and 2 -> holds row 2 (100) fixed, chains back to [98, 99, 100]
        dock._select_table_rows([1, 2])
        dock._set_target_axis_key("SLOPE_BEHIND")
        dock.spin_q_val1.setValue(10.0)
        dock._on_apply()
        feat3 = next(layer.getFeatures())
        self.assertEqual([v.z() for v in feat3.geometry().vertices()], [98.0, 99.0, 100.0])

        # Set Slope Ahead (%) = 10% on all rows -> holds row 0 (98) fixed, chains forward to [98, 99, 100]
        # Reset Z=100 first, then apply +10% Slope Ahead -> [100, 101, 102]
        dock.table.selectAll()
        dock._set_target_axis_key("Z")
        dock.spin_q_val1.setValue(100.0)
        dock._on_apply()
        dock.table.selectAll()
        dock._set_target_axis_key("SLOPE_AHEAD")
        dock.spin_q_val1.setValue(10.0)
        dock._on_apply()
        feat4 = next(layer.getFeatures())
        self.assertEqual([v.z() for v in feat4.geometry().vertices()], [100.0, 101.0, 102.0])

        layer.rollBack()
        plugin.unload()
        iface._canvas.deleteLater()
        iface._main_window.deleteLater()
        QtWidgets.QApplication.processEvents()

    def test_native_vertex_editor_selection_sync(self):
        iface = _DummyIface()
        # Create a mock native QGIS "Vertex Editor" dock widget before initializing plugin
        native_dock = QtWidgets.QDockWidget("Vertex Editor", iface.mainWindow())
        native_dock.setObjectName("VertexEditor")
        native_table = QtWidgets.QTableView(native_dock)
        native_model = QtGui.QStandardItemModel(3, 3, native_table)
        native_model.setHorizontalHeaderLabels(["X", "Y", "Z"])
        for r, (x, y, z) in enumerate([(0.0, 0.0, 10.0), (10.0, 0.0, 20.0), (20.0, 0.0, 30.0)]):
            native_model.setItem(r, 0, QtGui.QStandardItem(str(x)))
            native_model.setItem(r, 1, QtGui.QStandardItem(str(y)))
            native_model.setItem(r, 2, QtGui.QStandardItem(str(z)))
        native_table.setModel(native_model)
        native_dock.setWidget(native_table)

        plugin = classFactory(iface)
        plugin.initGui()

        layer = QgsVectorLayer("LineStringZ?crs=EPSG:3857", "sync_line", "memory")
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt("LineString Z (0 0 10, 10 0 20, 20 0 30)"))
        layer.dataProvider().addFeatures([f])

        dock = plugin.dock_widget
        dock.show()
        # Note: intentionally NOT selecting features on the layer to test auto-loading
        dock.set_active_layer(layer)
        dock._attach_native_vertex_editor()
        self.assertEqual(dock._model.rowCount(), 0)

        # Simulate native Vertex Editor model reset (right-click feature, 0 rows selected yet)
        native_model.layoutChanged.emit()
        QtWidgets.QApplication.processEvents()
        self.assertEqual(dock._model.rowCount(), 3)
        self.assertEqual(dock.table_stack.currentIndex(), 1)

        # Simulate selecting rows 0 and 2 in QGIS's native Vertex Editor
        sel = QtCore.QItemSelection()
        sel.select(native_model.index(0, 0), native_model.index(0, 2))
        sel.select(native_model.index(2, 0), native_model.index(2, 2))
        native_table.selectionModel().select(
            sel, QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect
        )
        QtWidgets.QApplication.processEvents()

        self.assertEqual(dock._model.rowCount(), 3)
        self.assertEqual(dock._selected_row_indices(), [0, 2])

        plugin.unload()
        iface._canvas.deleteLater()
        iface._main_window.deleteLater()
        QtWidgets.QApplication.processEvents()

    def test_pick_feature_prefers_exact_intersecting_geometry(self):
        iface = _DummyIface()
        plugin = classFactory(iface)
        plugin.initGui()

        layer = QgsVectorLayer("LineStringZ?crs=EPSG:3857", "overlap_bbox", "memory")
        f1 = QgsFeature(layer.fields())
        f1.setGeometry(QgsGeometry.fromWkt("LineString Z (0 0 1, 100 100 2)"))
        f2 = QgsFeature(layer.fields())
        f2.setGeometry(QgsGeometry.fromWkt("LineString Z (0 100 10, 10 100 20)"))
        layer.dataProvider().addFeatures([f1, f2])
        feats = list(layer.getFeatures())
        fid2 = feats[1].id()

        dock = plugin.dock_widget
        dock.show()
        iface._canvas.resize(400, 400)
        iface._canvas.setExtent(QgsRectangle(-10, -10, 110, 110))
        dock.set_active_layer(layer)

        # (5, 100) lies inside f1's bounding box [0..100, 0..100], but directly on f2
        ok = dock._pick_feature_at_map_point(QgsPointXY(5.0, 100.0))
        self.assertTrue(ok)
        self.assertEqual(dock._picked_fid, fid2)
        self.assertEqual(dock._model.rowCount(), 2)
        self.assertEqual([r.z for r in dock._model.records()], [10.0, 20.0])

        plugin.unload()
        iface._canvas.deleteLater()
        iface._main_window.deleteLater()
        QtWidgets.QApplication.processEvents()

    def test_translation_loading_and_ui_strings(self):
        import tempfile
        from advanced_vertex_editor.qt_compat import ORIENT_HORIZONTAL
        from advanced_vertex_editor.vertex_calculator import apply_axis_updates
        from scripts.compile_qm import compile_ts_to_qm

        i18n_dir = os.path.join(REPO_ROOT, "advanced_vertex_editor", "i18n")
        os.makedirs(i18n_dir, exist_ok=True)
        qm_path = os.path.join(i18n_dir, "advanced_vertex_editor_zz_ZZ.qm")

        ts_xml = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE TS>
<TS version="2.1" language="zz_ZZ">
<context>
    <name>AdvancedVertexEditorPlugin</name>
    <message>
        <source>Advanced Vertex Editor</source>
        <translation>Editor de Vertices Test</translation>
    </message>
</context>
<context>
    <name>VertexEditorDockWidget</name>
    <message>
        <source>Advanced Vertex Editor</source>
        <translation>Panel de Vertices Test</translation>
    </message>
    <message>
        <source>Apply Changes</source>
        <translation>Aplicar Cambios Test</translation>
    </message>
</context>
<context>
    <name>VertexTableModel</name>
    <message>
        <source>Slope Ahead (%)</source>
        <translation>Pendiente Adelante (%)</translation>
    </message>
</context>
<context>
    <name>VertexCalculator</name>
    <message>
        <source>No valid active vector layer.</source>
        <translation>Sin capa vectorial activa.</translation>
    </message>
</context>
</TS>
"""
        settings = QtCore.QSettings()
        had_prev = settings.contains("locale/userLocale")
        prev_locale = settings.value("locale/userLocale")
        tmp_ts = None
        plugin = None
        iface = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".ts", encoding="utf-8", delete=False) as tf:
                tf.write(ts_xml)
                tmp_ts = tf.name
            compile_ts_to_qm(tmp_ts, qm_path)

            settings.setValue("locale/userLocale", "zz_ZZ")
            iface = _DummyIface()
            plugin = classFactory(iface)
            plugin.initGui()

            self.assertEqual(plugin.action.text(), "Editor de Vertices Test")
            self.assertEqual(plugin.dock_widget.windowTitle(), "Panel de Vertices Test")
            self.assertEqual(plugin.dock_widget.btn_apply.text(), "Aplicar Cambios Test")
            self.assertEqual(
                plugin.dock_widget._model.headerData(
                    VertexTableModel.COL_SLOPE_AHEAD, ORIENT_HORIZONTAL
                ),
                "Pendiente Adelante (%)",
            )
            ok, msg, _ = apply_axis_updates(None, [], {}, "Z")
            self.assertFalse(ok)
            self.assertEqual(msg, "Sin capa vectorial activa.")
        finally:
            if plugin is not None:
                plugin.unload()
            if iface is not None:
                iface._canvas.deleteLater()
                iface._main_window.deleteLater()
                QtWidgets.QApplication.processEvents()
            if tmp_ts and os.path.exists(tmp_ts):
                os.unlink(tmp_ts)
            if os.path.exists(qm_path):
                os.unlink(qm_path)
            if had_prev:
                settings.setValue("locale/userLocale", prev_locale)
            else:
                settings.remove("locale/userLocale")

    def test_curve_radius_column_auto_visibility_and_bulk_apply(self):
        iface = _DummyIface()
        plugin = classFactory(iface)
        plugin.initGui()

        layer = QgsVectorLayer("CircularStringZ?crs=EPSG:3857", "curve_ui", "memory")
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt("CircularString Z (-10 0 0, 0 10 5, 10 0 10)"))
        layer.dataProvider().addFeatures([f])
        layer.selectAll()
        layer.startEditing()

        dock = plugin.dock_widget
        dock._reset_default_columns()
        dock.show()
        dock.set_active_layer(layer)
        dock.combo_scope.setCurrentIndex(dock.combo_scope.findData(dock.SCOPE_SELECTED))

        self.assertTrue(dock.is_column_visible(VertexTableModel.COL_RADIUS))
        self.assertEqual(dock._model.rowCount(), 3)

        dock._set_target_axis_key("RADIUS")
        dock.tabs.setCurrentIndex(0)
        dock.combo_quick_op.setCurrentIndex(dock.combo_quick_op.findData("set"))
        dock.spin_q_val1.setValue(20.0)
        dock.combo_target_rows.setCurrentIndex(1)  # All listed rows
        dock._on_preview()
        self.assertIn(1, dock._preview_results)
        self.assertNotIn(0, dock._preview_results)

        dock._on_apply()
        self.assertAlmostEqual(dock._model.record_at(1).radius, 20.0, places=5)

        # Curve toolbar actions become visible on curved layers and enable when CurveVertex is selected
        self.assertFalse(dock.btn_flip_arc.isHidden())
        self.assertFalse(dock.btn_toggle_major_minor.isHidden())
        dock.table.clearSelection()
        self.assertFalse(dock.btn_flip_arc.isEnabled())
        dock._select_table_rows([1])
        self.assertTrue(dock.btn_flip_arc.isEnabled())
        self.assertTrue(dock.btn_toggle_major_minor.isEnabled())

        dock._on_flip_arc()
        self.assertLess(dock._model.record_at(1).y, 0.0)

        # After setting R=20, the arc is <180° (not a semicircle), so Major/Minor stays on the same side (y < 0)
        y_minor_neg = dock._model.record_at(1).y
        dock._select_table_rows([1])
        dock._on_toggle_major_minor()
        y_major_neg = dock._model.record_at(1).y
        self.assertLess(y_major_neg, y_minor_neg)
        self.assertAlmostEqual(dock._model.record_at(1).radius, 20.0, places=5)

        layer.rollBack()
        plugin.unload()
        iface._canvas.deleteLater()
        iface._main_window.deleteLater()
        QtWidgets.QApplication.processEvents()


if __name__ == "__main__":
    unittest.main()
