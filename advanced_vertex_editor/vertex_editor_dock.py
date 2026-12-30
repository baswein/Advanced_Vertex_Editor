"""Companion Vertex Editor dock panel with bulk edit and expression calculator."""

import math
from typing import Dict, List, Optional, Tuple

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
    QgsCollapsibleGroupBox,
    QgsDockWidget,
    QgsDoubleSpinBox,
    QgsExpressionBuilderDialog,
    QgsExpressionLineEdit,
    QgsMapTool,
    QgsRubberBand,
    QgsSpinBox,
    QgsVertexMarker,
)
from qgis.PyQt import QtCore, QtGui, QtWidgets

from .qt_compat import (
    ALIGN_CENTER,
    BTN_CANCEL,
    BTN_OK,
    COMBO_MIN_CONTENTS_WITH_ICON,
    CTX_MENU_CUSTOM,
    CURSOR_CROSS,
    DIALOG_ACCEPTED,
    EDIT_DOUBLE_CLICK,
    EDIT_KEY_PRESSED,
    EVENT_MOUSE_RELEASE,
    EXTENDED_SELECTION,
    FRAME_NO_FRAME,
    FRAME_STYLED_PANEL,
    LEFT_BUTTON,
    MOD_CTRL,
    MOD_SHIFT,
    MSG_CANCEL,
    MSG_NO,
    MSG_YES,
    ORIENT_HORIZONTAL,
    ORIENT_VERTICAL,
    PEN_DASH,
    RESIZE_INTERACTIVE,
    RIGHT_BUTTON,
    ROLE_DISPLAY,
    ROLE_EDIT,
    SEL_CLEAR_AND_SELECT,
    SELECT_ROWS,
    SIZE_EXPANDING,
    SIZE_FIXED,
    TOOLBUTTON_ICON_ONLY,
    TOOLBUTTON_INSTANT_POPUP,
    TOOLBUTTON_TEXT_BESIDE_ICON,
    TOOLBUTTON_TEXT_ONLY,
    QAction,
    event_pos,
    exec_dialog,
    is_deleted,
    plugin_icon,
    qt_enum,
    theme_icon,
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
    apply_radius_edit,
    apply_radius_updates,
    apply_slope_edit,
    build_expression_context,
    compute_chained_slope_updates,
    compute_expression_edit,
    compute_linear_interpolation,
    compute_quick_edit,
    delete_selected_vertices,
    evaluate_expression_selection,
    flip_curve_arcs,
    insert_midpoint_vertices,
    insert_vertex_at_distance,
    reverse_ring_order,
    toggle_curve_major_minor,
    validate_radius_updates,
)
from .vertex_model import VertexRecord, VertexTableModel, extract_vertices_from_features

MAX_ALL_FEATURES_VERTICES = 5000
MAX_INDIVIDUAL_MARKERS = 500

POINT_GEOMETRY = qt_enum(QgsWkbTypes, "GeometryType", "PointGeometry")
POLYGON_GEOMETRY = qt_enum(QgsWkbTypes, "GeometryType", "PolygonGeometry")
VECTOR_LAYER_TYPE = qt_enum(QgsMapLayer, "LayerType", "VectorLayer")
MARKER_CIRCLE = qt_enum(QgsVertexMarker, "IconType", "ICON_CIRCLE")
RB_ICON_CIRCLE = qt_enum(QgsRubberBand, "IconType", "ICON_CIRCLE")


class _VertexExpressionContextGenerator(QgsExpressionContextGenerator):
    """Provides QGIS Expression Builder with layer fields and vertex variables."""

    def __init__(self, dock: "VertexEditorDockWidget"):
        super().__init__()
        self._dock = dock

    def createExpressionContext(self) -> QgsExpressionContext:
        layer = self._dock.active_layer()
        rec, feat = self._dock.sample_record_and_feature()
        return build_expression_context(layer=layer, rec=rec, feature=feat)


class _CanvasBoxSelectMapTool(QgsMapTool):
    """Map tool allowing click or box-drag on canvas with configurable selection callback."""

    def __init__(
        self,
        canvas,
        on_select,
        border_color: QtGui.QColor,
        fill_color: QtGui.QColor,
        click_tol_px: float = 10.0,
    ):
        super().__init__(canvas)
        self._on_select = on_select
        self._border_color = border_color
        self._fill_color = fill_color
        self._click_tol_px = float(click_tol_px)
        self._start_pos: Optional[QtCore.QPoint] = None
        self._dragging = False
        self._rubber_band: Optional[QgsRubberBand] = None
        self.setCursor(CURSOR_CROSS)

    def _clear_band(self):
        if self._rubber_band is not None:
            try:
                self._rubber_band.reset(POLYGON_GEOMETRY)
                self._rubber_band.hide()
                canvas = self.canvas()
                if not is_deleted(canvas):
                    scene = canvas.scene()
                    if not is_deleted(scene):
                        scene.removeItem(self._rubber_band)
                    vp = canvas.viewport()
                    if not is_deleted(vp):
                        vp.update()
            except RuntimeError:
                pass
            self._rubber_band = None

    def canvasPressEvent(self, event):
        if event.button() != LEFT_BUTTON:
            return
        self._start_pos = event_pos(event)
        self._dragging = False
        self._clear_band()
        rb = QgsRubberBand(self.canvas(), POLYGON_GEOMETRY)
        rb.setColor(self._border_color)
        rb.setFillColor(self._fill_color)
        rb.setWidth(1)
        rb.setLineStyle(PEN_DASH)
        self._rubber_band = rb

    def canvasMoveEvent(self, event):
        if self._start_pos is None or self._rubber_band is None:
            return
        cur_pos = event_pos(event)
        if not self._dragging and (cur_pos - self._start_pos).manhattanLength() > 4:
            self._dragging = True
        if self._dragging:
            p1 = self.toMapCoordinates(self._start_pos)
            p2 = self.toMapCoordinates(cur_pos)
            rect = QgsRectangle(p1, p2)
            self._rubber_band.reset(POLYGON_GEOMETRY)
            self._rubber_band.addPoint(QgsPointXY(rect.xMinimum(), rect.yMinimum()), False)
            self._rubber_band.addPoint(QgsPointXY(rect.xMaximum(), rect.yMinimum()), False)
            self._rubber_band.addPoint(QgsPointXY(rect.xMaximum(), rect.yMaximum()), False)
            self._rubber_band.addPoint(QgsPointXY(rect.xMinimum(), rect.yMaximum()), False)
            self._rubber_band.addPoint(QgsPointXY(rect.xMinimum(), rect.yMinimum()), True)
            self._rubber_band.show()

    def canvasReleaseEvent(self, event):
        if event.button() != LEFT_BUTTON or self._start_pos is None:
            return
        end_pos = event_pos(event)
        is_drag = self._dragging
        pt = self.toMapCoordinates(end_pos)
        if is_drag:
            p1 = self.toMapCoordinates(self._start_pos)
            rect = QgsRectangle(p1, pt)
        else:
            tol = max(1e-6, self.canvas().mapUnitsPerPixel() * self._click_tol_px)
            rect = QgsRectangle(pt.x() - tol, pt.y() - tol, pt.x() + tol, pt.y() + tol)

        self._start_pos = None
        self._dragging = False
        self._clear_band()

        mods = event.modifiers()
        add_mode = bool(mods & MOD_SHIFT)
        toggle_mode = bool(mods & MOD_CTRL)
        self._on_select(
            rect,
            is_drag=is_drag,
            point=pt,
            add_mode=add_mode,
            toggle_mode=toggle_mode,
        )

    def deactivate(self):
        self._start_pos = None
        self._dragging = False
        self._clear_band()
        super().deactivate()


