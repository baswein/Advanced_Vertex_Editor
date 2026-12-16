# -*- coding: utf-8 -*-
"""Bulk calculation, interpolation, expression evaluation, and layer edit engine."""

import math
from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from qgis.PyQt import QtCore
from qgis.core import (
    NULL,
    QgsCompoundCurve,
    QgsExpression,
    QgsExpressionContext,
    QgsExpressionContextScope,
    QgsExpressionContextUtils,
    QgsFeature,
    QgsGeometry,
    QgsGeometryUtils,
    QgsPoint,
    QgsVectorLayer,
    QgsVertexId,
    QgsWkbTypes,
)

from .qt_compat import qt_enum
from .vertex_model import VertexRecord, _compute_ring_2d_distances

LINE_GEOMETRY = qt_enum(QgsWkbTypes, "GeometryType", "LineGeometry")
POLYGON_GEOMETRY = qt_enum(QgsWkbTypes, "GeometryType", "PolygonGeometry")
POINT_GEOMETRY = qt_enum(QgsWkbTypes, "GeometryType", "PointGeometry")

# Quick bulk operation identifiers
OP_SET = "set"
OP_ADD = "add"
OP_MULTIPLY = "multiply"
OP_ROUND = "round"
OP_CLAMP = "clamp"
OP_COPY = "copy"

VERTEX_VARIABLE_DESCRIPTIONS = [
    ("vertex_x", "Vertex X coordinate"),
    ("vertex_y", "Vertex Y coordinate"),
    ("vertex_z", "Vertex Z coordinate (NULL if absent)"),
    ("vertex_m", "Vertex M value (NULL if absent)"),
    ("vertex_index", "0-based vertex index within the part/ring"),
    ("vertex_num", "1-based vertex index within the part/ring"),
    ("global_vertex_index", "0-based vertex index across the feature"),
    ("selection_index", "0-based index within the targeted/selected vertices"),
    ("selection_count", "Total number of targeted/selected vertices"),
    ("part_index", "0-based geometry part index"),
    ("ring_index", "0-based ring index within the part"),
    ("vertex_count", "Number of vertices in this part/ring"),
    ("distance_from_start", "Cumulative 2D distance from start of part/ring"),
    ("total_length", "Total 2D length/perimeter of this part/ring"),
    ("segment_length_prev", "2D distance from the previous vertex"),
    ("segment_length_next", "2D distance to the next vertex"),
    ("slope_behind", "Slope from previous vertex in % (NULL if N/A)"),
    ("slope_ahead", "Slope toward next vertex in % (NULL if N/A)"),
    ("vertex_radius", "2D circular arc radius on curve midpoints (NULL if N/A)"),
    ("progress", "Normalized position along part/ring (0.0 to 1.0)"),
]


def get_vertex_variable_descriptions() -> List[Tuple[str, str]]:
    """Return vertex expression variable names with translated descriptions."""
    return [
        ("vertex_x", QtCore.QCoreApplication.translate("VertexCalculator", "Vertex X coordinate")),
        ("vertex_y", QtCore.QCoreApplication.translate("VertexCalculator", "Vertex Y coordinate")),
        (
            "vertex_z",
            QtCore.QCoreApplication.translate("VertexCalculator", "Vertex Z coordinate (NULL if absent)"),
        ),
        (
            "vertex_m",
            QtCore.QCoreApplication.translate("VertexCalculator", "Vertex M value (NULL if absent)"),
        ),
        (
            "vertex_index",
            QtCore.QCoreApplication.translate("VertexCalculator", "0-based vertex index within the part/ring"),
        ),
        (
            "vertex_num",
            QtCore.QCoreApplication.translate("VertexCalculator", "1-based vertex index within the part/ring"),
        ),
        (
            "global_vertex_index",
            QtCore.QCoreApplication.translate("VertexCalculator", "0-based vertex index across the feature"),
        ),
        (
            "selection_index",
            QtCore.QCoreApplication.translate(
                "VertexCalculator", "0-based index within the targeted/selected vertices"
            ),
        ),
        (
            "selection_count",
            QtCore.QCoreApplication.translate("VertexCalculator", "Total number of targeted/selected vertices"),
        ),
        ("part_index", QtCore.QCoreApplication.translate("VertexCalculator", "0-based geometry part index")),
        (
            "ring_index",
            QtCore.QCoreApplication.translate("VertexCalculator", "0-based ring index within the part"),
        ),
        (
            "vertex_count",
            QtCore.QCoreApplication.translate("VertexCalculator", "Number of vertices in this part/ring"),
        ),
        (
            "distance_from_start",
            QtCore.QCoreApplication.translate(
                "VertexCalculator", "Cumulative 2D distance from start of part/ring"
            ),
        ),
        (
            "total_length",
            QtCore.QCoreApplication.translate("VertexCalculator", "Total 2D length/perimeter of this part/ring"),
        ),
        (
            "segment_length_prev",
            QtCore.QCoreApplication.translate("VertexCalculator", "2D distance from the previous vertex"),
        ),
        (
            "segment_length_next",
            QtCore.QCoreApplication.translate("VertexCalculator", "2D distance to the next vertex"),
        ),
        (
            "slope_behind",
            QtCore.QCoreApplication.translate("VertexCalculator", "Slope from previous vertex in % (NULL if N/A)"),
        ),
        (
            "slope_ahead",
            QtCore.QCoreApplication.translate("VertexCalculator", "Slope toward next vertex in % (NULL if N/A)"),
        ),
        (
            "vertex_radius",
            QtCore.QCoreApplication.translate(
                "VertexCalculator", "2D circular arc radius on curve midpoints (NULL if N/A)"
            ),
        ),
        (
            "progress",
            QtCore.QCoreApplication.translate("VertexCalculator", "Normalized position along part/ring (0.0 to 1.0)"),
        ),
    ]


def populate_vertex_scope(
    scope: QgsExpressionContextScope,
    rec: VertexRecord,
    selection_index: int = 0,
    selection_count: int = 1,
):
    """Populate a QgsExpressionContextScope with vertex variables for a record."""
    scope.setVariable("vertex_x", rec.x)
    scope.setVariable("vertex_y", rec.y)
    scope.setVariable("vertex_z", rec.z)
    scope.setVariable("vertex_m", rec.m)
    scope.setVariable("vertex_index", rec.vertex)
    scope.setVariable("vertex_num", rec.vertex + 1)
    scope.setVariable("global_vertex_index", rec.global_index)
    scope.setVariable("selection_index", selection_index)
    scope.setVariable("selection_count", selection_count)
    scope.setVariable("part_index", rec.part)
    scope.setVariable("ring_index", rec.ring)
    scope.setVariable("vertex_count", rec.vertex_count)
    scope.setVariable("distance_from_start", rec.distance_from_start)
    scope.setVariable("total_length", rec.total_length)
    scope.setVariable("segment_length_prev", rec.segment_length_prev)
    scope.setVariable("segment_length_next", rec.segment_length_next)
    scope.setVariable("slope_behind", rec.slope_behind)
    scope.setVariable("slope_ahead", rec.slope_ahead)
    scope.setVariable("vertex_radius", rec.radius)
    scope.setVariable("progress", rec.progress)


