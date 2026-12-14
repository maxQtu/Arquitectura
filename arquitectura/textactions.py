# SPDX-License-Identifier: GPL-3.0-or-later
"""Native text at fixed paper heights of 3, 5 or 8 mm at the drawing scale."""
from __future__ import annotations

from copy import deepcopy
import math
import unicodedata

from ezdxf.entities import MText

from core import annotative
from core.commands import Command
from . import actions, annotations
from .geometry import point2


TEXT_STYLE_BASE = "ARQ-TEXTO"
TEXT_STYLE_ATTRIBUTES = {
    "font": "txt.shx", "bigfont": "", "height": 0,
    "width": 1, "oblique": 0, "flags": 0, "generation_flags": 0,
}
_MAX_TEXT = 10000


def _compatible_text_style(style):
    if annotative.is_annotative(style):
        return False
    for name, expected in TEXT_STYLE_ATTRIBUTES.items():
        value = style.dxf.get(name, expected)
        if isinstance(expected, str):
            if str(value).casefold() != expected.casefold():
                return False
        elif value != expected:
            return False
    return True


def _placed_entities(drawing):
    for block in drawing.blocks:
        for entity in block:
            yield entity
            if entity.dxftype() == "INSERT":
                yield from entity.attribs


def _style_in_use(drawing, style):
    name = style.dxf.name.casefold()
    handle = style.dxf.handle
    if str(drawing.header.get("$TEXTSTYLE", "Standard")).casefold() == name:
        return True
    for entity in _placed_entities(drawing):
        if (entity.dxftype() in ("TEXT", "MTEXT", "ATTRIB", "ATTDEF")
                and str(entity.dxf.get("style", "Standard")).casefold() == name):
            return True
        if (entity.dxf.is_supported("text_style_handle")
                and entity.dxf.get("text_style_handle") == handle):
            return True
        # MULTILEADER may override the style in its own content context.
        context = getattr(entity, "context", None)
        content = getattr(context, "mtext", None)
        if content is not None and getattr(content, "style_handle", None) == handle:
            return True
    for dimstyle in drawing.dimstyles:
        value = str(dimstyle.dxf.get("dimtxsty", ""))
        if value.casefold() == name or value == handle:
            return True
    for obj in drawing.objects:
        if (obj.is_alive and obj.dxf.is_supported("text_style_handle")
                and obj.dxf.get("text_style_handle") == handle):
            return True
    return False


class TextStyleResource:
    """Shared normal CAD font for Architecture text and dimension text.

    Existing user styles are never changed. A compatible ARQ-TEXTO entry is
    reused; conflicting names receive a suffix. Undo removes only this
    resource's own entry, and only after all references have gone.
    """

    def __init__(self):
        self.name = None
        self.created = False
        self._entry = None

    def create(self, document):
        drawing = document.doc
        self.created = False
        self._entry = None
        for index in range(1, len(drawing.styles) + 2):
            name = TEXT_STYLE_BASE if index == 1 else f"{TEXT_STYLE_BASE}-{index}"
            if name not in drawing.styles:
                self.name = name
                self.created = True
                self._entry = drawing.styles.new(name, dxfattribs=dict(TEXT_STYLE_ATTRIBUTES))
                return name
            entry = drawing.styles.get(name)
            if _compatible_text_style(entry):
                self.name, self._entry = entry.dxf.name, entry
                return self.name
        raise ValueError("A compatible Architecture text style could not be created.")

    def undo(self, document):
        drawing = document.doc
        if not self.created or self.name not in drawing.styles:
            return
        entry = drawing.styles.get(self.name)
        if self._entry is not None and entry is not self._entry:
            return
        if not _style_in_use(drawing, entry):
            drawing.styles.remove(self.name)


def validate_text(text):
    """Validate plain user content without writing the drawing or formatting it."""
    if not isinstance(text, str):
        raise ValueError("Enter nonempty text of at most 10000 characters.")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip() or len(text) > _MAX_TEXT:
        raise ValueError("Enter nonempty text of at most 10000 characters.")
    if any(unicodedata.category(char) in ("Cc", "Cs") and char not in ("\n", "\t")
           for char in text):
        raise ValueError("Text contains unsupported control characters.")
    return text


def _literal_text(text):
    # A typed \H or \C must remain literal content rather than an MTEXT
    # formatting instruction that could override the selected paper height.
    return actions._literal_mtext(text).replace("\n", r"\P")


def _new_architecture_mtext(point, text, height, rotation, layer, style):
    """Build the same MTEXT for a live preview or a committed insertion.

    Caller decides whether to attach it to Model space; constructing the
    entity alone never changes the DXF document.
    """
    entity = MText.new(dxfattribs={
        "insert": point, "char_height": height,
        "rotation": rotation, "attachment_point": 1,
        "layer": layer, "style": style, "width": 0,
    })
    entity.text = _literal_text(text)
    return entity


def _future_architecture_style(drawing):
    """Find the style creation would select, without changing the drawing."""
    for index in range(1, len(drawing.styles) + 2):
        name = TEXT_STYLE_BASE if index == 1 else f"{TEXT_STYLE_BASE}-{index}"
        if name not in drawing.styles:
            return name
        entry = drawing.styles.get(name)
        if _compatible_text_style(entry):
            return entry.dxf.name
    return "Standard"  # Defensive fallback if the style table is malformed.


