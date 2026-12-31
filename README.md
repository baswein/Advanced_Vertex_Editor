# Advanced Vertex Editor

A QGIS plugin that adds a companion dock panel to inspect vertices, bulk edit coordinates (`X`, `Y`, `Z`, `M`), edit Civil 3D–style segment slopes and arc radii, and run QGIS expressions across multiple vertices at once.

Compatible with **QGIS 3.28+ (Qt5)** and **QGIS 4.x (Qt6)**.

## Features

- **Right-Click & Feature Scope Loading**: Follows QGIS's Vertex Editor right-click workflow—right-click a feature on the map with QGIS's Vertex Tool (or click/box-drag with **Feature Select**) to load its vertices (`FID`, `Part`, `Ring`, `Vertex`, `X`, `Y`, `Z`, `M`, `Slope Behind (%)`, `Slope Ahead (%)`, `Distance`, `Radius`), or switch scope to **Selected Features** / **All Features**.
- **Customizable Columns (`Columns ▾` & Header Context Menu)**: Toggle any column on/off, adjust coordinate display decimal precision (`Decimals`), show all columns, or reset defaults (column visibility persisted via `QSettings`).
- **Curved Geometries & Editable Radius**: Uses true 2D arc lengths on `CircularString`, `CompoundCurve`, and `CurvePolygon` segments for `Distance` and slope calculations, auto-displays an editable `Radius` column on curve midpoints (plus **Target → `Radius`** and `@vertex_radius`), and provides **Flip Arc** and **Major/Minor** tools.
- **Civil 3D–Style Editable Slopes**: View and inline-edit `Slope Behind (%)` (holds previous vertex fixed and updates current vertex `Z`) and `Slope Ahead (%)` (holds current vertex fixed and updates next vertex `Z`), or bulk-chain slopes across multiple selected vertices via **Target** (`Slope Ahead (%)` chains forward; `Slope Behind (%)` chains backward).
- **Quick Bulk Edit**: `Set (=)`, `Add / Offset (+)`, `Multiply (*)`, `Round`, `Clamp (min / max)`, and `Copy from axis` on `X`, `Y`, `Z`, or `M`.
- **Linear Interpolation**: Interpolate `Z`, `M`, `X`, or `Y` by **distance along geometry** or **vertex index**, using explicit Start/End values or the first/last selected vertex values (optionally per feature/part/ring).
- **QGIS Expression Calculator**: Full `QgsExpression` integration (`QgsExpressionLineEdit` + Expression Builder) exposing `@vertex_x`, `@vertex_y`, `@vertex_z`, `@vertex_m`, `@vertex_index`, `@vertex_num`, `@global_vertex_index`, `@selection_index`, `@selection_count`, `@part_index`, `@ring_index`, `@vertex_count`, `@distance_from_start`, `@total_length`, `@segment_length_prev`, `@segment_length_next`, `@slope_behind`, `@slope_ahead`, `@vertex_radius`, and `@progress`, alongside all layer fields.
- **Canvas Sync & Selection Tools**: Highlights loaded vertices on the canvas (red unselected, blue selected, with on-the-fly CRS transformation), syncs selections from QGIS's native Vertex Editor (`Sync`), and includes **Vertex Select** (map click/box), **Expr** (select by expression), **All / Invert / Clear**, and **Zoom**.
- **Geometry Tools & Single-Step Undo**: **Midpoint**, **At Dist...** (add vertex at a 2D distance along straight or curved parts/rings), **Delete**, and **Reverse**, with preview before applying and single-step undo (`beginEditCommand` / `endEditCommand`, auto-promoting 2D geometries when writing `Z`/`M`).

## Installation

- **From ZIP**: In QGIS, open **Plugins → Manage and Install Plugins → Install from ZIP** and select `dist/advanced_vertex_editor-<version>.zip`.
- **From source (macOS)**:
  ```bash
  make deploy4   # QGIS 4.x
  # or
  make deploy    # QGIS 3.x
  ```
  Then enable **Advanced Vertex Editor** in **Plugins → Manage and Install Plugins**.

## Translations (i18n)

All UI labels, tooltips, table headers, and calculator status/error messages are wrapped for Qt translation (`QTranslator`), loading `advanced_vertex_editor/i18n/advanced_vertex_editor_<locale>.qm` (or `<lang>.qm`) automatically based on QGIS's `locale/userLocale` setting.

To add or update a translation:

1. Refresh the `.ts` template (and any existing `advanced_vertex_editor_*.ts` files):
   ```bash
   make i18n-extract
   ```
2. Copy `advanced_vertex_editor/i18n/advanced_vertex_editor.ts` to `advanced_vertex_editor/i18n/advanced_vertex_editor_<lang>.ts` (for example `es`, `fr`, `de`) and fill in the `<translation>` tags (using Qt Linguist or a text editor).
3. Compile `.ts` files into `.qm` binaries (automatically included by `make package`):
   ```bash
   make i18n-compile
   ```

## Development & Testing

```bash
make lint
make test       # QGIS 4
make test-qgis3 # QGIS 3.44
make test-all   # QGIS 4 and QGIS 3.44
make package
```

## License

GNU General Public License v2.0 or later — see [LICENSE](LICENSE).