def build_expression_context(
    layer: Optional[QgsVectorLayer],
    rec: Optional[VertexRecord] = None,
    feature: Optional[QgsFeature] = None,
    selection_index: int = 0,
    selection_count: int = 1,
) -> QgsExpressionContext:
    """Create a QgsExpressionContext including layer/project scopes and vertex variables."""
    ctx = QgsExpressionContext()
    if layer is not None:
        ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    else:
        ctx.appendScope(QgsExpressionContextUtils.globalScope())

    v_scope = QgsExpressionContextScope("Vertex Editor")
    if rec is not None:
        populate_vertex_scope(v_scope, rec, selection_index, selection_count)
    else:
        dummy = VertexRecord(
            fid=0,
            part=0,
            ring=0,
            vertex=0,
            global_index=0,
            vertex_count=1,
            x=0.0,
            y=0.0,
            z=0.0,
            m=0.0,
            distance_from_start=0.0,
            total_length=0.0,
            segment_length_prev=0.0,
            segment_length_next=0.0,
            progress=0.0,
            has_z=True,
            has_m=True,
            is_polygon_ring=False,
        )
        populate_vertex_scope(v_scope, dummy, 0, 1)
    ctx.appendScope(v_scope)

    if feature is not None:
        ctx.setFeature(feature)
    return ctx


def compute_quick_edit(
    records: Sequence[VertexRecord],
    target_rows: Sequence[int],
    axis: str,
    operation: str,
    value: float = 0.0,
    value2: float = 0.0,
    source_axis: str = "Z",
    treat_missing_as_zero: bool = True,
) -> Dict[int, Tuple[str, Optional[float], Optional[str]]]:
    """Compute preview/update values for a quick bulk edit operation.

    :returns: Mapping of row_index -> (axis, new_value_or_None, error_message_or_None).
    """
    axis = axis.upper()
    results: Dict[int, Tuple[str, Optional[float], Optional[str]]] = {}

    for row in target_rows:
        rec = records[row]
        cur = rec.get_axis(axis)
        if cur is None:
            if treat_missing_as_zero:
                cur_num = 0.0
            elif operation == OP_SET or operation == OP_COPY:
                cur_num = 0.0
            else:
                results[row] = (
                    axis,
                    None,
                    QtCore.QCoreApplication.translate("VertexCalculator", "{0} value is missing").format(axis),
                )
                continue
        else:
            cur_num = cur

        try:
            if operation == OP_SET:
                new_val = float(value)
            elif operation == OP_ADD:
                new_val = cur_num + float(value)
            elif operation == OP_MULTIPLY:
                new_val = cur_num * float(value)
            elif operation == OP_ROUND:
                decimals = int(round(value))
                new_val = float(round(cur_num, decimals))
            elif operation == OP_CLAMP:
                lo = min(value, value2)
                hi = max(value, value2)
                new_val = max(lo, min(hi, cur_num))
            elif operation == OP_COPY:
                src_val = rec.get_axis(source_axis)
                if src_val is None:
                    if treat_missing_as_zero:
                        new_val = 0.0
                    else:
                        results[row] = (
                            axis,
                            None,
                            QtCore.QCoreApplication.translate(
                                "VertexCalculator", "Source {0} is missing"
                            ).format(source_axis),
                        )
                        continue
                else:
                    new_val = float(src_val)
            else:
                results[row] = (
                    axis,
                    None,
                    QtCore.QCoreApplication.translate("VertexCalculator", "Unknown operation: {0}").format(
                        operation
                    ),
                )
                continue
        except (TypeError, ValueError, OverflowError) as exc:
            results[row] = (axis, None, str(exc))
            continue

        if math.isnan(new_val) or math.isinf(new_val):
            results[row] = (
                axis,
                None,
                QtCore.QCoreApplication.translate("VertexCalculator", "Result is NaN or infinite"),
            )
        else:
            results[row] = (axis, new_val, None)

    return results


def compute_linear_interpolation(
    records: Sequence[VertexRecord],
    target_rows: Sequence[int],
    axis: str,
    mode: str = "distance",
    use_endpoint_values: bool = False,
    start_value: float = 0.0,
    end_value: float = 0.0,
    per_part: bool = False,
) -> Dict[int, Tuple[str, Optional[float], Optional[str]]]:
    """Compute linearly interpolated values across selected vertex rows.

    :param mode: 'distance' (weighted by cumulative distance) or 'index' (uniform by step).
    :param use_endpoint_values: If True, read start and end values from the first and last
        vertex in each interpolated group.
    :param per_part: If True, interpolate independently for each (fid, part, ring) group.
    """
    axis = axis.upper()
    results: Dict[int, Tuple[str, Optional[float], Optional[str]]] = {}
    ordered_rows = sorted(set(target_rows))
    if not ordered_rows:
        return results

    if per_part:
        groups: Dict[Tuple[int, int, int], List[int]] = defaultdict(list)
        for row in ordered_rows:
            rec = records[row]
            groups[(rec.fid, rec.part, rec.ring)].append(row)
        group_list = list(groups.values())
    else:
        group_list = [ordered_rows]

    for group_rows in group_list:
        n = len(group_rows)
        first_rec = records[group_rows[0]]
        last_rec = records[group_rows[-1]]

        if use_endpoint_values:
            s_val = first_rec.get_axis(axis)
            e_val = last_rec.get_axis(axis)
            if s_val is None or e_val is None:
                err = QtCore.QCoreApplication.translate(
                    "VertexCalculator", "Endpoint {0} value is missing; enter explicit Start/End values"
                ).format(axis)
                for row in group_rows:
                    results[row] = (axis, None, err)
                continue
        else:
            s_val = float(start_value)
            e_val = float(end_value)

        if n == 1:
            results[group_rows[0]] = (axis, float(s_val), None)
            continue

        use_distance = mode == "distance" and not per_part and len({(records[r].fid, records[r].part, records[r].ring) for r in group_rows}) == 1
        if mode == "distance" and per_part:
            use_distance = True

        if use_distance:
            d0 = first_rec.distance_from_start
            d1 = last_rec.distance_from_start
            span = d1 - d0
            if abs(span) > 1e-12:
                for row in group_rows:
                    t = (records[row].distance_from_start - d0) / span
                    results[row] = (axis, s_val + t * (e_val - s_val), None)
                continue

        # Fallback or 'index' mode: uniform parameter across vertex sequence
        denom = float(n - 1)
        for idx, row in enumerate(group_rows):
            t = idx / denom
            results[row] = (axis, s_val + t * (e_val - s_val), None)

    return results


def _prepare_vertex_expression(
    layer: Optional[QgsVectorLayer],
    records: Sequence[VertexRecord],
    feature_map: Dict[int, QgsFeature],
    ordered_rows: Sequence[int],
    expression_text: str,
) -> Tuple[Optional[QgsExpression], Optional[QgsExpressionContext], Optional[QgsExpressionContextScope], Optional[str]]:
    """Parse and prepare a QGIS expression with vertex-variable scope."""
    expr = QgsExpression(expression_text)
    if expr.hasParserError():
        return None, None, None, expr.parserErrorString()

    first_rec = records[ordered_rows[0]]
    ctx = build_expression_context(
        layer=layer,
        rec=first_rec,
        feature=feature_map.get(first_rec.fid),
        selection_index=0,
        selection_count=len(ordered_rows),
    )
    if not expr.prepare(ctx):
        err = (
            expr.evalErrorString()
            or expr.parserErrorString()
            or QtCore.QCoreApplication.translate("VertexCalculator", "Failed to prepare expression")
        )
        return None, None, None, err

    v_scope = ctx.scope(ctx.scopeCount() - 1)
    return expr, ctx, v_scope, None


