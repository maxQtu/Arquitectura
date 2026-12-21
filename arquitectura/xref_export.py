# SPDX-License-Identifier: GPL-3.0-or-later
"""Export editable DXF or verified DWG copies with embedded CAD references."""
from .textos import _t
from collections import Counter
from copy import deepcopy
from pathlib import Path
import os
import shutil
from tempfile import NamedTemporaryFile

import ezdxf
from ezdxf import xref as dxf_xref
from ezdxf.lldxf.const import DXF2018

from core import xrefs
from formats import dwg_bridge
from formats.dwg_bridge import DwgBridgeError

from .linked_elevations import RECORD as VIEW_LINKS
from .plant_references import RECORD as PLANT_LINKS
from .project_files import MASTER, MEMBER


def _inserted_blocks(drawing, spaces):
    """Follow INSERTs into ordinary blocks without traversing an XREF definition."""
    blocks = {}
    pending = list(spaces)
    while pending:
        for insert in pending.pop().query('INSERT'):
            name = insert.dxf.name.casefold()
            if name in blocks:
                continue
            block = drawing.blocks.get(insert.dxf.name)
            if block is not None:
                blocks[name] = block
                if not xrefs.is_xref_block(block):
                    pending.append(block)
    return blocks


def _entity_counts(space):
    return Counter(entity.dxftype() for entity in space)


def _embed(target, block, source, path):
    # Keep the host block origin and its existing INSERTs so the visible
    # position, layers, transforms and clipping of all placements survive.
    before = _entity_counts(block)
    loader = dxf_xref.Loader(source, target, conflict_policy=dxf_xref.ConflictPolicy.XREF_PREFIX)
    loader.load_modelspace(block)
    loader.execute(xref_prefix=block.name)
    if _entity_counts(block) != before + _entity_counts(source.modelspace()):
        raise ValueError(_t('No se pudieron copiar todos los objetos de {a0}.', a0=path))
    flags = xrefs.BLK_XREF | xrefs.BLK_XREF_OVERLAY | xrefs.BLK_EXTERNAL
    block.block.dxf.flags &= ~flags
    block.block.dxf.discard('xref_path')


def _image_definitions(spaces):
    """Only definitions actually used by IMAGE entities in these spaces."""
    seen = set()
    for space in spaces:
        for image in space.query('IMAGE'):
            definition = image.image_def
            if definition is None or not definition.is_alive:
                raise ValueError(_t('Imagen sin definición: {a0}.', a0=image.dxf.handle))
            handle = definition.dxf.handle
            if handle not in seen:
                seen.add(handle)
                yield definition


def _image_source(path, drawing_path):
    """Resolve raster paths relative to their owning DXF, not the host DXF.

    Do not use the DWG/DXF extension fallback of xrefs.resolve_path for images.
    """
    if not path:
        raise ValueError('Imagen sin nombre de archivo.')
    given = Path(path.replace('\\', '/'))
    folder = drawing_path.parent if drawing_path else Path.cwd()
    for candidate in (folder / given, folder / given.name):
        if candidate.is_file():
            return candidate.resolve()
    origin = drawing_path.name if drawing_path else 'plano activo'
    raise ValueError(_t('Imagen no encontrada en {a0}: {a1}.', a0=origin, a1=path))


def _absolutize_images(drawing_path, spaces):
    """Run before merging a source: preserve its own relative path context."""
    for definition in _image_definitions(spaces):
        definition.dxf.filename = str(_image_source(definition.dxf.filename, drawing_path))


def _new_image_folder(destination):
    """Never overwrite an existing set of delivered images."""
    stem = destination.stem + '_imagenes'
    index = 1
    while True:
        path = destination.parent / (stem if index == 1 else f'{stem}_{index}')
        try:
            path.mkdir()
            return path
        except FileExistsError:
            index += 1


def _copy_images(drawing, destination, protected):
    """Copy raster files once, keep IMAGE entities/clipping, set relative paths.

    The caller owns cleanup if the subsequent DXF save fails. All original
    images are read-only; a fresh folder prevents name collisions/overwrites.
    """
    definitions = list(_image_definitions(drawing.blocks))
    if not definitions:
        return None
    sources = {}
    for definition in definitions:
        source = Path(definition.dxf.filename)
        if not source.is_absolute() or not source.is_file():
            raise ValueError(_t('Imagen no disponible: {a0}.', a0=source))
        if source == destination or (destination.exists() and destination.samefile(source)):
            raise ValueError('El destino coincide con una imagen del proyecto.')
        protected.add(source)
        sources.setdefault(source, []).append(definition)
    folder = _new_image_folder(destination)
    try:
        for i, (source, items) in enumerate(sources.items(), 1):
            copied = folder / f'{i:04d}_{source.name}'
            shutil.copy2(source, copied)
            for definition in items:
                definition.dxf.filename = copied.relative_to(destination.parent).as_posix()
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder


