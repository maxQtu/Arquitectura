# SPDX-License-Identifier: GPL-3.0-or-later
"""View-only, unselectable backdrop for editing a component in the core BEDIT.

The host's native Block Editor already isolates selection, snaps and edits to
its definition.  We reuse its saved model GPU scene, transform it into the
instance's local coordinate space and show it muted, with a dashed blue frame.
Only the viewport Scene changes; no extra entities enter the DXF or the pick
index.  Rotated and mirrored inserts use the exact ezdxf INSERT matrix.
"""
from __future__ import annotations
from .textos import _t

from dataclasses import dataclass

import numpy as np

# Avoid holding twice the vertex count on gigantic plans; even on a modest
# GPU both the model snapshot and the active edit scene remain in memory.
MAX_CONTEXT_VERTICES = 2_000_000


@dataclass
class ContextState:
    document: object
    name: str
    session: object
    source_scene: object
    insert_handle: str
    matrix: np.ndarray              # 2x2 world -> definition
    offset: np.ndarray              # shape (2,), world -> definition
    frame_entity_bounds: tuple[float, float, float, float] | None = None


def world_to_definition(insert):
    """Affine inverse of INSERT.matrix44(), including mirror and rotation."""
    m = insert.matrix44()
    m.inverse()  # ezdxf Matrix44.inverse() edits the matrix in place
    p0 = m.transform((0, 0, 0))
    px = m.transform((1, 0, 0))
    py = m.transform((0, 1, 0))
    a = np.array([[px.x - p0.x, py.x - p0.x],
                  [px.y - p0.y, py.y - p0.y]], dtype=np.float64)
    b = np.array([p0.x, p0.y], dtype=np.float64)
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError("Matriz de componente degenerada")
    return a, b


def capture_context(host, insert):
    """Save the already packed scene BEFORE native BEDIT switches spaces."""
    src = getattr(getattr(host, "viewport", None), "_scene", None)
    if (src is None or getattr(src, "layout_name", None) is not None
            or getattr(src, "_arquitectura_component_visual", False)):
        return None
    try:
        a, b = world_to_definition(insert)
    except (ZeroDivisionError, ValueError, ArithmeticError):
        return None
    # Keep geometry in VRAM within sane bounds. Component editing still works
    # with full isolation when a huge drawing exceeds the context budget.
    size = sum(getattr(src, part).vertex_count for part in
               ("lines", "triangles", "thick", "points"))
    if size > MAX_CONTEXT_VERTICES:
        return None
    return ContextState(host.document, insert.dxf.name,
                        None, src, insert.dxf.handle, a, b,
                        component_bounds(host.document, insert.dxf.name))


def _transform_positions(data, src_origin, a, b, dst_origin, thick=False):
    out = data.copy()
    if len(out) == 0:
        return out
    pos = data["pos"].astype(np.float64)
    transformed = (pos + np.asarray(src_origin)) @ a.T + b - np.asarray(dst_origin)
    out["pos"] = transformed.astype(np.float32)
    if thick and "normal" in out.dtype.names:
        # Lineweight is screen-constant; transform direction, normalize again.
        normals = data["normal"].astype(np.float64) @ a.T
        lengths = np.linalg.norm(normals, axis=1)
        lengths[lengths == 0] = 1
        out["normal"] = (normals / lengths[:, None]).astype(np.float32)
    return out


def _transform_bounds(bounds, a, b):
    if bounds is None:
        return None
    p = np.asarray(bounds, dtype=np.float64)
    if len(p) == 0:
        return p.copy()
    coords = np.stack((p[:, [0, 1]], p[:, [2, 1]],
                       p[:, [2, 3]], p[:, [0, 3]]), axis=1)
    mapped = coords @ a.T + b
    return np.column_stack((mapped[:, :, 0].min(axis=1),
                            mapped[:, :, 1].min(axis=1),
                            mapped[:, :, 0].max(axis=1),
                            mapped[:, :, 1].max(axis=1)))


