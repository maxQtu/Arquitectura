# SPDX-License-Identifier: GPL-3.0-or-later
"""Select drawing entities by CAD or Architecture classification."""
from __future__ import annotations
from .textos import _t

from tools.base import Tool
from core.i18n import tr

from .tools import _document, _report


CATEGORY_ORDER = (
    "lines", "polygons", "circles", "points", "hatches", "blocks", "texts",
    "dimensions", "layer", "color", "object", "walls", "wall_thickness", "doors", "windows", "pillars",
)

CATEGORY_LABELS = {
    "lines": "Lines",
    "polygons": "Polygons",
    "circles": "Circles",
    "points": "Points",
    "hatches": "Hatches",
    "blocks": "Blocks",
    "object": "Por objeto (nombre)",
    "texts": "Texts",
    "dimensions": "Dimensions",
    "layer": "Layer",
    "color": "Color",
    "walls": "Walls",
    "wall_thickness": "Muros por espesor",
    "doors": "Doors",
    "windows": "Windows",
    "pillars": "Pillars",
}


def _arch_hint(entity):
    """Return schema-2 wall/opening metadata when present, without raising."""
    try:
        from .linework import _data
        return _data(entity)
    except Exception:
        return None


def is_wall_entity(entity):
    """Recognize both current face-based walls and legacy INSERT walls."""
    try:
        from .actions import is_wall
        if is_wall(entity):
            return True
    except Exception:
        pass
    data = _arch_hint(entity)
    return bool(data and data.get("type") in ("parallel_face", "curved_face"))


def opening_kind(entity):
    """Return door/window for Architecture opening symbols, otherwise None."""
    data = _arch_hint(entity)
    if entity.dxftype() == "INSERT" and data and data.get("type") == "line_opening":
        kind = data.get("kind")
        return kind if kind in ("door", "window") else None
    # Legacy block-wall format can also carry opening symbols as independent
    # Architecture INSERTs. Fall back to schema-1 metadata when available.
    try:
        from .actions import _data
        legacy = _data(entity)
    except Exception:
        legacy = None
    if entity.dxftype() == "INSERT" and legacy:
        kind = legacy.get("type")
        if kind in ("door", "window"):
            return kind
    return None


def is_pillar_entity(entity):
    try:
        from .pillars import is_pillar
        return bool(is_pillar(entity))
    except Exception:
        return False


def is_dimension_entity(entity):
    if entity.dxftype() != "DIMENSION":
        return False
    try:
        from .dimensions import dimension_data
        # Native dimensions are useful here too; Architecture dimensions are
        # still identified explicitly when metadata is present.
        return dimension_data(entity) is not None or entity.dxftype() == "DIMENSION"
    except Exception:
        return True


def is_text_entity(entity):
    return entity.dxftype() in ("TEXT", "MTEXT")


def is_polygon_entity(entity):
    if entity.dxftype() not in ("LWPOLYLINE", "POLYLINE"):
        return False
    try:
        return bool(entity.closed)
    except Exception:
        try:
            return bool(entity.is_closed)
        except Exception:
            return False


def _true_color(entity):
    try:
        if entity.dxf.hasattr("true_color"):
            value = int(entity.dxf.true_color)
            if value >= 0:
                return value & 0xFFFFFF
    except Exception:
        pass
    return None


def effective_color_key(document, entity):
    """Return the effective visible color as (kind, value).

    True-color overrides ACI. BYLAYER entities inherit the layer true-color/ACI.
    BYBLOCK is retained as ACI 0 because its effective parent block color cannot
    be resolved reliably from a top-level entity alone.
    """
    rgb = _true_color(entity)
    if rgb is not None:
        return ("rgb", rgb)
    try:
        aci = int(entity.dxf.get("color", 256))
    except Exception:
        aci = 256
    if aci == 256:
        try:
            layer = document.doc.layers.get(entity.dxf.get("layer", "0"))
        except Exception:
            layer = None
        if layer is not None:
            rgb = _true_color(layer)
            if rgb is not None:
                return ("rgb", rgb)
            try:
                aci = abs(int(layer.dxf.color))
            except Exception:
                aci = 7
    return ("aci", abs(aci))