def export_dxf(document, destination, *, image_delivery=None, prepare_copy=None, overwrite=True):
    """Embed DXF references and deliver raster files next to the exported DXF.

    image_delivery, if provided, is an empty list receiving the new folder
    on success. Preserve the historical (path, count) return value.
    """
    return _export(document, destination, '.dxf', image_delivery=image_delivery,
                   prepare_copy=prepare_copy,overwrite=overwrite)


def dwg_export_available():
    """Both converters are required: writing alone is not a verified export."""
    return bool(dwg_bridge.find_dxf2dwg() and dwg_bridge.find_dwg2dxf())


def export_dwg(document, destination, *, image_delivery=None):
    """Use IngeCAD's own patched LibreDWG bridge, without saving the master."""
    return _export(document, destination, '.dwg', image_delivery=image_delivery)


def _check_snapshot(drawing, destination):
    if xrefs.xref_blocks(drawing):
        raise ValueError('La copia contiene referencias de dibujo que no se pudieron incrustar.')
    for definition in _image_definitions(drawing.blocks):
        filename = Path(definition.dxf.filename.replace('\\', '/'))
        if filename.is_absolute() or not (destination.parent / filename).is_file():
            raise ValueError(_t('Imagen no disponible como referencia relativa en la copia: {a0}.', a0=filename))


def _check_dwg_contents(before, after, destination):
    """Guard against losses hidden behind surviving outer INSERTs or layouts.

    This is a structural safety net, not a visual or third-party DWG audit.
    Counts are checked by entity type; additional converter bookkeeping is OK.
    """
    _check_snapshot(after, destination)
    # Entity counts alone cannot reveal a layer becoming printable. This
    # matters especially for construction geometry and non-printing frames.
    layers = {layer.dxf.name.casefold(): layer for layer in after.layers}
    for layer in before.layers:
        name = layer.dxf.name
        actual = layers.get(name.casefold())
        if actual is None:
            raise DwgBridgeError(f'No se conservó la capa «{name}».')
        if bool(layer.dxf.get_default('plot')) != bool(actual.dxf.get_default('plot')):
            raise DwgBridgeError(f'No se conservó el estado de impresión de la capa «{name}». '
                                 'Comprueba la versión de LibreDWG o exporta en DXF.')
    layouts = {layout.name.casefold(): layout for layout in after.layouts}
    blocks = {block.name.casefold(): block for block in after.blocks}
    for space in before.layouts:
        actual = layouts.get(space.name.casefold())
        if actual is None or _entity_counts(space) - _entity_counts(actual):
            raise DwgBridgeError(f'No se conservaron todos los objetos de la presentación «{space.name}».')
    for name, space in _inserted_blocks(before, before.layouts).items():
        actual = blocks.get(name)
        if actual is None or _entity_counts(space) - _entity_counts(actual):
            raise DwgBridgeError(f'No se conservaron todos los objetos del bloque «{space.name}».')
    def image_paths(drawing):
        return Counter(Path(image.image_def.dxf.filename.replace('\\', '/')).as_posix()
                       for space in drawing.blocks for image in space.query('IMAGE'))
    if image_paths(before) - image_paths(after):
        raise DwgBridgeError('No se conservaron todas las referencias relativas de imágenes.')


def embed_references(drawing, host_path, destination):
    """Resolve CAD links in a staging drawing and return its protected sources."""
    if destination == host_path:
        raise ValueError('Elige un nombre distinto del plano activo para guardar la copia.')
    _absolutize_images(host_path, drawing.blocks)
    sources = {}
    protected = {host_path} if host_path is not None else set()
    active = [host_path] if host_path is not None else []

    def resolve(current, current_path, spaces):
        definitions = _inserted_blocks(current, spaces)
        used = [block for block in definitions.values() if xrefs.is_xref_block(block)]
        for block in used:
            stored_path = xrefs.xref_path_of(block)
            path = xrefs.resolve_path(current_path, stored_path)
            if path is None:
                origin = current_path.name if current_path else 'plano activo'
                raise ValueError(_t('Referencia no encontrada en {a0}: {a1}.', a0=origin, a1=stored_path or block.name))
            if path == destination:
                raise ValueError(_t('El archivo de destino coincide con un plano emplazado: {a0}.', a0=path))
            if path in active:
                chain = ' → '.join(part.name for part in (*active, path))
                raise ValueError(_t('Referencia circular: {a0}.', a0=chain))
            protected.add(path)
            if path not in sources:
                active.append(path)
                try:
                    child = xrefs.read_drawing(path).doc
                except (OSError, ezdxf.DXFError, DwgBridgeError, RuntimeError, ValueError) as exc:
                    raise ValueError(_t('No se pudo leer el plano emplazado {a0}: {a1}', a0=path, a1=exc)) from exc
                try:
                    child_spaces = (child.modelspace(),)
                    blocks = _inserted_blocks(child, child_spaces)
                    _absolutize_images(path, (*child_spaces, *(b for b in blocks.values() if not xrefs.is_xref_block(b))))
                    resolve(child, path, child_spaces)
                    sources[path] = child
                finally:
                    active.pop()
            child = sources[path]
            if current.dxfversion < child.dxfversion:
                current.dxfversion = DXF2018
            try:
                _embed(current, block, child, path)
            except (ezdxf.DXFError, dxf_xref.XrefError) as exc:
                raise ValueError(_t('No se pudo convertir en bloque {a0}: {a1}', a0=path, a1=exc)) from exc

    resolve(drawing, host_path, drawing.blocks)
    for block in xrefs.xref_blocks(drawing):
        # A definition with no placement must not leave an external link.
        drawing.blocks.delete_block(block.name)
    if destination.exists() and any(destination.samefile(path) for path in protected if path.exists()):
        raise ValueError('El destino coincide con un archivo que forma parte del proyecto.')
    return protected, len(sources)


