# SPDX-License-Identifier: GPL-3.0-or-later
"""One reversible library placement with the outer INSERT decomposed.

Build all pieces before committing; an unsupported transformation fails rather
than silently losing an entity. Redo restores the same handles.
"""
from ..textos import _t
from core.commands import Command
from ezdxf.entities import factory
from ezdxf.explode import IGNORE_FROM_ATTRIB


def _attribute_text(attribute):
    attrs = attribute.dxfattribs(drop=set(IGNORE_FROM_ATTRIB) | {"handle", "owner"})
    return factory.new("TEXT", dxfattribs=attrs, doc=attribute.doc)


def _inherit_properties(piece, insert):
    if piece.dxf.layer == "0":
        piece.dxf.layer = insert.dxf.layer
    if piece.dxf.get("color", 256) == 0:
        piece.dxf.color = insert.dxf.get("color", 256)
        if insert.dxf.hasattr("true_color"):
            piece.dxf.true_color = insert.dxf.true_color
    if str(piece.dxf.get("linetype", "BYLAYER")).upper() == "BYBLOCK":
        piece.dxf.linetype = insert.dxf.get("linetype", "BYLAYER")
    if piece.dxf.get("lineweight", -1) == -2:
        piece.dxf.lineweight = insert.dxf.get("lineweight", -1)
    return piece


class ExplodedLibraryInsert(Command):
    name = "Biblioteca DXF: descomponer bloque"
    needs_regen = True

    def __init__(self, insert_command):
        self.insert_command = insert_command
        self.entities = None

    def do(self, document):
        space = self.space(document)
        dirty = document.dirty
        added = []
        if self.entities is not None:
            try:
                for entity in self.entities:
                    space.add_entity(entity)
                    added.append(entity)
            except Exception:
                for entity in reversed(added):
                    space.unlink_entity(entity)
                document.dirty = dirty
                raise
            document.dirty = True
            return
        insert = None
        try:
            self.insert_command.do(document)
            insert = self.insert_command.entity
            skipped = []
            pieces = list(insert.virtual_entities(
                skipped_entity_callback=lambda e, why: skipped.append((e.dxftype(), why))))
            if skipped:
                raise ValueError(_t("No se puede descomponer este bloque sin perder entidades: ")
                                 + ", ".join(sorted({kind for kind, _ in skipped}))
                                 + _t(". Desactiva la casilla para insertarlo como bloque."))
            # Retain the visible attribute values as normal TEXT, not editable
            # ATTDEF templates. Constant attributes are part of the definition.
            pieces.extend(_attribute_text(a) for a in insert.attribs if not a.is_invisible)
            for definition in insert.block().attdefs():
                if definition.is_const and not definition.is_invisible:
                    value = definition.copy()
                    value.transform(insert.matrix44())
                    pieces.append(_attribute_text(value))
            if not pieces:
                raise ValueError("El bloque no contiene entidades visibles para descomponer.")
            for piece in pieces:
                _inherit_properties(piece, insert)
                space.add_entity(piece)
                added.append(piece)
                if piece.dxftype() == "DIMENSION":
                    piece.render()
            self.insert_command.undo(document)
            self.entities = added
        except Exception:
            for entity in reversed(added):
                if entity.is_alive and entity.dxf.get("owner") == space.block_record_handle:
                    space.delete_entity(entity)
            if insert is not None and insert.is_alive and insert.dxf.get("owner") == space.block_record_handle:
                self.insert_command.undo(document)
            document.dirty = dirty
            raise
        document.dirty = True

    def undo(self, document):
        self.removed_handles = [e.dxf.handle for e in self.entities]
        for entity in reversed(self.entities):
            self.space(document).unlink_entity(entity)
        document.dirty = True
