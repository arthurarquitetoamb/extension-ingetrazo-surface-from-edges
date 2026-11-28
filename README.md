# Surface from Edges — IngeTrazo Plugin

**Turn any set of edges — straight, curved, twisted, open or closed — into a
sculptural surface.**

> *From a sketch of lines to a living skin. This plugin is about plasticity:
> the freedom to materialize an idea without fighting the tool.*

---
<img width="640" height="470" alt="surface_from_edge" src="https://github.com/user-attachments/assets/feed9814-eeb0-451c-808e-27ec0db615ea" />


## Why this plugin

IngeTrazo is a solid modeler. But the most interesting shapes — organic roofs,
inflated membranes, wavy terrain, sculptural shells — rarely start as solids.
They start as **lines**: a contour drawn in space, a silhouette, a path.

*Surface from Edges* takes those lines and turns them into a surface. You draw
the edges you want; the plugin does the rest. No manual vertex snapping, no
face bridging, no cleanup. Just **materialize the idea**.

The result is a real mesh: triangulated, smoothable, refinable, and ready to be
pushed, pulled, thickened or exported. Edges stay visible so you can read the
construction. The whole operation is a single undo step.

---

## What you can build

| Idea | How |
|------|-----|
| **Organic surfaces** | Select a closed loop of edges → filled, triangulated skin. |
| **Curved roofs / shells** | Open chains become filled surfaces that follow the 3D curve. |
| **Inflatable structures** | Bulge along normals to blow a flat sketch into a volume. |
| **Wavy terrain** | Subdivide + smooth to turn a contour into an undulating ground. |
| **Sculptural forms** | Mix straight, curved and twisted edges in one selection. |
| **Partial patches** | Select only the edges you need — no need for a full closed loop. |

The plugin does not care whether your edges are planar. A helix, an L-shaped
silhouette, a free-form curve drawn in 3D — all of them become a surface.

---

## Installation

1. Copy `surface_from_edges.py` to:

   ```
   %APPDATA%\ingetrazo\plugins\surface_from_edges.py
   ```

2. Restart IngeTrazo.
3. Open **Extensions → Surface from Edges…**

**Requirements:** IngeTrazo with Python/PySide6 plugin support. `shapely` and
`numpy` are bundled with IngeTrazo.

---

## How to use

1. **Select edges** in the model — loose edges or all edges of a group.
   You can mix straight, curved and twisted edges, open or closed.
2. Open the panel and tune the options (all optional).
3. Click **Generate surface**.
4. The result is created as a group named *Surface from Edges*, on the active
   layer, already selected.

### Options

| Control | What it does |
|---------|--------------|
| **Subdivide (smoother)** | Splits every triangle into four, for a finer mesh. |
| **Subdivide segments** | Splits long input edges into smaller segments, so the surface does not depend only on the first and last vertex. |
| **Max segment length** | Maximum length (m) of a sub-segment. |
| **Limit triangle area** | Recursively subdivides triangles whose area exceeds the threshold, keeping the mesh uniform. |
| **Max triangle area** | Area threshold (m²). |
| **Smooth (iterations)** | Laplacian smoothing of interior vertices — gives spatial curvature to flat, tilted triangles. Boundary vertices stay fixed. |
| **Bulge along normals** | Displaces vertices along their normal — the inflatable / embossing control. |
| **Bulge amount** | Displacement in meters (positive = outward). |
| **Show triangulation edges** | Keep the triangulation visible (off = smooth skin). |

All options are independent and compose freely. A typical organic workflow:

> Subdivide segments (1.0 m) → Subdivide triangles → Smooth (3–5 iterations) →
> Bulge (0.2 m). The result is a curved, slightly inflated skin that follows
> your original sketch.

---

## How it works

1. **Collect** the selected edges (loose edges or a group's edges), in world
   coordinates, including instances.
2. **Weld** their endpoints into a vertex graph and split it into connected
   components.
3. For each component:
   - **Closed loop** → triangulated in its own plane (Newell normal + Shapely
     `triangulate`, filtered to the polygon).
   - **Open chain** → filled from the edges to the centroid, **without** creating
     an artificial edge between the first and last point.
4. **Subdivide segments** (optional) — split long edges so the surface does not
   depend only on the endpoints.
5. **Subdivide triangles** (optional) — 1 → 4, for a finer mesh.
6. **Limit triangle area** (optional) — recursively split oversized triangles.
7. **Smooth** (optional) — Laplacian relaxation of interior vertices, boundary
   protected, so flat tilted triangles gain spatial curvature.
8. **Bulge** (optional) — displace along normals.
9. Insert as a single group, single undo step. Source geometry is untouched.

### Why open chains do not close

A partial loop is *partial* on purpose. The plugin never invents an edge between
the first and last vertex of an open chain: it fans from the centroid, so the
surface fills inward from the edges without pretending the curve is closed. If you
want a closed surface, close the loop yourself — or select a closed set of edges.

### Boundary protection

Smoothing moves interior vertices only. Vertices that belong to the original
selected edges — and any vertex that lands exactly on one of those edges (including
subdivision midpoints) — are frozen, so the silhouette you drew is preserved.

---

## Sculptural character

This plugin is deliberately permissive. It does not enforce planarity, orthogonality
or watertightness. It will happily turn a helix into a ribbon, a twisted chain
into a membrane, or a 2D sketch into a 3D shell. The result is a *skin*, not a
solid: it has a front and a back, it can be thickened, pushed or sculpted further.

That is the point. The plugin gives you **plasticity** — the freedom to explore
form without the software deciding what is allowed. Materialize the idea first;
refine it afterwards.

---

## Notes

- The result is a mesh (skin), not a solid. Thickening, offsetting or converting
  to a solid are separate operations.
- Non-planar boundaries produce non-planar surfaces: each triangle is flat, but
  the set of triangles follows the 3D curve.
- If a large percentage of segments miss (degenerate input), the plugin warns and
  skips the offending component.
- Multiple components are supported in a single operation.

---

## Requirements

- IngeTrazo with Python/PySide6 plugin support.
- `shapely` and `numpy` (bundled with IngeTrazo).
- `core.group`, `core.history`, `core.mesh`.

---

## License

This project is licensed under the **GNU General Public License v3.0 or later
(GPL-3.0-or-later)**.

## Tests

Tested on **IngeTrazo 0.6.3.3**.

*Surface from Edges — IngeTrazo Plugin*  
*Use at your own risk. Always back up your scene before running batch operations.*
