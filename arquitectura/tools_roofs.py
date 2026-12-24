# SPDX-License-Identifier: GPL-3.0-or-later
"""Preview a sloped roof from a support polygon or two rectangle corners."""
from __future__ import annotations
from .textos import _t

import math

from core.i18n import tr
from tools.base import Tool

from . import actions, rectanglewalls
from .tools import _default_scale, _document, _report
from .roof_openings import document_holes


_PROMPTS = {
    "select": "Select a closed roof support polygon or [Rectangle] <Rectangle>:",
    "first": "Specify the first corner of the roof support rectangle:",
    "opposite": "Specify the opposite corner of the roof support rectangle:",
    "overhang": "Uniform roof overhang in drawing units <{value:g}>:",
    "slope": "Common roof slope in percent <{value:g}>:",
    "confirm": "Press Enter to create the sloped roof [Overhang/Slope/Contour/Annotations]:",
}


def _overhang_value(text):
    message = "Enter a finite roof overhang greater than or equal to zero."
    try:
        value = float(str(text).strip().replace(",", "."))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(message) from exc
    if not math.isfinite(value) or value < 0:
        raise ValueError(message)
    return value


def _slope_value(text):
    message = "Enter a finite roof slope percentage greater than zero."
    value = str(text).strip()
    if value.endswith("%"):
        value = value[:-1].strip()
    try:
        value = float(value.replace(",", "."))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(message) from exc
    if not math.isfinite(value) or value <= 0:
        raise ValueError(message)
    return value


def _outline_signature(entity):
    """Read source geometry cheaply, without rebuilding its roof or DXF."""
    if entity is None or not getattr(entity, "is_alive", False):
        return None
    try:
        kind = entity.dxftype()
        attributes = entity.dxf
        elevation = attributes.get("elevation", 0. if kind == "LWPOLYLINE" else (0., 0., 0.))
        if kind == "POLYLINE":
            elevation = tuple(elevation)
            points = tuple(
                (id(vertex), vertex.is_alive, tuple(vertex.dxf.location),
                 vertex.dxf.get("bulge", 0.), vertex.dxf.get("flags", 0),
                 vertex.dxf.get("owner"), vertex.dxf.get("handle"))
                for vertex in entity.vertices)
        elif kind == "LWPOLYLINE":
            points = tuple(tuple(point) for point in entity.get_points("xyb"))
        else:
            return None
        return (id(entity.doc), attributes.get("owner"), attributes.get("handle"),
                kind, attributes.get("flags", 0), elevation,
                tuple(attributes.get("extrusion", (0., 0., 1.))),
                attributes.get("thickness", 0.), points)
    except (AttributeError, TypeError, ValueError):
        return None


def roof_layer_color_command(ctx, *args):
    """Explicit color maintenance for existing drawings, with one undo."""
    from .roofactions import ROOF_LAYER, update_roof_layer_color

    document = ctx.document
    if document is None:
        _report(ctx, ValueError("Open a drawing first."))
        return
    if ROOF_LAYER not in document.doc.layers:
        ctx.echo(tr("The roof layer does not exist."))
        return
    try:
        command = update_roof_layer_color(document)
        if command is None:
            ctx.echo(tr("The roof layer already uses color 153."))
            return
        ctx.execute(command)
    except ValueError as exc:
        _report(ctx, exc)
        return
    ctx.echo(tr("Roof layer color updated to 153."))


