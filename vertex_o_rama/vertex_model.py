"""Vertex data structures, geometry extraction, and Qt table model."""

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from qgis.core import QgsGeometry, QgsGeometryUtils, QgsVertexId, QgsWkbTypes
from qgis.PyQt import QtCore, QtGui, QtWidgets

from .qt_compat import (
    ALIGN_CENTER,
    ALIGN_RIGHT,
    ALIGN_VCENTER,
    ITEM_EDITABLE,
    ITEM_ENABLED,
    ITEM_SELECTABLE,
    ORIENT_HORIZONTAL,
    ROLE_ALIGNMENT,
    ROLE_BACKGROUND,
    ROLE_DISPLAY,
    ROLE_EDIT,
    ROLE_FOREGROUND,
    ROLE_TOOLTIP,
    qt_enum,
)

_INVALID_INDEX = QtCore.QModelIndex()

POLYGON_GEOMETRY = qt_enum(QgsWkbTypes, "GeometryType", "PolygonGeometry")
CURVE_VERTEX = int(qt_enum(QgsVertexId, "VertexType", "CurveVertex"))


@dataclass
class VertexRecord:
    """Represents a single vertex extracted from a vector feature geometry."""

    fid: int
    part: int
    ring: int
    vertex: int
    global_index: int
    vertex_count: int
    x: float
    y: float
    z: Optional[float]
    m: Optional[float]
    distance_from_start: float
    total_length: float
    segment_length_prev: float
    segment_length_next: float
    progress: float
    has_z: bool
    has_m: bool
    is_polygon_ring: bool
    prev_row: Optional[int] = None
    next_row: Optional[int] = None
    slope_behind: Optional[float] = None
    slope_ahead: Optional[float] = None
    is_curve_vertex: bool = False
    radius: Optional[float] = None
    preview_value: Optional[float] = None
    preview_axis: Optional[str] = None
    preview_error: Optional[str] = None

    def get_axis(self, axis: str) -> Optional[float]:
        """Return the coordinate, slope, or radius value for a target column key."""
        key = axis.upper()
        if key == "X":
            return self.x
        if key == "Y":
            return self.y
        if key == "Z":
            return self.z
        if key == "M":
            return self.m
        if key == "SLOPE_BEHIND":
            return self.slope_behind
        if key == "SLOPE_AHEAD":
            return self.slope_ahead
        if key == "RADIUS":
            return self.radius
        raise ValueError(f"Unsupported coordinate axis: {axis}")


def _clean_coord(val: float) -> Optional[float]:
    if val is None or math.isnan(val):
        return None
    return float(val)


