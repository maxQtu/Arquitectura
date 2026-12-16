# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional DXF wall masses, derived from authoritative wall geometry.

No external geometry libraries. Settings are drawing-local, separate from
wall snapshots, so ordinary wall undo/redo regenerates with the active style.
"""
from __future__ import annotations

from collections import defaultdict
import json
import math

from .axis_walls import AxisWall, _corner_miter_polygons

LAYER = 'ARQ-MUROS-RELLENO'
APPID = 'INGECAD_ARCH_WALL_FILL'
RECORD = 'INGECAD_ARCH_WALL_FILL_V1'
DEFAULT = {'enabled': False, 'color': 9, 'types': {}}


def settings(doc):
    record = doc.rootdict.get(RECORD)
    if record is None:
        return dict(DEFAULT, types={})
    if record.dxftype() != 'XRECORD':
        raise ValueError('Registro de rellenos de muros no valido')
    return validate(json.loads(''.join(str(t.value) for t in record.tags if t.code == 1)))


def validate(value):
    color = int(value['color'])
    if not 1 <= color <= 255:
        raise ValueError('Color de relleno fuera del intervalo ACI 1-255')
    types = {}
    for cm, aci in value.get('types', {}).items():
        cm, aci = float(cm), int(aci)
        if not math.isfinite(cm) or cm <= 0 or not 0 <= aci <= 255:
            raise ValueError('Configuracion de relleno por espesor no valida')
        types[f'{cm:.6f}'] = aci  # 0 = no fill for this thickness
    return dict(enabled=bool(value['enabled']), color=color, types=types)


def store(doc, value):
    value = validate(value)
    record = doc.rootdict.get(RECORD)
    if record is None:
        record = doc.rootdict.add_xrecord(RECORD)
    payload = json.dumps(value, sort_keys=True)
    record.reset([(1, payload[i:i+250]) for i in range(0, len(payload), 250)])


def is_fill(entity):
    return entity.dxftype() == 'HATCH' and entity.has_xdata(APPID)


def _clip(poly, origin, axis, bound, sign):
    """Clip against one axial half plane; exact interpolation at jambs."""
    if not poly:
        return []
    def distance(p):
        return sign*((p[0]-origin[0])*axis[0]+(p[1]-origin[1])*axis[1]-bound)
    out = []
    a = poly[-1]; da = distance(a)
    for b in poly:
        db = distance(b)
        if (da >= 0) != (db >= 0):
            t = da/(da-db)
            out.append((a[0]+t*(b[0]-a[0]), a[1]+t*(b[1]-a[1])))
        if db >= 0:
            out.append(b)
        a, da = b, db
    return out


def _clean(poly, tol):
    out = []
    for p in poly:
        p = tuple(p)
        if not out or math.dist(out[-1], p) > tol:
            out.append(p)
    if len(out) > 1 and math.dist(out[0], out[-1]) <= tol:
        out.pop()
    if len(out) < 3:
        return ()
    x,y = out[0]
    area = sum((a[0]-x)*(b[1]-y)-(b[0]-x)*(a[1]-y)
               for a,b in zip(out, out[1:]+out[:1]))
    return tuple(out) if abs(area) > tol*tol*2 else ()


def geometry(scene, style):
    """One solid polygon per uninterrupted wall piece, including mitres.

    Overlapping opaque masses intentionally have no separate outline. A
    legacy corner opening trims the entire corresponding end of each arm.
    """
    if not style['enabled']:
        return []
    walls = scene.walls
    openings = defaultdict(list)
    for opening in scene.openings.values():
        openings[opening.wall_id].append(opening)
    corner_limits = defaultdict(list)
    for corner in scene.corner_openings.values():
        corner_limits[corner.wall_a].append((corner.a_start, corner.width_a))
        corner_limits[corner.wall_b].append((corner.b_start, corner.width_b))
    result = []
    for wall, polygon in zip(walls, _corner_miter_polygons(walls, scene.tolerance)):
        cm = wall.thickness * scene.metres_per_unit * 100
        color = style['types'].get(f'{cm:.6f}', style['color'])
        if not color:
            continue
        pieces = [polygon]
        if isinstance(wall, AxisWall):
            length = math.dist(wall.start, wall.end)
            axis = ((wall.end[0]-wall.start[0])/length, (wall.end[1]-wall.start[1])/length)
            for at_start, width in corner_limits[wall.wall_id]:
                pieces = [_clip(p, wall.start, axis, width if at_start else length-width,
                                1 if at_start else -1) for p in pieces]
            for opening in sorted(openings[wall.wall_id], key=lambda o:o.station):
                lo = opening.station*length-opening.width/2
                hi = opening.station*length+opening.width/2
                pieces = [part for p in pieces for part in
                          (_clip(p, wall.start, axis, lo, -1), _clip(p, wall.start, axis, hi, 1)) if part]
        for piece in pieces:
            points = _clean(piece, scene.tolerance)
            if points:
                result.append((wall.wall_id, color, points))
    return result


class FillPlan:
    """Differential reconciliation; creation precedes deletion of old fills."""
    def __init__(self, doc, scene, style=None):
        self.doc = doc
        self.space = doc.modelspace()
        self.style = settings(doc) if style is None else validate(style)
        self.old = defaultdict(list)
        self.obsolete = []
        self.pending = []
        self.created = []
        self.old_order = None
        self.created_layer = False
        self.created_appid = False
        self.deleted_snapshots = []
        self.layer_was_locked = None
        if not self.style['enabled'] and APPID not in doc.appids:
            return
        desired = geometry(scene, self.style)
        for e in self.space:
            if not is_fill(e):
                if self.style['enabled'] and e.dxf.get('layer','0').upper() == LAYER:
                    raise ValueError('La capa reservada de relleno contiene entidades ajenas')
                continue
            try:
                tags = e.get_xdata(APPID)
                paths = e.paths.paths
                if (len(paths) != 1 or not paths[0].is_closed or not e.dxf.solid_fill
                        or e.dxf.get('layer') != LAYER or e.dxf.hasattr('true_color')
                        or any(v[2] for v in paths[0].vertices)):
                    raise ValueError('Invalid generated fill')
                key = (tags[1].value, e.dxf.color, tuple((v[0],v[1]) for v in paths[0].vertices))
                self.old[key].append(e)
            except (AttributeError, IndexError, TypeError, ValueError):
                self.obsolete.append(e)
        self.retained = []
        for key in desired:
            if self.old.get(key):
                self.retained.append(self.old[key].pop())
            else:
                self.pending.append(key)
        self.obsolete.extend(e for group in self.old.values() for e in group)

    def create(self):
        if not self.pending and not self.obsolete:
            return
        if self.pending:
            if LAYER not in self.doc.layers:
                self.doc.layers.new(LAYER, dxfattribs={'color':self.style['color']})
                self.created_layer = True
            if APPID not in self.doc.appids:
                self.doc.appids.new(APPID)
                self.created_appid = True
            for owner, color, points in self.pending:
                e = self.space.add_hatch(color=color, dxfattribs={'layer':LAYER})
                self.created.append(e)
                e.set_solid_fill(color=color)
                e.paths.add_polyline_path(points, is_closed=True, flags=1)
                e.set_xdata(APPID, [(1000,'wall-fill-v1'),(1000,owner)])
        self.old_order = dict(self.space.get_redraw_order())
        mapping = dict(self.old_order)
        for e in self.obsolete:
            mapping.pop(e.dxf.handle, None)
        # IngeCAD honours sort handles below natural range as send-to-back.
        # '0' is special in DXF and means LAST, not first.
        for e in self.retained + self.created:
            mapping[e.dxf.handle] = '1'
        self.space.set_redraw_order(mapping)
        if self.style['enabled'] and LAYER in self.doc.layers:
            layer = self.doc.layers.get(LAYER)
            self.layer_was_locked = layer.is_locked
            layer.lock()

    def rollback(self):
        # Restore fills already deleted by a partial finish(), then undo
        # creation in reverse order. Best effort: never mask the cause.
        for snapshot in self.deleted_snapshots:
            try:
                self.space.add_entity(snapshot)
            except Exception:
                pass
        self.deleted_snapshots = []
        if self.old_order is not None:
            try:
                self.space.set_redraw_order(self.old_order)
            except Exception:
                pass
        for e in self.created:
            try:
                if e.is_alive:
                    self.space.delete_entity(e)
            except Exception:
                pass
        if self.layer_was_locked is False and LAYER in self.doc.layers:
            try:
                self.doc.layers.get(LAYER).unlock()
            except Exception:
                pass
        if self.created_layer:
            try:
                self.doc.layers.remove(LAYER)
            except Exception:
                pass
        if self.created_appid:
            try:
                self.doc.appids.remove(APPID)
            except Exception:
                pass

    def finish(self):
        for e in self.obsolete:
            self.deleted_snapshots.append(e.copy())
            self.space.delete_entity(e)
