# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only source selection followed by one undoable annotation insertion."""
from __future__ import annotations
from .textos import _t

from core.i18n import tr
from tools.base import Tool
from . import actions, annotations, quantities
from .tools import _default_scale, _document, _report


class _QuantityTool(Tool):
    wants_selection = True
    modifies_selection = False
    automatic_units = False

    def start(self):
        self.name = self.command_name
        self._stage = "select"
        try:
            self._doc = _document(self.ctx)
            actions._check_modelspace(self._doc)
            actions._check_layers(self._doc, ("label",))
            self._factor = (annotations.metres_per_unit(self._doc) if self.automatic_units
                            else _default_scale(self.ctx, self._doc))
            if self._factor is None:
                self.ctx.finish()
                return
            from .roomwatch import ensure_room_watch
            ensure_room_watch(getattr(self.ctx.services, "window", None), refresh=False)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()

    def ortho_applies(self):
        return False

    def on_point(self, point):
        if self._stage != "insert":
            return
        try:
            self.ctx.execute(self._command(point))
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(tr(self.success_message))
        self.ctx.finish()

    def on_option(self, text):
        return False

    def on_enter(self):
        if self._stage == "insert":
            self.prompt(self.insert_prompt)


class RoomSumTool(_QuantityTool):
    automatic_units = True
    command_name = "ARCHROOMSUM"
    insert_prompt = "Specify the insertion point of the associated area total:"
    success_message = "Associated room area total created."

    def selection_prompt(self):
        return tr("Select room boundaries or area labels to sum (Enter when done):")

    def on_selection(self, entities):
        try:
            self._sources = quantities.selected_rooms(self._doc, entities)
            total = quantities._sum_area(self._doc, self._sources)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.ctx.echo(tr("{count} rooms selected; total {area} m².",
                         count=len(self._sources), area=f"{total:.2f}"))
        self._stage = "insert"
        self.prompt(self.insert_prompt)

    def _command(self, point):
        return quantities.add_room_sum(self._doc, self._sources, point,
                                        metres_per_unit=self._factor)


class PolylineVerticesTool(_QuantityTool):
    command_name = "ARCHPOLYVERTICES"
    insert_prompt = "Specify the insertion point of the vertex coordinate list:"
    success_message = "Associated coordinate list and numbered vertex points created."

    def selection_prompt(self):
        return tr("Select one closed polyline for its vertex coordinates:")

    def on_selection(self, entities):
        selected = [entity for entity in entities if entity.dxftype() in ("LWPOLYLINE", "POLYLINE")]
        try:
            if len(selected) != 1:
                raise ValueError("Select exactly one closed polyline for the coordinate list.")
            quantities.polyline_vertices(self._doc, selected[0])
            self._source = selected[0]
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self._stage = "insert"
        self.prompt(self.insert_prompt)

    def _command(self, point):
        return quantities.add_polyline_vertices(self._doc, self._source, point,
                                                metres_per_unit=self._factor)


class RoomTableTool(_QuantityTool):
    """Select useful rooms, then separate constructed rooms, then place table."""
    automatic_units = True
    command_name = "ARCHROOMTABLE"
    insert_prompt = "Indica el punto superior izquierdo del cuadro de superficies:"
    success_message = "Cuadro de superficies vinculado creado."

    def selection_prompt(self):
        if self._stage == "built":
            return "Selecciona los contornos de superficie construida, uno por planta si procede (Intro para terminar u omitir):"
        return "Selecciona las estancias de superficie útil (contornos o rótulos; Intro para terminar):"

    def on_selection(self, entities):
        try:
            if self._stage == "select":
                # The native selection set is unordered; creation order is stable.
                self._useful = tuple(sorted(quantities.selected_rooms(self._doc, entities),
                                            key=lambda e: int(e.dxf.handle, 16)))
                self._stage = "built"
                self.ctx.echo(_t('{a0} estancias útiles seleccionadas.', a0=len(self._useful)))
                clear = getattr(self.ctx.services, "clear_selection", None)
                if clear is not None:
                    clear()
                request = getattr(self.ctx.services, "request_selection", None)
                if request is not None:
                    request()
                else:
                    self.prompt(self.selection_prompt())
                return
            if self._stage != "built":
                return
            self._built = tuple(sorted(quantities.selected_rooms(self._doc,entities),
                                       key=lambda e: int(e.dxf.handle,16))) if entities else ()
            if {e.dxf.handle for e in self._useful}.intersection(e.dxf.handle for e in self._built):
                raise ValueError("Selecciona los recintos de superficie construida por separado, sin repetir estancias útiles.")
            from .room_table_ui import configure
            result = configure(getattr(self.ctx.services,"window",None),self._doc,
                               (*self._useful,*self._built),len(self._useful),
                               "CUADRO DE SUPERFICIES – PLANTA BAJA")
            if result is None:
                self.ctx.finish()
                return
            self._title,self._groups,self._order = result
            self._command((0, 0))  # Validate before asking for an insertion point.
            self._stage = "insert"
            self.prompt(self.insert_prompt)
        except ValueError as exc:
            _report(self.ctx, exc)
            if self._stage == "built" and getattr(self.ctx.services, "request_selection", None):
                self.ctx.services.clear_selection()
                self.ctx.services.request_selection()
            else:
                self.ctx.finish()

    def _command(self, point):
        return quantities.add_room_table(self._doc, self._useful, self._built, point,
                                         title=self._title, metres_per_unit=self._factor,
                                         groups=self._groups, order=self._order)


class RoomSummaryTool(_QuantityTool):
    automatic_units = True
    command_name = "ARCHROOMSUMMARY"
    insert_prompt = "Indica el punto superior izquierdo del cuadro resumen:"
    success_message = "Cuadro resumen de superficies vinculado creado."

    def selection_prompt(self):
        return "Selecciona los cuadros de superficies o sus referencias externas (Intro para terminar):"

    def on_selection(self, entities):
        from . import room_summary
        from .room_summary_ui import configure
        try:
            pairs = room_summary.candidates(self._doc, entities, strict=True)
            if not pairs:
                raise ValueError("Selecciona cuadros de superficies vinculados o XREF que los contengan.")
            result = configure(getattr(self.ctx.services, "window", None), self._doc, pairs)
            if result is None:
                self.ctx.finish(); return
            self._pairs, self._title, self._total = result
            self._command((0, 0))
            self._stage = "insert"
            self.prompt(self.insert_prompt)
        except (ValueError, TypeError, ArithmeticError) as exc:
            _report(self.ctx, exc)
            self.ctx.finish()

    def _command(self, point):
        from .room_summary import add_summary
        return add_summary(self._doc, self._pairs, point, title=self._title,
                           total_label=self._total, metres_per_unit=self._factor)
