# SPDX-License-Identifier: GPL-3.0-or-later
"""Quick flat roofs from a source outline or a rectangle in the captured UCS."""
from __future__ import annotations
from .textos import _t

from core.i18n import tr
from tools.base import Tool

from . import actions, rectanglewalls
from .tools import _default_scale, _document, _report
from .tools_roofs import _outline_signature
from .roof_openings import document_holes


_PROMPTS = {
    "select": "Select a flat-roof polyline or [Rectangle] <Rectangle>:",
    "first": "Specify the first corner of the flat-roof rectangle:",
    "opposite": "Specify the opposite corner of the flat-roof rectangle:",
    "confirm": "Press Enter to create the flat roof [Contour]:",
}


class FlatRoofTool(Tool):
    wants_selection = False
    modifies_selection = False
    entity_picker = True

    def start(self):
        self.name = "ARCHFLATROOF"
        self._stage = "select"
        self._source = self._source_state = None
        self._points = self._geometry = self._first = None
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            actions._check_modelspace(self._doc)
            self._drawing = self._doc.doc
            self._space = self._doc.current_space().block_record_handle
            self._context = self._space_context()
            self._frame = self.ucs()
            self._axis = tuple(self._frame.vector_to_world(1., 0.))
            from .structure_catalog import take_dimensions
            dimensions = take_dimensions(self.ctx, self.name, self._doc)
            self._from_catalog = dimensions is not None
            # The catalog already resolved the drawing units. Do not ask twice
            # for unitless drawings; direct command calls keep their old workflow.
            self._factor = (dimensions[1] if dimensions is not None and len(dimensions) > 1
                            else _default_scale(self.ctx, self._doc))
            if self._factor is None:
                self._finish()
                return
        except ValueError as exc:
            _report(self.ctx, exc)
            self._finish()
            return
        self._peto_m = dimensions[0] if dimensions is not None else 1.0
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
        if force:
            from .flatroofs import flat_roof_from_polyline

            current = flat_roof_from_polyline(self._doc, self._source,
                                              metres_per_unit=self._factor, hole_petos=self._peto_m>0)
            if current.points != self._points:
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
        if stage == "confirm":
            self.ctx.echo(tr("Flat-roof preview: inward offsets 0.20 m and 0.25 m; inner band 0.05 m."))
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

    def _reset(self, stage):
        self._source = self._source_state = None
        self._points = self._geometry = self._first = None
        self._sync_selection()
        self._ask(stage)

    def _accept(self, geometry, source=None):
        self._source = source
        self._source_state = _outline_signature(source)
        self._points = geometry.points
        self._geometry = geometry
        self._sync_selection()
        if self._from_catalog:
            self._commit()
        else:
            self._ask("confirm")

    def _rectangle_geometry(self, point):
        from .flatroofs import flat_roof_geometry

        rectangle=rectanglewalls.rectangle_geometry(self._first,point,axis=self._axis)
        return flat_roof_geometry(rectangle.points,metres_per_unit=self._factor,
                                  holes=document_holes(self._doc,rectangle.points),
                                  hole_petos=self._peto_m>0)

    def on_enter(self):
        if self._stage == "done":
            return
        try:
            self._check_target()
            if self._stage == "select":
                self._reset("first")
            elif self._stage in ("first", "opposite"):
                self._ask(self._stage)
            elif self._stage == "confirm":
                self._commit()
        except ValueError as exc:
            _report(self.ctx, exc)

    def on_option(self, text):
        if self._stage == "done":
            return False
        try:
            self._check_target()
            if self._stage == "select" and self.option(text) == "R":
                self._reset("first")
                return True
            if self._stage == "confirm" and self.option(text) == "C":
                self._reset("select")
                return True
            return False
        except ValueError as exc:
            _report(self.ctx, exc)
            return True

    def on_point(self, point):
        if self._stage not in ("select", "first", "opposite"):
            return
        from .flatroofs import flat_roof_from_polyline

        try:
            self._check_target()
            if self._stage == "select":
                pick = getattr(self.ctx.services, "pick_entity", None)
                source = pick(point) if pick else None
                geometry = flat_roof_from_polyline(self._doc, source, metres_per_unit=self._factor, hole_petos=self._peto_m>0)
                self._accept(geometry, source)
                return
            point = rectanglewalls._point(point)
            if self._stage == "first":
                self._first = point
                self._ask("opposite")
                return
            self._accept(self._rectangle_geometry(point))
        except ValueError as exc:
            _report(self.ctx, exc)

    def _commit(self):
        from .flatroofactions import add_flat_roof

        self._check_target()
        self._check_source(force=True)
        command = add_flat_roof(self._doc, self._points, metres_per_unit=self._factor, peto_m=self._peto_m)
        self.ctx.execute(command)
        if command.geometry.hole_peto_contours:
            self.ctx.echo(_t('Petos alrededor de huecos: {a0}.', a0=len(command.geometry.hole_peto_contours)))
        elif command.geometry.holes:
            self.ctx.echo(_t('Huecos incorporados a la cubierta: {a0}.', a0=len(command.geometry.holes)))
        self.ctx.echo(_t("Cubierta plana creada."))
        self._finish()

    def preview_segments(self, cursor):
        if self._stage == "done":
            return []
        try:
            self._check_target()
            self._check_source()
            geometry = self._geometry
            if self._stage == "opposite":
                geometry = self._rectangle_geometry(cursor)
            return list(geometry.segments) if geometry is not None else []
        except (ValueError, ArithmeticError):
            return []