def preview_arch_text(document, point, text, *, metres_per_unit=None,
                      rotation=0, text_type="body"):
    """Detached, true-size MTEXT preview; never create layers, styles or XDATA.

    The viewport renders this with the same native MTEXT renderer used for
    committed text, including line breaks and the top-left insertion anchor.
    Where the target label layer has not been created yet, use its eventual
    color explicitly for the preview instead of mutating the layer table.
    """
    drawing = document.doc
    position = point2(point)
    content = validate_text(text)
    factor = annotations.metres_per_unit(document, metres_per_unit)
    height = annotations.text_height(document, factor, text_type=text_type)
    name, color = actions.LAYERS["label"]
    entity = _new_architecture_mtext(position, content, height, rotation,
                                    name, _future_architecture_style(drawing))
    if name not in drawing.layers:
        entity.dxf.color = color
    return entity


class AddArchitectureTextCommand(Command):
    name = "Create Architecture text"
    needs_regen = True

    def __init__(self, document, point, text, *, metres_per_unit=None, rotation=0, text_type="normal"):
        actions._check_modelspace(document)
        actions._check_layers(document, ("label",))
        self.point = point2(point)
        self.text = validate_text(text)
        self.text_type = text_type
        annotations.text_type_height_mm(text_type)
        self.metres_per_unit = annotations.metres_per_unit(document, metres_per_unit)
        annotations.text_height(document, self.metres_per_unit, text_type=self.text_type)
        try:
            angle = float(rotation)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError("Text rotation must be a finite angle in degrees.") from exc
        if isinstance(rotation, bool) or not math.isfinite(angle):
            raise ValueError("Text rotation must be a finite angle in degrees.")
        self.rotation = angle % 360
        self.entity = None
        self._drawing = document.doc
        self._style = TextStyleResource()
        self._created_layer = self._created_appid = False
        self._applied = self._ever_applied = False
        self.space(document)

    def _check_target(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Create Architecture text in the current Model drawing.")
        # The first commit must still be in Model. Redo uses the Model space
        # pinned by Command.space, even when the user is now on a layout tab.
        if not self._ever_applied:
            actions._check_modelspace(document)
        actions._check_layers(document, ("label",), target=self.entity)

    def _remove_resources(self, document):
        drawing = document.doc
        self._style.undo(document)
        if self._created_appid:
            annotations.remove_unused_appid(document)
        name = actions.LAYERS["label"][0]
        if (self._created_layer and name in drawing.layers
                and drawing.header.get("$CLAYER", "0").casefold() != name.casefold()
                and not any(str(entity.dxf.get("layer", "0")).casefold() == name.casefold()
                            for entity in _placed_entities(drawing))):
            drawing.layers.remove(name)

    def do(self, document):
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        self._check_target(document)
        height = annotations.text_height(document, self.metres_per_unit, text_type=self.text_type)
        space = self.space(document)
        entity = self.entity
        reuse = entity is not None and entity.is_alive
        if reuse and (entity.doc is not document.doc or entity.dxf.get("owner") is not None):
            raise ValueError("The Architecture text is already attached to a drawing.")
        previous = (deepcopy(entity.xdata), entity.dxf.char_height,
                    entity.dxf.get("style", "Standard")) if reuse else None
        dirty, revision = document.dirty, document.revision
        self._created_layer = self._created_appid = False
        try:
            name, color = actions.LAYERS["label"]
            if name not in document.doc.layers:
                self._created_layer = True
                document.doc.layers.add(name, color=color, lineweight=actions.LAYER_LINEWEIGHTS.get(name, -3))
            else:
                actions.apply_architecture_layer_lineweight(document.doc, name)
            if annotations.APPID not in document.doc.appids:
                self._created_appid = True
                document.doc.appids.add(annotations.APPID)
            style = self._style.create(document)
            if not reuse:
                entity = _new_architecture_mtext(
                    self.point, self.text, height, self.rotation, name, style)
            space.add_entity(entity)
            entity.dxf.char_height = height
            entity.dxf.style = style
            annotations.annotate_text(entity, metres_per_unit=self.metres_per_unit,
                                      text_type=self.text_type)
        except Exception:
            if (entity is not None and entity.is_alive and entity.doc is document.doc
                    and entity.dxf.get("owner") == space.block_record_handle):
                if reuse:
                    space.unlink_entity(entity)
                else:
                    space.delete_entity(entity)
            if reuse:
                entity.xdata, entity.dxf.char_height, entity.dxf.style = previous
            self._remove_resources(document)
            document.dirty = dirty
            document.revision = revision
            raise
        self.entity = entity
        self._applied = self._ever_applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        if document.doc is not self._drawing:
            raise ValueError("Create Architecture text in the current Model drawing.")
        self.removed_handles = [self.entity.dxf.handle]
        self.space(document).unlink_entity(self.entity)
        self._remove_resources(document)
        self._applied = False
        document.dirty = True


def add_arch_text(document, point, text, *, metres_per_unit=None, rotation=0, text_type="normal"):
    """Return native MTEXT with a persistent Architecture paper-height type."""
    return AddArchitectureTextCommand(document, point, text,
                                      metres_per_unit=metres_per_unit, rotation=rotation,
                                      text_type=text_type)
