# SPDX-License-Identifier: GPL-3.0-or-later
"""Reuse a placed leaf drawing in native rendering, selection and snapping."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache, wraps

from ezdxf.math import Matrix44
from core import xrefs

_ACTIVE = ContextVar('arq_xref_geometry', default=None)
_MAX_ENTITIES = 18000
_MAX_RECORDS = 100000


def current_geometry():
    return _ACTIVE.get()


@contextmanager
def _using(insert, geometry):
    token = _ACTIVE.set((insert, geometry))
    try:
        yield
    finally:
        _ACTIVE.reset(token)


class _Placement:
    def __init__(self, source, matrix):
        self.source = source
        self.matrix = matrix
        self._entities = None
        self.snap = None
        self.pick = None

    def entities(self):
        from .nested_xrefs import leaf_entities

        saved = self._entities
        if saved is not None and saved is not False:
            yield from saved
            return
        collect = [] if saved is None else None
        for entity in leaf_entities(self.source, Matrix44(self.matrix)):
            if collect is not None:
                if len(collect) < _MAX_ENTITIES:
                    collect.append(entity)
                else:
                    collect = None
                    self._entities = False
            yield entity
        if collect is not None:
            self._entities = tuple(collect)

    def extract(self, name, insert, original, oid, outputs):
        saved = getattr(self, name)
        if saved is None:
            buckets = tuple([] for _ in outputs)
            with _using(insert, self):
                found = original(insert, 0, *buckets)
            saved = found, tuple(tuple(rows) for rows in buckets[::2])
            if sum(map(len, saved[1])) <= _MAX_RECORDS:
                setattr(self, name, saved)
        found, batches = saved
        for values, owners, rows in zip(outputs[::2], outputs[1::2], batches):
            values.extend(rows)
            owners.extend((oid,) * len(rows))
        return found


@lru_cache(maxsize=3)
def _prepared(source, revision, blocks_revision, matrix):
    return _Placement(source, matrix)


def _for_insert(insert, host):
    if host is None or not xrefs.is_xref_insert(insert):
        return None
    source = xrefs.referenced_for_insert(host, insert)
    if source is None or len(source.doc.modelspace()) < 128:
        return None
    # A nested attachment has independent load/unload state and file dates.
    # Use the normal recursive walk for those drawings.
    blocks_revision = source.blocks_revision
    tree = getattr(source, '_arq_xref_is_leaf', None)
    if tree is None or tree[0] != blocks_revision:
        tree = blocks_revision, not xrefs.xref_blocks(source.doc)
        source._arq_xref_is_leaf = tree
    if not tree[1]:
        return None
    try:
        matrix = tuple(insert.matrix44())
    except (ValueError, ArithmeticError, AttributeError):
        return None
    return _prepared(source, source.revision, blocks_revision, matrix)


def install_xref_cache_invalidation():
    """Release prepared geometry on native forget/reload; no polling."""
    native = xrefs.forget
    if getattr(native, '_arq_prepared_cache_invalidation', False):
        return

    @wraps(native)
    def forget(*args, **kwargs):
        try:
            return native(*args, **kwargs)
        finally:
            # Three placements maximum. Clearing all is cheap and also
            # avoids retaining an obsolete source document via virtual DXF
            # entities. The native source cache is still owned by IngeCAD.
            _prepared.cache_clear()

    forget._arq_prepared_cache_invalidation = True
    xrefs.forget = forget


def install_xref_geometry_cache():
    from core.select import GeometryIndex
    from core.snap import SnapEngine
    from render.backend import TolerantFrontend

    install_xref_cache_invalidation()
    native_draw = TolerantFrontend._draw_xref
    native_pick = GeometryIndex._xref
    native_snap = SnapEngine._xref_children
    if getattr(native_draw, '_arq_geometry_cache', False):
        return

    @wraps(native_draw)
    def draw(self, insert, properties):
        # Only the screen frontend borrows cached entities. Plot frontends
        # and the public virtual-entity API keep their fresh-copy semantics.
        if type(self) is TolerantFrontend:
            host = self._host_document or getattr(insert.doc, '_ingecad_document', None)
            geometry = _for_insert(insert, host)
            if geometry is not None:
                with _using(insert, geometry):
                    return native_draw(self, insert, properties)
        return native_draw(self, insert, properties)

    @wraps(native_pick)
    def pick(insert, oid, segs, seg_o, circles, circle_o, pboxes=None, pbox_o=None):
        outputs = (segs, seg_o, circles, circle_o, pboxes, pbox_o)
        host = getattr(insert.doc, '_ingecad_document', None)
        geometry = _for_insert(insert, host) if pboxes is not None and pbox_o is not None else None
        if geometry is None:
            return native_pick(insert, oid, *outputs)
        return geometry.extract('pick', insert, native_pick, oid, outputs)

    @wraps(native_snap)
    def snap(self, insert, oid, *outputs):
        host = getattr(insert.doc, '_ingecad_document', None) or self.document
        geometry = _for_insert(insert, host)
        if geometry is None:
            return native_snap(self, insert, oid, *outputs)
        return geometry.extract('snap', insert, native_snap.__get__(self), oid, outputs)

    draw._arq_geometry_cache = True
    TolerantFrontend._draw_xref = draw
    GeometryIndex._xref = staticmethod(pick)
    SnapEngine._xref_children = snap
