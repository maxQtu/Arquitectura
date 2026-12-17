# SPDX-License-Identifier: GPL-3.0-or-later
"""Metric profiles for catalogue carpentry cut by an automatic section."""
from functools import lru_cache
from pathlib import Path

import ezdxf

from .intelligent_stairs import add, dot, mul, sub, unit
from .elevation_carpentry import HINGED_DOUBLE, HINGED_SINGLE
from .carpentry_models import MONTANTE_M, WINDOW_STYLE


GARAGE_DXF = Path(__file__).parent / 'section_blocks' / 'CARP-SEC_PE-COCHERA.dxf'
TEMPLATE_HEAD = 2.50
# The bundled profile uses x=0 at the interior face of the wall. The jamb and
# the closed leaf are recessed into the opening. The guide starts at the face.
# The reference has only vertical strokes below this level. Stretch those
# strokes to suit the opening and move the curved guide and drum together.
GUIDE_START = 1.70


@lru_cache(maxsize=1)
def _garage_profile():
    drawing = ezdxf.readfile(GARAGE_DXF)
    lines = []
    for entity in drawing.modelspace():
        if entity.dxftype() == 'LINE':
            points = (entity.dxf.start, entity.dxf.end)
        elif entity.dxftype() == 'CIRCLE':
            points = tuple(entity.flattening(.0002))
        else:
            raise ValueError('Entidad no compatible en la sección de puerta de cochera.')
        lines.extend(((a.x, a.y), (b.x, b.y)) for a, b in zip(points, points[1:]))
    return tuple(lines)


def garage_section(cut, wall, side, factor, low, head, span):
    """Align the guide at the interior wall face and recess the closed leaf."""
    u = unit(wall.start, wall.end)
    normal = (-u[1], u[0])
    crossing = dot(cut.u, normal)
    shift = head - low - TEMPLATE_HEAD
    lower_height = GUIDE_START + shift
    if abs(crossing) <= 1e-7 or lower_height <= 1e-7:
        return None
    try:
        lines = _garage_profile()
    except (OSError, ValueError, ezdxf.DXFError):
        return None

    face = add(wall.start, mul(normal, side * wall.thickness / 2.))
    origin = dot(sub(mul(face, factor), cut.a), normal) / crossing
    depth_factor = -side / crossing
    def transform(point):
        x, z = point
        height = z * lower_height / GUIDE_START if z < GUIDE_START else z + shift
        return origin + x * depth_factor, low + height

    return list(_clip_span(((transform(a), transform(b)) for a, b in lines), span))


def _clip_span(lines, span):
    left, right = span
    for a, b in lines:
        dx = b[0] - a[0]
        if abs(dx) <= 1e-9:
            if left-1e-7 <= a[0] <= right+1e-7:
                x = max(left,min(right,a[0]))
                yield (x,a[1]), (x,b[1])
            continue
        near, far = sorted(((left - a[0]) / dx, (right - a[0]) / dx))
        start, end = max(0., near), min(1., far)
        if end > start:
            direction = sub(b, a)
            yield add(a, mul(direction, start)), add(a, mul(direction, end))


