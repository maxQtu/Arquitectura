# SPDX-License-Identifier: GPL-3.0-or-later
"""True solid-boundary corners and height-step contact edges in isometry.

Use the existing planar union kernel at each occupied height band. Added
edges still pass through the normal 3D depth test; no screen-space joining.
"""
from dataclasses import dataclass
import math
from .axis_walls import _boundary_from_polygons, _inside
from .roofs import _contains
from .roof_openings import cuts

EPS=1e-7


@dataclass(frozen=True)
class Volume:
    ring: tuple
    low: float
    high: float
    smooth: bool=False
    thickness: float=.1
    peto: bool=False


@dataclass(frozen=True)
class _Owner:
    wall_id: int
    thickness: float


def boundary(volumes):
    return _boundary_from_polygons([_Owner(i,v.thickness) for i,v in enumerate(volumes)],
                                   [v.ring for v in volumes],EPS,with_owner=True)


def add_junctions(drawing,volumes,*,protected=()):
    """Reconstruct new corner lines and the heads of low contacting walls.

    Protected is a sequence of (plan polygon, lower z, upper z) apertures.
    Suppress newly added edges inside actual openings. Existing aperture
    frames and reveals retain their native rendering.
    """
    from .planar_geometry import subtract,merge
    volumes=tuple(v for v in volumes if v.high-v.low>EPS)
    levels=sorted({z for v in volumes for z in (v.low,v.high)})
    cache={}
    def band(z):
        ids=tuple(i for i,v in enumerate(volumes) if v.low<z<v.high)
        if ids not in cache:
            vs=tuple(volumes[i] for i in ids)
            cache[ids]=(vs,boundary(vs))
        return cache[ids]
    verticals={}
    peto_folds={}
    for low,high in zip(levels,levels[1:]):
        if high-low<=EPS:continue
        vs,edges=band((low+high)/2)
        nodes={}
        # Original vertices already have their own native upright, except
        # when coplanar cap suppression can hide a mixed exterior fold.
        original={tuple(round(x/EPS) for x in p) for v in vs if not v.smooth for p in v.ring}
        for a,b,i in edges:
            for p,q in ((a,b),(b,a)):
                key=tuple(round(x/EPS) for x in p)
                nodes.setdefault(key,[]).append((p,q,i))
        for key,es in nodes.items():
            if len(es)<2:continue
            mixed=any(vs[i].peto for _,_,i in es) and len({i for _,_,i in es})>1
            p=es[0][0];real=False;fold=False
            for a,b,i in es:
                for c,d,j in es:
                    if i==j and vs[i].smooth:continue
                    ux,uy=b[0]-a[0],b[1]-a[1];vx,vy=d[0]-c[0],d[1]-c[1]
                    if abs(ux*vy-uy*vx)>1e-5*math.hypot(ux,uy)*math.hypot(vx,vy):
                        real=True
                        if i!=j and (vs[i].peto or vs[j].peto):
                            fold=True
                        if fold or not mixed:break
                if fold or (real and not mixed):break
            # A cap can be coplanar with a wall while its lateral face
            # forms a true exterior corner (including point contacts in
            # plan). The union's non-collinear boundary, not the cap,
            # determines that corner. Do not skip its original vertices.
            if not real:continue
            if key in original and not fold:
                # Re-entrant (concave) corner of the union: the crossing
                # of the two wall faces is not a vertex of either wall
                # ring, and when a pillar fills the corner its native
                # upright is suppressed as a coplanar seam on both
                # faces. Material occupies most of the full angle around
                # the point (270° at a right-angle notch, against 90°
                # convex and 180° straight), which identifies it.
                inside=0
                for k in range(72):
                    angle=k*math.tau/72
                    q=(p[0]+.001*math.cos(angle),p[1]+.001*math.sin(angle))
                    if any(_inside(q,v.ring,EPS)>0 for v in vs):inside+=1
                if inside<=43:continue
                fold=True
            gaps=[(z,Z) for ring,z,Z in protected if _contains(ring,p,EPS*8)]
            target=peto_folds if fold else verticals
            point,runs=target.setdefault(key,(p,[]))
            runs.extend(subtract([(low,high)],gaps))
    for p,runs in verticals.values():
        for z,Z in merge(runs):drawing.line((*p,z),(*p,Z))
    for p,runs in peto_folds.values():
        for z,Z in merge(runs):drawing.contact_crease((*p,z),(*p,Z))
    # A shorter solid terminates against a still occupied taller face. That
    # face's intersection with the horizontal top is a real 3D crease.
    for z in levels[1:-1]:
        ending=[v for v in volumes if abs(v.high-z)<=EPS]
        if not ending:continue
        continuing=[v for v in volumes if v.low<z-EPS and v.high>z+EPS]
        if not continuing:continue
        for a,b,_ in boundary(continuing):
            length=math.dist(a,b)
            if length<=EPS:continue
            def point(t):return (a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t)
            # Require actual exposed top material just outside the tall
            # volume, not merely a coincident boundary inside the solid.
            rings=tuple(v.ring for v in ending)
            if not any(max(a[0],b[0])+EPS>=min(p[0] for p in r) and min(a[0],b[0])-EPS<=max(p[0] for p in r)
                       and max(a[1],b[1])+EPS>=min(p[1] for p in r) and min(a[1],b[1])-EPS<=max(p[1] for p in r) for r in rings):continue
            normal=(-(b[1]-a[1])/length,(b[0]-a[0])/length)
            stations=cuts(a,b,rings,EPS)
            for l,r in zip(stations,stations[1:]):
                p=point((l+r)/2)
                if not any(_contains(ring,p,EPS*4) for ring in rings):continue
                if any(lo+EPS<z<hi-EPS and _contains(ring,p,EPS*4) for ring,lo,hi in protected):continue
                # The two witnesses straddle the taller boundary. Use the
                # existing solid union, not the drawing order, to decide.
                for sign in (-1,1):
                    q=tuple(x+sign*n*EPS*32 for x,n in zip(p,normal))
                    if (any(_inside(q,poly,EPS)>=0 for poly in rings) and
                            not any(_inside(q,v.ring,EPS)>=0 for v in continuing)):
                        drawing.line((*point(l),z),(*point(r),z));break