def compute_expression_edit(
    layer: Optional[QgsVectorLayer],
    records: Sequence[VertexRecord],
    feature_map: Dict[int, QgsFeature],
    target_rows: Sequence[int],
    axis: str,
    expression_text: str,
) -> Tuple[Dict[int, Tuple[str, Optional[float], Optional[str]]], Optional[str]]:
    """Evaluate a QGIS expression for each targeted vertex row.

    :returns: (results_dict, global_parser_error_or_None).
    """
    axis = axis.upper()
    results: Dict[int, Tuple[str, Optional[float], Optional[str]]] = {}
    ordered_rows = list(target_rows)
    if not ordered_rows:
        return results, None

    expr, ctx, v_scope, prep_err = _prepare_vertex_expression(
        layer=layer,
        records=records,
        feature_map=feature_map,
        ordered_rows=ordered_rows,
        expression_text=expression_text,
    )
    if prep_err or expr is None or ctx is None or v_scope is None:
        return results, prep_err

    total_sel = len(ordered_rows)

    for sel_idx, row in enumerate(ordered_rows):
        rec = records[row]
        feat = feature_map.get(rec.fid)
        if feat is not None:
            ctx.setFeature(feat)
        populate_vertex_scope(v_scope, rec, selection_index=sel_idx, selection_count=total_sel)

        val = expr.evaluate(ctx)
        if expr.hasEvalError():
            results[row] = (
                axis,
                None,
                expr.evalErrorString()
                or QtCore.QCoreApplication.translate("VertexCalculator", "Evaluation error"),
            )
            continue
        if val is None or val == NULL:
            results[row] = (
                axis,
                None,
                QtCore.QCoreApplication.translate("VertexCalculator", "Expression evaluated to NULL"),
            )
            continue
        try:
            num = float(val)
        except (TypeError, ValueError):
            results[row] = (
                axis,
                None,
                QtCore.QCoreApplication.translate("VertexCalculator", "Non-numeric result: {0}").format(
                    repr(val)
                ),
            )
            continue

        if math.isnan(num) or math.isinf(num):
            results[row] = (
                axis,
                None,
                QtCore.QCoreApplication.translate("VertexCalculator", "Result is NaN or infinite"),
            )
            continue

        results[row] = (axis, num, None)

    return results, None


def evaluate_expression_selection(
    layer: Optional[QgsVectorLayer],
    records: Sequence[VertexRecord],
    feature_map: Dict[int, QgsFeature],
    expression_text: str,
    target_rows: Optional[Sequence[int]] = None,
) -> Tuple[List[int], Optional[str]]:
    """Return row indices whose vertex evaluates a QGIS expression as truthy."""
    ordered_rows = list(range(len(records))) if target_rows is None else list(target_rows)
    if not ordered_rows:
        return [], None

    expr, ctx, v_scope, prep_err = _prepare_vertex_expression(
        layer=layer,
        records=records,
        feature_map=feature_map,
        ordered_rows=ordered_rows,
        expression_text=expression_text,
    )
    if prep_err or expr is None or ctx is None or v_scope is None:
        return [], prep_err

    matched: List[int] = []
    total_rows = len(ordered_rows)
    for idx, row in enumerate(ordered_rows):
        rec = records[row]
        feat = feature_map.get(rec.fid)
        if feat is not None:
            ctx.setFeature(feat)
        populate_vertex_scope(v_scope, rec, selection_index=idx, selection_count=total_rows)

        val = expr.evaluate(ctx)
        if expr.hasEvalError():
            err = (
                expr.evalErrorString()
                or QtCore.QCoreApplication.translate("VertexCalculator", "Evaluation error")
            )
            return [], err
        if val is not None and val != NULL and bool(val):
            matched.append(row)

    return matched, None


def apply_axis_updates(
    layer: QgsVectorLayer,
    records: Sequence[VertexRecord],
    updates_by_row: Dict[int, float],
    axis: str,
    command_text: Optional[str] = None,
) -> Tuple[bool, str, int]:
    """Apply calculated coordinate updates to a vector layer in one undoable edit command.

    :returns: (success, message, modified_feature_count).
    """
    if layer is None or not layer.isValid():
        return False, QtCore.QCoreApplication.translate("VertexCalculator", "No valid active vector layer."), 0
    if not layer.isEditable():
        return (
            False,
            QtCore.QCoreApplication.translate("VertexCalculator", "Layer must be in edit mode to apply changes."),
            0,
        )
    if not updates_by_row:
        return (
            False,
            QtCore.QCoreApplication.translate("VertexCalculator", "No valid vertex updates to apply."),
            0,
        )

    axis = axis.upper()
    by_fid: Dict[int, List[Tuple[VertexRecord, float]]] = defaultdict(list)
    for row, new_val in updates_by_row.items():
        if 0 <= row < len(records):
            by_fid[records[row].fid].append((records[row], float(new_val)))

    if not by_fid:
        return (
            False,
            QtCore.QCoreApplication.translate("VertexCalculator", "No matching features found for update."),
            0,
        )

    cmd_label = command_text or QtCore.QCoreApplication.translate(
        "VertexCalculator", "Bulk edit vertex {0}"
    ).format(axis)
    layer.beginEditCommand(cmd_label)
    changed_features = 0

    try:
        for fid, items in by_fid.items():
            feat = layer.getFeature(fid)
            if not feat.isValid():
                continue
            geom = QgsGeometry(feat.geometry())
            if geom.isNull() or geom.isEmpty():
                continue

            ag = geom.get()
            if ag is None:
                continue

            if axis == "Z" and not QgsWkbTypes.hasZ(geom.wkbType()):
                if not ag.addZValue(0.0):
                    raise RuntimeError(
                        QtCore.QCoreApplication.translate(
                            "VertexCalculator", "Could not add Z dimension to feature {0}."
                        ).format(fid)
                    )
            if axis == "M" and not QgsWkbTypes.hasM(geom.wkbType()):
                if not ag.addMValue(0.0):
                    raise RuntimeError(
                        QtCore.QCoreApplication.translate(
                            "VertexCalculator", "Could not add M dimension to feature {0}."
                        ).format(fid)
                    )

            for rec, new_val in items:
                vid = QgsVertexId(rec.part, rec.ring, rec.vertex)
                pt = ag.vertexAt(vid)
                x, y, z, m = pt.x(), pt.y(), pt.z(), pt.m()
                if axis == "X":
                    x = new_val
                elif axis == "Y":
                    y = new_val
                elif axis == "Z":
                    z = new_val
                elif axis == "M":
                    m = new_val
                else:
                    raise ValueError(f"Unsupported axis: {axis}")

                if not ag.moveVertex(vid, QgsPoint(x, y, z, m)):
                    raise RuntimeError(
                        QtCore.QCoreApplication.translate(
                            "VertexCalculator",
                            "Failed to move vertex ({0}, {1}, {2}) on feature {3}.",
                        ).format(rec.part, rec.ring, rec.vertex, fid)
                    )

            if not layer.changeGeometry(fid, geom):
                raise RuntimeError(
                    QtCore.QCoreApplication.translate(
                        "VertexCalculator", "Failed to update geometry for feature {0}."
                    ).format(fid)
                )
            changed_features += 1

        layer.endEditCommand()
        return (
            True,
            QtCore.QCoreApplication.translate(
                "VertexCalculator", "Updated {0} vertices across {1} feature(s)."
            ).format(len(updates_by_row), changed_features),
            changed_features,
        )
    except Exception as exc:
        layer.destroyEditCommand()
        return False, str(exc), 0


