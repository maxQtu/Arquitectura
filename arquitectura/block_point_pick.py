# SPDX-License-Identifier: GPL-3.0-or-later
"""Refine boxed INSERT candidates with their visible selection geometry."""
from collections import OrderedDict
from functools import wraps
from types import SimpleNamespace
from weakref import ref

import numpy as np
from ezdxf.entities.attrib import copy_attrib_as_text

from core import xrefs
from core.attributes import attmode, attribute_visible
from core.select import GeometryIndex, _seg_intersects_rect
from .roomdetect import _visible

CACHE_LIMIT = 12


def _visible_in_block(drawing, entity):
    # Layer 0 inherits the visibility of the enclosing INSERT, already
    # checked by its caller. Named component layers retain their own state.
    if entity.dxf.layer=='0':
        return entity.is_alive and not entity.dxf.get('invisible',0)
    return _visible(drawing,entity)


def _visible_children(insert, drawing, stack, attribute_mode):
    name = insert.dxf.name.casefold()
    if name in stack:
        return
    stack = stack | {name}
    copies = insert.multi_insert() if insert.mcount>1 else (insert,)
    for copy in copies:
        for attrib in copy.attribs:
            if attribute_visible(attrib,attribute_mode) and _visible_in_block(drawing,attrib):
                yield attrib.copy()
        block = copy.block()
        if block is not None:
            for definition in block.attdefs():
                if definition.is_const and _visible_in_block(drawing,definition):
                    yield copy_attrib_as_text(definition).transform(copy.matrix44())
        for child in copy.virtual_entities():
            if not _visible_in_block(drawing,child):
                continue
            if child.dxftype()=='INSERT' and not xrefs.is_xref_insert(child):
                yield from _visible_children(child,drawing,stack,attribute_mode)
            else:
                yield child


def _detail_index(insert, drawing):
    children = list(_visible_children(insert,drawing,set(),attmode(drawing)))
    for i,child in enumerate(children,1):
        # The virtual geometry is unbound. Give its pieces local IDs so
        # different rotated text boxes are indexed independently.
        child.dxf.handle = str(i)
    detail = GeometryIndex(SimpleNamespace(current_space=lambda:children))
    detail._build()
    # A full circle has the same 0..tau sweep as this arc record. Use the
    # exact arc/rectangle test even when the window contains its center.
    detail._circles[:,3] = 1
    for child in children:
        if child.dxftype() in ('SOLID','TRACE'):
            ring = np.asarray([(p.x,p.y) for p in child.wcs_vertices()])
            low,high = ring.min(axis=0),ring.max(axis=0)
            detail._areas.append((detail._owner_ids[child.dxf.handle],(ring,),(*low,*high)))
    children.clear()
    return detail


def _detail(index, insert):
    drawing = index.document.doc
    if not _visible(drawing,insert):
        return None
    current = (index.version,index.document.revision)
    generation,cache = getattr(index,'_arq_block_pick_cache',(None,None))
    if generation!=current:
        cache = OrderedDict()
        index._arq_block_pick_cache = (current,cache)
    handle = insert.dxf.handle
    if handle not in cache:
        try:
            cache[handle] = _detail_index(insert,drawing)
        except (ValueError,TypeError,ArithmeticError,RecursionError):
            return None
        if len(cache)>CACHE_LIMIT:
            cache.popitem(last=False)
    cache.move_to_end(handle)
    return cache[handle]


def _hit(index, insert, cursor, tolerance):
    detail = _detail(index,insert)
    return detail is not None and detail.pick(cursor,tolerance) is not None


def _touches(index, insert, rect):
    detail = _detail(index,insert)
    if detail is None:
        return False
    x,y,X,Y = rect
    corners = ((x,y),(X,y),(X,Y),(x,Y))
    for handle in detail.crossing(rect):
        oid = detail._owner_ids[handle]
        quad = detail._text_quads.get(oid)
        if quad is None or any(detail._in_quad(oid,a,b,0.) for a,b in corners):
            return True
        if any(_seg_intersects_rect((*a,*b),*rect) for a,b in zip(quad,np.roll(quad,-1,axis=0))):
            return True
    # Boundaries were checked above. A window wholly inside a filled region
    # can also touch it without crossing an edge; the native area test
    # honours any holes.
    return any(detail._area_hits(a,b) for a,b in corners)


def _generated_plan(entity):
    """Planta reducida de la memoria: clicar dentro la selecciona.

    Su contenido es una referencia externa, invisible para el índice
    de detalle; sin códigos no habría geometría que tocar y quedaría
    sin poder seleccionarse ni borrarse. Es un objeto generado, no un
    formato donde trabajar dentro.
    """
    for appid,mark in (('INGECAD_ARQ_CARPENTRY_MEMORY','reduced-plan-v1'),
                       ('INGECAD_ARCH_CARPENTRY_SHEET','plan')):
        if entity.has_xdata(appid):
            tags=entity.get_xdata(appid)
            if any(tag.code==1000 and tag.value==mark for tag in tags):
                return True
    return False


def _ordinary_insert(entity):
    return (entity is not None and entity.is_alive and entity.dxftype()=='INSERT'
            and not _generated_plan(entity) and not xrefs.is_xref_insert(entity))


def _enabled(index):
    active = getattr(index.document,'_arq_block_pick_active',None)
    return active is not None and active()


def install_block_point_pick(document, host):
    """Refine point and rectangular crossing selection in Architecture drawings."""
    if document is None:
        return
    manager = getattr(host,'plugins',None)
    if manager is not None:
        owner = ref(manager)

        def active():
            plugins = owner()
            return plugins is not None and plugins.is_active('arquitectura')
    else:
        def active():
            return True

    document._arq_block_pick_active = active
    if getattr(GeometryIndex,'_arq_block_point_pick_installed',False):
        return
    old_pick = GeometryIndex.pick
    old_pick_all = GeometryIndex.pick_all
    old_crossing = GeometryIndex.crossing

    @wraps(old_pick_all)
    def pick_all(index,cursor,tolerance):
        handles = old_pick_all(index,cursor,tolerance)
        if not handles or not _enabled(index):
            return handles
        return [handle for handle in handles
                if not _ordinary_insert(entity:=index.entity(handle))
                or _hit(index,entity,cursor,tolerance)]

    @wraps(old_pick)
    def pick(index,cursor,tolerance):
        handle = old_pick(index,cursor,tolerance)
        if handle is None or not _enabled(index):
            return handle
        entity = index.entity(handle)
        if not _ordinary_insert(entity) or _hit(index,entity,cursor,tolerance):
            return handle
        return next(iter(pick_all(index,cursor,tolerance)),None)

    @wraps(old_crossing)
    def crossing(index,rect):
        handles = old_crossing(index,rect)
        if not handles or not _enabled(index):
            return handles
        # A block wholly inside the window is selected anyway: refine only
        # the ones the window cuts. Refining all of them froze a crossing
        # selection ~1.5 s on a plan with 3000 blocks (3 ms without).
        inside = set(GeometryIndex.window(index,rect))
        return [handle for handle in handles
                if handle in inside
                or not _ordinary_insert(entity:=index.entity(handle))
                or _touches(index,entity,rect)]

    GeometryIndex.pick_all = pick_all
    GeometryIndex.pick = pick
    GeometryIndex.crossing = crossing
    GeometryIndex._arq_block_point_pick_installed = True
