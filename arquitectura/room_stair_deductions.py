# SPDX-License-Identifier: GPL-3.0-or-later
"""On-demand room deductions for native stair footprints, including XREFs.

Straight outlines use exact polygon intersections. Curved boundary intersections
are tessellated at 0.1 mm physical sagitta (the DXF outline stays unchanged).
No global cache or cursor callback; batch callers may reuse one inventory.
"""
import hashlib
import math
from ezdxf.math.transformtools import NonUniformScalingError
from .roomgeometry import room_boundary_geometry


def geometry_key(geometry):
    return hashlib.sha256(repr(tuple((round(x,10),round(y,10),round(b,12))
        for (x,y),b in zip(geometry.points,geometry.bulges))).encode()).hexdigest()


def _ring(g,factor):
    return tuple(a for a,b in g.preview_segments(max_sagitta=.0001/factor))


def _bbox(ring):
    xs,ys=zip(*ring)
    return min(xs),min(ys),max(xs),max(ys)


def _overlap(a,b):
    return min(a[2],b[2])>max(a[0],b[0]) and min(a[3],b[3])>max(a[1],b[1])


def footprints(document, factor):
    from core import xrefs
    from .dimension_xrefs import placed_drawings, visible
    from .roomdetect import _copy_through_transforms, _local_curve
    from .stair_dimensions import stair_dimension_outline
    result=[]
    def source(doc, matrix=None, rules=()):
        hidden=getattr(doc,'_isolated_hidden',()) or ()
        for e in doc.doc.modelspace().query('INSERT'):
            if e.dxf.handle in hidden or not visible(doc.doc,e,rules) or xrefs.is_xref_insert(e):continue
            try:
                outline,_=stair_dimension_outline(e)
                if outline is None:continue
                if matrix is not None:
                    outline=_copy_through_transforms(outline,(matrix,))
                    if outline is None:continue
                rows=tuple(_local_curve(outline,(0.,0.)).get_points('xyb'))
                g=room_boundary_geometry([p[:2] for p in rows],[p[2] for p in rows])
                ring=_ring(g,factor)
                result.append((g,ring,_bbox(ring)))
            except (ValueError,TypeError,ArithmeticError,AttributeError,IndexError,KeyError,NonUniformScalingError):
                continue
    source(document)
    for e in document.doc.modelspace().query('INSERT'):
        if xrefs.is_xref_insert(e):
            for doc,matrix,rules in placed_drawings(document,e):source(doc,matrix,rules)
    return tuple(result)


def _union_inside(room,rings):
    """Area of room intersected with union of polygons via a scanline sweep.

    At vertices and line/line intersections the ordering of linear edges may
    change. Between critical heights the merged interval width is affine, so
    its midpoint integral is exact for polygons (also concave/overlapping).
    """
    ox,oy=room[0]
    polys=[tuple((x-ox,y-oy) for x,y in ring) for ring in (room,*rings)]
    edges=[]; heights=set()
    for i,ring in enumerate(polys):
        heights.update(y for x,y in ring)
        for a,b in zip(ring,ring[1:]+ring[:1]):
            if a[1]==b[1]:continue
            if a[1]>b[1]:a,b=b,a
            edges.append((i,a[1],b[1],a[0],(b[0]-a[0])/(b[1]-a[1])))
    # Only cross edges whose y intervals overlap, and only between rings.
    edges.sort(key=lambda e:e[1]); active=[]
    for e in edges:
        i,lo,hi,x,m=e
        active=[a for a in active if a[2]>lo]
        for j,L,H,X,M in active:
            if i==j or m==M:continue
            y=lo+(X+(lo-L)*M-x)/(m-M)
            if lo<y<min(hi,H):heights.add(y)
        active.append(e)
    def intervals(xs):
        xs.sort();return list(zip(xs[::2],xs[1::2]))
    result=[]; active=[];k=0
    ys=sorted(heights)
    for low,high in zip(ys,ys[1:]):
        if high<=low:continue
        y=(low+high)/2
        while k<len(edges) and edges[k][1]<=y:
            active.append(edges[k]);k+=1
        active=[e for e in active if e[2]>y]
        xs=[[] for _ in polys]
        for i,L,H,X,M in active:xs[i].append(X+(y-L)*M)
        if not xs[0]:continue
        spans=sorted(s for a in xs[1:] for s in intervals(a))
        merged=[]
        for a,b in spans:
            if merged and a<=merged[-1][1]:merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
            else:merged.append((a,b))
        width=math.fsum(max(0.,min(b,d)-max(a,c)) for a,b in intervals(xs[0]) for c,d in merged)
        result.append(width*(high-low))
    return math.fsum(result)


def deduction(geometry, factor, inventory):
    """Return m², excluding coincident/overlapping stair areas only once."""
    if not inventory:return 0.
    room=_ring(geometry,factor); box=_bbox(room)
    candidates=[(g,r,b) for g,r,b in inventory if _overlap(box,b)]
    if not candidates:return 0.
    # Exact area for individually contained, non-overlapping footprints.
    if all(not _overlap(b,c) for i,(_,_,b) in enumerate(candidates) for _,_,c in candidates[i+1:]):
        from .level_zones import intersection_area
        total=math.fsum(g.area if geometry.contains_outline(g.points,g.bulges)
                        else intersection_area(room,r) for g,r,_ in candidates)
    else:
        total=_union_inside(room,[r for _,r,_ in candidates])
    return min(geometry.area,max(0.,total))*factor**2
