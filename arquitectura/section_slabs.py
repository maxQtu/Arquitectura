# SPDX-License-Identifier: GPL-3.0-or-later
"""Visible slab bands behind a finite vertical section, in metres.
Use the actual perimeter and opening edges, not the bounding rectangle.
"""
import math
from .planar_geometry import EPS, edges, merge, subtract, intersect, intervals
from .roofs import _contains
from .railings import _intersection
from .automatic_elevations import Edge, _front_spans
from .intelligent_stairs import face


def projected_edges(cut,poly,holes,f,key):
    # Work in metric section coordinates. Split boundary edges at crossings
    # so partially overlapping openings do not create fictitious faces.
    outer=tuple((x,y*cut.side) for x,y in (cut.xy(p,f) for p in poly))
    holes=tuple(tuple((x,y*cut.side) for x,y in (cut.xy(p,f) for p in h)) for h in holes)
    rings=(outer,)+holes
    all_edges=[(a,b,j) for j,r in enumerate(rings) for a,b in edges(r) if math.dist(a,b)>EPS]
    result=[]
    for a,b,j in all_edges:
        ts={0.,1.}
        for c,d,k in all_edges:
            if j!=k:ts.update(_intersection(a,b,c,d,EPS)[0])
        x,y=a;dx,dy=b[0]-x,b[1]-y
        for l,r in zip(sorted(ts),sorted(ts)[1:]):
            mid=(x+dx*(l+r)/2,y+dy*(l+r)/2)
            if j and not _contains(outer,mid,EPS):continue
            if any(k!=j and _contains(h,mid,EPS,strict=True) for k,h in enumerate(holes,1)):continue
            # Only actual perimeter edges, not an artificial edge along the cut.
            A,B=(x+dx*l,y+dy*l),(x+dx*r,y+dy*r)
            a0,y0=A;b0,y1=B
            if max(y0,y1)<=EPS or abs(b0-a0)<=EPS:continue
            if y0<0:a0,y0=a0+(b0-a0)*(-y0)/(y1-y0),0.
            elif y1<0:b0,y1=a0+(b0-a0)*(-y0)/(y1-y0),0.
            if a0>b0:a0,b0,y0,y1=b0,a0,y1,y0
            lo,hi=max(0.,a0),min(cut.length,b0)
            if hi-lo<=EPS:continue
            def dep(t):return -(y0+(y1-y0)*(t-a0)/(b0-a0))
            result.append(Edge(lo,hi,dep(lo),dep(hi),key,True))
    return result


