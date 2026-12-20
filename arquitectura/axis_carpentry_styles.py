# SPDX-License-Identifier: GPL-3.0-or-later
"""Project existing carpentry strokes on persistent straight wall axes.

The style is an authoritative command key; symbol geometry is generated afresh.
Legacy tools and their face-cutting commands are not modified.
"""
from __future__ import annotations
import math
from .carpentry_catalog import INFO, is_corner
from .carpentry_models import CARPENTRY_ACI, DOORS as EXTERIOR_DOORS, SIDE_WINDOWS, DOOR_LEAF_M, DOOR_MODULE_M, WINDOW, WINDOW_STYLE
from .carpentry_models import VANO_COMMAND, VANO_STYLE
from . import doorstyles

_DOORS = {
 'ARCHDOORENTRANCE': 'entrance', 'ARCHDOORENTRANCEFIXED': 'entrance_fixed',
 'ARCHDOOR': 'interior', 'ARCHDOORDOUBLE': 'interior_double',
 'ARCHDOORGLAZED': 'interior_glazed', 'ARCHDOORDOUBLEGLAZED': 'interior_double_glazed',
 'ARCHDOORGARAGE': 'garage_sectional', doorstyles.WICKET_COMMAND: doorstyles.WICKET_STYLE,
 'ARCHDOORSLIDING': 'sliding_interior',
 'ARCHDOORSLIDINGDOUBLE': 'sliding_interior_double',
 'ARCHDOORWARDROBE': 'sliding_wardrobe',
 'ARCHDOOREXTERIORSLIDING': 'sliding_exterior', 'ARCHDOORELEVATOR': 'elevator',
 'ARCHDOORSWINGGLASS': 'swing_glass',
 **EXTERIOR_DOORS,
}
_WINDOWS = {
 'ARCHWINDOW': 'casement_single', 'ARCHWINDOWDOUBLE': 'casement_double',
 'ARCHWINDOWSLIDING': 'sliding_double', 'ARCHWINDOWFLOORSINGLE': 'casement_floor_single',
 'ARCHWINDOWFLOOR': 'sliding_floor', 'ARCHWINDOWFLOORTRIPLE': 'sliding_floor_triple',
 'ARCHWINDOWFLOORCASEMENT': 'casement_floor', 'ARCHWINDOWSTOREFRONT': 'storefront',
 WINDOW:WINDOW_STYLE, VANO_COMMAND:VANO_STYLE,
}

def supported_types():
    return tuple(item for item in INFO.values() if item[0] in _DOORS or item[0] in _WINDOWS)

def validate_catalog_style(kind, command):
    expected = _DOORS if kind == 'door' else _WINDOWS if kind == 'window' else {}
    if command not in expected:
        if is_corner(command):
            raise ValueError('Carpinteria de esquina: requiere asociar dos ejes; no se permite insertar como hueco recto')
        raise ValueError('Tipo de carpinteria no soportado por el motor de ejes')

class _Capture:
    def __init__(self):
        self.segments=[]
        self.strokes=[]
    def add_line(self,a,b,**kwargs):
        start,end=tuple(a[:2]),tuple(b[:2])
        self.segments.append((start,end))
        self.strokes.append((start,end,dict(kwargs.get('dxfattribs') or {})))
        return None
    def add_lwpolyline(self, points, close=False, **kwargs):
        pts=[tuple(p[:2]) for p in points]
        for a,b in zip(pts,pts[1:]): self.add_line(a,b,**kwargs)
        if close and len(pts)>2: self.add_line(pts[-1],pts[0],**kwargs)
        return None
    def add_arc(self, center, radius, start_angle, end_angle, **kwargs):
        sweep=(end_angle-start_angle)%360 or 360
        steps=max(3,math.ceil(sweep/7.5))
        pts=[(center[0]+radius*math.cos(math.radians(start_angle+sweep*i/steps)),
              center[1]+radius*math.sin(math.radians(start_angle+sweep*i/steps)))
             for i in range(steps+1)]
        for a,b in zip(pts,pts[1:]): self.add_line(a,b,**kwargs)
        return None

