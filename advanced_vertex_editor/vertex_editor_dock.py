# -*- coding: utf-8 -*-
"""Companion Vertex Editor dock panel with bulk edit and expression calculator."""

import math
from typing import Dict, List, Optional, Tuple

from qgis.PyQt import QtCore, QtGui, QtWidgets
from qgis.core import (
    QgsCoordinateTransform,
    QgsExpressionContext,
    QgsExpressionContextGenerator,
    QgsFeature,
    QgsFeatureRequest,
    QgsGeometry,
    QgsMapLayer,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.gui import (
    QgsDoubleSpinBox,
    QgsExpressionLineEdit,
    QgsMapTool,
    QgsMapToolEmitPoint,
    QgsRubberBand,
    QgsVertexMarker,
)

from .qt_compat import (
    ALIGN_CENTER,
    CTX_MENU_CUSTOM,
    CURSOR_CROSS,
    EDIT_DOUBLE_CLICK,
    EDIT_KEY_PRESSED,
    EVENT_MOUSE_RELEASE,
    EXTENDED_SELECTION,
    FRAME_NO_FRAME,
    LEFT_BUTTON,
    MOD_CTRL,
    MOD_SHIFT,
    MSG_NO,
    MSG_YES,
    ORIENT_HORIZONTAL,
    ORIENT_VERTICAL,
    PEN_DASH,
    QAction,
    RESIZE_INTERACTIVE,
    RIGHT_BUTTON,
    ROLE_DISPLAY,
    ROLE_EDIT,
    SEL_CLEAR_AND_SELECT,
    SELECT_ROWS,
    SIZE_EXPANDING,
    SIZE_FIXED,
    SIZE_PREFERRED,
    TOOLBUTTON_INSTANT_POPUP,
    qt_enum,
)
from .vertex_calculator import (
    OP_ADD,
    OP_CLAMP,
    OP_COPY,
    OP_MULTIPLY,
    OP_ROUND,
    OP_SET,
    VERTEX_VARIABLE_DESCRIPTIONS,
    apply_axis_updates,
    apply_slope_edit,
    build_expression_context,
    compute_chained_slope_updates,
    compute_expression_edit,
    compute_linear_interpolation,
    compute_quick_edit,
    delete_selected_vertices,
    insert_midpoint_vertices,
    reverse_ring_order,
)
from .vertex_model import VertexRecord, VertexTableModel, extract_vertices_from_features

MAX_ALL_FEATURES_VERTICES = 5000
MAX_INDIVIDUAL_MARKERS = 500

POINT_GEOMETRY = qt_enum(QgsWkbTypes, "GeometryType", "PointGeometry")
POLYGON_GEOMETRY = qt_enum(QgsWkbTypes, "GeometryType", "PolygonGeometry")
VECTOR_LAYER_TYPE = qt_enum(QgsMapLayer, "LayerType", "VectorLayer")
MARKER_CIRCLE = qt_enum(QgsVertexMarker, "IconType", "ICON_CIRCLE")


class _VertexExpressionContextGenerator(QgsExpressionContextGenerator):
    """Provides QGIS Expression Builder with layer fields and vertex variables."""

    def __init__(self, dock: "VertexEditorDockWidget"):
        super().__init__()
        self._dock = dock

    def createExpressionContext(self) -> QgsExpressionContext:
        layer = self._dock.active_layer()
        rec, feat = self._dock.sample_record_and_feature()
        return build_expression_context(layer=layer, rec=rec, feature=feat)


class _VertexBoxSelectMapTool(QgsMapTool):
    """Map tool allowing click or box-drag on canvas to select vertex rows in the table."""

    def __init__(self, canvas, dock: "VertexEditorDockWidget"):
        super().__init__(canvas)
        self._dock = dock
        self._start_pos: Optional[QtCore.QPoint] = None
        self._dragging = False
        self._rubber_band: Optional[QgsRubberBand] = None
        self.setCursor(CURSOR_CROSS)

    def _clear_band(self):
        if self._rubber_band is not None:
            try:
                self.canvas().scene().removeItem(self._rubber_band)
            except Exception:
                pass
            self._rubber_band = None

    def canvasPressEvent(self, event):
        if event.button() != LEFT_BUTTON:
            return
        self._start_pos = event.pos()
        self._dragging = False
        self._clear_band()
        rb = QgsRubberBand(self.canvas(), POLYGON_GEOMETRY)
        rb.setColor(QtGui.QColor(37, 99, 235, 180))
        rb.setFillColor(QtGui.QColor(59, 130, 246, 40))
        rb.setWidth(1)
        rb.setLineStyle(PEN_DASH)
        self._rubber_band = rb

    def canvasMoveEvent(self, event):
        if self._start_pos is None or self._rubber_band is None:
            return
        if not self._dragging and (event.pos() - self._start_pos).manhattanLength() > 4:
            self._dragging = True
        if self._dragging:
            p1 = self.toMapCoordinates(self._start_pos)
            p2 = self.toMapCoordinates(event.pos())
            rect = QgsRectangle(p1, p2)
            self._rubber_band.reset(POLYGON_GEOMETRY)
            self._rubber_band.addPoint(QgsPointXY(rect.xMinimum(), rect.yMinimum()), False)
            self._rubber_band.addPoint(QgsPointXY(rect.xMaximum(), rect.yMinimum()), False)
            self._rubber_band.addPoint(QgsPointXY(rect.xMaximum(), rect.yMaximum()), False)
            self._rubber_band.addPoint(QgsPointXY(rect.xMinimum(), rect.yMaximum()), False)
            self._rubber_band.addPoint(QgsPointXY(rect.xMinimum(), rect.yMinimum()), True)

    def canvasReleaseEvent(self, event):
        if event.button() != LEFT_BUTTON or self._start_pos is None:
            return
        end_pos = event.pos()
        if self._dragging:
            p1 = self.toMapCoordinates(self._start_pos)
            p2 = self.toMapCoordinates(end_pos)
            rect = QgsRectangle(p1, p2)
        else:
            pt = self.toMapCoordinates(end_pos)
            tol = self.canvas().mapUnitsPerPixel() * 10.0
            rect = QgsRectangle(pt.x() - tol, pt.y() - tol, pt.x() + tol, pt.y() + tol)

        self._start_pos = None
        self._dragging = False
        self._clear_band()

        mods = event.modifiers()
        add_mode = bool(mods & MOD_SHIFT)
        toggle_mode = bool(mods & MOD_CTRL)
        self._dock.select_vertices_in_map_rect(rect, add_mode=add_mode, toggle_mode=toggle_mode)

    def deactivate(self):
        self._start_pos = None
        self._dragging = False
        self._clear_band()
        super().deactivate()


class VertexEditorDockWidget(QtWidgets.QDockWidget):
    """Dockable companion Vertex Editor supporting bulk edits and field calculations."""

    SCOPE_SELECTED = "selected"
    SCOPE_PICKED = "picked"
    SCOPE_ALL = "all"

    def __init__(self, iface, parent=None):
        super().__init__("Advanced Vertex Editor", parent)
        self.setObjectName("AdvancedVertexEditorDock")
        self.setMinimumSize(320, 340)
        self.iface = iface
        self.canvas = iface.mapCanvas()

        self._layer: Optional[QgsVectorLayer] = None
        self._picked_fid: Optional[int] = None
        self._feature_map: Dict[int, QgsFeature] = {}
        self._preview_results: Dict[int, Tuple[str, Optional[float], Optional[str]]] = {}
        self._preview_axis: Optional[str] = None
        self._refresh_pending = False

        self._markers: List[QgsVertexMarker] = []
        self._rubber_band: Optional[QgsRubberBand] = None
        self._pick_tool: Optional[QgsMapToolEmitPoint] = None
        self._box_select_tool: Optional[_VertexBoxSelectMapTool] = None
        self._prev_map_tool = None

        self._native_table: Optional[QtWidgets.QTableView] = None
        self._native_model: Optional[QtCore.QAbstractItemModel] = None
        self._native_sel_model: Optional[QtCore.QItemSelectionModel] = None
        self._syncing_from_native = False
        self._saved_calc_height = 240
        self._col_visibility: Dict[int, Optional[bool]] = self._load_column_preferences()
        self._col_actions: Dict[int, QAction] = {}

        self._model = VertexTableModel(self)
        self._expr_ctx_generator = _VertexExpressionContextGenerator(self)

        self._build_ui()
        self._connect_signals()
        self.set_active_layer(self.iface.activeLayer())
        if self.canvas is not None and self.canvas.viewport() is not None:
            self.canvas.viewport().installEventFilter(self)
        QtCore.QTimer.singleShot(250, self._attach_native_vertex_editor)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        container = QtWidgets.QWidget(self)
        root = QtWidgets.QVBoxLayout(container)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(5)

        # --- Layer & source header ---
        header_box = QtWidgets.QGroupBox("Source Layer & Features", container)
        header_layout = QtWidgets.QGridLayout(header_box)
        header_layout.setContentsMargins(6, 4, 6, 6)
        header_layout.setSpacing(4)

        self.lbl_layer = QtWidgets.QLabel("No vector layer active")
        self.lbl_layer.setWordWrap(False)
        font = self.lbl_layer.font()
        font.setBold(True)
        self.lbl_layer.setFont(font)

        self.btn_toggle_edit = QtWidgets.QPushButton("Edit")
        self.btn_toggle_edit.setCheckable(True)
        self.btn_toggle_edit.setFixedWidth(64)
        self.btn_toggle_edit.setToolTip("Toggle editing on the active vector layer")

        self.combo_scope = QtWidgets.QComboBox()
        self.combo_scope.addItem("Right-Clicked / Picked Feature", self.SCOPE_PICKED)
        self.combo_scope.addItem("Selected Features", self.SCOPE_SELECTED)
        self.combo_scope.addItem(f"All Features (max {MAX_ALL_FEATURES_VERTICES} verts)", self.SCOPE_ALL)

        self.btn_pick_feature = QtWidgets.QPushButton("Pick")
        self.btn_pick_feature.setCheckable(True)
        self.btn_pick_feature.setFixedWidth(56)
        self.btn_pick_feature.setToolTip(
            "Click or right-click a feature on the map canvas to load its vertices"
        )

        self.btn_refresh = QtWidgets.QPushButton("Refresh")
        self.btn_refresh.setFixedWidth(68)

        self.spin_precision = QtWidgets.QSpinBox()
        self.spin_precision.setRange(0, 10)
        self.spin_precision.setValue(6)
        self.spin_precision.setPrefix("Dec: ")
        self.spin_precision.setFixedWidth(78)
        self.spin_precision.setToolTip("Coordinate display decimal places")

        header_layout.addWidget(self.lbl_layer, 0, 0, 1, 2)
        header_layout.addWidget(self.btn_toggle_edit, 0, 2)
        header_layout.addWidget(self.spin_precision, 0, 3)

        header_layout.addWidget(self.combo_scope, 1, 0, 1, 2)
        header_layout.addWidget(self.btn_pick_feature, 1, 2)
        header_layout.addWidget(self.btn_refresh, 1, 3)

        root.addWidget(header_box)

        # --- Resizable Splitter between Table Pane and Calculator Pane ---
        self.splitter = QtWidgets.QSplitter(ORIENT_VERTICAL, container)
        self.splitter.setHandleWidth(6)
        self.splitter.setChildrenCollapsible(True)

        # Top pane: table toolbar + table + vertex actions
        top_pane = QtWidgets.QWidget(self.splitter)
        top_layout = QtWidgets.QVBoxLayout(top_pane)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(4)

        tbl_bar = QtWidgets.QHBoxLayout()
        tbl_bar.setSpacing(4)

        self.btn_map_select = QtWidgets.QPushButton("Map Sel")
        self.btn_map_select.setCheckable(True)
        self.btn_map_select.setToolTip(
            "Click or drag a box on the map to select vertex rows (Shift=add, Ctrl/Cmd=toggle)"
        )
        self.btn_sel_all = QtWidgets.QPushButton("All")
        self.btn_sel_all.setToolTip("Select all listed vertex rows")
        self.btn_sel_invert = QtWidgets.QPushButton("Invert")
        self.btn_sel_clear = QtWidgets.QPushButton("Clear")
        self.btn_zoom_sel = QtWidgets.QPushButton("Zoom")
        self.btn_zoom_sel.setToolTip("Pan/zoom map canvas to selected vertices")

        self.chk_sync_native = QtWidgets.QCheckBox("Sync")
        self.chk_sync_native.setChecked(True)
        self.chk_sync_native.setToolTip(
            "Sync row selection when vertices are selected in QGIS's native Vertex Editor / Vertex Tool"
        )

        self.btn_columns = QtWidgets.QToolButton()
        self.btn_columns.setText("Columns ▾")
        self.btn_columns.setPopupMode(TOOLBUTTON_INSTANT_POPUP)
        self.btn_columns.setToolTip("Choose which columns are visible in the vertex table")
        self._columns_menu = self._build_columns_menu()
        self.btn_columns.setMenu(self._columns_menu)

        for btn in (
            self.btn_map_select,
            self.btn_sel_all,
            self.btn_sel_invert,
            self.btn_sel_clear,
            self.btn_zoom_sel,
            self.btn_columns,
        ):
            btn.setSizePolicy(SIZE_PREFERRED, SIZE_FIXED)

        tbl_bar.addWidget(self.btn_map_select)
        tbl_bar.addWidget(self.btn_sel_all)
        tbl_bar.addWidget(self.btn_sel_invert)
        tbl_bar.addWidget(self.btn_sel_clear)
        tbl_bar.addWidget(self.btn_zoom_sel)
        tbl_bar.addStretch(1)
        tbl_bar.addWidget(self.chk_sync_native)
        tbl_bar.addWidget(self.btn_columns)
        top_layout.addLayout(tbl_bar)

        self.table = QtWidgets.QTableView(top_pane)
        self.table.setModel(self._model)
        self.table.setSelectionBehavior(SELECT_ROWS)
        self.table.setSelectionMode(EXTENDED_SELECTION)
        self.table.setEditTriggers(EDIT_DOUBLE_CLICK | EDIT_KEY_PRESSED)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(RESIZE_INTERACTIVE)
        header.setStretchLastSection(True)
        header.setContextMenuPolicy(CTX_MENU_CUSTOM)
        header.customContextMenuRequested.connect(self._on_header_context_menu)
        self.table.setSizePolicy(SIZE_EXPANDING, SIZE_EXPANDING)
        self.table.setMinimumHeight(110)

        col_widths = {
            VertexTableModel.COL_FID: 46,
            VertexTableModel.COL_PART: 40,
            VertexTableModel.COL_RING: 40,
            VertexTableModel.COL_VERTEX: 48,
            VertexTableModel.COL_X: 98,
            VertexTableModel.COL_Y: 98,
            VertexTableModel.COL_Z: 78,
            VertexTableModel.COL_M: 78,
            VertexTableModel.COL_SLOPE_BEHIND: 106,
            VertexTableModel.COL_SLOPE_AHEAD: 106,
            VertexTableModel.COL_DIST: 76,
            VertexTableModel.COL_PREVIEW: 92,
            VertexTableModel.COL_DELTA: 76,
        }
        for col, width in col_widths.items():
            self.table.setColumnWidth(col, width)

        self.table_stack = QtWidgets.QStackedWidget(top_pane)
        self.lbl_empty_hint = QtWidgets.QLabel(
            "Right-click on a feature to show its vertices\n"
            "(using QGIS's Vertex Tool or the Pick button above)."
        )
        self.lbl_empty_hint.setAlignment(ALIGN_CENTER)
        self.lbl_empty_hint.setWordWrap(True)
        self.lbl_empty_hint.setStyleSheet(
            "QLabel { color: #64748b; padding: 18px; font-size: 12px; "
            "border: 1px dashed #cbd5e1; border-radius: 4px; background: #f8fafc; }"
        )
        self.table_stack.addWidget(self.lbl_empty_hint)
        self.table_stack.addWidget(self.table)
        self.table_stack.setCurrentIndex(0)

        top_layout.addWidget(self.table_stack, stretch=1)

        geom_bar = QtWidgets.QHBoxLayout()
        geom_bar.setSpacing(4)
        self.btn_insert_mid = QtWidgets.QPushButton("+ Midpoint")
        self.btn_insert_mid.setToolTip("Insert midpoint vertex after each selected vertex")
        self.btn_delete_verts = QtWidgets.QPushButton("Delete")
        self.btn_delete_verts.setToolTip("Delete selected vertices (keeps valid minimum ring size)")
        self.btn_reverse_order = QtWidgets.QPushButton("Reverse")
        self.btn_reverse_order.setToolTip("Reverse vertex order of selected part(s)/ring(s)")

        self.btn_toggle_calc = QtWidgets.QPushButton("Hide Calc ▼")
        self.btn_toggle_calc.setCheckable(True)
        self.btn_toggle_calc.setToolTip("Collapse or expand the Bulk Edit & Calculator pane")

        geom_bar.addWidget(self.btn_insert_mid)
        geom_bar.addWidget(self.btn_delete_verts)
        geom_bar.addWidget(self.btn_reverse_order)
        geom_bar.addStretch(1)
        geom_bar.addWidget(self.btn_toggle_calc)
        top_layout.addLayout(geom_bar)

        # Bottom pane: Scrollable Bulk Edit & Calculator Panel so splitter can shrink/expand freely
        self.calc_scroll = QtWidgets.QScrollArea(self.splitter)
        self.calc_scroll.setWidgetResizable(True)
        self.calc_scroll.setFrameShape(FRAME_NO_FRAME)
        self.calc_scroll.setMinimumHeight(0)

        calc_box = QtWidgets.QGroupBox("Bulk Edit & Field Calculator", self.calc_scroll)
        calc_layout = QtWidgets.QVBoxLayout(calc_box)
        calc_layout.setContentsMargins(6, 6, 6, 6)
        calc_layout.setSpacing(6)

        target_row = QtWidgets.QHBoxLayout()
        target_row.addWidget(QtWidgets.QLabel("Target:"))
        self.combo_axis = QtWidgets.QComboBox()
        self.combo_axis.addItem("Z", "Z")
        self.combo_axis.addItem("M", "M")
        self.combo_axis.addItem("X", "X")
        self.combo_axis.addItem("Y", "Y")
        self.combo_axis.addItem("Slope Behind (%)", "SLOPE_BEHIND")
        self.combo_axis.addItem("Slope Ahead (%)", "SLOPE_AHEAD")
        self.combo_axis.setMinimumWidth(86)
        target_row.addWidget(self.combo_axis)

        target_row.addWidget(QtWidgets.QLabel("Apply to:"))
        self.combo_target_rows = QtWidgets.QComboBox()
        self.combo_target_rows.addItem("Selected rows", "selected")
        self.combo_target_rows.addItem("All listed rows", "all")
        target_row.addWidget(self.combo_target_rows, stretch=1)
        calc_layout.addLayout(target_row)

        self.lbl_2d_notice = QtWidgets.QLabel("")
        self.lbl_2d_notice.setStyleSheet("color: #b45309; font-size: 11px;")
        self.lbl_2d_notice.setWordWrap(True)
        self.lbl_2d_notice.setVisible(False)
        calc_layout.addWidget(self.lbl_2d_notice)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._build_quick_tab(), "Quick Edit")
        self.tabs.addTab(self._build_interpolate_tab(), "Interpolate")
        self.tabs.addTab(self._build_expression_tab(), "Expression")
        calc_layout.addWidget(self.tabs)

        action_row = QtWidgets.QHBoxLayout()
        self.btn_preview = QtWidgets.QPushButton("Preview")
        self.btn_clear_preview = QtWidgets.QPushButton("Clear")
        self.btn_apply = QtWidgets.QPushButton("Apply Changes")
        self.btn_apply.setStyleSheet(
            "QPushButton { font-weight: bold; background-color: #1d4ed8; color: white; padding: 5px 12px; border-radius: 4px; }"
            "QPushButton:disabled { background-color: #9ca3af; color: #f3f4f6; }"
        )
        action_row.addWidget(self.btn_preview)
        action_row.addWidget(self.btn_clear_preview)
        action_row.addStretch(1)
        action_row.addWidget(self.btn_apply)
        calc_layout.addLayout(action_row)

        self.calc_scroll.setWidget(calc_box)

        self.splitter.addWidget(top_pane)
        self.splitter.addWidget(self.calc_scroll)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, True)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([420, 230])

        root.addWidget(self.splitter, stretch=1)

        # --- Status bar ---
        self.lbl_status = QtWidgets.QLabel("Ready.")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color: #475569; font-size: 11px;")
        root.addWidget(self.lbl_status)

        self.setWidget(container)

    def _build_quick_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        layout = QtWidgets.QGridLayout(w)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)

        layout.addWidget(QtWidgets.QLabel("Operation:"), 0, 0)
        self.combo_quick_op = QtWidgets.QComboBox()
        self.combo_quick_op.addItem("Set value (=)", OP_SET)
        self.combo_quick_op.addItem("Add / Offset (+)", OP_ADD)
        self.combo_quick_op.addItem("Multiply (*)", OP_MULTIPLY)
        self.combo_quick_op.addItem("Round (decimals)", OP_ROUND)
        self.combo_quick_op.addItem("Clamp (min / max)", OP_CLAMP)
        self.combo_quick_op.addItem("Copy from axis", OP_COPY)
        layout.addWidget(self.combo_quick_op, 0, 1, 1, 2)

        self.lbl_q_val1 = QtWidgets.QLabel("Value:")
        self.spin_q_val1 = QgsDoubleSpinBox()
        self.spin_q_val1.setDecimals(6)
        self.spin_q_val1.setRange(-1e12, 1e12)
        self.spin_q_val1.setShowClearButton(False)

        self.lbl_q_val2 = QtWidgets.QLabel("Max:")
        self.spin_q_val2 = QgsDoubleSpinBox()
        self.spin_q_val2.setDecimals(6)
        self.spin_q_val2.setRange(-1e12, 1e12)
        self.spin_q_val2.setValue(100.0)
        self.spin_q_val2.setShowClearButton(False)

        self.combo_q_copy_src = QtWidgets.QComboBox()
        self.combo_q_copy_src.addItems(["X", "Y", "Z", "M"])
        self.combo_q_copy_src.setCurrentText("Z")

        layout.addWidget(self.lbl_q_val1, 1, 0)
        layout.addWidget(self.spin_q_val1, 1, 1, 1, 2)
        layout.addWidget(self.combo_q_copy_src, 1, 1, 1, 2)

        layout.addWidget(self.lbl_q_val2, 2, 0)
        layout.addWidget(self.spin_q_val2, 2, 1, 1, 2)

        self.chk_treat_missing_zero = QtWidgets.QCheckBox("Treat missing Z/M as 0")
        self.chk_treat_missing_zero.setChecked(True)
        layout.addWidget(self.chk_treat_missing_zero, 3, 0, 1, 3)

        self._update_quick_ui()
        return w

    def _build_interpolate_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        layout = QtWidgets.QGridLayout(w)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)

        layout.addWidget(QtWidgets.QLabel("Method:"), 0, 0)
        self.combo_interp_mode = QtWidgets.QComboBox()
        self.combo_interp_mode.addItem("By Distance Along Geometry", "distance")
        self.combo_interp_mode.addItem("By Vertex Index (Uniform)", "index")
        layout.addWidget(self.combo_interp_mode, 0, 1, 1, 3)

        self.chk_interp_endpoints = QtWidgets.QCheckBox("Use first & last selected vertex values")
        self.chk_interp_endpoints.setChecked(True)
        layout.addWidget(self.chk_interp_endpoints, 1, 0, 1, 4)

        layout.addWidget(QtWidgets.QLabel("Start:"), 2, 0)
        self.spin_interp_start = QgsDoubleSpinBox()
        self.spin_interp_start.setDecimals(6)
        self.spin_interp_start.setRange(-1e12, 1e12)
        self.spin_interp_start.setShowClearButton(False)
        layout.addWidget(self.spin_interp_start, 2, 1)

        layout.addWidget(QtWidgets.QLabel("End:"), 2, 2)
        self.spin_interp_end = QgsDoubleSpinBox()
        self.spin_interp_end.setDecimals(6)
        self.spin_interp_end.setRange(-1e12, 1e12)
        self.spin_interp_end.setValue(10.0)
        self.spin_interp_end.setShowClearButton(False)
        layout.addWidget(self.spin_interp_end, 2, 3)

        self.chk_interp_per_part = QtWidgets.QCheckBox("Interpolate each feature / part / ring separately")
        layout.addWidget(self.chk_interp_per_part, 3, 0, 1, 4)

        self._update_interp_ui()
        return w

    def _build_expression_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(w)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)

        preset_row = QtWidgets.QHBoxLayout()
        preset_row.addWidget(QtWidgets.QLabel("Preset:"))
        self.combo_expr_preset = QtWidgets.QComboBox()
        self.combo_expr_preset.addItem("-- Choose preset or enter below --", "")
        self.combo_expr_preset.addItem("Offset Z (+1.0)", "coalesce(@vertex_z, 0) + 1.0")
        self.combo_expr_preset.addItem("Slope by distance (2%)", "0 + @distance_from_start * 0.02")
        self.combo_expr_preset.addItem("Set M = distance from start", "@distance_from_start")
        self.combo_expr_preset.addItem("Set Z = progress (0..100)", "@progress * 100")
        self.combo_expr_preset.addItem("Round current Z (2 decimals)", "round(@vertex_z, 2)")
        self.combo_expr_preset.addItem(
            "Sample raster DEM at vertex",
            "raster_value('DEM', 1, make_point(@vertex_x, @vertex_y))",
        )
        preset_row.addWidget(self.combo_expr_preset, stretch=1)
        layout.addLayout(preset_row)

        self.expr_edit = QgsExpressionLineEdit()
        self.expr_edit.setExpressionDialogTitle("Vertex Expression Calculator")
        self.expr_edit.registerExpressionContextGenerator(self._expr_ctx_generator)
        self.expr_edit.setExpression("coalesce(@vertex_z, 0) + 1.0")
        layout.addWidget(self.expr_edit)

        var_names = ", ".join(f"@{name}" for name, _ in VERTEX_VARIABLE_DESCRIPTIONS[:8])
        self.lbl_expr_vars = QtWidgets.QLabel(
            f"Vertex vars: {var_names}, @distance_from_start, @total_length, @progress (click ε for all)"
        )
        self.lbl_expr_vars.setWordWrap(True)
        self.lbl_expr_vars.setStyleSheet("color: #64748b; font-size: 11px;")
        layout.addWidget(self.lbl_expr_vars)

        return w

    # ------------------------------------------------------------------
    # Signal wiring
    # ------------------------------------------------------------------
    def _connect_signals(self):
        self.iface.currentLayerChanged.connect(self.set_active_layer)
        self.canvas.mapToolSet.connect(self._on_canvas_map_tool_changed)
        self.visibilityChanged.connect(self._on_visibility_changed)

        self.btn_toggle_edit.clicked.connect(self._on_toggle_editing)
        self.combo_scope.currentIndexChanged.connect(self._on_scope_changed)
        self.btn_pick_feature.toggled.connect(self._on_pick_toggled)
        self.btn_map_select.toggled.connect(self._on_map_select_toggled)
        self.btn_refresh.clicked.connect(self.refresh_vertices)
        self.spin_precision.valueChanged.connect(self._model.set_precision)

        self.btn_sel_all.clicked.connect(self.table.selectAll)
        self.btn_sel_invert.clicked.connect(self._invert_selection)
        self.btn_sel_clear.clicked.connect(self.table.clearSelection)
        self.btn_zoom_sel.clicked.connect(self._zoom_to_selected)
        self.chk_sync_native.toggled.connect(self._on_sync_native_toggled)

        self.table.selectionModel().selectionChanged.connect(self._on_table_selection_changed)
        self._model.inlineEditRequested.connect(self._on_inline_edit)
        self._model.slopeEditRequested.connect(self._on_slope_inline_edit)

        self.btn_insert_mid.clicked.connect(self._on_insert_midpoint)
        self.btn_delete_verts.clicked.connect(self._on_delete_vertices)
        self.btn_reverse_order.clicked.connect(self._on_reverse_order)
        self.btn_toggle_calc.toggled.connect(self._on_toggle_calc_pane)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)

        self.combo_axis.currentIndexChanged.connect(self._on_axis_changed)
        self.combo_quick_op.currentIndexChanged.connect(self._update_quick_ui)
        self.chk_interp_endpoints.toggled.connect(self._update_interp_ui)
        self.combo_expr_preset.currentIndexChanged.connect(self._on_expr_preset_selected)

        self.btn_preview.clicked.connect(self._on_preview)
        self.btn_clear_preview.clicked.connect(self._clear_preview)
        self.btn_apply.clicked.connect(self._on_apply)

    # ------------------------------------------------------------------
    # Splitter / Calculator collapse toggle
    # ------------------------------------------------------------------
    def _on_toggle_calc_pane(self, collapsed: bool):
        sizes = self.splitter.sizes()
        total = sum(sizes)
        if collapsed:
            if len(sizes) == 2 and sizes[1] > 20:
                self._saved_calc_height = sizes[1]
            self.splitter.setSizes([max(100, total), 0])
            self.btn_toggle_calc.setText("Show Calc ▲")
        else:
            restore_h = max(160, min(self._saved_calc_height, max(200, total // 2)))
            self.splitter.setSizes([max(120, total - restore_h), restore_h])
            self.btn_toggle_calc.setText("Hide Calc ▼")

    def _on_splitter_moved(self, pos: int, index: int):
        sizes = self.splitter.sizes()
        if len(sizes) == 2:
            is_collapsed = sizes[1] == 0
            if self.btn_toggle_calc.isChecked() != is_collapsed:
                self.btn_toggle_calc.blockSignals(True)
                self.btn_toggle_calc.setChecked(is_collapsed)
                self.btn_toggle_calc.setText("Show Calc ▲" if is_collapsed else "Hide Calc ▼")
                self.btn_toggle_calc.blockSignals(False)

    # ------------------------------------------------------------------
    # Native QGIS Vertex Editor synchronization
    # ------------------------------------------------------------------
    def _find_native_vertex_editor_table(self) -> Optional[QtWidgets.QTableView]:
        mw = self.iface.mainWindow() if self.iface is not None else None
        if mw is None:
            return None
        for dock in mw.findChildren(QtWidgets.QDockWidget):
            if dock is self:
                continue
            cls_name = dock.metaObject().className() if dock.metaObject() else ""
            obj_name = dock.objectName() or ""
            title = (dock.windowTitle() or "").lower()
            if (
                "vertexeditor" in cls_name.lower()
                or "vertexeditor" in obj_name.lower()
                or "vertex editor" in title
            ):
                tbl = dock.findChild(QtWidgets.QTableView)
                if tbl is not None:
                    return tbl
        return None

    def _disconnect_native_vertex_editor(self):
        if self._native_sel_model is not None:
            try:
                self._native_sel_model.selectionChanged.disconnect(self._on_native_selection_changed)
            except (TypeError, RuntimeError):
                pass
            self._native_sel_model = None
        if self._native_model is not None:
            for sig, slot in (
                (self._native_model.modelReset, self._schedule_native_model_sync),
                (self._native_model.rowsInserted, self._schedule_native_model_sync),
                (self._native_model.layoutChanged, self._schedule_native_model_sync),
            ):
                try:
                    sig.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass
            self._native_model = None
        if self._native_table is not None:
            try:
                self._native_table.destroyed.disconnect(self._on_native_table_destroyed)
            except (TypeError, RuntimeError):
                pass
            self._native_table = None

    def _on_native_table_destroyed(self, *args):
        self._native_table = None
        self._native_model = None
        self._native_sel_model = None

    def _attach_native_vertex_editor(self):
        tbl = self._find_native_vertex_editor_table()
        if tbl is None:
            return
        model = tbl.model()
        sel_model = tbl.selectionModel()
        if tbl is self._native_table and model is self._native_model and sel_model is self._native_sel_model:
            return
        self._disconnect_native_vertex_editor()
        self._native_table = tbl
        self._native_model = model
        self._native_sel_model = sel_model
        tbl.destroyed.connect(self._on_native_table_destroyed)
        if model is not None:
            model.modelReset.connect(self._schedule_native_model_sync)
            model.rowsInserted.connect(self._schedule_native_model_sync)
            model.layoutChanged.connect(self._schedule_native_model_sync)
        if sel_model is not None:
            sel_model.selectionChanged.connect(self._on_native_selection_changed)
            if sel_model.hasSelection() and self.chk_sync_native.isChecked():
                self._on_native_selection_changed()

    def _is_native_vertex_tool(self, tool) -> bool:
        if tool is None or tool is self._pick_tool or tool is self._box_select_tool:
            return False
        tool_name = ""
        try:
            tool_name = (tool.toolName() or "").lower()
        except Exception:
            pass
        cls_name = ""
        try:
            if tool.metaObject() is not None:
                cls_name = (tool.metaObject().className() or "").lower()
        except Exception:
            pass
        return "vertex" in tool_name or "vertex" in cls_name or "node" in cls_name

    def eventFilter(self, obj, event):
        if (
            self.canvas is not None
            and obj is self.canvas.viewport()
            and event.type() == EVENT_MOUSE_RELEASE
            and self.chk_sync_native.isChecked()
        ):
            QtCore.QTimer.singleShot(0, self._attach_native_vertex_editor)
            if event.button() == RIGHT_BUTTON and self._is_native_vertex_tool(self.canvas.mapTool()):
                pos = QtCore.QPoint(event.pos())
                QtCore.QTimer.singleShot(0, lambda p=pos: self._on_vertex_tool_right_click(p))
        return super().eventFilter(obj, event)

    def _schedule_native_model_sync(self, *args):
        if self.chk_sync_native.isChecked():
            QtCore.QTimer.singleShot(0, self._on_native_model_changed)

    def _on_native_model_changed(self):
        if self._syncing_from_native or not self.chk_sync_native.isChecked():
            return
        if self._native_table is None or self._layer is None:
            return
        model = self._native_table.model()
        if model is None or model.rowCount() == 0:
            return
        col_x, col_y = self._native_xy_columns(model)
        x0 = self._read_native_cell_float(model, 0, col_x)
        y0 = self._read_native_cell_float(model, 0, col_y)
        if x0 is None or y0 is None:
            return
        self._syncing_from_native = True
        try:
            self._try_autoload_feature_at(x0, y0)
        finally:
            self._syncing_from_native = False

    def _on_vertex_tool_right_click(self, viewport_pos: QtCore.QPoint):
        if self._layer is None or self.canvas is None or not self.chk_sync_native.isChecked():
            return
        # Prefer exact match from native Vertex Editor model if it already populated
        if self._native_table is not None and self._native_table.model() is not None:
            model = self._native_table.model()
            if model.rowCount() > 0:
                col_x, col_y = self._native_xy_columns(model)
                x0 = self._read_native_cell_float(model, 0, col_x)
                y0 = self._read_native_cell_float(model, 0, col_y)
                if x0 is not None and y0 is not None and self._try_autoload_feature_at(x0, y0):
                    return
        # Fallback when native Vertex Editor dock is closed: pick feature directly at click point
        try:
            map_pt = self.canvas.getCoordinateTransform().toMapCoordinates(viewport_pos)
        except Exception:
            return
        self._pick_feature_at_map_point(map_pt, switch_to_picked=True)

    def _on_canvas_map_tool_changed(self, *args):
        self._attach_native_vertex_editor()

    def _on_sync_native_toggled(self, checked: bool):
        if checked:
            self._attach_native_vertex_editor()
            self._on_native_model_changed()
            self._on_native_selection_changed()

    @staticmethod
    def _native_xy_columns(model: QtCore.QAbstractItemModel) -> Tuple[int, int]:
        col_x, col_y = 0, 1
        col_count = model.columnCount()
        for c in range(col_count):
            hdr = str(model.headerData(c, ORIENT_HORIZONTAL, ROLE_DISPLAY) or "").strip().lower()
            if hdr == "x":
                col_x = c
            elif hdr == "y":
                col_y = c
        return col_x, col_y

    @staticmethod
    def _read_native_cell_float(model: QtCore.QAbstractItemModel, row: int, col: int) -> Optional[float]:
        for role in (ROLE_EDIT, ROLE_DISPLAY):
            val = model.data(model.index(row, col), role)
            if val is None:
                continue
            try:
                num = float(str(val).replace(",", "").strip())
                if not math.isnan(num) and not math.isinf(num):
                    return num
            except (TypeError, ValueError):
                continue
        return None

    def _on_native_selection_changed(self, *args):
        if self._syncing_from_native or not self.chk_sync_native.isChecked():
            return
        if self._native_table is None or self._native_sel_model is None or self._layer is None:
            return
        model = self._native_table.model()
        if model is None or model.rowCount() == 0:
            return

        selected_indexes = self._native_sel_model.selectedIndexes()
        native_rows = sorted({idx.row() for idx in selected_indexes})

        self._syncing_from_native = True
        try:
            if not native_rows:
                self.table.clearSelection()
                return

            col_x, col_y = self._native_xy_columns(model)
            native_coords: List[Tuple[int, float, float]] = []
            for r in native_rows:
                nx = self._read_native_cell_float(model, r, col_x)
                ny = self._read_native_cell_float(model, r, col_y)
                if nx is not None and ny is not None:
                    native_coords.append((r, nx, ny))

            if not native_coords:
                return

            if self._model.rowCount() == 0:
                _, x0, y0 = native_coords[0]
                self._try_autoload_feature_at(x0, y0)

            records = self._model.records()
            if not records:
                return

            matched_rows = self._match_native_coords_to_rows(records, native_coords)
            if not matched_rows and self.combo_scope.currentData() == self.SCOPE_SELECTED:
                _, x0, y0 = native_coords[0]
                if self._try_autoload_feature_at(x0, y0):
                    records = self._model.records()
                    matched_rows = self._match_native_coords_to_rows(records, native_coords)

            if matched_rows:
                self._select_table_rows(matched_rows, add_mode=False, toggle_mode=False)
                self._set_status(f"Synced {len(matched_rows)} vertex row(s) from QGIS Vertex Editor.")
        finally:
            self._syncing_from_native = False

    def _try_autoload_feature_at(self, x: float, y: float) -> bool:
        if self._layer is None:
            return False
        tol = max(1e-6, self.canvas.mapUnitsPerPixel() * 4.0) if self.canvas is not None else 1e-4
        rect = QgsRectangle(x - tol, y - tol, x + tol, y + tol)
        for feat in self._layer.getFeatures(QgsFeatureRequest().setFilterRect(rect)):
            geom = feat.geometry()
            if geom is None or geom.isNull():
                continue
            for v in geom.vertices():
                if math.isclose(v.x(), x, rel_tol=1e-7, abs_tol=1e-5) and math.isclose(
                    v.y(), y, rel_tol=1e-7, abs_tol=1e-5
                ):
                    if (
                        self._picked_fid == feat.id()
                        and self.combo_scope.currentData() == self.SCOPE_PICKED
                        and self._model.rowCount() > 0
                    ):
                        return True
                    self._picked_fid = feat.id()
                    idx_picked = self.combo_scope.findData(self.SCOPE_PICKED)
                    if idx_picked >= 0:
                        self.combo_scope.blockSignals(True)
                        self.combo_scope.setCurrentIndex(idx_picked)
                        self.combo_scope.blockSignals(False)
                    self.refresh_vertices()
                    return True
        return False

    @staticmethod
    def _match_native_coords_to_rows(
        records: List[VertexRecord],
        native_coords: List[Tuple[int, float, float]],
    ) -> List[int]:
        matched: List[int] = []
        used_rows = set()
        for native_r, nx, ny in native_coords:
            best_row = None
            best_score = None
            for row, rec in enumerate(records):
                if row in used_rows:
                    continue
                if math.isclose(rec.x, nx, rel_tol=1e-7, abs_tol=1e-5) and math.isclose(
                    rec.y, ny, rel_tol=1e-7, abs_tol=1e-5
                ):
                    idx_diff = abs(rec.global_index - native_r)
                    dist = math.hypot(rec.x - nx, rec.y - ny)
                    score = (idx_diff != 0, dist, idx_diff)
                    if best_score is None or score < best_score:
                        best_score = score
                        best_row = row
            if best_row is not None:
                used_rows.add(best_row)
                matched.append(best_row)
        return sorted(matched)

    def _select_table_rows(self, rows: List[int], add_mode: bool = False, toggle_mode: bool = False):
        sel_model = self.table.selectionModel()
        if sel_model is None:
            return
        existing = set(self._selected_row_indices())
        target = set(rows)
        if add_mode:
            final_rows = sorted(existing | target)
        elif toggle_mode:
            final_rows = sorted(existing ^ target)
        else:
            final_rows = sorted(target)

        new_sel = QtCore.QItemSelection()
        col_last = self._model.columnCount() - 1
        for row in final_rows:
            if 0 <= row < self._model.rowCount():
                new_sel.select(self._model.index(row, 0), self._model.index(row, col_last))
        sel_model.select(new_sel, SEL_CLEAR_AND_SELECT)

        if final_rows:
            self.table.scrollTo(self._model.index(final_rows[0], 0))

    # ------------------------------------------------------------------
    # Map vertex box/click selection tool
    # ------------------------------------------------------------------
    def _on_map_select_toggled(self, active: bool):
        if active:
            if self._layer is None:
                self.btn_map_select.setChecked(False)
                return
            if self.btn_pick_feature.isChecked():
                self.btn_pick_feature.setChecked(False)
            self._prev_map_tool = self.canvas.mapTool()
            if self._box_select_tool is None:
                self._box_select_tool = _VertexBoxSelectMapTool(self.canvas, self)
                self._box_select_tool.deactivated.connect(self._on_map_select_deactivated)
            self.canvas.setMapTool(self._box_select_tool)
            self._set_status("Click or drag a rectangle on the map to select vertex rows (Shift=add, Ctrl/Cmd=toggle).")
        else:
            if self._box_select_tool is not None and self.canvas.mapTool() is self._box_select_tool:
                if self._prev_map_tool is not None:
                    self.canvas.setMapTool(self._prev_map_tool)
                else:
                    self.canvas.unsetMapTool(self._box_select_tool)
            self._prev_map_tool = None

    def _on_map_select_deactivated(self):
        if self.btn_map_select.isChecked():
            self.btn_map_select.blockSignals(True)
            self.btn_map_select.setChecked(False)
            self.btn_map_select.blockSignals(False)

    def select_vertices_in_map_rect(
        self,
        map_rect: QgsRectangle,
        add_mode: bool = False,
        toggle_mode: bool = False,
    ):
        if self._layer is None or self._model.rowCount() == 0:
            self._set_status("Load feature vertices first before selecting on map.", warn=True)
            return

        layer_rect = map_rect
        xform = self._canvas_to_layer_xform()
        if xform is not None:
            try:
                layer_rect = xform.transformBoundingBox(map_rect)
            except Exception:
                pass

        matched = []
        for row, rec in enumerate(self._model.records()):
            if layer_rect.contains(QgsPointXY(rec.x, rec.y)):
                matched.append(row)

        self._select_table_rows(matched, add_mode=add_mode, toggle_mode=toggle_mode)
        self._set_status(f"Selected {len(self._selected_row_indices())} vertex row(s) from map.")

    # ------------------------------------------------------------------
    # Active layer & feature loading
    # ------------------------------------------------------------------
    def active_layer(self) -> Optional[QgsVectorLayer]:
        return self._layer

    def sample_record_and_feature(self) -> Tuple[Optional[VertexRecord], Optional[QgsFeature]]:
        rows = self._selected_row_indices()
        if rows:
            rec = self._model.record_at(rows[0])
            if rec is not None:
                return rec, self._feature_map.get(rec.fid)
        recs = self._model.records()
        if recs:
            rec = recs[0]
            return rec, self._feature_map.get(rec.fid)
        return None, None

    def set_active_layer(self, layer):
        if self._layer is layer:
            return
        self._disconnect_layer_signals()
        self._picked_fid = None
        if isinstance(layer, QgsVectorLayer) and layer.type() == VECTOR_LAYER_TYPE and layer.isValid():
            self._layer = layer
            self._connect_layer_signals(layer)
            self.expr_edit.setLayer(layer)
            wkb = layer.wkbType()
            if QgsWkbTypes.hasZ(wkb):
                self._set_target_axis_key("Z")
            elif QgsWkbTypes.hasM(wkb):
                self._set_target_axis_key("M")
            else:
                self._set_target_axis_key("X")
        else:
            self._layer = None
            self.expr_edit.setLayer(None)

        self._update_layer_ui_state()
        self.refresh_vertices()
        self._attach_native_vertex_editor()

    def _connect_layer_signals(self, layer: QgsVectorLayer):
        layer.selectionChanged.connect(self._schedule_refresh)
        layer.geometryChanged.connect(self._schedule_refresh)
        layer.editingStarted.connect(self._on_editing_state_changed)
        layer.editingStopped.connect(self._on_editing_state_changed)
        layer.committedGeometriesChanges.connect(self._schedule_refresh)
        layer.willBeDeleted.connect(self._on_layer_deleted)

    def _disconnect_layer_signals(self):
        if self._layer is None:
            return
        for sig, slot in (
            (self._layer.selectionChanged, self._schedule_refresh),
            (self._layer.geometryChanged, self._schedule_refresh),
            (self._layer.editingStarted, self._on_editing_state_changed),
            (self._layer.editingStopped, self._on_editing_state_changed),
            (self._layer.committedGeometriesChanges, self._schedule_refresh),
            (self._layer.willBeDeleted, self._on_layer_deleted),
        ):
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass

    def _on_layer_deleted(self):
        self._layer = None
        self._picked_fid = None
        self._update_layer_ui_state()
        self.refresh_vertices()

    def _on_editing_state_changed(self):
        self._update_layer_ui_state()
        self._schedule_refresh()

    def _schedule_refresh(self, *args):
        if self._refresh_pending:
            return
        self._refresh_pending = True
        QtCore.QTimer.singleShot(0, self._run_scheduled_refresh)

    def _run_scheduled_refresh(self):
        self._refresh_pending = False
        self.refresh_vertices()

    def _update_layer_ui_state(self):
        if self._layer is None:
            self.lbl_layer.setText("No vector layer active")
            self.btn_toggle_edit.setEnabled(False)
            self.btn_toggle_edit.setChecked(False)
            self.btn_pick_feature.setEnabled(False)
            self.btn_map_select.setEnabled(False)
            self._model.set_editable(False)
            self._update_action_buttons(False)
            self._update_2d_notice()
            return

        wkb_str = QgsWkbTypes.displayString(self._layer.wkbType())
        self.lbl_layer.setText(f"{self._layer.name()} ({wkb_str})")
        self.lbl_layer.setToolTip(f"{self._layer.name()} — {wkb_str}")
        editable = self._layer.isEditable()
        can_edit = self._layer.supportsEditing()
        self.btn_toggle_edit.setEnabled(can_edit)
        self.btn_toggle_edit.blockSignals(True)
        self.btn_toggle_edit.setChecked(editable)
        self.btn_toggle_edit.setText("Editing" if editable else "Edit")
        self.btn_toggle_edit.blockSignals(False)
        self.btn_pick_feature.setEnabled(True)
        self.btn_map_select.setEnabled(True)
        self._model.set_editable(editable)
        self._update_action_buttons(editable)
        self._update_2d_notice()

    def _update_action_buttons(self, editable: bool):
        has_rows = self._model.rowCount() > 0
        self.btn_apply.setEnabled(editable and has_rows)
        self.btn_preview.setEnabled(has_rows)
        self.btn_clear_preview.setEnabled(has_rows and bool(self._preview_results))
        self.btn_insert_mid.setEnabled(editable and has_rows)
        self.btn_delete_verts.setEnabled(editable and has_rows)
        self.btn_reverse_order.setEnabled(editable and has_rows)

    def _on_toggle_editing(self, checked: bool):
        if self._layer is None:
            return
        if checked and not self._layer.isEditable():
            if not self._layer.startEditing():
                self._set_status("Could not start editing on this layer.", error=True)
        elif not checked and self._layer.isEditable():
            if self._layer.isModified():
                reply = QtWidgets.QMessageBox.question(
                    self,
                    "Save Layer Edits",
                    f"Save pending edits to '{self._layer.name()}' before stopping editing?",
                    MSG_YES | MSG_NO,
                    MSG_YES,
                )
                if reply == MSG_YES:
                    if not self._layer.commitChanges():
                        self._set_status("Commit failed: " + "; ".join(self._layer.commitErrors()), error=True)
                else:
                    self._layer.rollBack()
            else:
                self._layer.rollBack()
        self._update_layer_ui_state()

    def _on_scope_changed(self):
        scope = self.combo_scope.currentData()
        if scope != self.SCOPE_PICKED and self.btn_pick_feature.isChecked():
            self.btn_pick_feature.setChecked(False)
        self.refresh_vertices()

    def _set_empty_hint(self, text: str):
        self.lbl_empty_hint.setText(text)
        self.table_stack.setCurrentIndex(0)

    def refresh_vertices(self):
        prev_keys = {
            (rec.fid, rec.part, rec.ring, rec.vertex)
            for rec in (self._model.record_at(r) for r in self._selected_row_indices())
            if rec is not None
        }
        self._preview_results.clear()
        self._preview_axis = None

        if self._layer is None:
            self._feature_map = {}
            self._model.set_records([], editable=False)
            self._clear_canvas_highlights()
            self._update_column_visibility()
            self._update_action_buttons(False)
            self._set_empty_hint(
                "Select a vector layer in the Layers panel to inspect and bulk edit vertices."
            )
            self._set_status("Select a vector layer to inspect and bulk edit vertices.")
            return

        scope = self.combo_scope.currentData()
        features: List[QgsFeature] = []

        if scope == self.SCOPE_SELECTED:
            features = list(self._layer.selectedFeatures())
            if not features:
                self._feature_map = {}
                self._model.set_records([], editable=self._layer.isEditable())
                self._clear_canvas_highlights()
                self._update_column_visibility()
                self._update_action_buttons(self._layer.isEditable())
                self._set_empty_hint(
                    "No features selected.\n"
                    "Select feature(s) on the map, or right-click a feature with QGIS's Vertex Tool."
                )
                self._set_status("No features selected. Select feature(s) or right-click a feature.")
                return
        elif scope == self.SCOPE_PICKED:
            if self._picked_fid is None:
                self._feature_map = {}
                self._model.set_records([], editable=self._layer.isEditable())
                self._clear_canvas_highlights()
                self._update_column_visibility()
                self._update_action_buttons(self._layer.isEditable())
                self._set_empty_hint(
                    "Right-click on a feature to show its vertices\n"
                    "(using QGIS's Vertex Tool or the Pick button above)."
                )
                self._set_status("Right-click a feature on the map (or click Pick) to load its vertices.")
                return
            feat = self._layer.getFeature(self._picked_fid)
            if feat.isValid():
                features = [feat]
        else:
            req = QgsFeatureRequest()
            total_v = 0
            truncated = False
            for feat in self._layer.getFeatures(req):
                features.append(feat)
                g = feat.geometry()
                if g and not g.isNull():
                    ag = g.constGet()
                    if ag is not None:
                        total_v += ag.nCoordinates()
                if total_v >= MAX_ALL_FEATURES_VERTICES:
                    truncated = True
                    break
            if truncated:
                self._set_status(
                    f"Showing first {len(features)} features (~{MAX_ALL_FEATURES_VERTICES} vertices limit).",
                    warn=True,
                )

        records, feature_map = extract_vertices_from_features(features)
        self._feature_map = feature_map
        self._model.set_records(records, editable=self._layer.isEditable())
        if records:
            self.table_stack.setCurrentIndex(1)
        else:
            self._set_empty_hint("No vertices found in the current feature scope.")

        if prev_keys and records:
            sel_model = self.table.selectionModel()
            sel = QtCore.QItemSelection()
            for row, rec in enumerate(records):
                if (rec.fid, rec.part, rec.ring, rec.vertex) in prev_keys:
                    idx_l = self._model.index(row, 0)
                    idx_r = self._model.index(row, self._model.columnCount() - 1)
                    sel.select(idx_l, idx_r)
            sel_model.select(sel, SEL_CLEAR_AND_SELECT)

        self._update_column_visibility()
        self._update_action_buttons(self._layer.isEditable())
        self._update_canvas_highlights()
        self._update_interp_endpoint_defaults()
        self._attach_native_vertex_editor()

        if scope != self.SCOPE_ALL or len(records) < MAX_ALL_FEATURES_VERTICES:
            edit_hint = "" if self._layer.isEditable() else " (click Edit to modify)"
            self._set_status(
                f"Loaded {len(records)} vertex(es) from {len(feature_map)} feature(s){edit_hint}."
            )

    # ------------------------------------------------------------------
    # Map feature picker
    # ------------------------------------------------------------------
    def _on_pick_toggled(self, active: bool):
        if active:
            if self._layer is None:
                self.btn_pick_feature.setChecked(False)
                return
            if self.btn_map_select.isChecked():
                self.btn_map_select.setChecked(False)
            self._prev_map_tool = self.canvas.mapTool()
            if self._pick_tool is None:
                self._pick_tool = QgsMapToolEmitPoint(self.canvas)
                self._pick_tool.canvasClicked.connect(self._on_canvas_clicked_pick)
                self._pick_tool.deactivated.connect(self._on_pick_tool_deactivated)
            self._pick_tool.setCursor(CURSOR_CROSS)
            self.canvas.setMapTool(self._pick_tool)
            self._set_status("Click or right-click a feature on the map canvas to load its vertices.")
        else:
            if self._pick_tool is not None and self.canvas.mapTool() is self._pick_tool:
                if self._prev_map_tool is not None:
                    self.canvas.setMapTool(self._prev_map_tool)
                else:
                    self.canvas.unsetMapTool(self._pick_tool)
            self._prev_map_tool = None

    def _on_pick_tool_deactivated(self):
        if self.btn_pick_feature.isChecked():
            self.btn_pick_feature.blockSignals(True)
            self.btn_pick_feature.setChecked(False)
            self.btn_pick_feature.blockSignals(False)

    def _on_canvas_clicked_pick(self, point: QgsPointXY, button):
        self._pick_feature_at_map_point(point, switch_to_picked=True)

    def _pick_feature_at_map_point(self, point: QgsPointXY, switch_to_picked: bool = True) -> bool:
        if self._layer is None:
            return False
        tol = max(1e-6, self.canvas.mapUnitsPerPixel() * 14.0) if self.canvas is not None else 1e-4
        canvas_rect = QgsRectangle(point.x() - tol, point.y() - tol, point.x() + tol, point.y() + tol)
        layer_rect = canvas_rect
        layer_pt = point
        xform = self._canvas_to_layer_xform()
        if xform is not None:
            try:
                layer_rect = xform.transformBoundingBox(canvas_rect)
                layer_pt = xform.transform(point)
            except Exception:
                pass

        click_geom = QgsGeometry.fromPointXY(layer_pt)
        best_feat = None
        best_dist = None
        for feat in self._layer.getFeatures(QgsFeatureRequest().setFilterRect(layer_rect)):
            geom = feat.geometry()
            if geom is None or geom.isNull() or geom.isEmpty():
                continue
            if not geom.intersects(layer_rect):
                continue
            dist = geom.distance(click_geom)
            if best_dist is None or dist < best_dist:
                best_dist = dist
                best_feat = feat

        if best_feat is None:
            self._set_status("No feature found at clicked location.", warn=True)
            return False

        self._picked_fid = best_feat.id()
        if switch_to_picked:
            idx_picked = self.combo_scope.findData(self.SCOPE_PICKED)
            if idx_picked >= 0 and self.combo_scope.currentIndex() != idx_picked:
                self.combo_scope.blockSignals(True)
                self.combo_scope.setCurrentIndex(idx_picked)
                self.combo_scope.blockSignals(False)
        self.refresh_vertices()
        return True

    # ------------------------------------------------------------------
    # Table selection & canvas highlights
    # ------------------------------------------------------------------
    def _selected_row_indices(self) -> List[int]:
        sel = self.table.selectionModel()
        if sel is None:
            return []
        return sorted(idx.row() for idx in sel.selectedRows())

    def _target_row_indices(self) -> List[int]:
        if self.combo_target_rows.currentData() == "all":
            return list(range(self._model.rowCount()))
        return self._selected_row_indices()

    def _invert_selection(self):
        count = self._model.rowCount()
        if count == 0:
            return
        selected = set(self._selected_row_indices())
        sel_model = self.table.selectionModel()
        new_sel = QtCore.QItemSelection()
        for row in range(count):
            if row not in selected:
                new_sel.select(
                    self._model.index(row, 0),
                    self._model.index(row, self._model.columnCount() - 1),
                )
        sel_model.select(new_sel, SEL_CLEAR_AND_SELECT)

    def _on_table_selection_changed(self, *args):
        self._update_canvas_highlights()
        self._update_interp_endpoint_defaults()
        sel_count = len(self._selected_row_indices())
        self.combo_target_rows.setItemText(0, f"Selected rows ({sel_count})")
        self.combo_target_rows.setItemText(1, f"All listed rows ({self._model.rowCount()})")

    # ------------------------------------------------------------------
    # Column visibility menu & persistence
    # ------------------------------------------------------------------
    def _default_column_preferences(self) -> Dict[int, Optional[bool]]:
        prefs: Dict[int, Optional[bool]] = {}
        for col in VertexTableModel.USER_TOGGLEABLE_COLUMNS:
            if col in (VertexTableModel.COL_Z, VertexTableModel.COL_M):
                prefs[col] = None  # Auto-show when geometry has Z/M or targeted
            else:
                prefs[col] = True
        return prefs

    def _load_column_preferences(self) -> Dict[int, Optional[bool]]:
        prefs = self._default_column_preferences()
        settings = QtCore.QSettings("QGIS", "AdvancedVertexEditor")
        raw = settings.value("columnVisibility", None)
        if isinstance(raw, dict):
            for k, v in raw.items():
                try:
                    col = int(k)
                except (TypeError, ValueError):
                    continue
                if col in prefs:
                    if v is None or v == "auto":
                        prefs[col] = None
                    elif isinstance(v, bool):
                        prefs[col] = v
                    elif isinstance(v, str):
                        prefs[col] = v.lower() == "true"
        return prefs

    def _save_column_preferences(self):
        settings = QtCore.QSettings("QGIS", "AdvancedVertexEditor")
        serialized = {
            str(col): ("auto" if val is None else bool(val))
            for col, val in self._col_visibility.items()
        }
        settings.setValue("columnVisibility", serialized)

    def _build_columns_menu(self) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        menu.aboutToShow.connect(self._sync_columns_menu_checks)
        for col in VertexTableModel.USER_TOGGLEABLE_COLUMNS:
            title = VertexTableModel.HEADERS[col]
            act = QAction(title, menu)
            act.setCheckable(True)
            act.triggered.connect(lambda checked, c=col: self.set_column_visible(c, checked))
            menu.addAction(act)
            self._col_actions[col] = act

        menu.addSeparator()
        act_show_all = QAction("Show All Columns", menu)
        act_show_all.triggered.connect(self._show_all_columns)
        menu.addAction(act_show_all)

        act_reset = QAction("Reset Default Columns", menu)
        act_reset.triggered.connect(self._reset_default_columns)
        menu.addAction(act_reset)
        return menu

    def _sync_columns_menu_checks(self):
        for col, act in self._col_actions.items():
            act.blockSignals(True)
            act.setChecked(not self.table.isColumnHidden(col))
            act.blockSignals(False)

    def _on_header_context_menu(self, pos: QtCore.QPoint):
        global_pos = self.table.horizontalHeader().mapToGlobal(pos)
        self._columns_menu.exec(global_pos)

    def set_column_visible(self, col: int, visible: bool):
        if col in VertexTableModel.USER_TOGGLEABLE_COLUMNS:
            self._col_visibility[col] = bool(visible)
            self._save_column_preferences()
            self._update_column_visibility()

    def is_column_visible(self, col: int) -> bool:
        return not self.table.isColumnHidden(col)

    def _show_all_columns(self):
        for col in VertexTableModel.USER_TOGGLEABLE_COLUMNS:
            self._col_visibility[col] = True
        self._save_column_preferences()
        self._update_column_visibility()

    def _reset_default_columns(self):
        self._col_visibility = self._default_column_preferences()
        self._save_column_preferences()
        self._update_column_visibility()

    def _update_column_visibility(self):
        recs = self._model.records()
        axis = self._target_axis_key()
        auto_z = axis in ("Z", "SLOPE_BEHIND", "SLOPE_AHEAD") or any(r.has_z for r in recs)
        auto_m = axis == "M" or any(r.has_m for r in recs)
        has_preview = bool(self._preview_results)

        for col in VertexTableModel.USER_TOGGLEABLE_COLUMNS:
            pref = self._col_visibility.get(col, True)
            if pref is None:
                if col == VertexTableModel.COL_Z:
                    visible = auto_z
                elif col == VertexTableModel.COL_M:
                    visible = auto_m
                else:
                    visible = True
            else:
                visible = bool(pref)
            self.table.setColumnHidden(col, not visible)

        self.table.setColumnHidden(VertexTableModel.COL_PREVIEW, not has_preview)
        self.table.setColumnHidden(VertexTableModel.COL_DELTA, not has_preview)

        self.combo_target_rows.setItemText(0, f"Selected rows ({len(self._selected_row_indices())})")
        self.combo_target_rows.setItemText(1, f"All listed rows ({len(recs)})")

    def _clear_canvas_highlights(self):
        for marker in self._markers:
            try:
                self.canvas.scene().removeItem(marker)
            except Exception:
                pass
        self._markers.clear()
        if self._rubber_band is not None:
            try:
                self.canvas.scene().removeItem(self._rubber_band)
            except Exception:
                pass
            self._rubber_band = None

    def _canvas_to_layer_xform(self) -> Optional[QgsCoordinateTransform]:
        if self._layer is None or self.canvas is None:
            return None
        try:
            src_crs = self.canvas.mapSettings().destinationCrs()
            dst_crs = self._layer.crs()
            if src_crs.isValid() and dst_crs.isValid() and src_crs != dst_crs:
                return QgsCoordinateTransform(src_crs, dst_crs, QgsProject.instance())
        except Exception:
            pass
        return None

    def _layer_to_canvas_xform(self) -> Optional[QgsCoordinateTransform]:
        if self._layer is None or self.canvas is None:
            return None
        try:
            src_crs = self._layer.crs()
            dst_crs = self.canvas.mapSettings().destinationCrs()
            if src_crs.isValid() and dst_crs.isValid() and src_crs != dst_crs:
                return QgsCoordinateTransform(src_crs, dst_crs, QgsProject.instance())
        except Exception:
            pass
        return None

    def _update_canvas_highlights(self):
        self._clear_canvas_highlights()
        if not self.isVisible() or self._layer is None:
            return
        rows = self._selected_row_indices()
        if not rows:
            return

        xform = self._layer_to_canvas_xform()

        points: List[QgsPointXY] = []
        for row in rows:
            rec = self._model.record_at(row)
            if rec is None:
                continue
            pt = QgsPointXY(rec.x, rec.y)
            if xform is not None:
                try:
                    pt = xform.transform(pt)
                except Exception:
                    pass
            points.append(pt)

        if not points:
            return

        if len(points) <= MAX_INDIVIDUAL_MARKERS:
            last_idx = len(points) - 1
            for idx, pt in enumerate(points):
                m = QgsVertexMarker(self.canvas)
                m.setCenter(pt)
                if idx == 0 or idx == last_idx:
                    m.setColor(QtGui.QColor(220, 38, 38))
                    m.setFillColor(QtGui.QColor(254, 202, 202))
                    m.setIconSize(11)
                    m.setPenWidth(2)
                    m.setIconType(MARKER_CIRCLE)
                else:
                    m.setColor(QtGui.QColor(217, 119, 6))
                    m.setFillColor(QtGui.QColor(253, 224, 71))
                    m.setIconSize(9)
                    m.setPenWidth(2)
                    m.setIconType(MARKER_CIRCLE)
                self._markers.append(m)
        else:
            rb = QgsRubberBand(self.canvas, POINT_GEOMETRY)
            rb.setColor(QtGui.QColor(217, 119, 6))
            rb.setWidth(2)
            rb.setIconSize(7)
            for pt in points:
                rb.addPoint(pt, False)
            rb.updatePosition()
            self._rubber_band = rb

    def _zoom_to_selected(self):
        if self._layer is None:
            return
        rows = self._selected_row_indices() or list(range(self._model.rowCount()))
        if not rows:
            return

        xs, ys = [], []
        for row in rows:
            rec = self._model.record_at(row)
            if rec is not None:
                xs.append(rec.x)
                ys.append(rec.y)
        if not xs:
            return

        rect = QgsRectangle(min(xs), min(ys), max(xs), max(ys))
        if rect.width() == 0 and rect.height() == 0:
            buf = max(self.canvas.extent().width(), self.canvas.extent().height()) * 0.05 or 1.0
            rect = QgsRectangle(rect.xMinimum() - buf, rect.yMinimum() - buf, rect.xMaximum() + buf, rect.yMaximum() + buf)
        else:
            rect.scale(1.2)

        xform = self._layer_to_canvas_xform()
        if xform is not None:
            try:
                rect = xform.transformBoundingBox(rect)
            except Exception:
                pass
        self.canvas.setExtent(rect)
        self.canvas.refresh()

    # ------------------------------------------------------------------
    # Calculator UI state helpers
    # ------------------------------------------------------------------
    def _target_axis_key(self) -> str:
        data = self.combo_axis.currentData()
        return str(data) if data else self.combo_axis.currentText()

    def _set_target_axis_key(self, key: str):
        idx = self.combo_axis.findData(key)
        if idx >= 0:
            self.combo_axis.setCurrentIndex(idx)

    def _on_axis_changed(self, *args):
        self._update_column_visibility()
        self._update_2d_notice()
        self._update_interp_endpoint_defaults()

    def _update_2d_notice(self):
        if self._layer is None:
            self.lbl_2d_notice.setVisible(False)
            return
        axis = self._target_axis_key()
        wkb = self._layer.wkbType()
        missing_z = axis in ("Z", "SLOPE_BEHIND", "SLOPE_AHEAD") and not QgsWkbTypes.hasZ(wkb)
        missing_m = axis == "M" and not QgsWkbTypes.hasM(wkb)
        if missing_z or missing_m:
            dim = "Z" if missing_z else "M"
            self.lbl_2d_notice.setText(
                f"Note: Layer geometry type lacks {dim}. Editing {dim} promotes geometries in the edit buffer; some file formats (e.g. 2D Shapefile) may drop {dim} when saved."
            )
            self.lbl_2d_notice.setVisible(True)
        else:
            self.lbl_2d_notice.setVisible(False)

    def _update_quick_ui(self):
        op = self.combo_quick_op.currentData()
        is_clamp = op == OP_CLAMP
        is_copy = op == OP_COPY
        is_round = op == OP_ROUND

        self.spin_q_val1.setVisible(not is_copy)
        self.combo_q_copy_src.setVisible(is_copy)
        self.lbl_q_val2.setVisible(is_clamp)
        self.spin_q_val2.setVisible(is_clamp)

        if is_copy:
            self.lbl_q_val1.setText("Source:")
        elif is_clamp:
            self.lbl_q_val1.setText("Min:")
            self.lbl_q_val2.setText("Max:")
        elif is_round:
            self.lbl_q_val1.setText("Decimals:")
            self.spin_q_val1.setDecimals(0)
            self.spin_q_val1.setRange(0, 12)
            self.spin_q_val1.setValue(2)
        else:
            self.lbl_q_val1.setText("Value:")
            self.spin_q_val1.setDecimals(6)
            self.spin_q_val1.setRange(-1e12, 1e12)

    def _update_interp_ui(self):
        use_ep = self.chk_interp_endpoints.isChecked()
        self.spin_interp_start.setEnabled(not use_ep)
        self.spin_interp_end.setEnabled(not use_ep)
        self._update_interp_endpoint_defaults()

    def _update_interp_endpoint_defaults(self):
        if not self.chk_interp_endpoints.isChecked():
            return
        rows = self._target_row_indices()
        if not rows:
            return
        axis = self._target_axis_key()
        first_rec = self._model.record_at(rows[0])
        last_rec = self._model.record_at(rows[-1])
        if first_rec is not None:
            v0 = first_rec.get_axis(axis)
            if v0 is not None:
                self.spin_interp_start.setValue(v0)
        if last_rec is not None:
            v1 = last_rec.get_axis(axis)
            if v1 is not None:
                self.spin_interp_end.setValue(v1)

    def _on_expr_preset_selected(self):
        expr = self.combo_expr_preset.currentData()
        if expr:
            self.expr_edit.setExpression(expr)

    # ------------------------------------------------------------------
    # Preview & Apply calculation logic
    # ------------------------------------------------------------------
    def _compute_current_plan(self) -> Tuple[Optional[Dict[int, Tuple[str, Optional[float], Optional[str]]]], Optional[str]]:
        target_rows = self._target_row_indices()
        if not target_rows:
            return None, "Select at least one row (or switch Apply to 'All listed rows')."

        axis = self._target_axis_key()
        tab_idx = self.tabs.currentIndex()
        records = self._model.records()

        if tab_idx == 0:
            op = self.combo_quick_op.currentData()
            results = compute_quick_edit(
                records=records,
                target_rows=target_rows,
                axis=axis,
                operation=op,
                value=self.spin_q_val1.value(),
                value2=self.spin_q_val2.value(),
                source_axis=self.combo_q_copy_src.currentText(),
                treat_missing_as_zero=self.chk_treat_missing_zero.isChecked(),
            )
        elif tab_idx == 1:
            results = compute_linear_interpolation(
                records=records,
                target_rows=target_rows,
                axis=axis,
                mode=self.combo_interp_mode.currentData(),
                use_endpoint_values=self.chk_interp_endpoints.isChecked(),
                start_value=self.spin_interp_start.value(),
                end_value=self.spin_interp_end.value(),
                per_part=self.chk_interp_per_part.isChecked(),
            )
        else:
            expr_text = self.expr_edit.expression().strip()
            if not expr_text:
                return None, "Enter a QGIS expression first."
            results, parser_err = compute_expression_edit(
                layer=self._layer,
                records=records,
                feature_map=self._feature_map,
                target_rows=target_rows,
                axis=axis,
                expression_text=expr_text,
            )
            if parser_err:
                return None, f"Expression error: {parser_err}"

        if axis in ("SLOPE_BEHIND", "SLOPE_AHEAD"):
            direction = "behind" if axis == "SLOPE_BEHIND" else "ahead"
            results = compute_chained_slope_updates(records, results, direction=direction)

        return results, None

    def _on_preview(self):
        results, err = self._compute_current_plan()
        if err:
            self._set_status(err, error=True)
            return
        if not results:
            self._set_status("No vertices matched the target scope.", warn=True)
            return

        axis_key = self._target_axis_key()
        self._preview_results = results
        self._preview_axis = "Z" if axis_key in ("SLOPE_BEHIND", "SLOPE_AHEAD") else axis_key
        self._model.apply_preview(results)
        self._update_column_visibility()
        self._update_action_buttons(self._layer is not None and self._layer.isEditable())

        ok_count = sum(1 for _, val, r_err in results.values() if val is not None and not r_err)
        err_count = sum(1 for _, _, r_err in results.values() if r_err)
        if err_count:
            self._set_status(
                f"Preview ready: {ok_count} valid, {err_count} error(s) — hover ERR cells for details.",
                warn=True,
            )
        else:
            self._set_status(f"Preview ready for {ok_count} vertex(es) on {self._preview_axis}. Click Apply Changes to commit.")

    def _clear_preview(self):
        self._preview_results.clear()
        self._preview_axis = None
        self._model.clear_preview()
        self._update_column_visibility()
        self._update_action_buttons(self._layer is not None and self._layer.isEditable())
        self._set_status("Preview cleared.")

    def _on_apply(self):
        if self._layer is None or not self._layer.isEditable():
            self._set_status("Enable editing on the layer before applying changes.", error=True)
            return

        results, err = self._compute_current_plan()
        if err:
            self._set_status(err, error=True)
            return
        if not results:
            self._set_status("No vertices to update.", warn=True)
            return

        axis_key = self._target_axis_key()
        apply_axis = "Z" if axis_key in ("SLOPE_BEHIND", "SLOPE_AHEAD") else axis_key
        updates = {row: val for row, (_, val, r_err) in results.items() if val is not None and not r_err}
        err_count = sum(1 for _, _, r_err in results.values() if r_err)

        if not updates:
            self._set_status(f"Cannot apply: all {err_count} targeted vertex(es) produced errors.", error=True)
            return

        tab_name = self.tabs.tabText(self.tabs.currentIndex())
        ok, msg, _ = apply_axis_updates(
            layer=self._layer,
            records=self._model.records(),
            updates_by_row=updates,
            axis=apply_axis,
            command_text=f"Vertex {tab_name} ({self.combo_axis.currentText()})",
        )
        if ok:
            self.canvas.refresh()
            self.refresh_vertices()
            suffix = f" ({err_count} skipped due to errors)" if err_count else ""
            self._set_status(msg + suffix)
        else:
            self._set_status(msg, error=True)

    # ------------------------------------------------------------------
    # Inline & structural vertex edits
    # ------------------------------------------------------------------
    def _on_inline_edit(self, row: int, axis: str, new_val: float):
        if self._layer is None or not self._layer.isEditable():
            return
        ok, msg, _ = apply_axis_updates(
            layer=self._layer,
            records=self._model.records(),
            updates_by_row={row: new_val},
            axis=axis,
            command_text=f"Edit vertex {axis}",
        )
        if ok:
            self.canvas.refresh()
            self.refresh_vertices()
            self._set_status(f"Updated vertex {axis} to {new_val}.")
        else:
            self._set_status(msg, error=True)

    def _on_slope_inline_edit(self, row: int, direction: str, slope_pct: float):
        if self._layer is None or not self._layer.isEditable():
            return
        ok, msg, _ = apply_slope_edit(
            layer=self._layer,
            records=self._model.records(),
            row=row,
            direction=direction,
            slope_pct=slope_pct,
        )
        if ok:
            self.canvas.refresh()
            self.refresh_vertices()
            label = "Slope Behind" if direction == "behind" else "Slope Ahead"
            self._set_status(f"Updated {label} to {slope_pct:.3f}% ({msg}).")
        else:
            self._set_status(msg, error=True)

    def _on_insert_midpoint(self):
        rows = self._selected_row_indices()
        ok, msg = insert_midpoint_vertices(self._layer, self._model.records(), rows)
        if ok:
            self.canvas.refresh()
            self.refresh_vertices()
        self._set_status(msg, error=not ok)

    def _on_delete_vertices(self):
        rows = self._selected_row_indices()
        ok, msg = delete_selected_vertices(self._layer, self._model.records(), rows)
        if ok:
            self.canvas.refresh()
            self.refresh_vertices()
        self._set_status(msg, error=not ok)

    def _on_reverse_order(self):
        rows = self._selected_row_indices() or list(range(self._model.rowCount()))
        ok, msg = reverse_ring_order(self._layer, self._model.records(), rows)
        if ok:
            self.canvas.refresh()
            self.refresh_vertices()
        self._set_status(msg, error=not ok)

    # ------------------------------------------------------------------
    # Lifecycle & status
    # ------------------------------------------------------------------
    def _set_status(self, message: str, error: bool = False, warn: bool = False):
        if error:
            self.lbl_status.setStyleSheet("color: #dc2626; font-size: 11px;")
        elif warn:
            self.lbl_status.setStyleSheet("color: #b45309; font-size: 11px;")
        else:
            self.lbl_status.setStyleSheet("color: #475569; font-size: 11px;")
        self.lbl_status.setText(message)

    def _on_visibility_changed(self, visible: bool):
        if not visible:
            if self.btn_pick_feature.isChecked():
                self.btn_pick_feature.setChecked(False)
            if self.btn_map_select.isChecked():
                self.btn_map_select.setChecked(False)
            self._clear_canvas_highlights()
        else:
            self._update_canvas_highlights()
            self._attach_native_vertex_editor()

    def cleanup(self):
        if self.canvas is not None and self.canvas.viewport() is not None:
            try:
                self.canvas.viewport().removeEventFilter(self)
            except Exception:
                pass
        if self.btn_pick_feature.isChecked():
            self.btn_pick_feature.setChecked(False)
        if self.btn_map_select.isChecked():
            self.btn_map_select.setChecked(False)
        self._disconnect_native_vertex_editor()
        self._disconnect_layer_signals()
        for sig, slot in (
            (self.iface.currentLayerChanged, self.set_active_layer),
            (self.canvas.mapToolSet, self._on_canvas_map_tool_changed),
        ):
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._clear_canvas_highlights()
