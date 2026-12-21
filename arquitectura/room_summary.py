# SPDX-License-Identifier: GPL-3.0-or-later
"""Live summary of independent room tables, including direct attached XREFs.

Only the source table identity is persisted; areas are read from its original
room contours in physical square metres, never from rounded MTEXT or the
placement transform of an external drawing. External drawings are read-only.
"""
from __future__ import annotations
from .textos import _t

import json
import math
import re
from copy import deepcopy
from pathlib import Path
from core.commands import Command
from . import actions
from . import quantities as q

KIND = "room-summary"
DEFAULT_TITLE = "CUADRO RESUMEN DE SUPERFICIES"
DEFAULT_TOTAL = "TOTAL VIVIENDAS:"
MAX_UNITS = 2_147_483_647


def _line(value, maximum=160):
    value = str(value).strip()
    if not value or len(value) > maximum or any(ord(c) < 32 for c in value):
        raise ValueError(_t("Introduce un texto de una sola línea (máximo %d caracteres).") % maximum)
    return value


def _table(document, entity):
    data = q.quantity_data(entity) or {}
    refs = q._refs(q._tags(entity))
    if (not q._on_model(document, entity) or entity.dxftype() != "MTEXT"
            or data.get("type") != "room-table" or not data.get("group_id")
            or not refs or refs[0] != entity.dxf.handle):
        raise ValueError("El cuadro de superficies no tiene un vínculo válido.")
    count = data.get("useful_count")
    if (type(count) is not int or not 1 <= count <= len(refs)-1
            or len([h for h in refs[1:] if h != "0"]) != len(set(h for h in refs[1:] if h != "0"))):
        raise ValueError("Selección de recintos no válida.")
    return data, refs[1:], count


def _table_totals(document, entity, checks=None):
    data, handles, count = _table(document, entity)
    values = []
    for index, handle in enumerate(handles):
        source = q._get(document, handle)
        if source is not None and checks is not None:
            checks[handle] = source
        try:
            values.append(q._sum_area(document, (source,), gross=index>=count))
        except (ValueError, TypeError, ArithmeticError, AttributeError, KeyError):
            values.append(None)
    return data, q._surface_total(values[:count]), q._surface_total(values[count:]), any(v is None for v in values)


def _name(data, index):
    title = str(data.get("title") or "").strip()
    title = re.sub(r"^CUADRO\s+DE\s+SUPERFICIES\s*[-–—:]?\s*", "", title, flags=re.I)
    if title.casefold().startswith("planta "):
        title = "Vivienda " + title.lower()
    return " ".join(title.split())[:160] or f"Vivienda {index+1}"


def _xref(document, entity, spec=None):
    from core import xrefs
    if not q._on_model(document, entity) or not xrefs.is_xref_insert(entity):
        raise ValueError("Referencia externa no disponible.")
    block = document.doc.blocks.get(entity.dxf.name)
    if (block is None or (spec is not None and
            (spec.get("xref") != block.name or spec.get("block") != str(block.block_record_handle)))):
        raise ValueError("La referencia externa ha sido sustituida.")
    path = xrefs.resolve_path(getattr(document, "path", None), xrefs.xref_path_of(block))
    if path is None or block.name in xrefs.unloaded(document):
        raise ValueError("Referencia externa ausente o descargada.")
    child = xrefs.referenced_for_insert(document, entity)
    if child is None or child.doc is document.doc:
        raise ValueError("No se puede leer la referencia externa.")
    return child, block, str(Path(path).resolve())


def _source_spec(document, root, table, child=None, block=None):
    owner = child or document
    data, _, _ = _table(owner, table)
    spec = {"group": data["group_id"], "fallback": _name(data, 0), "label": ""}
    if child is not None:
        spec.update(xref=block.name, block=str(block.block_record_handle))
    return root, spec


def _direct_table(document, entity):
    data = q.quantity_data(entity) or {}
    if data.get("type") == "room-table-frame":
        refs = q._refs(q._tags(entity))
        if len(refs) != 2 or refs[0] != entity.dxf.handle:
            return None
        target = q._get(document, refs[1])
        if (q.quantity_data(target) or {}).get("group_id") != data.get("group_id"):
            return None
        return target
    return entity if data.get("type") == "room-table" else None


def candidates(document, entities, *, strict=False):
    """Return (root, spec) for local table text/frames or direct XREF INSERTs."""
    from core import xrefs
    result, seen = [], set()
    for entity in entities:
        if not q._on_model(document, entity):
            continue
        table = _direct_table(document, entity)
        if table is not None:
            try:
                root, spec = _source_spec(document, table, table)
            except ValueError:
                if strict:
                    raise
                continue
            key = ("local", root.dxf.handle)
            if key not in seen:
                seen.add(key); result.append((root, spec))
        elif xrefs.is_xref_insert(entity):
            try:
                child, block, path = _xref(document, entity)
            except ValueError:
                if strict:
                    raise
                continue
            found = False
            for table in child.doc.modelspace().query("MTEXT"):
                try:
                    root, spec = _source_spec(document, entity, table, child, block)
                except ValueError:
                    continue
                found = True
                key = (path, spec["group"])
                if key not in seen:
                    seen.add(key); result.append((root, spec))
            if strict and not found:
                raise ValueError(_t("La referencia ") + block.name + _t(" no contiene cuadros de superficies vinculados."))
    return result


