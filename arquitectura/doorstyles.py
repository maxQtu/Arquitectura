# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan symbols for hinged, sectional and sliding architectural doors.

All dimensions are local drawing units. The opening width includes the
frames; an entrance with a fixed sidelight stores its leaf width separately
so opening-width edits change only the sidelight. The detailed styles follow
the supplied references without assuming any screenshot scale.
"""
from __future__ import annotations
from .textos import _t

import math

from .geometry import positive


from .carpentry_models import CARPENTRY_ACI, DOORS as EXTERIOR_DOORS, SIDE_WINDOWS

_ENTRANCES=('entrance',*tuple(EXTERIOR_DOORS.values())[:2])
_SIDE_PANELS=('entrance_fixed',*SIDE_WINDOWS)
WICKET_COMMAND = "ARCHDOORGARAGEWICKET"
WICKET_STYLE = "garage_sectional_wicket"
GARAGE_STYLES = ("garage_sectional", WICKET_STYLE)
WICKET_JAMBS = (.035, .325)

STYLES = ("simple", "entrance", "interior", "interior_glazed", "interior_double",
          "interior_double_glazed", *GARAGE_STYLES, "sliding_interior", "sliding_exterior", "entrance_fixed",
          "elevator", "sliding_interior_double", "sliding_wardrobe", "hinged_wardrobe", "swing_glass", *EXTERIOR_DOORS.values())
LINETYPE_NAME = "ARQ-APERTURA"
# A dimensionless pattern, multiplied by the clear width on each ARC.
LINETYPE_PATTERN = (0.04, 0.025, -0.015)


def _positive(value, name):
    if isinstance(value, bool):
        raise ValueError(_t('{a0} must be finite and greater than zero.', a0=name))
    return positive(value, name)


def wardrobe_track_depth(leaf_thickness):
    """Two full-thickness leaves and a quarter-leaf gap in drawing units."""
    return _positive(2.25 * _positive(leaf_thickness, "Door leaf thickness"),
                     "Wardrobe track depth")


def validate_wardrobe_depth(thickness, leaf_thickness, *, leaf_count=None):
    """Check the complete track assembly before creating drawing resources."""
    thickness = _positive(thickness, "Wall thickness")
    if leaf_count is not None and (type(leaf_count) is not int or leaf_count < 1):
        raise ValueError("The wardrobe leaf count must be a positive integer.")
    # Older symbols always allocated two face-bound tracks, even for one leaf.
    # The current centered symbol validates only the depth it actually draws.
    depth = (_positive(leaf_thickness, "Door leaf thickness") if leaf_count == 1
             else wardrobe_track_depth(leaf_thickness))
    if depth > thickness and not math.isclose(depth, thickness, rel_tol=1e-10):
        raise ValueError("The wardrobe door tracks must fit within the wall thickness.")
    return depth


def wardrobe_layout(width, frame_width, leaf_thickness, wardrobe_leaf_min,
                    wardrobe_leaf_max):
    """Distribute equal leaves over the clear opening in local drawing units.

    Use the fewest leaves permitted by the maximum width. The frame width is
    the usual overlap; increase it only when a newly required leaf would be
    narrower than the minimum. Alternating tracks keep the assembly depth
    constant, regardless of how many leaves are required.
    """
    width = _positive(width, "Opening width")
    frame_width = _positive(frame_width, "Door frame width")
    leaf_thickness = _positive(leaf_thickness, "Door leaf thickness")
    minimum = _positive(wardrobe_leaf_min, "Minimum wardrobe leaf width")
    maximum = _positive(wardrobe_leaf_max, "Maximum wardrobe leaf width")
    if minimum > maximum:
        raise ValueError("The minimum wardrobe leaf width must not exceed the maximum.")
    if frame_width >= maximum:
        raise ValueError("The wardrobe overlap must be smaller than the maximum leaf width.")
    clear = width - 2 * frame_width
    if not math.isfinite(clear) or clear <= 0:
        raise ValueError("The opening width must be greater than twice the frame width.")
    if clear < minimum and not math.isclose(clear, minimum, rel_tol=1e-10):
        raise ValueError("The wardrobe opening must fit both jambs and a leaf of the minimum width.")
    if clear <= maximum or math.isclose(clear, maximum, rel_tol=1e-10):
        count, length, overlap = 1, clear, 0.0
    else:
        ratio = (clear - frame_width) / (maximum - frame_width)
        if not math.isfinite(ratio) or ratio > 10000:
            raise ValueError("The wardrobe opening requires too many leaves.")
        nearest = round(ratio)
        if math.isclose(ratio, nearest, rel_tol=1e-12, abs_tol=1e-12):
            ratio = nearest
        count = max(2, math.ceil(ratio))
        # These forms avoid overflowing n * length or clear + (n-1) * frame.
        fraction = 1 - 1 / count
        natural_length = clear / count + fraction * frame_width
        length = max(minimum, natural_length)
        overlap = (frame_width if length == natural_length else
                   (length - clear / count) / fraction)
        if length > maximum and not math.isclose(length, maximum, rel_tol=1e-10):
            raise ValueError("The wardrobe leaves cannot fit within the requested width limits.")
        if not 0 < overlap < length or (count > 2 and overlap > length / 2
                and not math.isclose(overlap, length / 2, rel_tol=1e-10)):
            raise ValueError("The wardrobe leaves would overlap on the same track.")
    if leaf_thickness >= length:
        raise ValueError("The wardrobe door leaf thickness must be smaller than each leaf width.")
    return {"leaf_count": count, "leaf_width": length, "overlap": overlap}


def hinged_wardrobe_layout(width, frame_width, leaf_thickness, wardrobe_leaf_min,
                          wardrobe_leaf_max):
    """Tile the clear opening with equal hinged leaves, without an overlap.

    Some widths cannot meet both bounds: after a single maximum-width leaf,
    two minimum-width leaves may not fit yet. Reject those gaps explicitly
    instead of overlapping or silently shortening a hinged panel.
    """
    width = _positive(width, "Opening width")
    frame_width = _positive(frame_width, "Door frame width")
    leaf_thickness = _positive(leaf_thickness, "Door leaf thickness")
    minimum = _positive(wardrobe_leaf_min, "Minimum wardrobe leaf width")
    maximum = _positive(wardrobe_leaf_max, "Maximum wardrobe leaf width")
    if minimum > maximum:
        raise ValueError("The minimum wardrobe leaf width must not exceed the maximum.")
    clear = width - 2 * frame_width
    if not math.isfinite(clear) or clear <= 0:
        raise ValueError("The opening width must be greater than twice the frame width.")
    if clear < minimum and not math.isclose(clear, minimum, rel_tol=1e-10):
        raise ValueError("The wardrobe opening must fit both jambs and a leaf of the minimum width.")
    ratio = clear / maximum
    if not math.isfinite(ratio) or ratio > 10000:
        raise ValueError("The wardrobe opening requires too many leaves.")
    nearest = round(ratio)
    if math.isclose(ratio, nearest, rel_tol=1e-12, abs_tol=1e-12):
        ratio = nearest
    count = max(1, math.ceil(ratio))
    length = clear / count
    if ((length < minimum and not math.isclose(length, minimum, rel_tol=1e-10))
            or (length > maximum and not math.isclose(length, maximum, rel_tol=1e-10))):
        raise ValueError("The hinged wardrobe opening cannot be divided into non-overlapping leaves within the width limits.")
    if leaf_thickness >= length:
        raise ValueError("The wardrobe door leaf thickness must be smaller than each leaf width.")
    return {"leaf_count": count, "leaf_width": length, "overlap": 0.0}


def parameters(width, door_style="simple", frame_width=None, leaf_thickness=None,
               projection=None, leaf_width=None, *, wardrobe_leaf_min=None,
               wardrobe_leaf_max=None, wardrobe_style_version=None):
    """Validate and normalise the persisted local style dimensions.

    Detailed styles require explicit dimensions; defaults in metres belong to
    the UI, where drawing-unit conversion is known. A simple symbol ignores
    unused detailed dimensions, allowing conversion back to the legacy style.
    """
    width = _positive(width, "Opening width")
    if door_style not in STYLES:
        raise ValueError("Select a supported Architecture door style.")
    if door_style == "simple":
        return {"door_style": "simple"}
    frame_width = _positive(frame_width, "Door frame width")
    leaf_thickness = _positive(leaf_thickness, "Door leaf thickness")
    clear_width = width if door_style == "sliding_exterior" else width - 2 * frame_width
    if clear_width <= 0:
        raise ValueError("The opening width must be greater than twice the frame width.")
    if leaf_thickness >= clear_width:
        raise ValueError("The door leaf thickness must be smaller than the clear opening width.")
    if door_style in ("interior_double", "interior_double_glazed", "elevator", "sliding_interior_double") and leaf_thickness >= clear_width / 2:
        raise ValueError("The door leaf thickness must be smaller than each half of the clear opening.")
    adaptive_wardrobe = door_style == "hinged_wardrobe" or (door_style == "sliding_wardrobe" and (
        wardrobe_leaf_min is not None or wardrobe_leaf_max is not None
        or wardrobe_style_version == 3))
    if (door_style in ("sliding_interior", "sliding_exterior") or
            (door_style == "sliding_wardrobe" and not adaptive_wardrobe)) and frame_width >= clear_width:
        raise ValueError("The sliding-door overlap must be smaller than the clear opening width.")
    if door_style == "sliding_interior_double" and frame_width >= clear_width / 2:
        raise ValueError("The sliding-door overlap must be smaller than each half of the clear opening.")
    if door_style == "sliding_wardrobe" and not adaptive_wardrobe and leaf_thickness >= (clear_width + frame_width) / 2:
        raise ValueError("The wardrobe door leaf thickness must be smaller than each leaf width.")
    result = {"door_style": door_style, "frame_width": frame_width,
              "leaf_thickness": leaf_thickness}
    if wardrobe_style_version is not None:
        supported = {"hinged_wardrobe": (1, 2), "sliding_wardrobe": (1, 3)}
        if (type(wardrobe_style_version) is not int
                or wardrobe_style_version not in supported.get(door_style, ())):
            raise ValueError("Select a supported wardrobe symbol version.")
        result["wardrobe_style_version"] = wardrobe_style_version
    if adaptive_wardrobe:
        if wardrobe_leaf_min is None or wardrobe_leaf_max is None:
            raise ValueError("Both minimum and maximum wardrobe leaf widths are required.")
        minimum = _positive(wardrobe_leaf_min, "Minimum wardrobe leaf width")
        maximum = _positive(wardrobe_leaf_max, "Maximum wardrobe leaf width")
        layout = hinged_wardrobe_layout if door_style == "hinged_wardrobe" else wardrobe_layout
        layout(width, frame_width, leaf_thickness, minimum, maximum)
        result.update(wardrobe_leaf_min=minimum, wardrobe_leaf_max=maximum)
    if door_style in _SIDE_PANELS:
        leaf_width = _positive(leaf_width, "Door leaf width")
        fixed_width = width - leaf_width - 3 * frame_width
        tolerance = max(width, leaf_width, frame_width) * 1e-10
        # Nominally zero panes can leave a small positive rounding residual.
        # Keep a real fixed span in metres, centimetres and millimetres alike.
        if not math.isfinite(fixed_width) or fixed_width <= tolerance:
            raise ValueError("The entrance opening must fit the fixed-width leaf, three frame profiles and a positive-width sidelight.")
        if leaf_thickness >= leaf_width:
            raise ValueError("The door leaf thickness must be smaller than the fixed leaf width.")
        result["leaf_width"] = leaf_width
    if door_style in GARAGE_STYLES:
        result["projection"] = _positive(projection, "Sectional door projection")
    return result


def dimensions(data, scale=1.0):
    """Style and physical dimensions, including legacy metadata without style."""
    values = parameters(data["width"], data.get("door_style", "simple"),
                        data.get("frame_width"), data.get("leaf_thickness"),
                        data.get("projection"), data.get("leaf_width"),
                        wardrobe_leaf_min=data.get("wardrobe_leaf_min"),
                        wardrobe_leaf_max=data.get("wardrobe_leaf_max"),
                        wardrobe_style_version=data.get("wardrobe_style_version"))
    frame_width = values.get("frame_width")
    leaf_thickness = values.get("leaf_thickness")
    clear_width = float(data["width"])
    if values["door_style"] != "sliding_exterior":
        clear_width -= 2 * (frame_width or 0)
    if values["door_style"] in _SIDE_PANELS or "wardrobe_leaf_min" in values:
        scale = _positive(scale, "Door scale")
        _positive(float(data["width"]) * scale, "Opening width")
    result = {"door_style": values["door_style"],
              "frame_width": None if frame_width is None else frame_width * scale,
              "leaf_thickness": None if leaf_thickness is None else leaf_thickness * scale,
              "projection": values["projection"] * scale if "projection" in values else None,
              "clear_width": clear_width * scale}
    if values["door_style"] in ("hinged_wardrobe", "sliding_wardrobe"):
        result["wardrobe_style_version"] = values.get("wardrobe_style_version", 1)
    if values["door_style"] in _SIDE_PANELS:
        result["frame_width"] = _positive(result["frame_width"], "Door frame width")
        result["leaf_thickness"] = _positive(result["leaf_thickness"], "Door leaf thickness")
        result["leaf_width"] = _positive(values["leaf_width"] * scale, "Door leaf width")
        result["fixed_width"] = _positive(
            (float(data["width"]) - values["leaf_width"] - 3 * frame_width) * scale,
            "Fixed sidelight width")
        result["clear_width"] = result["leaf_width"]
    if "wardrobe_leaf_min" in values:
        result["frame_width"] = _positive(result["frame_width"], "Door frame width")
        result["leaf_thickness"] = _positive(result["leaf_thickness"], "Door leaf thickness")
        result["wardrobe_leaf_min"] = _positive(values["wardrobe_leaf_min"] * scale,
                                               "Minimum wardrobe leaf width")
        result["wardrobe_leaf_max"] = _positive(values["wardrobe_leaf_max"] * scale,
                                               "Maximum wardrobe leaf width")
        make_layout = (hinged_wardrobe_layout if values["door_style"] == "hinged_wardrobe"
                       else wardrobe_layout)
        layout = make_layout(float(data["width"]) * scale,
                             result["frame_width"], result["leaf_thickness"],
                             result["wardrobe_leaf_min"], result["wardrobe_leaf_max"])
        result.update(wardrobe_leaf_count=layout["leaf_count"],
                      wardrobe_leaf_width=layout["leaf_width"],
                      wardrobe_overlap=layout["overlap"])
    return result


def needs_linetype(data):
    return (data.get("kind") == "door"
            and data.get("door_style", "simple") in STYLES[1:]
            and data.get("door_style") not in ("elevator", "sliding_wardrobe"))


def _angles(left, side):
    if left:
        return (0, 90) if side == 1 else (270, 360)
    return (90, 180) if side == 1 else (180, 270)


def _rectangle(block, x0, x1, y0, y1, attributes):
    return block.add_lwpolyline(((x0, y0), (x1, y0), (x1, y1), (x0, y1)),
                               close=True, dxfattribs=attributes)


def _hinged_leaf(block, hinge_x, face_y, length, leaf_thickness, left, side,
                 attributes, dash_scale, *, glazed=False):
    inside_x = hinge_x + (leaf_thickness if left else -leaf_thickness)
    _rectangle(block, hinge_x, inside_x, face_y, face_y + side * length, attributes)
    if glazed:
        # A centered line within the swung leaf distinguishes the wood-and-glass
        # variants while retaining exactly the same opening and swing geometry.
        glass_x = (hinge_x + inside_x) / 2
        block.add_line((glass_x, face_y + side * length * .18),
                       (glass_x, face_y + side * length * .82), dxfattribs=attributes)
    start, end = _angles(left, side)
    block.add_arc((hinge_x, face_y), length, start, end,
                  dxfattribs={**attributes, "linetype": LINETYPE_NAME,
                              "ltscale": dash_scale})


def _wardrobe_leaf_twenty(block, hinge_x, length, leaf_thickness, left, side,
                         attributes):
    """A real rectangular leaf at 20 degrees from its closed position."""
    angle = math.radians(20.)
    along = 1 if left else -1
    u = along * math.cos(angle), side * math.sin(angle)
    v = along * math.sin(angle), -side * math.cos(angle)
    hinge = (hinge_x, 0.)
    inner = (hinge_x + v[0] * leaf_thickness, v[1] * leaf_thickness)
    tip = (hinge_x + u[0] * length, u[1] * length)
    inner_tip = (tip[0] + v[0] * leaf_thickness, tip[1] + v[1] * leaf_thickness)
    block.add_lwpolyline((hinge, inner, inner_tip, tip), close=True, dxfattribs=attributes)
    if left:
        start, end = (0., 20.) if side == 1 else (340., 360.)
    else:
        start, end = (160., 180.) if side == 1 else (180., 200.)
    block.add_arc(hinge, length, start, end,
                  dxfattribs={**attributes, "linetype": LINETYPE_NAME, "ltscale": length})


def _draw_side_window(block, style, width, thickness, frame, length, leaf_thickness, left, side, attributes,
                      *, previous_colors=False):
    from . import windowstyles

    half_width, half_thickness = width / 2, thickness / 2
    face_y = side * half_thickness
    hinge = -half_width + frame
    meeting = hinge + length
    window_start = meeting + frame
    window_width = half_width - window_start
    sliding = style == SIDE_WINDOWS[1]
    nominal_profile = frame * (5 / 6)
    # Previously saved narrow sidelights retain positive glazing with the
    # same layout, while standard and wider widths keep 5 cm end profiles.
    window_frame = min(nominal_profile, window_width / (4.8 if sliding else 3.8))
    window_depth = min(thickness, nominal_profile * (2 if sliding else 1))

    def line(x0, y0, x1, y1, attribs=attributes):
        hand = 1 if left else -1
        block.add_line((hand * x0, y0), (hand * x1, y1), dxfattribs=attribs)

    for y in (face_y, -face_y):
        line(-half_width, y, hinge, y)
        line(meeting, y, window_start, y)
    for x in (hinge, meeting):
        line(x, -face_y, x, face_y)
    line(window_start, -face_y, window_start, face_y,
         {**attributes, "color": 7} if previous_colors else attributes)
    center = (window_start + half_width) / 2
    windowstyles.draw(block, {
        "width": window_width, "thickness": thickness,
        "window_style": "sliding_double" if sliding else "casement_single",
        "side": side, "frame_width": window_frame, "frame_depth": window_depth,
    }, offset=center if left else -center, mirrored=not left, end_jambs=False, color=attributes["color"])
    _hinged_leaf(block, hinge if left else -hinge, face_y, length, leaf_thickness,
                 left, side, attributes, length, glazed=True)


def draw(block, data, *, side_window_plan=51):
    """Draw the leaf, frames and swing in the independent symbol's local XY."""
    width = _positive(data["width"], "Opening width")
    thickness = _positive(data["thickness"], "Wall thickness")
    values = parameters(width, data.get("door_style", "simple"),
                        data.get("frame_width"), data.get("leaf_thickness"),
                        data.get("projection"), data.get("leaf_width"),
                        wardrobe_leaf_min=data.get("wardrobe_leaf_min"),
                        wardrobe_leaf_max=data.get("wardrobe_leaf_max"),
                        wardrobe_style_version=data.get("wardrobe_style_version"))
    make_wardrobe = (hinged_wardrobe_layout if values["door_style"] == "hinged_wardrobe"
                     else wardrobe_layout)
    wardrobe = (make_wardrobe(width, values["frame_width"], values["leaf_thickness"],
                              values["wardrobe_leaf_min"], values["wardrobe_leaf_max"])
                if "wardrobe_leaf_min" in values else None)
    wardrobe_depth = (validate_wardrobe_depth(
        thickness, values["leaf_thickness"],
        leaf_count=wardrobe["leaf_count"] if values.get("wardrobe_style_version") == 3 else None)
        if values["door_style"] == "sliding_wardrobe" else None)
    if (values["door_style"] in _SIDE_PANELS and values["frame_width"] > thickness
            and not math.isclose(values["frame_width"], thickness, rel_tol=1e-10)):
        raise ValueError("The entrance frame depth cannot exceed the wall thickness.")
    if (values["door_style"] == "elevator" and values["leaf_thickness"] > thickness
            and not math.isclose(values["leaf_thickness"], thickness, rel_tol=1e-10)):
        raise ValueError("The elevator door leaf thickness cannot exceed the wall thickness.")
    if (values["door_style"] == "sliding_interior_double" and values["leaf_thickness"] > thickness
            and not math.isclose(values["leaf_thickness"], thickness, rel_tol=1e-10)):
        raise ValueError("The sliding door leaf thickness cannot exceed the wall thickness.")
    side = data["side"]
    if isinstance(side, bool) or side not in (-1, 1) or data["hinge"] not in ("left", "right"):
        raise ValueError("Invalid door hinge or opening side.")
    left = data["hinge"] == "left"
    if values["door_style"] == "sliding_interior_double":
        # The stored schema still has hinge/side fields, but this centered,
        # symmetric symbol has no hand or preferred wall face. Canonicalize
        # even the vertex order so either metadata value draws identically.
        side, left = 1, True
    half_w, half_t = width / 2, thickness / 2
    attributes = {"layer": "0", "color": 0}
    if values["door_style"] == "simple":
        # Keep the exact previous entity types, order and DXF attributes so
        # persisted 0.3 symbols still pass strict block validation.
        x, y = (-half_w if left else half_w), side * half_t
        block.add_line((x, y), (x, y + side * width), dxfattribs=attributes)
        start, end = _angles(left, side)
        block.add_arc((x, y), width, start, end, dxfattribs=attributes)
        return

    style = values["door_style"]
    frame_width, leaf_thickness = values["frame_width"], values["leaf_thickness"]
    if style in SIDE_WINDOWS and side_window_plan != 49:
        previous_colors = side_window_plan == 50
        if not previous_colors:
            attributes["color"] = CARPENTRY_ACI
        _draw_side_window(block, style, width, thickness, frame_width, values["leaf_width"],
                          leaf_thickness, left, side, attributes, previous_colors=previous_colors)
        return
    clear_width = width if style == "sliding_exterior" else width - 2 * frame_width
    face_y = side * half_t
    dashed = {**attributes, "linetype": LINETYPE_NAME, "ltscale": clear_width}
    if style == "swing_glass":
        # Glass swing leaf centred in the wall: 2 cm thick, pivot 10 cm
        # from one edge (leaf_thickness carries the 2 cm, so 5x = 10 cm).
        pivot_offset = 5 * leaf_thickness
        pivot_x = half_w - pivot_offset if left else -half_w + pivot_offset
        radius = width - pivot_offset
        _rectangle(block, -half_w, half_w, -leaf_thickness/2, leaf_thickness/2, attributes)
        # Pivot circle.
        r = leaf_thickness / 2
        pts = [(pivot_x + r*math.cos(math.tau*i/16), r*math.sin(math.tau*i/16)) for i in range(17)]
        for a, b in zip(pts, pts[1:]):
            block.add_line(a, b, dxfattribs=attributes)
        # Dashed swing: straight leaf position perpendicular, both ways,
        # plus the arc swept by the free edge.
        block.add_line((pivot_x, -radius), (pivot_x, radius), dxfattribs=dashed)
        start, end = (90, 270) if left else (-90, 90)
        block.add_arc((pivot_x, 0), radius, start, end, dxfattribs=dashed)
        return
    if style in GARAGE_STYLES:
        # The closed panel lies on the opposite face. The dashed U shows
        # the overhead projection of the garage door.
        opposite_y = -face_y
        panel_face = opposite_y + side * leaf_thickness
        _rectangle(block, -half_w, half_w, opposite_y, panel_face, attributes)
        x0, x1 = -half_w + frame_width, half_w - frame_width
        top_y = opposite_y + side * values["projection"]
        for a, b in (((x0, opposite_y), (x0, top_y)),
                     ((x0, top_y), (x1, top_y)),
                     ((x1, top_y), (x1, opposite_y))):
            block.add_line(a, b, dxfattribs=dashed)
        if style == WICKET_STYLE:
            hand = 1 if left else -1
            hinge_x, latch_x = (hand * (x * width - half_w) for x in WICKET_JAMBS)
            length = abs(latch_x - hinge_x)
            block.add_line((latch_x, opposite_y), (latch_x, panel_face), dxfattribs=attributes)
            _hinged_leaf(block, hinge_x, panel_face, length, min(leaf_thickness, length / 4),
                         left, side, dashed, length)
        return
    if style == "sliding_exterior":
        # A small stand-off is expressed as a fraction of the leaf thickness;
        # the adjustable frame_width becomes the overlap at the opening edge.
        near_y = face_y + side * leaf_thickness / 4
        far_y = near_y + side * leaf_thickness
        center_y = (near_y + far_y) / 2
        if left:
            x0, x1 = -half_w - clear_width, -half_w + frame_width
            a, b = (x1, center_y), (half_w, center_y)
        else:
            x0, x1 = half_w - frame_width, half_w + clear_width
            a, b = (-half_w, center_y), (x0, center_y)
        _rectangle(block, x0, x1, near_y, far_y, attributes)
        block.add_line(a, b, dxfattribs=dashed)
        return
    if style == "sliding_wardrobe" and values.get("wardrobe_style_version") == 3:
        # Both frames and the actual track assembly are centered in the wall.
        # Hinge metadata is retained only for older schemas; sliding leaves
        # need no hand. Side reverses the alternating front/back tracks.
        for low, high in ((-half_w, -half_w + frame_width),
                          (half_w - frame_width, half_w)):
            _rectangle(block, low, high, -half_t, half_t, attributes)
        count, length = wardrobe["leaf_count"], wardrobe["leaf_width"]
        inner_left, inner_right = -half_w + frame_width, half_w - frame_width
        step = 0 if count == 1 else (clear_width - length) / (count - 1)
        for index in range(count):
            low = inner_left + index * step
            high = inner_right if index == count - 1 else low + length
            if not left:
                low,high=-high,-low
            if count == 1:
                near_y, far_y = leaf_thickness / 2, -leaf_thickness / 2
            else:
                near_y = side * (wardrobe_depth / 2 - (index % 2) * leaf_thickness * 1.25)
                far_y = near_y - side * leaf_thickness
            _rectangle(block, low, high, near_y, far_y, attributes)
        for y in (-half_t, half_t):
            block.add_line((-half_w, y), (half_w, y),
                           dxfattribs={"layer": "0", "color": 256,
                                       "linetype": "CONTINUOUS"})
        return
    if style == "hinged_wardrobe":
        # The jambs fill the wall depth, while every pivot stays on its axis.
        # Side changes the swing only; it never shifts the frame to a face.
        for low, high in ((-half_w, -half_w + frame_width),
                          (half_w - frame_width, half_w)):
            _rectangle(block, low, high, -half_t, half_t, attributes)
        count, length = wardrobe["leaf_count"], wardrobe["leaf_width"]
        inner_left, inner_right = -half_w + frame_width, half_w - frame_width
        for index in range(count):
            # Paired panels meet at the centre of their closed spans. An odd
            # last panel is unpaired; reversing the hand mirrors the complete
            # arrangement, including the end carrying that unpaired panel.
            leaf_left = index % 2 == 0
            cell_start = inner_left + index * length
            cell_end = inner_right if index == count - 1 else inner_left + (index + 1) * length
            hinge_x = cell_start if leaf_left else cell_end
            if not left:
                hinge_x, leaf_left = -hinge_x, not leaf_left
            if values.get("wardrobe_style_version", 1) == 2:
                _wardrobe_leaf_twenty(block, hinge_x, length, leaf_thickness,
                                     leaf_left, side, attributes)
            else:
                # Missing version identifies the original 90-degree symbol.
                # Keep its entity order/coordinates for strict DXF validation.
                _hinged_leaf(block, hinge_x, 0.0, length, leaf_thickness,
                             leaf_left, side, attributes, length)
        if values.get("wardrobe_style_version", 1) == 2:
            for y in (-half_t, half_t):
                block.add_line((-half_w, y), (half_w, y),
                               dxfattribs={"layer": "0", "color": 8,
                                           "linetype": "CONTINUOUS"})
        return
    depth = (wardrobe_depth if style == "sliding_wardrobe" else
             frame_width if style in _SIDE_PANELS else
             thickness / 3 if style in _ENTRANCES else thickness)
    inner_y = face_y - side * depth
    # Separate closed rectangles leave the whole clear passage unobstructed.
    for low, high in ((-half_w, -half_w + frame_width),
                      (half_w - frame_width, half_w)):
        _rectangle(block, low, high, face_y, inner_y, attributes)
    if style == "sliding_wardrobe":
        if wardrobe is not None:
            # One leaf uses the front track. Further leaves alternate between
            # the same two tracks; the last outer edge meets the right jamb
            # exactly rather than accumulating a many-leaf rounding error.
            inner_left = -half_w + frame_width
            inner_right = half_w - frame_width
            count, length = wardrobe["leaf_count"], wardrobe["leaf_width"]
            step = 0 if count == 1 else (clear_width - length) / (count - 1)
            for index in range(count):
                low = inner_left + index * step
                high = inner_right if index == count - 1 else low + length
                near_y = face_y - side * (index % 2) * leaf_thickness * 1.25
                _rectangle(block, low, high, near_y,
                           near_y - side * leaf_thickness, attributes)
            return
        # Closed, overlapping leaves stay inside the clear opening, in two
        # parallel tracks at the selected wall face. The frame width fixes
        # the central overlap; both leaf lengths grow equally with the hole.
        inner_left, inner_right = -half_w + frame_width, half_w - frame_width
        overlap_half = frame_width / 2
        gap = leaf_thickness / 4
        _rectangle(block, inner_left, overlap_half,
                   face_y, face_y - side * leaf_thickness, attributes)
        _rectangle(block, -overlap_half, inner_right,
                   face_y - side * (leaf_thickness + gap), inner_y, attributes)
        return
    if style == "elevator":
        # Two closed panels meet centrally and slide away from one another.
        # The short arrows stay inside each leaf and the entire symbol stays
        # inside the opening. Hinge metadata is retained for schema stability
        # but has no geometric effect on this symmetric door.
        inner_left, inner_right = -half_w + frame_width, half_w - frame_width
        back_y = face_y - side * leaf_thickness
        for low, high, direction in ((inner_left, 0, -1), (0, inner_right, 1)):
            _rectangle(block, low, high, face_y, back_y, attributes)
            mid_x, mid_y = (low + high) / 2, (face_y + back_y) / 2
            half_arrow = (high - low) / 4
            tail = (mid_x - direction * half_arrow, mid_y)
            tip = (mid_x + direction * half_arrow, mid_y)
            head = min(leaf_thickness * 0.35, half_arrow * 0.4)
            block.add_line(tail, tip, dxfattribs=attributes)
            for sign in (-1, 1):
                block.add_line(tip, (tip[0] - direction * head, mid_y + sign * head),
                               dxfattribs=attributes)
        return
    if style in _SIDE_PANELS:
        # The fixed pane is opposite the hinged jamb. The movable leaf and
        # three profiles retain their sizes when the overall opening grows.
        inner_left, inner_right = -half_w + frame_width, half_w - frame_width
        hinge_x = inner_left if left else inner_right
        leaf_end = hinge_x + (values["leaf_width"] if left else -values["leaf_width"])
        low, high = (leaf_end, leaf_end + frame_width) if left else (leaf_end - frame_width, leaf_end)
        _rectangle(block, low, high, face_y, inner_y, attributes)
        fixed_left, fixed_right = (high, inner_right) if left else (inner_left, low)
        if style==SIDE_WINDOWS[1]:
            mid=(fixed_left+fixed_right)/2
            overlap=min(frame_width/3.,(fixed_right-fixed_left)/6.)
            rail=(face_y+inner_y)/2.
            _rectangle(block,fixed_left,mid+overlap,face_y,rail,attributes)
            _rectangle(block,mid-overlap,fixed_right,rail,inner_y,attributes)
        else:
            _rectangle(block,fixed_left,fixed_right,face_y,inner_y,attributes)
        block.add_line((-half_w, -face_y), (half_w, -face_y), dxfattribs=attributes)
        _hinged_leaf(block, hinge_x, face_y, values["leaf_width"], leaf_thickness,
                     left, side, attributes, values["leaf_width"])
        return
    if style == "sliding_interior_double":
        # Split the clear span equally, then retain the single-leaf style's
        # one-frame overlap at each jamb. Each leaf is C/2 + F = W/2 long,
        # never C + F; its open tip projects F past the inner jamb. Shifting
        # each leaf toward the center by C/2 - F would make them meet at X=0
        # while overlapping their outer jambs by exactly F.
        inner_left, inner_right = -half_w + frame_width, half_w - frame_width
        left_end, right_start = inner_left + frame_width, inner_right - frame_width
        for low, high in ((inner_left - clear_width / 2, left_end),
                          (right_start, inner_right + clear_width / 2)):
            _rectangle(block, low, high, -leaf_thickness / 2, leaf_thickness / 2, attributes)
        block.add_line((left_end, 0), (right_start, 0), dxfattribs=dashed)
        return
    if style == "sliding_interior":
        inner_left, inner_right = -half_w + frame_width, half_w - frame_width
        if left:
            x0, x1 = inner_left - clear_width, inner_left + frame_width
            a, b = (x1, 0), (inner_right, 0)
        else:
            x0, x1 = inner_right - frame_width, inner_right + clear_width
            a, b = (inner_left, 0), (x0, 0)
        _rectangle(block, x0, x1, -leaf_thickness / 2, leaf_thickness / 2, attributes)
        block.add_line(a, b, dxfattribs=dashed)
        return
    if style in _ENTRANCES:
        # Entrance threshold is on the opposite wall face, not on the swing
        # face or through the interior of the clear passage.
        block.add_line((-half_w, -face_y), (half_w, -face_y), dxfattribs=attributes)
    if style in ("interior_double", "interior_double_glazed"):
        for is_left in (True, False):
            hinge_x = -half_w + frame_width if is_left else half_w - frame_width
            _hinged_leaf(block, hinge_x, face_y, clear_width / 2, leaf_thickness,
                         is_left, side, attributes, clear_width,
                         glazed=style == "interior_double_glazed")
    else:
        hinge_x = -half_w + frame_width if left else half_w - frame_width
        _hinged_leaf(block, hinge_x, face_y, clear_width, leaf_thickness,
                     left, side, attributes, clear_width,
                     glazed=style == "interior_glazed")


class LinetypeResource:
    """Create only our missing dashed definition; undo only an unused addition."""

    def __init__(self):
        self.created = False

    def create(self, document, needed):
        self.created = bool(needed and LINETYPE_NAME not in document.doc.linetypes)
        if self.created:
            document.doc.linetypes.add(
                LINETYPE_NAME, pattern=list(LINETYPE_PATTERN),
                description="Architecture door swing; scale follows clear width")

    def undo(self, document):
        if not self.created or LINETYPE_NAME not in document.doc.linetypes:
            return
        from core.cleanup import used_linetypes

        if LINETYPE_NAME not in used_linetypes(document.doc):
            document.doc.linetypes.remove(LINETYPE_NAME)
