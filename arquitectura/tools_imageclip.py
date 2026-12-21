# SPDX-License-Identifier: GPL-3.0-or-later
"""ARCHIMAGECLIP: choose IMAGE then draw or pick a closed polygon."""
from __future__ import annotations
from .textos import _t

import math

from tools.base import Tool
from .imageclip import ClipImageCommand, point2, polyline_vertices, valid_polygon
from .tools import _document, _report


class ImageClipTool(Tool):
    command_name = "ARCHIMAGECLIP"
    entity_picker = True
    wants_selection = False
    modifies_selection = False

    def start(self):
        self.name = self.command_name
        self._stage = "image"
        self._image = None
        self._vertices = []
        self._source_polyline = None
        self.last_point = None
        self.entity_picker = True
        try:
            self._doc = _document(self.ctx)
            self._drawing = self._doc.doc
            self._space = self._doc.current_space()
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt("Recortar imagen: selecciona una imagen insertada:")

    def ortho_applies(self):
        return False

    def _check_context(self):
        if (_document(self.ctx) is not self._doc or
                self._doc.doc is not self._drawing or
                self._doc.current_space() is not self._space):
            raise ValueError("Termina el recorte en el mismo dibujo y espacio.")
        if self._image is not None:
            if not self._image.is_alive or self._image.doc is not self._drawing:
                raise ValueError("La imagen ya no está disponible.")
            if self._image.dxf.owner != self._space.layout_key:
                raise ValueError("La imagen se ha movido de espacio.")

    def _pick(self, point):
        picker = getattr(self.ctx.services, "pick_entity", None)
        return picker(point) if callable(picker) else None

    def on_point(self, point):
        try:
            self._check_context()
            if self._stage == "image":
                entity = self._pick(point)
                if entity is None or entity.dxftype() != "IMAGE" or not entity.is_alive:
                    raise ValueError("Selecciona una imagen ráster del dibujo, no un bloque ni una línea.")
                if entity.doc is not self._drawing or entity.dxf.owner != self._space.layout_key:
                    raise ValueError("Selecciona una imagen del espacio activo.")
                layer = self._drawing.layers.get(entity.dxf.get("layer", "0"))
                if layer is None or layer.is_locked():
                    raise ValueError("La capa de la imagen está bloqueada.")
                self._image = entity
                self.entity_picker = False
                self._stage = "vertices"
                self.prompt("Primer vértice del recorte [Polilínea]:")
                return
            if self._stage == "polyline":
                polyline = self._pick(point)
                if polyline is None or polyline.doc is not self._drawing or \
                        polyline.dxf.owner != self._space.layout_key:
                    raise ValueError("Selecciona una polilínea cerrada del espacio actual.")
                self._vertices = list(polyline_vertices(polyline))
                self._source_polyline = polyline
                self._stage = "confirm"
                self.entity_picker = False
                self.prompt("Contorno seleccionado. Pulsa Enter para recortar la imagen (Esc cancela):")
                return
            if self._stage != "vertices":
                return
            xy = point2(point)
            if self._vertices and math.dist(self._vertices[-1], xy) <= 1e-10:
                return
            if len(self._vertices) >= 3 and math.dist(self._vertices[0], xy) <= 1e-8:
                self._commit()
                return
            if len(self._vertices) >= 512:
                raise ValueError("Límite de 512 vértices alcanzado: pulsa Enter para cerrar.")
            self._vertices.append(xy)
            self.last_point = xy
            self.prompt("Siguiente vértice [Polilínea/Deshacer/Cerrar] (Enter cierra):")
        except (ValueError, TypeError, AttributeError) as exc:
            _report(self.ctx, exc)

    def on_option(self, text):
        token = str(text).strip().upper().lstrip("_")
        if self._stage == "vertices":
            if token in ("P", "POLILINEA", "POLILÍNEA"):
                if self._vertices:
                    _report(self.ctx, ValueError("Deshaz todos los vértices antes de seleccionar otra polilínea."))
                    return True
                self._stage = "polyline"
                self.entity_picker = True
                self.prompt("Selecciona una polilínea cerrada existente:")
                return True
            if token in ("U", "DESHACER"):
                if self._vertices:
                    self._vertices.pop()
                    self.last_point = self._vertices[-1] if self._vertices else None
                self.prompt("Siguiente vértice [Polilínea/Deshacer/Cerrar] (Enter cierra):"
                            if self._vertices else "Primer vértice del recorte [Polilínea]:")
                return True
            if token in ("C", "CERRAR"):
                self.on_enter()
                return True
        return False

    def on_enter(self):
        if self._stage in ("vertices", "confirm"):
            if len(self._vertices) < 3:
                _report(self.ctx, ValueError("Necesitas al menos tres vértices para el recorte."))
            else:
                self._commit()
        elif self._stage == "image":
            self.prompt("Selecciona una imagen existente para recortarla:")
        elif self._stage == "polyline":
            self.prompt("Selecciona una polilínea cerrada (Esc cancela):")

    def _commit(self):
        try:
            self._check_context()
            points = valid_polygon(self._vertices)
            command = ClipImageCommand(self._doc, self._image, points)
            self.ctx.execute(command)
        except (ValueError, TypeError, ArithmeticError) as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(_t("Imagen recortada con contorno poligonal (no destructivo)."))
        self._stage = "done"
        self.ctx.finish()

    def on_cancel(self):
        self._stage = "done"
        self.ctx.finish()

    def preview_segments(self, cursor):
        if self._stage != "vertices" or not self._vertices:
            return []
        try:
            c = point2(cursor)
        except ValueError:
            return []
        vertices = self._vertices
        return [(a, b) for a, b in zip(vertices, vertices[1:])] + \
               [(vertices[-1], c)] + ([(c, vertices[0])] if len(vertices) >= 2 else [])

    def overlay(self, cursor):
        if self._stage == "confirm" and len(self._vertices) >= 3:
            vertices = self._vertices
            return {"chosen": list(zip(vertices, vertices[1:] + vertices[:1]))}
        return {}
