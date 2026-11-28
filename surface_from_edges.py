#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
Surface from Edges — IngeTrazo plugin.

Generates a surface from selected edges (partial loops). Closed loops are filled
with a triangulated surface; open chains are turned into a strip. Long segments
can be subdivided so the result does not depend only on the endpoints, and the
curve can be smoothed with a Catmull-Rom / Bezier approximation (average) so
that faces meet through smooth curves instead of sharp edges.

Install (per user):
    %APPDATA%\\ingetrazo\\plugins\\surface_from_edges.py
Then restart IngeTrazo and choose
    Extensions > Surface from Edges…
"""

from __future__ import annotations

import math
import traceback
from collections import defaultdict
from typing import List, Tuple, Optional, Dict

try:
    import numpy as np
    from shapely.geometry import Polygon
    from shapely.ops import triangulate as shapely_triangulate
    GEOM_OK = True
    GEOM_ERR = None
except ImportError as exc:
    GEOM_OK = False
    GEOM_ERR = exc

CORE_OK = False
CORE_ERR = None
try:
    from core.group import Group, iter_placements
    from core.history import SnapshotImport
    from core.mesh import Mesh
    CORE_OK = True
except ImportError as exc:
    CORE_OK = False
    CORE_ERR = exc

from PySide6.QtCore import Qt
from PySide6.QtGui import QVector3D
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

PLUGIN_NAME = "Surface from Edges"
EPS = 1e-9


def dlog(message: str) -> None:
    try:
        print(f"[SurfaceFromEdges] {message}")
        import sys

        sys.stdout.flush()
    except Exception:
        pass


def ulog(viewport, title: str, message: str,
         icon=QMessageBox.Icon.Information) -> None:
    dlog(f"UI [{title}]: {message}")
    try:
        parent = viewport.window() if viewport is not None else None
        if icon == QMessageBox.Icon.Warning:
            QMessageBox.warning(parent, title, message)
        elif icon == QMessageBox.Icon.Critical:
            QMessageBox.critical(parent, title, message)
        else:
            QMessageBox.information(parent, title, message)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------
def _vkey(p: QVector3D) -> Tuple[float, float, float]:
    return (round(float(p.x()), 6), round(float(p.y()), 6),
            round(float(p.z()), 6))


def _map_point(point: QVector3D, matrix) -> Optional[QVector3D]:
    try:
        if matrix is not None:
            point = matrix.map(point)
        return QVector3D(float(point.x()), float(point.y()), float(point.z()))
    except Exception:
        return None


def _newell(points: List[QVector3D]) -> QVector3D:
    nx = ny = nz = 0.0
    n = len(points)
    for i in range(n):
        ax, ay, az = points[i].x(), points[i].y(), points[i].z()
        bx, by, bz = points[(i + 1) % n].x(), points[(i + 1) % n].y(), \
            points[(i + 1) % n].z()
        nx += (ay - by) * (az + bz)
        ny += (az - bz) * (ax + bx)
        nz += (ax - bx) * (ay + by)
    return QVector3D(nx, ny, nz)


def _subdivide_tri(p0, p1, p2):
    m01 = QVector3D((p0.x() + p1.x()) * 0.5, (p0.y() + p1.y()) * 0.5,
                    (p0.z() + p1.z()) * 0.5)
    m12 = QVector3D((p1.x() + p2.x()) * 0.5, (p1.y() + p2.y()) * 0.5,
                    (p1.z() + p2.z()) * 0.5)
    m20 = QVector3D((p2.x() + p0.x()) * 0.5, (p2.y() + p0.y()) * 0.5,
                    (p2.z() + p0.z()) * 0.5)
    return [(p0, m01, m20), (m01, p1, m12), (m20, m12, p2),
            (m01, m12, m20)]


def _triangulate_loop(pts):
    if len(pts) < 3:
        return []
    normal = _newell(pts)
    if normal.length() < EPS:
        return []
    nrm = normal.normalized()
    up = QVector3D(0.0, 0.0, 1.0)
    if abs(QVector3D.dotProduct(nrm, up)) > 0.99:
        up = QVector3D(0.0, 1.0, 0.0)
    u = QVector3D.crossProduct(nrm, up).normalized()
    v = QVector3D.crossProduct(nrm, u).normalized()
    coords = []
    for p in pts:
        coords.append((QVector3D.dotProduct(p, u), QVector3D.dotProduct(p, v)))
    try:
        poly = Polygon(coords)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty or poly.area <= EPS:
            return []
    except Exception:
        return []
    try:
        tris2d = shapely_triangulate(poly)
    except Exception:
        return []
    if hasattr(tris2d, "geoms"):
        tris2d = list(tris2d.geoms)
    kept = []
    for t in tris2d:
        if t.geom_type != "Polygon" or t.area <= EPS:
            continue
        try:
            if not (poly.covers(t) or poly.contains(t.centroid)):
                continue
        except Exception:
            continue
        kept.append(t)
    lookup = {}
    for i, c in enumerate(coords):
        lookup[(round(c[0], 9), round(c[1], 9))] = i
    tris3d = []
    for t in kept:
        tv = list(t.exterior.coords)[:3]
        idxs = []
        for c in tv:
            key = (round(float(c[0]), 9), round(float(c[1]), 9))
            if key in lookup:
                idxs.append(lookup[key])
            else:
                best = min(range(len(coords)),
                           key=lambda i: (coords[i][0] - c[0]) ** 2
                           + (coords[i][1] - c[1]) ** 2)
                idxs.append(best)
        if len(set(idxs)) == 3:
            tris3d.append((pts[idxs[0]], pts[idxs[1]], pts[idxs[2]]))
    return tris3d


def _fan_from_centroid(pts):
    # open chain: fill from the boundary edges to the centroid (central area),
    # without connecting the first and last points (no closing edge).
    if len(pts) < 3:
        return []
    cx = sum(p.x() for p in pts) / len(pts)
    cy = sum(p.y() for p in pts) / len(pts)
    cz = sum(p.z() for p in pts) / len(pts)
    c = QVector3D(cx, cy, cz)
    tris = []
    for i in range(len(pts) - 1):
        tris.append((c, pts[i], pts[i + 1]))
    return tris


# ---------------------------------------------------------------------------
# Scene helpers
# ---------------------------------------------------------------------------
def _collect_selected_edges(scene) -> List[Tuple[QVector3D, QVector3D]]:
    edges = []
    seen = set()

    def add_edge(p0, p1):
        k = (round(p0.x(), 6), round(p0.y(), 6), round(p0.z(), 6),
             round(p1.x(), 6), round(p1.y(), 6), round(p1.z(), 6))
        rk = (round(p1.x(), 6), round(p1.y(), 6), round(p1.z(), 6),
              round(p0.x(), 6), round(p0.y(), 6), round(p0.z(), 6))
        if k in seen or rk in seen:
            return
        seen.add(k)
        edges.append((p0, p1))

    selection = list(getattr(scene, "selection", None) or ())
    for item in selection:
        if hasattr(item, "v0") and hasattr(item, "v1"):
            p0 = getattr(item.v0, "position", None)
            p1 = getattr(item.v1, "position", None)
            if isinstance(p0, QVector3D) and isinstance(p1, QVector3D):
                add_edge(p0, p1)
    try:
        from core.group import iter_placements
    except Exception:
        iter_placements = None
    for item in selection:
        if not (hasattr(item, "mesh") and hasattr(item, "name")):
            continue
        meshes = []
        if callable(iter_placements):
            try:
                for placement, matrix in iter_placements(item):
                    m = getattr(placement, "mesh", None)
                    if m is not None:
                        meshes.append((m, matrix))
            except Exception:
                meshes.append((getattr(item, "mesh", None), None))
        else:
            meshes.append((getattr(item, "mesh", None), None))
        for mesh, matrix in meshes:
            if mesh is None:
                continue
            for e in list(getattr(mesh, "edges", ()) or ()):
                p0 = _map_point(getattr(e.v0, "position", None), matrix)
                p1 = _map_point(getattr(e.v1, "position", None), matrix)
                if p0 is not None and p1 is not None:
                    add_edge(p0, p1)
    return edges


def _build_components(edges):
    vmap = {}
    verts = []

    def vid(p):
        k = _vkey(p)
        if k not in vmap:
            vmap[k] = len(verts)
            verts.append(p)
        return vmap[k]

    indexed = []
    for p0, p1 in edges:
        indexed.append((vid(p0), vid(p1)))

    parent = list(range(len(verts)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for a, b in indexed:
        union(a, b)

    comps = {}
    for a, b in indexed:
        comps.setdefault(find(a), []).append((a, b))

    result = []
    for comp_edges in comps.values():
        pts_edges = []
        for a, b in comp_edges:
            pts_edges.append((verts[a], verts[b]))
        result.append(pts_edges)
    return result


def _order_component(comp_edges):
    adj = {}
    vpos = {}
    for p0, p1 in comp_edges:
        k0 = _vkey(p0)
        k1 = _vkey(p1)
        vpos[k0] = p0
        vpos[k1] = p1
        adj.setdefault(k0, []).append(k1)
        adj.setdefault(k1, []).append(k0)
    if not adj:
        return [], False
    start = None
    for k, nbs in adj.items():
        if len(nbs) == 1:
            start = k
            break
    if start is None:
        start = next(iter(adj))
    ordered_keys = [start]
    prev = None
    cur = start
    guard = 0
    while guard < len(comp_edges) + 2:
        guard += 1
        nxt = None
        for nb in adj[cur]:
            if nb != prev:
                nxt = nb
                break
        if nxt is None:
            break
        if nxt == start:
            return [vpos[k] for k in ordered_keys], True
        ordered_keys.append(nxt)
        prev = cur
        cur = nxt
    return [vpos[k] for k in ordered_keys], False


def _generate_surface(viewport, settings):
    if not GEOM_OK:
        ulog(viewport, "Missing Geometry Libraries",
             f"Could not import Shapely:\n{GEOM_ERR}",
             QMessageBox.Icon.Critical)
        return False
    if not CORE_OK:
        ulog(viewport, "Missing IngeTrazo Core",
             f"Could not import core modules:\n{CORE_ERR}",
             QMessageBox.Icon.Critical)
        return False

    scene = viewport.scene
    edges = _collect_selected_edges(scene)
    if not edges:
        ulog(viewport, "No Edges Selected",
             "Select edges (partial loops) first.",
             QMessageBox.Icon.Warning)
        return False

    # remember original edges for boundary protection during smoothing
    orig_edges = list(edges)

    # Remember original boundary vertices (for smoothing protection).
    orig_boundary_keys = set()
    for p0, p1 in edges:
        orig_boundary_keys.add(_vkey(p0))
        orig_boundary_keys.add(_vkey(p1))

    subdivide = bool(settings.get("subdivide", False))
    seg_subdivide = bool(settings.get("seg_subdivide", False))
    seg_max = float(settings.get("seg_max", 0.0))
    max_area_enabled = bool(settings.get("max_area_enabled", False))
    max_area = float(settings.get("max_area", 1.0))
    smooth_iters = int(settings.get("smooth_iters", 0))
    bulge = float(settings.get("bulge", 0.0))
    show_edges = bool(settings.get("show_edges", False))

    if seg_subdivide and seg_max > EPS:
        new_edges = []
        for p0, p1 in edges:
            d = math.sqrt((p1.x()-p0.x())**2 + (p1.y()-p0.y())**2 +
                          (p1.z()-p0.z())**2)
            n = max(1, int(math.ceil(d / seg_max)))
            prev = p0
            for k in range(1, n + 1):
                t = k / n
                pt = QVector3D(p0.x() + (p1.x()-p0.x())*t,
                               p0.y() + (p1.y()-p0.y())*t,
                               p0.z() + (p1.z()-p0.z())*t)
                new_edges.append((prev, pt))
                prev = pt
        edges = new_edges

    components = _build_components(edges)
    all_tris = []
    comp_count = 0
    for comp in components:
        ordered, closed = _order_component(comp)
        if len(ordered) < 3:
            continue
        if closed:
            tris = _triangulate_loop(ordered)
        else:
            tris = _fan_from_centroid(ordered)
        if not tris:
            continue
        if subdivide:
            new_tris = []
            for t in tris:
                new_tris.extend(_subdivide_tri(*t))
            tris = new_tris
        all_tris.extend(tris)
        comp_count += 1

    if not all_tris:
        ulog(viewport, "No Surface",
             "Could not generate a surface from the selection.",
             QMessageBox.Icon.Warning)
        return False

    if abs(bulge) > EPS:
        vnorm = {}
        for t in all_tris:
            p0, p1, p2 = t
            e1 = QVector3D(p1.x()-p0.x(), p1.y()-p0.y(), p1.z()-p0.z())
            e2 = QVector3D(p2.x()-p0.x(), p2.y()-p0.y(), p2.z()-p0.z())
            fn = QVector3D.crossProduct(e1, e2)
            for p in (p0, p1, p2):
                k = _vkey(p)
                prev = vnorm.get(k)
                if prev is None:
                    vnorm[k] = QVector3D(fn.x(), fn.y(), fn.z())
                else:
                    vnorm[k] = QVector3D(prev.x()+fn.x(), prev.y()+fn.y(),
                                         prev.z()+fn.z())
        for k in list(vnorm.keys()):
            n = vnorm[k]
            L = n.length()
            if L > EPS:
                vnorm[k] = QVector3D(n.x()*(1.0/L), n.y()*(1.0/L),
                                     n.z()*(1.0/L))
            else:
                vnorm[k] = QVector3D(0.0, 0.0, 1.0)
        new_tris = []
        for t in all_tris:
            nt = []
            for p in t:
                k = _vkey(p)
                nrm = vnorm.get(k, QVector3D(0.0, 0.0, 1.0))
                nt.append(QVector3D(p.x() + nrm.x()*bulge,
                                    p.y() + nrm.y()*bulge,
                                    p.z() + nrm.z()*bulge))
            new_tris.append((nt[0], nt[1], nt[2]))
        all_tris = new_tris

    # Optional: limit triangle area by subdividing large triangles.
    if max_area_enabled and max_area > EPS:
        def _tri_area(t):
            p0, p1, p2 = t
            e1 = QVector3D(p1.x()-p0.x(), p1.y()-p0.y(), p1.z()-p0.z())
            e2 = QVector3D(p2.x()-p0.x(), p2.y()-p0.y(), p2.z()-p0.z())
            return QVector3D.crossProduct(e1, e2).length() * 0.5
        changed = True
        guard = 0
        while changed and guard < 10:
            guard += 1
            changed = False
            new_tris = []
            for t in all_tris:
                if _tri_area(t) > max_area:
                    new_tris.extend(_subdivide_tri(*t))
                    changed = True
                else:
                    new_tris.append(t)
            all_tris = new_tris

    # Optional: Laplacian smoothing of interior vertices to give spatial
    # curvature (the boundary vertices stay fixed).
    if smooth_iters and smooth_iters > 0 and all_tris:
        orig_edges_list = orig_edges
        # collect unique vertices
        vmap = {}
        verts = []
        for t in all_tris:
            for p in t:
                k = _vkey(p)
                if k not in vmap:
                    vmap[k] = len(verts)
                    verts.append(p)
        # boundary set: original edge endpoints + vertices lying on original
        # boundary segments (protects subdivision midpoints on edges) + valence
        # heuristic. Smoothing factor kept gentle to avoid collapsing faces.
        nverts = len(verts)
        adj = [set() for _ in range(nverts)]
        for t in all_tris:
            i0 = vmap[_vkey(t[0])]; i1 = vmap[_vkey(t[1])]; i2 = vmap[_vkey(t[2])]
            adj[i0].add(i1); adj[i0].add(i2)
            adj[i1].add(i0); adj[i1].add(i2)
            adj[i2].add(i0); adj[i2].add(i1)
        boundary = set(i for i in range(nverts) if _vkey(verts[i]) in orig_boundary_keys)
        # protect subdivision midpoints that lie on original boundary segments
        for i in range(nverts):
            if i in boundary:
                continue
            p = verts[i]
            on_edge = False
            for (ea, eb) in []:
                pass
            # check distance to every original edge segment
            for p0o, p1o in orig_edges_list:
                # point-to-segment distance in 3D
                d = p1o - p0o
                w = p - p0o
                c1 = QVector3D.dotProduct(w, d)
                if c1 <= 0:
                    dist = (p - p0o).length()
                else:
                    c2 = QVector3D.dotProduct(d, d)
                    if c1 >= c2:
                        dist = (p - p1o).length()
                    else:
                        dist = (w - d * (c1 / c2)).length() if c2 > 0 else (p - p0o).length()
                if dist < 1e-6:
                    on_edge = True
                    break
            if on_edge:
                boundary.add(i)
        # valence heuristic fallback
        for i in range(nverts):
            if len(adj[i]) <= 2:
                boundary.add(i)
        SMOOTH_LAMBDA = 0.35
        for _ in range(smooth_iters):
            new_verts = list(verts)
            for i in range(nverts):
                if i in boundary:
                    continue
                nbrs = adj[i]
                if not nbrs:
                    continue
                sx = sum(verts[j].x() for j in nbrs) / len(nbrs)
                sy = sum(verts[j].y() for j in nbrs) / len(nbrs)
                sz = sum(verts[j].z() for j in nbrs) / len(nbrs)
                new_verts[i] = QVector3D(
                    verts[i].x() + (sx - verts[i].x()) * SMOOTH_LAMBDA,
                    verts[i].y() + (sy - verts[i].y()) * SMOOTH_LAMBDA,
                    verts[i].z() + (sz - verts[i].z()) * SMOOTH_LAMBDA)
            verts = new_verts
        new_tris = []
        for t in all_tris:
            new_tris.append((verts[vmap[_vkey(t[0])]],
                             verts[vmap[_vkey(t[1])]],
                             verts[vmap[_vkey(t[2])]]))
        all_tris = new_tris

    mesh = Mesh()
    for t in all_tris:
        try:
            mesh.add_face([t[0], t[1], t[2]])
        except Exception:
            pass
    try:
        mesh.prune_orphan_vertices()
    except Exception:
        pass

    for e in list(getattr(mesh, "edges", ()) or ()):
        try:
            e.hidden = not bool(settings.get("show_edges", False))
            e.soft = False
        except Exception:
            pass

    for f in mesh.faces:
        try:
            f.attrs["color"] = [0.78, 0.85, 0.95]
        except Exception:
            pass

    result_name = "Surface from Edges"

    def mutate(current_scene):
        group = Group(mesh, name=result_name)
        try:
            group.layer = getattr(current_scene, "active_layer", None)
        except Exception:
            pass
        current_scene.groups.append(group)
        try:
            current_scene.selection.clear()
            current_scene.selection.add(group)
        except Exception:
            pass

    viewport.history.execute(SnapshotImport(mutate))
    if getattr(viewport.history, "last_error", None):
        ulog(viewport, "History Error", str(viewport.history.last_error),
             QMessageBox.Icon.Critical)
        return False

    notify = getattr(viewport, "notify_scene_changed", None)
    if callable(notify):
        notify()
    viewport.update()

    viewport.flash_status(
        f"Surface from Edges: {len(all_tris)} triangles, "
        f"{comp_count} component(s).",
        6000,
    )
    dlog("=== SURFACE FROM EDGES SUCCESS ===")
    return True


# ---------------------------------------------------------------------------
# UI panel
# ---------------------------------------------------------------------------
class SurfaceFromEdgesPanel:
    def __init__(self, app):
        self.widget = QWidget()
        self._app = app
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self.widget)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        group_box = QGroupBox("Surface from Edges")
        form = QFormLayout(group_box)

        hint = QLabel(
            "<b>Select edges</b> (partial loops), then click "
            "<b>Generate surface</b>.<br>"
            "Closed loops are filled; open chains are filled from the edges to "
            "the central area (no closing edge).<br>"
            "Use <b>Subdivide</b> + <b>Smooth</b> to give spatial curvature to "
            "large flat triangles."
        )
        hint.setWordWrap(True)
        hint.setTextFormat(Qt.RichText)
        form.addRow(hint)

        self.subdivide_cb = QCheckBox("Subdivide (smoother)")
        self.subdivide_cb.setChecked(False)
        self.subdivide_cb.setToolTip("Split each triangle into 4 for a smoother mesh.")
        form.addRow(self.subdivide_cb)

        self.seg_sub_cb = QCheckBox("Subdivide segments")
        self.seg_sub_cb.setChecked(False)
        self.seg_sub_cb.setToolTip(
            "Split long input segments into smaller ones before generating the "
            "surface, so it does not depend only on the initial and final vertex.")
        form.addRow(self.seg_sub_cb)
        self.seg_max_spin = QDoubleSpinBox()
        self.seg_max_spin.setRange(0.0, 1000.0)
        self.seg_max_spin.setValue(1.0)
        self.seg_max_spin.setDecimals(3)
        self.seg_max_spin.setSingleStep(0.1)
        self.seg_max_spin.setSuffix(" m")
        self.seg_max_spin.setEnabled(False)
        self.seg_sub_cb.toggled.connect(self.seg_max_spin.setEnabled)
        form.addRow("Max segment length", self.seg_max_spin)

        self.max_area_cb = QCheckBox("Limit triangle area")
        self.max_area_cb.setChecked(False)
        self.max_area_cb.setToolTip(
            "Subdivide triangles whose area exceeds the threshold, so the mesh "
            "stays uniform and does not depend on very large faces.")
        form.addRow(self.max_area_cb)
        self.max_area_spin = QDoubleSpinBox()
        self.max_area_spin.setRange(0.0, 1e6)
        self.max_area_spin.setValue(1.0)
        self.max_area_spin.setDecimals(3)
        self.max_area_spin.setSingleStep(0.1)
        self.max_area_spin.setSuffix(" m²")
        self.max_area_spin.setEnabled(False)
        self.max_area_cb.toggled.connect(self.max_area_spin.setEnabled)
        form.addRow("Max triangle area", self.max_area_spin)

        self.smooth_spin = QSpinBox()
        self.smooth_spin.setRange(0, 20)
        self.smooth_spin.setValue(3)
        self.smooth_spin.setToolTip(
            "Laplacian smoothing iterations on interior vertices, to give the "
            "surface spatial curvature (0 = off). Use with Subdivide for effect.")
        form.addRow("Smooth (iterations)", self.smooth_spin)

        self.bulge_cb = QCheckBox("Bulge along normals")
        self.bulge_cb.setChecked(False)
        form.addRow(self.bulge_cb)
        self.bulge_spin = QDoubleSpinBox()
        self.bulge_spin.setRange(-10.0, 10.0)
        self.bulge_spin.setValue(0.1)
        self.bulge_spin.setDecimals(3)
        self.bulge_spin.setSingleStep(0.01)
        self.bulge_spin.setSuffix(" m")
        self.bulge_spin.setEnabled(False)
        self.bulge_cb.toggled.connect(self.bulge_spin.setEnabled)
        form.addRow("Bulge amount", self.bulge_spin)

        self.show_edges_cb = QCheckBox("Show triangulation edges")
        self.show_edges_cb.setChecked(False)
        form.addRow(self.show_edges_cb)

        self.button = QPushButton("Generate surface")
        self.button.setStyleSheet(
            "font-weight: bold; padding: 10px; background-color: #2a6; "
            "color: white; font-size: 13px;"
        )
        self.button.setEnabled(False)
        self.button.clicked.connect(self._do)
        form.addRow(self.button)
        root.addWidget(group_box)

        self.status = QLabel("Ready. Select edges (partial loops).")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        root.addStretch(1)

    def refresh(self) -> None:
        try:
            scene = self._app.scene
            edges = _collect_selected_edges(scene)
            self.status.setText(f"{len(edges)} edge(s) selected.")
            self.button.setEnabled(len(edges) >= 3)
        except Exception:
            self.button.setEnabled(False)
            self.status.setText("Ready.")

    def _settings(self) -> dict:
        return {
            "subdivide": self.subdivide_cb.isChecked(),
            "seg_subdivide": self.seg_sub_cb.isChecked(),
            "seg_max": self.seg_max_spin.value(),
            "max_area_enabled": self.max_area_cb.isChecked(),
            "max_area": self.max_area_spin.value(),
            "smooth_iters": self.smooth_spin.value(),
            "bulge": (self.bulge_spin.value()
                      if self.bulge_cb.isChecked() else 0.0),
            "show_edges": self.show_edges_cb.isChecked(),
        }

    def _do(self) -> None:
        settings = self._settings()
        try:
            _generate_surface(self._app.viewport, settings)
        except Exception as exc:
            import traceback as _tb

            dlog("CRASH:\n" + _tb.format_exc())
            ulog(self._app.viewport, PLUGIN_NAME,
                 "Unexpected error:\n" + str(exc) +
                 "\n\nSee the Python console for the full traceback.",
                 QMessageBox.Icon.Critical)
        self.refresh()


def setup(app) -> None:
    dlog(">>> setup: Surface from Edges")
    if not GEOM_OK:
        try:
            QMessageBox.critical(None, PLUGIN_NAME,
                                 f"Shapely/numpy: {GEOM_ERR}")
        except Exception:
            pass
        return
    if not CORE_OK:
        try:
            QMessageBox.critical(None, PLUGIN_NAME, f"Core: {CORE_ERR}")
        except Exception:
            pass
        return
    try:
        panel = SurfaceFromEdgesPanel(app)
        dock = app.add_panel(
            PLUGIN_NAME,
            panel.widget,
            name="surface_from_edges",
        )
        app.add_menu_action(
            "Surface from Edges…",
            lambda: app.show_panel(dock),
            tip="Generate a surface from selected edges (partial loops).",
        )
        app.on_document_changed(panel.refresh)
        panel.refresh()
        dlog(">>> setup SUCCESS")
    except Exception:
        dlog("SETUP CRASH:\n" + traceback.format_exc())
        try:
            QMessageBox.critical(None, PLUGIN_NAME,
                                 "Could not load the plugin. See the Python "
                                 "console for the traceback.")
        except Exception:
            pass