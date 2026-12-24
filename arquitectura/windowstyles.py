# SPDX-License-Identifier: GPL-3.0-or-later
"""Closed window sections in plan, drawn from local opening dimensions.

The opening is centred on (0, 0): x runs along its width and the wall faces
are at y = +/- thickness/2.  ``side`` chooses the face beside which the
window profile sits.  The host owns layers, linetypes, jambs and undo history;
this module only validates dimensions and adds ordinary LINE geometry.
"""
from __future__ import annotations
from .textos import _t

import math
from collections.abc import Mapping

from .carpentry_models import VANO_STYLE, VANO_PLAN_COLOR


# Shared by the architectural doors and the full-height windows.
# Resource creation/removal belongs to the host opening command.
LINETYPE_NAME = "ARQ-APERTURA"
STYLES = frozenset({"simple", "casement_single", "casement_double",
                    "sliding_double", "sliding_montante", "sliding_floor", "sliding_floor_triple",
                    "storefront", "casement_floor", "casement_floor_single", VANO_STYLE})
_SLIDING = frozenset({"sliding_double", "sliding_montante", "sliding_floor", "sliding_floor_triple"})
_DOUBLE_CASEMENT = frozenset({"casement_double", "casement_floor"})
_FULL_HEIGHT = frozenset({"sliding_floor", "sliding_floor_triple", "casement_floor", "casement_floor_single"})
# The three floor-height counterparts share the approved 5 cm jamb / 8 cm stile
# geometry with their ordinary windows.  Only the opposite sill changes style.
_REFERENCE_STILE = frozenset({"casement_single", "casement_double", "sliding_double", "sliding_montante",
                               "casement_floor_single", "casement_floor", "sliding_floor"})


def _positive(value, name):
    if isinstance(value, bool):
        raise ValueError(_t('{a0} must be finite and greater than zero.', a0=name))
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(_t('{a0} must be finite and greater than zero.', a0=name)) from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(_t('{a0} must be finite and greater than zero.', a0=name))
    return number


def validate_window_style(data):
    """Return validated local dimensions without changing the caller's data.

    Explicit dimensions are never clamped.  Defaults are proportional to the
    wall thickness so this pure geometry API remains independent of drawing
    units; the UI supplies its own defaults converted from metres.
    """
    if not isinstance(data, Mapping):
        raise ValueError("Window parameters must be a mapping.")
    result = dict(data)
    try:
        width = _positive(result["width"], "Window width")
        thickness = _positive(result["thickness"], "Wall thickness")
    except KeyError as exc:
        raise ValueError("Window width and wall thickness are required.") from exc
    style = result.get("window_style", "simple")
    if not isinstance(style, str) or style not in STYLES:
        raise ValueError("Unknown architectural window style.")
    side = result.get("side", 1)
    if isinstance(side, bool) or side not in (-1, 0, 1):
        raise ValueError("Window profile side must be -1, 0 (center), or 1.")

    frame_width = result.get("frame_width")
    if frame_width is None:
        frame_width = min(thickness / 5, width / 12)
    frame_width = _positive(frame_width, "Window frame width")
    frame_depth = result.get("frame_depth")
    if frame_depth is None:
        frame_depth = thickness * (0.35 if style in _SLIDING else 0.2)
    frame_depth = _positive(frame_depth, "Window frame depth")
    if frame_depth > thickness:
        raise ValueError("Window frame depth cannot exceed the wall thickness.")

    if style == "storefront":
        # A fixed storefront has only two end frames: its uninterrupted
        # glazed span must not inherit the extra stiles of an opening leaf.
        glazing = width - 2 * frame_width
        tolerance = max(width, thickness, frame_width, frame_depth) * 1e-10
        if not math.isfinite(glazing) or glazing <= tolerance:
            raise ValueError("Window end frames leave no clear glazing width.")
    elif style not in ("simple", VANO_STYLE):
        # Each leaf has two solid stiles and one clear glazed span. Sliding
        # leaves overlap by one stile between each pair of adjacent tracks.
        stile = (1.6 if style in _REFERENCE_STILE
                 else 1.5) * frame_width
        clear = width - 2 * frame_width
        if style == "sliding_floor_triple":
            leaf = (clear + 2 * stile) / 3
        else:
            leaf = (clear + stile) / 2 if style in _SLIDING else (
                clear / 2 if style in _DOUBLE_CASEMENT else clear)
        glazing = leaf - 2 * stile
        tolerance = max(width, thickness, frame_width, frame_depth) * 1e-10
        if not math.isfinite(glazing) or glazing <= tolerance:
            raise ValueError("Window frames and leaf stiles leave no clear glazing width.")

    result.update(width=width, thickness=thickness, window_style=style,
                  frame_width=frame_width, frame_depth=frame_depth, side=int(side))
    return result


def parameters(width, thickness, window_style="simple", frame_width=None,
               frame_depth=None):
    """The three persistent style fields, all lengths in local drawing units."""
    data = validate_window_style({"width": width, "thickness": thickness,
                                  "window_style": window_style,
                                  "frame_width": frame_width,
                                  "frame_depth": frame_depth})
    return {key: data[key] for key in ("window_style", "frame_width", "frame_depth")}


def dimensions(data, scale=1.0):
    """Style and profile dimensions in world units after a uniform scale."""
    data = validate_window_style(data)
    scale = _positive(scale, "Window scale")
    return {"window_style": data["window_style"],
            "frame_width": _positive(data["frame_width"] * scale, "Window frame width"),
            "frame_depth": _positive(data["frame_depth"] * scale, "Window frame depth")}


