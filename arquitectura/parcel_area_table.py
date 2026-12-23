# SPDX-License-Identifier: GPL-3.0-or-later
"""Cuadro de superficies de parcela: cálculo y texto.

Flujo definido por Alfonso: una o varias calificaciones (nombre y polilínea
cerrada cada una), cesión a ayuntamiento opcional, ocupación de la vivienda
y, si hay tratamiento de parcela, acceso peatonal, acceso de vehículos y
terrazas opcionales.

Operaciones (ejemplo de Alfonso): la superficie descontada y la destinada a
huerta se calculan sobre la **primera** calificación indicada (en su ejemplo
«RL»): descontada = primera calificación − ocupación (100 %); huerta =
descontada − acceso peatonal − acceso vehículos, con su % sobre la
descontada. Las terrazas entran en el total de tratamiento pero no se
descuentan de la huerta. La parcela neta es la suma de las calificaciones;
la cesión se informa aparte y no se descuenta de la neta.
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
TITLE = "CUADRO DE SUPERFICIES DE PARCELA"

# Apartados opcionales del tratamiento, en el orden del cuadro.
TREATMENT_ITEMS = (
    ("acceso_peatonal", "ACCESO PEATONAL"),
    ("acceso_vehiculos", "ACCESO VEHICULOS"),
    ("terrazas", "TERRAZAS"),
)


@dataclass(frozen=True)
class ParcelItem:
    handle: str
    area_m2: float


@dataclass(frozen=True)
class Qualification:
    name: str
    handle: str
    area_m2: float


@dataclass(frozen=True)
class ParcelData:
    qualifications: tuple
    ocupacion: ParcelItem
    cesion: ParcelItem | None = None
    tratamiento: bool = False
    acceso_peatonal: ParcelItem | None = None
    acceso_vehiculos: ParcelItem | None = None
    terrazas: ParcelItem | None = None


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


def collect_data(document, selections, factor=None):
    """Valida las selecciones del flujo y devuelve ``ParcelData``.

    ``selections``: dict con ``qualifications`` (tupla de pares
    nombre/entidad), ``ocupacion`` (entidad), ``cesion`` y los apartados de
    tratamiento (entidad o None) y ``tratamiento`` (bool). Un mismo polígono
    no puede usarse dos veces.
    """
    factor = metres_per_unit(document) if factor is None else float(factor)
    seen = set()

    def item(entity):
        if entity is None:
            return None
        handle = str(entity.dxf.handle)
        if handle in seen:
            raise ValueError(_t("Un polígono no puede estar en dos apartados del cuadro."))
        seen.add(handle)
        return ParcelItem(handle, polygon_area_m2(document, entity, factor))

    qualifications = []
    for name, entity in selections.get("qualifications") or ():
        name = str(name or "").strip()
        if not name:
            raise ValueError(_t("Indica el nombre de cada calificación."))
        if entity is None:
            raise ValueError(_t("Selecciona la polilínea de la calificación {name}.",
                                name=name))
        entry = item(entity)
        qualifications.append(Qualification(name, entry.handle, entry.area_m2))
    if not qualifications:
        raise ValueError(_t("Indica al menos una calificación de la parcela."))
    if selections.get("ocupacion") is None:
        raise ValueError(_t("Selecciona la polilínea de ocupación de la vivienda."))
    tratamiento = bool(selections.get("tratamiento"))
    data = ParcelData(
        qualifications=tuple(qualifications),
        ocupacion=item(selections["ocupacion"]),
        cesion=item(selections.get("cesion")),
        tratamiento=tratamiento,
        acceso_peatonal=item(selections.get("acceso_peatonal")) if tratamiento else None,
        acceso_vehiculos=item(selections.get("acceso_vehiculos")) if tratamiento else None,
        terrazas=item(selections.get("terrazas")) if tratamiento else None,
    )
    compute(data)  # Validar operaciones antes de pedir el punto de inserción.
    return data


def compute(data):
    """Superficies derivadas del cuadro; error claro si no cuadran."""
    first = data.qualifications[0]
    descontada = first.area_m2 - data.ocupacion.area_m2
    if descontada < -1e-9:
        raise ValueError(_t(
            "La ocupación supera la superficie de la calificación {name}.",
            name=first.name))
    descontada = max(descontada, 0.0)
    accesos = math.fsum(
        getattr(data, key).area_m2 for key, _label in TREATMENT_ITEMS[:2]
        if getattr(data, key) is not None)
    huerta = descontada - accesos
    if huerta < -1e-9:
        raise ValueError(_t(
            "Los accesos superan la superficie descontada la ocupada."))
    huerta = max(huerta, 0.0)
    treatment = [(label, getattr(data, key).area_m2)
                 for key, label in TREATMENT_ITEMS
                 if getattr(data, key) is not None]
    return {
        "descontada": descontada,
        "huerta": huerta,
        "huerta_percent": 100.0 * huerta / descontada if descontada else 0.0,
        "treatment": treatment,
        "treatment_total": math.fsum(area for _label, area in treatment),
        "neta": math.fsum(q.area_m2 for q in data.qualifications),
    }


def _area(value):
    return f"{value:.2f} m²"


def _percent(value):
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return f"({text}%)"


def table_lines(data):
    """Líneas del cuadro en el formato de Alfonso (sin líneas no aplicables)."""
    values = compute(data)
    first = data.qualifications[0]
    lines = [TITLE, ""]
    for qualification in data.qualifications:
        lines.append(
            f'SUPERFICIE DE PARCELA EN "{qualification.name}" = '
            f"{_area(qualification.area_m2)}")
    lines += ["",
              "OCUPACION DE LA VIVIENDA EN PARCELA = "
              f"{_area(data.ocupacion.area_m2)}",
              "", "",
              f'SUPERFICIE DE PARCELA DESCONTADA LA OCUPADA EN "{first.name}" = '
              f"{_area(values['descontada'])} (100%)",
              "", "",
              f'SUPERFICIE DESTINADA A HUERTA EN ZONA "{first.name}" = '
              f"{_area(values['huerta'])} {_percent(values['huerta_percent'])}"]
    if values["treatment"]:
        lines += ["", "", "TRATAMIENTO DE PARCELA"]
        lines += [f"{label} = {_area(area)}" for label, area in values["treatment"]]
        lines.append(
            f"TOTAL TRATAMIENTO DE PARCELA = {_area(values['treatment_total'])}")
    lines.append("")
    if data.cesion is not None:
        lines.append(f"SUPERFICIE DE CESION = {_area(data.cesion.area_m2)}")
    lines.append(f"PARCELA NETA = {_area(values['neta'])}")
    return lines


def table_text(data):
    return "\\P".join(table_lines(data))


class AddParcelAreaTableCommand(Command):
    """Inserta el cuadro como MTEXT, en un solo paso de deshacer."""

    name = "Cuadro superficies en parcela"
    needs_regen = True

    def __init__(self, document, selections, point, factor=None):
        actions._check_modelspace(document)
        actions._check_layers(document, ("label",))
        self.factor = metres_per_unit(document) if factor is None else float(factor)
        self.data = (selections if isinstance(selections, ParcelData)
                     else collect_data(document, selections, self.factor))
        self.point = (float(point[0]), float(point[1]))
        self.text = table_text(self.data)
        self.entity = None
        self._created_appid = False
        self._created_layer = False

    def _recipe_tags(self):
        def entry(item):
            return [item.handle, item.area_m2] if item is not None else None

        recipe = {
            "schema": 2, "type": "parcel-area-table",
            "metres_per_unit": self.factor,
            "qualifications": [[q.name, q.handle, q.area_m2]
                               for q in self.data.qualifications],
            "ocupacion": entry(self.data.ocupacion),
            "cesion": entry(self.data.cesion),
            "tratamiento": self.data.tratamiento,
            "acceso_peatonal": entry(self.data.acceso_peatonal),
            "acceso_vehiculos": entry(self.data.acceso_vehiculos),
            "terrazas": entry(self.data.terrazas),
        }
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
