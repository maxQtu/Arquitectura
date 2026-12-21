# SPDX-License-Identifier: GPL-3.0-or-later
"""Schematic roof finish for elevations and section cuts."""
from .textos import _t
import math
from functools import lru_cache

from .roof_openings import clip_segment, cuts
from .roofs import _at, _edges, _sub


LAYER = 'ARQ-CUBIERTAS-DETALLE'
HATCH_LAYER = 'ARQ-CUBIERTAS-RAYADO'
COLOR = 9
LINEWEIGHT = 9
TILE_DEPTH = .10
SECTION_ROOF_DEPTH = TILE_DEPTH
COPING_OVERHANG = .03
COPING_DRIP = .02
COPING_HIGH = .04
COPING_LOW = .03


def draw_inclined_roof(drawing,roof,factor,base,metres_per_unit,holes=(),*,wall_edges=()):
    """Project the slab soffit, slab top and tile layer on the same roof planes."""
    from .roof_rims import InclinedRims
    from .roofs import _contains, _cross, _dot

    g=roof.geometry
    from .selected_roof_holes import roof_holes,vertical_holes
    holes=roof_holes(roof,holes)
    if g.mixed is not None:
        from .mixed_roof import draw
        draw(drawing,roof,factor,base,metres_per_unit,holes,wall_edges)
        return
    from .roof_hole_edges import model as hole_model
    remats=hole_model(g,roof.openings,factor*metres_per_unit,roof.inclined_slab_m)
    bottom_holes=remats.bottom_holes(holes) if remats else holes
    levels=(base-roof.inclined_slab_m/metres_per_unit,base,base+TILE_DEPTH/metres_per_unit)
    eps=g.epsilon*8
    from .inclined_slab_edges import active as stepped, draw as draw_stepped
    local_steps=stepped(roof)
    if local_steps:
        draw_stepped(drawing,roof,factor,base,metres_per_unit,wall_edges,holes)
        return
    rims=InclinedRims(g,holes,roof.inclined_slab_m/(metres_per_unit*factor),wall_edges,vertical_holes=vertical_holes(roof))

    from .roof_aligned_rim import aligned,draw_sides
    alignment=aligned(g,factor*metres_per_unit,roof.inclined_slab_m,tuple(wall_edges)) if roof.openings is not None else None
    def upper_point(p):
        return alignment.upper_point(p,eps) if alignment else rims.upper_point(p)

    def pt(p,level,height):
        return p[0]*factor,p[1]*factor,level+height*factor

    for idx,face in enumerate(g.faces):
        def face_ring(ring,level):
            return tuple(pt(p,level,g.face_height(face,p)) for p in ring)
        for level in levels:
            outer = face.points if level==levels[0] else alignment.rings[idx] if alignment else rims.upper_ring(face.points)
            voids = bottom_holes if level==levels[0] else tuple(rims.upper_ring(h) for h in holes)
            drawing.surface(face_ring(outer,level),tuple(face_ring(h,level) for h in voids),structural=bool(remats and level==levels[0]))

    def raised(point,upper,level,faces):
        # ``faces`` is one face or every face sharing an inner segment.
        # Displacing an endpoint to the rim miter moves it off the crease:
        # with unequal pitches the two skins then sit at different heights
        # there, and taking the first face found can sink the hip/valley
        # line below the other skin, whose mask occludes it in elevation
        # (the tile hatch floated without its hip silhouette). The crease
        # of the raised skins is the higher of the two at the miter, which
        # is also the silhouette corner of the shallower face.
        if faces is None:
            faces = ()
        elif not isinstance(faces,(list,tuple)):
            faces = (faces,)
        rise = max((_dot(_sub(upper,point),face.normal)*g.face_slope(face)/100.
                    for face in faces),default=0.)
        return pt(upper,level,g.height_at(point)+rise)

    for a,b in g.inner_segments:
        for p,q in clip_segment(a,b,bottom_holes,eps):
            drawing.line(pt(p,levels[0],g.height_at(p)),pt(q,levels[0],g.height_at(q)),joint=True)
        for p,q in clip_segment(a,b,holes,eps):
            mid = _at(p,_sub(q,p),.5)
            owners = [f for f in g.faces if _contains(f.points,mid,eps)]
            if len(owners)>2:
                # A face merely touching the midpoint at a node does not
                # share the segment; keep only faces containing its runs.
                runs = [_at(p,_sub(q,p),t) for t in (.25,.75)]
                sharing = [f for f in owners
                           if all(_contains(f.points,run,eps) for run in runs)]
                owners = sharing or owners
            for level in levels[1:]:
                drawing.line(raised(p,upper_point(p),level,owners),raised(q,upper_point(q),level,owners))

    if alignment:
        draw_sides(drawing,alignment,base,metres_per_unit,TILE_DEPTH/metres_per_unit)
    for index,ring in enumerate(rims.rings):
        if alignment and index==0:continue
        special=bool(remats and index and remats.owns(holes[index-1]))
        ends = []
        for edge in ring:
            a,b = edge.a,edge.b
            mid = _at(a,_sub(b,a),.5)
            face = next((f for f in g.faces if _contains(f.points,mid,eps)),None)
            low = (pt(a,levels[0],g.height_at(a)),pt(b,levels[0],g.height_at(b)))
            upper = [(raised(a,edge.upper_a,level,face),raised(b,edge.upper_b,level,face))
                     for level in levels[1:]]
            from .roof_rims import overlap
            on_eave=any(overlap(a,b,*f.edge,eps) is not None for f in g.faces)
            non_eave=ring is rims.rings[0] and not on_eave
            if not special:
                drawing.surface((*low,*reversed(upper[0])),structural=True,flush=non_eave)
                drawing.line(*low,joint=True)
            drawing.surface((*upper[0],*reversed(upper[1])))
            for pair in upper:
                drawing.line(*pair)
            ends.append((tuple(p[0] for p in (low,*upper)),tuple(p[1] for p in (low,*upper))))
        for i,(start,_) in enumerate(ends):
            previous = ends[i-1][1]
            if math.dist(previous[1],start[1])>eps*factor:
                if not special:drawing.surface((start[0],previous[1],start[1]),outline=True,structural=True)
                drawing.surface((previous[1],previous[2],start[2],start[1]),outline=True)
            elif abs(_cross(_sub(ring[i].b,ring[i].a),_sub(ring[i-1].b,ring[i-1].a)))>eps**2:
                if not special:drawing.line(start[0],start[1],joint=True)
                drawing.line(start[1],start[2])
    if remats:remats.draw(drawing,base,metres_per_unit)


