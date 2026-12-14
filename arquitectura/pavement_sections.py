# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional floor finish in cut geometry, independent of structural material.
All coordinates are metric in the finite cut plane. No DXF source edits.
"""
import math
from .planar_geometry import EPS, merge, intersect, rectangle_union


def support_extensions(finishes, supports):
    """Extend only the actual cut support footprint seated at finished level.

    Door gaps are already absent from supports. Slab openings are already
    absent from finishes. This avoids inventing masonry over an open stairwell
    or beneath a raised railing. Several slices can share one finished datum.
    """
    result=[]
    for a,b,lo,hi in finishes:
        contacts=merge((x,X) for x,X,z,Z in supports if abs(z-hi)<=EPS and Z-z>EPS)
        result.extend((x,X,lo,hi) for x,X in intersect([(a,b)],contacts))
    return result


def _rectangles_union(rects):
    levels=sorted({v for _,_,lo,hi in rects for v in (lo,hi)})
    for lo,hi in zip(levels,levels[1:]):
        if hi-lo>EPS:
            mid=(lo+hi)/2
            yield from ((a,b,lo,hi) for a,b in merge((a,b) for a,b,z,Z in rects if z<mid<Z))


def _bounds(poly):
    return min(x for x,z in poly),max(x for x,z in poly),min(z for x,z in poly),max(z for x,z in poly)


def _outside_convex(poly, mask):
    """Split a convex polygon by the outside halfplanes of a convex mask.

    Parts are disjoint in area. The remaining intersection is discarded.
    Both structural cut pieces and initial rectangular finish cells are convex.
    No optional geometry library or tolerance-sized invented fill is required.
    """
    from .wall_fill import _clip,_clean
    from .roofs import _area2
    if _area2(mask)<0:mask=tuple(reversed(mask))
    remaining=poly;out=[]
    for a,b in zip(mask,mask[1:]+mask[:1]):
        dx,dz=b[0]-a[0],b[1]-a[1];length=math.hypot(dx,dz)
        if length<=EPS:continue
        axis=(-dz/length,dx/length)
        exterior=_clean(_clip(remaining,a,axis,0.,-1),EPS)
        if exterior:out.append(exterior)
        remaining=_clean(_clip(remaining,a,axis,0.,1),EPS)
        if not remaining:break
    return out


def geometry(finishes, material):
    """Visible finish perimeter and non-overlapping fill/occlusion regions.

    The structural outline is kept independently, so the common horizontal
    interface remains legible. Remove finish strokes covered by structural
    material, including exact coincident boundaries (already drawn by it).
    """
    from .section_visibility import clip_outside
    from .wall_fill import _clean
    from .roofs import _area2
    masks=[]
    for poly in material:
        ring=_clean(poly,EPS)
        if ring:
            if _area2(ring)<0:ring=tuple(reversed(ring))
            masks.append((ring,_bounds(ring)))
    lines=[part for line in rectangle_union(finishes) for part in clip_outside(line,[p for p,_ in masks])]
    result=[]
    for a,b,lo,hi in _rectangles_union(finishes):
        pieces=[((a,lo),(b,lo),(b,hi),(a,hi))]
        for poly,(x,X,z,Z) in masks:
            if x>=b-EPS or X<=a+EPS or z>=hi-EPS or Z<=lo+EPS:continue
            next_pieces=[]
            for piece in pieces:
                p,P,q,Q=_bounds(piece)
                if x>=P-EPS or X<=p+EPS or z>=Q-EPS or Z<=q+EPS:next_pieces.append(piece)
                else:next_pieces.extend(_outside_convex(piece,poly))
            pieces=next_pieces
            if not pieces:break
        result.extend(pieces)
    return lines,result


def landing_top(finishes, start, end, level, direction=1):
    """Return the structural upper face under a contiguous landing finish.

    Used only for a proved arrival; do not extend structural wedges up into
    the floor finish. Reverse coordinates for right-to-left arrivals.
    """
    matches=[]
    for a,b,lo,hi in finishes:
        if direction<0:a,b=-b,-a
        if abs(hi-level)<=EPS and a<=start+EPS and b>=end-EPS:matches.append(lo)
    return min(matches,default=level)
