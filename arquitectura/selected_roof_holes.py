# SPDX-License-Identifier: GPL-3.0-or-later
"""Roof-owned openings. Coordinates are WCS; no independent slab is edited.

None means the legacy HOLE_V1 behaviour; an explicit empty tuple is a
managed roof whose openings were removed. Both states survive DXF roundtrip.
"""
from dataclasses import dataclass, replace
import math
from .roof_openings import validate_holes

MARK = 'SELECTED_OPENINGS_V1'
PATIO_MARK = 'SELECTED_OPENINGS_V2'
PROFILE_MARK = 'SELECTED_OPENINGS_V3'
SCOPES = ('both', 'roof', 'slab')


@dataclass(frozen=True)
class Opening:
    ring: tuple
    scope: str = 'both'
    crosses: bool = False
    eave_slopes: tuple = ()  # empty = cutout, 0 = stationary side
    edge_profiles: tuple = ()  # per physical side; None = original vertical canto


def align_slopes(original, ring, slopes):
    """Keep the pitch attached to its physical side when winding reverses.

    This is also used after a native DXF reflection. Do not silently drop
    or reassign a drainage edge if cleaning changes the number of sides.
    """
    from .roofs import _edges
    original=tuple(tuple(p) for p in original)
    slopes=tuple(float(s) for s in slopes)
    if len(original)!=len(ring) or len(slopes)!=len(ring) or not any(slopes) or any(
            not math.isfinite(s) or s<0 or s>300 or 0<s<.1 for s in slopes):
        raise ValueError('Patio: marca al menos un alero y pendientes entre 0,1 y 300 %. Si cambian los lados, vuelve a seleccionarlos.')
    eps=max(1e-10,max(math.dist(a,b) for a,b in _edges(ring))*1e-8,
            32*max(math.ulp(v) for p in ring for v in p))
    ordered=[]
    for a,b in _edges(ring):
        hits=[s for (c,d),s in zip(_edges(original),slopes)
              if min(max(math.dist(a,c),math.dist(b,d)),max(math.dist(a,d),math.dist(b,c)))<=eps]
        if len(hits)!=1: raise ValueError('Patio: no se pueden identificar sus aleros.')
        ordered.append(hits[0])
    return tuple(ordered)


def checked(points, openings, depth=0.):
    if openings is None:
        return None
    openings = tuple(openings)
    if any(not isinstance(o, Opening) or o.scope not in SCOPES or type(o.crosses) is not bool for o in openings):
        raise ValueError('Datos de hueco de cubierta no válidos.')
    if depth and any(o.scope != 'both' for o in openings):
        raise ValueError('En forjado inclinado, los huecos deben atravesar todo el paquete. Cambia su alcance en Huecos de cubierta.')
    rings = validate_holes(points, (o.ring for o in openings))
    result=[]
    for r,o in zip(rings,openings):
        if o.eave_slopes and o.scope=='slab':
            raise ValueError('Un patio con aleros debe abrir el tejado, no solo el forjado.')
        slopes=align_slopes(o.ring,r,o.eave_slopes) if o.eave_slopes else ()
        from .inclined_slab_edges import return_profile, RETURN
        from .slabs import _checked_profile, _map_profiles
        profiles=()
        if o.edge_profiles:
            if len(o.ring)!=len(r) or len(o.edge_profiles)!=len(r):
                raise ValueError('El contorno del hueco ha cambiado; revisa sus tipos de borde.')
            profiles=tuple(None if p is None else return_profile(p[1]) if p[0]==RETURN else _checked_profile(*p) for p in o.edge_profiles)
            profiles=tuple(p if p and p[0]!=1 else None for p in profiles)
            profiles=_map_profiles(o.ring,r,profiles) if any(profiles) else ()
            if profiles and depth is not None and (o.scope!='both' or not depth):
                raise ValueError('Los remates de huecos requieren un forjado inclinado o mixto y un hueco pasante.')
        result.append(replace(o,ring=r,eave_slopes=slopes,edge_profiles=profiles))
    return tuple(result)


def roof_rings(openings):
    return tuple(o.ring for o in openings if o.scope != 'slab')


def cutout_rings(openings):
    return tuple(o.ring for o in openings if o.scope!='slab' and not o.eave_slopes)


def courtyards(openings):
    return tuple((o.ring,o.eave_slopes) for o in (openings or ()) if o.eave_slopes)


def slab_rings(openings):
    return tuple(o.ring for o in openings if o.scope != 'roof')