def inclined_section_shell(profile,depth,free_edge):
    """Keep the soffit datum and miter the top at exposed ends."""
    from .planar_geometry import EPS

    profile=sorted(set(profile))
    for i,(a,b) in enumerate(profile):
        first=i==0 or math.dist(profile[i-1][1],a)>EPS
        last=i+1==len(profile) or math.dist(b,profile[i+1][0])>EPS
        slope=(b[1]-a[1])/(b[0]-a[0])
        rise=depth/(1.+slope*slope)
        def adjust(p,end):
            return (p[0]-slope*rise,p[1]-depth+rise) if end and free_edge(p[0]) else p
        lower_a,lower_b=(a[0],a[1]-depth),(b[0],b[1]-depth)
        upper_a,upper_b=adjust(a,first),adjust(b,last)
        if upper_b[0]-upper_a[0]<=EPS:
            upper_a,upper_b=a,b
        yield (lower_a,lower_b,upper_b,upper_a),first,last


@lru_cache(maxsize=64)
def elevation_detail(roof, a, b, metres_per_unit, vertical_faces=(), extra_masks=()):
    """Draw the outer tile edge with perpendicular ends at the eaves."""
    from .roof_opening_elevations import project_visible, trim_at_shunts

    g = roof.geometry
    eps = max(g.epsilon*8, 1e-9)
    candidates = list(g.ridges + g.hips + g.valleys)
    face_rings = tuple(face.points for face in g.faces)
    for p,q in (*_edges(g.eaves), *(ab for ring in (g.holes if roof.openings is not None else ()) for ab in _edges(ring))):
        direction = _sub(q,p)
        stations = cuts(p,q,face_rings,eps)
        for l,r in zip(stations,stations[1:]):
            u,v = _at(p,direction,l),_at(p,direction,r)
            # A zero-height edge is the actual eave, not an absent tile
            # surface. Its upper rim sits at TILE_DEPTH, exactly where the
            # spatial hatch starts. Keep it in the depth-tested candidates.
            candidates.append((u,v))

    offset = TILE_DEPTH/metres_per_unit
    # Test visibility in the raised tile plane. Shaft heights are measured
    # from the slab, so express their heads relative to the shifted datum.
    shunts = tuple((polygon,top-offset) for polygon,top in vertical_faces if top>offset)
    caps = tuple(line for p,q in candidates for line in clip_segment(p,q,g.holes,eps))
    caps = trim_at_shunts(g,caps,shunts)
    length=math.dist(a,b)
    result=[]
    for p,q in project_visible(g,a,b,surface_lines=caps,vertical_faces=shunts,extra_masks=extra_masks):
        if abs(p[0]-q[0])<=eps:
            continue
        slope=(q[1]-p[1])/(q[0]-p[0])
        upper=[]
        for x,z in (p,q):
            if abs(z)<=eps and abs(slope)>eps and min(abs(x),abs(x-length))<=eps:
                rise=offset/(1+slope*slope)
                end=(x-slope*rise,z+rise)
                result.append(((x,z),end))
                upper.append(end)
            else:
                upper.append((x,z+offset))
        result.append(tuple(upper))
    return tuple(result)


