"""UI smoke tests for AdvancedVertexEditorPlugin and VertexEditorDockWidget."""

import os
import sys
import unittest

from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsRectangle, QgsVectorLayer
from qgis.gui import QgsMapCanvas
from qgis.PyQt import QtCore, QtGui, QtWidgets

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
        iface._main_window.resize(900, 700)
        iface._main_window.show()
        dock.show()
        dock.set_active_layer(layer)

        # Default scope is Right-Clicked / Picked Feature with right-click hint visible
        self.assertEqual(dock.combo_scope.currentData(), dock.SCOPE_PICKED)
        self.assertEqual(dock.table_stack.currentIndex(), 0)
        self.assertIn("Right-click", dock.lbl_empty_hint.text())
        self.assertFalse(dock.btn_map_select.isEnabled())
        self.assertFalse(dock.btn_sel_expr.isEnabled())
        self.assertEqual(dock.btn_pick_feature.text(), "Feature Select")
        self.assertEqual(dock.btn_map_select.text(), "Vertex Select")
        self.assertFalse(dock.btn_pick_feature.icon().isNull())
        self.assertFalse(dock.btn_map_select.icon().isNull())
        self.assertEqual(dock.lbl_feature_count.text(), "0 features")
        self.assertEqual(dock.lbl_vertex_count.text(), "0/0 sel")

        # Switching to Selected Features loads the selected feature's vertices
        idx_sel = dock.combo_scope.findData(dock.SCOPE_SELECTED)
        dock.combo_scope.setCurrentIndex(idx_sel)
        self.assertEqual(dock.table_stack.currentIndex(), 1)
        self.assertEqual(dock._model.rowCount(), 3)
        self.assertTrue(dock.btn_map_select.isEnabled())
        self.assertTrue(dock.btn_sel_expr.isEnabled())
        self.assertEqual(dock.lbl_feature_count.text(), "1 feature")
        self.assertEqual(dock.lbl_vertex_count.text(), "0/3 sel")
        self.assertNotIn("palette(mid)", dock.lbl_feature_count.styleSheet())
        self.assertNotIn("palette(mid)", dock.lbl_vertex_count.styleSheet())
        self.assertEqual(len(dock._markers), 3)
        self.assertEqual(
            [m.color().getRgb()[:3] for m in dock._markers],
            [(220, 38, 38)] * 3,
        )
        # Decimal precision spinbox lives inside the Columns dropdown menu
        widget_actions = [a for a in dock._columns_menu.actions() if isinstance(a, QtWidgets.QWidgetAction)]
        self.assertTrue(any(dock.spin_precision.parent() is a.defaultWidget() for a in widget_actions))
        dock.spin_precision.setValue(2)
        self.assertEqual(dock._model._coord_precision, 2)
        dock.spin_precision.setValue(6)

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
        QtWidgets.QApplication.processEvents()
        self.assertIn("Updated", dock.lbl_status.text())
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
        marker_colors = sorted(m.color().getRgb()[:3] for m in dock._markers)
        self.assertEqual(marker_colors, [(29, 78, 216), (29, 78, 216), (220, 38, 38)])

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
        native_table.selectionModel().select(sel, QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect)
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

        # Box-select loads all intersecting features, and toggle removes one
        ok_box = dock._pick_features_in_map_rect(QgsRectangle(-5, -5, 105, 105), is_drag=True)
        self.assertTrue(ok_box)
        self.assertEqual(dock.lbl_feature_count.text(), "2 features")
        self.assertEqual(dock._model.rowCount(), 4)
        ok_toggle = dock._pick_features_in_map_rect(QgsRectangle(-1, 99, 11, 101), is_drag=True, toggle_mode=True)
        self.assertTrue(ok_toggle)
        self.assertEqual(dock.lbl_feature_count.text(), "1 feature")
        self.assertEqual(dock._model.rowCount(), 2)
        self.assertEqual([r.z for r in dock._model.records()], [1.0, 2.0])

        plugin.unload()
        iface._canvas.deleteLater()
        iface._main_window.deleteLater()
        QtWidgets.QApplication.processEvents()

    def test_translation_loading_and_ui_strings(self):
        import tempfile
        from unittest import mock

        from advanced_vertex_editor.qt_compat import ORIENT_HORIZONTAL
        from advanced_vertex_editor.vertex_calculator import apply_axis_updates
        from scripts.compile_qm import compile_ts_to_qm

        tmp_dir_ctx = tempfile.TemporaryDirectory()
        tmp_dir = tmp_dir_ctx.name
        i18n_dir = os.path.join(tmp_dir, "i18n")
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
            with mock.patch("advanced_vertex_editor.plugin.os.path.dirname", return_value=tmp_dir):
                plugin = classFactory(iface)
            plugin.initGui()

            self.assertEqual(plugin.action.text(), "Editor de Vertices Test")
            self.assertEqual(plugin.dock_widget.windowTitle(), "Panel de Vertices Test")
            self.assertEqual(plugin.dock_widget.btn_apply.text(), "Aplicar Cambios Test")
            self.assertEqual(
                plugin.dock_widget._model.headerData(VertexTableModel.COL_SLOPE_AHEAD, ORIENT_HORIZONTAL),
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
            tmp_dir_ctx.cleanup()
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

    def test_multi_round_box_pick_and_large_rubber_band_highlights(self):
        from advanced_vertex_editor.qt_compat import LEFT_BUTTON
        from advanced_vertex_editor.vertex_editor_dock import MAX_INDIVIDUAL_MARKERS

        iface = _DummyIface()
        plugin = classFactory(iface)
        plugin.initGui()

        layer = QgsVectorLayer("LineStringZ?crs=EPSG:3857", "multi_round", "memory")
        f1 = QgsFeature(layer.fields())
        f1.setGeometry(QgsGeometry.fromWkt("LineString Z (10 25 1, 50 25 2, 90 25 3)"))
        f2 = QgsFeature(layer.fields())
        f2.setGeometry(QgsGeometry.fromWkt("LineString Z (10 75 4, 50 75 5, 90 75 6)"))
        layer.dataProvider().addFeatures([f1, f2])

        dock = plugin.dock_widget
        iface._main_window.resize(900, 700)
        iface._main_window.setCentralWidget(iface._canvas)
        iface._main_window.show()
        iface._canvas.setExtent(QgsRectangle(0, 0, 100, 100))
        dock.show()
        dock.set_active_layer(layer)
        QtWidgets.QApplication.processEvents()

        def drag_on_canvas(pt1_map: QgsPointXY, pt2_map: QgsPointXY):
            tool = iface._canvas.mapTool()
            c1 = tool.toCanvasCoordinates(pt1_map)
            c2 = tool.toCanvasCoordinates(pt2_map)
            p1 = QtCore.QPoint(int(c1.x()), int(c1.y()))
            p2 = QtCore.QPoint(int(c2.x()), int(c2.y()))
            vp = iface._canvas.viewport()
            no_mod = QtCore.Qt.KeyboardModifier(0)
            no_btn = QtCore.Qt.MouseButton(0)
            QtWidgets.QApplication.sendEvent(
                vp,
                QtGui.QMouseEvent(
                    QtCore.QEvent.Type.MouseButtonPress,
                    QtCore.QPointF(p1),
                    QtCore.QPointF(vp.mapToGlobal(p1)),
                    LEFT_BUTTON,
                    LEFT_BUTTON,
                    no_mod,
                ),
            )
            QtWidgets.QApplication.sendEvent(
                vp,
                QtGui.QMouseEvent(
                    QtCore.QEvent.Type.MouseMove,
                    QtCore.QPointF(p2),
                    QtCore.QPointF(vp.mapToGlobal(p2)),
                    no_btn,
                    LEFT_BUTTON,
                    no_mod,
                ),
            )
            QtWidgets.QApplication.sendEvent(
                vp,
                QtGui.QMouseEvent(
                    QtCore.QEvent.Type.MouseButtonRelease,
                    QtCore.QPointF(p2),
                    QtCore.QPointF(vp.mapToGlobal(p2)),
                    LEFT_BUTTON,
                    no_btn,
                    no_mod,
                ),
            )
            QtWidgets.QApplication.processEvents()

        # Round 1: Pick f1, then Map Sel round 1 (vertex 0) and round 2 (vertex 2)
        dock.btn_pick_feature.setChecked(True)
        drag_on_canvas(QgsPointXY(5, 15), QgsPointXY(95, 35))
        self.assertEqual(dock.lbl_feature_count.text(), "1 feature")
        self.assertEqual([m.color().getRgb()[:3] for m in dock._markers], [(220, 38, 38)] * 3)

        dock.btn_map_select.setChecked(True)
        drag_on_canvas(QgsPointXY(5, 20), QgsPointXY(15, 30))
        self.assertEqual(dock._selected_row_indices(), [0])
        self.assertEqual(
            sorted(m.color().getRgb()[:3] for m in dock._markers),
            [(29, 78, 216), (220, 38, 38), (220, 38, 38)],
        )

        drag_on_canvas(QgsPointXY(85, 20), QgsPointXY(95, 30))
        self.assertEqual(dock._selected_row_indices(), [2])
        self.assertEqual(
            sorted(m.color().getRgb()[:3] for m in dock._markers),
            [(29, 78, 216), (220, 38, 38), (220, 38, 38)],
        )

        # Round 2: Pick f2, then Map Sel again
        dock.btn_pick_feature.setChecked(True)
        drag_on_canvas(QgsPointXY(5, 65), QgsPointXY(95, 85))
        self.assertEqual(dock.lbl_vertex_count.text(), "0/3 sel")
        dock.btn_map_select.setChecked(True)
        drag_on_canvas(QgsPointXY(45, 70), QgsPointXY(55, 80))
        self.assertEqual(dock._selected_row_indices(), [1])
        self.assertEqual(dock.lbl_vertex_count.text(), "1/3 sel")

        # Large feature (> MAX_INDIVIDUAL_MARKERS) uses QgsRubberBand and actually renders points
        big_pts = ", ".join(f"{10 + (i % 80)} {40 + (i // 80) * 2} 1" for i in range(MAX_INDIVIDUAL_MARKERS + 50))
        f_big = QgsFeature(layer.fields())
        f_big.setGeometry(QgsGeometry.fromWkt(f"LineString Z ({big_pts})"))
        layer.dataProvider().addFeatures([f_big])
        dock.combo_scope.setCurrentIndex(dock.combo_scope.findData(dock.SCOPE_ALL))
        dock.table.clearSelection()
        QtWidgets.QApplication.processEvents()
        self.assertEqual(len(dock._rubber_bands), 1)
        img = iface._canvas.grab().toImage()
        red_px = sum(
            1
            for y in range(img.height())
            for x in range(img.width())
            if img.pixelColor(x, y).red() > 180 and img.pixelColor(x, y).blue() < 80
        )
        self.assertGreater(red_px, 0)

        plugin.unload()
        iface._canvas.deleteLater()
        iface._main_window.deleteLater()
        QtWidgets.QApplication.processEvents()

    def test_select_vertices_by_expression_modes(self):
        iface = _DummyIface()
        plugin = classFactory(iface)
        plugin.initGui()

        layer = QgsVectorLayer("LineStringZ?crs=EPSG:3857&field=tag:string", "expr_sel", "memory")
        f1 = QgsFeature(layer.fields())
        f1.setGeometry(QgsGeometry.fromWkt("LineString Z (0 0 -2, 10 0 5, 20 0 -1)"))
        f1.setAttributes(["A"])
        f2 = QgsFeature(layer.fields())
        f2.setGeometry(QgsGeometry.fromWkt("LineString Z (0 10 10, 10 10 20)"))
        f2.setAttributes(["B"])
        layer.dataProvider().addFeatures([f1, f2])

        dock = plugin.dock_widget
        iface._main_window.resize(900, 700)
        iface._main_window.show()
        dock.show()
        dock.set_active_layer(layer)
        dock.combo_scope.setCurrentIndex(dock.combo_scope.findData(dock.SCOPE_ALL))

        ok, _ = dock.select_vertices_by_expression("@vertex_z < 0", mode="replace")
        self.assertTrue(ok)
        self.assertEqual(dock._selected_row_indices(), [0, 2])

        ok_add, _ = dock.select_vertices_by_expression("\"tag\" = 'B'", mode="add")
        self.assertTrue(ok_add)
        self.assertEqual(dock._selected_row_indices(), [0, 2, 3, 4])

        ok_rem, _ = dock.select_vertices_by_expression("@vertex_index = 0", mode="remove")
        self.assertTrue(ok_rem)
        self.assertEqual(dock._selected_row_indices(), [2, 4])

        ok_int, _ = dock.select_vertices_by_expression("@vertex_z > 0", mode="intersect")
        self.assertTrue(ok_int)
        self.assertEqual(dock._selected_row_indices(), [4])

        ok_bad, err_msg = dock.select_vertices_by_expression("(@vertex_z +", mode="replace")
        self.assertFalse(ok_bad)
        self.assertIn("Expression error", err_msg)
        self.assertEqual(dock._selected_row_indices(), [4])

        # Native QGIS expression builder dialog + dock + spinbox types
        from qgis.gui import QgsDockWidget, QgsExpressionBuilderDialog, QgsSpinBox

        self.assertIsInstance(dock, QgsDockWidget)
        self.assertIsInstance(dock.spin_precision, QgsSpinBox)
        expr_dlg, mode_combo = dock._build_select_by_expression_dialog()
        self.assertIsInstance(expr_dlg, QgsExpressionBuilderDialog)
        expr_dlg.setExpressionText("@vertex_z < 0")
        self.assertTrue(expr_dlg.expressionBuilder().isExpressionValid())
        self.assertEqual(mode_combo.count(), 4)
        expr_dlg.deleteLater()

        # Coincident vertices across features deduplicate so selected circles keep uniform size
        f3 = QgsFeature(layer.fields())
        f3.setGeometry(QgsGeometry.fromWkt("LineString Z (0 0 9, 10 0 9)"))
        f3.setAttributes(["C"])
        layer.dataProvider().addFeatures([f3])
        dock.refresh_vertices()
        dock.select_vertices_in_map_rect(QgsRectangle(-1, -1, 1, 1))
        self.assertEqual(dock._selected_row_indices(), [0, 5])
        # Unique coordinates: (0,0) [selected], (10,0), (20,0), (0,10), (10,10) -> 5 markers total
        self.assertEqual(len(dock._markers), 5)
        blue_markers = [m for m in dock._markers if m.color().getRgb()[:3] == (29, 78, 216)]
        red_markers = [m for m in dock._markers if m.color().getRgb()[:3] == (220, 38, 38)]
        self.assertEqual(len(blue_markers), 1)
        self.assertEqual(len(red_markers), 4)
        self.assertGreater(blue_markers[0].boundingRect().width(), red_markers[0].boundingRect().width())
        self.assertEqual(len({m.boundingRect().width() for m in red_markers}), 1)
        self.assertEqual(blue_markers[0].fillColor().alpha(), 0)

        # Selecting only one of the coincident (0, 0) vertices shows both blue and inner red hollow circles
        dock._select_table_rows([0])
        blue2 = [m for m in dock._markers if m.color().getRgb()[:3] == (29, 78, 216)]
        red2 = [m for m in dock._markers if m.color().getRgb()[:3] == (220, 38, 38)]
        self.assertEqual(len(blue2), 1)
        self.assertEqual(len(red2), 5)

        # Pending timers after unload should be safely ignored
        dock._schedule_refresh()
        plugin.unload()
        iface._canvas.deleteLater()
        iface._main_window.deleteLater()
        QtWidgets.QApplication.processEvents()


if __name__ == "__main__":
    unittest.main()
