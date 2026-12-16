# SPDX-License-Identifier: GPL-3.0-or-later
"""Place visible carpentry codes around the embedded plan geometry."""
from ezdxf import bbox, disassemble
from core.select import _seg_intersects_rect

from .axis_scene_dxf import projection_opening_id, read_scene
from .axis_walls import CurvedAxisWall
from .linework import is_line_opening
from .roomdetect import _visible
from .roofs import _contains


def _rectangle(points):
    x,y=zip(*points)
    return min(x),min(y),max(x),max(y)


def _touches(a,b):
    return a[0]<=b[2] and b[0]<=a[2] and a[1]<=b[3] and b[1]<=a[3]


def _shift(bounds,point,margin=0.):
    x,y=point
    return bounds[0]+x-margin,bounds[1]+y-margin,bounds[2]+x+margin,bounds[3]+y+margin


def _corners(bounds):
    x,y,X,Y=bounds
    return (x,y),(X,y),(X,Y),(x,Y)


def _wall_touches(rectangle,wall):
    bounds,ring,edges=wall
    if not _touches(rectangle,bounds):
        return False
    return (any(_seg_intersects_rect(edge,*rectangle) for edge in edges)
            or any(_contains(ring,point,1e-8) for point in _corners(rectangle)))


def _obstacles(block,source,matrix,height):
    boxes=[];segments=[];walls=[];openings={}
    def transform(point):return tuple(matrix.transform((*point,0.)))[:2]
    for wall in read_scene(source.doc).walls:
        layer=source.doc.layers.get(wall.layer) if wall.layer in source.doc.layers else None
        if layer is not None and (layer.is_off() or layer.is_frozen()):
            continue
        footprint=wall.polygon() if isinstance(wall,CurvedAxisWall) else wall.quad()
        ring=tuple(map(transform,footprint))
        walls.append((_rectangle(ring),ring,tuple((*a,*b) for a,b in zip(ring,(*ring[1:],ring[0])))))
    for insert in source.doc.modelspace().query('INSERT'):
        if _visible(source.doc,insert) and is_line_opening(insert):
            envelope=bbox.extents((insert,))
            if envelope.has_data:
                flat=(envelope.extmin.x,envelope.extmin.y,envelope.extmax.x,envelope.extmax.y)
                boxes.append(_rectangle(tuple(map(transform,_corners(flat)))))
    for line in source.doc.modelspace().query('LINE'):
        opening=projection_opening_id(line)
        if opening and _visible(source.doc,line):
            openings.setdefault(opening,[]).extend(transform(tuple(p)[:2])
                                                   for p in (line.dxf.start,line.dxf.end))
    for entity in disassemble.recursive_decompose(block):
        if not _visible(block.doc,entity):
            continue
        kind=entity.dxftype()
        if kind in ('LINE','ARC','CIRCLE','ELLIPSE','SPLINE','LWPOLYLINE','POLYLINE'):
            primitive=disassemble.make_primitive(entity,max_flattening_distance=.025*height)
            points=tuple((p.x,p.y) for p in primitive.vertices())
            segments.extend((*a,*b) for a,b in zip(points,points[1:]))
        elif kind in ('TEXT','MTEXT','ATTRIB','SOLID','TRACE'):
            bounds=bbox.extents((entity,))
            if bounds.has_data:boxes.append((bounds.extmin.x,bounds.extmin.y,bounds.extmax.x,bounds.extmax.y))
    boxes.extend(_rectangle(points) for points in openings.values())
    return boxes,segments,walls


def _nearby(anchor,bounds,height):
    x,y=anchor
    directions=((0,1),(0,-1),(1,0),(-1,0),(1,1),(-1,1),(1,-1),(-1,-1))
    center_x=(bounds[0]+bounds[2])*.5;center_y=(bounds[1]+bounds[3])*.5
    for step in range(6):
        horizontal=(bounds[2]-bounds[0])*.5+height*(.45+step*.8)
        vertical=(bounds[3]-bounds[1])*.5+height*(.45+step*.8)
        for dx,dy in directions:
            yield x+dx*horizontal-center_x,y+dy*vertical-center_y


def add_plan_codes(block,source,matrix,codes,positions,*,height,style,layer):
    """Keep a clear moved position, otherwise search near the host opening."""
    plan_bounds=bbox.extents(block)
    boxes,segments,walls=_obstacles(block,source,matrix,height)
    margin=height*.24
    margin_x=plan_bounds.extmax.x+2*height if plan_bounds.has_data else 0.
    margin_y=plan_bounds.extmax.y if plan_bounds.has_data else 0.
    def is_clear(candidate):
        return (not any(_touches(candidate,box) for box in boxes)
                and not any(_seg_intersects_rect(line,*candidate) for line in segments)
                and not any(_wall_touches(candidate,wall) for wall in walls))
    for anchor,caption,key in codes:
        text=block.add_mtext(caption,dxfattribs={'char_height':height,'style':style,'layer':layer,'color':1})
        extent=bbox.extents((text,))
        bounds=(extent.extmin.x,extent.extmin.y,extent.extmax.x,extent.extmax.y)
        preferred=positions.get(key)
        if preferred is not None and is_clear(_shift(bounds,preferred,margin)):
            point=preferred
        else:
            point=next((p for p in _nearby(anchor,bounds,height) if is_clear(_shift(bounds,p,margin))),None)
        if point is None:
            while True:
                point=margin_x-bounds[0],margin_y-bounds[3]
                margin_y-=max(height,bounds[3]-bounds[1])+3*margin
                if is_clear(_shift(bounds,point,margin)):break
            left,bottom,_,top=_shift(bounds,point)
            block.add_line(anchor,(left-margin,(bottom+top)/2),dxfattribs={'layer':layer,'color':1,'lineweight':9})
        text.dxf.insert=point
        boxes.append(_shift(bounds,point,margin))
