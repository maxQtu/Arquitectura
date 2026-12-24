# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-side profiles of the horizontal slab inferred from a selected roof.

The support polygon, not the outer tile outline, owns the profiles. The
ordinary slab band solver is shared with independent intelligent slabs.
"""
from .slabs import Slab, bands, layers, _checked_profile
from .roof_openings import validate_holes

MARK = 'ROOF_SLAB_EDGE_V1'


def checked(geometry, profiles, factor, *, holes=None):
    profiles = tuple(profiles)
    if not profiles:
        return ()
    if len(profiles) != len(geometry.points):
        raise ValueError('Los bordes de forjado deben corresponder a los lados del apoyo.')
    normalized = tuple(None if p is None else _checked_profile(*p) for p in profiles)
    normalized = tuple(p if p is not None and p[0] != 1 else None for p in normalized)
    if not any(normalized):
        return ()
    # Validate plan setbacks with a nominal depth; the retorno descuelgue is
    # re-checked against the real slab depth when the views are generated.
    slab = Slab(geometry.points, thickness_m=1., edge_profiles=normalized).checked()
    for top, bottom, _, _ in layers(slab, factor):
        validate_holes(bottom, geometry.holes if holes is None else holes)
    return normalized


def read(tags, marker=MARK):
    hits = [i for i,t in enumerate(tags) if t.code == 1000 and t.value == marker]
    if not hits:
        return None
    i = hits[0]
    if len(hits) != 1 or i+2 >= len(tags) or tags[i+1].code != 1070 or tags[i+2].code != 1040:
        raise ValueError('Perfil de borde de cubierta incompleto.')
    return _checked_profile(tags[i+1].value, tags[i+2].value)


def active(roof):
    return bool(roof.edge_profiles and not roof.inclined_slab_m and roof.peto is None)


def support_slab(roof, depth_m):
    outline = roof.geometry.points if roof.peto is not None or roof.support_known else roof.geometry.eaves
    return Slab(outline, thickness_m=depth_m, edge_profiles=roof.edge_profiles if active(roof) else ()).checked()


def support_layers(roof, factor, depth_m):
    """Layers (ring_top, ring_bottom, lo, hi), depths below the upper face."""
    if not active(roof):
        outline = roof.geometry.points if roof.peto is not None or roof.support_known else roof.geometry.eaves
        return ((outline,outline,depth_m,0.),)
    return layers(support_slab(roof, depth_m), factor)


def support_bands(roof, factor, depth_m):
    """Plan rings (lower outline per layer) and metric depths."""
    return tuple((bottom,lo,hi) for top,bottom,lo,hi in support_layers(roof,factor,depth_m))


def _frustum(drawing, top_ring, bottom_ring, low, high, holes=(), *,
             structural=False, flush=False, masonry=None):
    """Chamfered layer: sloped side faces between the two outlines."""
    from .roofs import _edges
    top=tuple((*p,high) for p in top_ring); bottom=tuple((*p,low) for p in bottom_ring)
    drawing.surface(top,tuple(tuple((*p,high) for p in h) for h in holes),
                    outline=True,structural=structural,flush=flush)
    drawing.surface(bottom,tuple(tuple((*p,low) for p in h) for h in holes),
                    outline=True,structural=structural,flush=flush)
    for (a,b),(c,d) in zip(_edges(top),_edges(bottom)):
        drawing.surface((c,d,b,a),structural=structural,flush=flush,masonry=masonry)
        drawing.line(c,d,joint=structural); drawing.line(a,c,joint=structural)
    for hole in holes:
        for a,b in _edges(hole):
            drawing.surface(((*a,low),(*b,low),(*b,high),(*a,high)),
                            structural=structural,flush=flush,masonry=masonry)
            drawing.line((*a,low),(*b,low),joint=structural)


def draw_support(drawing, roof, factor, base, depth, holes=(), *, units=1.):
    """Output-space dimensions; metric setbacks independent of drawing units."""
    from .isometric import _prism
    from .roofs import _contains
    def scaled(ring): return tuple((x*factor,y*factor) for x,y in ring)
    from .selected_roof_holes import support_holes
    holes=support_holes(roof,holes)
    for top,bottom,lo,hi in support_layers(roof,factor*units,depth*units):
        voids = holes
        if active(roof):
            # The saved roof holes were checked against every band. Other
            # level openings may lie outside this particular roof footprint.
            voids = tuple(h for h in holes if all(_contains(bottom,p,1e-7/(factor*units)) for p in h))
        if top==bottom:
            _prism(drawing,scaled(bottom),base-lo/units,base-hi/units,tuple(map(scaled,voids)))
        else:
            _frustum(drawing,scaled(top),scaled(bottom),base-lo/units,base-hi/units,
                     tuple(map(scaled,voids)))
