# SPDX-License-Identifier: GPL-3.0-or-later
"""Cuadro de superficies en parcela: estructura y cálculo.

Esqueleto deliberadamente configurable. Alfonso irá definiendo los apartados
y operaciones definitivos; de momento la guía recoge polígonos cerrados en
cuatro pasos genéricos (parcela, a sumar, a restar e informativos), calcula
superficies y porcentajes sobre la parcela y monta un cuadro provisional.

El cuadro guarda en XDATA la receta (handles y paso de cada polígono) para
poder regenerarlo/actualizarlo cuando el formato quede cerrado. De momento
es una foto fija: si se mueve un polígono, hay que volver a generarlo.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math

from core.commands import Command

from . import actions
from .annotations import metres_per_unit, text_height
from .roomgeometry import room_boundary_geometry
from .textos import _t

APPID = "INGECAD_ARQ_PARCEL_TABLE"
TITLE = "CUADRO DE SUPERFICIES EN PARCELA"


@dataclass(frozen=True)
class ParcelStep:
    """Un paso de la guía: qué se indica y cómo entra en el cálculo."""

    key: str
    label: str
    prompt: str
    sign: int  # +1 suma, -1 resta, 0 solo informativo; la parcela es la base
    required: bool = False


# Apartados provisionales: cambiar esta tupla redefine la guía sin tocar la
# herramienta. Los definitivos los indicará Alfonso.
STEPS = (
    ParcelStep(
        "parcela", "Parcela",
        "Paso 1 de 4 · Selecciona el polígono cerrado de la parcela (Intro para terminar):",
        sign=0, required=True),
    ParcelStep(
        "sumar", "Superficies a sumar",
        "Paso 2 de 4 · Selecciona los polígonos a sumar (Intro para terminar u omitir):",
        sign=1),
    ParcelStep(
        "restar", "Superficies a restar",
        "Paso 3 de 4 · Selecciona los polígonos a restar (Intro para terminar u omitir):",
        sign=-1),
    ParcelStep(
        "informativas", "Superficies informativas",
        "Paso 4 de 4 · Selecciona los polígonos informativos, sin operar (Intro para terminar u omitir):",
        sign=0),
)


@dataclass(frozen=True)
class ParcelEntry:
    step: str
    handle: str
    area_m2: float


def _on_model(document, entity):
    return bool(entity is not None and getattr(entity, "is_alive", False)
                and entity.doc is document.doc
                and entity.dxf.get("owner") == document.doc.modelspace().block_record_handle)


def polygon_points_bulges(entity):
    """Vértices y bulges de una polilínea cerrada; error claro si no lo es."""
    if entity.dxftype() == "LWPOLYLINE":
        if not entity.closed:
            raise ValueError(_t("Selecciona polígonos cerrados (polilíneas cerradas)."))
        points = tuple((float(p[0]), float(p[1])) for p in entity.vertices_in_wcs())
        bulges = tuple(float(row[2]) for row in entity.get_points("xyb"))
    elif entity.dxftype() == "POLYLINE" and entity.is_2d_polyline:
        if not entity.is_closed:
            raise ValueError(_t("Selecciona polígonos cerrados (polilíneas cerradas)."))
        points = tuple((float(p[0]), float(p[1])) for p in entity.points_in_wcs())
        bulges = tuple(float(v.dxf.get("bulge", 0.0)) for v in entity.vertices)
    else:
        raise ValueError(_t("Selecciona polígonos cerrados (polilíneas cerradas)."))
    if points and points[0] == points[-1]:
        points, bulges = points[:-1], bulges[:-1]
    if len(points) < 3 or len(bulges) != len(points):
        raise ValueError(_t("Selecciona polígonos cerrados (polilíneas cerradas)."))
    return points, bulges


def polygon_area_m2(document, entity, factor=None):
    if not _on_model(document, entity):
        raise ValueError(_t("Selecciona polígonos del espacio modelo."))
    points, bulges = polygon_points_bulges(entity)
    area = room_boundary_geometry(points, bulges).area
    factor = metres_per_unit(document) if factor is None else float(factor)
    result = area * factor * factor
    if not math.isfinite(result) or result <= 0:
        raise ValueError(_t("Un polígono seleccionado no tiene superficie válida."))
    return result


def collect_entries(document, selections, factor=None):
    """Valida la selección por pasos y devuelve las entradas con superficie.

    ``selections``: dict paso -> entidades. Un mismo polígono no puede estar
    en dos pasos.
    """
    factor = metres_per_unit(document) if factor is None else float(factor)
    entries, seen = [], set()
    for step in STEPS:
        entities = tuple(selections.get(step.key) or ())
        if step.required and not entities:
            raise ValueError(_t("Indica al menos el polígono de la parcela."))
        for entity in entities:
            handle = str(entity.dxf.handle)
            if handle in seen:
                raise ValueError(_t("Un polígono no puede estar en dos pasos del cuadro."))
            seen.add(handle)
            entries.append(ParcelEntry(step.key, handle,
                                       polygon_area_m2(document, entity, factor)))
    return tuple(entries)


def summarise(entries):
    """Totales por paso, resultado provisional y base para porcentajes."""
    totals = {step.key: math.fsum(e.area_m2 for e in entries if e.step == step.key)
              for step in STEPS}
    signs = {step.key: step.sign for step in STEPS}
    result = totals.get("parcela", 0.0) + math.fsum(
        signs[key] * value for key, value in totals.items() if key != "parcela")
    return {"totals": totals, "result": result, "base": totals.get("parcela", 0.0)}


def _number(value):
    return f"{value:,.2f}".replace(",", "·").replace(".", ",").replace("·", ".")


def table_rows(entries):
    """Filas (concepto, superficie, % parcela) del cuadro provisional."""
    summary = summarise(entries)
    base = summary["base"]

    def percent(value):
        return f"{100.0 * value / base:.2f} %".replace(".", ",") if base else "—"

    rows = []
    for step in STEPS:
        group = [e for e in entries if e.step == step.key]
        if not group:
            continue
        rows.append((step.label.upper(), "", ""))
        for index, entry in enumerate(group, 1):
            rows.append((f"  {step.label} {index}", _number(entry.area_m2),
                         percent(entry.area_m2)))
        if len(group) > 1:
            rows.append((f"  Total {step.label.lower()}",
                         _number(summary["totals"][step.key]),
                         percent(summary["totals"][step.key])))
    rows.append(("RESULTADO PROVISIONAL (parcela + sumar − restar)",
                 _number(summary["result"]), percent(summary["result"])))
    return rows


def table_text(entries):
    rows = table_rows(entries)
    width = max(len(row[0]) for row in rows)
    lines = [TITLE, ""]
    for label, area, percent in rows:
        if area:
            lines.append(f"{label:<{width}}  {area:>12} m²  {percent:>8}")
        else:
            lines.append(label)
    return "\\P".join(lines)


class AddParcelAreaTableCommand(Command):
    """Inserta el cuadro provisional como MTEXT, en un solo paso de deshacer."""

    name = "Cuadro superficies en parcela"
    needs_regen = True

    def __init__(self, document, selections, point, factor=None):
        actions._check_modelspace(document)
        actions._check_layers(document, ("label",))
        self.factor = metres_per_unit(document) if factor is None else float(factor)
        self.entries = collect_entries(document, selections, self.factor)
        self.point = (float(point[0]), float(point[1]))
        self.text = table_text(self.entries)
        self.entity = None
        self._created_appid = False
        self._created_layer = False

    def _recipe_tags(self):
        recipe = {"schema": 1, "type": "parcel-area-table",
                  "metres_per_unit": self.factor,
                  "entries": [[e.step, e.handle] for e in self.entries]}
        raw = json.dumps(recipe, ensure_ascii=False, separators=(",", ":"))
        return [(1000, raw[i:i + 240]) for i in range(0, len(raw), 240)]

    def do(self, document):
        actions._check_layers(document, ("label",))
        if APPID not in document.doc.appids:
            document.doc.appids.add(APPID)
            self._created_appid = True
        layer, color = actions.LAYERS["label"]
        if layer not in document.doc.layers:
            document.doc.layers.add(layer, color=color)
            self._created_layer = True
        if self.entity is not None and self.entity.is_alive:
            document.doc.modelspace().add_entity(self.entity)
        else:
            try:
                height = text_height(document, metres_per_unit=self.factor)
            except Exception:
                height = 0.30 / self.factor
            self.entity = document.doc.modelspace().add_mtext(
                self.text,
                dxfattribs={"insert": self.point, "char_height": height,
                            "attachment_point": 1, "layer": layer})
            self.entity.set_xdata(APPID, self._recipe_tags())
        document.dirty = True

    def undo(self, document):
        if self.entity is not None and self.entity.is_alive:
            document.doc.modelspace().delete_entity(self.entity)
        if self._created_layer:
            layer = actions.LAYERS["label"][0]
            if (layer in document.doc.layers
                    and document.doc.header.get("$CLAYER", "0") != layer
                    and not any(e.dxf.get("layer", "0") == layer
                                for block in document.doc.blocks for e in block)):
                document.doc.layers.remove(layer)
            self._created_layer = False
        if self._created_appid and APPID in document.doc.appids:
            if not any(e.has_xdata(APPID)
                       for block in document.doc.blocks for e in block):
                document.doc.appids.remove(APPID)
            self._created_appid = False
        document.dirty = True
