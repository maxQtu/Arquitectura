# SPDX-License-Identifier: GPL-3.0-or-later
"""Visible orthographic faces of independent, coplanar-top slab prisms."""
from .elevations import _metres


def project_slabs(document, slabs, factor, u, d, top, holes=()):
    """Project actual footprints at each occupied depth band.

    A near, shallower slab can cover a deeper slab in the upper band only.
    Compare front envelopes at each band boundary and draw real depth or
    silhouette changes; coplanar overlapping slabs do not invent seams.
    """
    from .automatic_elevations import Edge, _front_spans, _merged, _project
    eps=max(1e-8,_metres(document,1e-6))
    from .annotations import unit_factor
    from .slabs import projection_bands, projection_layers
    from .slab_grades import draw
    from .slab_returns import with_returns
    uf=unit_factor(document)
    extended=with_returns(slabs,factor*uf,holes)
    chamfered=any(top!=bottom for slab in extended
                  for top,bottom,_,_ in projection_layers(slab,factor*uf))
    if len(extended)>len(slabs) or chamfered or any(slab.grade.kind=='slope' for slab in slabs):
        from .isometric import _Drawing
        drawing=_Drawing(lambda p:(_project(p[:2],u,1.),_project(p[:2],d,1.),p[2]))
        for slab in extended:
            draw(drawing,slab,factor*uf,top*uf,holes,flush=True,unified=True)
        return tuple(((a[0]/uf,a[1]/uf),(b[0]/uf,b[1]/uf)) for a,b in drawing.visible())
    items=[]
    for i,slab in enumerate(slabs):
        for poly,lower,upper in projection_bands(slab,factor*unit_factor(document)):
            pts=[(_project(p,u,factor),_project(p,d,factor)) for p in poly]
            edges=[]
            for a,b in zip(pts,pts[1:]+pts[:1]):
                if a[0]>b[0]: a,b=b,a
                if b[0]-a[0]>eps:edges.append(Edge(a[0],b[0],a[1],b[1],str(i),True))
            if not edges:raise ValueError('Forjado sin anchura proyectable.')
            items.append((top-_metres(document,lower),top-_metres(document,upper),edges))
    cuts=[]
    for z in sorted({top,*[v for lo,hi,_ in items for v in (lo,hi)]}):
        if not cuts or z-cuts[-1]>eps:cuts.append(z)
    bands=[]; vertical=[]
    for a,b in zip(cuts,cuts[1:]):
        spans=_front_spans([e for lo,hi,edges in items if lo<=(a+b)/2<=hi for e in edges],eps)
        bands.append(spans)
        for lo,hi in _merged([(l,r) for l,r,_ in spans],eps):
            vertical.extend(((lo,a,b),(hi,a,b)))
        for (_,x,e),(c,_,g) in zip(spans,spans[1:]):
            if abs(x-c)>eps: continue
            if abs(e.depth(x)-g.depth(c))>eps or abs(e.slope-g.slope)>1e-6:
                vertical.append((x,a,b))
    out=[]
    # Combine vertical edges at equal x across consecutive thickness bands.
    groups=[]
    for x,a,b in sorted(vertical):
        if groups and abs(groups[-1][0]-x)<=eps: groups[-1][1].append((a,b))
        else: groups.append((x,[(a,b)]))
    for x,intervals in groups:
        out.extend(((x,a),(x,b)) for a,b in _merged(intervals,eps) if b-a>eps)
    for i,z in enumerate(cuts):
        below=bands[i-1] if i else (); above=bands[i] if i<len(bands) else ()
        xs=sorted({v for a,b,_ in (*below,*above) for v in (a,b)})
        intervals=[]; j=k=0
        for a,b in zip(xs,xs[1:]):
            if b-a<=eps: continue
            x=(a+b)/2
            while j<len(below) and below[j][1]<x: j+=1
            while k<len(above) and above[k][1]<x: k+=1
            e=below[j][2] if j<len(below) and below[j][0]<=x<=below[j][1] else None
            g=above[k][2] if k<len(above) and above[k][0]<=x<=above[k][1] else None
            if e is None and g is None: continue
            if e is None or g is None or abs(e.depth(x)-g.depth(x))>eps or abs(e.slope-g.slope)>1e-6:
                intervals.append((a,b))
        out.extend(((a,z),(b,z)) for a,b in _merged(intervals,eps))
    return tuple(out)


def merge_horizontal_at(lines, z, eps):
    """Keep one visible horizontal joint at the common slab/wall upper face."""
    from .automatic_elevations import _merged
    out=[]; intervals=[]
    for a,b in lines:
        if abs(a[1]-z)<=eps and abs(b[1]-z)<=eps:
            intervals.append(tuple(sorted((a[0],b[0]))))
        else: out.append((a,b))
    out.extend(((a,z),(b,z)) for a,b in _merged(intervals,eps) if b-a>eps)
    return tuple(out)


def slab_front(document,source,u,d,*,bottom=False):
    """Front envelope immediately inside the top or bottom slab surface."""
    from .automatic_elevations import Edge, _front_spans, _project
    eps=max(1e-8,_metres(document,1e-6))
    edges=[]
    from .annotations import unit_factor
    from .slabs import layers as slab_layers
    from .slab_grades import Grade
    for i,slab in enumerate(source.slabs):
        if slab.grade!=Grade():
            continue
        if bottom and _metres(document,source.slab_depth_m-slab.total_depth_m)>eps:
            continue
        layer=slab_layers(slab,source.factor*unit_factor(document))[-1 if bottom else 0]
        poly=layer[1] if bottom else layer[0]
        pts=[(_project(p,u,source.factor),_project(p,d,source.factor)) for p in poly]
        for a,b in zip(pts,pts[1:]+pts[:1]):
            if a[0]>b[0]: a,b=b,a
            if b[0]-a[0]>eps:
                edges.append(Edge(a[0],b[0],a[1],b[1],str(i),True))
    return _front_spans(edges,eps)


def coplanar_intervals(first,second,eps):
    """Only remove joints where both visible faces agree in depth and slope."""
    from .automatic_elevations import _merged
    i=j=0; out=[]
    while i<len(first) and j<len(second):
        a,b,e=first[i]; c,d,g=second[j]
        lo,hi=max(a,c),min(b,d)
        # Circular columns use sampled chords for visibility. A chord
        # tangent to a slab face does not make the surfaces coplanar.
        if (hi-lo>eps and not (e.pillar and e.circular) and not (g.pillar and g.circular)
                and abs(e.slope-g.slope)<=1e-6
                and abs(e.depth(lo)-g.depth(lo))<=eps
                and abs(e.depth(hi)-g.depth(hi))<=eps):
            out.append((lo,hi))
        if b<=d: i+=1
        if d<=b: j+=1
    return _merged(out,eps)


def remove_horizontal_at(lines,z,intervals,eps):
    """Subtract selected intervals, leaving all other edges untouched."""
    if not intervals: return tuple(lines)
    out=[]
    for a,b in lines:
        if abs(a[1]-z)>eps or abs(b[1]-z)>eps:
            out.append((a,b)); continue
        lo,hi=sorted((a[0],b[0])); cursor=lo
        for l,r in intervals:
            if r<=cursor: continue
            if l>=hi: break
            if l>cursor+eps: out.append(((cursor,z),(min(l,hi),z)))
            cursor=max(cursor,r)
            if cursor>=hi: break
        if hi-cursor>eps: out.append(((cursor,z),(hi,z)))
    return tuple(out)