def support_only(openings):
    return tuple(o.ring for o in openings if o.scope == 'slab')


def records(openings, legacy_holes):
    return tuple(Opening(h) for h in legacy_holes) if openings is None else openings


def roof_holes(roof, extras=()):
    if roof.openings is not None:
        return roof.geometry.holes
    return tuple(dict.fromkeys((*roof.geometry.holes, *extras)))


def support_holes(roof, extras=()):
    if roof.openings is not None:
        return slab_rings(roof.openings)
    return tuple(dict.fromkeys((*roof.geometry.holes, *extras)))


def vertical_holes(roof):
    # New openings are vertical plan cutouts. Legacy perpendicular rims
    # retain their previous geometry, including when reading older files.
    return roof.geometry.holes if roof.openings is not None else ()


def tags(openings):
    profiled=any(o.edge_profiles for o in openings)
    patios=profiled or any(o.eave_slopes for o in openings)
    result = [(1000, PROFILE_MARK if profiled else PATIO_MARK if patios else MARK), (1070, len(openings))]
    for o in openings:
        result.extend(((1000, o.scope), (1070, int(o.crosses)), (1070, len(o.ring))))
        if patios: result.append((1070,int(bool(o.eave_slopes))))
        if profiled: result.append((1070,int(bool(o.edge_profiles))))
        for i,p in enumerate(o.ring):
            result.append((1011,(*p,0.)))
            if o.eave_slopes: result.append((1040,o.eave_slopes[i]))
            if o.edge_profiles:
                n,value=o.edge_profiles[i] or (1,0.)
                result.extend(((1070,n),(1040,value)))
    return result


def read(tags):
    hits = [i for i,t in enumerate(tags) if t.code == 1000 and t.value in (MARK,PATIO_MARK,PROFILE_MARK)]
    if not hits:
        return None
    error = 'Datos de huecos de cubierta incompletos o duplicados.'
    if len(hits) != 1 or any(t.code == 1000 and t.value == 'HOLE_V1' for t in tags):
        raise ValueError(error)
    profiled=tags[hits[0]].value==PROFILE_MARK
    patios=profiled or tags[hits[0]].value==PATIO_MARK
    i = hits[0] + 1
    def take(code):
        nonlocal i
        if i >= len(tags) or tags[i].code != code:
            raise ValueError(error)
        value = tags[i].value
        i += 1
        return value
    count = int(take(1070))
    if not 0 <= count <= 41:
        raise ValueError(error)
    out = []; total = 0
    for _ in range(count):
        scope = take(1000); cross = take(1070); n = int(take(1070))
        total += n
        if scope not in SCOPES or cross not in (0,1) or n < 3 or total > 124:
            raise ValueError(error)
        flag=take(1070) if patios else 0
        if flag not in (0,1): raise ValueError(error)
        pf=take(1070) if profiled else 0
        if pf not in (0,1):raise ValueError(error)
        ring = []; slopes=[]; profiles=[]
        for _ in range(n):
            p = take(1011)
            if not all(math.isfinite(v) for v in p) or abs(p[2]) > 1e-7:
                raise ValueError(error)
            ring.append(tuple(p)[:2])
            if flag: slopes.append(float(take(1040)))
            if pf:
                from .inclined_slab_edges import return_profile, RETURN
                from .slabs import _checked_profile
                kind,value=take(1070),take(1040)
                if kind==1 and value!=0.:raise ValueError(error)
                profiles.append(return_profile(value) if kind==RETURN else None if kind==1 else _checked_profile(kind,value))
        if flag and (not any(slopes) or any(not math.isfinite(s) or s<0 or s>300 or 0<s<.1 for s in slopes)):
            raise ValueError(error)
        out.append(Opening(tuple(ring), scope, bool(cross),tuple(slopes),tuple(profiles) if any(profiles) else ()))
    if i < len(tags) and tags[i].code == 1011:
        raise ValueError(error)
    return tuple(out)


def polyline_candidates(document, points):
    """Existing visible straight closed polylines, read-only in Model."""
    if document is None:
        return ()
    from .roomdetect import _visible
    from .roofs import roof_polyline_points
    rows = []
    for e in document.doc.modelspace().query('LWPOLYLINE POLYLINE'):
        if not _visible(document.doc,e):
            continue
        try:
            ring, = validate_holes(points, (roof_polyline_points(document,e),))
        except (ValueError,TypeError,ArithmeticError):
            continue
        rows.append((e.dxf.handle,ring))
    return tuple(rows)