def extract_vertices_from_features(
    features,
    include_closing_polygon_vertex: bool = False,
) -> Tuple[List[VertexRecord], Dict[int, object]]:
    """Extract VertexRecord items from an iterable of QgsFeature instances.

    :param features: Iterable of QgsFeature objects.
    :param include_closing_polygon_vertex: Whether to include the duplicate closing
        vertex of polygon rings. Excluded by default because QGIS automatically
        keeps ring start and end synchronized when moving either vertex.
    :returns: Tuple of (list of VertexRecord, mapping of fid -> QgsFeature).
    """
    records: List[VertexRecord] = []
    feature_map: Dict[int, object] = {}

    for feat in features:
        fid = feat.id()
        feature_map[fid] = feat
        geom: QgsGeometry = feat.geometry()
        if geom is None or geom.isNull() or geom.isEmpty():
            continue

        wkb_type = geom.wkbType()
        has_z = QgsWkbTypes.hasZ(wkb_type)
        has_m = QgsWkbTypes.hasM(wkb_type)
        is_polygon = geom.type() == POLYGON_GEOMETRY
        ag = geom.constGet()
        if ag is None:
            continue

        has_curves = hasattr(ag, "hasCurvedSegments") and ag.hasCurvedSegments()
        global_idx = 0
        raw_geom_offset = 0
        part_count = ag.partCount()
        for p in range(part_count):
            ring_count = ag.ringCount(p)
            for r in range(ring_count):
                raw_count = ag.vertexCount(p, r)
                if raw_count <= 0:
                    continue

                pts = [ag.vertexAt(_vid(p, r, v)) for v in range(raw_count)]
                limit = raw_count
                is_closed_poly_ring = False
                if is_polygon and raw_count >= 4:
                    p0, p_last = pts[0], pts[-1]
                    if math.isclose(p0.x(), p_last.x(), abs_tol=1e-12) and math.isclose(
                        p0.y(), p_last.y(), abs_tol=1e-12
                    ):
                        is_closed_poly_ring = True
                        if not include_closing_polygon_vertex:
                            limit = raw_count - 1

                # Compute 2D planar cumulative distances along raw vertices (arc-aware for curves)
                raw_cum_dists, seg_lengths = _compute_ring_2d_distances(ag, p, r, pts)

                total_ring_length = raw_cum_dists[-1]
                span_for_progress = raw_cum_dists[limit - 1] if limit > 1 else 0.0
                ring_start_row = len(records)

                for v in range(limit):
                    pt = pts[v]
                    dist_start = raw_cum_dists[v]

                    if v > 0:
                        prev_row = ring_start_row + v - 1
                        prev_len = seg_lengths[v - 1]
                    elif is_closed_poly_ring and limit >= 3 and len(seg_lengths) >= limit:
                        prev_row = ring_start_row + limit - 1
                        prev_len = seg_lengths[limit - 1]
                    else:
                        prev_row = None
                        prev_len = 0.0

                    if v < limit - 1:
                        next_row = ring_start_row + v + 1
                        next_len = seg_lengths[v]
                    elif is_closed_poly_ring and limit >= 3 and len(seg_lengths) >= limit:
                        next_row = ring_start_row
                        next_len = seg_lengths[limit - 1]
                    else:
                        next_row = None
                        next_len = 0.0

                    if span_for_progress > 0.0:
                        progress = dist_start / span_for_progress
                    elif limit > 1:
                        progress = v / float(limit - 1)
                    else:
                        progress = 0.0

                    is_curve_v = False
                    radius_val: Optional[float] = None
                    if has_curves and 0 < v < raw_count - 1:
                        ok_vid, vid_info = geom.vertexIdFromVertexNr(raw_geom_offset + v)
                        if ok_vid and int(vid_info.type) == CURVE_VERTEX:
                            is_curve_v = True
                            r_out, _, _ = QgsGeometryUtils.circleCenterRadius(pts[v - 1], pt, pts[v + 1])
                            if r_out > 0.0 and not math.isnan(r_out) and not math.isinf(r_out):
                                radius_val = float(r_out)

                    records.append(
                        VertexRecord(
                            fid=fid,
                            part=p,
                            ring=r,
                            vertex=v,
                            global_index=global_idx,
                            vertex_count=limit,
                            x=float(pt.x()),
                            y=float(pt.y()),
                            z=_clean_coord(pt.z()) if has_z else None,
                            m=_clean_coord(pt.m()) if has_m else None,
                            distance_from_start=dist_start,
                            total_length=total_ring_length,
                            segment_length_prev=prev_len,
                            segment_length_next=next_len,
                            progress=progress,
                            has_z=has_z,
                            has_m=has_m,
                            is_polygon_ring=is_closed_poly_ring,
                            prev_row=prev_row,
                            next_row=next_row,
                            is_curve_vertex=is_curve_v,
                            radius=radius_val,
                        )
                    )
                    global_idx += 1

                raw_geom_offset += raw_count

                # Populate slope_behind and slope_ahead (%) once all ring vertices are added
                for row_idx in range(ring_start_row, len(records)):
                    rec = records[row_idx]
                    if rec.prev_row is not None and rec.segment_length_prev > 1e-12:
                        z_prev = records[rec.prev_row].z
                        if rec.z is not None and z_prev is not None:
                            rec.slope_behind = ((rec.z - z_prev) / rec.segment_length_prev) * 100.0
                    if rec.next_row is not None and rec.segment_length_next > 1e-12:
                        z_next = records[rec.next_row].z
                        if rec.z is not None and z_next is not None:
                            rec.slope_ahead = ((z_next - rec.z) / rec.segment_length_next) * 100.0

    return records, feature_map