def insert_midpoint_vertices(
    layer: QgsVectorLayer,
    records: Sequence[VertexRecord],
    target_rows: Iterable[int],
) -> Tuple[bool, str]:
    """Insert a midpoint vertex after each targeted vertex (except open line endpoints)."""
    if layer is None or not layer.isEditable():
        return False, QtCore.QCoreApplication.translate("VertexCalculator", "Layer must be in edit mode.")

    by_fid_ring: Dict[Tuple[int, int, int], List[VertexRecord]] = defaultdict(list)
    for row in target_rows:
        if 0 <= row < len(records):
            rec = records[row]
            by_fid_ring[(rec.fid, rec.part, rec.ring)].append(rec)

    if not by_fid_ring:
        return False, QtCore.QCoreApplication.translate("VertexCalculator", "Select one or more vertices first.")

    # Group by fid so we do one changeGeometry per feature
    by_fid: Dict[int, List[VertexRecord]] = defaultdict(list)
    for recs in by_fid_ring.values():
        by_fid[recs[0].fid].extend(recs)

    layer.beginEditCommand(QtCore.QCoreApplication.translate("VertexCalculator", "Insert midpoint vertices"))
    inserted = 0
    try:
        for fid, recs in by_fid.items():
            feat = layer.getFeature(fid)
            if not feat.isValid():
                continue
            geom = QgsGeometry(feat.geometry())
            if geom.isNull() or geom.type() == POINT_GEOMETRY:
                continue

            ag = geom.get()
            has_z = QgsWkbTypes.hasZ(geom.wkbType())
            has_m = QgsWkbTypes.hasM(geom.wkbType())

            # Insert in descending vertex order so earlier indices stay valid
            sorted_recs = sorted(recs, key=lambda r: (r.part, r.ring, r.vertex), reverse=True)
            for rec in sorted_recs:
                raw_count = ag.vertexCount(rec.part, rec.ring)
                next_idx = rec.vertex + 1
                if next_idx >= raw_count:
                    continue
                p1 = ag.vertexAt(QgsVertexId(rec.part, rec.ring, rec.vertex))
                p2 = ag.vertexAt(QgsVertexId(rec.part, rec.ring, next_idx))
                mx = 0.5 * (p1.x() + p2.x())
                my = 0.5 * (p1.y() + p2.y())
                mz = 0.5 * (p1.z() + p2.z()) if has_z and not (math.isnan(p1.z()) or math.isnan(p2.z())) else math.nan
                mm = 0.5 * (p1.m() + p2.m()) if has_m and not (math.isnan(p1.m()) or math.isnan(p2.m())) else math.nan
                if ag.insertVertex(QgsVertexId(rec.part, rec.ring, next_idx), QgsPoint(mx, my, mz, mm)):
                    inserted += 1

            layer.changeGeometry(fid, geom)

        if inserted == 0:
            layer.destroyEditCommand()
            return (
                False,
                QtCore.QCoreApplication.translate(
                    "VertexCalculator",
                    "No midpoint vertices could be inserted (end vertices have no following segment).",
                ),
            )

        layer.endEditCommand()
        return (
            True,
            QtCore.QCoreApplication.translate(
                "VertexCalculator", "Inserted {0} midpoint vertex(es)."
            ).format(inserted),
        )
    except Exception as exc:
        layer.destroyEditCommand()
        return False, str(exc)


def delete_selected_vertices(
    layer: QgsVectorLayer,
    records: Sequence[VertexRecord],
    target_rows: Iterable[int],
) -> Tuple[bool, str]:
    """Delete selected vertices while preserving valid minimum vertex counts per ring."""
    if layer is None or not layer.isEditable():
        return False, QtCore.QCoreApplication.translate("VertexCalculator", "Layer must be in edit mode.")

    by_fid: Dict[int, List[VertexRecord]] = defaultdict(list)
    for row in target_rows:
        if 0 <= row < len(records):
            rec = records[row]
            by_fid[rec.fid].append(rec)

    if not by_fid:
        return False, QtCore.QCoreApplication.translate("VertexCalculator", "Select one or more vertices to delete.")

    layer.beginEditCommand(QtCore.QCoreApplication.translate("VertexCalculator", "Delete selected vertices"))
    deleted = 0
    try:
        for fid, recs in by_fid.items():
            feat = layer.getFeature(fid)
            if not feat.isValid():
                continue
            geom = QgsGeometry(feat.geometry())
            if geom.isNull():
                continue
            gtype = geom.type()
            if gtype == POINT_GEOMETRY:
                continue

            ag = geom.get()
            min_raw = 4 if gtype == POLYGON_GEOMETRY else 2

            # Group by (part, ring) and delete from highest index down
            by_ring: Dict[Tuple[int, int], List[int]] = defaultdict(list)
            for r in recs:
                by_ring[(r.part, r.ring)].append(r.vertex)

            for (p, ring_idx), v_indices in sorted(by_ring.items(), reverse=True):
                raw_count = ag.vertexCount(p, ring_idx)
                unique_indices = sorted(set(v_indices), reverse=True)
                for v_idx in unique_indices:
                    if raw_count <= min_raw:
                        break
                    if ag.deleteVertex(QgsVertexId(p, ring_idx, v_idx)):
                        deleted += 1
                        raw_count -= 1

            layer.changeGeometry(fid, geom)

        if deleted == 0:
            layer.destroyEditCommand()
            return (
                False,
                QtCore.QCoreApplication.translate(
                    "VertexCalculator", "Cannot delete vertices below minimum geometry vertex count."
                ),
            )

        layer.endEditCommand()
        return (
            True,
            QtCore.QCoreApplication.translate("VertexCalculator", "Deleted {0} vertex(es).").format(deleted),
        )
    except Exception as exc:
        layer.destroyEditCommand()
        return False, str(exc)


def _get_part_and_ring(ag, part_idx: int, ring_idx: int):
    """Return (is_multi, is_poly_part, part_geom, ring_geom) for a part/ring."""
    is_multi = (
        hasattr(ag, "geometryN")
        and hasattr(ag, "removeGeometry")
        and hasattr(ag, "insertGeometry")
    )
    part_geom = ag.geometryN(part_idx) if is_multi else ag
    is_poly_part = hasattr(part_geom, "exteriorRing")
    if is_poly_part:
        ring_geom = (
            part_geom.exteriorRing()
            if ring_idx == 0
            else part_geom.interiorRing(ring_idx - 1)
        )
    else:
        ring_geom = part_geom
    return is_multi, is_poly_part, part_geom, ring_geom