def _batch(src, active, a, b, src_origin, dst_origin, kind):
    from render.batches import Batch, DrawRange

    ghost = _transform_positions(src.data, src_origin, a, b, dst_origin,
                                 thick=kind == "thick")
    if len(ghost):
        ghost["rgba"][:] = (118, 135, 153, 66)
    base = active.data.copy()
    merged = np.concatenate((ghost, base)) if len(ghost) else base
    off = len(ghost)
    ranges = [DrawRange(r.layer, r.first, r.count, r.lineweight, -1)
              for r in src.ranges]
    ranges.extend(DrawRange(r.layer, r.first + off, r.count,
                            r.lineweight, r.group) for r in active.ranges)
    bounds_ghost = _transform_bounds(src.bounds, a, b)
    if bounds_ghost is None and len(src.ranges):
        bounds_ghost = np.tile([-np.inf, -np.inf, np.inf, np.inf],
                               (len(src.ranges), 1))
    bounds_base = active.bounds
    if bounds_base is None and len(active.ranges):
        bounds_base = np.tile([-np.inf, -np.inf, np.inf, np.inf],
                              (len(active.ranges), 1))
    if bounds_ghost is None:
        bounds = bounds_base
    elif bounds_base is None:
        bounds = bounds_ghost
    else:
        bounds = np.vstack((bounds_ghost, bounds_base))

    def concat_metadata(field, default, dtype):
        s = getattr(src, field)
        d = getattr(active, field)
        if s is None and d is None:
            return None
        left = s if s is not None else np.full(len(src.ranges), default, dtype=dtype)
        right = d if d is not None else np.full(len(active.ranges), default, dtype=dtype)
        return np.concatenate((left, right))

    texts = concat_metadata("is_text", False, bool)
    heights = concat_metadata("text_height", 0.0, np.float64)
    return Batch(merged, ranges, bounds, texts, heights), off


def component_frame_rect(entity_bounds):
    """Same padded rectangle for both the visual frame and the exit gesture.

    The border is only a viewport drawing aid and never a DXF object. Both
    drawing and hit testing MUST use the same padding (3% or 0.02 units).
    """
    if entity_bounds is None:
        return None
    try:
        x0, y0, x1, y1 = map(float, entity_bounds)
    except (TypeError, ValueError):
        return None
    values = np.array([x0, y0, x1, y1])
    if not np.isfinite(values).all() or x1 < x0 or y1 < y0:
        return None
    unit = max(x1 - x0, y1 - y0, 0.25)
    margin = max(0.03 * unit, 0.02)
    return x0 - margin, y0 - margin, x1 + margin, y1 + margin


def point_outside_component_frame(point, entity_bounds):
    """True only for a position clearly outside the dashed rectangle."""
    rect = component_frame_rect(entity_bounds)
    if rect is None:
        return False  # No visible/known frame: never close accidentally.
    try:
        x, y = map(float, point)
    except (TypeError, ValueError):
        return False
    if not np.isfinite([x, y]).all():
        return False
    x0, y0, x1, y1 = rect
    epsilon = max(1e-9, max(x1-x0, y1-y0) * 1e-10)
    return x < x0-epsilon or x > x1+epsilon or y < y0-epsilon or y > y1+epsilon


def _visual_frame(scene, entity_bounds):
    """Dashed perimeter ONLY in the render scene, never in the DXF."""
    from render.batches import Batch, DrawRange, VERTEX_DTYPE
    rect = component_frame_rect(entity_bounds)
    if rect is None:
        return scene
    x0, y0, x1, y1 = rect
    unit = max(x1 - x0, y1 - y0, 0.25)
    gap = max(unit / 90.0, 0.01)
    dash = gap * 2.0
    sides = [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)),
             ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]
    segments = []
    for p, q in sides:
        d = np.array(q, dtype=np.float64) - np.array(p, dtype=np.float64)
        length = float(np.linalg.norm(d))
        if length == 0:
            continue
        direction = d / length
        t = 0.0
        while t < length:
            end = min(t + dash, length)
            segments.extend([np.asarray(p) + t * direction,
                             np.asarray(p) + end * direction])
            t += dash + gap
    if not segments:
        return scene
    extra = np.empty(len(segments), dtype=VERTEX_DTYPE)
    extra["pos"] = (np.asarray(segments) - np.asarray(scene.origin)).astype(np.float32)
    extra["rgba"] = (95, 133, 182, 155)
    old = scene.lines
    new_data = np.concatenate((old.data, extra))
    ranges = old.ranges + [DrawRange("__ARQ_COMPONENT_EDIT_FRAME__",
                                    len(old.data), len(extra), 0.13, 1)]
    new_bounds = np.array([[x0, y0, x1, y1]])
    bounds = np.vstack((old.bounds, new_bounds)) if old.bounds is not None else None
    text = np.concatenate((old.is_text, [False])) if old.is_text is not None else None
    heights = (np.concatenate((old.text_height, [0.0]))
               if old.text_height is not None else None)
    scene.lines = Batch(new_data, ranges, bounds, text, heights)
    return scene


