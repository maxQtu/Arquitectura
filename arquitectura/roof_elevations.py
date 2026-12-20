# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only rectangular equal-pitch roof elevations (including legacy roofs)."""
from collections import defaultdict
from dataclasses import dataclass
import math
import re
from .building_defaults import DEFAULT_SLAB_M
from .roofs import roof_geometry

APPID = 'INGECAD_ARCH_ROOF_SLOPE'
LAYER = 'ARQ-CUBIERTAS'


def _p(p):
    return tuple(float(v) for v in p[:2]) if isinstance(p, (tuple,list)) else (float(p.x),float(p.y))


def _key(p):
    return tuple(round(v, 6) for v in p)


def _edge(a,b):
    return tuple(sorted((_key(a),_key(b))))


def _hull(points):
    def cross(a,b,c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    def half(seq):
        out=[]
        for p in seq:
            while len(out)>1 and cross(out[-2],out[-1],p)<=1e-10:
                out.pop()
            out.append(p)
        return out
    pts=sorted(set(points))
    return tuple(half(pts)[:-1]+half(reversed(pts))[:-1])


@dataclass(frozen=True)
class RoofSource:
    geometry: object
    edges: tuple
    scale: float = 1.
    peto: float | None = None
    roof_type: int = 4
    support_known: bool = False
    inclined_slab_m: float = 0.
    outline: tuple = ()
    level_mode: str = "floor"
    level_offset_m: float = 0.
    tile_hatch: bool = False
    edge_profiles: tuple = ()  # per support side; None = straight
    inclined_edge_profiles: tuple = ()  # separate from dormant horizontal profiles
    openings: tuple | None = None  # explicitly owned cutouts; None = legacy
    tile_pattern: bool = False


def _inclined_depth(tags):
    from .roof_openings import INCLINED_SLAB
    for i,tag in enumerate(tags):
        if tag.code==1000 and tag.value==INCLINED_SLAB:
            if i+1<len(tags) and tags[i+1].code==1040:
                return float(tags[i+1].value)
            raise ValueError('Falta el espesor del forjado inclinado.')
    return 0.


def recognize(model,*,respect_layer=True,identify=False):
    """Find connected native roof line sets and validate every structural edge.

    Slope is read from outline XDATA or four matching legacy roof labels.
    Isolated arrow polygons cannot pass the ridge/perimeter validation.
    """
    from .roof_openings import holes_from_tags,support_tags
    from .roof_plan import FRAGMENT, SOURCE, line_role
    from .roof_plan_detail import APPID as DETAIL_APPID, HATCH, TILE_PATTERN
    if respect_layer and LAYER in model.doc.layers:
        layer=model.doc.layers.get(LAYER)
        if layer.is_off() or layer.is_frozen():
            return
    from .selected_roof_dxf import marker, recognize_selected, read_level
    yield from recognize_selected(model,identify=identify)
    adjacency=defaultdict(set)
    lines=defaultdict(list)
    for e in model.query('LINE'):
        if e.dxf.layer != LAYER or e.has_xdata(DETAIL_APPID) or marker(e):
            continue
        role=line_role(e)
        if role[:1]==(FRAGMENT,) or (e.dxf.invisible and role!=(SOURCE,)):
            continue
        if abs(e.dxf.start.z)>1e-7 or abs(e.dxf.end.z)>1e-7:
            continue
        a,b=_edge(_p(e.dxf.start),_p(e.dxf.end))
        if a==b: continue
        adjacency[a].add(b); adjacency[b].add(a); lines[a,b].append(e)
    # Tagged perimeter rings are independent of annotation geometry. Recover ordered
    # rings through directed native lines, rejecting ambiguous or broken contours.
    tagged=defaultdict(list)
    for key,entities in lines.items():
        for e in entities:
            if not e.has_xdata(APPID): continue
            tags=e.get_xdata(APPID)
            marker=next((t.value for t in tags if t.code==1000),None)
            if marker not in ('SLOPED','FLAT'): continue
            tagged[_key(_p(e.dxf.start))].append((e,marker,tags))
    used=set()
    for start,rows in tagged.items():
        if len(rows)!=1: continue
        e,marker,tags=rows[0]
        if e.dxf.handle in used: continue
        ring=[]; cursor=start; seen=set(); items=[]
        while cursor not in seen and len(ring)<128:
            seen.add(cursor)
            opts=tagged.get(cursor,())
            if len(opts)!=1 or opts[0][1]!=marker: break
            ent,_,tt=opts[0]; ring.append(_p(ent.dxf.start)); items.append((ent,tt)); cursor=_key(_p(ent.dxf.end))
        if cursor!=start or len(ring)<3: continue
        try:
            values=[next(float(t.value) for t in tt if t.code==1040) for _,tt in items]
            if not all(math.isfinite(v) and abs(v-values[0])<1e-8 for v in values): continue
            holes=tuple(r for _,tt in items for r in holes_from_tags(tt))
            if marker=='FLAT':
                if values[0]<0: continue
                from .flatroofs import flat_roof_geometry
                from .annotations import unit_factor
                hole_petos=values[0]>0 and any(t.code==1000 and t.value=='HOLE_PETO_V1'
                                              for _,tt in items for t in tt)
                g=flat_roof_geometry(ring,metres_per_unit=unit_factor(model.doc),holes=holes,hole_petos=hole_petos)
                if holes and not all(_edge(a,b) in lines for h in holes for a,b in zip(h,h[1:]+h[:1])): continue
                edges=tuple(zip(g.points,g.points[1:]+g.points[:1]))
                yield RoofSource(g,edges,peto=values[0],roof_type=0,
                                 outline=tuple(ent for ent,_ in items) if identify else ())
            else:
                from .roof_types import geometry
                depths={_inclined_depth(tt) for _,tt in items}
                levels={read_level(tt) for _,tt in items}
                if len(depths)!=1 or len(levels)!=1: continue
                mode,offset=levels.pop()
                depth=depths.pop()
                if not 0.<=depth<=2.: continue
                roles=[tuple(int(t.value) for t in tt if t.code==1070) for _,tt in items]
                if len(roles[0]) not in (2,3) or any(len(r)!=len(roles[0]) or r[0]!=roles[0][0] for r in roles): continue
                active_edge=None
                if len(roles[0])==3:
                    active_edge=roles[0][2]
                    if roles[0][0] not in (1,2,3) or not 0<=active_edge<4 or any(r[2]!=active_edge for r in roles): continue
                if sorted(r[1] for r in roles)!=list(range(len(ring))): continue
                ring=tuple(p for _,p in sorted(zip((r[1] for r in roles),ring)))
                ordered=sorted(zip((r[1] for r in roles),items),key=lambda row:row[0])
                support=[]; overhangs=[]
                for _,(_,tt) in ordered:
                    support_part=tuple(support_tags(tt))
                    nums=[float(t.value) for t in support_part if t.code==1040]
                    coords=[_p(t.value) for t in support_part if t.code==1011]
                    if len(nums)==2 and len(coords)==1:
                        overhangs.append(nums[1]); support.append(coords[0])
                if support:
                    if len(support)!=len(ring) or any(abs(v-overhangs[0])>1e-8 for v in overhangs): continue
                    g=geometry(support,overhang=overhangs[0],slope_percent=values[0],roof_type=roles[0][0],active_edge=active_edge,holes=holes)
                else:
                    g=geometry(ring,slope_percent=values[0],roof_type=roles[0][0],active_edge=active_edge,holes=holes)
                # Require all calculated structural edges to exist in the drawing.
                if not all(any(min(max(math.dist(a,c),math.dist(b,d)),max(math.dist(a,d),math.dist(b,c)))<=3e-6 for c,d in lines) for a,b in g.segments): continue
                yield RoofSource(g,tuple(zip(g.eaves,g.eaves[1:]+g.eaves[:1])),roof_type=roles[0][0],
                                 support_known=bool(support),inclined_slab_m=depth,
                                 outline=tuple(ent for ent,_ in items) if identify else (),
                                 level_mode=mode,level_offset_m=offset,
                                 tile_hatch=any(t.code==1000 and t.value==HATCH for _,tt in items for t in tt),
                                 tile_pattern=any(t.code==1000 and t.value==TILE_PATTERN for _,tt in items for t in tt))
            used.update(ent.dxf.handle for ent,_ in items)
        except (ValueError,StopIteration,TypeError): continue
    remaining=set(adjacency)
    while remaining:
        stack=[remaining.pop()]; nodes=set(stack)
        while stack:
            for q in adjacency[stack.pop()]:
                if q not in nodes:
                    nodes.add(q); remaining.discard(q); stack.append(q)
        if any(e.dxf.handle in used for k,es in lines.items() if k[0] in nodes and k[1] in nodes for e in es): continue
        if len(nodes) not in (5,6): continue
        hull=_hull(nodes)
        if len(hull)!=4: continue
        vec=[(hull[(i+1)%4][0]-a[0],hull[(i+1)%4][1]-a[1]) for i,a in enumerate(hull)]
        if any(abs(sum(x*y for x,y in zip(v,vec[(i+1)%4])))>1e-5*math.hypot(*v)*math.hypot(*vec[(i+1)%4]) for i,v in enumerate(vec)): continue
        actual={k for k in lines if k[0] in nodes and k[1] in nodes}
        slopes=[]
        for k in actual:
            for e in lines[k]:
                if e.has_xdata(APPID):
                    slopes.extend(float(t.value) for t in e.get_xdata(APPID) if t.code==1040)
        if not slopes:
            for e in model.query('MTEXT'):
                if e.dxf.layer!='ARQ-ROTULOS' or marker(e): continue
                p=_p(e.dxf.insert)
                if not all(v[0]*(p[1]-a[1])-v[1]*(p[0]-a[0])>0 for a,v in zip(hull,vec)): continue
                m=re.search(r'PTE\s*:\s*(\d+(?:[.,]\d+)?)\s*%',e.text,re.I)
                if m: slopes.append(float(m.group(1).replace(',','.')))
            if len(slopes)!=4: continue
        if not slopes or not all(math.isfinite(s) and s>0 and abs(s-slopes[0])<1e-8 for s in slopes): continue
        try: g=roof_geometry(hull,slope_percent=slopes[0])
        except ValueError: continue
        expected=list(g.segments)
        # Compare with a tolerance rather than requiring identical rounded ridge points.
        def match(a,b,c,d):
            return min(max(math.dist(a,c),math.dist(b,d)),max(math.dist(a,d),math.dist(b,c)))<=3e-6
        if len(expected)!=len(actual) or not all(any(match(a,b,c,d) for c,d in actual) for a,b in expected): continue
        yield RoofSource(g,tuple(zip(g.eaves,g.eaves[1:]+g.eaves[:1])))


def _models(owner,insert,matrices=(),visited=frozenset(),depth=0):
    from core import xrefs
    from .nested_xrefs import _resolved_key
    from .roomdetect import _visible
    if depth>8 or not xrefs.is_xref_insert(insert) or not _visible(owner.doc,insert): return
    block=insert.doc.blocks.get(insert.dxf.name)
    if block is None or (depth and xrefs.is_overlay(block)): return
    key=_resolved_key(owner,block)
    if key in visited: return
    child=xrefs.referenced_for_insert(owner,insert)
    if child is None: return
    matrices=(insert.matrix44(),)+matrices
    model=child.doc.modelspace()
    yield model,matrices
    for e in model.query('INSERT'):
        yield from _models(child,e,matrices,visited|{key},depth+1)


def pick_roof(document,entity,point,tolerance):
    from core import xrefs
    from .facade_xrefs import _transform,_similarity,_distance
    models=_models(document,entity) if entity is not None and xrefs.is_xref_insert(entity) else [(document.doc.modelspace(),())]
    candidates=[]
    for model,matrices in models:
        for roof in recognize(model):
            edges=tuple((_transform(a,matrices),_transform(b,matrices)) for a,b in roof.edges)
            for i,(a,b) in enumerate(edges):
                d=_distance(point,a,b)
                if d<=tolerance:
                    scale,_=_similarity(matrices)
                    candidates.append((d,RoofSource(roof.geometry,edges,scale,roof.peto,roof.roof_type,
                                                    roof.support_known,roof.inclined_slab_m,
                                                    level_mode=roof.level_mode,level_offset_m=roof.level_offset_m,tile_hatch=roof.tile_hatch,
                                                    edge_profiles=roof.edge_profiles, inclined_edge_profiles=roof.inclined_edge_profiles,
                                                    openings=roof.openings,tile_pattern=roof.tile_pattern),i))
    candidates.sort(key=lambda c:c[0])
    if not candidates: raise ValueError('No se reconoce la cubierta. Selecciona un alero exterior de una cubierta del catalogo; en cubiertas antiguas comprueba los rotulos PTE.')
    if len(candidates)>1 and abs(candidates[1][0]-candidates[0][0])<max(tolerance*.02,1e-8):
        raise ValueError('Alero ambiguo; selecciona cerca del centro del tramo.')
    return candidates[0][1:]


def path(roof,indices):
    n=len(roof.edges)
    if not indices or len(indices)>=n or len(set(indices))!=len(indices) or any(i<0 or i>=n for i in indices): raise ValueError('Selecciona aleros distintos, sin cerrar todo el perimetro.')
    if len(indices)==1: return [(indices[0],False)]
    step=(indices[1]-indices[0])%n
    if step not in (1,n-1) or any((b-a)%n!=step for a,b in zip(indices,indices[1:])):
        raise ValueError('Selecciona aleros consecutivos en orden.')
    return [(i,step==n-1) for i in indices]


def _stepped_band(x0,x1,y,depth,step_left,step_right,*,first=True,last=True):
    """Three courses within the selected slab depth, not an extra floor.

    At developed corners keep the band continuous; only the two free ends
    recede. The full-width first course sits directly against the eave.
    """
    out=[]
    for k in range(3):
        left=x0+k*step_left if first else x0
        right=x1-k*step_right if last else x1
        high=y-k*depth/3
        low=y-(k+1)*depth/3
        if first:
            out.append(((left,high),(left,low)))
        out.append(((left,low),(right,low)))
        # Right edge also provides the joint at a developed corner. The
        # following course panel omits its matching left edge.
        out.append(((right,low),(right,high)))
    return out


def segments(roof,indices,insertion,reverse=False,*,slab_m=0.,document=None,details=None,vertical_faces=(),hide_inner=False):
    """Unfold eave faces, anchored at the underside of the optional slab."""
    order=path(roof,indices)
    if reverse: order=[(i,not flip) for i,flip in reversed(order)]
    ox,oy=_p(insertion); offset=0.; out=[]
    if roof.inclined_slab_m:
        from .annotations import unit_factor
        from .isometric import _Drawing
        from .roof_detail import draw_inclined_roof

        units=unit_factor(document) if document is not None else getattr(roof.geometry,"metres_per_unit",1.)/roof.scale
        for i,flip in order:
            a,b=roof.geometry.eaves[i],roof.geometry.eaves[(i+1)%len(roof.geometry.eaves)]
            length=math.dist(a,b)
            ux,uy=(b[0]-a[0])/length,(b[1]-a[1])/length
            ax,ay=a[0]*roof.scale,a[1]*roof.scale

            def project(p):
                x,y,z=p
                x,y=x-ax,y-ay
                along=x*ux+y*uy
                return ox+offset+(length*roof.scale-along if flip else along),x*uy-y*ux,z

            drawing=_Drawing(project)
            draw_inclined_roof(drawing,roof,roof.scale,oy+roof.inclined_slab_m/units,units)
            out.extend(drawing.visible())
            offset+=length*roof.scale
        return tuple(out)
    depth=0.
    if slab_m:
        from .elevations import _metres
        depth=_metres(document,slab_m)
        if not math.isfinite(depth) or depth < 0:
            raise ValueError('Espesor de forjado no valido.')
        oy+=depth
    for panel,(i,flip) in enumerate(order):
        perimeter=roof.geometry.points if roof.peto is not None else roof.geometry.eaves
        a,b=perimeter[i],perimeter[(i+1)%len(perimeter)]
        length=math.dist(a,b); u=((b[0]-a[0])/length,(b[1]-a[1])/length)
        def project(p,h=None):
            x=(p[0]-a[0])*u[0]+(p[1]-a[1])*u[1]
            if flip: x=length-x
            if h is None: h=roof.geometry.height_at(p)
            return (ox+offset+x*roof.scale,oy+h*roof.scale)
        x0,x1=ox+offset,ox+offset+length*roof.scale
        if roof.peto is not None:
            h=roof.peto*roof.scale
            # The flat slab and parapet are continuous in the legacy band.
            # With no slab here, retain the base for the automatic renderer
            # to compare against the actual independent slab footprint.
            if not depth or h<=1e-9: out.append(((x0,oy),(x1,oy)))
            if h>1e-9:
                out.extend((((x0,oy),(x0,oy+h)),((x0,oy+h),(x1,oy+h)),((x1,oy+h),(x1,oy))))
                from .elevations import _metres
                cap=(_metres(document,.03) if document is not None else
                     .03*roof.scale/roof.geometry.metres_per_unit)
                if h>cap+1e-9: out.append(((x0,oy+h-cap),(x1,oy+h-cap)))
        elif roof.roof_type==5 or details is not None or vertical_faces or getattr(roof.geometry,'holes',()):
            from .annotations import unit_factor
            from .roof_detail import elevation_under_tiles
            def place(p): return (ox+offset+(length-p[0] if flip else p[0])*roof.scale,oy+p[1]*roof.scale)
            factor = unit_factor(document)*roof.scale if document is not None else roof.geometry.metres_per_unit
            out.extend((place(p),place(q)) for p,q in elevation_under_tiles(roof,a,b,factor,vertical_faces,hide_inner=hide_inner))
        else:
            face=next((f for f in roof.geometry.faces if min(math.dist(f.edge[0],a)+math.dist(f.edge[1],b),math.dist(f.edge[0],b)+math.dist(f.edge[1],a))<1e-6),None)
            if roof.roof_type==4 and face is not None:
                pts=tuple(project(p) for p in face.points)
                out.extend((p,q) for p,q in zip(pts,pts[1:]+pts[:1]) if math.dist(p,q)>1e-8)
            else:
                # Orthographic upper envelope of roof face edges; rectangular
                # shed/gable/hip silhouettes have no unsupported overhangs.
                projected=[]
                for f in roof.geometry.faces:
                    pts=tuple(project(p) for p in f.points)
                    projected.extend((p,q) for p,q in zip(pts,pts[1:]+pts[:1]) if abs(p[0]-q[0])>1e-9)
                xs=sorted({round(p[0],9) for pq in projected for p in pq})
                def top(x):
                    return max(p[1]+(q[1]-p[1])*(x-p[0])/(q[0]-p[0]) for p,q in projected if min(p[0],q[0])-1e-8<=x<=max(p[0],q[0])+1e-8)
                pts=[(x,top(x)) for x in xs]
                contour=[(x0,oy)]+pts+[(x1,oy)]
                out.extend((p,q) for p,q in zip(contour,contour[1:]+contour[:1]) if math.dist(p,q)>1e-8)
                if face is not None:
                    pts=tuple(project(p) for p in face.points)
                    for p,q in zip(pts,pts[1:]+pts[:1]):
                        if math.dist(p,q)>1e-8 and not any(min(max(math.dist(p,c),math.dist(q,d)),max(math.dist(p,d),math.dist(q,c)))<1e-8 for c,d in out): out.append((p,q))
        if details is not None and roof.peto is None:
            from .annotations import unit_factor
            from .roof_detail import elevation_detail
            factor = unit_factor(document)*roof.scale if document is not None else roof.geometry.metres_per_unit
            def place(v):
                x,z = v
                return ox+offset+(length-x if flip else x)*roof.scale,oy+z*roof.scale
            for p,q in elevation_detail(roof,a,b,factor,vertical_faces):
                details.append((place(p),place(q)))
        if depth:
            x0,x1=ox+offset,ox+offset+length*roof.scale
            if roof.peto is None:
                # A conventional three-course eave/cornice, all within the
                # chosen slab thickness. Setback is 10 cm per course at most;
                # narrow faces and known support footprints limit the inset.
                step=min(_metres(document,.10),depth/3,(x1-x0)/8)
                left_step=right_step=step
                if roof.support_known or roof.geometry.overhang>0:
                    support=roof.geometry.points
                    a0=project(support[i],0.)[0]
                    a1=project(support[(i+1)%len(support)],0.)[0]
                    s0,s1=sorted((a0,a1))
                    left_step=min(step,max(0.,(s0-x0)/2))
                    right_step=min(step,max(0.,(x1-s1)/2))
                out.extend(_stepped_band(x0,x1,oy,depth,left_step,right_step,
                                         first=panel==0,last=panel==len(order)-1))
            else:
                # Flat roofs keep the plain rectangular slab; no cornice.
                if panel==0: out.append(((x0,oy),(x0,oy-depth)))
                out.extend((((x0,oy-depth),(x1,oy-depth)),((x1,oy-depth),(x1,oy))))
        offset+=length*roof.scale
    return tuple(out)


def command(document,roof,indices,insertion,reverse,*,slab_m=DEFAULT_SLAB_M):
    from .facade_elevations import AddXrefFacadeElevation,_new_line
    from .elevations import ELEVATION_LAYER, ELEVATION_COLOR
    from .actions import _check_modelspace
    from .roof_detail import LAYER as DETAIL_LAYER, RoofDetailLayer
    class AddRoofElevation(RoofDetailLayer, AddXrefFacadeElevation):
        name='Crear alzado desarrollado de cubierta'
        def __init__(self):
            _check_modelspace(document)
            self._drawing=document.doc; self.space(document)
            if ELEVATION_LAYER in document.doc.layers and document.doc.layers.get(ELEVATION_LAYER).is_locked():
                raise ValueError('La capa ARQ-ALZADOS esta bloqueada.')
            details=[]
            self.entities=[_new_line(document,a,b) for a,b in segments(
                roof,indices,insertion,reverse,slab_m=slab_m,document=document,details=details)]
            for a,b in details:
                entity=_new_line(document,a,b)
                entity.dxf.layer=DETAIL_LAYER
                entity.dxf.color=ELEVATION_COLOR
                self.entities.append(entity)
            self._created_layer=False; self._applied=False
    return AddRoofElevation()