def hinged_door_section(cut, wall, station, info, factor, low, head, span):
    """Section through a closed leaf, with the rebate at its opening face."""
    style = info.get('door_style')
    if style not in HINGED_SINGLE + HINGED_DOUBLE:
        return None
    axis = unit(wall.start, wall.end)
    normal = (-axis[1], axis[0])
    crossing = dot(cut.u, normal)
    if abs(crossing) <= 1e-7:
        return None

    side = info['side']
    thickness = wall.thickness*factor
    face = side*thickness/2
    leaf_depth = min(thickness, (info['leaf_thickness'] or info['width']*.04/.95)*factor)
    frame = (info['frame_width'] or info['width']*.06/.95)*factor
    frame_depth = min(thickness, leaf_depth+frame)
    rebate = face-side*frame_depth
    back = face-side*leaf_depth
    head_base = head-min(frame,(head-low)/4)
    offset = dot(sub(mul(wall.start,factor),cut.a),normal)
    bottom = low

    if style == 'entrance_fixed':
        at_face = (offset+face)/crossing
        center = (wall.start[0]+(wall.end[0]-wall.start[0])*station,
                  wall.start[1]+(wall.end[1]-wall.start[1])*station)
        across = dot(sub(add(cut.a,mul(cut.u,at_face)),mul(center,factor)),axis)
        width = info['width']*factor
        from_hinge = width/2 + (across if info['handing']=='left' else -across)
        if from_hinge >= frame+.65*width:
            # The fixed sidelight is recessed into the frame and has a sill.
            bottom += min(frame,(head-low)/4)
            face,back = (face+back)/2+side*.004, (face+back)/2-side*.004

    profile = (
        ((face,head),(rebate,head)),
        ((rebate,head),(rebate,head_base)),
        ((rebate,head_base),(face,head_base)),
        ((face,head_base),(face,bottom)),
        ((face,bottom),(back,bottom)),
        ((back,bottom),(back,head_base)),
    )
    def project(point):
        depth,z = point
        return ((offset+depth)/crossing,z)
    return list(_clip_span(((project(a),project(b)) for a,b in profile),span))


def window_section(cut, wall, info, factor, low, head, span):
    """Draw head, sill and glazing at the mounting face set on the plan."""
    style = info['window_style']
    sliding = style.startswith('sliding_')
    fixed = style == 'storefront'
    if not (sliding or fixed or style.startswith('casement_')):
        return None
    u = unit(wall.start, wall.end)
    normal = (-u[1], u[0])
    crossing = dot(cut.u, normal)
    if abs(crossing) <= 1e-7:
        return None

    thickness = wall.thickness * factor
    depth = info['frame_depth']
    depth = depth * factor if depth is not None else (.10 if sliding else .05)
    # The abatible has a stepped rebate. Its head and sill reach beyond the
    # glazing line, while the straight profiles have a continuous back edge.
    frame_depth = min(thickness, depth if sliding or fixed else 2 * depth)
    side = info['side']
    wall_left, wall_right = -thickness/2, thickness/2
    outer = side * thickness/2 if side else frame_depth/2
    inner = outer - (side or 1) * frame_depth
    glazing = (outer + inner)/2
    offset = dot(sub(mul(wall.start, factor), cut.a), normal)

    adjustment = min(1., (head - low)/.20)
    sill = low + .04 * adjustment
    upper = head - .04 * adjustment
    lower = sill + .06 * adjustment
    shape = [
        ((wall_left, low), (wall_left, head)),
        ((wall_right, low), (wall_right, head)),
        ((wall_left, low), (wall_right, low)),
        ((wall_left, sill), (wall_right, sill)),
        ((outer, head), (inner, head)),
        ((outer, upper), (inner, upper)),
        ((outer, lower), (inner, lower)),
    ]
    if side == 0:
        shape.append(((outer, sill), (outer, head)))
    if sliding or fixed:
        shape.append(((inner, sill), (inner, head)))
    else:
        shape.extend((((inner, upper), (inner, head)), ((inner, sill), (inner, lower))))
    if not fixed:
        shape.append(((glazing, lower), (glazing, upper)))
    if info.get('shutter'):
        # Roller shutter box above the head, on the inner face.
        from .window_shutters import HEIGHT_M as SHUTTER_H
        box_top=head+SHUTTER_H*factor
        box_inner=inner-(side or 1)*min(thickness,.25*factor)
        shape.extend([((inner,head),(inner,box_top)),((inner,box_top),(box_inner,box_top)),
                      ((box_inner,box_top),(box_inner,head)),((box_inner,head),(inner,head))])
    if style==WINDOW_STYLE and not info.get('side_window') and lower<low+MONTANTE_M<upper:
        for z in (low+MONTANTE_M-.02,low+MONTANTE_M+.02):
            shape.append(((outer,z),(inner,z)))

    def project(point):
        x, z = point
        return (offset + x)/crossing, z

    return list(_clip_span(((project(a), project(b)) for a, b in shape), span))