def component_bounds(document, name):
    from ezdxf import bbox
    try:
        block = document.doc.blocks.get(name)
        bounds = bbox.extents(block, fast=True)
        if bounds.has_data:
            lo, hi = bounds.extmin, bounds.extmax
            return float(lo.x), float(lo.y), float(hi.x), float(hi.y)
    except (ValueError, AttributeError, TypeError, RuntimeError):
        return None
    return None


def merge_context(state, active_scene):
    """Take a core BEDIT scene and add non-pickable faded model geometry."""
    from dataclasses import replace

    src = state.source_scene
    if active_scene is None or src is None:
        return active_scene
    combined = {}
    offsets = {}
    hidden = set(getattr(src, "hidden", ())) | {state.insert_handle}
    for kind in ("lines", "thick", "triangles", "points"):
        batch, offset = _batch(getattr(src, kind), getattr(active_scene, kind),
                               state.matrix, state.offset, src.origin,
                               active_scene.origin, kind)
        combined[kind] = batch
        offsets[kind] = offset
        # Drawing-only: remove all copies of the edited INSERT from the ghost.
        source_handles = getattr(src, "handle_ranges", {})
        for h in hidden:
            for batch_name, first, count in source_handles.get(h, ()):
                if batch_name == kind:
                    batch.data["rgba"][first:first + count, 3] = 0
    # Source handles are NOT reintroduced: core picking only sees the block.
    new_ranges = {
        handle: [(kind, first + offsets[kind], count)
                 for kind, first, count in runs]
        for handle, runs in active_scene.handle_ranges.items()
    }
    new = replace(active_scene, **combined, handle_ranges=new_ranges,
                  hidden=set(getattr(active_scene, "hidden", ())), images=list(active_scene.images))
    new._arquitectura_component_visual = True
    # Maintain the last visible border if the user deletes all content.
    # Otherwise a fully cleared component would have no way to double-click
    # outside its frame to leave the editor.
    bounds = component_bounds(state.document, state.name)
    if bounds is not None:
        state.frame_entity_bounds = bounds
    return _visual_frame(new, state.frame_entity_bounds)


def regen_done(ctx, layout) -> None:
    """PluginSpec.on_regen_done: decorate only the matching native BEDIT."""
    host = ctx.host
    state = getattr(host, "_arquitectura_component_context", None)
    if state is None:
        return
    session = getattr(host, "_block_session", None)
    document = ctx.document
    if (session is None or document is not state.document
            or document.edit_block != state.name or layout != "Model"):
        if session is None or document is state.document and document.edit_block is None:
            host._arquitectura_component_context = None
        return
    if state.session is None:
        state.session = session
    elif session is not state.session:
        host._arquitectura_component_context = None
        return
    try:
        current = host.viewport._scene
        if current is None:
            return
        merged = merge_context(state, current)
        host.viewport.set_scene(merged)
    except (AttributeError, TypeError, ValueError, KeyError, OverflowError) as exc:
        # Editing MUST remain usable even if the optional visual context fails.
        host._arquitectura_component_context = None
        ctx.echo(_t("No se pudo dibujar el fondo de referencia: ") + _t(str(exc)))
