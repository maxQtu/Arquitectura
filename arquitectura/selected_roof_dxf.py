# SPDX-License-Identifier: GPL-3.0-or-later
"""Read and identify one independent roof by its per-edge DXF tags."""
from collections import defaultdict
from dataclasses import replace
import math
from .roof_elevations import APPID, LAYER, RoofSource, _p, _inclined_depth
from .roof_openings import holes_from_tags
from .roof_plan import FRAGMENT, SOURCE, line_role
from .roof_plan_detail import DETAIL, HATCH, TILE_PATTERN
from .roofs import _edges, _dot, _sub
from .selected_roof_geometry import geometry, normalized_outline, offset_outline

LEVEL = "ROOF_LEVEL_V1"
SUPPORT = "SELECTED_SUPPORT_V1"
STRAIGHT_GABLE = "STRAIGHT_GABLE_V1"

def validate_level(mode, offset):
    if mode not in ("floor", "ceiling") or not math.isfinite(offset) or abs(offset)>100.:
        raise ValueError("Cota de cubierta no válida (desfase entre -100 y 100 m).")
    return mode,float(offset)

def read_level(tags):
    hits=[i for i,t in enumerate(tags) if t.code==1000 and t.value==LEVEL]
    if not hits: return "floor",0.
    i=hits[0]
    if len(hits)!=1 or i+2>=len(tags) or tags[i+1].code!=1000 or tags[i+2].code!=1040:
        raise ValueError("Cota de cubierta incompleta.")
    return validate_level(tags[i+1].value,float(tags[i+2].value))


def marker(entity):
    if not entity.has_xdata(APPID): return ()
    tags=entity.get_xdata(APPID)
    if len(tags)<2 or tags[0].code!=1000 or tags[1].code!=1000: return ()
    if tags[0].value not in ('SELECTED_V1','SELECTED_PART_V1'): return ()
    return tags[0].value,tags[1].value


def groups(model):
    grouped=defaultdict(list)
    if APPID not in model.doc.appids: return grouped
    for e in model:
        if e.dxftype() not in ('LINE','MTEXT'): continue
        m=marker(e)
        if m and line_role(e)[:1]!=(FRAGMENT,):
            grouped[m[1]].append(e)
    return grouped


def _same(a,b,eps):
    return min(max(math.dist(a[0],b[0]),math.dist(a[1],b[1])),
               max(math.dist(a[0],b[1]),math.dist(a[1],b[0])))<=eps


class OpenRoofOutline(ValueError):
    """The edge order is intact but one or more endpoints are separated."""


def _repair_outline(outline, factor, eps):
    """Intersect adjacent supporting lines for small endpoint gaps only.

    This is an explicit editing operation, never an implicit change on read.
    Preserve each original edge direction and refuse parallel, distant,
    reversed or very short sides rather than invent a new footprint.
    """
    from .roofs import _sub, _cross, _dot
    lines=tuple((_p(e.dxf.start),_p(e.dxf.end)) for _,e,_ in outline)
    lengths=tuple(math.dist(a,b) for a,b in lines)
    limit=min(.05/factor, min(lengths)*.1)
    if not math.isfinite(limit) or limit<=eps:
        raise ValueError('Contorno abierto: reconstruye la cubierta desde una polilínea cerrada.')
    result=[]
    for i,(b,q) in enumerate(lines):
        p,a=lines[i-1]
        if math.dist(a,b)<=eps:
            result.append(b); continue
        if math.dist(a,b)>2*limit:
            raise ValueError('Contorno abierto: los extremos están demasiado separados para repararlos.')
        u,v=_sub(a,p),_sub(q,b)
        det=_cross(u,v)
        if abs(det)<=1e-3*lengths[i-1]*lengths[i]:
            raise ValueError('Contorno abierto: encuentro de lados paralelos o ambiguo.')
        t=_cross(_sub(b,a),v)/det
        point=tuple(math.fsum((a[k],t*u[k])) for k in (0,1))
        if max(math.dist(point,a),math.dist(point,b))>limit+eps:
            raise ValueError('Contorno abierto: la reparación supera 5 cm o el 10 % del lado menor.')
        result.append(point)
    for (a,b),(p,q) in zip(lines,_edges(tuple(result))):
        if _dot(_sub(b,a),_sub(q,p))<=0 or math.dist(p,q)<=eps:
            raise ValueError('Contorno abierto: la reparación invierte o elimina un lado.')
    return tuple(result)


def _support_point(entity):
    tags=entity.get_xdata(APPID)
    hits=[i for i,t in enumerate(tags) if t.code==1000 and t.value==SUPPORT]
    if not hits: return None
    i=hits[0]
    if len(hits)!=1 or i+1>=len(tags) or tags[i+1].code!=1011:
        raise ValueError('Contorno de apoyo de cubierta incompleto.')
    p=tags[i+1].value
    if not all(math.isfinite(v) for v in p) or abs(p[2])>1e-7:
        raise ValueError('Contorno de apoyo fuera de planta XY.')
    return _p(p)