def elevation_under_tiles(roof,a,b,metres_per_unit,vertical_faces=(),extra_masks=(),*,hide_inner=False):
    """Draw lower roof lines only where nearer tile work leaves them visible."""
    from .roof_opening_elevations import project_visible, trim_at_shunts
    from .roof_openings import roof_net_segments

    g=roof.geometry
    edges=trim_at_shunts(g,roof_net_segments(g,include_inner=not hide_inner),vertical_faces)
    return project_visible(g,a,b,surface_lines=edges,vertical_faces=vertical_faces,
                           tile_depth=TILE_DEPTH/metres_per_unit,extra_masks=extra_masks)


def shunt_tile_returns(lower_lines,shunt_lines,hip_spans,depth,tolerance):
    """Continue the underside of a hip below the horizontal foot of a shunt."""
    lines=list(lower_lines)
    returns=[]
    for a,b in shunt_lines:
        if abs(b[1]-a[1])>tolerance or b[0]-a[0]<=tolerance:
            continue
        if not any(abs(a[0]-left)<=tolerance and abs(b[0]-right)<=tolerance
                   for left,right in hip_spans):
            continue
        # The actual foot has uprights above its ends. The horizontal head
        # and the ventilation marks can have the same span.
        if not all(any(abs(p[0]-end[0])<=tolerance and abs(q[0]-end[0])<=tolerance
                       and abs(min(p[1],q[1])-end[1])<=tolerance
                       and max(p[1],q[1])>end[1]+depth for p,q in shunt_lines)
                   for end in (a,b)):
            continue
        for uphill,downhill in ((a,b),(b,a)):
            side=1 if downhill[0]>uphill[0] else -1
            toe=(downhill[0],downhill[1]-depth)
            if not any(abs(p[0]-toe[0])<=tolerance and abs(p[1]-toe[1])<=tolerance
                       and (q[0]-p[0])*side>tolerance and q[1]<p[1]-tolerance
                       for line in lines for p,q in (line,line[::-1])):
                continue
            candidates=[]
            for i,line in enumerate(lines):
                for p,q in (line,line[::-1]):
                    if (abs(p[0]-uphill[0])<=tolerance and p[1]>toe[1]+tolerance
                            and (p[0]-q[0])*side>tolerance and q[1]>p[1]+tolerance):
                        candidates.append((i,p,q))
            if len(candidates)!=1:
                continue
            index,p,q=candidates[0]
            x=uphill[0]-side*depth
            if (x-q[0])*side<=tolerance:
                continue
            z=p[1]+(q[1]-p[1])*(x-p[0])/(q[0]-p[0])
            corner=(x,toe[1])
            lines[index]=(q,(x,z))
            returns.extend((((x,z),corner),(corner,toe)))
            break
    return tuple(lines+returns)


