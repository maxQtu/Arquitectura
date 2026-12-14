"""File discovery and safe block definition import (no changes to source DXFs)."""
from pathlib import Path
import hashlib
import re
from types import SimpleNamespace


def discover(folder):
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.rglob('*') if p.is_file() and p.suffix.lower()=='.dxf'),
                  key=lambda p: (str(p.parent).casefold(), p.name.casefold()))


def block_name(path):
    """Stable DXF block name; different folders cannot silently collide."""
    path = Path(path).resolve()
    title = re.sub(r'[^a-zA-Z0-9_-]', '_', path.stem)[:48] or 'bloque'
    suffix = hashlib.sha1(str(path).encode('utf-8')).hexdigest()[:10]
    return f'BLIB_{title}_{suffix}'


def read_source(path):
    import ezdxf
    return SimpleNamespace(doc=ezdxf.readfile(str(path)))


def prepare_block(ctx, path):
    """Define an external drawing through IngeCAD's undoable actions API.

    Existing names are not silently redefined: changes to a source DXF require
    a new destination drawing or explicit manual block redefinition.
    """
    from core import actions
    if ctx.document is None:
        raise ValueError('No hay un dibujo abierto.')
    name = block_name(path)
    if name not in ctx.document.doc.blocks:
        source = read_source(path)
        if not len(source.doc.modelspace()):
            raise ValueError('El DXF no contiene entidades en espacio modelo.')
        ctx.execute(actions.DefineBlockFromFileCommand(name, source))
    # DXF permits entity layer names without an explicit table record. Make
    # the common layer available in the destination in that exceptional case,
    # so the native INSERT command can still honour the original layer.
    layer = insertion_layer(ctx.document.doc, name)
    if layer not in ctx.document.doc.layers:
        from core.layers import NewLayerCommand
        ctx.execute(NewLayerCommand(layer))
    return name


def insertion_layer(drawing, name):
    """Use the common model-space layer of the imported library definition.

    The definition is also available for objects imported in older versions,
    so placement never needs to open the source file again. DXF layer names
    are case-insensitive. For a multi-layer object, layer 0 is the neutral
    container: the internal entities keep their respective layers, including
    layer 0. Do not infer a layer from $CLAYER or from unused layer records.
    """
    block = drawing.blocks.get(name) if name else None
    if block is None:
        return "0"
    layers = {}
    for entity in block:
        layer = str(entity.dxf.get("layer", "0"))
        layers.setdefault(layer.casefold(), layer)
        if len(layers) > 1:
            return "0"
    if not layers:
        return "0"
    layer = next(iter(layers.values()))
    # Prefer the destination record's spelling when it already exists.
    return drawing.layers.get(layer).dxf.name if layer in drawing.layers else layer