def color_label(key):
    kind, value = key
    if kind == "rgb":
        return f"RGB #{int(value):06X}"
    if int(value) == 0:
        return "ACI 0 (ByBlock)"
    return f"ACI {int(value)}"


def available_colors(document):
    colors = {
        effective_color_key(document, entity)
        for entity in document.current_space()
        if getattr(entity, "is_alive", False)
        and not bool(entity.dxf.get("invisible", 0))
    }
    return sorted(colors, key=lambda item: (item[0] != "aci", int(item[1])))


def _axis_projection_category(entity, scene):
    """Identify *logical* axis walls and carpentry from generated DXF lines.

    Wall faces and symbol strokes are different selectable categories. Never
    classify a stale/orphan projected line as an authoritative wall/opening.
    """
    from .axis_scene_dxf import (is_axis_projection, projection_opening_id,
                                 projection_wall_id)
    if not is_axis_projection(entity) or scene is None:
        return None
    opening_id = projection_opening_id(entity)
    if opening_id is not None:
        opening = scene.openings.get(opening_id)
        if opening is None:
            return None
        if opening.wall_id != projection_wall_id(entity):
            return None
        return 'doors' if opening.kind == 'door' else 'windows'
    wall_id = projection_wall_id(entity)
    if wall_id is not None:
        try:
            scene.get(wall_id)
        except KeyError:
            return None
        return 'walls'
    return None


def object_name(entity):
    """Name of a selectable local INSERT; never descend into XREFs."""
    if entity.dxftype() != 'INSERT':
        return None
    from core import xrefs
    if xrefs.is_xref_insert(entity) or is_wall_entity(entity) or opening_kind(entity):
        return None
    return str(entity.dxf.get('name', '')) or None


def available_object_names(document):
    from .locking import is_locked_by_architecture
    names = {}
    for entity in document.current_space():
        if (not getattr(entity, 'is_alive', False) or
                bool(entity.dxf.get('invisible', 0)) or is_locked_by_architecture(entity)):
            continue
        name = object_name(entity)
        if name:
            names.setdefault(name.casefold(), name)
    return sorted(names.values(), key=str.casefold)


def matches_category(entity, category, layer_name=None, color_key=None, document=None, axis_scene=None, object_names=(), wall_thickness=None):
    """Pure classifier used by the dialog and regression tests."""
    if entity is None or not getattr(entity, "is_alive", False):
        return False
    if category == "object":
        name = object_name(entity)
        return bool(name and name.casefold() in object_names)
    dxftype = entity.dxftype()
    from .axis_scene_dxf import is_axis_projection, read_scene
    axis_projected = is_axis_projection(entity)
    if axis_projected and axis_scene is None and document is not None:
        axis_scene = read_scene(document.doc)
    axis_category = _axis_projection_category(entity, axis_scene) if axis_projected else None
    opening = opening_kind(entity) if dxftype == "INSERT" else None
    wall = is_wall_entity(entity) if dxftype in ("LINE", "ARC", "INSERT") else False
    pillar = is_pillar_entity(entity) if dxftype in ("LWPOLYLINE", "CIRCLE") else False

    if category == "walls":
        return axis_category == 'walls' if axis_projected else wall
    if category == "wall_thickness":
        if axis_category != 'walls' or wall_thickness is None:
            return False
        from .axis_scene_dxf import projection_wall_id
        try:
            wall_obj = axis_scene.get(projection_wall_id(entity))
        except Exception:
            return False
        return abs(float(wall_obj.thickness) - float(wall_thickness)) < 0.001
    if category == "doors":
        return axis_category == 'doors' if axis_projected else opening == "door"
    if category == "windows":
        return axis_category == 'windows' if axis_projected else opening == "window"
    if category == "pillars":
        return pillar
    if category == "dimensions":
        return is_dimension_entity(entity)
    if category == "texts":
        return is_text_entity(entity)
    if category == "layer":
        return layer_name is not None and entity.dxf.get("layer", "0") == layer_name
    if category == "color":
        return color_key is not None and document is not None and effective_color_key(document, entity) == color_key
    if category == "lines":
        if dxftype != "LINE" or wall or axis_projected:
            return False
        data = _arch_hint(entity)
        if data and data.get("type") == "line_jamb":
            return False
        try:
            from .pillarassoc import detail_data
            if detail_data(entity) is not None:
                return False
        except Exception:
            pass
        return True
    if category == "polygons":
        return is_polygon_entity(entity) and not pillar
    if category == "circles":
        return dxftype == "CIRCLE" and not pillar
    if category == "points":
        return dxftype == "POINT"
    if category == "blocks":
        return dxftype == "INSERT" and not wall and opening is None
    if category == "hatches":
        if dxftype != "HATCH":
            return False
        try:
            from .pillarassoc import detail_data
            return detail_data(entity) is None
        except Exception:
            return True
    return False