def _replace_part_or_ring(geom: QgsGeometry, ag, part_idx: int, ring_idx: int, new_ring):
    """Replace a ring or part on *geom* and return the updated (geom, ag)."""
    is_multi, is_poly_part, part_geom, _ = _get_part_and_ring(ag, part_idx, ring_idx)
    if is_poly_part:
        new_part = part_geom.clone()
        if ring_idx == 0:
            new_part.setExteriorRing(new_ring)
        else:
            int_rings = [
                new_ring if (i == ring_idx - 1) else new_part.interiorRing(i).clone()
                for i in range(new_part.numInteriorRings())
            ]
            new_part.setInteriorRings(int_rings)
        if is_multi:
            ag.removeGeometry(part_idx)
            ag.insertGeometry(new_part, part_idx)
        else:
            geom = QgsGeometry(new_part)
            ag = geom.get()
    else:
        if is_multi:
            ag.removeGeometry(part_idx)
            ag.insertGeometry(new_ring, part_idx)
        else:
            geom = QgsGeometry(new_ring)
            ag = geom.get()
    return geom, ag


def reverse_ring_order(
    layer: QgsVectorLayer,
    records: Sequence[VertexRecord],
    target_rows: Iterable[int],
) -> Tuple[bool, str]:
    """Reverse vertex order for each (fid, part, ring) touched by target_rows."""
    if layer is None or not layer.isEditable():
        return False, QtCore.QCoreApplication.translate("VertexCalculator", "Layer must be in edit mode.")

    touched_rings: Dict[int, set] = defaultdict(set)
    for row in target_rows:
        if 0 <= row < len(records):
            rec = records[row]
            touched_rings[rec.fid].add((rec.part, rec.ring))

    if not touched_rings:
        return False, QtCore.QCoreApplication.translate(
            "VertexCalculator", "Select vertices in the part/ring to reverse."
        )

    layer.beginEditCommand(QtCore.QCoreApplication.translate("VertexCalculator", "Reverse vertex order"))
    reversed_count = 0
    try:
        for fid, part_rings in touched_rings.items():
            feat = layer.getFeature(fid)
            if not feat.isValid():
                continue
            geom = QgsGeometry(feat.geometry())
            if geom.isNull() or geom.type() == POINT_GEOMETRY:
                continue

            ag = geom.get()
            if ag is None:
                continue

            for p, r in sorted(part_rings):
                raw_count = ag.vertexCount(p, r)
                if raw_count < 2:
                    continue
                _, _, _, ring_geom = _get_part_and_ring(ag, p, r)
                if ring_geom is not None and hasattr(ring_geom, "reversed"):
                    new_ring = ring_geom.reversed()
                    if new_ring is not None:
                        geom, ag = _replace_part_or_ring(geom, ag, p, r, new_ring)
                        reversed_count += 1

            layer.changeGeometry(fid, geom)

        if reversed_count == 0:
            layer.destroyEditCommand()
            return (
                False,
                QtCore.QCoreApplication.translate(
                    "VertexCalculator", "No multi-vertex parts/rings could be reversed."
                ),
            )

        layer.endEditCommand()
        return (
            True,
            QtCore.QCoreApplication.translate(
                "VertexCalculator", "Reversed vertex order on {0} part/ring(s)."
            ).format(reversed_count),
        )
    except Exception as exc:
        layer.destroyEditCommand()
        return False, str(exc)


def compute_chained_slope_updates(
    records: Sequence[VertexRecord],
    slope_results: Dict[int, Tuple[str, Optional[float], Optional[str]]],
    direction: str,
) -> Dict[int, Tuple[str, Optional[float], Optional[str]]]:
    """Convert per-row slope (%) results into chained vertex Z updates.

    - direction == 'ahead': processes rows ascending from first to furthest,
      holds current vertex fixed, and updates next_row (Z[next] = Z[cur] + slope/100 * seg).
    - direction == 'behind': processes rows descending from furthest to first,
      holds current vertex fixed, and updates prev_row (Z[prev] = Z[cur] - slope/100 * seg).
    """
    direction = direction.lower()
    if direction not in ("ahead", "behind"):
        raise ValueError(f"Invalid slope direction: {direction}")

    z_updates: Dict[int, Tuple[str, Optional[float], Optional[str]]] = {}
    running_z: Dict[int, float] = {}

    row_order = sorted(slope_results.keys(), reverse=(direction == "behind"))
    for row in row_order:
        _, slope_pct, err = slope_results[row]
        rec = records[row]
        if err is not None or slope_pct is None:
            if row not in z_updates:
                z_updates[row] = (
                    "Z",
                    None,
                    err or QtCore.QCoreApplication.translate("VertexCalculator", "Invalid slope"),
                )
            continue

        if direction == "behind":
            anchor_row = row
            target_row = rec.prev_row
            seg_len = rec.segment_length_prev
            missing_msg = QtCore.QCoreApplication.translate(
                "VertexCalculator", "No previous vertex in this part/ring"
            )
            sign = -1.0
        else:
            anchor_row = row
            target_row = rec.next_row
            seg_len = rec.segment_length_next
            missing_msg = QtCore.QCoreApplication.translate(
                "VertexCalculator", "No next vertex in this part/ring"
            )
            sign = 1.0

        if anchor_row is None or target_row is None:
            if row not in z_updates:
                z_updates[row] = ("Z", None, missing_msg)
            continue
        if seg_len <= 1e-12:
            if row not in z_updates:
                z_updates[row] = (
                    "Z",
                    None,
                    QtCore.QCoreApplication.translate("VertexCalculator", "Zero horizontal segment length"),
                )
            continue

        anchor_rec = records[anchor_row]
        anchor_z = running_z.get(anchor_row, 0.0 if anchor_rec.z is None else anchor_rec.z)
        new_z = anchor_z + sign * (float(slope_pct) / 100.0) * seg_len
        if math.isnan(new_z) or math.isinf(new_z):
            z_updates[target_row] = (
                "Z",
                None,
                QtCore.QCoreApplication.translate("VertexCalculator", "Resulting Z is NaN or infinite"),
            )
            continue
        running_z[target_row] = new_z
        z_updates[target_row] = ("Z", new_z, None)

    return z_updates