def needs_linetype(data):
    """Whether the host must provide the architectural dashed-line resource."""
    return data.get("window_style", "simple") in _FULL_HEIGHT | {VANO_STYLE}


def draw(block, data, *, offset=0., mirrored=False, end_jambs=True, color=0):
    """Add the selected window section; return its newly created LINEs.

    Casements are shown closed, as in the supplied references, without swing
    arcs. Sliding leaves use separate staggered tracks, with one stile of
    overlap between neighbours. Full-height variants have a dashed threshold.
    A storefront has one fixed, uninterrupted pane between its end frames.
    """
    data = validate_window_style(data)
    width, thickness = data["width"], data["thickness"]
    half, left, right = thickness / 2, -width / 2, width / 2
    style = data["window_style"]
    base = {"layer": "0", "color": color}
    entities = []

    if style == VANO_STYLE:
        dashed = {**base, "color": VANO_PLAN_COLOR, "linetype": LINETYPE_NAME, "ltscale": width}
        return [block.add_line((left + offset, y), (right + offset, y), dxfattribs=dashed)
                for y in (-half, half)]

    if style == "simple":
        # Preserve the old three-line symbol, including its drawing order.
        for y in (-half * 0.65, 0, half * 0.65):
            entities.append(block.add_line((left, y), (right, y), dxfattribs=base))
        return entities

    side = data["side"]
    frame, depth = data["frame_width"], data["frame_depth"]
    stile = (1.6 if style in _REFERENCE_STILE
             else 1.5) * frame
    inner_left, inner_right = left + frame, right - frame
    seen = set()

    def add(start, end, *, threshold=False):
        if mirrored:
            start, end = (-start[0], start[1]), (-end[0], end[1])
        if offset:
            start, end = (start[0]+offset, start[1]), (end[0]+offset, end[1])
        attributes = dict(base)
        if threshold and style in _FULL_HEIGHT:
            attributes.update(linetype=LINETYPE_NAME, ltscale=width - 2 * frame)
        key = (tuple(sorted((tuple(start), tuple(end)))),
               attributes.get("linetype", "BYLAYER"))
        if key in seen:
            return
        seen.add(key)
        entities.append(block.add_line(start, end, dxfattribs=attributes))

    def y(distance):
        # Centered frame occupies a fixed-depth strip about the centreline;
        # it does not expand to fill a thicker wall.
        return depth / 2 - distance if side==0 else side*(half-distance)

    def horizontal(a, b, distance):
        add((a, y(distance)), (b, y(distance)))

    def vertical(x, start=0, end=None):
        end = depth if end is None else end
        add((x, y(start)), (x, y(end)))

    # The outer profile and its two fixed end frames.
    horizontal(left, right, 0)
    # At full wall depth the back profile edge and threshold coincide. Keep
    # one dashed edge for the floor variant, not a solid line masking it.
    if not (style in _FULL_HEIGHT and math.isclose(depth, thickness, rel_tol=1e-12)):
        horizontal(left, right, depth)
    for x in ((left, inner_left, inner_right, right) if end_jambs else (inner_left, inner_right)):
        vertical(x)

    if style == "storefront":
        horizontal(inner_left, inner_right, depth / 2)
    elif style in ("casement_single", "casement_floor_single"):
        for x in (inner_left + stile, inner_right - stile):
            vertical(x)
        horizontal(inner_left + stile, inner_right - stile, depth / 2)
    elif style in _DOUBLE_CASEMENT:
        for x in (inner_left + stile, -stile, 0, stile, inner_right - stile):
            vertical(x)
        horizontal(inner_left + stile, -stile, depth / 2)
        horizontal(stile, inner_right - stile, depth / 2)
    elif style == "sliding_floor_triple":
        # Three equal leaves fill the clear span on three tracks. Their
        # two shared stile zones each extend across the adjoining tracks,
        # leaving every frame width and the total profile depth unchanged.
        track = depth / 3
        step = (inner_right - inner_left - stile) / 3
        first_overlap = inner_left + step
        second_overlap = inner_left + 2 * step
        horizontal(inner_left, inner_right, track)
        horizontal(inner_left, inner_right, 2 * track)
        for x in (first_overlap, first_overlap + stile):
            vertical(x, 0, 2 * track)
        for x in (second_overlap, second_overlap + stile):
            vertical(x, track, depth)
        vertical(inner_left + stile, 0, track)
        vertical(inner_right - stile, 2 * track, depth)
        horizontal(inner_left + stile, first_overlap, track / 2)
        horizontal(first_overlap + stile, second_overlap, depth / 2)
        horizontal(second_overlap + stile, inner_right - stile, depth - track / 2)
    else:
        # The central stiles overlap in X but occupy different depth tracks.
        # Their contiguous ends form two vertical lines across both tracks.
        horizontal(inner_left, inner_right, depth / 2)
        vertical(-stile / 2)
        vertical(stile / 2)
        vertical(inner_left + stile, 0, depth / 2)
        vertical(inner_right - stile, depth / 2, depth)
        horizontal(inner_left + stile, -stile / 2, depth / 4)
        horizontal(stile / 2, inner_right - stile, 3 * depth / 4)

    # Continuous sill for ordinary windows, dashed threshold at floor level.
    add((left, -half if side==0 else -side*half),
        (right, -half if side==0 else -side*half), threshold=True)
    return entities


draw_window_style = draw
