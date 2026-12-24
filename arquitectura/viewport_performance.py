# SPDX-License-Identifier: GPL-3.0-or-later
"""Conservative acceleration of IngeCAD 0.8.0's thick-line paint path.

Only plan the draws for packed, view-culled batches. Keep native shaders,
matrices, lineweight calculation, VBOs, visibility alphas and draw order.
No document or renderer data is changed. The wrapper belongs to one viewport.
"""
from __future__ import annotations
from .textos import _t

from collections import OrderedDict
import logging
import math
import sys
from types import MethodType
from weakref import WeakKeyDictionary

import numpy as np
from render.batches import Batch

LOG = logging.getLogger(__name__)
_MIN_RANGES = 64
_MAX_BATCHES = 8
_MAX_VIEWS = 4
_MAX_CACHED_RUNS = 8192


class _Metadata:
    def __init__(self, batch):
        # In 0.8.0, packed ranges/bounds are constructed once per Batch.
        # Surgical hiding changes only rgba, never these coordinates/ranges.
        self.source = batch.ranges
        self.bounds = batch.bounds
        self.vertex_count = batch.vertex_count
        n = len(self.source)
        self.firsts = np.fromiter((r.first for r in self.source), np.int64, n)
        self.counts = np.fromiter((r.count for r in self.source), np.int64, n)
        self.groups = np.fromiter((r.group for r in self.source), np.int64, n)
        self.weights = np.fromiter((r.lineweight for r in self.source), float, n)
        # Coalescing is only valid for complete GL_TRIANGLES primitives.
        if (self.bounds.shape != (n, 4) or np.any(self.counts <= 0)
                or np.any(self.counts % 3) or np.any(self.firsts < 0)
                or np.any(self.firsts + self.counts > self.vertex_count)
                or not np.isfinite(self.weights).all()):
            raise ValueError('unsupported packed thick-line metadata')
        # If every range intersects the view, the plan is independent of
        # the camera rectangle. In particular, a small pan/zoom of a view
        # showing the whole plan should not re-scan/gather the entire batch.
        # Do not canonicalize non-finite bounds: preserve native semantics.
        self.all_visible = None
        if np.isfinite(self.bounds).all():
            b = self.bounds
            self.all_visible = (float(b[:, 2].min()), float(b[:, 3].min()),
                                float(b[:, 0].max()), float(b[:, 1].max()))
        self.views = OrderedDict()

    def matches(self, batch):
        return (self.source is batch.ranges and self.bounds is batch.bounds
                and len(self.firsts) == len(batch.ranges)
                and self.vertex_count == batch.vertex_count)

    def plan(self, rect, group, lwt_on):
        x0, y0, x1, y1 = rect
        full = self.all_visible
        all_visible = (full is not None and x0 <= full[0] and y0 <= full[1]
                       and x1 >= full[2] and y1 >= full[3])
        key = (None if all_visible else rect, group, bool(lwt_on))
        if key in self.views:
            self.views.move_to_end(key)
            return self.views[key]
        if all_visible:
            idx = (np.arange(len(self.firsts)) if group is None else
                   np.flatnonzero(self.groups == group))
        else:
            b = self.bounds
            # Match the native rejection predicates literally (inclusive edges;
            # even non-finite bounds retain the native comparison semantics).
            visible = ~((b[:, 0] > x1) | (b[:, 2] < x0)
                        | (b[:, 1] > y1) | (b[:, 3] < y0))
            if group is not None:
                visible &= self.groups == group
            idx = np.flatnonzero(visible)
        if not len(idx):
            result = ()
        else:
            firsts, counts, weights = (a[idx] for a in
                                      (self.firsts, self.counts, self.weights))
            # Never sort or merge across a gap in the VBO. For LWT off the
            # native half-width ignores the weight; otherwise require equality.
            breaks = firsts[1:] != firsts[:-1] + counts[:-1]
            if lwt_on:
                breaks |= weights[1:] != weights[:-1]
            cuts = np.flatnonzero(breaks) + 1
            starts = np.concatenate(([0], cuts))
            ends = np.concatenate((cuts, [len(idx)])) - 1
            result = tuple(zip(weights[starts].tolist(), firsts[starts].tolist(),
                               (firsts[ends] + counts[ends] - firsts[starts]).tolist()))
        if len(result) <= _MAX_CACHED_RUNS:
            self.views[key] = result
            if len(self.views) > _MAX_VIEWS:
                self.views.popitem(last=False)
        return result