def _export(document, destination, extension, *, image_delivery=None, prepare_copy=None, overwrite=True):
    destination = Path(destination).resolve()
    if destination.suffix.lower() != extension:
        raise ValueError(_t('El archivo de destino debe tener la extensión {a0}.', a0=extension))
    if not overwrite and destination.exists():
        raise FileExistsError('El DXF de destino ya existe. Elige un nombre nuevo.')

    if extension == '.dwg' and not dwg_export_available():
        raise DwgBridgeError('Para exportar y verificar DWG se necesitan dxf2dwg y dwg2dxf de LibreDWG. Selecciona DXF o instala los conversores de IngeCAD.')

    host_path = Path(document.path).resolve() if document.path else None
    drawing = deepcopy(document.doc)
    protected, source_count = embed_references(drawing, host_path, destination)
    # Keep the generated geometry, but detach the export from the live project
    # so opening it cannot try to reload the old sources or synchronize files.
    for key in (MASTER, MEMBER, VIEW_LINKS, PLANT_LINKS):
        if key in drawing.rootdict:
            del drawing.rootdict[key]
    if prepare_copy is not None:
        prepare_copy(drawing)

    temporary = None
    temporary_dwg = None
    image_folder = None
    committed = False
    try:
        image_folder = _copy_images(drawing, destination, protected)
        with NamedTemporaryFile(dir=destination.parent, prefix='.arquitectura-', suffix='.dxf',
                                delete=False) as handle:
            temporary = Path(handle.name)
        if extension == '.dwg':
            # Use exactly the same R2000 preparation and default repairs as
            # native IngeCAD DWG saves, but only on the independent copy.
            from core.encoding import write_dwg_intermediate
            from core.document import _annotative_save_warnings
            warnings = _annotative_save_warnings(drawing)
            if warnings:
                raise DwgBridgeError('La copia DWG perdería escalas anotativas: ' + '; '.join(warnings))
            write_dwg_intermediate(drawing, temporary)
        else:
            drawing.saveas(temporary)
        reopened = ezdxf.readfile(temporary)
        _check_snapshot(reopened, destination)
        if extension == '.dwg':
            # Check even the downgrade to the intermediary for lost entities.
            _check_dwg_contents(drawing, reopened, destination)
            with NamedTemporaryFile(dir=destination.parent, prefix='.arquitectura-', suffix='.dwg',
                                    delete=False) as handle:
                temporary_dwg = Path(handle.name)
            warnings = dwg_bridge.write_dwg(temporary, temporary_dwg, 'r2000')
            if warnings:
                raise DwgBridgeError('La verificación DWG detectó problemas: ' + '; '.join(warnings))
            with temporary_dwg.open('rb') as handle:
                if handle.read(6) != b'AC1015':
                    raise DwgBridgeError('El conversor no produjo un DWG AutoCAD 2000 válido.')
            verified = dwg_bridge.load_dwg(temporary_dwg).doc
            _check_dwg_contents(reopened, verified, destination)
        if overwrite:
            os.replace(temporary_dwg if temporary_dwg is not None else temporary, destination)
        else:
            try:os.link(temporary,destination)
            except FileExistsError as exc:
                raise FileExistsError('El DXF de destino ya existe. Elige un nombre nuevo.') from exc
            except OSError:
                with destination.open('xb') as output:
                    try:
                        with temporary.open('rb') as source:shutil.copyfileobj(source,output)
                    except Exception:
                        output.close();destination.unlink(missing_ok=True);raise
        committed = True
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        if temporary_dwg is not None:
            temporary_dwg.unlink(missing_ok=True)
        if not committed and image_folder is not None:
            shutil.rmtree(image_folder, ignore_errors=True)
    if image_delivery is not None and image_folder is not None:
        image_delivery.append(image_folder)
    return destination, source_count
