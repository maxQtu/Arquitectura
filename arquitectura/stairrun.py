# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable straight stair flights, with exact tread spacing."""
from __future__ import annotations
import math
from .building_defaults import DEFAULT_FLIGHT_RISE_M, DEFAULT_STAIR_THICKNESS_M
from core.commands import Command
from ezdxf.entities import Line

LAYER = 'ARQ-ESCALERAS'
COLOR = 153
MAX_STEPS = 1000


def arrowhead(tip, left, right):
    return (tip,left),(left,right),(right,tip)


def stair_geometry(start, end, width, tread, alignment=0):
    x, y = map(float, start[:2]); ex, ey = map(float, end[:2])
    width, tread = float(width), float(tread)
    if not all(map(math.isfinite, (x,y,ex,ey,width,tread))) or min(width,tread) <= 0:
        raise ValueError('Dimensiones o coordenadas no válidas.')
    dx, dy = ex-x, ey-y
    distance = math.hypot(dx,dy)
    ratio = distance/tread
    if not math.isfinite(ratio) or ratio >= MAX_STEPS+1:
        raise ValueError('Máximo de 1000 peldaños por tramo.')
    n = math.floor(ratio + 1e-9)
    if n < 1:
        raise ValueError('El tramo debe contener al menos un peldaño completo.')
    ux,uy = dx/distance,dy/distance
    length = n*tread
    half = width/2
    if alignment not in (-1, 0, 1):
        raise ValueError("Alineación no válida.")
    offset = alignment * half
    def p(a,b):
        b += offset
        return (x+ux*a-uy*b,y+uy*a+ux*b)
    lines = [(p(0,b),p(length,b),COLOR) for b in (-half,half)]
    lines.append((p(0,-half),p(0,half),COLOR))
    lines.extend((p(i*tread,-half),p(i*tread,half),COLOR) for i in range(1,n+1))
    back = length-min(width*.20,tread*.8)
    head = min(width*.15,(length-back)*.75)
    tip,left,right=p(length,0),p(back,-head),p(back,head)
    lines.extend((a,b,1) for a,b in ((p(0,0),tip),*arrowhead(tip,left,right)))
    if any(a==b or not all(map(math.isfinite,a+b)) for a,b,c in lines):
        raise ValueError('Dimensiones demasiado pequeñas para las coordenadas del dibujo.')
    return n, tuple(lines)


class AddStairRun(Command):
    name = 'Escalera tramo'
    needs_regen = True

    def __init__(self, document, start, end, width, tread, alignment=0, *, as_block=False, thickness_m=DEFAULT_STAIR_THICKNESS_M, rise_m=DEFAULT_FLIGHT_RISE_M, railing_side="none", railing_height_m=1., handrail_side="none", railing_kind="tipo"):
        if getattr(document,'edit_block',None) is not None or getattr(document,'active_layout',None) is not None:
            raise ValueError('Dibuja la escalera en espacio Modelo.')
        self.drawing = document.doc
        intervals, segments = stair_geometry(start,end,width,tread,alignment)
        self.count = intervals + 1
        self._init_segments(segments, document, start, as_block, (intervals,), width, tread, thickness_m, rise_m, railing_side, railing_height_m, handrail_side, railing_kind)

    def _init_segments(self, segments, document, start, as_block=False, counts=(), width=0., tread=0., thickness_m=DEFAULT_STAIR_THICKNESS_M, rise_m=DEFAULT_FLIGHT_RISE_M, railing_side="none", railing_height_m=1., handrail_side="none", railing_kind="tipo"):
        self._block_command = None
        if as_block:
            from .plan_blocks import AddPlanBlock
            origin=tuple(map(float,start[:2]))
            def local(p): return (p[0]-origin[0],p[1]-origin[1])
            from .stair_railings import plan_accessories
            from .annotations import unit_factor
            accessories=plan_accessories(segments,width,unit_factor(document),railing_side,handrail_side)
            lines=((local(a),local(b),{'layer':'0','color':c,'linetype':'BYBLOCK'}) for a,b,c in tuple(segments)+accessories)
            from .intelligent_stairs import APPID, tags
            self._block_command=AddPlanBlock(document,name=self.name,prefix='ARQ_ESCALERA_',layer=LAYER,color=COLOR,origin=origin,lines=lines,appid=APPID,tags=tags(segments,origin,counts,width,tread,thickness_m,rise_m,railing_side,railing_height_m,handrail_side,railing_kind))
            self.entities=self._block_command.entities
            self.touches_blocks=True; self.applied=False; self.space(document)
            return
        self.entities = tuple(Line.new(dxfattribs={'start':a,'end':b,'layer':LAYER,'color':c}) for a,b,c in segments)
        self.space(document)
        self.applied = False

    def do(self, document):
        if self._block_command is not None:
            self._block_command.do(document); self.applied=True; self.removed_handles=[]; return
        if document.doc is not self.drawing or self.applied:
            raise ValueError('Operación de escalera no válida.')
        layers = self.drawing.layers
        self.created = LAYER not in layers
        if not self.created and layers.get(LAYER).is_locked():
            raise ValueError('La capa ARQ-ESCALERAS está bloqueada.')
        space = self.space(document)
        placed = []
        try:
            if self.created:
                layers.add(LAYER,color=COLOR)
            for e in self.entities:
                placed.append(e)
                space.add_entity(e)
        except Exception:
            for e in reversed(placed):
                if e.dxf.get('owner') == space.block_record_handle:
                    space.unlink_entity(e)
            if self.created and LAYER in layers:
                layers.remove(LAYER)
            raise
        self.applied = True
        self.removed_handles = []
        document.dirty = True

    def undo(self, document):
        if self._block_command is not None:
            self._block_command.undo(document); self.applied=False; self.removed_handles=self._block_command.removed_handles; return
        if not self.applied:
            return
        space = self.space(document)
        self.removed_handles = [e.dxf.handle for e in self.entities]
        for e in reversed(self.entities):
            space.unlink_entity(e)
        if self.created and LAYER in self.drawing.layers and self.drawing.header.get('$CLAYER','0') != LAYER:
            if not any(e.dxf.get('layer','0') == LAYER for b in self.drawing.blocks for e in b):
                self.drawing.layers.remove(LAYER)
        self.applied = False
        document.dirty = True