def palomero_stations(geometry, cut, factor):
    """Find intersections with roof axes and metre stations on aligned axes."""
    eps = 1e-7
    tolerance = max(eps, geometry.epsilon * factor * 8)
    stations = []
    for a,b in geometry.ridges + geometry.hips + geometry.valleys:
        a,b = sorted((a,b))
        x,y = cut.xy(a,factor)
        X,Y = cut.xy(b,factor)
        if abs(y)<=tolerance and abs(Y)<=tolerance:
            distance = abs(X-x)
            if distance<=eps:
                continue
            direction = 1 if X>x else -1
            start,end = sorted((direction*-x,direction*(cut.length-x)))
            first = max(1,math.ceil(start-eps))
            last = min(math.floor(distance-eps),math.floor(end+eps))
            stations.extend(x+direction*i for i in range(first,last+1))
            stations.extend((x,X))
        elif abs(y)<=tolerance:
            stations.append(x)
        elif abs(Y)<=tolerance:
            stations.append(X)
        elif y*Y<0:
            stations.append(x+(X-x)*(-y)/(Y-y))

    result = []
    for x in sorted(stations):
        if -eps<=x<=cut.length+eps and (not result or x-result[-1]>tolerance):
            result.append(max(0.,min(x,cut.length)))
    return tuple(result)


def divider_stations(profile, datum, axes):
    """Space intermediate dividers along horizontal runs of the section."""
    from .planar_geometry import EPS, merge

    runs = merge((a[0],b[0]) for a,b in profile
                 if min(a[1],b[1])>datum+EPS and abs(a[1]-b[1])<=EPS)
    result = []
    for left,right in runs:
        anchors = [left,*(x for x in axes if left+EPS<x<right-EPS),right]
        for a,b in zip(anchors,anchors[1:]):
            length = b-a
            bays = max(1,math.floor(length+.5))
            result.extend(a+length*i/bays for i in range(1,bays))
    return tuple(result)