class DrawPlanner:
    def __init__(self):
        # A cache never owns a Batch/Scene or its (potentially large) VBO data.
        self.batches = WeakKeyDictionary()

    def clear(self):
        self.batches.clear()

    def plan(self, batch, view_rect, group, lwt_on):
        if (type(batch) is not Batch or view_rect is None or batch.bounds is None
                or len(batch.ranges) < _MIN_RANGES):
            return None  # native path, including transient/offset previews
        rect = tuple(view_rect)
        if len(rect) != 4 or not all(math.isfinite(x) for x in rect):
            return None
        meta = self.batches.get(batch)
        if meta is None or not meta.matches(batch):
            meta = _Metadata(batch)
            if batch not in self.batches and len(self.batches) >= _MAX_BATCHES:
                self.batches.pop(next(iter(self.batches)))
            self.batches[batch] = meta
        return meta.plan(rect, group, lwt_on)


class _ViewportPerformance:
    def __init__(self, viewport, native, half_world, triangles):
        self.viewport = viewport
        self.native = native
        self.half_world = half_world
        self.triangles = triangles
        self.planner = DrawPlanner()
        self.enabled = True

    def draw(self, gl, mvp, view_rect, buf, batch, px_per_unit=None, group=None):
        if buf is None:
            return
        if self.enabled:
            try:
                runs = self.planner.plan(batch, view_rect, group, self.viewport.lwt_on)
            except (AttributeError, TypeError, ValueError, IndexError, OverflowError):
                # Fall back BEFORE any GL state is touched. Never replay a
                # partially painted batch (alpha blending would change).
                LOG.exception('Architecture thick-line planner: native fallback')
                self.enabled = False
                self.planner.clear()
                runs = None
            if runs is not None:
                if not runs:
                    return
                if px_per_unit is None:
                    px_per_unit = self.viewport.view.scale
                vao, _vbo, _count = buf
                prog = self.viewport._thick_program
                prog.bind()
                prog.setUniformValue(self.viewport._loc_thick_mvp, mvp)
                vao.bind()
                for weight, first, count in runs:
                    half = self.half_world(weight, self.viewport.lwt_on, px_per_unit)
                    prog.setUniformValue1f(self.viewport._loc_half_world, half)
                    gl.glDrawArrays(self.triangles, first, count)
                vao.release()
                prog.release()
                return
        return self.native(gl, mvp, view_rect, buf, batch, px_per_unit, group)


def install_viewport_performance(host):
    """Install only on the recognized native viewport, not its class."""
    viewport = getattr(host, 'viewport', None)
    if viewport is None:
        return None
    state = getattr(viewport, '_arq_viewport_performance', None)
    if state is not None:
        return state
    module = sys.modules.get('views.viewport')
    cls = getattr(module, 'Viewport', None)
    native = getattr(viewport, '_draw_thick', None)
    half_world = getattr(module, 'thick_half_world', None)
    triangles = getattr(module, 'GL_TRIANGLES', None)
    if (cls is None or not isinstance(viewport, cls)
            or getattr(native, '__func__', None) is not getattr(cls, '_draw_thick', None)
            or not callable(native) or not callable(half_world) or triangles is None):
        return None
    state = _ViewportPerformance(viewport, native, half_world, triangles)

    def draw_thick(self, gl, mvp, view_rect, buf, batch, px_per_unit=None, group=None):
        return state.draw(gl, mvp, view_rect, buf, batch, px_per_unit, group)

    viewport._draw_thick = MethodType(draw_thick, viewport)
    viewport._arq_viewport_performance = state
    return state


def _set_mode(ctx, enabled):
    state = install_viewport_performance(ctx.host)
    if state is None:
        ctx.echo(_t('Optimizacion grafica no disponible en este visor.'))
        return False
    state.enabled = enabled
    state.planner.clear()
    state.viewport.update()
    ctx.echo(_t('Trazado de grosores optimizado.') if enabled else _t('Trazado de grosores nativo.'))
    return True


def enable_viewport_performance(ctx, *args):
    return _set_mode(ctx, True)


def disable_viewport_performance(ctx, *args):
    return _set_mode(ctx, False)