def projection(cut,bands,holes,f,*,with_bands=False,parapets=(),
               paved_bands=(),hole_masks=None):
    """bands = (lower footprint, lower z, upper z[, upper footprint]).

    Return lines and faces. The visible depth envelope is recomputed for
    each height band, including overlapping slabs of different thickness
    and stepped edges. A band whose upper footprint differs from the lower
    one is a chamfer: its projected face slopes between the two outlines
    instead of standing as a rectangle on the inset lower outline.
    Parapet bands supply their own opening as (outer, inner, lower z,
    upper z).
    """
    bands=tuple((band[0],band[1],band[2],band[3] if len(band)>3 else band[0])
                for band in bands)
    # Keep the physical depth masks for old paved slabs behind openings.
    void=merge(ab for h in holes for ab in intervals(cut,h,f)) if paved_bands else []
    paved=tuple((band[0],band[1],band[2]) for band in paved_bands)
    paved_runs={};entries=[]
    for i,(p,z,Z,_) in enumerate(bands):
        if Z-z<=EPS:continue
        key=str(i)
        entries.append((z,Z,projected_edges(cut,p,holes,f,key)))
        if void and (p,z,Z) in paved:
            paved_runs[key]=intersect(intervals(cut,p,f),void)
    entries.extend((z,Z,projected_edges(cut,outer,(inner,),f,f'peto-{i}'))
                   for i,(outer,inner,z,Z) in enumerate(parapets))
    levels=sorted({h for z,Z,_ in entries for h in (z,Z)})
    out=[];faces=[];prev=[];surface_bands=[]
    def ranges(spans):return merge((a,b) for a,b,e in spans)
    for z,Z in zip(levels,levels[1:]):
        mid=(z+Z)/2
        spans=_front_spans([e for lo,hi,es in entries if lo<mid<hi for e in es],EPS)
        surface_bands.append((z,Z,spans))
        # Boundary at changes of occupancy or of face depth, not at a seam
        # between two coplanar horizontal subdivisions.
        xs=sorted({x for a,b,e in prev+spans for x in (a,b)})
        hor=[]
        for a,b in zip(xs,xs[1:]):
            m=(a+b)/2
            p=next((e for l,r,e in prev if l<m<r),None)
            q=next((e for l,r,e in spans if l<m<r),None)
            if (p is None)!=(q is None) or (p is not None and q is not None and (abs(p.depth(m)-q.depth(m))>EPS or abs(p.slope-q.slope)>EPS)):
                hor.append((a,b))
        out.extend(((a,z),(b,z)) for a,b in merge(hor))
        for a,b in ranges(spans):out.extend([((a,z),(a,Z)),((b,z),(b,Z))])
        for (a,b,e),(c,d,g) in zip(spans,spans[1:]):
            if abs(b-c)<=EPS and (abs(e.depth(b)-g.depth(c))>EPS or abs(e.slope-g.slope)>EPS):out.append(((b,z),(b,Z)))
        for a,b,e in spans:
            F=face(((a,e.depth(a),z),(b,e.depth(b),z),(b,e.depth(b),Z),(a,e.depth(a),Z)))
            if F:faces.append(F)
            if hole_masks is not None and e.wall in paved_runs:
                for l,r in intersect([(a,b)],paved_runs[e.wall]):
                    mask=face(((l,e.depth(l),z),(r,e.depth(r),z),(r,e.depth(r),Z),(l,e.depth(l),Z)))
                    if mask:hole_masks.append(mask)
        prev=spans
    if levels:out.extend(((a,levels[-1]),(b,levels[-1])) for a,b in ranges(prev))
    if any(top!=bottom and Z-z>EPS for bottom,z,Z,top in bands):
        # Chamfered projection: draw the real sloped faces spatially, as
        # elevations do, so the silhouette ends in the chamfer diagonal
        # and overlapping bands keep their true depth order. The band
        # solver above still supplies surface bands and paved hole masks.
        from .isometric import _prism
        from .roof_slab_edges import _frustum
        from .section_roof import _BehindCut
        from .section_visibility import clip_segment_x
        drawing=_BehindCut(cut)
        def scaled(ring):
            return tuple((x*f,y*f) for x,y in ring)
        for bottom,z,Z,top in bands:
            if Z-z<=EPS:continue
            voids=tuple(scaled(h) for h in holes
                        if all(_contains(bottom,p,1e-7/f) for p in h))
            if top!=bottom:
                _frustum(drawing,scaled(top),scaled(bottom),z,Z,voids,
                         structural=True,flush=True,masonry='slab')
            else:
                _prism(drawing,scaled(bottom),z,Z,voids,
                       flush=True,masonry='slab')
        for outer,inner,z,Z in parapets:
            if Z-z>EPS:
                _prism(drawing,scaled(outer),z,Z,(scaled(inner),),
                       flush=True,masonry='slab')
        out=[part for line in drawing.visible()
             for part in clip_segment_x(line,0.,cut.length)]
        faces=[mask[:5] for mask in drawing.masks]
    return (out,faces,surface_bands) if with_bands else (out,faces)


def hide_flush_joints(walls,slabs):
    """Trim only structural strokes at the mating faces of walls and slabs.

    Each group is (lines, height bands, openings). The band spans carry
    depth along the cut, so coincident screen positions alone do not join.
    """
    from .slab_elevations import coplanar_intervals, remove_horizontal_at

    groups=walls+slabs
    hide=[{} for _ in groups]
    for wi,(_,wall_bands,openings) in enumerate(walls):
        for si,(_,slab_bands,_) in enumerate(slabs,len(walls)):
            for low,high,span in wall_bands:
                planar=[(a,b,e) for a,b,e in span if not e.circular]
                for z,Z,slab_span in slab_bands:
                    if abs(low-Z)<=EPS:
                        height=low
                        continuing_slab=[(a,b) for l,_,other in slab_bands if abs(l-Z)<=EPS for a,b,_ in other]
                    elif abs(high-z)<=EPS:
                        height=high
                        continuing_slab=[(a,b) for _,h,other in slab_bands if abs(h-z)<=EPS for a,b,_ in other]
                    else:
                        continue
                    flush=coplanar_intervals(planar,slab_span,EPS)
                    void=[(a,b) for a,b,h,H in openings if h-EPS<=height<=H+EPS]
                    shared=subtract(flush,continuing_slab+void)
                    if shared:
                        for index in (wi,si):
                            hide[index].setdefault(height,[]).extend(shared)
    for (lines,_,_),joints in zip(groups,hide):
        for height,intervals in sorted(joints.items()):
            lines=remove_horizontal_at(lines,height,merge(intervals),EPS)
        yield lines


def hide_paved_hole_heads(lines,bands,faces,hole_masks):
    """Hide nominal wall heads inside the real paved slab behind a cut void.

    Compare depths: a wall in front of the projected slab is not masked.
    Only horizontal wall-head strokes participate. Keep unsupported parts.
    """
    if not hole_masks:return lines
    from .section_visibility import visible_surface_line
    heads={hi for _,hi,_ in bands}
    return [part for line in lines for part in (
        visible_surface_line(line,faces,hole_masks,strict=-EPS,preserve_unsupported=True)
        if abs(line[0][1]-line[1][1])<=EPS and any(abs(line[0][1]-h)<=EPS for h in heads)
        else [line])]