def _arc_half_lengths(p0, p1, p2) -> Tuple[float, float]:
    """Compute exact 2D arc lengths (p0->p1, p1->p2) along circular arc (p0, p1, p2)."""
    r, cx, cy = QgsGeometryUtils.circleCenterRadius(p0, p1, p2)
    if r <= 0.0 or math.isnan(r) or math.isinf(r):
        return (
            math.hypot(p1.x() - p0.x(), p1.y() - p0.y()),
            math.hypot(p2.x() - p1.x(), p2.y() - p1.y()),
        )
    cross = (p1.x() - p0.x()) * (p2.y() - p0.y()) - (p1.y() - p0.y()) * (p2.x() - p0.x())
    cw = cross < 0.0
    a0 = math.atan2(p0.y() - cy, p0.x() - cx)
    a1 = math.atan2(p1.y() - cy, p1.x() - cx)
    a2 = math.atan2(p2.y() - cy, p2.x() - cx)

    def _sweep(a_start: float, a_end: float) -> float:
        return ((a_start - a_end) if cw else (a_end - a_start)) % (2.0 * math.pi)

    return r * _sweep(a0, a1), r * _sweep(a1, a2)


def _compute_ring_2d_distances(ag, part_idx: int, ring_idx: int, pts) -> Tuple[List[float], List[float]]:
    """Compute cumulative 2D distances and per-segment 2D lengths for a ring/part.

    Uses QgsCurve.distanceBetweenVertices in QGIS 4+ and falls back to exact
    circular arc length computation in QGIS 3.x when curved segments are present.
    """
    raw_count = len(pts)
    raw_cum_dists = [0.0] * raw_count
    seg_lengths = [0.0] * max(0, raw_count - 1)
    if raw_count <= 1:
        return raw_cum_dists, seg_lengths

    if hasattr(ag, "hasCurvedSegments") and ag.hasCurvedSegments():
        part_geom = ag.geometryN(part_idx) if hasattr(ag, "geometryN") else ag
        if hasattr(part_geom, "exteriorRing"):
            ring_geom = part_geom.exteriorRing() if ring_idx == 0 else part_geom.interiorRing(ring_idx - 1)
        else:
            ring_geom = part_geom

        if ring_geom is not None and ring_geom.vertexCount(0, 0) == raw_count:
            if hasattr(ring_geom, "distanceBetweenVertices"):
                ring_2d = ring_geom.clone()
                ring_2d.dropZValue()
                ring_2d.dropMValue()
                for i in range(raw_count - 1):
                    seg = float(ring_2d.distanceBetweenVertices(_vid(0, 0, i), _vid(0, 0, i + 1)))
                    if math.isnan(seg) or seg < 0.0:
                        seg = math.hypot(pts[i + 1].x() - pts[i].x(), pts[i + 1].y() - pts[i].y())
                    seg_lengths[i] = seg
                    raw_cum_dists[i + 1] = raw_cum_dists[i] + seg
                return raw_cum_dists, seg_lengths

            # QGIS 3.x fallback: detect CurveVertex midpoints on ring_geom and compute arc lengths
            rg = QgsGeometry(ring_geom.clone())
            i = 0
            while i < raw_count - 1:
                if i + 2 < raw_count:
                    ok_vid, vid_mid = rg.vertexIdFromVertexNr(i + 1)
                    if ok_vid and int(vid_mid.type) == CURVE_VERTEX:
                        l1, l2 = _arc_half_lengths(pts[i], pts[i + 1], pts[i + 2])
                        seg_lengths[i] = l1
                        seg_lengths[i + 1] = l2
                        raw_cum_dists[i + 1] = raw_cum_dists[i] + l1
                        raw_cum_dists[i + 2] = raw_cum_dists[i + 1] + l2
                        i += 2
                        continue
                seg = math.hypot(pts[i + 1].x() - pts[i].x(), pts[i + 1].y() - pts[i].y())
                seg_lengths[i] = seg
                raw_cum_dists[i + 1] = raw_cum_dists[i] + seg
                i += 1
            return raw_cum_dists, seg_lengths

    for i in range(raw_count - 1):
        dx = pts[i + 1].x() - pts[i].x()
        dy = pts[i + 1].y() - pts[i].y()
        seg = math.hypot(dx, dy)
        seg_lengths[i] = seg
        raw_cum_dists[i + 1] = raw_cum_dists[i] + seg
    return raw_cum_dists, seg_lengths


def _vid(part: int, ring: int, vertex: int):
    from qgis.core import QgsVertexId

    return QgsVertexId(part, ring, vertex)