def matching_handles(space, categories, layer_name=None, color_key=None, document=None, *, object_names=(), wall_thickness=None):
    categories = tuple(category for category in categories if category in CATEGORY_ORDER)
    if not categories:
        return set()
    object_names = frozenset(name.casefold() for name in object_names)
    from .locking import is_locked_by_architecture
    from .axis_scene_dxf import read_scene
    axis_scene = read_scene(document.doc) if document is not None else None
    return {
        str(entity.dxf.handle)
        for entity in space
        if getattr(entity, "is_alive", False)
        and not bool(entity.dxf.get("invisible", 0))
        and not is_locked_by_architecture(entity)
        and any(matches_category(entity, category, layer_name, color_key, document,
                                 axis_scene=axis_scene, object_names=object_names, wall_thickness=wall_thickness) for category in categories)
        and entity.dxf.get("handle") is not None
    }


def available_wall_thicknesses(document):
    try:
        from .axis_scene_dxf import read_scene
        scene = read_scene(document.doc)
        values = {round(float(wall.thickness), 3) for wall in scene.walls}
    except Exception:
        values = set()
    return sorted(values)


def _selection_dialog(document, parent=None):
    try:
        from PySide6.QtWidgets import (
            QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
            QFormLayout, QGroupBox, QLabel, QVBoxLayout, QWidget,
        )
    except ImportError as exc:
        raise ValueError("Selection by Attribute requires the Qt user interface.") from exc

    owner = parent if isinstance(parent, QWidget) else QApplication.activeWindow()
    dialog = QDialog(owner)
    dialog.setWindowTitle(tr("Selection by Attribute"))
    dialog.setModal(True)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(tr("Choose one or more attributes to select:"), dialog))

    group = QGroupBox(tr("Attributes"), dialog)
    form = QFormLayout(group)
    checks = {}
    layer_combo = None
    color_combo = None
    color_keys = []
    object_combo = None
    thickness_combo = None
    thickness_values = []
    for category in CATEGORY_ORDER:
        check = QCheckBox(tr(CATEGORY_LABELS[category]), group)
        checks[category] = check
        if category == "layer":
            layer_combo = QComboBox(group)
            layer_names = sorted((layer.dxf.name for layer in document.doc.layers), key=str.casefold)
            layer_combo.addItems(layer_names)
            row = QVBoxLayout()
            row.addWidget(check)
            row.addWidget(layer_combo)
            form.addRow(row)
            layer_combo.setEnabled(False)
            check.toggled.connect(layer_combo.setEnabled)
        elif category == "color":
            color_combo = QComboBox(group)
            color_keys = available_colors(document)
            color_combo.addItems([color_label(key) for key in color_keys])
            row = QVBoxLayout()
            row.addWidget(check)
            row.addWidget(color_combo)
            form.addRow(row)
            color_combo.setEnabled(False)
            check.toggled.connect(color_combo.setEnabled)
        elif category == "object":
            object_combo = QComboBox(group)
            for name in available_object_names(document):
                object_combo.addItem(name, name)
            object_combo.setToolTip(_t('Selecciona el nombre del bloque u objeto en el dibujo activo.'))
            row = QVBoxLayout()
            row.addWidget(check)
            row.addWidget(object_combo)
            form.addRow(row)
            object_combo.setEnabled(False)
            check.toggled.connect(object_combo.setEnabled)
        elif category == "wall_thickness":
            thickness_combo = QComboBox(group)
            thickness_values = available_wall_thicknesses(document)
            thickness_combo.addItems([f'{value * 100:.0f} cm' for value in thickness_values])
            row = QVBoxLayout()
            row.addWidget(check)
            row.addWidget(thickness_combo)
            form.addRow(row)
            thickness_combo.setEnabled(False)
            check.toggled.connect(thickness_combo.setEnabled)
        else:
            form.addRow(check)
    layout.addWidget(group)

    ok = QDialogButtonBox.StandardButton.Ok
    cancel = QDialogButtonBox.StandardButton.Cancel
    buttons = QDialogButtonBox(ok | cancel, parent=dialog)
    buttons.button(ok).setText(tr("Select"))
    buttons.button(cancel).setText(tr("Cancel"))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    categories = [key for key, check in checks.items() if check.isChecked()]
    if not categories:
        raise ValueError("Choose at least one attribute to select.")
    layer = layer_combo.currentText() if "layer" in categories and layer_combo is not None else None
    color = None
    if "color" in categories and color_combo is not None and color_keys:
        color = color_keys[color_combo.currentIndex()]
    if "color" in categories and color is None:
        raise ValueError("No colors are available in the current drawing space.")
    names = ()
    if 'object' in categories:
        name = object_combo.currentData() if object_combo is not None else None
        if not name:
            raise ValueError('No hay objetos con nombre en el espacio activo.')
        names = (name,)
    thickness = None
    if 'wall_thickness' in categories:
        if not thickness_values:
            raise ValueError('No hay muros inteligentes en el dibujo.')
        thickness = thickness_values[thickness_combo.currentIndex()]
    return categories, layer, color, names, thickness


