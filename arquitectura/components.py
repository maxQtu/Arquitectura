# SPDX-License-Identifier: GPL-3.0-or-later
"""Named, reusable Architecture components backed by standard DXF BLOCK/INSERT.

Component definitions are ordinary DXF blocks.  The small XDATA marker stores
only the friendly label: there is no parallel geometry model to drift from DXF.
All references share the definition, including references rotated or mirrored
with the native CAD tools.  BEDIT/BSAVE/BCLOSE provide transactional editing.
"""
from __future__ import annotations
from .textos import _t

import re
import unicodedata

from core.actions import CreateBlockCommand

APPID = "ARQ_COMPONENT_V1"
PREFIX = "ARQCOMP_"
_ASSOCIATED_XDATA = ("INGECAD_ARCH_AXIS_VIEW", "INGECAD_ARCH",
                     "INGECAD_ARCH_FACADE_VIEW", "INGECAD_ARQ_TEXT")


def component_name(entity) -> str | None:
    """Return the friendly name of a component INSERT, not any other block."""
    if entity is None or entity.dxftype() != "INSERT":
        return None
    doc = getattr(entity, "doc", None)
    if doc is None:
        return None
    block_name = str(entity.dxf.get("name", ""))
    if not block_name.startswith(PREFIX):
        return None
    block = doc.blocks.get(block_name)
    if block is None or block.block_record.is_xref:
        return None
    try:
        tags = block.block_record.get_xdata(APPID)
        for tag in tags:
            if tag.code == 1000 and isinstance(tag.value, str) and tag.value:
                return tag.value
    except (ValueError, AttributeError, KeyError):
        pass
    return block_name[len(PREFIX):].replace("_", " ")


def _name_of_block(block) -> str | None:
    name = block.name
    if not name.startswith(PREFIX):
        return None
    try:
        return next(str(tag.value) for tag in block.block_record.get_xdata(APPID)
                    if tag.code == 1000 and tag.value)
    except (ValueError, AttributeError, KeyError, StopIteration):
        return name[len(PREFIX):].replace("_", " ")


def next_default_name(doc) -> str:
    names = {_name_of_block(block).casefold()
             for block in doc.blocks if _name_of_block(block) is not None}
    counter = 1
    while f"Componente #{counter}".casefold() in names:
        counter += 1
    return f"Componente #{counter}"


def block_key(doc, friendly_name: str) -> str:
    """Reserve a unique DXF-safe block name without changing the user label."""
    label = friendly_name.strip()
    if not label or len(label) > 120 or len(label.encode("utf-8")) > 255:
        raise ValueError("El nombre debe tener entre 1 y 120 caracteres.")
    if any(ch in label for ch in "\n\r\t"):
        raise ValueError("El nombre no puede contener saltos de linea.")
    for block in doc.blocks:
        current = _name_of_block(block)
        if current is not None and current.casefold() == label.casefold():
            raise ValueError("Ya existe un componente con ese nombre.")
    normal = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", normal).strip("_-")[:64] or "componente"
    used = {block.name.casefold() for block in doc.blocks}
    candidate = PREFIX + slug
    seq = 2
    while candidate.casefold() in used:
        candidate = f"{PREFIX}{slug}_{seq}"
        seq += 1
    return candidate


def _contains_associated_geometry(drawing, entity, visited=None) -> bool:
    """Never reparent live architecture geometry, including nested blocks."""
    if any(entity.has_xdata(appid) for appid in _ASSOCIATED_XDATA):
        return True
    if entity.dxftype() != "INSERT":
        return False
    name = entity.dxf.get("name", "")
    if visited is None:
        visited = set()
    if name in visited:
        return False
    visited.add(name)
    block = drawing.blocks.get(name)
    if block is None:
        return False
    return any(_contains_associated_geometry(drawing, inner, visited)
               for inner in block)


def selection_for_component(document, selected) -> list:
    """A complete, live, ordinary drawing selection; fail closed for smart axes.

    The axis engine owns its disposable LINE projections and can re-create
    them whenever an opening/wall changes.  Moving them inside a BLOCK would
    break that contract.  Legacy associated walls/pillars have the same risk.
    """
    if document is None or getattr(document, "edit_block", None):
        raise ValueError("Cierra primero el editor de bloques.")
    space = document.current_space()
    owner = space.block_record_handle
    selected = list(dict.fromkeys(selected))
    if not selected:
        raise ValueError("Selecciona primero los objetos del componente.")
    for entity in selected:
        if (not getattr(entity, "is_alive", False)
                or entity.doc is not document.doc
                or entity.dxf.get("owner") != owner):
            raise ValueError("La seleccion contiene objetos fuera del dibujo activo.")
        if _contains_associated_geometry(document.doc, entity):
            raise ValueError(
                "La seleccion incluye geometria inteligente asociada. "
                "No puede agruparse como un bloque CAD sin perder ese vinculo; "
                "selecciona solo geometria CAD independiente.")
        layer_name = entity.dxf.get("layer", "0")
        layer = document.doc.layers.get(layer_name)
        if layer is not None and layer.is_locked():
            raise ValueError(_t("Hay objetos en capas bloqueadas: ") + layer_name)
    return selected