def apply_slope_edit(
    layer: QgsVectorLayer,
    records: Sequence[VertexRecord],
    row: int,
    direction: str,
    slope_pct: float,
) -> Tuple[bool, str, int]:
    """Apply a single inline Slope Behind (%) or Slope Ahead (%) edit to the layer.

    - 'behind': holds previous vertex fixed and updates current vertex Z.
    - 'ahead': holds current vertex fixed and updates next vertex Z.
    """
    if not (0 <= row < len(records)):
        return False, QtCore.QCoreApplication.translate("VertexCalculator", "Invalid vertex row."), 0

    direction = direction.lower()
    rec = records[row]
    if direction == "behind":
        anchor_row = rec.prev_row
        target_row = row
        seg_len = rec.segment_length_prev
        missing_msg = QtCore.QCoreApplication.translate(
            "VertexCalculator", "No previous vertex in this part/ring."
        )
    elif direction == "ahead":
        anchor_row = row
        target_row = rec.next_row
        seg_len = rec.segment_length_next
        missing_msg = QtCore.QCoreApplication.translate(
            "VertexCalculator", "No next vertex in this part/ring."
        )
    else:
        return (
            False,
            QtCore.QCoreApplication.translate("VertexCalculator", "Invalid slope direction: {0}").format(
                direction
            ),
            0,
        )

    if anchor_row is None or target_row is None:
        return False, missing_msg, 0
    if seg_len <= 1e-12:
        return (
            False,
            QtCore.QCoreApplication.translate("VertexCalculator", "Zero horizontal segment length."),
            0,
        )

    anchor_z = 0.0 if records[anchor_row].z is None else records[anchor_row].z
    new_z = anchor_z + (float(slope_pct) / 100.0) * seg_len
    if math.isnan(new_z) or math.isinf(new_z):
        return (
            False,
            QtCore.QCoreApplication.translate("VertexCalculator", "Resulting Z is NaN or infinite."),
            0,
        )

    label = (
        QtCore.QCoreApplication.translate("VertexCalculator", "Slope Behind")
        if direction == "behind"
        else QtCore.QCoreApplication.translate("VertexCalculator", "Slope Ahead")
    )
    return apply_axis_updates(
        layer=layer,
        records=records,
        updates_by_row={target_row: new_z},
        axis="Z",
        command_text=QtCore.QCoreApplication.translate(
            "VertexCalculator", "Edit {0} ({1:.3f}%)"
        ).format(label, slope_pct),
    )


def compute_new_curve_midpoint_for_radius(
    p0: QgsPoint,
    p1: QgsPoint,
    p2: QgsPoint,
    new_radius: float,
) -> Tuple[Optional[QgsPoint], Optional[str]]:
    """Compute a moved curve midpoint p1 achieving ``new_radius`` with endpoints p0, p2 fixed."""
    dx = p2.x() - p0.x()
    dy = p2.y() - p0.y()
    chord = math.hypot(dx, dy)
    if chord <= 1e-12:
        return None, QtCore.QCoreApplication.translate(
            "VertexCalculator", "Arc endpoints are coincident (zero chord length)."
        )

    if math.isnan(new_radius) or math.isinf(new_radius) or new_radius <= 0.0:
        return None, QtCore.QCoreApplication.translate(
            "VertexCalculator", "Radius must be a positive number."
        )

    half_c = chord * 0.5
    if new_radius < half_c - 1e-9:
        return None, QtCore.QCoreApplication.translate(
            "VertexCalculator", "Radius must be at least half the chord length ({0:.4f})."
        ).format(half_c)

    r = max(float(new_radius), half_c)
    mx = 0.5 * (p0.x() + p2.x())
    my = 0.5 * (p0.y() + p2.y())
    nx = -dy / chord
    ny = dx / chord
    signed_dist = (p1.x() - p0.x()) * nx + (p1.y() - p0.y()) * ny
    side = -1.0 if signed_dist < 0.0 else 1.0
    ux, uy = side * nx, side * ny

    old_r, cx, cy = QgsGeometryUtils.circleCenterRadius(p0, p1, p2)
    is_major = False
    if old_r > 0.0:
        is_major = ((cx - mx) * (p1.x() - mx) + (cy - my) * (p1.y() - my)) > 0.0

    d = math.sqrt(max(0.0, r * r - half_c * half_c))
    h = (r + d) if is_major else (r - d)
    return QgsPoint(mx + h * ux, my + h * uy, p1.z(), p1.m()), None


def validate_radius_updates(
    records: Sequence[VertexRecord],
    radius_results: Dict[int, Tuple[str, Optional[float], Optional[str]]],
) -> Dict[int, Tuple[str, Optional[float], Optional[str]]]:
    """Validate candidate radius values against each arc's chord length."""
    validated: Dict[int, Tuple[str, Optional[float], Optional[str]]] = {}
    for row, (_, new_r, err) in radius_results.items():
        if err is not None or new_r is None:
            validated[row] = ("RADIUS", None, err or QtCore.QCoreApplication.translate("VertexCalculator", "Invalid radius"))
            continue
        if not (0 <= row < len(records)):
            validated[row] = ("RADIUS", None, QtCore.QCoreApplication.translate("VertexCalculator", "Invalid vertex row."))
            continue
        rec = records[row]
        if not rec.is_curve_vertex or rec.prev_row is None or rec.next_row is None:
            validated[row] = (
                "RADIUS",
                None,
                QtCore.QCoreApplication.translate(
                    "VertexCalculator", "Not a curve midpoint vertex."
                ),
            )
            continue
        p0 = records[rec.prev_row]
        p2 = records[rec.next_row]
        _, geom_err = compute_new_curve_midpoint_for_radius(
            QgsPoint(p0.x, p0.y),
            QgsPoint(rec.x, rec.y),
            QgsPoint(p2.x, p2.y),
            float(new_r),
        )
        if geom_err:
            validated[row] = ("RADIUS", None, geom_err)
        else:
            validated[row] = ("RADIUS", float(new_r), None)
    return validated


def apply_radius_updates(
    layer: QgsVectorLayer,
    records: Sequence[VertexRecord],
    updates_by_row: Dict[int, float],
    command_text: Optional[str] = None,
) -> Tuple[bool, str, int]:
    """Apply circular arc radius updates by moving each targeted CurveVertex midpoint."""
    if layer is None or not layer.isValid():
        return False, QtCore.QCoreApplication.translate("VertexCalculator", "No valid active vector layer."), 0
    if not layer.isEditable():
        return (
            False,
            QtCore.QCoreApplication.translate("VertexCalculator", "Layer must be in edit mode to apply changes."),
            0,
        )
    if not updates_by_row:
        return (
            False,
            QtCore.QCoreApplication.translate("VertexCalculator", "No valid radius updates to apply."),
            0,
        )

    by_fid: Dict[int, List[Tuple[VertexRecord, float]]] = defaultdict(list)
    for row, new_r in updates_by_row.items():
        if 0 <= row < len(records):
            rec = records[row]
            if not rec.is_curve_vertex:
                return (
                    False,
                    QtCore.QCoreApplication.translate("VertexCalculator", "Row {0} is not a curve midpoint vertex.").format(
                        row
                    ),
                    0,
                )
            by_fid[rec.fid].append((rec, float(new_r)))

    if not by_fid:
        return (
            False,
            QtCore.QCoreApplication.translate("VertexCalculator", "No matching features found for update."),
            0,
        )

    cmd_label = command_text or QtCore.QCoreApplication.translate("VertexCalculator", "Edit curve radius")
    layer.beginEditCommand(cmd_label)
    changed_features = 0
    try:
        for fid, items in by_fid.items():
            feat = layer.getFeature(fid)
            if not feat.isValid():
                continue
            geom = QgsGeometry(feat.geometry())
            if geom.isNull() or geom.isEmpty():
                continue
            ag = geom.get()
            if ag is None:
                continue

            for rec, new_r in items:
                raw_count = ag.vertexCount(rec.part, rec.ring)
                if not (0 < rec.vertex < raw_count - 1):
                    raise RuntimeError(
                        QtCore.QCoreApplication.translate(
                            "VertexCalculator",
                            "Curve vertex ({0}, {1}, {2}) on feature {3} is missing arc endpoints.",
                        ).format(rec.part, rec.ring, rec.vertex, fid)
                    )
                p0 = ag.vertexAt(QgsVertexId(rec.part, rec.ring, rec.vertex - 1))
                p1 = ag.vertexAt(QgsVertexId(rec.part, rec.ring, rec.vertex))
                p2 = ag.vertexAt(QgsVertexId(rec.part, rec.ring, rec.vertex + 1))
                new_p1, err = compute_new_curve_midpoint_for_radius(p0, p1, p2, new_r)
                if err or new_p1 is None:
                    raise RuntimeError(err or "Failed to compute curve midpoint.")
                if not ag.moveVertex(QgsVertexId(rec.part, rec.ring, rec.vertex), new_p1):
                    raise RuntimeError(
                        QtCore.QCoreApplication.translate(
                            "VertexCalculator",
                            "Failed to move vertex ({0}, {1}, {2}) on feature {3}.",
                        ).format(rec.part, rec.ring, rec.vertex, fid)
                    )

            if not layer.changeGeometry(fid, geom):
                raise RuntimeError(
                    QtCore.QCoreApplication.translate(
                        "VertexCalculator", "Failed to update geometry for feature {0}."
                    ).format(fid)
                )
            changed_features += 1

        layer.endEditCommand()
        return (
            True,
            QtCore.QCoreApplication.translate(
                "VertexCalculator", "Updated radius on {0} curve(s) across {1} feature(s)."
            ).format(len(updates_by_row), changed_features),
            changed_features,
        )
    except Exception as exc:
        layer.destroyEditCommand()
        return False, str(exc), 0


