# SPDX-License-Identifier: GPL-3.0-or-later
"""Conservative local candidate cache for the IngeCAD 0.8.0 cursor.

Keep the original snap/pick algorithms, their exact aperture, ordering,
owner IDs, intersection caps and all non-local geometry. Only restrict
finite segment/box tables to a superset for a small neighbourhood of
successive cursor positions. The native engine is never mutated by a query.
"""
from __future__ import annotations
from .textos import _t

from copy import copy
from functools import wraps
import math
from weakref import ref

import numpy as np

_MIN_ROWS = 2048
_MAX_ROWS = 2048
_MARGIN = 12.0
_CACHE = '_arq_cursor_neighbourhood'
_PENDING = '_arq_cursor_pending'
_ENABLED = '_arq_cursor_fast_enabled'
_SEGMENTS = ('_segs', '_seg_oidx', '_seg_bounds')
_CURVES = ('_curves', '_curve_oidx', '_curve_bounds')
_BOXES = ('_boxes', '_box_oidx', '_boxes')
_PICK_BOXES = ('_pick_boxes', '_pick_box_oidx', '_pick_boxes')


class _Neighbourhood:
    def __init__(self, engine, tables, cx, cy, tolerance):
        margin = tolerance * _MARGIN
        self.rect = (cx - margin, cy - margin, cx + margin, cy + margin)
        self.tolerance = tolerance
        self.tables = tables
        self.sources = ()
        self.local = {}
        if not all(map(math.isfinite, self.rect)):
            return
        x0, y0, x1, y1 = self.rect
        remaining = _MAX_ROWS
        sources = []
        for data_name, owner_name, bounds_name in tables:
            data, owners, bounds = (getattr(engine, name) for name in
                                     (data_name, owner_name, bounds_name))
            sources.extend((name, ref(array)) for name, array in
                           zip((data_name, owner_name, bounds_name),
                               (data, owners, bounds)))
            if len(data) < _MIN_ROWS:
                continue
            # Same arithmetic/comparisons as the native predicate, only
            # comparing to the extremes of the allowed cursor positions.
            # Thus even a segment lying exactly at the aperture edge is kept.
            near = ((bounds[:, 0] - tolerance <= x1)
                    & (bounds[:, 2] + tolerance >= x0)
                    & (bounds[:, 1] - tolerance <= y1)
                    & (bounds[:, 3] + tolerance >= y0))
            count = int(np.count_nonzero(near))
            if count > remaining or count * 2 > len(data):
                continue  # dense/zoomed-out neighbourhood: native table
            self.local[data_name] = data[near]
            self.local[owner_name] = owners[near]
            if bounds_name != data_name:
                self.local[bounds_name] = bounds[near]
            remaining -= count
        self.sources = tuple(sources)

    def matches(self, engine, tables, cx, cy, tolerance):
        x0, y0, x1, y1 = self.rect
        return (self.tables == tables and 0 < tolerance <= self.tolerance
                and x0 <= cx <= x1 and y0 <= cy <= y1
                and self.sources
                and all(getattr(engine, name) is source()
                        for name, source in self.sources))


def _local_engine(engine, tables, cursor, tolerance):
    # The model-space restriction is intentional. Sheets, their through-
    # viewport engines and the block editor keep the unmodified native path.
    if (engine._dirty or not getattr(engine.document, _ENABLED, False)
            or engine.document.space_name != 'Model'
            or getattr(engine, '_space', None) is not None):
        return engine
    cx, cy = cursor
    if not (math.isfinite(cx) and math.isfinite(cy)
            and math.isfinite(tolerance) and tolerance > 0):
        return engine
    if not any(len(getattr(engine, table[0])) >= _MIN_ROWS for table in tables):
        return engine
    cached = getattr(engine, _CACHE, None)
    if cached is None or not cached.matches(engine, tables, cx, cy, tolerance):
        # A solitary click or a jump to another part of the drawing should
        # not scan the full arrays twice. Wait for a second nearby query
        # before investing in a neighbourhood. Rapid jumps stay native.
        vars(engine).pop(_CACHE, None)
        pending = getattr(engine, _PENDING, None)
        margin = tolerance * _MARGIN
        if (pending is None or pending[0] != tables
                or abs(cx - pending[1]) > margin
                or abs(cy - pending[2]) > margin):
            setattr(engine, _PENDING, (tables, cx, cy))
            return engine
        vars(engine).pop(_PENDING, None)
        cached = _Neighbourhood(engine, tables, cx, cy, tolerance)
        setattr(engine, _CACHE, cached)
    if not cached.local:
        return engine
    # Native query functions do not mutate clean caches. A shallow temporary
    # copy retains the original owners and the full circles/arcs/XLINEs/etc.
    # Only the small finite tables are replaced, without touching the actual
    # index, background warmers, geometry, document or rendering state.
    local = copy(engine)
    vars(local).update(cached.local)
    return local