def base_point_for(entities) -> tuple[float, float]:
    """Automatic reference point: bottom-left of the selection's real bounds."""
    from ezdxf import bbox
    try:
        bounds = bbox.extents(entities, fast=True)
        if bounds.has_data:
            return float(bounds.extmin.x), float(bounds.extmin.y)
    except (AttributeError, ValueError, TypeError, RuntimeError):
        pass
    # POINT-only or unbounded geometry: use a deterministic in-drawing origin.
    for e in entities:
        for attr in ("insert", "start", "center", "location"):
            p = e.dxf.get(attr)
            if p is not None:
                return float(p.x), float(p.y)
    return 0.0, 0.0


class CreateComponentCommand(CreateBlockCommand):
    """One native undo unit for the BLOCK + marker + replacement INSERT."""
    name = "Crear componente"

    def __init__(self, label: str, key: str, base, entities):
        super().__init__(key, base, entities, redefine=False, keep_reference=True)
        self.label = label
        self.needs_regen = True

    def do(self, document):
        super().do(document)
        drawing = document.doc
        if APPID not in drawing.appids:
            drawing.appids.new(APPID)
        record = drawing.blocks.get(self.block_name).block_record
        record.set_xdata(APPID, [(1000, self.label), (1070, 1)])


def _dialog(host, default: str) -> str | None:
    """Native dialog matching the user's reference, UI imports kept lazy."""
    from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLineEdit,
                                   QLabel, QVBoxLayout)
    dialog = QDialog(host)
    dialog.setWindowTitle(_t("Crear componente"))
    dialog.setWindowIcon(host.windowIcon())
    dialog.resize(380, 120)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(_t("Nombre del componente:"), dialog))
    field = QLineEdit(dialog)
    field.setText(default)
    field.selectAll()
    layout.addWidget(field)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
        parent=dialog)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(_t("Aceptar"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_t("Cancelar"))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    field.returnPressed.connect(dialog.accept)
    field.setFocus()
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return field.text().strip()


def create_component(ctx, *args) -> None:
    doc = ctx.document
    if doc is None:
        ctx.echo(_t("Abre un dibujo primero."))
        return
    try:
        selected = selection_for_component(doc, ctx.selection)
        if ctx.active_layout != "Model":
            raise ValueError("Crea componentes desde la pestaña Modelo.")
    except ValueError as exc:
        ctx.echo(_t(str(exc)))
        return
    label = " ".join(str(arg) for arg in args).strip() if args else None
    if label is None:
        label = _dialog(ctx.host, next_default_name(doc.doc))
    if label is None:
        return
    try:
        key = block_key(doc.doc, label)
        base = base_point_for(selected)
    except ValueError as exc:
        ctx.echo(_t(str(exc)))
        return
    command = CreateComponentCommand(label, key, base, selected)
    ctx.execute(command)
    if command.insert is not None:
        ctx.select([command.insert])
    ctx.echo(_t('Componente "{a0}" creado. Doble clic para editar; todas sus copias comparten el contenido.', a0=label))


def edit_component(ctx, entity=None) -> bool:
    doc = ctx.document
    if doc is None:
        return False
    if entity is None:
        candidates = [e for e in ctx.selection if component_name(e) is not None]
        if len(candidates) != 1:
            ctx.echo(_t("Selecciona un solo componente o haz doble clic sobre el."))
            return False
        entity = candidates[0]
    label = component_name(entity)
    if label is None:
        return False
    if getattr(ctx.host, "_block_session", None) is not None:
        ctx.echo(_t("Cierra el editor de bloques antes de abrir otro componente."))
        return True
    if getattr(doc, "edit_block", None):
        return True
    from .component_context import capture_context
    state = capture_context(ctx.host, entity)
    if state is not None:
        ctx.host._arquitectura_component_context = state
    ctx.run_command("BEDIT " + entity.dxf.name)
    if getattr(doc, "edit_block", None) != entity.dxf.name:
        if getattr(ctx.host, "_arquitectura_component_context", None) is state:
            ctx.host._arquitectura_component_context = None
        return True
    # Present the friendly user label instead of the DXF-safe internal key.
    block_label = getattr(ctx.host, "_blockedit_label", None)
    if block_label is not None:
        block_label.setText(_t("Componente: ") + _t(label))
    if callable(getattr(ctx.host, "setWindowTitle", None)):
        ctx.host.setWindowTitle(_t('IngeCAD — {a0} — Componente: {a1}', a0=doc.name, a1=label))
    from .component_quickclose import install_component_exit_filter, sync_component_edit_controls
    install_component_exit_filter(ctx.host)
    sync_component_edit_controls(ctx.host)
    ctx.echo(_t('Editando "{a0}". Doble clic fuera del marco azul para guardar, cerrar y actualizar todas las copias.', a0=label))
    return True


def edit_selected_component(ctx, *args) -> None:
    edit_component(ctx)


def save_close_component(ctx, *args) -> None:
    doc = ctx.document
    if doc is None or not getattr(doc, "edit_block", None):
        ctx.echo(_t("No hay ningun componente abierto."))
        return
    name = getattr(doc, "edit_block", None)
    block = doc.doc.blocks.get(name)
    if block is None or _name_of_block(block) is None:
        ctx.echo(_t("Este editor no corresponde a un componente de Arquitectura."))
        return
    ctx.run_command("BSAVE", "BCLOSE")
    ctx.host._arquitectura_component_context = None
    ctx.echo(_t("Componente guardado; las referencias se actualizaran al regenerar."))