def _resolve(document, root, spec, checks=None, cache=None):
    if not isinstance(spec, dict) or not spec.get("group"):
        raise ValueError("Origen no válido.")
    if spec.get("xref"):
        key = root.dxf.handle if root is not None else None
        if cache is not None and key in cache:
            child, block, path, tables = cache[key]
            if spec.get("xref") != block.name or spec.get("block") != str(block.block_record_handle):
                raise ValueError("Referencia sustituida.")
        else:
            child, block, path = _xref(document, root, spec)
            tables = {}
            for entity in child.doc.modelspace().query("MTEXT"):
                try:
                    data, _, _ = _table(child, entity)
                except ValueError:
                    continue
                tables.setdefault(data["group_id"], []).append(entity)
            if cache is not None:
                cache[key] = child, block, path, tables
        matches = tables.get(spec["group"], ())
        if len(matches) != 1:
            raise ValueError("Cuadro de la referencia ausente o ambiguo.")
        return (*_table_totals(child, matches[0]), (path, spec["group"]))
    data, useful, built, bad = _table_totals(document, root, checks)
    if data.get("group_id") != spec["group"]:
        raise ValueError("El cuadro de origen ha sido sustituido.")
    return data, useful, built, bad, ("local", root.dxf.handle)


def _options(pairs, title, total_label):
    if not 1 <= len(pairs) <= 40:
        raise ValueError("Selecciona entre 1 y 40 cuadros de superficies.")
    sources = [deepcopy(spec) for _, spec in pairs]
    for spec in sources:
        if spec.get("label"):
            spec["label"] = _line(spec["label"])
        group = q._surface_group(spec.pop("row_group",""))
        units = _unit_count(spec.pop("units",1))
        if group:
            spec["row_group"] = group
        if units != 1:
            spec["units"] = units
    options = {"title": _line(title), "total_label": _line(total_label),
               "useful_count": len(sources), "summary_sources": sources}
    # Leave room for the identity fields added by AddQuantityCommand; the
    # existing quantity reader caps the serialized XDATA at 8192 characters.
    if len(json.dumps(options, ensure_ascii=True)) > 7500:
        raise ValueError("Demasiados datos de origen; reduce el número de cuadros o sus nombres.")
    return options


def _unit_count(value):
    if type(value) is not int or not 1 <= value <= MAX_UNITS:
        raise ValueError("Indica un número entero positivo de unidades.")
    return value


def contents(document, roots, data, height, checks=None, *, table=None):
    specs = data.get("summary_sources")
    if not isinstance(specs, list) or not 1 <= len(specs) == len(roots) == data.get("useful_count") <= 40:
        raise ValueError("Selección del resumen no válida.")
    title = _line(data.get("title", DEFAULT_TITLE))
    total_label = _line(data.get("total_label", DEFAULT_TOTAL))
    header = ("", "UNIDADES", "ÚTIL", "CONSTRUIDA")
    details, groups, values = [], [], []
    seen, invalid, cache = set(), False, {}
    for index, (root, spec) in enumerate(zip(roots, specs)):
        name = spec.get("label") or spec.get("fallback") or f"Vivienda {index+1}"
        units = _unit_count(spec.get("units",1))
        groups.append(q._surface_group(spec.get("row_group","")))
        try:
            source, useful, built, bad, key = _resolve(document, root, spec, checks, cache)
            if key in seen:
                raise ValueError("Origen duplicado.")
            seen.add(key)
            name = spec.get("label") or _name(source, index)
            useful = useful * units if useful is not None else None
            built = built * units if built is not None else None
            if any(value is not None and not math.isfinite(value) for value in (useful,built)):
                raise ValueError("La superficie multiplicada excede el intervalo admitido.")
            invalid |= bad or useful is None
        except (ValueError, TypeError, KeyError, ArithmeticError, AttributeError, OSError):
            useful = built = None
            invalid = True
        values.append((units,useful,built))
        details.append((name,str(units),q._surface_number(useful),q._surface_number(built)))

    def totals(label, indices):
        units,useful,built = zip(*(values[i] for i in indices))
        return (label,str(sum(units)),q._surface_number(q._surface_total(useful)),
                q._surface_number(q._surface_total(built)))

    if any(groups):
        rows, separators = q._group_surface_rows(header,details,groups,totals)
    else:
        rows, separators = [header,*details], []
    rows.append(totals(total_label,range(len(values))))
    return q._surface_rows(document, rows, title, height, invalid,
                           "(Origen no válido: revisar cuadros)", separators, table=table)


def add_summary(document, pairs, point, *, title=DEFAULT_TITLE, total_label=DEFAULT_TOTAL, metres_per_unit=None):
    pairs = tuple(pairs)
    return q.AddQuantityCommand(document, KIND, [root for root, _ in pairs], point,
                                metres_per_unit, table_options=_options(pairs, title, total_label))


def summary_from_entity(document, entity):
    return q.surface_table_from_entity(document,entity,KIND)


class EditSummary(Command):
    name = "Editar cuadro resumen de superficies"
    needs_regen = True

    def __init__(self, document, table, pairs, title, total_label):
        actions._check_modelspace(document)
        if summary_from_entity(document, table) is not table or q._locked(document, table):
            raise ValueError("Cuadro resumen no válido o bloqueado.")
        self.table = table
        self.old = q._tags(table)
        pairs = tuple(pairs)
        data = {**q.quantity_data(table), **_options(pairs, title, total_label)}
        roots = tuple(root for root, _ in pairs)
        # Existing missing origins may be retained and are displayed as invalid.
        contents(document, roots, data, table.dxf.char_height, table=table)
        self.new = q._make_tags(data, (table.dxf.handle, *(r.dxf.handle if r is not None else "0" for r in roots)))

    def do(self, document):
        self.table.set_xdata(q.APPID, self.new)
        document.dirty = True

    def undo(self, document):
        self.table.set_xdata(q.APPID, self.old)
        document.dirty = True
