# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-side profiles of the horizontal slab inferred from a selected roof.

The support polygon, not the outer tile outline, owns the profiles. The
ordinary slab band solver is shared with independent intelligent slabs.
"""
from .slabs import Slab, bands, _checked_profile
from .roof_openings import validate_holes

MARK = 'ROOF_SLAB_EDGE_V1'


def checked(geometry, profiles, factor, *, holes=None):
    profiles = tuple(profiles)
    if not profiles:
        return ()
    if len(profiles) != len(geometry.points):
        raise ValueError('Los bordes de forjado deben corresponder a los lados del apoyo.')
    normalized = tuple(None if p is None else _checked_profile(*p) for p in profiles)
    normalized = tuple(p if p is not None and p[0] > 1 else None for p in normalized)
    if not any(normalized):
        return ()
    # Thickness only changes the vertical position of the bands, not the
    # plan setbacks. Validate with unit depth even before storey setup.
    slab = Slab(geometry.points, thickness_m=1., edge_profiles=normalized).checked()
    for ring, _, _ in bands(slab, factor):
        validate_holes(ring, geometry.holes if holes is None else holes)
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


def support_bands(roof, factor, depth_m):
    """Plan rings and metric depths below the upper face."""
    if not active(roof):
        outline = roof.geometry.points if roof.peto is not None or roof.support_known else roof.geometry.eaves
        return ((outline,depth_m,0.),)
    slab = support_slab(roof, 1.)
    return tuple((ring,lo*depth_m,hi*depth_m) for ring,lo,hi in bands(slab,factor))


def draw_support(drawing, roof, factor, base, depth, holes=(), *, units=1.):
    """Output-space dimensions; metric setbacks independent of drawing units."""
    from .isometric import _prism
    from .roofs import _contains
    def scaled(ring): return tuple((x*factor,y*factor) for x,y in ring)
    from .selected_roof_holes import support_holes
    holes=support_holes(roof,holes)
    for ring,lo,hi in support_bands(roof,factor*units,depth*units):
        voids = holes
        if active(roof):
            # The saved roof holes were checked against every band. Other
            # level openings may lie outside this particular roof footprint.
            voids = tuple(h for h in holes if all(_contains(ring,p,1e-7/(factor*units)) for p in h))
        _prism(drawing,scaled(ring),base-lo/units,base-hi/units,tuple(map(scaled,voids)))