class VertexEditorDockWidget(QgsDockWidget):
    """Dockable companion Vertex Editor supporting bulk edits and field calculations."""

    SCOPE_SELECTED = "selected"
    SCOPE_PICKED = "picked"
    SCOPE_ALL = "all"

    def __init__(self, iface, parent=None, defer_load: bool = False):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Advanced Vertex Editor"))
        self.setObjectName("AdvancedVertexEditorDock")
        self.iface = iface
        self.canvas = iface.mapCanvas()

        self._layer: Optional[QgsVectorLayer] = None
        self._picked_fids: List[int] = []
        self._feature_map: Dict[int, QgsFeature] = {}
        self._preview_results: Dict[int, Tuple[str, Optional[float], Optional[str]]] = {}
        self._preview_axis: Optional[str] = None
        self._refresh_pending = False
        self._suppress_geometry_refresh = False
        self._disposed = False
        self._initial_loaded = False

        self._markers: List[QgsVertexMarker] = []
        self._rubber_bands: List[QgsRubberBand] = []
        self._pick_tool: Optional[_CanvasBoxSelectMapTool] = None
        self._box_select_tool: Optional[_CanvasBoxSelectMapTool] = None
        self._prev_map_tool = None

        self._native_table: Optional[QtWidgets.QTableView] = None
        self._native_model: Optional[QtCore.QAbstractItemModel] = None
        self._native_sel_model: Optional[QtCore.QItemSelectionModel] = None
        self._syncing_from_native = False
        self._last_select_expr = ""
        self._col_visibility: Dict[int, Optional[bool]] = self._load_column_preferences()
        self._col_actions: Dict[int, QAction] = {}

        self._model = VertexTableModel(self)
        self._expr_ctx_generator = _VertexExpressionContextGenerator(self)

        self._build_ui()
        self._connect_signals()
        if not defer_load:
            self.ensure_loaded()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._initial_loaded and not self._disposed:
            QtCore.QTimer.singleShot(0, self.ensure_loaded)

    def ensure_loaded(self):
        """Initialize active layer and native Vertex Editor hook once visible."""
        if self._initial_loaded or self._disposed or is_deleted(self):
            return
        self._initial_loaded = True
        if not is_deleted(self.iface):
            self.set_active_layer(self.iface.activeLayer())
        if not is_deleted(self.canvas):
            vp = self.canvas.viewport()
            if not is_deleted(vp):
                vp.installEventFilter(self)
        QtCore.QTimer.singleShot(250, self._attach_native_vertex_editor)

    # ------------------------------------------------------------------
    # QGIS panel UI helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _qgis_icon_size() -> QtCore.QSize:
        return QtCore.QSize(16, 16)

    def _make_qgis_toolbar(self) -> QtWidgets.QToolBar:
        bar = QtWidgets.QToolBar(self)
        bar.setMovable(False)
        bar.setFloatable(False)
        bar.setIconSize(self._qgis_icon_size())
        bar.setStyleSheet("QToolBar { border: 0px; spacing: 2px; padding: 0px; }")
        return bar

    def _make_icon_btn(
        self,
        icon_name: str,
        text: str,
        tooltip: str,
        checkable: bool = False,
        checked: bool = False,
        text_beside_icon: bool = False,
    ) -> QtWidgets.QToolButton:
        btn = QtWidgets.QToolButton(self)
        btn.setAutoRaise(True)
        btn.setIconSize(self._qgis_icon_size())
        if icon_name.startswith("plugin:"):
            icon = plugin_icon(icon_name[len("plugin:") :])
        else:
            icon = theme_icon(icon_name)
        if not icon.isNull():
            btn.setIcon(icon)
        btn.setText(text)
        btn.setToolTip(tooltip)
        if text_beside_icon or icon.isNull():
            btn.setToolButtonStyle(TOOLBUTTON_TEXT_BESIDE_ICON if not icon.isNull() else TOOLBUTTON_TEXT_ONLY)
        else:
            btn.setToolButtonStyle(TOOLBUTTON_ICON_ONLY)
        if checkable:
            btn.setCheckable(True)
            btn.setChecked(checked)
        return btn

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        container = QtWidgets.QWidget(self)
        root = QtWidgets.QVBoxLayout(container)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(4)

        # --- Line 1: Active Layer + Edit + Refresh + Decimals ---
        top_row = QtWidgets.QHBoxLayout()
        top_row.setSpacing(3)

        self.lbl_layer = QtWidgets.QLabel(self.tr("No vector layer active"))
        self.lbl_layer.setWordWrap(False)
        font = self.lbl_layer.font()
        font.setBold(True)
        self.lbl_layer.setFont(font)

        self.btn_toggle_edit = self._make_icon_btn(
            "mActionToggleEditing.svg",
            self.tr("Edit"),
            self.tr("Toggle editing on the active vector layer"),
            checkable=True,
            text_beside_icon=True,
        )

        self.btn_refresh = self._make_icon_btn(
            "mActionRefresh.svg",
            self.tr("Refresh"),
            self.tr("Reload features and vertices from the active layer"),
        )

        top_row.addWidget(self.lbl_layer, 1)
        top_row.addWidget(self.btn_toggle_edit)
        top_row.addWidget(self.btn_refresh)
        root.addLayout(top_row)

        # --- Line 2: Feature Selection / Loading Tools ---
        scope_row = QtWidgets.QHBoxLayout()
        scope_row.setSpacing(4)
        self.combo_scope = QtWidgets.QComboBox()
        self.combo_scope.setSizeAdjustPolicy(COMBO_MIN_CONTENTS_WITH_ICON)
        self.combo_scope.setMinimumContentsLength(8)
        self.combo_scope.setToolTip(
            self.tr("Feature scope: choose which features from the active layer are loaded into the table")
        )
        self.combo_scope.addItem(self.tr("Feature Select / Right-Clicked"), self.SCOPE_PICKED)
        self.combo_scope.addItem(self.tr("Selected Features"), self.SCOPE_SELECTED)
        self.combo_scope.addItem(
            self.tr("All Features (max {0} verts)").format(MAX_ALL_FEATURES_VERTICES),
            self.SCOPE_ALL,
        )

        self.btn_pick_feature = self._make_icon_btn(
            "plugin:feature_select.svg",
            self.tr("Feature Select"),
            self.tr(
                "Feature select tool: click or drag a box on the map to load feature(s) into the table (Shift=add, Ctrl/Cmd=toggle)"
            ),
            checkable=True,
            text_beside_icon=True,
        )

        self.lbl_feature_count = QtWidgets.QLabel(self.tr("0 features"))
        self.lbl_feature_count.setStyleSheet("font-size: 11px;")
        self.lbl_feature_count.setToolTip(self.tr("Number of features currently loaded in the table"))

        scope_row.addWidget(self.combo_scope, 1)
        scope_row.addWidget(self.btn_pick_feature)
        scope_row.addWidget(self.lbl_feature_count)
        root.addLayout(scope_row)

        # --- Resizable Splitter between Table Pane and Bulk Edit Pane ---
        self.splitter = QtWidgets.QSplitter(ORIENT_VERTICAL, container)
        self.splitter.setHandleWidth(6)
        self.splitter.setChildrenCollapsible(True)

        # Top pane: Line 3 (Vertex Selection Tools) + table + vertex/curve actions
        top_pane = QtWidgets.QWidget(self.splitter)
        top_layout = QtWidgets.QVBoxLayout(top_pane)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(3)

        tbl_toolbar = self._make_qgis_toolbar()
        self.btn_map_select = self._make_icon_btn(
            "plugin:vertex_select.svg",
            self.tr("Vertex Select"),
            self.tr("Load feature(s) first before selecting vertices on the map"),
            checkable=True,
            text_beside_icon=True,
        )
        self.btn_sel_expr = self._make_icon_btn(
            "mIconExpressionSelect.svg",
            self.tr("Expr"),
            self.tr("Select loaded vertex rows matching a QGIS expression"),
        )
        self.btn_sel_all = self._make_icon_btn(
            "mActionSelectAll.svg",
            self.tr("All"),
            self.tr("Select all loaded vertex rows in the table"),
        )
        self.btn_sel_invert = self._make_icon_btn(
            "mActionInvertSelection.svg",
            self.tr("Invert"),
            self.tr("Invert vertex row selection"),
        )
        self.btn_sel_clear = self._make_icon_btn(
            "mActionDeselectAll.svg",
            self.tr("Clear"),
            self.tr("Clear vertex row selection"),
        )
        self.btn_zoom_sel = self._make_icon_btn(
            "mActionZoomToSelected.svg",
            self.tr("Zoom"),
            self.tr("Pan/zoom map canvas to selected vertices"),
        )

        self.lbl_vertex_count = QtWidgets.QLabel(self.tr("0/0 sel"))
        self.lbl_vertex_count.setStyleSheet("font-size: 11px; padding: 0 4px;")
        self.lbl_vertex_count.setToolTip(self.tr("Selected vertices / loaded vertices"))

        self.chk_sync_native = QtWidgets.QCheckBox(self.tr("Sync"))
        self.chk_sync_native.setChecked(True)
        self.chk_sync_native.setToolTip(
            self.tr(
                "Sync vertex row selection (and auto-load right-clicked features) from QGIS's native Vertex Tool / Vertex Editor"
            )
        )

        self.btn_columns = self._make_icon_btn(
            "mActionOptions.svg",
            self.tr("Columns"),
            self.tr("Choose visible columns and coordinate decimal precision"),
            text_beside_icon=True,
        )
        self.btn_columns.setPopupMode(TOOLBUTTON_INSTANT_POPUP)
        self._columns_menu = self._build_columns_menu()
        self.btn_columns.setMenu(self._columns_menu)

        spacer_top = QtWidgets.QWidget()
        spacer_top.setSizePolicy(SIZE_EXPANDING, SIZE_FIXED)

        tbl_toolbar.addWidget(self.btn_map_select)
        tbl_toolbar.addWidget(self.btn_sel_expr)
        tbl_toolbar.addSeparator()
        tbl_toolbar.addWidget(self.btn_sel_all)
        tbl_toolbar.addWidget(self.btn_sel_invert)
        tbl_toolbar.addWidget(self.btn_sel_clear)
        tbl_toolbar.addWidget(self.btn_zoom_sel)
        tbl_toolbar.addWidget(self.lbl_vertex_count)
        tbl_toolbar.addWidget(spacer_top)
        tbl_toolbar.addWidget(self.chk_sync_native)
        tbl_toolbar.addWidget(self.btn_columns)
        top_layout.addWidget(tbl_toolbar)

        self.table = QtWidgets.QTableView(top_pane)
        self.table.setModel(self._model)
        self.table.setSelectionBehavior(SELECT_ROWS)
        self.table.setSelectionMode(EXTENDED_SELECTION)
        self.table.setEditTriggers(EDIT_DOUBLE_CLICK | EDIT_KEY_PRESSED)
        self.table.setAlternatingRowColors(True)
        self.table.setContextMenuPolicy(CTX_MENU_CUSTOM)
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
            VertexTableModel.COL_RADIUS: 84,
            VertexTableModel.COL_PREVIEW: 92,
            VertexTableModel.COL_DELTA: 76,
        }
        for col, width in col_widths.items():
            self.table.setColumnWidth(col, width)

        self.table_stack = QtWidgets.QStackedWidget(top_pane)
        self.lbl_empty_hint = QtWidgets.QLabel(
            self.tr(
                "Right-click on a feature to show its vertices\n(using QGIS's Vertex Tool or Feature Select above)."
            )
        )
        self.lbl_empty_hint.setFrameShape(FRAME_STYLED_PANEL)
        self.lbl_empty_hint.setAlignment(ALIGN_CENTER)
        self.lbl_empty_hint.setWordWrap(True)
        self.lbl_empty_hint.setStyleSheet("QLabel { padding: 18px; }")
        self.table_stack.addWidget(self.lbl_empty_hint)
        self.table_stack.addWidget(self.table)
        self.table_stack.setCurrentIndex(0)

        top_layout.addWidget(self.table_stack, stretch=1)

        geom_toolbar = self._make_qgis_toolbar()
        self.btn_insert_mid = self._make_icon_btn(
            "mActionAdd.svg",
            self.tr("Midpoint"),
            self.tr("Insert midpoint vertex after each selected vertex"),
            text_beside_icon=True,
        )
        self.btn_insert_at_dist = self._make_icon_btn(
            "mActionSplitFeatures.svg",
            self.tr("At Dist..."),
            self.tr("Add a vertex at a specific 2D distance along the part/ring"),
            text_beside_icon=True,
        )
        self.btn_delete_verts = self._make_icon_btn(
            "mActionDeleteSelected.svg",
            self.tr("Delete"),
            self.tr("Delete selected vertices (keeps valid minimum ring size)"),
        )
        self.btn_reverse_order = self._make_icon_btn(
            "mActionReverseLine.svg",
            self.tr("Reverse"),
            self.tr("Reverse vertex order of selected part(s)/ring(s)"),
        )
        self.btn_flip_arc = self._make_icon_btn(
            "symbologyEdit.svg",
            self.tr("Flip Arc"),
            self.tr("Mirror selected circular arc(s) to the opposite side of the chord"),
            text_beside_icon=True,
        )
        self.btn_toggle_major_minor = self._make_icon_btn(
            "mActionVertexTool.svg",
            self.tr("Major/Minor"),
            self.tr("Toggle selected circular arc(s) between minor (<180°) and major (>180°)"),
            text_beside_icon=True,
        )
        self.btn_flip_arc.setVisible(False)
        self.btn_toggle_major_minor.setVisible(False)

        spacer_geom = QtWidgets.QWidget()
        spacer_geom.setSizePolicy(SIZE_EXPANDING, SIZE_FIXED)

        geom_toolbar.addWidget(self.btn_insert_mid)
        geom_toolbar.addWidget(self.btn_insert_at_dist)
        geom_toolbar.addWidget(self.btn_delete_verts)
        geom_toolbar.addWidget(self.btn_reverse_order)
        self._curve_sep = geom_toolbar.addSeparator()
        self._curve_sep.setVisible(False)
        geom_toolbar.addWidget(self.btn_flip_arc)
        geom_toolbar.addWidget(self.btn_toggle_major_minor)
        geom_toolbar.addWidget(spacer_geom)
        top_layout.addWidget(geom_toolbar)

        # Bottom pane: QGIS-native QgsCollapsibleGroupBox (arrow on the left, like Layer Rendering)
        self.bulk_group = QgsCollapsibleGroupBox(self.tr("Bulk Edit"), self.splitter)
        self.bulk_group.setSaveCollapsedState(False)
        bulk_group_layout = QtWidgets.QVBoxLayout(self.bulk_group)
        bulk_group_layout.setContentsMargins(4, 4, 4, 4)
        bulk_group_layout.setSpacing(4)

        self.calc_scroll = QtWidgets.QScrollArea(self.bulk_group)
        self.calc_scroll.setWidgetResizable(True)
        self.calc_scroll.setFrameShape(FRAME_NO_FRAME)
        self.calc_scroll.setMinimumHeight(0)

        calc_box = QtWidgets.QWidget(self.calc_scroll)
        calc_layout = QtWidgets.QVBoxLayout(calc_box)
        calc_layout.setContentsMargins(2, 2, 2, 2)
        calc_layout.setSpacing(5)

        target_row = QtWidgets.QHBoxLayout()
        target_row.setSpacing(4)
        target_row.addWidget(QtWidgets.QLabel(self.tr("Target:")))
        self.combo_axis = QtWidgets.QComboBox()
        self.combo_axis.setSizeAdjustPolicy(COMBO_MIN_CONTENTS_WITH_ICON)
        self.combo_axis.setMinimumContentsLength(6)
        self.combo_axis.addItem("Z", "Z")
        self.combo_axis.addItem("M", "M")
        self.combo_axis.addItem("X", "X")
        self.combo_axis.addItem("Y", "Y")
        self.combo_axis.addItem(self.tr("Slope Behind (%)"), "SLOPE_BEHIND")
        self.combo_axis.addItem(self.tr("Slope Ahead (%)"), "SLOPE_AHEAD")
        self.combo_axis.addItem(self.tr("Radius"), "RADIUS")
        target_row.addWidget(self.combo_axis)

        target_row.addWidget(QtWidgets.QLabel(self.tr("Apply to:")))
        self.combo_target_rows = QtWidgets.QComboBox()
        self.combo_target_rows.setSizeAdjustPolicy(COMBO_MIN_CONTENTS_WITH_ICON)
        self.combo_target_rows.setMinimumContentsLength(6)
        self.combo_target_rows.addItem(self.tr("Selected rows"), "selected")
        self.combo_target_rows.addItem(self.tr("All listed rows"), "all")
        target_row.addWidget(self.combo_target_rows, stretch=1)
        calc_layout.addLayout(target_row)

        self.lbl_2d_notice = QtWidgets.QLabel("")
        self.lbl_2d_notice.setStyleSheet(f"color: {self._palette_tone_color(warn=True)}; font-size: 11px;")
        self.lbl_2d_notice.setWordWrap(True)
        self.lbl_2d_notice.setVisible(False)
        calc_layout.addWidget(self.lbl_2d_notice)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._build_quick_tab(), self.tr("Quick Edit"))
        self.tabs.addTab(self._build_interpolate_tab(), self.tr("Interpolate"))
        self.tabs.addTab(self._build_expression_tab(), self.tr("Expression"))
        calc_layout.addWidget(self.tabs)

        action_row = QtWidgets.QHBoxLayout()
        action_row.setSpacing(4)
        self.btn_preview = QtWidgets.QPushButton(self.tr("Preview"))
        self.btn_clear_preview = QtWidgets.QPushButton(self.tr("Clear"))
        self.btn_apply = QtWidgets.QPushButton(theme_icon("mActionCalculateField.svg"), self.tr("Apply Changes"))
        apply_font = self.btn_apply.font()
        apply_font.setBold(True)
        self.btn_apply.setFont(apply_font)
        action_row.addWidget(self.btn_preview)
        action_row.addWidget(self.btn_clear_preview)
        action_row.addStretch(1)
        action_row.addWidget(self.btn_apply)
        calc_layout.addLayout(action_row)

        self.calc_scroll.setWidget(calc_box)
        bulk_group_layout.addWidget(self.calc_scroll)

        self.splitter.addWidget(top_pane)
        self.splitter.addWidget(self.bulk_group)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([420, 230])

        root.addWidget(self.splitter, stretch=1)

        # --- Status bar ---
        self.lbl_status = QtWidgets.QLabel(self.tr("Ready."))
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("font-size: 11px;")
        root.addWidget(self.lbl_status)

        self.setWidget(container)

    @staticmethod
    def _palette_tone_color(*, error: bool = False, warn: bool = False) -> str:
        app = QtWidgets.QApplication.instance()
        dark = False
        if app is not None:
            base_col = app.palette().color(qt_enum(QtGui.QPalette, "ColorRole", "Base"))
            dark = base_col.lightness() < 128
        if error:
            return "#fca5a5" if dark else "#b91c1c"
        if warn:
            return "#fcd34d" if dark else "#b45309"
        return ""

    def _build_quick_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        layout = QtWidgets.QGridLayout(w)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)

        layout.addWidget(QtWidgets.QLabel(self.tr("Operation:")), 0, 0)
        self.combo_quick_op = QtWidgets.QComboBox()
        self.combo_quick_op.setSizeAdjustPolicy(COMBO_MIN_CONTENTS_WITH_ICON)
        self.combo_quick_op.setMinimumContentsLength(6)
        self.combo_quick_op.addItem(self.tr("Set value (=)"), OP_SET)
        self.combo_quick_op.addItem(self.tr("Add / Offset (+)"), OP_ADD)
        self.combo_quick_op.addItem(self.tr("Multiply (*)"), OP_MULTIPLY)
        self.combo_quick_op.addItem(self.tr("Round (decimals)"), OP_ROUND)
        self.combo_quick_op.addItem(self.tr("Clamp (min / max)"), OP_CLAMP)
        self.combo_quick_op.addItem(self.tr("Copy from axis"), OP_COPY)
        layout.addWidget(self.combo_quick_op, 0, 1, 1, 2)

        self.lbl_q_val1 = QtWidgets.QLabel(self.tr("Value:"))
        self.spin_q_val1 = QgsDoubleSpinBox()
        self.spin_q_val1.setDecimals(6)
        self.spin_q_val1.setRange(-1e12, 1e12)
        self.spin_q_val1.setShowClearButton(False)

        self.lbl_q_val2 = QtWidgets.QLabel(self.tr("Max:"))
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

        self.chk_treat_missing_zero = QtWidgets.QCheckBox(self.tr("Treat missing Z/M as 0"))
        self.chk_treat_missing_zero.setChecked(True)
        layout.addWidget(self.chk_treat_missing_zero, 3, 0, 1, 3)

        self._update_quick_ui()
        return w

    def _build_interpolate_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        layout = QtWidgets.QGridLayout(w)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)

        layout.addWidget(QtWidgets.QLabel(self.tr("Method:")), 0, 0)
        self.combo_interp_mode = QtWidgets.QComboBox()
        self.combo_interp_mode.setSizeAdjustPolicy(COMBO_MIN_CONTENTS_WITH_ICON)
        self.combo_interp_mode.setMinimumContentsLength(6)
        self.combo_interp_mode.addItem(self.tr("By Distance Along Geometry"), "distance")
        self.combo_interp_mode.addItem(self.tr("By Vertex Index (Uniform)"), "index")
        layout.addWidget(self.combo_interp_mode, 0, 1, 1, 3)

        self.chk_interp_endpoints = QtWidgets.QCheckBox(self.tr("Use first & last selected vertex values"))
        self.chk_interp_endpoints.setChecked(True)
        layout.addWidget(self.chk_interp_endpoints, 1, 0, 1, 4)

        layout.addWidget(QtWidgets.QLabel(self.tr("Start:")), 2, 0)
        self.spin_interp_start = QgsDoubleSpinBox()
        self.spin_interp_start.setDecimals(6)
        self.spin_interp_start.setRange(-1e12, 1e12)
        self.spin_interp_start.setShowClearButton(False)
        layout.addWidget(self.spin_interp_start, 2, 1)

        layout.addWidget(QtWidgets.QLabel(self.tr("End:")), 2, 2)
        self.spin_interp_end = QgsDoubleSpinBox()
        self.spin_interp_end.setDecimals(6)
        self.spin_interp_end.setRange(-1e12, 1e12)
        self.spin_interp_end.setValue(10.0)
        self.spin_interp_end.setShowClearButton(False)
        layout.addWidget(self.spin_interp_end, 2, 3)

        self.chk_interp_per_part = QtWidgets.QCheckBox(self.tr("Interpolate each feature / part / ring separately"))
        layout.addWidget(self.chk_interp_per_part, 3, 0, 1, 4)

        self._update_interp_ui()
        return w

    def _build_expression_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(w)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)

        preset_row = QtWidgets.QHBoxLayout()
        preset_row.addWidget(QtWidgets.QLabel(self.tr("Preset:")))
        self.combo_expr_preset = QtWidgets.QComboBox()
        self.combo_expr_preset.setSizeAdjustPolicy(COMBO_MIN_CONTENTS_WITH_ICON)
        self.combo_expr_preset.setMinimumContentsLength(6)
        self.combo_expr_preset.addItem(self.tr("-- Choose preset or enter below --"), "")
        self.combo_expr_preset.addItem(self.tr("Offset Z (+1.0)"), "coalesce(@vertex_z, 0) + 1.0")
        self.combo_expr_preset.addItem(self.tr("Slope by distance (2%)"), "0 + @distance_from_start * 0.02")
        self.combo_expr_preset.addItem(self.tr("Set M = distance from start"), "@distance_from_start")
        self.combo_expr_preset.addItem(self.tr("Set Z = progress (0..100)"), "@progress * 100")
        self.combo_expr_preset.addItem(self.tr("Round current Z (2 decimals)"), "round(@vertex_z, 2)")
        self.combo_expr_preset.addItem(
            self.tr("Sample raster DEM at vertex"),
            "raster_value('DEM', 1, make_point(@vertex_x, @vertex_y))",
        )
        preset_row.addWidget(self.combo_expr_preset, stretch=1)
        layout.addLayout(preset_row)

        self.expr_edit = QgsExpressionLineEdit()
        self.expr_edit.setExpressionDialogTitle(self.tr("Vertex Expression Calculator"))
        self.expr_edit.registerExpressionContextGenerator(self._expr_ctx_generator)
        self.expr_edit.setExpression("coalesce(@vertex_z, 0) + 1.0")
        layout.addWidget(self.expr_edit)

        var_names = ", ".join(f"@{name}" for name, _ in VERTEX_VARIABLE_DESCRIPTIONS[:8])
        self.lbl_expr_vars = QtWidgets.QLabel(
            self.tr("Vertex vars: {0}, @distance_from_start, @total_length, @progress (click ε for all)").format(
                var_names
            )
        )
        self.lbl_expr_vars.setWordWrap(True)
        self.lbl_expr_vars.setStyleSheet("font-size: 11px;")
        layout.addWidget(self.lbl_expr_vars)

        return w

    # ------------------------------------------------------------------
    # Signal wiring
    # ------------------------------------------------------------------
    def _connect_signals(self):
        self.iface.currentLayerChanged.connect(self.set_active_layer)
        self.canvas.mapToolSet.connect(self._on_canvas_map_tool_changed)
        self.canvas.destinationCrsChanged.connect(self._update_canvas_highlights)
        self.visibilityChanged.connect(self._on_visibility_changed)

        self.btn_toggle_edit.clicked.connect(self._on_toggle_editing)
        self.combo_scope.currentIndexChanged.connect(self._on_scope_changed)
        self.btn_pick_feature.toggled.connect(self._on_pick_toggled)
        self.btn_map_select.toggled.connect(self._on_map_select_toggled)
        self.btn_refresh.clicked.connect(self.refresh_vertices)
        self.spin_precision.valueChanged.connect(self._model.set_precision)

        self.btn_sel_expr.clicked.connect(self._on_select_by_expression)
        self.btn_sel_all.clicked.connect(self.table.selectAll)
        self.btn_sel_invert.clicked.connect(self._invert_selection)
        self.btn_sel_clear.clicked.connect(self.table.clearSelection)
        self.btn_zoom_sel.clicked.connect(self._zoom_to_selected)
        self.chk_sync_native.toggled.connect(self._on_sync_native_toggled)

        self.table.selectionModel().selectionChanged.connect(self._on_table_selection_changed)
        self.table.customContextMenuRequested.connect(self._show_table_context_menu)
        self._model.inlineEditRequested.connect(self._on_inline_edit)
        self._model.slopeEditRequested.connect(self._on_slope_inline_edit)
        self._model.radiusEditRequested.connect(self._on_radius_inline_edit)

        self.btn_insert_mid.clicked.connect(self._on_insert_midpoint)
        self.btn_insert_at_dist.clicked.connect(self._on_insert_at_distance)
        self.btn_delete_verts.clicked.connect(self._on_delete_vertices)
        self.btn_reverse_order.clicked.connect(self._on_reverse_order)
        self.btn_flip_arc.clicked.connect(self._on_flip_arc)
        self.btn_toggle_major_minor.clicked.connect(self._on_toggle_major_minor)

        self.combo_axis.currentIndexChanged.connect(self._on_axis_changed)
        self.combo_quick_op.currentIndexChanged.connect(self._update_quick_ui)
        self.chk_interp_endpoints.toggled.connect(self._update_interp_ui)
        self.combo_expr_preset.currentIndexChanged.connect(self._on_expr_preset_selected)

        self.btn_preview.clicked.connect(self._on_preview)
        self.btn_clear_preview.clicked.connect(self._clear_preview)
        self.btn_apply.clicked.connect(self._on_apply)

    # ------------------------------------------------------------------
    # Native QGIS Vertex Editor synchronization
    # ------------------------------------------------------------------
    def _find_native_vertex_editor_table(self) -> Optional[QtWidgets.QTableView]:
        if self._disposed:
            return None
        mw = self.iface.mainWindow() if self.iface is not None else None
        if mw is None:
            return None
        try:
            docks = mw.findChildren(QtWidgets.QDockWidget)
        except RuntimeError:
            return None
        for dock in docks:
            if dock is self:
                continue
            cls_name = dock.metaObject().className() if dock.metaObject() else ""
            obj_name = dock.objectName() or ""
            title = (dock.windowTitle() or "").lower()
            if "vertexeditor" in cls_name.lower() or "vertexeditor" in obj_name.lower() or "vertex editor" in title:
                tbl = dock.findChild(QtWidgets.QTableView)
                if tbl is not None:
                    return tbl
        return None

    def _disconnect_native_vertex_editor(self):
        if self._native_sel_model is not None and not is_deleted(self._native_sel_model):
            try:
                self._native_sel_model.selectionChanged.disconnect(self._on_native_selection_changed)
            except (TypeError, RuntimeError):
                pass
        self._native_sel_model = None
        if self._native_model is not None and not is_deleted(self._native_model):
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
        if self._native_table is not None and not is_deleted(self._native_table):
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
        if self._disposed or is_deleted(self):
            return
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
        if tool is None or is_deleted(tool) or tool is self._pick_tool or tool is self._box_select_tool:
            return False
        tool_name = ""
        try:
            tool_name = (tool.toolName() or "").lower()
        except (AttributeError, RuntimeError):
            tool_name = ""
        cls_name = ""
        try:
            if tool.metaObject() is not None:
                cls_name = (tool.metaObject().className() or "").lower()
        except (AttributeError, RuntimeError):
            cls_name = ""
        return "vertex" in tool_name or "vertex" in cls_name or "node" in cls_name

    def eventFilter(self, obj, event):
        if self._disposed or is_deleted(self):
            return False
        try:
            if (
                not is_deleted(self.canvas)
                and obj is self.canvas.viewport()
                and event.type() == EVENT_MOUSE_RELEASE
                and self.chk_sync_native.isChecked()
            ):
                QtCore.QTimer.singleShot(0, self._attach_native_vertex_editor)
                if event.button() == RIGHT_BUTTON and self._is_native_vertex_tool(self.canvas.mapTool()):
                    pos = QtCore.QPoint(event_pos(event))
                    QtCore.QTimer.singleShot(0, lambda p=pos: self._on_vertex_tool_right_click(p))
        except RuntimeError:
            return False
        return super().eventFilter(obj, event)

    def _schedule_native_model_sync(self, *args):
        if not self._disposed and not is_deleted(self) and self.chk_sync_native.isChecked():
            QtCore.QTimer.singleShot(0, self._on_native_model_changed)

    def _on_native_model_changed(self):
        if self._disposed or self._syncing_from_native or not self.chk_sync_native.isChecked():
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
        if self._disposed or self._layer is None or self.canvas is None or not self.chk_sync_native.isChecked():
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
        if not self._disposed:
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
        if self._disposed or self._syncing_from_native or not self.chk_sync_native.isChecked():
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
                self._set_status(self.tr("Synced {0} vertex row(s) from QGIS Vertex Editor.").format(len(matched_rows)))
        finally:
            self._syncing_from_native = False

    def _try_autoload_feature_at(self, x: float, y: float) -> bool:
        if self._disposed or is_deleted(self) or self._layer is None or is_deleted(self._layer):
            return False
        layer_pt = QgsPointXY(x, y)
        tol = max(1e-6, self.canvas.mapUnitsPerPixel() * 4.0) if not is_deleted(self.canvas) else 1e-4
        canvas_rect = QgsRectangle(x - tol, y - tol, x + tol, y + tol)
        rect = canvas_rect
        xform = self._canvas_to_layer_xform()
        if xform is not None:
            try:
                rect = xform.transformBoundingBox(canvas_rect)
                layer_pt = xform.transform(layer_pt)
            except (RuntimeError, ValueError):
                rect = canvas_rect
        for feat in self._layer.getFeatures(QgsFeatureRequest().setFilterRect(rect)):
            geom = feat.geometry()
            if geom is None or geom.isNull():
                continue
            for v in geom.vertices():
                if math.isclose(v.x(), layer_pt.x(), rel_tol=1e-7, abs_tol=1e-5) and math.isclose(
                    v.y(), layer_pt.y(), rel_tol=1e-7, abs_tol=1e-5
                ):
                    if (
                        feat.id() in self._picked_fids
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

    def select_vertices_by_expression(self, expression_text: str, mode: str = "replace") -> Tuple[bool, str]:
        """Select vertex rows matching a QGIS expression using replace/add/remove/intersect."""
        records = self._model.records()
        if not records:
            msg = self.tr("Load feature vertices first before selecting by expression.")
            self._set_status(msg, warn=True)
            return False, msg

        expr_clean = (expression_text or "").strip()
        if not expr_clean:
            msg = self.tr("Enter a QGIS expression first.")
            self._set_status(msg, error=True)
            return False, msg

        self._last_select_expr = expr_clean
        matched, err = evaluate_expression_selection(
            layer=self._layer,
            records=records,
            feature_map=self._feature_map,
            expression_text=expr_clean,
        )
        if err:
            msg = self.tr("Expression error: {0}").format(err)
            self._set_status(msg, error=True)
            return False, msg

        existing = set(self._selected_row_indices())
        matched_set = set(matched)
        if mode == "add":
            final_rows = sorted(existing | matched_set)
        elif mode == "remove":
            final_rows = sorted(existing - matched_set)
        elif mode == "intersect":
            final_rows = sorted(existing & matched_set)
        else:
            final_rows = sorted(matched_set)

        self._select_table_rows(final_rows, add_mode=False, toggle_mode=False)
        msg = self.tr("Expression matched {0} vertex(es); {1} row(s) selected.").format(
            len(matched_set), len(final_rows)
        )
        self._set_status(msg)
        return True, msg

    def _build_select_by_expression_dialog(
        self,
    ) -> Tuple[QgsExpressionBuilderDialog, QtWidgets.QComboBox]:
        ctx = self._expr_ctx_generator.createExpressionContext()
        dlg = QgsExpressionBuilderDialog(
            self._layer,
            self._last_select_expr or "@vertex_z < 0",
            self,
            "generic",
            ctx,
        )
        dlg.setWindowTitle(self.tr("Select Vertices by Expression"))
        dlg.setExpectedOutputFormat(self.tr("Boolean (true to select vertex)"))

        mode_row_w = QtWidgets.QWidget(dlg)
        mode_layout = QtWidgets.QHBoxLayout(mode_row_w)
        mode_layout.setContentsMargins(0, 0, 0, 0)
        mode_layout.addWidget(QtWidgets.QLabel(self.tr("Selection:"), mode_row_w))
        combo_mode = QtWidgets.QComboBox(mode_row_w)
        combo_mode.addItem(self.tr("New selection"), "replace")
        combo_mode.addItem(self.tr("Add to current selection"), "add")
        combo_mode.addItem(self.tr("Remove from current selection"), "remove")
        combo_mode.addItem(self.tr("Filter current selection"), "intersect")
        mode_layout.addWidget(combo_mode, 1)

        grid = dlg.layout()
        btn_box = dlg.findChild(QtWidgets.QDialogButtonBox)
        if isinstance(grid, QtWidgets.QGridLayout):
            btn_idx = grid.indexOf(btn_box) if btn_box is not None else -1
            if btn_idx >= 0:
                r, c, rs, cs = grid.getItemPosition(btn_idx)
                grid.removeWidget(btn_box)
                grid.addWidget(mode_row_w, r, 0, 1, max(1, cs))
                grid.addWidget(btn_box, r + 1, c, rs, cs)
            else:
                grid.addWidget(mode_row_w, grid.rowCount(), 0)
        return dlg, combo_mode

    def _on_select_by_expression(self):
        if self._model.rowCount() == 0:
            self._set_status(self.tr("Load feature vertices first before selecting by expression."), warn=True)
            return

        dlg, combo_mode = self._build_select_by_expression_dialog()
        if exec_dialog(dlg) == DIALOG_ACCEPTED:
            self.select_vertices_by_expression(
                dlg.expressionText(),
                mode=str(combo_mode.currentData() or "replace"),
            )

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
                self._box_select_tool = _CanvasBoxSelectMapTool(
                    self.canvas,
                    lambda rect, is_drag, point, add_mode, toggle_mode: self.select_vertices_in_map_rect(
                        rect, add_mode=add_mode, toggle_mode=toggle_mode
                    ),
                    border_color=QtGui.QColor(37, 99, 235, 180),
                    fill_color=QtGui.QColor(59, 130, 246, 40),
                    click_tol_px=10.0,
                )
                self._box_select_tool.deactivated.connect(self._on_map_select_deactivated)
            self.canvas.setMapTool(self._box_select_tool)
            self._set_status(
                self.tr("Click or drag a rectangle on the map to select vertex rows (Shift=add, Ctrl/Cmd=toggle).")
            )
        else:
            if (
                self._box_select_tool is not None
                and not is_deleted(self.canvas)
                and self.canvas.mapTool() is self._box_select_tool
            ):
                if self._prev_map_tool is not None and not is_deleted(self._prev_map_tool):
                    try:
                        self.canvas.setMapTool(self._prev_map_tool)
                    except RuntimeError:
                        self.canvas.unsetMapTool(self._box_select_tool)
                else:
                    self.canvas.unsetMapTool(self._box_select_tool)
            self._prev_map_tool = None

    def _on_map_select_deactivated(self):
        if self._disposed or is_deleted(self):
            return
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
        if self._disposed or is_deleted(self):
            return
        if self._layer is None or is_deleted(self._layer) or self._model.rowCount() == 0:
            self._set_status(self.tr("Load feature vertices first before selecting on map."), warn=True)
            return

        layer_rect = map_rect
        xform = self._canvas_to_layer_xform()
        if xform is not None:
            try:
                layer_rect = xform.transformBoundingBox(map_rect)
            except (RuntimeError, ValueError):
                layer_rect = map_rect

        matched = []
        for row, rec in enumerate(self._model.records()):
            if layer_rect.contains(QgsPointXY(rec.x, rec.y)):
                matched.append(row)

        self._select_table_rows(matched, add_mode=add_mode, toggle_mode=toggle_mode)
        self._set_status(self.tr("Selected {0} vertex row(s) from map.").format(len(self._selected_row_indices())))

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
        if self._disposed or is_deleted(self):
            return
        self._initial_loaded = True
        if self._layer is layer:
            return
        self._disconnect_layer_signals()
        self._picked_fid = None
        if (
            isinstance(layer, QgsVectorLayer)
            and not is_deleted(layer)
            and layer.type() == VECTOR_LAYER_TYPE
            and layer.isValid()
        ):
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
        if self._layer is None or is_deleted(self._layer):
            self._layer = None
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
        if self._disposed or is_deleted(self):
            return
        self._layer = None
        self._picked_fid = None
        self._update_layer_ui_state()
        self.refresh_vertices()

    def _on_editing_state_changed(self):
        if self._disposed or is_deleted(self):
            return
        self._update_layer_ui_state()
        self._schedule_refresh()

    def _schedule_refresh(self, *args):
        if self._disposed or self._refresh_pending or self._suppress_geometry_refresh:
            return
        self._refresh_pending = True
        QtCore.QTimer.singleShot(0, self._run_scheduled_refresh)

    def _run_scheduled_refresh(self):
        self._refresh_pending = False
        if not self._disposed and not is_deleted(self):
            self.refresh_vertices()

    def _update_layer_ui_state(self):
        if self._layer is None or is_deleted(self._layer):
            self.lbl_layer.setText(self.tr("No vector layer active"))
            self.btn_toggle_edit.setEnabled(False)
            self.btn_toggle_edit.setChecked(False)
            if self.btn_pick_feature.isChecked():
                self.btn_pick_feature.setChecked(False)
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
        self.btn_toggle_edit.setText(self.tr("Editing") if editable else self.tr("Edit"))
        self.btn_toggle_edit.blockSignals(False)
        self.btn_pick_feature.setEnabled(True)
        self._model.set_editable(editable)
        self._update_action_buttons(editable)
        self._update_2d_notice()

    def _update_counts(self):
        feat_count = len(self._feature_map)
        self.lbl_feature_count.setText(
            self.tr("1 feature") if feat_count == 1 else self.tr("{0} features").format(feat_count)
        )
        total_v = self._model.rowCount()
        sel_v = len(self._selected_row_indices())
        self.lbl_vertex_count.setText(self.tr("{0}/{1} sel").format(sel_v, total_v))
        self.combo_target_rows.setItemText(0, self.tr("Selected rows ({0})").format(sel_v))
        self.combo_target_rows.setItemText(1, self.tr("All listed rows ({0})").format(total_v))

    def _has_any_curve_vertex(self) -> bool:
        return any(r.is_curve_vertex for r in self._model.records())

    def _has_selected_curve_vertex(self) -> bool:
        for row in self._selected_row_indices():
            rec = self._model.record_at(row)
            if rec is not None and rec.is_curve_vertex:
                return True
        return False

    def _update_action_buttons(self, editable: bool):
        has_rows = self._model.rowCount() > 0
        has_curves = self._has_any_curve_vertex()
        has_sel_curve = self._has_selected_curve_vertex()
        if not has_rows and self.btn_map_select.isChecked():
            self.btn_map_select.setChecked(False)
        self.btn_map_select.setEnabled(self._layer is not None and has_rows)
        self.btn_map_select.setToolTip(
            self.tr(
                "Vertex select tool: click or drag a box on the map to select vertex rows among loaded features (Shift=add, Ctrl/Cmd=toggle)"
            )
            if has_rows
            else self.tr("Load feature(s) first before selecting vertices on the map")
        )
        self.btn_sel_expr.setEnabled(has_rows)
        self.btn_sel_all.setEnabled(has_rows)
        self.btn_sel_invert.setEnabled(has_rows)
        self.btn_sel_clear.setEnabled(has_rows)
        self.btn_zoom_sel.setEnabled(has_rows)
        self.btn_apply.setEnabled(editable and has_rows)
        self.btn_preview.setEnabled(has_rows)
        self.btn_clear_preview.setEnabled(has_rows and bool(self._preview_results))
        self.btn_insert_mid.setEnabled(editable and has_rows)
        self.btn_insert_at_dist.setEnabled(editable and has_rows)
        self.btn_delete_verts.setEnabled(editable and has_rows)
        self.btn_reverse_order.setEnabled(editable and has_rows)
        self._curve_sep.setVisible(has_curves)
        self.btn_flip_arc.setVisible(has_curves)
        self.btn_flip_arc.setEnabled(editable and has_sel_curve)
        self.btn_toggle_major_minor.setVisible(has_curves)
        self.btn_toggle_major_minor.setEnabled(editable and has_sel_curve)
        self._update_counts()

    def _on_toggle_editing(self, checked: bool):
        if self._layer is None:
            return
        if checked and not self._layer.isEditable():
            if not self._layer.startEditing():
                self._set_status(self.tr("Could not start editing on this layer."), error=True)
        elif not checked and self._layer.isEditable():
            if self._layer.isModified():
                reply = QtWidgets.QMessageBox.question(
                    self,
                    self.tr("Save Layer Edits"),
                    self.tr("Save pending edits to '{0}' before stopping editing?").format(self._layer.name()),
                    MSG_YES | MSG_NO | MSG_CANCEL,
                    MSG_YES,
                )
                if reply == MSG_CANCEL:
                    self._update_layer_ui_state()
                    return
                if reply == MSG_YES:
                    if not self._layer.commitChanges():
                        self._set_status(
                            self.tr("Commit failed: {0}").format("; ".join(self._layer.commitErrors())),
                            error=True,
                        )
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
                self.tr("Select a vector layer in the Layers panel to inspect and bulk edit vertices.")
            )
            self._set_status(self.tr("Select a vector layer to inspect and bulk edit vertices."))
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
                    self.tr(
                        "No features selected.\n"
                        "Select feature(s) on the map, or right-click a feature with QGIS's Vertex Tool."
                    )
                )
                self._set_status(self.tr("No features selected. Select feature(s) or right-click a feature."))
                return
        elif scope == self.SCOPE_PICKED:
            if not self._picked_fids:
                self._feature_map = {}
                self._model.set_records([], editable=self._layer.isEditable())
                self._clear_canvas_highlights()
                self._update_column_visibility()
                self._update_action_buttons(self._layer.isEditable())
                self._set_empty_hint(
                    self.tr(
                        "Right-click or Feature Select feature(s) on the map to load their vertices\n"
                        "(using QGIS's Vertex Tool or click/box-drag with Feature Select above)."
                    )
                )
                self._set_status(
                    self.tr("Right-click a feature (or click/box-drag with Feature Select) to load its vertices.")
                )
                return
            fetched = {
                f.id(): f
                for f in self._layer.getFeatures(QgsFeatureRequest().setFilterFids(self._picked_fids))
                if f.isValid()
            }
            self._picked_fids = [fid for fid in self._picked_fids if fid in fetched]
            features = [fetched[fid] for fid in self._picked_fids]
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
                    self.tr("Showing first {0} features (~{1} vertices limit).").format(
                        len(features), MAX_ALL_FEATURES_VERTICES
                    ),
                    warn=True,
                )

        records, feature_map = extract_vertices_from_features(features)
        self._feature_map = feature_map
        self._model.set_records(records, editable=self._layer.isEditable())
        if records:
            self.table_stack.setCurrentIndex(1)
        else:
            self._set_empty_hint(self.tr("No vertices found in the current feature scope."))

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
            if self._layer.isEditable():
                self._set_status(
                    self.tr("Loaded {0} vertex(es) from {1} feature(s).").format(len(records), len(feature_map))
                )
            else:
                self._set_status(
                    self.tr("Loaded {0} vertex(es) from {1} feature(s) (click Edit to modify).").format(
                        len(records), len(feature_map)
                    )
                )

    # ------------------------------------------------------------------
    # Map feature picker
    # ------------------------------------------------------------------
    @property
    def _picked_fid(self) -> Optional[int]:
        return self._picked_fids[0] if self._picked_fids else None

    @_picked_fid.setter
    def _picked_fid(self, fid: Optional[int]):
        self._picked_fids = [] if fid is None else [fid]

    def _on_pick_toggled(self, active: bool):
        if active:
            if self._layer is None:
                self.btn_pick_feature.setChecked(False)
                return
            if self.btn_map_select.isChecked():
                self.btn_map_select.setChecked(False)
            self._prev_map_tool = self.canvas.mapTool()
            if self._pick_tool is None:
                self._pick_tool = _CanvasBoxSelectMapTool(
                    self.canvas,
                    lambda rect, is_drag, point, add_mode, toggle_mode: self._pick_features_in_map_rect(
                        rect,
                        is_drag=is_drag,
                        click_point=point,
                        add_mode=add_mode,
                        toggle_mode=toggle_mode,
                        switch_to_picked=True,
                    ),
                    border_color=QtGui.QColor(217, 119, 6, 200),
                    fill_color=QtGui.QColor(245, 158, 11, 40),
                    click_tol_px=14.0,
                )
                self._pick_tool.deactivated.connect(self._on_pick_tool_deactivated)
            self.canvas.setMapTool(self._pick_tool)
            self._set_status(
                self.tr("Click or drag a rectangle on the map to load feature(s) (Shift=add, Ctrl/Cmd=toggle).")
            )
        else:
            if self._pick_tool is not None and not is_deleted(self.canvas) and self.canvas.mapTool() is self._pick_tool:
                if self._prev_map_tool is not None and not is_deleted(self._prev_map_tool):
                    try:
                        self.canvas.setMapTool(self._prev_map_tool)
                    except RuntimeError:
                        self.canvas.unsetMapTool(self._pick_tool)
                else:
                    self.canvas.unsetMapTool(self._pick_tool)
            self._prev_map_tool = None

    def _on_pick_tool_deactivated(self):
        if self._disposed or is_deleted(self):
            return
        if self.btn_pick_feature.isChecked():
            self.btn_pick_feature.blockSignals(True)
            self.btn_pick_feature.setChecked(False)
            self.btn_pick_feature.blockSignals(False)

    def _pick_feature_at_map_point(self, point: QgsPointXY, switch_to_picked: bool = True) -> bool:
        if self._disposed or is_deleted(self) or self._layer is None or is_deleted(self._layer):
            return False
        tol = max(1e-6, self.canvas.mapUnitsPerPixel() * 14.0) if not is_deleted(self.canvas) else 1e-4
        canvas_rect = QgsRectangle(point.x() - tol, point.y() - tol, point.x() + tol, point.y() + tol)
        return self._pick_features_in_map_rect(
            canvas_rect,
            is_drag=False,
            click_point=point,
            switch_to_picked=switch_to_picked,
        )

    def _pick_features_in_map_rect(
        self,
        map_rect: QgsRectangle,
        is_drag: bool = True,
        click_point: Optional[QgsPointXY] = None,
        add_mode: bool = False,
        toggle_mode: bool = False,
        switch_to_picked: bool = True,
    ) -> bool:
        if self._disposed or is_deleted(self) or self._layer is None or is_deleted(self._layer):
            return False

        layer_rect = map_rect
        layer_pt = click_point
        xform = self._canvas_to_layer_xform()
        if xform is not None:
            try:
                layer_rect = xform.transformBoundingBox(map_rect)
                if click_point is not None:
                    layer_pt = xform.transform(click_point)
            except (RuntimeError, ValueError):
                layer_rect = map_rect
                layer_pt = click_point

        candidates: List[QgsFeature] = []
        for feat in self._layer.getFeatures(QgsFeatureRequest().setFilterRect(layer_rect)):
            geom = feat.geometry()
            if geom is None or geom.isNull() or geom.isEmpty():
                continue
            if geom.intersects(layer_rect):
                candidates.append(feat)

        if not candidates:
            if not add_mode and not toggle_mode:
                msg = (
                    self.tr("No features found in selection box.")
                    if is_drag
                    else self.tr("No feature found at clicked location.")
                )
                self._set_status(msg, warn=True)
            return False

        if is_drag or layer_pt is None:
            matched_fids = sorted(feat.id() for feat in candidates)
        else:
            click_geom = QgsGeometry.fromPointXY(layer_pt)
            best_feat = min(candidates, key=lambda f: f.geometry().distance(click_geom))
            matched_fids = [best_feat.id()]

        if add_mode:
            existing = set(self._picked_fids)
            updated = list(self._picked_fids)
            for fid in matched_fids:
                if fid not in existing:
                    updated.append(fid)
                    existing.add(fid)
            self._picked_fids = updated
        elif toggle_mode:
            matched_set = set(matched_fids)
            existing = set(self._picked_fids)
            updated = [fid for fid in self._picked_fids if fid not in matched_set]
            for fid in matched_fids:
                if fid not in existing:
                    updated.append(fid)
            self._picked_fids = updated
        else:
            self._picked_fids = matched_fids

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
        if self._disposed or is_deleted(self):
            return
        self._update_canvas_highlights()
        self._update_interp_endpoint_defaults()
        editable = self._layer is not None and not is_deleted(self._layer) and self._layer.isEditable()
        self._update_action_buttons(editable)

    # ------------------------------------------------------------------
    # Column visibility menu & persistence
    # ------------------------------------------------------------------
    def _default_column_preferences(self) -> Dict[int, Optional[bool]]:
        prefs: Dict[int, Optional[bool]] = {}
        for col in VertexTableModel.USER_TOGGLEABLE_COLUMNS:
            if col in (VertexTableModel.COL_Z, VertexTableModel.COL_M, VertexTableModel.COL_RADIUS):
                prefs[col] = None  # Auto-show when geometry has Z/M/curves or targeted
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
        serialized = {str(col): ("auto" if val is None else bool(val)) for col, val in self._col_visibility.items()}
        settings.setValue("columnVisibility", serialized)

    def _build_columns_menu(self) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        menu.aboutToShow.connect(self._sync_columns_menu_checks)
        titles = VertexTableModel.header_titles()
        for col in VertexTableModel.USER_TOGGLEABLE_COLUMNS:
            title = titles[col]
            act = QAction(title, menu)
            act.setCheckable(True)
            act.triggered.connect(lambda checked, c=col: self.set_column_visible(c, checked))
            menu.addAction(act)
            self._col_actions[col] = act

        menu.addSeparator()
        dec_container = QtWidgets.QWidget(menu)
        dec_layout = QtWidgets.QHBoxLayout(dec_container)
        dec_layout.setContentsMargins(8, 4, 8, 4)
        dec_layout.setSpacing(6)
        lbl_dec = QtWidgets.QLabel(self.tr("Decimals:"), dec_container)
        self.spin_precision = QgsSpinBox(dec_container)
        self.spin_precision.setRange(0, 10)
        self.spin_precision.setValue(6)
        self.spin_precision.setShowClearButton(False)
        self.spin_precision.setToolTip(self.tr("Coordinate display decimal places"))
        dec_layout.addWidget(lbl_dec)
        dec_layout.addWidget(self.spin_precision)
        dec_action = QtWidgets.QWidgetAction(menu)
        dec_action.setDefaultWidget(dec_container)
        menu.addAction(dec_action)

        menu.addSeparator()
        act_show_all = QAction(self.tr("Show All Columns"), menu)
        act_show_all.triggered.connect(self._show_all_columns)
        menu.addAction(act_show_all)

        act_reset = QAction(self.tr("Reset Default Columns"), menu)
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
        exec_dialog(self._columns_menu, global_pos)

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
        auto_radius = axis == "RADIUS" or any(r.is_curve_vertex for r in recs)
        has_preview = bool(self._preview_results)

        for col in VertexTableModel.USER_TOGGLEABLE_COLUMNS:
            pref = self._col_visibility.get(col, True)
            if pref is None:
                if col == VertexTableModel.COL_Z:
                    visible = auto_z
                elif col == VertexTableModel.COL_M:
                    visible = auto_m
                elif col == VertexTableModel.COL_RADIUS:
                    visible = auto_radius
                else:
                    visible = True
            else:
                visible = bool(pref)
            self.table.setColumnHidden(col, not visible)

        self.table.setColumnHidden(VertexTableModel.COL_PREVIEW, not has_preview)
        self.table.setColumnHidden(VertexTableModel.COL_DELTA, not has_preview)
        self._update_counts()

    def _clear_canvas_highlights(self):
        scene = None
        if self.canvas is not None:
            try:
                scene = self.canvas.scene()
            except RuntimeError:
                scene = None
        for marker in self._markers:
            try:
                marker.hide()
                if scene is not None:
                    scene.removeItem(marker)
            except RuntimeError:
                pass
        self._markers.clear()
        for rb in self._rubber_bands:
            try:
                rb.reset(POINT_GEOMETRY)
                rb.hide()
                if scene is not None:
                    scene.removeItem(rb)
            except RuntimeError:
                pass
        self._rubber_bands.clear()
        if not is_deleted(self.canvas):
            try:
                vp = self.canvas.viewport()
                if not is_deleted(vp):
                    vp.update()
            except RuntimeError:
                pass

    def _build_crs_xform(self, canvas_to_layer: bool) -> Optional[QgsCoordinateTransform]:
        if self._layer is None or is_deleted(self._layer) or is_deleted(self.canvas):
            return None
        try:
            canvas_crs = self.canvas.mapSettings().destinationCrs()
            layer_crs = self._layer.crs()
            src_crs, dst_crs = (canvas_crs, layer_crs) if canvas_to_layer else (layer_crs, canvas_crs)
            if src_crs.isValid() and dst_crs.isValid() and src_crs != dst_crs:
                return QgsCoordinateTransform(src_crs, dst_crs, QgsProject.instance())
        except (AttributeError, RuntimeError):
            return None
        return None

    def _canvas_to_layer_xform(self) -> Optional[QgsCoordinateTransform]:
        return self._build_crs_xform(canvas_to_layer=True)

    def _layer_to_canvas_xform(self) -> Optional[QgsCoordinateTransform]:
        return self._build_crs_xform(canvas_to_layer=False)

    def _update_canvas_highlights(self):
        self._clear_canvas_highlights()
        if (
            self._disposed
            or is_deleted(self)
            or not self.isVisible()
            or self._layer is None
            or is_deleted(self._layer)
            or is_deleted(self.canvas)
        ):
            return
        recs = self._model.records()
        if not recs:
            return

        selected_rows = set(self._selected_row_indices())
        xform = self._layer_to_canvas_xform()

        # Deduplicate coincident canvas coordinates so shared vertices never stack semi-transparent halos
        selected_map: Dict[Tuple[float, float], QgsPointXY] = {}
        unselected_map: Dict[Tuple[float, float], QgsPointXY] = {}
        for row, rec in enumerate(recs):
            pt = QgsPointXY(rec.x, rec.y)
            if xform is not None:
                try:
                    pt = xform.transform(pt)
                except (RuntimeError, ValueError):
                    pt = QgsPointXY(rec.x, rec.y)
            key = (round(pt.x(), 9), round(pt.y(), 9))
            if row in selected_rows:
                selected_map.setdefault(key, pt)
            else:
                unselected_map.setdefault(key, pt)

        unselected_pts = list(unselected_map.values())
        selected_pts = list(selected_map.values())

        # Follow QGIS Vertex Editor styling: hollow red unselected (8px) & hollow blue selected (12px)
        # so coincident unselected vertices remain visible inside selected circles
        hollow = QtGui.QColor(0, 0, 0, 0)
        groups = (
            (unselected_pts, QtGui.QColor(220, 38, 38), hollow, 8, 100.0),
            (selected_pts, QtGui.QColor(29, 78, 216), hollow, 12, 101.0),
        )
        for pts, stroke, fill, icon_size, z_val in groups:
            if not pts:
                continue
            if len(pts) <= MAX_INDIVIDUAL_MARKERS:
                for pt in pts:
                    m = QgsVertexMarker(self.canvas)
                    m.setColor(stroke)
                    m.setFillColor(fill)
                    m.setIconSize(icon_size)
                    m.setPenWidth(2)
                    m.setIconType(MARKER_CIRCLE)
                    m.setZValue(z_val)
                    m.setCenter(pt)
                    self._markers.append(m)
            else:
                rb = QgsRubberBand(self.canvas, POINT_GEOMETRY)
                rb.setColor(stroke)
                rb.setFillColor(fill)
                rb.setWidth(2)
                rb.setIcon(RB_ICON_CIRCLE)
                rb.setIconSize(icon_size)
                rb.setZValue(z_val)
                last_idx = len(pts) - 1
                for idx, pt in enumerate(pts):
                    rb.addPoint(pt, idx == last_idx)
                self._rubber_bands.append(rb)
        try:
            vp = self.canvas.viewport()
            if vp is not None:
                vp.update()
        except RuntimeError:
            pass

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
            rect = QgsRectangle(
                rect.xMinimum() - buf, rect.yMinimum() - buf, rect.xMaximum() + buf, rect.yMaximum() + buf
            )
        else:
            rect.scale(1.2)

        xform = self._layer_to_canvas_xform()
        if xform is not None:
            try:
                rect = xform.transformBoundingBox(rect)
            except (RuntimeError, ValueError):
                rect = rect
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
                self.tr(
                    "Note: Layer geometry type lacks {0}. Editing {0} promotes geometries in the edit buffer; some file formats (e.g. 2D Shapefile) may drop {0} when saved."
                ).format(dim)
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
            self.lbl_q_val1.setText(self.tr("Source:"))
        elif is_clamp:
            self.lbl_q_val1.setText(self.tr("Min:"))
            self.lbl_q_val2.setText(self.tr("Max:"))
        elif is_round:
            self.lbl_q_val1.setText(self.tr("Decimals:"))
            self.spin_q_val1.setDecimals(0)
            self.spin_q_val1.setRange(0, 12)
            self.spin_q_val1.setValue(2)
        else:
            self.lbl_q_val1.setText(self.tr("Value:"))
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
    def _compute_current_plan(
        self,
    ) -> Tuple[Optional[Dict[int, Tuple[str, Optional[float], Optional[str]]]], Optional[str]]:
        target_rows = self._target_row_indices()
        if not target_rows:
            return None, self.tr("Select at least one row (or switch Apply to 'All listed rows').")

        axis = self._target_axis_key()
        tab_idx = self.tabs.currentIndex()
        records = self._model.records()
        calc_rows = target_rows
        if axis == "RADIUS":
            curve_rows = [r for r in target_rows if records[r].is_curve_vertex]
            if not curve_rows:
                return None, self.tr("No curve midpoint vertices in the target rows.")
            calc_rows = curve_rows

        if tab_idx == 0:
            op = self.combo_quick_op.currentData()
            results = compute_quick_edit(
                records=records,
                target_rows=calc_rows,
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
                target_rows=calc_rows,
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
                return None, self.tr("Enter a QGIS expression first.")
            results, parser_err = compute_expression_edit(
                layer=self._layer,
                records=records,
                feature_map=self._feature_map,
                target_rows=calc_rows,
                axis=axis,
                expression_text=expr_text,
            )
            if parser_err:
                return None, self.tr("Expression error: {0}").format(parser_err)

        if axis in ("SLOPE_BEHIND", "SLOPE_AHEAD"):
            direction = "behind" if axis == "SLOPE_BEHIND" else "ahead"
            results = compute_chained_slope_updates(records, results, direction=direction)
        elif axis == "RADIUS":
            results = validate_radius_updates(records, results)

        return results, None

    def _on_preview(self):
        results, err = self._compute_current_plan()
        if err:
            self._set_status(err, error=True)
            return
        if not results:
            self._set_status(self.tr("No vertices matched the target scope."), warn=True)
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
                self.tr("Preview ready: {0} valid, {1} error(s) — hover ERR cells for details.").format(
                    ok_count, err_count
                ),
                warn=True,
            )
        else:
            self._set_status(
                self.tr("Preview ready for {0} vertex(es) on {1}. Click Apply Changes to commit.").format(
                    ok_count, self._preview_axis
                )
            )

    def _clear_preview(self):
        self._preview_results.clear()
        self._preview_axis = None
        self._model.clear_preview()
        self._update_column_visibility()
        self._update_action_buttons(self._layer is not None and self._layer.isEditable())
        self._set_status(self.tr("Preview cleared."))

    def _on_apply(self):
        if self._layer is None or not self._layer.isEditable():
            self._set_status(self.tr("Enable editing on the layer before applying changes."), error=True)
            return

        results, err = self._compute_current_plan()
        if err:
            self._set_status(err, error=True)
            return
        if not results:
            self._set_status(self.tr("No vertices to update."), warn=True)
            return

        axis_key = self._target_axis_key()
        apply_axis = "Z" if axis_key in ("SLOPE_BEHIND", "SLOPE_AHEAD") else axis_key
        updates = {row: val for row, (_, val, r_err) in results.items() if val is not None and not r_err}
        err_count = sum(1 for _, _, r_err in results.values() if r_err)

        if not updates:
            self._set_status(
                self.tr("Cannot apply: all {0} targeted vertex(es) produced errors.").format(err_count),
                error=True,
            )
            return

        tab_name = self.tabs.tabText(self.tabs.currentIndex())
        cmd_text = self.tr("Vertex {0} ({1})").format(tab_name, self.combo_axis.currentText())
        self._suppress_geometry_refresh = True
        try:
            if axis_key == "RADIUS":
                ok, msg, _ = apply_radius_updates(
                    layer=self._layer,
                    records=self._model.records(),
                    updates_by_row=updates,
                    command_text=cmd_text,
                )
            else:
                ok, msg, _ = apply_axis_updates(
                    layer=self._layer,
                    records=self._model.records(),
                    updates_by_row=updates,
                    axis=apply_axis,
                    command_text=cmd_text,
                )
            if ok:
                if not is_deleted(self.canvas):
                    self.canvas.refresh()
                self.refresh_vertices()
                if err_count:
                    self._set_status(self.tr("{0} ({1} skipped due to errors)").format(msg, err_count))
                else:
                    self._set_status(msg)
            else:
                self._set_status(msg, error=True)
        finally:
            self._suppress_geometry_refresh = False

    # ------------------------------------------------------------------
    # Inline & structural vertex edits
    # ------------------------------------------------------------------
    def _finish_sync_geometry_edit(self, ok: bool, success_msg: str, fail_msg: str):
        if ok:
            if not is_deleted(self.canvas):
                self.canvas.refresh()
            self.refresh_vertices()
            self._set_status(success_msg)
        else:
            self._set_status(fail_msg, error=True)

    def _on_inline_edit(self, row: int, axis: str, new_val: float):
        if self._layer is None or not self._layer.isEditable():
            return
        self._suppress_geometry_refresh = True
        try:
            ok, msg, _ = apply_axis_updates(
                layer=self._layer,
                records=self._model.records(),
                updates_by_row={row: new_val},
                axis=axis,
                command_text=self.tr("Edit vertex {0}").format(axis),
            )
            self._finish_sync_geometry_edit(ok, self.tr("Updated vertex {0} to {1}.").format(axis, new_val), msg)
        finally:
            self._suppress_geometry_refresh = False

    def _on_slope_inline_edit(self, row: int, direction: str, slope_pct: float):
        if self._layer is None or not self._layer.isEditable():
            return
        self._suppress_geometry_refresh = True
        try:
            ok, msg, _ = apply_slope_edit(
                layer=self._layer,
                records=self._model.records(),
                row=row,
                direction=direction,
                slope_pct=slope_pct,
            )
            label = self.tr("Slope Behind") if direction == "behind" else self.tr("Slope Ahead")
            self._finish_sync_geometry_edit(
                ok, self.tr("Updated {0} to {1:.3f}% ({2}).").format(label, slope_pct, msg), msg
            )
        finally:
            self._suppress_geometry_refresh = False

    def _on_radius_inline_edit(self, row: int, new_radius: float):
        if self._layer is None or not self._layer.isEditable():
            return
        self._suppress_geometry_refresh = True
        try:
            ok, msg, _ = apply_radius_edit(
                layer=self._layer,
                records=self._model.records(),
                row=row,
                new_radius=new_radius,
            )
            self._finish_sync_geometry_edit(
                ok, self.tr("Updated radius to {0:.4f} ({1}).").format(new_radius, msg), msg
            )
        finally:
            self._suppress_geometry_refresh = False

    def _on_insert_midpoint(self):
        rows = self._selected_row_indices()
        self._suppress_geometry_refresh = True
        try:
            ok, msg = insert_midpoint_vertices(self._layer, self._model.records(), rows)
            self._finish_sync_geometry_edit(ok, msg, msg)
        finally:
            self._suppress_geometry_refresh = False

    def _on_delete_vertices(self):
        rows = self._selected_row_indices()
        self._suppress_geometry_refresh = True
        try:
            ok, msg = delete_selected_vertices(self._layer, self._model.records(), rows)
            self._finish_sync_geometry_edit(ok, msg, msg)
        finally:
            self._suppress_geometry_refresh = False

    def _on_reverse_order(self):
        rows = self._selected_row_indices() or list(range(self._model.rowCount()))
        self._suppress_geometry_refresh = True
        try:
            ok, msg = reverse_ring_order(self._layer, self._model.records(), rows)
            self._finish_sync_geometry_edit(ok, msg, msg)
        finally:
            self._suppress_geometry_refresh = False

    def _on_flip_arc(self):
        rows = self._selected_row_indices()
        self._suppress_geometry_refresh = True
        try:
            ok, msg = flip_curve_arcs(self._layer, self._model.records(), rows)
            self._finish_sync_geometry_edit(ok, msg, msg)
        finally:
            self._suppress_geometry_refresh = False

    def _on_toggle_major_minor(self):
        rows = self._selected_row_indices()
        self._suppress_geometry_refresh = True
        try:
            ok, msg = toggle_curve_major_minor(self._layer, self._model.records(), rows)
            self._finish_sync_geometry_edit(ok, msg, msg)
        finally:
            self._suppress_geometry_refresh = False

    def _on_insert_at_distance(self):
        if self._layer is None or not self._layer.isEditable():
            self._set_status(self.tr("Layer must be in edit mode."), error=True)
            return
        records = self._model.records()
        if not records:
            self._set_status(self.tr("Load feature vertices first."), warn=True)
            return

        sel_rows = self._selected_row_indices()
        anchor_rec = self._model.record_at(sel_rows[0]) if sel_rows else records[0]
        ring_len = anchor_rec.total_length if anchor_rec is not None else 0.0
        default_dist = 0.5 * ring_len if ring_len > 0.0 else 1.0
        if sel_rows and anchor_rec is not None and anchor_rec.segment_length_next > 0.0:
            default_dist = anchor_rec.distance_from_start + 0.5 * anchor_rec.segment_length_next

        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(self.tr("Add Vertex at Distance"))
        form = QtWidgets.QFormLayout(dlg)

        spin_dist = QgsDoubleSpinBox(dlg)
        spin_dist.setDecimals(6)
        spin_dist.setRange(-1e12, 1e12)
        spin_dist.setValue(default_dist)
        spin_dist.setShowClearButton(False)
        form.addRow(self.tr("2D Distance:"), spin_dist)

        combo_ref = QtWidgets.QComboBox(dlg)
        combo_ref.addItem(self.tr("From start of part/ring"), False)
        combo_ref.addItem(self.tr("Offset from selected vertex"), True)
        if not sel_rows:
            combo_ref.setEnabled(False)
        form.addRow(self.tr("Reference:"), combo_ref)

        hint_lbl = QtWidgets.QLabel(self.tr("Part/ring total 2D length: {0:.4f}").format(ring_len), dlg)
        hint_lbl.setStyleSheet("font-size: 11px;")
        form.addRow(hint_lbl)

        buttons = QtWidgets.QDialogButtonBox(BTN_OK | BTN_CANCEL, dlg)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)

        if exec_dialog(dlg) != DIALOG_ACCEPTED:
            return

        from_sel = bool(combo_ref.currentData())
        self._suppress_geometry_refresh = True
        try:
            ok, msg = insert_vertex_at_distance(
                layer=self._layer,
                records=records,
                target_rows=sel_rows,
                distance=spin_dist.value(),
                from_selected=from_sel,
            )
            self._finish_sync_geometry_edit(ok, msg, msg)
        finally:
            self._suppress_geometry_refresh = False

    def _show_table_context_menu(self, pos: QtCore.QPoint):
        menu = QtWidgets.QMenu(self)
        editable = self._layer is not None and self._layer.isEditable()
        has_rows = self._model.rowCount() > 0
        has_sel = bool(self._selected_row_indices())
        has_sel_curve = self._has_selected_curve_vertex()

        act_mid = menu.addAction(theme_icon("mActionAdd.svg"), self.tr("Insert Midpoint"), self._on_insert_midpoint)
        act_mid.setEnabled(editable and has_sel)

        act_dist = menu.addAction(
            theme_icon("mActionSplitFeatures.svg"),
            self.tr("Add Vertex at Distance..."),
            self._on_insert_at_distance,
        )
        act_dist.setEnabled(editable and has_rows)

        act_del = menu.addAction(
            theme_icon("mActionDeleteSelected.svg"),
            self.tr("Delete Selected Vertices"),
            self._on_delete_vertices,
        )
        act_del.setEnabled(editable and has_sel)

        act_rev = menu.addAction(
            theme_icon("mActionReverseLine.svg"),
            self.tr("Reverse Part / Ring Order"),
            self._on_reverse_order,
        )
        act_rev.setEnabled(editable and has_rows)

        if self._has_any_curve_vertex():
            menu.addSeparator()
            act_flip = menu.addAction(theme_icon("symbologyEdit.svg"), self.tr("Flip Arc Side"), self._on_flip_arc)
            act_flip.setEnabled(editable and has_sel_curve)

            act_mm = menu.addAction(
                theme_icon("mActionVertexTool.svg"),
                self.tr("Toggle Major / Minor Arc"),
                self._on_toggle_major_minor,
            )
            act_mm.setEnabled(editable and has_sel_curve)

        menu.addSeparator()
        act_expr_sel = menu.addAction(
            theme_icon("mIconExpressionSelect.svg"),
            self.tr("Select by Expression..."),
            self._on_select_by_expression,
        )
        act_expr_sel.setEnabled(has_rows)
        act_all = menu.addAction(theme_icon("mActionSelectAll.svg"), self.tr("Select All"), self.table.selectAll)
        act_all.setEnabled(has_rows)
        act_inv = menu.addAction(
            theme_icon("mActionInvertSelection.svg"), self.tr("Invert Selection"), self._invert_selection
        )
        act_inv.setEnabled(has_rows)
        act_clr = menu.addAction(
            theme_icon("mActionDeselectAll.svg"), self.tr("Clear Selection"), self.table.clearSelection
        )
        act_clr.setEnabled(has_sel)
        act_zoom = menu.addAction(
            theme_icon("mActionZoomToSelected.svg"), self.tr("Zoom to Selected"), self._zoom_to_selected
        )
        act_zoom.setEnabled(has_rows)

        exec_dialog(menu, self.table.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------
    # Lifecycle & status
    # ------------------------------------------------------------------
    def _set_status(self, message: str, error: bool = False, warn: bool = False):
        if error or warn:
            col = self._palette_tone_color(error=error, warn=warn)
            self.lbl_status.setStyleSheet(f"color: {col}; font-size: 11px;")
        else:
            self.lbl_status.setStyleSheet("font-size: 11px;")
        self.lbl_status.setText(message)

    def _on_visibility_changed(self, visible: bool):
        if self._disposed:
            return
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
        self._disposed = True
        if not is_deleted(self.canvas):
            try:
                vp = self.canvas.viewport()
                if not is_deleted(vp):
                    vp.removeEventFilter(self)
            except RuntimeError:
                pass
        if not is_deleted(self.btn_pick_feature) and self.btn_pick_feature.isChecked():
            self.btn_pick_feature.setChecked(False)
        if not is_deleted(self.btn_map_select) and self.btn_map_select.isChecked():
            self.btn_map_select.setChecked(False)
        self._disconnect_native_vertex_editor()
        self._disconnect_layer_signals()
        if not is_deleted(self.iface):
            try:
                self.iface.currentLayerChanged.disconnect(self.set_active_layer)
            except (TypeError, RuntimeError):
                pass
        if not is_deleted(self.canvas):
            for sig, slot in (
                (self.canvas.mapToolSet, self._on_canvas_map_tool_changed),
                (self.canvas.destinationCrsChanged, self._update_canvas_highlights),
            ):
                try:
                    sig.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass
        self._clear_canvas_highlights()