def catalog_strokes(opening, thickness, *, metres_per_unit=1.0):
    """Local symbol LINEs with per-stroke DXF style for faithful regeneration.

    Wall layer/colour always remain with the owning wall. Only a window's
    designated dashed sill supplies a linetype override; other strokes
    inherit their previous wall representation.
    """
    if getattr(opening,'custom_model',''):
        from .custom_carpentry import plan_strokes
        return plan_strokes(opening,thickness)
    command=opening.catalog_command
    validate_catalog_style(opening.kind,command)
    width=opening.width
    # Historical axis openings without explicit catalogue dimensions use the
    # catalogue profile (nominal 6 cm jamb, 4 cm leaf for 95 cm interior door).
    # Wall thickness must never scale frame and leaf profiles.
    reference_windows=('ARCHWINDOW','ARCHWINDOWDOUBLE','ARCHWINDOWSLIDING',
                       'ARCHWINDOWFLOORSINGLE','ARCHWINDOWFLOORCASEMENT','ARCHWINDOWFLOOR',WINDOW)
    if opening.frame_width is not None:
        frame=opening.frame_width
    elif _DOORS.get(command) in SIDE_WINDOWS:
        frame=(DOOR_MODULE_M-DOOR_LEAF_M)/2/metres_per_unit
    elif opening.kind=='door':
        frame=width*(.06/.95)
    elif command in reference_windows:
        frame=width*(.05/1.20)
    else:
        frame=min(thickness*.18,width*.035)
    leaf_thickness=(opening.leaf_thickness if opening.leaf_thickness is not None
                    else width*(.04/.95))
    frame_depth=(opening.frame_depth if opening.frame_depth is not None
                 else (min(width*((.10 if command in ('ARCHWINDOWSLIDING','ARCHWINDOWFLOOR',WINDOW) else .05)/1.20),thickness)
                       if command in reference_windows else min(thickness*.3,thickness)))
    if command == VANO_COMMAND:
        frame = frame_depth = None  # The wall provides the full-depth jambs.
    block=_Capture()
    if opening.kind == 'door':
        style=_DOORS[command]
        # Keep every nominal dimension relative to the host wall and opening;
        # this makes the projection valid for metre/cm/mm drawing units.
        data={'width':width, 'thickness':thickness, 'door_style':style,
              'frame_width':frame,'leaf_thickness':leaf_thickness,
              'hinge':opening.handing,'side':opening.side or 1,
              'projection':min(width*.9, 2.4/metres_per_unit) if style in doorstyles.GARAGE_STYLES else width*.9,
              'leaf_width':DOOR_LEAF_M/metres_per_unit if style in SIDE_WINDOWS else width*.65}
        if style == 'sliding_wardrobe':
            data.update(wardrobe_style_version=3,wardrobe_leaf_min=width*.15,
                        wardrobe_leaf_max=width*.9)
        doorstyles.draw(block,data)
    else:
        from . import windowstyles
        windowstyles.draw(block, {'width':width,'thickness':thickness,
             'window_style':_WINDOWS[command], 'side':opening.side,
             'frame_width':frame,'frame_depth':frame_depth},
             mirrored=opening.handing=='right')
    strokes=[]
    for start,end,attribs in block.strokes:
        if math.dist(start,end)<=1e-10:
            continue
        # Keep only the symbol's deliberate aperture dashes. Window sills,
        # door swings and sliding/sectional guides all use this resource;
        # solid frames continue inheriting the owning wall's attributes.
        style={}
        if attribs.get('linetype') == 'ARQ-APERTURA':
            style={'linetype':'ARQ-APERTURA',
                   'ltscale':float(attribs.get('ltscale',1.0))}
        if attribs.get('color') == CARPENTRY_ACI or command == VANO_COMMAND:
            style['color'] = attribs['color']
        if opening.kind == "window" and opening.side == 0 and getattr(opening, "centered_reflected", False):
            start, end = (start[0], -start[1]), (end[0], -end[1])
        strokes.append((start,end,style))
    return tuple(strokes)


def catalog_segments(opening, thickness):
    """Compatibility: return plain geometry to existing preview/edit callers."""
    return tuple((a,b) for a,b,_ in catalog_strokes(opening,thickness))