def _restore_support(g, outline, repaired_edges, ordered, eps):
    """Restore the support/eaves distinction from transformable DXF points.

    Compare the physical outline, not only a saved distance; reflected groups
    reverse the winding and a native similarity changes the actual overhang.
    Old groups have no support tag and retain their original semantics.
    """
    saved=tuple(_support_point(e) for _,e,_ in outline)
    if all(p is None for p in saved): return g
    if any(p is None for p in saved): raise ValueError('Contorno de apoyo de cubierta incompleto.')
    indices={e.dxf.handle:i for i,(_,e,_) in enumerate(outline)}
    support=[]
    for (a,b),(entity,_) in zip(_edges(g.eaves),ordered):
        i=indices[entity.dxf.handle]; original=repaired_edges[i]
        support.append(saved[i] if math.dist(a,original[0])<=eps else saved[(i+1)%len(saved)])
    support=tuple(support)
    canonical=normalized_outline(support)
    if len(canonical)!=len(support) or any(math.dist(a,b)>eps for a,b in zip(support,canonical)):
        raise ValueError('Contorno de apoyo de cubierta no válido.')
    distances=[]
    for (a,b),(p,q) in zip(_edges(support),_edges(g.eaves)):
        dx,dy=_sub(b,a); length=math.hypot(dx,dy); normal=(-dy/length,dx/length)
        distances.extend((_dot(normal,_sub(a,p)),_dot(normal,_sub(b,q))))
    flight=math.fsum(distances)/len(distances)
    if flight<=0 or max(abs(v-flight) for v in distances)>eps*4:
        raise ValueError('El vuelo ya no coincide con el contorno de apoyo.')
    expected=offset_outline(support,flight)
    if any(math.dist(a,b)>eps*4 for a,b in zip(expected,g.eaves)):
        raise ValueError('El vuelo ya no coincide con el contorno de apoyo.')
    from .roof_openings import validate_holes
    validate_holes(support,g.holes)
    return replace(g,points=support,overhang=flight)


