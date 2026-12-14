# SPDX-License-Identifier: GPL-3.0-or-later
"""Use the canvas glyph bounds for native text picking and highlights."""
from contextvars import ContextVar
from functools import wraps
import math

import numpy as np

from core.select import GeometryIndex
from core.ucs import Ucs


_TEXT_TYPES = frozenset(("TEXT","MTEXT","ATTDEF","ATTRIB"))
_batch = ContextVar("arch_selection_text_batch",default=None)


def _batch_measurements(method):
    @wraps(method)
    def measure(index,*args,**kwargs):
        from core.commands import _REACTORS

        # A host may start the background pick index before notifying the
        # plugin of the drawing. Activation is already recorded here.
        document = index.document
        active = getattr(document,"_arq_block_pick_active",None)
        enabled = active() if callable(active) else any(owner == "arquitectura" for _,owner,_ in _REACTORS)
        token = _batch.set(_Measurements(document) if enabled and hasattr(document,"doc") else None)
        try:
            return method(index,*args,**kwargs)
        finally:
            _batch.reset(token)
    return measure


class _Measurements:
    def __init__(self,document):
        self.document = document
        self.space = document.current_space()
        self.context = None
        self.last = (None,None)

    def box(self,entity):
        if self.last[0] is not entity:
            self.last = (entity,self._measure(entity))
        return self.last[1]

    def _measure(self,entity):
        document = self.document
        # Virtual dimension and block labels belong to their parent pick
        # geometry. The separate text box is for directly selectable entities.
        if (entity.doc is not document.doc or not entity.dxf.get("handle")
                or entity.dxf.get("owner") != self.space.block_record_handle):
            return None
        from render.backend import TolerantRenderContext
        from .textalign import _measure

        try:
            if self.context is None:
                context = TolerantRenderContext(document.doc)
                context.set_current_layout(self.space)
                self.context = context
            angle = entity.get_rotation() if entity.dxftype() == "MTEXT" else entity.dxf.get("rotation",0.)
            if math.isfinite(angle) and abs(math.remainder(angle,90.)) > 1e-6:
                axis = Ucs(angle=math.radians(angle))
            else:
                axis = Ucs()
            (x0,y0,x1,y1),_ = _measure(document,entity,axis,self.space,self.context,validate=False)
            if x1 <= x0 or y1 <= y0:
                return None
            if axis.is_world:
                return (x0,y0,x1,y1),None
            corners = np.asarray([axis.to_world(x,y) for x,y in
                                  ((x0,y0),(x1,y0),(x1,y1),(x0,y1))])
            lower,upper = corners.min(axis=0),corners.max(axis=0)
            return (*lower,*upper),corners
        except (ValueError,TypeError,ArithmeticError,AttributeError,RuntimeError,KeyError,OSError):
            return None


def _text_box(entity):
    batch = _batch.get()
    if batch is not None and entity.dxftype() in _TEXT_TYPES:
        return batch.box(entity)
    return None


def install_text_selection():
    if getattr(GeometryIndex,"_arq_text_selection",False):
        return
    original_extents = GeometryIndex._text_extents
    original_quad = GeometryIndex._text_quad

    def extents(entity):
        box = _text_box(entity)
        return box[0] if box is not None else original_extents(entity)

    def quad(entity):
        box = _text_box(entity)
        return box[1] if box is not None else original_quad(entity)

    GeometryIndex._text_extents = staticmethod(extents)
    GeometryIndex._text_quad = staticmethod(quad)
    GeometryIndex._build = _batch_measurements(GeometryIndex._build)
    GeometryIndex.add_entities = _batch_measurements(GeometryIndex.add_entities)
    GeometryIndex._arq_text_selection = True
