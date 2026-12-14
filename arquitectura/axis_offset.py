# SPDX-License-Identifier: GPL-3.0-or-later
"""Native OFFSET of logical architectural axes (not projected DXF faces)."""
from __future__ import annotations

import math
from core.commands import Command
from .axis_walls import AxisWall, CurvedAxisWall
from .axis_scene import WallScene
from .axis_join import tangent_pair
from .axis_scene_dxf import read_scene, write_scene
from .actions import _check_modelspace


def offset_parameters(wall, point, distance=None):
    """Return the side and centreline offset distance for one wall.

    OFFSET's value is measured axis-to-axis. Through uses the perpendicular
    distance of the picked through-point from the logical axis. Positive
    displacement is left of an oriented straight axis or radially outward.
    """
    x, y = float(point[0]), float(point[1])
    if not all(map(math.isfinite, (x, y))):
        raise ValueError('El punto de desfase no es valido')
    if isinstance(wall, CurvedAxisWall):
        radius = math.hypot(x-wall.center[0], y-wall.center[1])
        signed = radius - wall.radius
    else:
        ax, ay = wall.start
        dx, dy = wall.end[0]-ax, wall.end[1]-ay
        length = math.hypot(dx, dy)
        signed = (dx*(y-ay) - dy*(x-ax))/length
    if abs(signed) <= 1e-9:
        raise ValueError('Indique el lado del eje para el desfase')
    dist = abs(signed) if distance is None else float(distance)
    if not math.isfinite(dist) or dist <= 1e-9:
        raise ValueError('La distancia de desfase debe ser positiva')
    direction = 1 if signed > 0 else -1
    if isinstance(wall, CurvedAxisWall) and wall.radius + direction*dist <= wall.thickness/2 + 1e-9:
        raise ValueError('El radio interior del nuevo muro no puede ser cero')
    return direction, dist


def _offset_duplicate(wall, new_id, signed_distance, layer):
    """Translate a line normally or offset an arc radially, retaining width."""
    if isinstance(wall, CurvedAxisWall):
        radius = wall.radius + signed_distance
        if radius <= wall.thickness / 2 + 1e-9:
            raise ValueError('El radio interior del nuevo muro no puede ser cero')
        return CurvedAxisWall(new_id, wall.center, radius,
                             wall.start_angle, wall.sweep, wall.thickness, layer, height_m=wall.height_m, next_slab=wall.next_slab)
    ax, ay = wall.start
    bx, by = wall.end
    length = math.dist(wall.start, wall.end)
    delta = (- (by-ay)*signed_distance/length,
               (bx-ax)*signed_distance/length)
    return AxisWall(new_id, (ax+delta[0], ay+delta[1]),
                    (bx+delta[0], by+delta[1]), wall.thickness, layer, height_m=wall.height_m, next_slab=wall.next_slab)


def _tangent_offset_signs(line, arc):
    """How a left-of-line displacement maps to an outward-of-arc one."""
    tangent_pair((line, arc))
    line_length = math.dist(line.start, line.end)
    nx = -(line.end[1]-line.start[1])/line_length
    ny = (line.end[0]-line.start[0])/line_length
    for a in (arc.start, arc.end):
        if min(math.dist(a, b) for b in (line.start, line.end)) <= 1e-7:
            rx, ry = (a[0]-arc.center[0])/arc.radius, (a[1]-arc.center[1])/arc.radius
            return 1 if nx*rx + ny*ry > 0 else -1
    raise ValueError('No se encuentra la unión tangencial')


def offset_wall(scene, wall_id, point, distance=None, *, erase_source=False, layer=None):
    """Offset the selected axis or one mixed-tangent component atomically.

    A tangent line and circle require coordinated signed displacement; copying
    them independently with the same numerical side breaks their shared endpoint.
    """
    wall = scene.get(wall_id)
    direction, dist = offset_parameters(wall, point, distance)
    component = scene.connected_component((wall_id,))
    if len(component) > 2:
        raise ValueError('OFFSET compuesto admite por ahora una unión recta-curva de dos tramos')
    if len(component) == 2:
        members = [scene.get(key) for key in component]
        if {type(w) for w in members} != {AxisWall, CurvedAxisWall}:
            raise ValueError('OFFSET compuesto necesita una unión recta-curva')
        line = next(w for w in members if isinstance(w, AxisWall))
        arc = next(w for w in members if isinstance(w, CurvedAxisWall))
        mapping = _tangent_offset_signs(line, arc)
        line_side = direction if isinstance(wall, AxisWall) else direction * mapping
        signed = {line.wall_id: line_side * dist,
                  arc.wall_id: line_side * mapping * dist}
    else:
        signed = {wall_id: direction * dist}
    target_layer = {key: (scene.get(key).layer if layer is None else str(layer))
                    for key in component}
    new_ids = {key: scene._new_id() for key in component}
    copies = {key: _offset_duplicate(scene.get(key), new_ids[key],
                                     signed[key], target_layer[key])
              for key in component}
    if len(component) == 2:
        # Validate exactly the same JOIN invariant used by DXF load/save.
        tangent_pair(tuple(copies.values()), tolerance=scene.tolerance)
    original_links = {pair for pair in scene.connections if all(k in new_ids for k in pair)}

    def change():
        for key, duplicate in copies.items():
            scene._walls[duplicate.wall_id] = duplicate
        for pair in original_links:
            scene.connections.add(tuple(sorted(new_ids[k] for k in pair)))
        if erase_source:
            for key in component:
                del scene._walls[key]
        return tuple(copies.values())
    return scene._edit('offset', change)


class AxisWallOffsetChange(Command):
    """One host undo step for OFFSET and optional Erase Source."""
    name = 'Arquitectura: desfase de muro inteligente'
    needs_regen = True

    def __init__(self, document, wall_id, point, distance=None, *, erase_source=False, layer=None):
        _check_modelspace(document)
        self.space(document)
        self.wall_id = str(wall_id)
        self.point = (float(point[0]), float(point[1]))
        self.distance = None if distance is None else float(distance)
        self.erase_source = bool(erase_source)
        self.layer = layer
        # Early validation: do not begin a host transaction for bad geometry.
        scene = read_scene(document.doc)
        # Full dry-run validates all members, radii and copied JOIN links.
        preview = WallScene.from_json(scene.to_json())
        preview.metres_per_unit = scene.metres_per_unit
        offset_wall(preview, self.wall_id, self.point, self.distance,
                    erase_source=self.erase_source, layer=self.layer)
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('OFFSET already applied')
        current = read_scene(document.doc)
        if self.after is None:
            self.before = current.to_json()
            offset_wall(current, self.wall_id, self.point, self.distance,
                        erase_source=self.erase_source, layer=self.layer)
            self.after = current.to_json()
        elif current.to_json() != self.before:
            raise ValueError('Wall document changed before OFFSET redo')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('Wall document changed before OFFSET undo')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True