class SlopedRoofTool(Tool):
    """Read the support outline, set overhang and grade, then confirm once."""

    wants_selection = False
    modifies_selection = False
    entity_picker = True

    def start(self):
        self.name = "ARCHSLOPEDROOF"
        self._stage = "select"
        self._source = None
        self._source_state = None
        self._points = None
        self._geometry = None
        self._first = None
        self._overhang = 0.0
        self._slope = 30.0
        self._roof_type = 4
        self._direction = None
        self._inclined_slab_m = 0.
        self._annotations = True
        self._hatch = False
        self._editing = False
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            actions._check_modelspace(self._doc)
            self._drawing = self._doc.doc
            self._space = self._doc.current_space().block_record_handle
            self._context = self._space_context()
            self._frame = self.ucs()
            self._axis = tuple(self._frame.vector_to_world(1.0, 0.0))
            from .structure_catalog import take_dimensions
            dimensions = take_dimensions(self.ctx, self.name, self._doc)
            self._from_catalog = dimensions is not None
            # The catalog already resolved the drawing units. Do not ask twice
            # for unitless drawings; direct command calls keep their old workflow.
            self._factor = (dimensions[3] if dimensions is not None and len(dimensions) > 3
                            else _default_scale(self.ctx, self._doc))
            if self._factor is None:
                self._finish()
                return
        except ValueError as exc:
            _report(self.ctx, exc)
            self._finish()
            return
        if dimensions is not None:
            self._slope, self._overhang, self._roof_type = dimensions[:3]
            self._direction = dimensions[4] if len(dimensions) > 4 else None
            self._inclined_slab_m = dimensions[5] if len(dimensions) > 5 else 0.
            self._hatch = dimensions[6] if len(dimensions) > 6 else False
        self._sync_selection()
        self._ask("select")

    def _space_context(self):
        return (getattr(self._doc, "edit_block", None),
                getattr(self._doc, "active_layout", None))

    def _check_target(self):
        if (_document(self.ctx) is not self._doc or self._doc.doc is not self._drawing
                or self._space_context() != self._context
                or self._doc.current_space().block_record_handle != self._space):
            raise ValueError("Continue creating the roof in the original Model drawing.")
        actions._check_modelspace(self._doc)

    def _check_source(self, *, force=False):
        if self._source is None:
            return
        if _outline_signature(self._source) != self._source_state:
            raise ValueError("The roof support outline changed. Select its contour again.")
        if not force:
            return
        from .roof_types import from_polyline as roof_from_polyline

        current = roof_from_polyline(self._doc, self._source,
                                     overhang=self._overhang, slope_percent=self._slope, roof_type=self._roof_type, direction=self._direction)
        if tuple(current.points) != self._points:
            raise ValueError("The roof support outline changed. Select its contour again.")

    def _sync_selection(self, *, clear=False):
        services = self.ctx.services
        if services is None or not hasattr(services, "selection"):
            return
        source = self._source
        services.selection = ({source.dxf.handle}
                              if not clear and source is not None
                              and getattr(source, "is_alive", False) else set())
        emit = getattr(getattr(services, "changed", None), "emit", None)
        if emit is not None:
            emit()

    def _ask(self, stage):
        self._stage = stage
        self.entity_picker = stage == "select"
        self.last_point = self._first if stage == "opposite" else None
        if stage in ("overhang", "slope"):
            self.prompt(_PROMPTS[stage], value=(self._overhang if stage == "overhang"
                                               else self._slope))
            return
        if stage == "confirm":
            self.ctx.echo(tr("Roof preview: {count} slopes; overhang {overhang:g}; slope {slope:g}%; annotations: {status}.",
                             count=len(self._geometry.faces), overhang=self._overhang, slope=self._slope,
                             status=tr("Yes") if self._annotations else tr("No")))
        self.prompt(_PROMPTS[stage])

    def _finish(self):
        if self._stage == "done":
            return
        self._stage = "done"
        self.entity_picker = False
        self.last_point = None
        self._geometry = None
        self._sync_selection(clear=True)
        self.ctx.finish()

    def ortho_applies(self):
        return False

    def on_cancel(self):
        self._finish()

    def _rectangle(self):
        self._source = None
        self._source_state = None
        self._points = self._geometry = self._first = None
        self._sync_selection()
        self._ask("first")

    def _accept_outline(self, geometry, source=None):
        self._source = source
        self._source_state = _outline_signature(source)
        self._points = tuple(geometry.points)
        self._geometry = geometry
        self._sync_selection()
        if self._from_catalog:
            self._commit()
        else:
            self._ask("confirm" if self._editing else "overhang")

    def _accept_parameter(self, stage, text=None):
        from .roof_types import geometry as roof_geometry

        self._check_target()
        self._check_source()
        overhang, slope = self._overhang, self._slope
        if text is not None:
            if stage == "overhang":
                overhang = _overhang_value(text)
            else:
                slope = _slope_value(text)
        geometry = roof_geometry(self._points, overhang=overhang, slope_percent=slope, roof_type=self._roof_type, direction=self._direction,holes=document_holes(self._doc,self._points))
        self._overhang, self._slope, self._geometry = overhang, slope, geometry
        self._ask("slope" if stage == "overhang" and not self._editing else "confirm")

    def on_enter(self):
        if self._stage == "done":
            return
        try:
            self._check_target()
            if self._stage == "select":
                self._rectangle()
            elif self._stage in ("first", "opposite"):
                self._ask(self._stage)
            elif self._stage in ("overhang", "slope"):
                self._accept_parameter(self._stage)
            elif self._stage == "confirm":
                self._commit()
        except ValueError as exc:
            _report(self.ctx, exc)

    def on_option(self, text):
        if self._stage == "done":
            return False
        try:
            self._check_target()
            if self._stage == "select":
                if self.option(text) != "R":
                    return False
                self._rectangle()
                return True
            if self._stage in ("overhang", "slope"):
                self._accept_parameter(self._stage, text)
                return True
            if self._stage != "confirm":
                return False
            option = self.option(text)
            if option not in ("O", "S", "C", "A"):
                return False
            self._editing = True
            if option in ("O", "S"):
                self._ask("overhang" if option == "O" else "slope")
            elif option == "C":
                self._source = None
                self._source_state = None
                self._points = self._geometry = self._first = None
                self._sync_selection()
                self._ask("select")
            else:
                self._annotations = not self._annotations
                self._ask("confirm")
            return True
        except ValueError as exc:
            _report(self.ctx, exc)
            return True

    def on_point(self, point):
        if self._stage not in ("select", "first", "opposite"):
            return
        from .roof_types import from_polyline as roof_from_polyline, geometry as roof_geometry

        try:
            self._check_target()
            if self._stage == "select":
                pick = getattr(self.ctx.services, "pick_entity", None)
                source = pick(point) if pick else None
                geometry = roof_from_polyline(self._doc, source,
                                               overhang=self._overhang,
                                               slope_percent=self._slope, roof_type=self._roof_type, direction=self._direction)
                self._accept_outline(geometry, source)
                return
            point = rectanglewalls._point(point)
            if self._stage == "first":
                self._first = point
                self._ask("opposite")
                return
            rectangle = rectanglewalls.rectangle_geometry(self._first, point, axis=self._axis)
            geometry = roof_geometry(rectangle.points, overhang=self._overhang,
                                     slope_percent=self._slope, roof_type=self._roof_type, direction=self._direction,holes=document_holes(self._doc,rectangle.points))
            self._accept_outline(geometry)
        except ValueError as exc:
            _report(self.ctx, exc)

    def _commit(self):
        from .roofactions import add_sloped_roof

        self._check_target()
        self._check_source(force=True)
        command = add_sloped_roof(self._doc, self._points, overhang=self._overhang,
                                  slope_percent=self._slope, roof_type=self._roof_type, direction=self._direction, annotations=self._annotations,
                                  metres_per_unit=self._factor, inclined_slab_m=self._inclined_slab_m,
                                  hatch=self._hatch)
        self.ctx.execute(command)
        if command.geometry.holes: self.ctx.echo(_t('Huecos incorporados a la cubierta: {a0}.', a0=len(command.geometry.holes)))
        self.ctx.echo(tr("Sloped roof created with {count} slopes at {value:g}%.",
                         count=len(command.geometry.faces), value=self._slope))
        self._finish()

    def preview_segments(self, cursor):
        if self._stage == "done":
            return []
        try:
            self._check_target()
            self._check_source()
            geometry = self._geometry
            if self._stage == "opposite":
                from .roof_types import geometry as roof_geometry

                rectangle = rectanglewalls.rectangle_geometry(self._first, cursor, axis=self._axis)
                geometry = roof_geometry(rectangle.points, overhang=self._overhang,
                                         slope_percent=self._slope, roof_type=self._roof_type, direction=self._direction,holes=document_holes(self._doc,rectangle.points))
            if geometry is None:
                return []
            segments = list(geometry.segments)
            from .annotations import text_height
            from .roof_plan_detail import plan_detail
            height=text_height(self._doc,self._factor,text_type='body') if self._annotations and self._hatch else 0.
            detail,hatching=plan_detail(geometry,self._factor,hatch=self._hatch,
                                       annotations=self._annotations,label_height=height)
            segments.extend(detail+hatching)
            if self._annotations:
                segments.extend(geometry.arrow_segments)
            return segments
        except (ValueError, ArithmeticError):
            return []


# Python callers of the previous prototype keep working; the menu exposes
# only SlopedRoofTool and its canonical command.
HippedRoofTool = SlopedRoofTool