def _publish_selection(services, handles):
    """Replace the host selection and notify the view immediately."""
    services.selection = set(handles)
    emit = getattr(getattr(services, "changed", None), "emit", None)
    if emit is not None:
        emit()


def _publish_selection_after_finish(services, handles):
    """Reapply preselection after Tool.finish() clears transient tool state."""
    try:
        from PySide6.QtCore import QTimer
    except ImportError:
        _publish_selection(services, handles)
        return
    frozen = frozenset(handles)
    QTimer.singleShot(0, lambda: _publish_selection(services, frozen))


class SelectByAttributeTool(Tool):
    """One-shot Qt dialog that replaces the current selection by matching entities."""

    wants_selection = False
    modifies_selection = True

    def start(self):
        self.name = "ARCHSELECTBYATTRIBUTE"
        try:
            document = _document(self.ctx)
            result = _selection_dialog(document, getattr(self.ctx, "host", None))
            if result is None:
                self.ctx.finish()
                return
            categories, layer_name, color_key, object_names, wall_thickness = result
            handles = matching_handles(
                document.current_space(), categories, layer_name, color_key, document, object_names=object_names, wall_thickness=wall_thickness
            )
            services = getattr(self.ctx, "services", None)
            if services is None or not hasattr(services, "selection"):
                raise ValueError("The drawing selection service is not available.")
            _publish_selection(services, handles)
            self.ctx.echo(tr("Selection by Attribute: {count} object(s) selected.", count=len(handles)))
        except ValueError as exc:
            _report(self.ctx, exc)
        finally:
            self.ctx.finish()
            if "services" in locals() and services is not None and "handles" in locals():
                _publish_selection_after_finish(services, handles)
