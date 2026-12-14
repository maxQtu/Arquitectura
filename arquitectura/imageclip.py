# SPDX-License-Identifier: GPL-3.0-or-later
"""Non-destructive DXF IMAGE polygon clipping for Arquitectura.

The existing raster IMAGE and IMAGEDEF are kept intact.  Clipping vertices
are stored in the IMAGE's *native* DXF pixel coordinates (top-left origin,
with the half-pixel convention), so ezdxf's painter and IngeCAD's printing
pipeline both apply the polygon without modifying source pixels.
"""
from __future__ import annotations

import math

from core.commands import Command

MAX_VERTICES = 512
MAX_COORD = 1e12
EPS = 1e-10
_ATTRS = ("flags", "clipping", "clipping_boundary_type", "count_boundary_points")


def point2(value):
    try:
        result = (float(value[0]), float(value[1]))
    except (TypeError, IndexError, ValueError, KeyError) as exc:
        raise ValueError("Indica un punto válido para el recorte.") from exc
    if not all(math.isfinite(v) and abs(v) < MAX_COORD for v in result):
        raise ValueError("Las coordenadas del recorte no son válidas.")
    return result


def _orient(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(p, a, b, eps):
    return min(a[0], b[0]) - eps <= p[0] <= max(a[0], b[0]) + eps and \
           min(a[1], b[1]) - eps <= p[1] <= max(a[1], b[1]) + eps


def _crosses(a, b, c, d, eps):
    x, y, z, w = _orient(a, b, c), _orient(a, b, d), _orient(c, d, a), _orient(c, d, b)
    if (x > eps and y < -eps or x < -eps and y > eps) and \
       (z > eps and w < -eps or z < -eps and w > eps):
        return True
    return (abs(x) <= eps and _on_segment(c, a, b, eps) or
            abs(y) <= eps and _on_segment(d, a, b, eps) or
            abs(z) <= eps and _on_segment(a, c, d, eps) or
            abs(w) <= eps and _on_segment(b, c, d, eps))


def valid_polygon(points):
    """Validate a planar, simple closed outline; return open XY vertices.

    A repeated first vertex is tolerated and dropped.  Reject bowties,
    overlaps, tiny shapes and accidental duplicate vertices before touching
    the IMAGE, instead of leaving a broken native DXF clipping boundary.
    """
    vertices = [point2(p) for p in points]
    if len(vertices) > 1 and math.dist(vertices[0], vertices[-1]) < EPS:
        vertices.pop()
    if not 3 <= len(vertices) <= MAX_VERTICES:
        raise ValueError("El recorte requiere entre 3 y 512 vértices.")
    scale = max(max(p[0] for p in vertices) - min(p[0] for p in vertices),
                max(p[1] for p in vertices) - min(p[1] for p in vertices))
    if scale < EPS:
        raise ValueError("El polígono de recorte tiene tamaño insuficiente.")
    # Work in a local normalized coordinate system to prevent false rejects
    # for a drawing far from the origin or in millimetres.
    x0, y0 = vertices[0]
    v = [((p[0] - x0) / scale, (p[1] - y0) / scale) for p in vertices]
    n = len(v)
    if any(math.dist(v[i], v[(i + 1) % n]) <= 1e-12 for i in range(n)):
        raise ValueError("El contorno contiene vértices consecutivos repetidos.")
    area = math.fsum(_orient((0., 0.), v[i], v[(i + 1) % n]) for i in range(n)) / 2.0
    if abs(area) < 1e-12:
        raise ValueError("El polígono de recorte no tiene área suficiente.")
    for i in range(n):
        a, b = v[i], v[(i + 1) % n]
        for j in range(i + 1, n):
            if j == i + 1 or i == 0 and j == n - 1:
                continue
            if _crosses(a, b, v[j], v[(j + 1) % n], 1e-12):
                raise ValueError("El contorno de recorte se cruza consigo mismo.")
    return tuple(vertices)


def polyline_vertices(entity):
    """WCS vertices of an existing straight closed LWPOLYLINE/POLYLINE."""
    if entity is None or not getattr(entity, "is_alive", False):
        raise ValueError("Selecciona una polilínea cerrada existente.")
    kind = entity.dxftype()
    if kind == "LWPOLYLINE":
        if not entity.closed:
            raise ValueError("La polilínea debe estar cerrada.")
        if any(abs(float(p[2])) > 1e-10 for p in entity.get_points("xyb")):
            raise ValueError("La polilínea contiene arcos. Utiliza un contorno de segmentos rectos.")
        points = tuple(entity.vertices_in_wcs())
    elif kind == "POLYLINE":
        if not entity.is_closed or entity.is_polygon_mesh or entity.is_poly_face_mesh:
            raise ValueError("Selecciona una polilínea 2D cerrada.")
        # POLYLINE 2D bulges, like LWPOLYLINE bulges, describe curved edges.
        if any(abs(float(v.dxf.get("bulge", 0))) > 1e-10 for v in entity.vertices):
            raise ValueError("La polilínea contiene arcos. Utiliza un contorno de segmentos rectos.")
        points = tuple(entity.points_in_wcs())
    else:
        raise ValueError("Selecciona una polilínea cerrada (LWPOLYLINE o POLYLINE).")
    result = valid_polygon(points)
    if any(abs(float(p[2])) > 1e-6 for p in points):
        raise ValueError("El contorno debe estar en el plano XY.")
    return result


def image_pixel_boundary(image, vertices):
    """Convert drawing XY to IMAGE's top-left pixel clipping coordinates.

    Unlike using (x-insert)/pixel_size, this works for images rotated by any
    angle and for different u/v pixel dimensions and mirrored images.
    """
    if image is None or image.dxftype() != "IMAGE" or not getattr(image, "is_alive", False):
        raise ValueError("Selecciona una imagen ráster insertada (IMAGE).")
    vertices = valid_polygon(vertices)
    insert = image.dxf.insert
    u, v = image.dxf.u_pixel, image.dxf.v_pixel
    ux, uy, vx, vy = map(float, (u.x, u.y, v.x, v.y))
    det = ux * vy - uy * vx
    if not math.isfinite(det) or abs(det) <= 1e-20:
        raise ValueError("La imagen tiene una transformación geométrica no válida.")
    height = float(image.dxf.image_size.y)
    width = float(image.dxf.image_size.x)
    if not all(math.isfinite(n) and n > 0 for n in (height, width)):
        raise ValueError("La imagen no tiene dimensiones válidas.")
    pixels = []
    for x, y in vertices:
        dx, dy = x - float(insert.x), y - float(insert.y)
        a = (dx * vy - dy * vx) / det
        b = (ux * dy - uy * dx) / det
        px, py = a - 0.5, height - b - 0.5
        if not all(math.isfinite(value) and abs(value) < MAX_COORD for value in (px, py)):
            raise ValueError("La geometría de recorte supera el rango admitido.")
        pixels.append((px, py))
    # An IMAGE clipped completely outside its pixel rectangle would vanish,
    # normally the consequence of picking the wrong image.
    if (max(p[0] for p in pixels) < -0.5 or min(p[0] for p in pixels) > width - 0.5
            or max(p[1] for p in pixels) < -0.5 or min(p[1] for p in pixels) > height - 0.5):
        raise ValueError("El polígono no alcanza la imagen seleccionada.")
    return tuple(pixels)


def _snapshot(image):
    values = {}
    for attr in _ATTRS:
        values[attr] = (image.dxf.hasattr(attr), image.dxf.get(attr))
    return (tuple((float(p.x), float(p.y)) for p in image.boundary_path), values)


def _restore(image, snapshot):
    path, values = snapshot
    image.set_boundary_path(path)
    for name, (present, value) in values.items():
        if present:
            setattr(image.dxf, name, value)
        else:
            image.dxf.discard(name)


class ClipImageCommand(Command):
    """One undoable in-place IMAGE boundary edit, with native DXF storage."""
    name = "Recortar imagen"
    needs_regen = True

    def __init__(self, document, image, vertices):
        if image is None or image.doc is not document.doc or not image.is_alive:
            raise ValueError("La imagen ya no pertenece al dibujo actual.")
        if image.dxf.owner != document.current_space().layout_key:
            raise ValueError("Selecciona una imagen del espacio activo.")
        layer = image.dxf.get("layer", "0")
        if layer not in document.doc.layers or document.doc.layers.get(layer).is_locked():
            raise ValueError("La capa de la imagen está bloqueada.")
        self.space(document)
        self._image = image
        self._drawing = document.doc
        self._pixels = image_pixel_boundary(image, vertices)
        self._before = None

    def do(self, document):
        if document.doc is not self._drawing or not self._image.is_alive:
            raise ValueError("La imagen de recorte no está disponible.")
        if self._before is None:
            self._before = _snapshot(self._image)
        self._image.set_boundary_path(self._pixels)
        document.dirty = True

    def undo(self, document):
        if self._before is not None and self._image.is_alive:
            _restore(self._image, self._before)
            document.dirty = True