def read_group(items, *, identify=False, repair_outline=False):
    from .selected_roof_holes import read as read_openings, checked as checked_openings, cutout_rings, courtyards, slab_rings, support_only
    outline=[]; structure=[]; support_lines=[]; holes=[]; owned=None; depths=set(); factors=set(); levels=set(); gables=set(); hatch=False; annotations=False; tile_pattern=False
    for e in items:
        m=marker(e); tags=e.get_xdata(APPID)
        if m[0]=='SELECTED_V1':
            if e.dxftype()!='LINE' or e.dxf.layer!=LAYER or (e.dxf.invisible and line_role(e)!=(SOURCE,)) or len(tags)<4 or tags[2].code!=1070 or tags[3].code!=1040:
                raise ValueError('Alero de cubierta no válido.')
            if max(abs(e.dxf.start.z),abs(e.dxf.end.z))>1e-7: raise ValueError('La cubierta debe permanecer en planta XY.')
            outline.append((int(tags[2].value),e,float(tags[3].value)))
            gables.add(any(t.code==1000 and t.value==STRAIGHT_GABLE for t in tags[4:]))
            holes.extend(holes_from_tags(tags)); depths.add(_inclined_depth(tags)); levels.add(read_level(tags))
            openings=read_openings(tags)
            if openings is not None:
                if owned is not None: raise ValueError('Huecos de cubierta duplicados.')
                owned=openings
            for i,t in enumerate(tags[:-1]):
                if t.code==1000 and t.value==DETAIL and tags[i+1].code==1040: factors.add(float(tags[i+1].value))
            hatch=hatch or any(t.code==1000 and t.value==HATCH for t in tags)
            tile_pattern=tile_pattern or any(t.code==1000 and t.value==TILE_PATTERN for t in tags)
        else:
            if len(tags)!=3 or tags[2].code!=1000: raise ValueError('Parte de cubierta no válida.')
            role=tags[2].value
            if role in ('structure','opening_support','opening_cross'):
                if e.dxftype()!='LINE' or e.dxf.layer!=LAYER or max(abs(e.dxf.start.z),abs(e.dxf.end.z))>1e-7:
                    raise ValueError('Geometría estructural de cubierta no válida.')
                if e.dxf.invisible and line_role(e)!=(SOURCE,): raise ValueError('Línea estructural oculta fuera de su grupo.')
                if role != "opening_cross":
                    (structure if role=="structure" else support_lines).append((_p(e.dxf.start),_p(e.dxf.end)))
            elif role in ('arrow','label'): annotations=True
            elif role!='detail': raise ValueError('Parte de cubierta desconocida.')
    outline.sort(key=lambda t:t[0]); n=len(outline)
    if not 3<=n<=128 or [i for i,_,_ in outline]!=list(range(n)) or len(depths)!=1 or len(factors)!=1 or len(levels)!=1 or len(gables)!=1:
        raise ValueError('Cubierta incompleta o duplicada; no se puede identificar de forma inequívoca.')
    depth=next(iter(depths)); factor=next(iter(factors))
    if not math.isfinite(depth) or not 0<=depth<=2 or not math.isfinite(factor) or factor<=0: raise ValueError('Datos de cubierta no válidos.')
    raw=tuple(_p(e.dxf.start) for _,e,_ in outline)
    eps=max(1e-8,max(math.dist(a,b) for a,b in _edges(raw))*1e-8,max(math.ulp(v) for p in raw for v in p)*32)
    if any(math.dist(_p(e.dxf.end),raw[(i+1)%n])>eps for i,e,_ in outline):
        if not repair_outline:
            raise OpenRoofOutline('El contorno de la cubierta está abierto. Doble clic para revisar y recalcular.')
        raw=_repair_outline(outline,factor,eps)
    repaired_edges=_edges(raw)
    points=normalized_outline(raw)
    # Reflection reverses the winding; attach pitch to physical edge, not its index.
    if len(points)!=n: raise ValueError('El contorno de la cubierta ha cambiado.')
    ordered=[]
    for ab in _edges(points):
        rows=[(e,s) for (_,e,s),original in zip(outline,repaired_edges) if _same(ab,original,eps)]
        if len(rows)!=1: raise ValueError('Alero ambiguo en cubierta.')
        ordered.append(rows[0])
    if owned is not None:
        if holes: raise ValueError('Formatos de huecos de cubierta mezclados.')
        owned=checked_openings(points,owned,depth)
        holes=cutout_rings(owned)
    from .mixed_roof import from_edges, read_edge as mixed_edge, geometry as mixed_geometry, soffit
    mixed=from_edges(tuple(mixed_edge(e.get_xdata(APPID)) for e,_ in ordered))
    straight_gable=gables.pop()
    if straight_gable and mixed is not None:
        raise ValueError("Datos de cubierta incompatibles con dos faldones rectos.")
    if mixed is None:
        g=geometry(points,tuple(s for _,s in ordered),holes=tuple(holes),courtyards=courtyards(owned),straight_gable=straight_gable)
    else:
        g=mixed_geometry(points,tuple(s for _,s in ordered),mixed,factor,depth,holes=tuple(holes),courtyards=courtyards(owned))
    expected=g.inner_segments+tuple(ab for ring in g.holes for ab in _edges(ring))
    # Compare multiplicities, not uniqueness of each expected edge. A ridge
    # can coincide exactly with the side of a cutout: the authoritative
    # generator then emits both strokes, which older readers rejected.
    # Unexpected extra/missing edges still fail one-to-one validation.
    remaining=list(structure);tol=max(eps,g.epsilon*16)
    if len(expected)!=len(remaining):raise ValueError('La geometría de cubierta no coincide con sus datos; vuelve a crearla.')
    for ab in expected:
        match=next((i for i,line in enumerate(remaining) if _same(ab,line,tol)),None)
        if match is None:raise ValueError('La geometría de cubierta no coincide con sus datos; vuelve a crearla.')
        remaining.pop(match)
    g=_restore_support(g,outline,repaired_edges,ordered,eps)
    if mixed is not None: soffit(g)
    owned=checked_openings(g.points,owned,depth)
    support_expected=tuple(ab for ring in support_only(owned or ()) for ab in _edges(ring))
    if len(support_expected)!=len(support_lines) or any(sum(_same(ab,line,max(eps,g.epsilon*16)) for line in support_lines)!=1 for ab in support_expected):
        raise ValueError('El contorno de hueco del forjado no coincide con sus datos.')
    from .roof_slab_edges import checked as checked_edges, read as read_edge
    profiles=checked_edges(g,tuple(read_edge(e.get_xdata(APPID)) for e,_ in ordered),factor,
                           holes=None if owned is None else slab_rings(owned))
    from .inclined_slab_edges import checked as checked_inclined, read_profile as read_inclined
    inclined_profiles=checked_inclined(g,tuple(read_inclined(e.get_xdata(APPID)) for e,_ in ordered),factor,depth)
    from .roof_hole_edges import checked as checked_hole_edges
    checked_hole_edges(g,owned,factor,depth,inclined_profiles)
    mode,offset=levels.pop()
    source=RoofSource(g,_edges(g.eaves),roof_type=5,support_known=True,inclined_slab_m=depth,
                      outline=tuple(e for e,_ in ordered) if identify else (),
                      level_mode=mode,level_offset_m=offset,tile_hatch=hatch,edge_profiles=profiles,inclined_edge_profiles=inclined_profiles,
                      openings=owned,tile_pattern=tile_pattern)
    return source,annotations,factor,hatch


def recognize_selected(model,*,identify=False):
    for items in groups(model).values():
        try: yield read_group(items,identify=identify)[0]
        except (ValueError,TypeError,ArithmeticError,KeyError,IndexError): continue