def section_detail(lines, datum, *, stations=(), eaves=(), hatching=None, shell=None, rim=None, palomeros=True, supported_end=None):
    """Draw the upper roof edge, palomeros and inset outline in section."""
    from .planar_geometry import merge, subtract

    eps = 1e-7
    profile = []
    for a,b in sorted(lines):
        if b[0]-a[0]<=eps:
            continue
        if profile and math.dist(profile[-1][0],a)<=eps and math.dist(profile[-1][1],b)<=eps:
            continue
        profile.append((a,b))

    depth = SECTION_ROOF_DEPTH
    result = []
    for i,(a,b) in enumerate(profile):
        previous = profile[i-1] if i else None
        following = profile[i+1] if i+1<len(profile) else None
        has_left = previous is not None and math.dist(previous[1],a)<=eps
        has_right = following is not None and math.dist(following[0],b)<=eps
        slope = (b[1]-a[1])/(b[0]-a[0])

        def upper(point, connected, side):
            x,z = point
            if (not connected and any(abs(x-t)<=eps for t in eaves)
                    and not (supported_end and supported_end(point, side, depth))):
                # Intersect the translated roof line with the perpendicular
                # through the lower endpoint, without changing the slope.
                rise = depth/(1+slope*slope)
                return x-slope*rise,z+rise
            return x,z+depth

        a_top,b_top = upper(a,has_left,-1),upper(b,has_right,1)
        if shell is not None:
            shell.append((a,b,b_top,a_top))
        result.append((a_top,b_top))
        if not has_left:
            result.append((a,a_top))
        if not has_right:
            result.append((b,b_top))
    if rim is not None:
        rim.extend(result)
    if not palomeros:
        return tuple(result)
    covered = merge((a[0],b[0]) for a,b in profile)
    # A 10 cm schematic thickness measured along the section. Only sides
    # under an uninterrupted roof run belong to the same palomero.
    spans = [(max(a,x-.05), min(b,x+.05))
             for x in stations for a,b in covered if a-eps<=x<=b+eps]
    spans = merge(spans)
    for left,right in spans:
        for x in (left,right):
            heights = [a[1]+(b[1]-a[1])*(x-a[0])/(b[0]-a[0])
                       for a,b in profile if a[0]-eps<=x<=b[0]+eps]
            if heights and min(heights)>datum+eps:
                result.append(((x,datum),(x,min(heights))))

    # The inner outline leaves 5 cm beneath the roof and above the slab.
    # In the narrow eave the two lines meet before the end of the roof.
    inset = .05
    lower = datum+inset
    sill_runs = []
    rows = {}
    for (a,z),(b,Z) in profile:
        z,Z = z-inset,Z-inset
        if max(z,Z)<=lower+eps:
            continue
        slope = (Z-z)/(b-a)
        left,right = a,b
        if z<lower:
            left = a+(lower-z)/slope
        elif Z<lower:
            right = a+(lower-z)/slope
        for x,y in subtract([(left,right)],spans):
            start,end = z+(x-a)*slope,z+(y-a)*slope
            result.append(((x,start),(y,end)))
            sill_runs.append((x,y))
            if hatching is not None and abs(Z-z)>eps:
                count = math.floor((max(start,end)-lower-eps)/.10)
                for i in range(1,count+1):
                    height = lower+i*.10
                    crossing = a+(height-z)/slope
                    span = (max(x,crossing),y) if slope>0 else (x,min(y,crossing))
                    if span[1]-span[0]>eps:
                        rows.setdefault(i,[]).append(span)
    result.extend(((a,lower),(b,lower)) for a,b in merge(sill_runs))
    if hatching is not None:
        for i,intervals in sorted(rows.items()):
            height = lower+i*.10
            hatching.extend(((a,height),(b,height)) for a,b in merge(intervals))
    return tuple(result)


class RoofDetailLayer:
    """Own fine roof detail and hatch layers, with reversible resource creation."""
    def do(self,document):
        drawing=document.doc
        try:
            for layer in (LAYER,HATCH_LAYER):
                if not any(e.dxf.layer==layer for e in self.entities):continue
                if layer not in drawing.layers:
                    drawing.layers.add(layer,color=COLOR if layer==LAYER else 9,lineweight=LINEWEIGHT)
                    if not hasattr(self,'_created_roof_layers'):self._created_roof_layers=set()
                    self._created_roof_layers.add(layer)
                elif drawing.layers.get(layer).is_locked():raise ValueError(_t('Capa bloqueada: ')+layer)
            super().do(document)
        except Exception:
            self._restore_roof_detail_layer(document);raise

    def undo(self,document):
        super().undo(document)
        self._restore_roof_detail_layer(document)

    def _restore_roof_detail_layer(self,document):
        drawing=document.doc
        for layer in tuple(getattr(self,'_created_roof_layers',())):
            if (layer in drawing.layers and drawing.header.get('$CLAYER','0').upper()!=layer
                    and not any(e.dxf.get('layer','0').upper()==layer for block in drawing.blocks for e in block)):
                drawing.layers.remove(layer);self._created_roof_layers.discard(layer)
