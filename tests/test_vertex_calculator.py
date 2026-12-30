"""Unit tests for Advanced Vertex Editor model, calculator, and layer edits."""

import math
import os
import sys
import unittest

from qgis.core import QgsFeature, QgsGeometry, QgsVectorLayer

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TESTS_DIR)
for p in (TESTS_DIR, REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from _qgis_env import ensure_qgis  # noqa: E402

from advanced_vertex_editor.vertex_calculator import (  # noqa: E402
    OP_ADD,
    OP_CLAMP,
    OP_COPY,
    OP_MULTIPLY,
    OP_ROUND,
    OP_SET,
    apply_axis_updates,
    apply_radius_edit,
    apply_radius_updates,
    apply_slope_edit,
    compute_chained_slope_updates,
    compute_expression_edit,
    compute_linear_interpolation,
    compute_quick_edit,
    delete_selected_vertices,
    flip_curve_arcs,
    insert_midpoint_vertices,
    insert_vertex_at_distance,
    reverse_ring_order,
    toggle_curve_major_minor,
    validate_radius_updates,
)
from advanced_vertex_editor.vertex_model import (  # noqa: E402
    VertexTableModel,
    extract_vertices_from_features,
)


def setUpModule():
    ensure_qgis()


def _make_line_z_layer():
    layer = QgsVectorLayer(
        "LineStringZ?crs=EPSG:3857&field=base_z:double",
        "lines",
        "memory",
    )
    f = QgsFeature(layer.fields())
    # Distances: (0,0)->(10,0) = 10, (10,0)->(40,0) = 30, total = 40
    f.setGeometry(QgsGeometry.fromWkt("LineString Z (0 0 100, 10 0 110, 40 0 140)"))
    f.setAttributes([5.0])
    layer.dataProvider().addFeatures([f])
    layer.updateExtents()
    return layer


def _make_polygon_z_layer():
    layer = QgsVectorLayer(
        "PolygonZ?crs=EPSG:3857&field=name:string",
        "polys",
        "memory",
    )
    f = QgsFeature(layer.fields())
    f.setGeometry(QgsGeometry.fromWkt("Polygon Z ((0 0 10, 10 0 20, 10 10 30, 0 10 40, 0 0 10))"))
    f.setAttributes(["box"])
    layer.dataProvider().addFeatures([f])
    layer.updateExtents()
    return layer


class TestVertexExtractionAndModel(unittest.TestCase):
    def test_extract_line_z_distances_and_progress(self):
        layer = _make_line_z_layer()
        recs, fmap = extract_vertices_from_features(layer.getFeatures())
        self.assertEqual(len(recs), 3)
        self.assertEqual(len(fmap), 1)
        self.assertAlmostEqual(recs[0].distance_from_start, 0.0)
        self.assertAlmostEqual(recs[1].distance_from_start, 10.0)
        self.assertAlmostEqual(recs[2].distance_from_start, 40.0)
        self.assertAlmostEqual(recs[1].total_length, 40.0)
        self.assertAlmostEqual(recs[1].progress, 0.25)
        self.assertAlmostEqual(recs[2].progress, 1.0)
        self.assertTrue(recs[0].has_z)
        self.assertFalse(recs[0].has_m)

    def test_extract_polygon_skips_duplicate_closing_vertex(self):
        layer = _make_polygon_z_layer()
        recs, _ = extract_vertices_from_features(layer.getFeatures())
        # 5 raw points -> 4 unique ring vertices
        self.assertEqual(len(recs), 4)
        self.assertEqual([r.z for r in recs], [10.0, 20.0, 30.0, 40.0])
        self.assertTrue(recs[0].is_polygon_ring)
        self.assertAlmostEqual(recs[0].total_length, 40.0)

    def test_table_model_preview_and_delta(self):
        layer = _make_line_z_layer()
        recs, _ = extract_vertices_from_features(layer.getFeatures())
        model = VertexTableModel()
        model.set_records(recs, editable=True)
        model.set_precision(2)
        self.assertEqual(model.rowCount(), 3)
        self.assertEqual(model.data(model.index(1, VertexTableModel.COL_Z)), "110.00")

        model.apply_preview({1: ("Z", 125.5, None)})
        self.assertEqual(
            model.data(model.index(1, VertexTableModel.COL_PREVIEW)),
            "Z: 125.50",
        )
        self.assertEqual(
            model.data(model.index(1, VertexTableModel.COL_DELTA)),
            "+15.50",
        )


class TestQuickEditAndInterpolation(unittest.TestCase):
    def test_quick_operations(self):
        layer = _make_line_z_layer()
        recs, _ = extract_vertices_from_features(layer.getFeatures())

        res_set = compute_quick_edit(recs, [0, 2], "Z", OP_SET, value=42.5)
        self.assertEqual(res_set[0][1], 42.5)
        self.assertEqual(res_set[2][1], 42.5)

        res_add = compute_quick_edit(recs, [0, 1, 2], "Z", OP_ADD, value=-10.0)
        self.assertEqual([res_add[i][1] for i in range(3)], [90.0, 100.0, 130.0])

        res_mul = compute_quick_edit(recs, [0, 1], "Z", OP_MULTIPLY, value=2.0)
        self.assertEqual([res_mul[0][1], res_mul[1][1]], [200.0, 220.0])

        res_clamp = compute_quick_edit(recs, [0, 1, 2], "Z", OP_CLAMP, value=105.0, value2=120.0)
        self.assertEqual([res_clamp[i][1] for i in range(3)], [105.0, 110.0, 120.0])

        res_copy = compute_quick_edit(recs, [1], "M", OP_COPY, source_axis="Z")
        self.assertEqual(res_copy[1][1], 110.0)

        res_round = compute_quick_edit(recs, [0], "X", OP_ROUND, value=0)
        self.assertEqual(res_round[0][1], 0.0)

    def test_linear_interpolation_by_distance_vs_index(self):
        layer = _make_line_z_layer()
        recs, _ = extract_vertices_from_features(layer.getFeatures())

        # Distances are 0, 10, 40 -> fraction at row 1 is 0.25 -> 0 + 0.25*(100) = 25.0
        by_dist = compute_linear_interpolation(
            recs,
            [0, 1, 2],
            "Z",
            mode="distance",
            use_endpoint_values=False,
            start_value=0.0,
            end_value=100.0,
        )
        self.assertAlmostEqual(by_dist[0][1], 0.0)
        self.assertAlmostEqual(by_dist[1][1], 25.0)
        self.assertAlmostEqual(by_dist[2][1], 100.0)

        # By index: fraction at row 1 is 0.5 -> 50.0
        by_idx = compute_linear_interpolation(
            recs,
            [0, 1, 2],
            "Z",
            mode="index",
            use_endpoint_values=False,
            start_value=0.0,
            end_value=100.0,
        )
        self.assertAlmostEqual(by_idx[1][1], 50.0)

        # Using endpoint values (100 and 140)
        from_ep = compute_linear_interpolation(
            recs,
            [0, 1, 2],
            "Z",
            mode="distance",
            use_endpoint_values=True,
        )
        self.assertAlmostEqual(from_ep[1][1], 110.0)


class TestExpressionAndLayerApplication(unittest.TestCase):
    def test_expression_with_vertex_vars_and_layer_field(self):
        layer = _make_line_z_layer()
        recs, fmap = extract_vertices_from_features(layer.getFeatures())

        results, parse_err = compute_expression_edit(
            layer=layer,
            records=recs,
            feature_map=fmap,
            target_rows=[0, 1, 2],
            axis="Z",
            expression_text='"base_z" + @distance_from_start * 0.5',
        )
        self.assertIsNone(parse_err)
        self.assertAlmostEqual(results[0][1], 5.0)
        self.assertAlmostEqual(results[1][1], 10.0)
        self.assertAlmostEqual(results[2][1], 25.0)

    def test_expression_parser_error(self):
        layer = _make_line_z_layer()
        recs, fmap = extract_vertices_from_features(layer.getFeatures())
        _, parse_err = compute_expression_edit(
            layer=layer,
            records=recs,
            feature_map=fmap,
            target_rows=[0],
            axis="Z",
            expression_text="@vertex_z + (",
        )
        self.assertIsNotNone(parse_err)

    def test_apply_updates_and_single_undo(self):
        layer = _make_line_z_layer()
        self.assertTrue(layer.startEditing())
        recs, _ = extract_vertices_from_features(layer.getFeatures())

        ok, _, count = apply_axis_updates(
            layer=layer,
            records=recs,
            updates_by_row={0: 200.0, 1: 210.0, 2: 220.0},
            axis="Z",
            command_text="Bulk Z set",
        )
        self.assertTrue(ok)
        self.assertEqual(count, 1)

        feat = next(layer.getFeatures())
        zs = [v.z() for v in feat.geometry().vertices()]
        self.assertEqual(zs, [200.0, 210.0, 220.0])

        # Single undo restores all three vertices at once
        layer.undoStack().undo()
        feat_undone = next(layer.getFeatures())
        zs_undone = [v.z() for v in feat_undone.geometry().vertices()]
        self.assertEqual(zs_undone, [100.0, 110.0, 140.0])
        layer.rollBack()

    def test_apply_z_promotes_2d_layer_geometry(self):
        layer = QgsVectorLayer("LineString?crs=EPSG:3857", "line2d", "memory")
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt("LineString (0 0, 10 0)"))
        layer.dataProvider().addFeatures([f])

        self.assertTrue(layer.startEditing())
        recs, _ = extract_vertices_from_features(layer.getFeatures())
        ok, _, _ = apply_axis_updates(layer, recs, {0: 15.0, 1: 25.0}, "Z")
        self.assertTrue(ok)

        feat = next(layer.getFeatures())
        zs = [v.z() for v in feat.geometry().vertices()]
        self.assertEqual(zs, [15.0, 25.0])
        layer.rollBack()

    def test_polygon_vertex_0_update_keeps_ring_closed(self):
        layer = _make_polygon_z_layer()
        self.assertTrue(layer.startEditing())
        recs, _ = extract_vertices_from_features(layer.getFeatures())

        ok, _, _ = apply_axis_updates(layer, recs, {0: 99.0}, "Z")
        self.assertTrue(ok)
        feat = next(layer.getFeatures())
        pts = list(feat.geometry().vertices())
        self.assertEqual(len(pts), 5)
        self.assertEqual(pts[0].z(), 99.0)
        self.assertEqual(pts[-1].z(), 99.0)
        layer.rollBack()

    def test_insert_delete_and_reverse_vertices(self):
        layer = _make_line_z_layer()
        self.assertTrue(layer.startEditing())
        recs, _ = extract_vertices_from_features(layer.getFeatures())

        ok_ins, _ = insert_midpoint_vertices(layer, recs, [0])
        self.assertTrue(ok_ins)
        recs2, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertEqual(len(recs2), 4)
        self.assertAlmostEqual(recs2[1].x, 5.0)
        self.assertAlmostEqual(recs2[1].z, 105.0)

        ok_del, _ = delete_selected_vertices(layer, recs2, [1])
        self.assertTrue(ok_del)
        recs3, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertEqual(len(recs3), 3)

        ok_rev, _ = reverse_ring_order(layer, recs3, [0])
        self.assertTrue(ok_rev)
        recs4, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertEqual([r.x for r in recs4], [40.0, 10.0, 0.0])
        self.assertEqual([r.z for r in recs4], [140.0, 110.0, 100.0])
        layer.rollBack()

        # Reversing a CurvePolygon Z outer ring preserves exact shape, length, and area
        cp_layer = QgsVectorLayer("CurvePolygonZ?crs=EPSG:3857", "cp_rev", "memory")
        f_cp = QgsFeature(cp_layer.fields())
        f_cp.setGeometry(
            QgsGeometry.fromWkt(
                "CurvePolygon Z (CompoundCurve Z ((-10 0 1, 10 0 2), CircularString Z (10 0 2, 0 10 5, -10 0 1)), "
                "CircularString Z (-2 2 0, 0 4 0, 2 2 0, 0 0 0, -2 2 0))"
            )
        )
        cp_layer.dataProvider().addFeatures([f_cp])
        self.assertTrue(cp_layer.startEditing())
        orig_geom = next(cp_layer.getFeatures()).geometry()
        orig_len = orig_geom.length()
        orig_area = orig_geom.area()

        crecs, _ = extract_vertices_from_features(cp_layer.getFeatures())
        inner_row = next(i for i, r in enumerate(crecs) if r.ring == 1)
        ok_rev_cp, _ = reverse_ring_order(cp_layer, crecs, [0, inner_row])
        self.assertTrue(ok_rev_cp)
        rev_geom = next(cp_layer.getFeatures()).geometry()
        self.assertTrue(rev_geom.isGeosValid())
        self.assertAlmostEqual(rev_geom.length(), orig_len, places=5)
        self.assertAlmostEqual(rev_geom.area(), orig_area, places=5)
        cp_layer.rollBack()

    def test_slope_ahead_and_behind_extraction_and_editing(self):
        layer = _make_line_z_layer()
        recs, _ = extract_vertices_from_features(layer.getFeatures())
        # LineString Z (0 0 100, 10 0 110, 40 0 140) -> 100% slope on both segments
        self.assertIsNone(recs[0].slope_behind)
        self.assertAlmostEqual(recs[0].slope_ahead, 100.0)
        self.assertAlmostEqual(recs[1].slope_behind, 100.0)
        self.assertAlmostEqual(recs[1].slope_ahead, 100.0)
        self.assertAlmostEqual(recs[2].slope_behind, 100.0)
        self.assertIsNone(recs[2].slope_ahead)

        # Polygon ring wrap-around slopes: (0,0,10)->(10,0,20)->(10,10,30)->(0,10,40)->(0,0,10)
        poly_layer = _make_polygon_z_layer()
        precs, _ = extract_vertices_from_features(poly_layer.getFeatures())
        self.assertAlmostEqual(precs[0].slope_behind, -300.0)  # (10 - 40) / 10 * 100
        self.assertAlmostEqual(precs[3].slope_ahead, -300.0)

        # Inline edit Slope Ahead on row 0 -> updates row 1 Z
        self.assertTrue(layer.startEditing())
        ok, _, _ = apply_slope_edit(layer, recs, row=0, direction="ahead", slope_pct=5.0)
        self.assertTrue(ok)
        recs2, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertAlmostEqual(recs2[0].z, 100.0)
        self.assertAlmostEqual(recs2[1].z, 100.5)
        self.assertAlmostEqual(recs2[0].slope_ahead, 5.0)

        # Inline edit Slope Behind on row 2 -> holds row 1 fixed, updates row 2 Z
        ok2, _, _ = apply_slope_edit(layer, recs2, row=2, direction="behind", slope_pct=-10.0)
        self.assertTrue(ok2)
        recs3, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertAlmostEqual(recs3[1].z, 100.5)
        self.assertAlmostEqual(recs3[2].z, 97.5)
        self.assertAlmostEqual(recs3[2].slope_behind, -10.0)

        # Chained bulk Slope Ahead = 2.0% across all rows [0, 1, 2] (including final vertex)
        chained_all = compute_chained_slope_updates(
            recs3,
            {
                0: ("SLOPE_AHEAD", 2.0, None),
                1: ("SLOPE_AHEAD", 2.0, None),
                2: ("SLOPE_AHEAD", 2.0, None),
            },
            direction="ahead",
        )
        self.assertAlmostEqual(chained_all[1][1], 100.2)
        self.assertAlmostEqual(chained_all[2][1], 100.8)
        self.assertIsNone(chained_all[2][2])

        # Chained bulk Slope Behind = 10.0% across all rows [0, 1, 2]:
        # holds furthest vertex (row 2: Z=97.5) fixed and chains backward to row 0
        # seg(1->2)=30 -> row 1 Z = 97.5 - 3.0 = 94.5; seg(0->1)=10 -> row 0 Z = 94.5 - 1.0 = 93.5
        chained_behind = compute_chained_slope_updates(
            recs3,
            {
                0: ("SLOPE_BEHIND", 10.0, None),
                1: ("SLOPE_BEHIND", 10.0, None),
                2: ("SLOPE_BEHIND", 10.0, None),
            },
            direction="behind",
        )
        self.assertNotIn(2, chained_behind)
        self.assertAlmostEqual(chained_behind[1][1], 94.5)
        self.assertAlmostEqual(chained_behind[0][1], 93.5)
        self.assertIsNone(chained_behind[0][2])

        # Model setData accepts '2.5%' and emits slopeEditRequested
        model = VertexTableModel()
        model.set_records(recs3, editable=True)
        captured = []
        model.slopeEditRequested.connect(lambda r, d, v: captured.append((r, d, v)))
        self.assertTrue(model.setData(model.index(0, VertexTableModel.COL_SLOPE_AHEAD), "2.5%"))
        self.assertEqual(captured, [(0, "ahead", 2.5)])
        layer.rollBack()

    def test_curved_geometries_arc_distance_and_slopes(self):
        # CircularString Z: semicircle of radius 10 from (-10, 0, 0) through (0, 10, 5) to (10, 0, 10)
        # Half-arc 2D length = 5 * pi, full arc = 10 * pi
        half_arc = 5.0 * math.pi
        full_arc = 10.0 * math.pi
        cs_layer = QgsVectorLayer("CircularStringZ?crs=EPSG:3857", "arc", "memory")
        f_cs = QgsFeature(cs_layer.fields())
        f_cs.setGeometry(QgsGeometry.fromWkt("CircularString Z (-10 0 0, 0 10 5, 10 0 10)"))
        cs_layer.dataProvider().addFeatures([f_cs])

        recs, _ = extract_vertices_from_features(cs_layer.getFeatures())
        self.assertEqual(len(recs), 3)
        self.assertAlmostEqual(recs[0].distance_from_start, 0.0, places=5)
        self.assertAlmostEqual(recs[1].distance_from_start, half_arc, places=5)
        self.assertAlmostEqual(recs[2].distance_from_start, full_arc, places=5)
        self.assertAlmostEqual(recs[0].total_length, full_arc, places=5)
        self.assertAlmostEqual(recs[0].segment_length_next, half_arc, places=5)
        self.assertAlmostEqual(recs[1].segment_length_prev, half_arc, places=5)
        self.assertAlmostEqual(recs[1].slope_behind, (5.0 / half_arc) * 100.0, places=5)
        self.assertAlmostEqual(recs[0].slope_ahead, (5.0 / half_arc) * 100.0, places=5)

        # Chained Slope Ahead = 10% along the semicircle uses 2D arc lengths
        chained = compute_chained_slope_updates(
            recs,
            {
                0: ("SLOPE_AHEAD", 10.0, None),
                1: ("SLOPE_AHEAD", 10.0, None),
                2: ("SLOPE_AHEAD", 10.0, None),
            },
            direction="ahead",
        )
        self.assertAlmostEqual(chained[1][1], 0.10 * half_arc, places=5)
        self.assertAlmostEqual(chained[2][1], 0.10 * full_arc, places=5)

        # CurvePolygon Z: 20m straight chord (-10,0)->(10,0), then 10*pi upper semicircle back to (-10,0)
        cp_layer = QgsVectorLayer("CurvePolygonZ?crs=EPSG:3857", "curve_poly", "memory")
        f_cp = QgsFeature(cp_layer.fields())
        f_cp.setGeometry(
            QgsGeometry.fromWkt(
                "CurvePolygon Z (CompoundCurve Z ((-10 0 0, 10 0 0), CircularString Z (10 0 0, 0 10 5, -10 0 0)))"
            )
        )
        cp_layer.dataProvider().addFeatures([f_cp])

        precs, _ = extract_vertices_from_features(cp_layer.getFeatures())
        self.assertEqual(len(precs), 3)
        self.assertAlmostEqual(precs[0].segment_length_next, 20.0, places=5)
        self.assertAlmostEqual(precs[1].segment_length_next, half_arc, places=5)
        self.assertAlmostEqual(precs[2].segment_length_next, half_arc, places=5)
        self.assertAlmostEqual(precs[0].segment_length_prev, half_arc, places=5)
        self.assertAlmostEqual(precs[2].slope_ahead, (-5.0 / half_arc) * 100.0, places=5)
        self.assertAlmostEqual(precs[0].slope_behind, (-5.0 / half_arc) * 100.0, places=5)

    def test_curve_radius_extraction_validation_and_editing(self):
        # CompoundCurve Z: straight (-20,0)->(-10,0), semicircle (-10,0)->(0,10)->(10,0) [R=10], straight (10,0)->(20,0)
        layer = QgsVectorLayer("CompoundCurveZ?crs=EPSG:3857", "cc", "memory")
        f = QgsFeature(layer.fields())
        f.setGeometry(
            QgsGeometry.fromWkt(
                "CompoundCurve Z ((-20 0 0, -10 0 0), CircularString Z (-10 0 0, 0 10 5, 10 0 10), (10 0 10, 20 0 10))"
            )
        )
        layer.dataProvider().addFeatures([f])

        recs, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertEqual(len(recs), 5)
        self.assertFalse(recs[0].is_curve_vertex)
        self.assertIsNone(recs[0].radius)
        self.assertFalse(recs[1].is_curve_vertex)
        self.assertIsNone(recs[1].radius)
        self.assertTrue(recs[2].is_curve_vertex)
        self.assertAlmostEqual(recs[2].radius, 10.0, places=5)
        self.assertFalse(recs[3].is_curve_vertex)
        self.assertIsNone(recs[3].radius)
        self.assertFalse(recs[4].is_curve_vertex)
        self.assertIsNone(recs[4].radius)

        # Validation rejects radius < half chord (half chord = 10.0)
        bad_val = validate_radius_updates(recs, {2: ("RADIUS", 5.0, None)})
        self.assertIsNone(bad_val[2][1])
        self.assertIsNotNone(bad_val[2][2])

        # Inline radius edit to 25.0 preserves Z=5 and endpoints (-10,0) / (10,0)
        self.assertTrue(layer.startEditing())
        ok, _, _ = apply_radius_edit(layer, recs, row=2, new_radius=25.0)
        self.assertTrue(ok)
        recs2, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertAlmostEqual(recs2[2].radius, 25.0, places=5)
        self.assertAlmostEqual(recs2[2].z, 5.0, places=5)
        self.assertAlmostEqual(recs2[1].x, -10.0, places=5)
        self.assertAlmostEqual(recs2[3].x, 10.0, places=5)

        # Undo restores original radius 10.0
        layer.undoStack().undo()
        recs_undo, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertAlmostEqual(recs_undo[2].radius, 10.0, places=5)

        # Model flags & setData emit radiusEditRequested only on curve vertex
        model = VertexTableModel()
        model.set_records(recs_undo, editable=True)
        captured = []
        model.radiusEditRequested.connect(lambda r, v: captured.append((r, v)))
        self.assertFalse(model.setData(model.index(1, VertexTableModel.COL_RADIUS), "20.0"))
        self.assertTrue(model.setData(model.index(2, VertexTableModel.COL_RADIUS), "20.0"))
        self.assertEqual(captured, [(2, 20.0)])

        # CurvePolygon Z radius edit keeps ring valid and updates radius
        cp_layer = QgsVectorLayer("CurvePolygonZ?crs=EPSG:3857", "cp", "memory")
        f_cp = QgsFeature(cp_layer.fields())
        f_cp.setGeometry(
            QgsGeometry.fromWkt(
                "CurvePolygon Z (CompoundCurve Z ((-10 0 0, 10 0 0), CircularString Z (10 0 0, 0 10 5, -10 0 0)))"
            )
        )
        cp_layer.dataProvider().addFeatures([f_cp])
        self.assertTrue(cp_layer.startEditing())
        precs, _ = extract_vertices_from_features(cp_layer.getFeatures())
        self.assertTrue(precs[2].is_curve_vertex)
        self.assertAlmostEqual(precs[2].radius, 10.0, places=5)
        ok_cp, _, _ = apply_radius_updates(cp_layer, precs, {2: 20.0})
        self.assertTrue(ok_cp)
        precs2, _ = extract_vertices_from_features(cp_layer.getFeatures())
        self.assertAlmostEqual(precs2[2].radius, 20.0, places=5)
        cp_layer.rollBack()
        layer.rollBack()

    def test_flip_arc_and_toggle_major_minor(self):
        # Asymmetric chord (-8, 6) -> (8, 6) with midpoint (0, 10): circle center (0, 0), R = 10
        layer = QgsVectorLayer("CircularStringZ?crs=EPSG:3857", "arcs", "memory")
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt("CircularString Z (-8 6 1, 0 10 5, 8 6 9)"))
        layer.dataProvider().addFeatures([f])
        self.assertTrue(layer.startEditing())

        recs, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertAlmostEqual(recs[1].radius, 10.0, places=5)

        # Flip arc across chord y = 6: (0, 10) -> (0, 2)
        ok_flip, _ = flip_curve_arcs(layer, recs, [1])
        self.assertTrue(ok_flip)
        recs_flip, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertAlmostEqual(recs_flip[1].x, 0.0, places=5)
        self.assertAlmostEqual(recs_flip[1].y, 2.0, places=5)
        self.assertAlmostEqual(recs_flip[1].z, 5.0, places=5)
        self.assertAlmostEqual(recs_flip[1].radius, 10.0, places=5)

        # Undo restores (0, 10)
        layer.undoStack().undo()
        recs_undo, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertAlmostEqual(recs_undo[1].y, 10.0, places=5)

        # Toggle major/minor keeps the SAME bulge side (y > 6) and switches sagitta R-d (4) <-> R+d (16):
        # chord y=6 has midpoint (0, 6), R=10, half_c=8 -> d=6 -> minor (0, 10) <-> major (0, 22)
        ok_mm, _ = toggle_curve_major_minor(layer, recs_undo, [1])
        self.assertTrue(ok_mm)
        recs_mm, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertAlmostEqual(recs_mm[1].x, 0.0, places=5)
        self.assertAlmostEqual(recs_mm[1].y, 22.0, places=5)
        self.assertAlmostEqual(recs_mm[1].radius, 10.0, places=5)

        # Toggling again restores minor arc (0, 10) on the same side
        ok_mm2, _ = toggle_curve_major_minor(layer, recs_mm, [1])
        self.assertTrue(ok_mm2)
        recs_mm2, _ = extract_vertices_from_features(layer.getFeatures())
        self.assertAlmostEqual(recs_mm2[1].y, 10.0, places=5)
        layer.rollBack()

    def test_insert_vertex_at_distance_straight_and_curved(self):
        # 1. LineString Z (0 0 100, 10 0 110, 40 0 140): insert at distance 25.0 -> (25, 0, 125)
        line_layer = _make_line_z_layer()
        self.assertTrue(line_layer.startEditing())
        lrecs, _ = extract_vertices_from_features(line_layer.getFeatures())

        ok_bad, _ = insert_vertex_at_distance(line_layer, lrecs, [0], distance=10.0)
        self.assertFalse(ok_bad)  # duplicate existing vertex at distance 10.0
        ok_oob, _ = insert_vertex_at_distance(line_layer, lrecs, [0], distance=50.0)
        self.assertFalse(ok_oob)  # beyond total length 40.0

        ok_line, _ = insert_vertex_at_distance(line_layer, lrecs, [1], distance=15.0, from_selected=True)
        self.assertTrue(ok_line)  # 10.0 + 15.0 = 25.0
        lrecs2, _ = extract_vertices_from_features(line_layer.getFeatures())
        self.assertEqual(len(lrecs2), 4)
        self.assertAlmostEqual(lrecs2[2].x, 25.0, places=5)
        self.assertAlmostEqual(lrecs2[2].z, 125.0, places=5)
        self.assertAlmostEqual(lrecs2[2].distance_from_start, 25.0, places=5)
        line_layer.rollBack()

        # 2. CompoundCurve Z: straight 10m + semicircle R=10 (total = 10 + 10*pi)
        cc_layer = QgsVectorLayer("CompoundCurveZ?crs=EPSG:3857", "cc_dist", "memory")
        f = QgsFeature(cc_layer.fields())
        f.setGeometry(
            QgsGeometry.fromWkt("CompoundCurve Z ((-20 0 0, -10 0 0), CircularString Z (-10 0 0, 0 10 5, 10 0 10))")
        )
        cc_layer.dataProvider().addFeatures([f])
        self.assertTrue(cc_layer.startEditing())
        crecs, _ = extract_vertices_from_features(cc_layer.getFeatures())

        # Split inside the circular arc at 10 + 2.5*pi (quarter circle from (-10,0))
        target_d = 10.0 + 2.5 * math.pi
        ok_cc, _ = insert_vertex_at_distance(cc_layer, crecs, [0], distance=target_d, from_selected=False)
        self.assertTrue(ok_cc)
        crecs2, _ = extract_vertices_from_features(cc_layer.getFeatures())
        # Two halves each keep radius 10.0 and total length remains 10 + 10*pi
        self.assertAlmostEqual(crecs2[-1].distance_from_start, 10.0 + 10.0 * math.pi, places=4)
        curve_radii = [r.radius for r in crecs2 if r.is_curve_vertex]
        self.assertEqual(len(curve_radii), 2)
        for rad in curve_radii:
            self.assertAlmostEqual(rad, 10.0, places=4)
        cc_layer.rollBack()

        # 3. CurvePolygon Z: split straight edge at d = 5.0
        cp_layer = QgsVectorLayer("CurvePolygonZ?crs=EPSG:3857", "cp_dist", "memory")
        f_cp = QgsFeature(cp_layer.fields())
        f_cp.setGeometry(
            QgsGeometry.fromWkt(
                "CurvePolygon Z (CompoundCurve Z ((-10 0 0, 10 0 20), CircularString Z (10 0 20, 0 10 5, -10 0 0)))"
            )
        )
        cp_layer.dataProvider().addFeatures([f_cp])
        self.assertTrue(cp_layer.startEditing())
        precs, _ = extract_vertices_from_features(cp_layer.getFeatures())
        ok_cp, _ = insert_vertex_at_distance(cp_layer, precs, [0], distance=5.0, from_selected=False)
        self.assertTrue(ok_cp)
        precs2, _ = extract_vertices_from_features(cp_layer.getFeatures())
        self.assertEqual(len(precs2), 4)
        self.assertAlmostEqual(precs2[1].x, -5.0, places=5)
        self.assertAlmostEqual(precs2[1].z, 5.0, places=5)
        cp_layer.rollBack()

    def test_curve_delete_min_and_polygon_slope_anchor_preserved(self):
        # 3-point CircularString cannot be deleted down to 2 vertices
        cs_layer = QgsVectorLayer("CircularStringZ?crs=EPSG:3857", "cs_min", "memory")
        f_cs = QgsFeature(cs_layer.fields())
        f_cs.setGeometry(QgsGeometry.fromWkt("CircularString Z (-10 0 0, 0 10 5, 10 0 10)"))
        cs_layer.dataProvider().addFeatures([f_cs])
        cs_layer.startEditing()
        crecs, _ = extract_vertices_from_features(cs_layer.getFeatures())
        ok_del, _ = delete_selected_vertices(cs_layer, crecs, [1])
        self.assertFalse(ok_del)
        cs_layer.rollBack()

        # Closed polygon ring chained Slope Ahead across all vertices does not overwrite vertex 0
        poly_layer = _make_polygon_z_layer()
        precs, _ = extract_vertices_from_features(poly_layer.getFeatures())
        chained = compute_chained_slope_updates(
            precs,
            {i: ("SLOPE_AHEAD", 10.0, None) for i in range(4)},
            direction="ahead",
        )
        self.assertNotIn(0, chained)
        self.assertAlmostEqual(chained[1][1], 11.0)
        self.assertAlmostEqual(chained[2][1], 12.0)
        self.assertAlmostEqual(chained[3][1], 13.0)


if __name__ == "__main__":
    unittest.main()
