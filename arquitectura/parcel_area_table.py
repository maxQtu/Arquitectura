# SPDX-License-Identifier: GPL-3.0-or-later
"""Cuadro de superficies de parcela: cálculo y texto.

Flujo definido por Alfonso: una o varias calificaciones (nombre y polilínea
cerrada cada una), cesión a ayuntamiento opcional, ocupación de la vivienda
y, si hay tratamiento de parcela, acceso peatonal, acceso de vehículos y
terrazas, piscina y acera perimetral opcionales.

Operaciones (ejemplo de Alfonso): la superficie descontada y la destinada a
huerta se calculan sobre la **primera** calificación indicada (en su ejemplo
«RL»): descontada = primera calificación − ocupación (100 %); huerta =
descontada − acceso peatonal − acceso vehículos, con su % sobre la
descontada. Las terrazas, la piscina y la acera perimetral entran en el total de
tratamiento pero no se descuentan de la huerta. La parcela neta es la suma de las calificaciones;
la cesión se informa aparte y no se descuenta de la neta.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math

from core.commands import Command

from . import actions
from . import annotations
from .annotations import metres_per_unit, text_height
from .roomgeometry import room_boundary_geometry
from .textos import _t

APPID = "INGECAD_ARQ_PARCEL_TABLE"
TITLE = "CUADRO DE SUPERFICIES EN PARCELA"
# Título como texto de título (5 mm) sobre el cuerpo normal (3 mm): factor
# relativo MTEXT, así crece y encoge con la altura anotativa del cuadro.
TITLE_HEIGHT_FACTOR = 5.0 / 3.0

# Apartados opcionales del tratamiento, en el orden del cuadro.
TREATMENT_ITEMS = (
    ("acceso_peatonal", "ACCESO PEATONAL"),
    ("acceso_vehiculos", "ACCESO VEHICULOS"),
    ("terrazas", "TERRAZAS"),
    ("piscina", "PISCINA"),
    ("acera_perimetral", "ACERA PERIMETRAL"),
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
    ocupacion: tuple
    cesion: ParcelItem | None = None
    tratamiento: bool = False
    acceso_peatonal: ParcelItem | None = None
    acceso_vehiculos: ParcelItem | None = None
    terrazas: ParcelItem | None = None
    piscina: ParcelItem | None = None
    acera_perimetral: tuple = ()

    @property
    def ocupacion_area_m2(self):
        return math.fsum(item.area_m2 for item in self.ocupacion)

    @property
    def acera_perimetral_area_m2(self):
        return math.fsum(item.area_m2 for item in self.acera_perimetral)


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
    ocupacion_sel = selections.get("ocupacion")
    if ocupacion_sel is None:
        raise ValueError(_t("Selecciona las polilíneas de ocupación de la vivienda."))
    if hasattr(ocupacion_sel, "dxftype"):
        ocupacion_sel = (ocupacion_sel,)
    ocupacion = tuple(item(entity) for entity in ocupacion_sel)
    if not ocupacion:
        raise ValueError(_t("Selecciona las polilíneas de ocupación de la vivienda."))
    tratamiento = bool(selections.get("tratamiento"))
    acera_sel = selections.get("acera_perimetral") if tratamiento else None
    if hasattr(acera_sel, "dxftype"):
        acera_sel = (acera_sel,)
    acera = tuple(item(entity) for entity in acera_sel or ())
    data = ParcelData(
        qualifications=tuple(qualifications),
        ocupacion=ocupacion,
        cesion=item(selections.get("cesion")),
        tratamiento=tratamiento,
        acceso_peatonal=item(selections.get("acceso_peatonal")) if tratamiento else None,
        acceso_vehiculos=item(selections.get("acceso_vehiculos")) if tratamiento else None,
        terrazas=item(selections.get("terrazas")) if tratamiento else None,
        piscina=item(selections.get("piscina")) if tratamiento else None,
        acera_perimetral=acera,
    )
    compute(data)  # Validar operaciones antes de pedir el punto de inserción.
    return data


def compute(data):
    """Superficies derivadas del cuadro; error claro si no cuadran."""
    first = data.qualifications[0]
    descontada = first.area_m2 - data.ocupacion_area_m2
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
    treatment = []
    for key, label in TREATMENT_ITEMS:
        if key == "acera_perimetral":
            if data.acera_perimetral:
                treatment.append((label, data.acera_perimetral_area_m2))
        elif getattr(data, key) is not None:
            treatment.append((label, getattr(data, key).area_m2))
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
              f"{_area(data.ocupacion_area_m2)}",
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
    """Texto MTEXT del cuadro, con el título más grande que el cuerpo.

    El factor es relativo (``\\H...x``), no una altura absoluta: al cambiar
    la escala de anotación cambia ``char_height`` y el título conserva su
    proporción sobre el resto.
    """
    lines = table_lines(data)
    lines[0] = f"{{\\H{TITLE_HEIGHT_FACTOR:.4f}x;{TITLE}}}"
    return "\\P".join(lines)


def _recipe_tags(data, factor, self_handle=None):
    def entry(item):
        return [item.handle, item.area_m2] if item is not None else None
    recipe = {
        "schema": 4, "type": "parcel-area-table", "self": self_handle,
        "metres_per_unit": factor,
        "qualifications": [[q.name, q.handle, q.area_m2]
                           for q in data.qualifications],
        "ocupacion": [entry(item) for item in data.ocupacion],
        "cesion": entry(data.cesion),
        "tratamiento": data.tratamiento,
        "acceso_peatonal": entry(data.acceso_peatonal),
        "acceso_vehiculos": entry(data.acceso_vehiculos),
        "terrazas": entry(data.terrazas),
        "piscina": entry(data.piscina),
        "acera_perimetral": [entry(item) for item in data.acera_perimetral],
    }
    raw = json.dumps(recipe, ensure_ascii=False, separators=(",", ":"))
    return [(1000, raw[i:i + 240]) for i in range(0, len(raw), 240)]


def read_recipe(entity):
    try:
        if entity is None or not entity.has_xdata(APPID):
            return None
        raw = "".join(tag.value for tag in entity.get_xdata(APPID)
                      if tag.code == 1000)
        recipe = json.loads(raw)
        if (isinstance(recipe, dict)
                and recipe.get("type") == "parcel-area-table"
                and recipe.get("schema") in (2, 3, 4)):
            return recipe
    except Exception:
        pass
    return None


def data_from_recipe(document, recipe, factor=None):
    """Recalcula superficies desde las polilíneas vivas de la receta."""
    factor = metres_per_unit(document) if factor is None else float(factor)
    seen = set()

    def entity(handle):
        found = document.doc.entitydb.get(str(handle))
        if not _on_model(document, found):
            raise ValueError(_t(
                "Falta una polilínea del cuadro de superficies de parcela."))
        if str(handle) in seen:
            raise ValueError(_t(
                "Un polígono no puede estar en dos apartados del cuadro."))
        seen.add(str(handle))
        return found

    def item(entry):
        if entry is None:
            return None
        found = entity(entry[0])
        return ParcelItem(str(found.dxf.handle),
                          polygon_area_m2(document, found, factor))

    qualifications = []
    for name, handle, *_rest in recipe.get("qualifications") or ():
        entry = item([handle])
        qualifications.append(Qualification(str(name), entry.handle, entry.area_m2))
    qualifications = tuple(qualifications)
    ocupacion_raw = recipe.get("ocupacion")
    if ocupacion_raw and isinstance(ocupacion_raw[0], (str, int, float)):
        ocupacion_raw = [ocupacion_raw]  # receta dev.79: una sola polilínea
    ocupacion = tuple(item(entry) for entry in ocupacion_raw or ())
    if not qualifications or not ocupacion:
        raise ValueError(_t("La receta del cuadro de parcela está incompleta."))
    tratamiento = bool(recipe.get("tratamiento"))
    acera_raw = recipe.get("acera_perimetral") if tratamiento else None
    if acera_raw and isinstance(acera_raw[0], (str, int, float)):
        acera_raw = [acera_raw]
    acera = tuple(item(entry) for entry in acera_raw or ())
    data = ParcelData(
        qualifications=qualifications, ocupacion=ocupacion,
        cesion=item(recipe.get("cesion")), tratamiento=tratamiento,
        acceso_peatonal=item(recipe.get("acceso_peatonal")) if tratamiento else None,
        acceso_vehiculos=item(recipe.get("acceso_vehiculos")) if tratamiento else None,
        terrazas=item(recipe.get("terrazas")) if tratamiento else None,
        piscina=item(recipe.get("piscina")) if tratamiento else None,
        acera_perimetral=acera)
    compute(data)
    return data


@dataclass(frozen=True)
class ParcelChange:
    entity: object
    text: str
    tags: tuple
    height: float
    fingerprint: tuple


@dataclass
class ParcelUpdatePlan:
    changes: tuple
    statuses: dict
    warnings: tuple
    _drawing: object = None


def _fingerprint(entity):
    try:
        tags = tuple((tag.code, tag.value) for tag in entity.get_xdata(APPID))
    except Exception:
        tags = ()
    return (entity.text, entity.dxf.get("char_height"), tags)


def parcel_update_plan(document, *, _candidates=None):
    """Plan de solo lectura: texto y altura según polilíneas y escala."""
    changes, statuses, warnings = [], {}, []
    if _candidates is not None:
        try:
            candidates = _candidates.tagged(APPID)
        except Exception:
            candidates = document.doc.modelspace()
    else:
        candidates = document.doc.modelspace()
    factor = metres_per_unit(document)
    for entity in candidates:
        if entity.dxftype() != "MTEXT" or not _on_model(document, entity):
            continue
        recipe = read_recipe(entity)
        if recipe is None:
            continue
        if recipe.get("self") and str(recipe["self"]) != str(entity.dxf.handle):
            statuses[entity.dxf.handle] = "copy"
            continue
        try:
            data = data_from_recipe(document, recipe, factor)
            text = table_text(data)
            height = text_height(document, metres_per_unit=factor)
            tags = tuple(_recipe_tags(data, factor, entity.dxf.handle))
        except Exception:
            statuses[entity.dxf.handle] = "invalid"
            warnings.append(_t(
                "Un cuadro de superficies de parcela no se ha podido "
                "actualizar: revisa sus polilíneas."))
            continue
        layer = entity.dxf.get("layer", "0")
        if layer in document.doc.layers and document.doc.layers.get(layer).is_locked():
            if text != entity.text or not math.isclose(
                    float(entity.dxf.get("char_height", 0)), height, rel_tol=1e-12):
                statuses[entity.dxf.handle] = "locked"
                warnings.append(_t(
                    "Un cuadro de superficies de parcela está en una capa "
                    "bloqueada y no se ha actualizado."))
            continue
        statuses[entity.dxf.handle] = "valid"
        if (text != entity.text or tags != _fingerprint(entity)[2]
                or not math.isclose(float(entity.dxf.get("char_height", 0)),
                                    height, rel_tol=1e-12)
                or not entity.has_xdata(annotations.APPID)):
            changes.append(ParcelChange(entity, text, tags, height,
                                        _fingerprint(entity)))
    return ParcelUpdatePlan(tuple(changes), statuses,
                            tuple(dict.fromkeys(warnings)), document.doc)


def apply_parcel_updates(document, plan):
    if document.doc is not plan._drawing or any(
            not change.entity.is_alive
            or _fingerprint(change.entity) != change.fingerprint
            for change in plan.changes):
        raise ValueError(_t("El cuadro de parcela cambió antes de actualizarlo."))
    created = [appid for appid in (APPID, annotations.APPID)
               if plan.changes and appid not in document.doc.appids]
    before = [(c.entity, c.entity.text, c.entity.dxf.get("char_height"),
               tuple((t.code, t.value) for t in c.entity.get_xdata(APPID))
               if c.entity.has_xdata(APPID) else None,
               tuple((t.code, t.value) for t in c.entity.get_xdata(annotations.APPID))
               if c.entity.has_xdata(annotations.APPID) else None)
              for c in plan.changes]
    try:
        for appid in created:
            document.doc.appids.add(appid)
        for change in plan.changes:
            change.entity.text = change.text
            change.entity.dxf.char_height = change.height
            change.entity.set_xdata(APPID, change.tags)
            annotations.annotate_text(
                change.entity, metres_per_unit=metres_per_unit(document))
    except Exception:
        for entity, text, height, tags, text_tags in reversed(before):
            entity.text = text
            entity.dxf.char_height = height
            if tags:
                entity.set_xdata(APPID, tags)
            elif entity.has_xdata(APPID):
                entity.discard_xdata(APPID)
            if text_tags:
                entity.set_xdata(annotations.APPID, text_tags)
            elif entity.has_xdata(annotations.APPID):
                entity.discard_xdata(annotations.APPID)
        raise
    if plan.changes:
        document.dirty = True
    return tuple(change.entity for change in plan.changes)


def refresh_parcel_tables(document):
    plan = parcel_update_plan(document)
    apply_parcel_updates(document, plan)
    return plan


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
        return _recipe_tags(self.data, self.factor,
                            self.entity.dxf.handle if self.entity else None)

    def do(self, document):
        actions._check_layers(document, ("label",))
        for appid in (APPID, annotations.APPID):
            if appid not in document.doc.appids:
                document.doc.appids.add(appid)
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
            annotations.annotate_text(self.entity,
                                      metres_per_unit=self.factor)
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
        if self._created_appid:
            for appid in (APPID, annotations.APPID):
                if appid in document.doc.appids and not any(
                        e.has_xdata(appid)
                        for block in document.doc.blocks for e in block):
                    document.doc.appids.remove(appid)
            self._created_appid = False
        document.dirty = True