class VertexTableModel(QtCore.QAbstractTableModel):
    """High-performance Qt table model for displaying and editing vertices."""

    COL_FID = 0
    COL_PART = 1
    COL_RING = 2
    COL_VERTEX = 3
    COL_X = 4
    COL_Y = 5
    COL_Z = 6
    COL_M = 7
    COL_SLOPE_BEHIND = 8
    COL_SLOPE_AHEAD = 9
    COL_DIST = 10
    COL_RADIUS = 11
    COL_PREVIEW = 12
    COL_DELTA = 13

    HEADERS = [
        "FID",
        "Part",
        "Ring",
        "Vertex",
        "X",
        "Y",
        "Z",
        "M",
        "Slope Behind (%)",
        "Slope Ahead (%)",
        "Distance",
        "Radius",
        "Preview",
        "Delta",
    ]

    AXIS_FOR_COL = {
        COL_X: "X",
        COL_Y: "Y",
        COL_Z: "Z",
        COL_M: "M",
    }

    USER_TOGGLEABLE_COLUMNS = [
        COL_FID,
        COL_PART,
        COL_RING,
        COL_VERTEX,
        COL_X,
        COL_Y,
        COL_Z,
        COL_M,
        COL_SLOPE_BEHIND,
        COL_SLOPE_AHEAD,
        COL_DIST,
        COL_RADIUS,
    ]

    inlineEditRequested = QtCore.pyqtSignal(int, str, float)
    slopeEditRequested = QtCore.pyqtSignal(int, str, float)
    radiusEditRequested = QtCore.pyqtSignal(int, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._records: List[VertexRecord] = []
        self._coord_precision = 6
        self._editable = False

    def set_records(self, records: List[VertexRecord], editable: bool = False):
        self.beginResetModel()
        self._records = list(records)
        self._editable = editable
        self.endResetModel()

    def set_editable(self, editable: bool):
        if self._editable != editable:
            self._editable = editable
            if self._records:
                top_left = self.index(0, self.COL_X)
                bottom_right = self.index(len(self._records) - 1, self.COL_SLOPE_AHEAD)
                self.dataChanged.emit(top_left, bottom_right)

    def set_precision(self, precision: int):
        self._coord_precision = max(0, min(12, int(precision)))
        if self._records:
            top_left = self.index(0, self.COL_X)
            bottom_right = self.index(len(self._records) - 1, self.COL_DELTA)
            self.dataChanged.emit(top_left, bottom_right)

    def records(self) -> List[VertexRecord]:
        return self._records

    def record_at(self, row: int) -> Optional[VertexRecord]:
        if 0 <= row < len(self._records):
            return self._records[row]
        return None

    def clear_preview(self):
        if not self._records:
            return
        for rec in self._records:
            rec.preview_value = None
            rec.preview_axis = None
            rec.preview_error = None
        top_left = self.index(0, 0)
        bottom_right = self.index(len(self._records) - 1, self.columnCount() - 1)
        self.dataChanged.emit(top_left, bottom_right)

    def apply_preview(self, preview_map: Dict[int, Tuple[str, Optional[float], Optional[str]]]):
        """Update preview values by row index: {row: (axis, new_val, error_msg)}."""
        for rec in self._records:
            rec.preview_value = None
            rec.preview_axis = None
            rec.preview_error = None
        for row, (axis, val, err) in preview_map.items():
            if 0 <= row < len(self._records):
                self._records[row].preview_axis = axis
                self._records[row].preview_value = val
                self._records[row].preview_error = err
        if self._records:
            top_left = self.index(0, 0)
            bottom_right = self.index(len(self._records) - 1, self.columnCount() - 1)
            self.dataChanged.emit(top_left, bottom_right)

    def rowCount(self, parent=_INVALID_INDEX) -> int:
        if parent.isValid():
            return 0
        return len(self._records)

    def columnCount(self, parent=_INVALID_INDEX) -> int:
        if parent.isValid():
            return 0
        return len(self.HEADERS)

    @classmethod
    def header_titles(cls) -> List[str]:
        """Return translated column header titles."""
        return [
            QtCore.QCoreApplication.translate("VertexTableModel", "FID"),
            QtCore.QCoreApplication.translate("VertexTableModel", "Part"),
            QtCore.QCoreApplication.translate("VertexTableModel", "Ring"),
            QtCore.QCoreApplication.translate("VertexTableModel", "Vertex"),
            "X",
            "Y",
            "Z",
            "M",
            QtCore.QCoreApplication.translate("VertexTableModel", "Slope Behind (%)"),
            QtCore.QCoreApplication.translate("VertexTableModel", "Slope Ahead (%)"),
            QtCore.QCoreApplication.translate("VertexTableModel", "Distance"),
            QtCore.QCoreApplication.translate("VertexTableModel", "Radius"),
            QtCore.QCoreApplication.translate("VertexTableModel", "Preview"),
            QtCore.QCoreApplication.translate("VertexTableModel", "Delta"),
        ]

    def headerData(self, section: int, orientation, role=ROLE_DISPLAY):
        if role == ROLE_DISPLAY and orientation == ORIENT_HORIZONTAL:
            titles = self.header_titles()
            if 0 <= section < len(titles):
                return titles[section]
        return None

    def flags(self, index: QtCore.QModelIndex):
        if not index.isValid():
            return ITEM_ENABLED
        base = ITEM_ENABLED | ITEM_SELECTABLE
        if not self._editable:
            return base
        col = index.column()
        if col in self.AXIS_FOR_COL:
            return base | ITEM_EDITABLE
        row = index.row()
        if 0 <= row < len(self._records):
            rec = self._records[row]
            if col == self.COL_SLOPE_BEHIND and rec.prev_row is not None and rec.segment_length_prev > 1e-12:
                return base | ITEM_EDITABLE
            if col == self.COL_SLOPE_AHEAD and rec.next_row is not None and rec.segment_length_next > 1e-12:
                return base | ITEM_EDITABLE
            if col == self.COL_RADIUS and rec.is_curve_vertex:
                return base | ITEM_EDITABLE
        return base

    def _fmt(self, val: Optional[float]) -> str:
        if val is None or math.isnan(val):
            return ""
        return f"{val:.{self._coord_precision}f}"

    def _fmt_slope(self, val: Optional[float]) -> str:
        if val is None or math.isnan(val):
            return ""
        prec = max(2, min(4, self._coord_precision))
        return f"{val:.{prec}f}%"

    def _fmt_signed(self, val: Optional[float]) -> str:
        if val is None or math.isnan(val):
            return ""
        return f"{val:+.{self._coord_precision}f}"

    def data(self, index: QtCore.QModelIndex, role=ROLE_DISPLAY):
        if not index.isValid():
            return None
        row = index.row()
        col = index.column()
        if not (0 <= row < len(self._records)):
            return None
        rec = self._records[row]

        if role == ROLE_ALIGNMENT:
            if col <= self.COL_VERTEX:
                return ALIGN_CENTER | ALIGN_VCENTER
            return ALIGN_RIGHT | ALIGN_VCENTER

        if role == ROLE_BACKGROUND:
            if rec.preview_error:
                return QtGui.QBrush(QtGui.QColor(220, 38, 38, 45))
            if rec.preview_value is not None and col in (self.COL_PREVIEW, self.COL_DELTA):
                return QtGui.QBrush(QtGui.QColor(245, 158, 11, 50))
            return None

        if role == ROLE_FOREGROUND:
            app = QtWidgets.QApplication.instance()
            dark = False
            if app is not None:
                base_col = app.palette().color(qt_enum(QtGui.QPalette, "ColorRole", "Base"))
                dark = base_col.lightness() < 128
            if rec.preview_error:
                return QtGui.QBrush(QtGui.QColor("#fca5a5" if dark else "#b91c1c"))
            if rec.preview_value is not None and col in (self.COL_PREVIEW, self.COL_DELTA):
                return QtGui.QBrush(QtGui.QColor("#fcd34d" if dark else "#92400e"))
            return None

        if role == ROLE_TOOLTIP:
            if rec.preview_error:
                return rec.preview_error
            if rec.preview_value is not None and rec.preview_axis:
                old_val = rec.get_axis(rec.preview_axis)
                return self.tr("Preview {0}: {1} -> {2}").format(
                    rec.preview_axis, self._fmt(old_val), self._fmt(rec.preview_value)
                )
            if col == self.COL_SLOPE_BEHIND:
                if rec.prev_row is None:
                    return self.tr("No previous vertex in this part/ring")
                if rec.segment_length_prev <= 1e-12:
                    return self.tr("Zero horizontal distance from previous vertex")
                return self.tr(
                    "Slope from previous vertex (%). Editing holds previous vertex fixed and updates this vertex's Z."
                )
            if col == self.COL_SLOPE_AHEAD:
                if rec.next_row is None:
                    return self.tr("No next vertex in this part/ring")
                if rec.segment_length_next <= 1e-12:
                    return self.tr("Zero horizontal distance to next vertex")
                return self.tr(
                    "Slope toward next vertex (%). Editing holds this vertex fixed and updates next vertex's Z."
                )
            if col == self.COL_RADIUS:
                if not rec.is_curve_vertex:
                    return self.tr("Only curve midpoint vertices (CurveVertex) have an editable radius")
                return self.tr(
                    "2D circular arc radius. Editing keeps arc endpoints fixed and adjusts this curve midpoint."
                )
            return None

        if role in (ROLE_DISPLAY, ROLE_EDIT):
            if col == self.COL_FID:
                return str(rec.fid) if role == ROLE_DISPLAY else rec.fid
            if col == self.COL_PART:
                return str(rec.part) if role == ROLE_DISPLAY else rec.part
            if col == self.COL_RING:
                return str(rec.ring) if role == ROLE_DISPLAY else rec.ring
            if col == self.COL_VERTEX:
                return str(rec.vertex) if role == ROLE_DISPLAY else rec.vertex
            if col == self.COL_X:
                return self._fmt(rec.x) if role == ROLE_DISPLAY else rec.x
            if col == self.COL_Y:
                return self._fmt(rec.y) if role == ROLE_DISPLAY else rec.y
            if col == self.COL_Z:
                if role == ROLE_EDIT:
                    return 0.0 if rec.z is None else rec.z
                return self._fmt(rec.z)
            if col == self.COL_M:
                if role == ROLE_EDIT:
                    return 0.0 if rec.m is None else rec.m
                return self._fmt(rec.m)
            if col == self.COL_SLOPE_BEHIND:
                if role == ROLE_EDIT:
                    return 0.0 if rec.slope_behind is None else rec.slope_behind
                return self._fmt_slope(rec.slope_behind)
            if col == self.COL_SLOPE_AHEAD:
                if role == ROLE_EDIT:
                    return 0.0 if rec.slope_ahead is None else rec.slope_ahead
                return self._fmt_slope(rec.slope_ahead)
            if col == self.COL_DIST:
                return f"{rec.distance_from_start:.3f}" if role == ROLE_DISPLAY else rec.distance_from_start
            if col == self.COL_RADIUS:
                if role == ROLE_EDIT:
                    return 0.0 if rec.radius is None else rec.radius
                return self._fmt(rec.radius)
            if col == self.COL_PREVIEW:
                if rec.preview_error:
                    return self.tr("ERR")
                if rec.preview_value is not None and rec.preview_axis:
                    return f"{rec.preview_axis}: {self._fmt(rec.preview_value)}"
                return ""
            if col == self.COL_DELTA:
                if rec.preview_error or rec.preview_value is None or not rec.preview_axis:
                    return ""
                old_val = rec.get_axis(rec.preview_axis)
                old_num = 0.0 if old_val is None else old_val
                return self._fmt_signed(rec.preview_value - old_num)
        return None

    def setData(self, index: QtCore.QModelIndex, value, role=ROLE_EDIT) -> bool:
        if not index.isValid() or role != ROLE_EDIT or not self._editable:
            return False
        col = index.column()
        raw_str = str(value).strip()
        if col in (self.COL_SLOPE_BEHIND, self.COL_SLOPE_AHEAD):
            if raw_str.endswith("%"):
                raw_str = raw_str[:-1].strip()
            try:
                num = float(raw_str)
            except (TypeError, ValueError):
                return False
            if math.isnan(num) or math.isinf(num):
                return False
            direction = "behind" if col == self.COL_SLOPE_BEHIND else "ahead"
            self.slopeEditRequested.emit(index.row(), direction, num)
            return True

        if col == self.COL_RADIUS:
            if not (0 <= index.row() < len(self._records)) or not self._records[index.row()].is_curve_vertex:
                return False
            try:
                num = float(raw_str)
            except (TypeError, ValueError):
                return False
            if math.isnan(num) or math.isinf(num) or num <= 0.0:
                return False
            self.radiusEditRequested.emit(index.row(), num)
            return True

        axis = self.AXIS_FOR_COL.get(col)
        if axis is None:
            return False
        try:
            num = float(raw_str)
        except (TypeError, ValueError):
            return False
        if math.isnan(num) or math.isinf(num):
            return False
        self.inlineEditRequested.emit(index.row(), axis, num)
        return True
