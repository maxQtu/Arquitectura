# SPDX-License-Identifier: GPL-3.0-or-later
"""Project the existing 20 cm tile strokes on the actual roof planes."""
from functools import lru_cache
import math
from .roof_detail import TILE_DEPTH
from .roof_plan_detail import spatial_face_strokes


@lru_cache(maxsize=24)
def _strokes(geometry,factor,rings,voids,tile_pattern=False):
    # No graphical gaps reserved for plan labels and arrows in spatial views.
    # Cache only immutable face-indexed segments, not document/scene objects.
    return spatial_face_strokes(geometry,factor,rings,voids,tile_pattern)


def enabled(roof):
    return roof is not None and roof.peto is None and roof.tile_hatch


def strokes(roof,factor,base,*,tile_depth=TILE_DEPTH,wall_edges=(),holes=()):
    """3D metric segments on the same roof surface as the receiving view.

    factor = metres per source unit, base = roof datum in metres.
    """
    if not enabled(roof):return ()
    g=roof.geometry
    if g.mixed is not None:
        from .selected_roof_holes import roof_holes
        voids=roof_holes(roof,holes)
        out=[]
        for face,lines in zip(g.faces,_strokes(g,factor,tuple(f.points for f in g.faces),voids,roof.tile_pattern)):
            if g.face_slope(face)==0:continue
            def point(p):return p[0]*factor,p[1]*factor,base+g.mixed.tile_depth+g.face_height(face,p)*factor
            out.extend((point(a),point(b)) for a,b in lines if math.dist(a,b)>g.epsilon)
        return tuple(out)
    rims=None
    from .selected_roof_holes import roof_holes,vertical_holes
    holes=roof_holes(roof,holes)
    from .inclined_slab_edges import active as stepped, upper_rings
    if stepped(roof):
        rings=upper_rings(roof,factor,wall_edges,holes)
        # The stepped solver rejects intersecting holes; remote level openings
        # do not change this roof's upper faces.
        voids=()
    else:
        if roof.inclined_slab_m:
            from .roof_rims import InclinedRims
            rims=InclinedRims(g,holes,roof.inclined_slab_m/factor,wall_edges,vertical_holes=vertical_holes(roof))
        from .roof_aligned_rim import aligned
        alignment=aligned(g,factor,roof.inclined_slab_m,tuple(wall_edges)) if rims and roof.openings is not None else None
        rings=alignment.rings if alignment else tuple(rims.upper_ring(face.points) if rims else face.points for face in g.faces)
        voids=tuple(rims.upper_ring(h) for h in holes) if rims else holes
    out=[]
    # Carry the face owner through the entire computation. Searching for the
    # owner in the *lower* footprint is ambiguous along a shifted upper rim.
    for face,lines in zip(g.faces,_strokes(g,factor,rings,voids,roof.tile_pattern)):
        def point(p):
            h=g.face_height(face,p)
            return p[0]*factor,p[1]*factor,base+tile_depth+h*factor
        for a,b in lines:
            p,q=point(a),point(b)
            if math.dist(p,q)>1e-7:out.append((p,q))
    return tuple(out)


def visible(drawing,segments):
    """Project detail without mixing the fine strokes into structural lines."""
    previous=drawing.lines; drawing.lines={}
    try:
        for a,b in segments:drawing.line(a,b)
        return drawing.visible(apply_flush=False)
    finally:drawing.lines=previous
