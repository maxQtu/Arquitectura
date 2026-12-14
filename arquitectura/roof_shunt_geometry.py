# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the exposed faces and contact edges of shunts penetrating a roof."""
from .axis_walls import _corner_miter_polygons
from .roof_openings import cuts
from .roofs import _at, _contains, _edges as edges, _sub
from .special_walls import is_shunt, shunt_levels

EPS = 1e-7


def lerp(a,b,t):
    return _at(a,_sub(b,a),t)


def exposed_span(left, right, low, high, top):
    """Trim a span to the part of the shaft above the two roof elevations."""
    if min(low,high)>=top-EPS:
        return None
    if low>top:
        left,low=left+(right-left)*(low-top)/(low-high),top
    elif high>top:
        right,high=left+(right-left)*(top-low)/(high-low),top
    return left,right,low,high


def project_shunts(drawing,source,factor,base,holes,*,roof_depth=0.,metres_per_unit=1.):
    roof=source.roof.geometry
    pitched=source.roof.peto is None
    from .selected_roof_holes import roof_holes as own_holes
    roof_holes=own_holes(source.roof,holes) if pitched else ()
    rings=tuple(face.points for face in roof.faces)+roof_holes if pitched else ()
    eps=roof.epsilon*8 if pitched else EPS
    footprints=_corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',EPS))

    def point(p,z):
        return p[0]*factor,p[1]*factor,z

    for wall,polygon in zip(source.walls,footprints):
        if not is_shunt(wall) or wall.height_m is None:
            continue
        top=base+wall.height_m/metres_per_unit
        levels=shunt_levels(wall,base,top,metres_per_unit)
        drawing.surface(tuple(point(p,top) for p in polygon))
        for a,b in edges(tuple(polygon)):
            stations=cuts(a,b,rings,eps)
            for left,right in zip(stations,stations[1:]):
                mid=lerp(a,b,(left+right)/2)
                on_roof=(pitched and _contains(roof.eaves,mid,eps)
                         and not any(_contains(ring,mid,eps,strict=True) for ring in roof_holes))
                p,q=lerp(a,b,left),lerp(a,b,right)
                finish=roof_depth
                if on_roof and roof.mixed is not None:
                    from .mixed_roof import finish_depth
                    face=next((f for f in roof.faces if _contains(f.points,mid,eps)),None)
                    if face is not None:finish=finish_depth(roof,face)/metres_per_unit
                z,Z=(base+roof.height_at(p)*factor+finish,
                     base+roof.height_at(q)*factor+finish) if on_roof else (base,base)
                visible=exposed_span(left,right,z,Z,top)
                if not visible:
                    continue
                u,v,low,high=visible
                start,end=lerp(a,b,u),lerp(a,b,v)
                bottom_left,bottom_right=point(start,low),point(end,high)
                top_left,top_right=point(start,top),point(end,top)
                drawing.surface((bottom_left,bottom_right,top_right,top_left))
                drawing.line(top_left,top_right)
                if on_roof:
                    drawing.line(bottom_left,bottom_right)
                if u<=EPS:
                    drawing.line(bottom_left,top_left)
                if v>=1.-EPS:
                    drawing.line(bottom_right,top_right)
                for height in levels:
                    run=exposed_span(u,v,low,high,height)
                    if run:
                        x,X,_,_=run
                        drawing.line(point(lerp(a,b,x),height),point(lerp(a,b,X),height))