def apply_radius_edit(
    layer: QgsVectorLayer,
    records: Sequence[VertexRecord],
    row: int,
    new_radius: float,
) -> Tuple[bool, str, int]:
    """Apply a single inline Radius edit to a curve midpoint vertex."""
    if not (0 <= row < len(records)):
        return False, QtCore.QCoreApplication.translate("VertexCalculator", "Invalid vertex row."), 0
    return apply_radius_updates(
        layer=layer,
        records=records,
        updates_by_row={row: float(new_radius)},
        command_text=QtCore.QCoreApplication.translate("VertexCalculator", "Edit Radius ({0:.3f})").format(
            float(new_radius)
        ),
    )


def _transform_curve_midpoints(
    layer: QgsVectorLayer,
    records: Sequence[VertexRecord],
    target_rows: Iterable[int],
    midpoint_fn,
    command_text: str,
    empty_msg: str,
    success_fmt: str,
) -> Tuple[bool, str]:
    """Apply a geometric transformation to selected CurveVertex midpoints in one undo command."""
    if layer is None or not layer.isEditable():
        return False, QtCore.QCoreApplication.translate("VertexCalculator", "Layer must be in edit mode.")

    by_fid: Dict[int, List[VertexRecord]] = defaultdict(list)
    for row in target_rows:
        if 0 <= row < len(records):
            rec = records[row]
            if rec.is_curve_vertex:
                by_fid[rec.fid].append(rec)

    if not by_fid:
        return False, empty_msg

    layer.beginEditCommand(command_text)
    updated = 0
    try:
        for fid, recs in by_fid.items():
            feat = layer.getFeature(fid)
            if not feat.isValid():
                continue
            geom = QgsGeometry(feat.geometry())
            if geom.isNull() or geom.isEmpty():
                continue
            ag = geom.get()
            if ag is None:
                continue

            feat_changed = False
            for rec in recs:
                raw_count = ag.vertexCount(rec.part, rec.ring)
                if not (0 < rec.vertex < raw_count - 1):
                    continue
                p0 = ag.vertexAt(QgsVertexId(rec.part, rec.ring, rec.vertex - 1))
                p1 = ag.vertexAt(QgsVertexId(rec.part, rec.ring, rec.vertex))
                p2 = ag.vertexAt(QgsVertexId(rec.part, rec.ring, rec.vertex + 1))
                new_p1 = midpoint_fn(p0, p1, p2)
                if new_p1 is None:
                    continue
                if ag.moveVertex(QgsVertexId(rec.part, rec.ring, rec.vertex), new_p1):
                    updated += 1
                    feat_changed = True

            if feat_changed and not layer.changeGeometry(fid, geom):
                raise RuntimeError(
                    QtCore.QCoreApplication.translate(
                        "VertexCalculator", "Failed to update geometry for feature {0}."
                    ).format(fid)
                )

        if updated == 0:
            layer.destroyEditCommand()
            return False, QtCore.QCoreApplication.translate(
                "VertexCalculator", "No non-degenerate circular arcs could be updated."
            )

        layer.endEditCommand()
        return True, success_fmt.format(updated)
    except Exception as exc:
        layer.destroyEditCommand()
        return False, str(exc)


def flip_curve_arcs(
    layer: QgsVectorLayer,
    records: Sequence[VertexRecord],
    target_rows: Iterable[int],
) -> Tuple[bool, str]:
    """Mirror selected circular arc(s) across their chord P0-P2 while keeping radius fixed."""

    def _mirror(p0: QgsPoint, p1: QgsPoint, p2: QgsPoint) -> Optional[QgsPoint]:
        dx = p2.x() - p0.x()
        dy = p2.y() - p0.y()
        chord = math.hypot(dx, dy)
        if chord <= 1e-12:
            return None
        nx = -dy / chord
        ny = dx / chord
        signed_dist = (p1.x() - p0.x()) * nx + (p1.y() - p0.y()) * ny
        if abs(signed_dist) <= 1e-12:
            return None
        return QgsPoint(
            p1.x() - 2.0 * signed_dist * nx,
            p1.y() - 2.0 * signed_dist * ny,
            p1.z(),
            p1.m(),
        )

    return _transform_curve_midpoints(
        layer=layer,
        records=records,
        target_rows=target_rows,
        midpoint_fn=_mirror,
        command_text=QtCore.QCoreApplication.translate("VertexCalculator", "Flip arc side"),
        empty_msg=QtCore.QCoreApplication.translate(
            "VertexCalculator", "Select one or more curve midpoint vertices to flip."
        ),
        success_fmt=QtCore.QCoreApplication.translate("VertexCalculator", "Flipped {0} arc(s)."),
    )


