# SPDX-License-Identifier: GPL-3.0-or-later
"""On-demand fine roof lines and parapet contacts for automatic projections."""
from .roof_tiles import enabled,strokes,visible
from .roof_rims import wall_faces
from .level_roofs import placement,opaque_levels
from .peto_contacts import add_contacts


def details(document,drawing,sources,uf,depths,datum=0.,*,holes_by_level=None,
            placement_sources=None,seams_out=None,flush_slabs=False):
    has_petos=any(r.kind=='peto' for s in sources for r in s.railings)
    has_tiles=any(enabled(r) for s in sources for r in ((s.roof,) if s.roof is not None else ())+s.roofs)
    has_roofs=any(s.roof is not None or s.roofs for s in sources)
    flush_slabs=flush_slabs and seams_out is not None and any(s.slabs for s in sources)
    if not (has_petos or has_tiles or flush_slabs or (has_roofs and seams_out is not None)):return (),()
    placement_sources=sources if placement_sources is None else placement_sources
    drawing.capture_contacts=has_petos
    opaque_levels(drawing,sources,uf,depths,datum,holes_by_level=holes_by_level,
                  view_details=True,detail_document=document,placement_sources=placement_sources,flush_slabs=flush_slabs)
    add_contacts(drawing)
    if seams_out is not None:
        from .flush_junctions import projected_seams
        seams_out.extend(projected_seams(drawing))
    contacts=drawing.visible() if has_petos else ()
    tiles=[]
    if has_tiles:
        for i,(s,depth) in enumerate(zip(sources,depths)):
            from .independent_views import base_for,is_placed,lower_for_roof
            f=s.factor*uf;base=base_for(s,datum,depth)
            for r in ((s.roof,) if s.roof is not None else ())+s.roofs:
                if not enabled(r):continue
                if r is s.roof:
                    previous=lower_for_roof(sources,i,r,base,depth) if is_placed(s) else (sources[i-1] if i else None)
                    walls=wall_faces(previous,previous.factor/s.factor) if previous is not None else ()
                    tiles.extend(strokes(r,f,base,wall_edges=walls,holes=() if holes_by_level is None else holes_by_level[i]))
                else:
                    pos=placement(placement_sources,i,r,base,depth)
                    walls=wall_faces(pos.support,pos.support.factor/s.factor) if pos.support is not None else ()
                    tiles.extend(strokes(r,f,pos.base,wall_edges=walls))
            datum=base+s.height_m
    return contacts,visible(drawing,tiles) if tiles else ()