def _query(original, cls, tables):
    @wraps(original)
    def query(engine, cursor, tolerance, *args, **kwargs):
        if type(engine) is not cls:
            return original(engine, cursor, tolerance, *args, **kwargs)
        local = _local_engine(engine, tables, cursor, tolerance)
        return original(local, cursor, tolerance, *args, **kwargs)
    return query


def _clear_on_mutation(original):
    @wraps(original)
    def mutate(engine, *args, **kwargs):
        # Includes in-place translations, so identity alone is not relied on.
        vars(engine).pop(_CACHE, None)
        vars(engine).pop(_PENDING, None)
        return original(engine, *args, **kwargs)
    return mutate


def install_cursor_performance(document):
    """Install before the guide policy, which must act on the real engine."""
    from core.select import GeometryIndex
    from core.snap import SnapEngine

    if not hasattr(document, _ENABLED):
        setattr(document, _ENABLED, True)
    for cls, methods, mutations in (
        (GeometryIndex, ('pick', 'pick_all'), ('add_translated',)),
        (SnapEngine, ('find', 'line_direction'), ()),
    ):
        if cls.__dict__.get('_arq_cursor_fast_installed', False):
            continue
        # A live reload after a previously loaded version may leave its
        # guide wrapper installed. Don't let it run on a temporary subset.
        if cls is SnapEngine and getattr(cls, '_arq_guide_policy_installed', False):
            continue
        tables = (_SEGMENTS, _CURVES) if cls is SnapEngine else (_SEGMENTS, _BOXES, _PICK_BOXES)
        for name in methods:
            original = getattr(cls, name)
            if cls is SnapEngine:
                # Preserve the native keyword `threshold`, including calls
                # made by IngeCAD or other plugins using keyword arguments.
                setattr(cls, name, _snap_query(original, cls, tables))
            else:
                setattr(cls, name, _query(original, cls, tables))
        for name in ('_build', 'invalidate', 'add_entities', 'remove_handles',
                     'translate_handles', *mutations):
            setattr(cls, name, _clear_on_mutation(getattr(cls, name)))
        cls._arq_cursor_fast_installed = True


def _snap_query(original, cls, tables):
    @wraps(original)
    def query(engine, cursor, threshold, *args, **kwargs):
        if type(engine) is not cls:
            return original(engine, cursor, threshold, *args, **kwargs)
        # The native line_direction only reads straight segments. Use the
        # same neighbourhood as find so tracking doesn't evict its cache.
        local = _local_engine(engine, tables, cursor, threshold)
        return original(local, cursor, threshold, *args, **kwargs)
    return query


def _set_mode(ctx, enabled):
    document = getattr(ctx, 'document', None) or getattr(ctx.host, 'document', None)
    if document is None:
        ctx.echo(_t('Abre un dibujo primero.'))
        return False
    install_cursor_performance(document)
    setattr(document, _ENABLED, enabled)
    controller = getattr(ctx.host, 'tools', None)
    for name in ('index', 'snap_engine', '_model_snap_engine'):
        engine = getattr(controller, name, None)
        if engine is not None:
            vars(engine).pop(_CACHE, None)
            vars(engine).pop(_PENDING, None)
    ctx.echo(_t('Cursor y seleccion optimizados en este dibujo.') if enabled
             else _t('Cursor y seleccion nativos en este dibujo.'))
    return True


def enable_cursor_performance(ctx, *args):
    return _set_mode(ctx, True)


def disable_cursor_performance(ctx, *args):
    return _set_mode(ctx, False)