def toggle_curve_major_minor(
    layer: QgsVectorLayer,
    records: Sequence[VertexRecord],
    target_rows: Iterable[int],
) -> Tuple[bool, str]:
    """Toggle selected circular arc(s) between minor (<180°) and major (>180°) on the same chord side."""
    saw_semicircle = [False]

    def _complement(p0: QgsPoint, p1: QgsPoint, p2: QgsPoint) -> Optional[QgsPoint]:
        dx = p2.x() - p0.x()
        dy = p2.y() - p0.y()
        chord = math.hypot(dx, dy)
        if chord <= 1e-12:
            return None
        r_val, cx, cy = QgsGeometryUtils.circleCenterRadius(p0, p1, p2)
        if r_val <= 0.0 or math.isnan(r_val) or math.isinf(r_val):
            return None

        half_c = chord * 0.5
        d = math.sqrt(max(0.0, r_val * r_val - half_c * half_c))
        if d <= 1e-7:
            saw_semicircle[0] = True
            return None

        mx = 0.5 * (p0.x() + p2.x())
        my = 0.5 * (p0.y() + p2.y())
        nx = -dy / chord
        ny = dx / chord
        signed_dist = (p1.x() - p0.x()) * nx + (p1.y() - p0.y()) * ny
        if abs(signed_dist) <= 1e-12:
            return None
        side = -1.0 if signed_dist < 0.0 else 1.0
        ux, uy = side * nx, side * ny

        is_major = ((cx - mx) * (p1.x() - mx) + (cy - my) * (p1.y() - my)) > 0.0
        new_h = (r_val - d) if is_major else (r_val + d)
        return QgsPoint(mx + new_h * ux, my + new_h * uy, p1.z(), p1.m())

    ok, msg = _transform_curve_midpoints(
        layer=layer,
        records=records,
        target_rows=target_rows,
        midpoint_fn=_complement,
        command_text=QtCore.QCoreApplication.translate("VertexCalculator", "Toggle major/minor arc"),
        empty_msg=QtCore.QCoreApplication.translate(
            "VertexCalculator", "Select one or more curve midpoint vertices to toggle major/minor."
        ),
        success_fmt=QtCore.QCoreApplication.translate(
            "VertexCalculator", "Toggled major/minor on {0} arc(s)."
        ),
    )
    if not ok and saw_semicircle[0]:
        return False, QtCore.QCoreApplication.translate(
            "VertexCalculator",
            "Arc is a 180° semicircle (minor and major arcs are identical; use Flip Arc to mirror side).",
        )
    return ok, msg


def _split_ring_curve_at_distance(ring_geom, dist: float):
    """Return a copy of *ring_geom* with an added vertex at 2D distance *dist*."""
    ring_len = float(ring_geom.length())
    c1 = ring_geom.curveSubstring(0.0, dist)
    c2 = ring_geom.curveSubstring(dist, ring_len)
    if c1 is None or c2 is None or c1.isEmpty() or c2.isEmpty():
        return None

    if hasattr(ring_geom, "nCurves"):
        parts = []
        for half in (c1, c2):
            for idx in range(half.nCurves()):
                sub = half.curveAt(idx)
                if sub is not None and not sub.isEmpty():
                    parts.append(sub.clone())
        merged = []
        for sub in parts:
            if merged and type(merged[-1]) is type(sub) and hasattr(merged[-1], "append"):
                merged[-1].append(sub)
            else:
                merged.append(sub)
        new_cc = QgsCompoundCurve()
        for sub in merged:
            new_cc.addCurve(sub)
        return new_cc

    new_ring = c1.clone()
    new_ring.append(c2)
    return new_ring


def insert_vertex_at_distance(
    layer: QgsVectorLayer,
    records: Sequence[VertexRecord],
    target_rows: Iterable[int],
    distance: float,
    from_selected: bool = False,
) -> Tuple[bool, str]:
    """Insert a vertex at a specific 2D distance along the targeted part/ring (straight or curved)."""
    if layer is None or not layer.isEditable():
        return False, QtCore.QCoreApplication.translate("VertexCalculator", "Layer must be in edit mode.")
    if math.isnan(distance) or math.isinf(distance):
        return False, QtCore.QCoreApplication.translate("VertexCalculator", "Distance must be a finite number.")

    row_list = [r for r in target_rows if 0 <= r < len(records)]
    ring_anchors: Dict[Tuple[int, int, int], VertexRecord] = {}
    for r in row_list:
        rec = records[r]
        key = (rec.fid, rec.part, rec.ring)
        if key not in ring_anchors:
            ring_anchors[key] = rec

    if not ring_anchors and not from_selected and records:
        unique_rings = {(rec.fid, rec.part, rec.ring): rec for rec in records}
        if len(unique_rings) == 1:
            ring_anchors = unique_rings

    if not ring_anchors:
        return False, QtCore.QCoreApplication.translate(
            "VertexCalculator", "Select a vertex in the target part/ring first."
        )

    by_fid: Dict[int, List[Tuple[int, int, VertexRecord]]] = defaultdict(list)
    for (fid, part, ring), anchor in ring_anchors.items():
        by_fid[fid].append((part, ring, anchor))

    layer.beginEditCommand(
        QtCore.QCoreApplication.translate("VertexCalculator", "Insert vertex at distance")
    )
    inserted = 0
    last_err: Optional[str] = None
    try:
        for fid, ring_items in by_fid.items():
            feat = layer.getFeature(fid)
            if not feat.isValid():
                continue
            geom = QgsGeometry(feat.geometry())
            if geom.isNull() or geom.type() == POINT_GEOMETRY:
                continue

            ag = geom.get()
            if ag is None:
                continue
            geom_changed = False

            for p, r, anchor in ring_items:
                _, _, _, ring_geom = _get_part_and_ring(ag, p, r)
                if ring_geom is None or not hasattr(ring_geom, "curveSubstring"):
                    continue

                raw_count = ag.vertexCount(p, r)
                pts = [ag.vertexAt(QgsVertexId(p, r, v)) for v in range(raw_count)]
                cum_dists, _ = _compute_ring_2d_distances(ag, p, r, pts)
                ring_len = cum_dists[-1] if cum_dists else 0.0
                if ring_len <= 1e-12:
                    last_err = QtCore.QCoreApplication.translate(
                        "VertexCalculator", "Target part/ring has zero length."
                    )
                    continue

                abs_dist = (anchor.distance_from_start + float(distance)) if from_selected else float(distance)
                if abs_dist <= 1e-9 or abs_dist >= ring_len - 1e-9:
                    last_err = QtCore.QCoreApplication.translate(
                        "VertexCalculator", "Distance must be between 0 and {0:.4f}."
                    ).format(ring_len)
                    continue

                if any(abs(cd - abs_dist) <= 1e-7 for cd in cum_dists):
                    last_err = QtCore.QCoreApplication.translate(
                        "VertexCalculator", "A vertex already exists at distance {0:.4f}."
                    ).format(abs_dist)
                    continue

                new_ring = _split_ring_curve_at_distance(ring_geom, abs_dist)
                if new_ring is None:
                    last_err = QtCore.QCoreApplication.translate(
                        "VertexCalculator", "Could not split geometry at distance {0:.4f}."
                    ).format(abs_dist)
                    continue

                geom, ag = _replace_part_or_ring(geom, ag, p, r, new_ring)
                inserted += 1
                geom_changed = True

            if geom_changed and not layer.changeGeometry(fid, geom):
                raise RuntimeError(
                    QtCore.QCoreApplication.translate(
                        "VertexCalculator", "Failed to update geometry for feature {0}."
                    ).format(fid)
                )

        if inserted == 0:
            layer.destroyEditCommand()
            return False, last_err or QtCore.QCoreApplication.translate(
                "VertexCalculator", "No vertex could be inserted at the specified distance."
            )

        layer.endEditCommand()
        return True, QtCore.QCoreApplication.translate(
            "VertexCalculator", "Inserted {0} vertex(es) at distance."
        ).format(inserted)
    except Exception as exc:
        layer.destroyEditCommand()
        return False, str(exc)
