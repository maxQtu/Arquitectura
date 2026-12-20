# SPDX-License-Identifier: GPL-3.0-or-later
"""Distributed DXF project registry, with explicit metric plan alignment.

The master DXF owns membership, levels and review signatures. Plant DXFs
store only a backlink. No external files are ever written by this module.
The signature is a reviewed source revision, NOT a generated projection.
"""
from .textos import _t
from dataclasses import asdict, dataclass, replace
from pathlib import Path
import hashlib
import json
import math
import os
import re
from types import SimpleNamespace

import ezdxf
from core.commands import Command
from core import xrefs
from .actions import _check_modelspace
from .annotations import _remove_created_entry, unit_factor, MM_PER_INSUNIT, insunits
from .project_levels import _text, _number, new_id, read_project, reference_status

MASTER = 'INGECAD_ARCH_PROJECT_FILES_V1'
MEMBER = 'INGECAD_ARCH_PROJECT_MEMBER_V1'


def _drawing(document):
    return getattr(document, 'doc', document)


def _json(value):
    return json.dumps(value, ensure_ascii=True, separators=(',', ':'), sort_keys=True, allow_nan=False)


def _path(value):
    return _text(value, 'Ruta DXF', 2048).replace('\\', '/')


def active_path(document):
    path = getattr(document, 'path', None)
    if path is None or Path(path).suffix.lower() != '.dxf' or not Path(path).is_file():
        raise ValueError('Guarda primero el dibujo activo como DXF.')
    return Path(path).resolve()


def resolve(owner, relative):
    # Deliberately no basename or DWG fallback: the wrong drawing is worse
    # than a missing file. Relative paths survive moving the whole project.
    return (Path(owner).parent / _path(relative)).resolve()


def relative_path(owner, target):
    target = Path(target).resolve()
    try:
        return Path(os.path.relpath(target, Path(owner).resolve().parent)).as_posix()
    except ValueError:  # different Windows drive
        return target.as_posix()


def known_factor(drawing):
    code = insunits(_drawing(drawing))
    return unit_factor(drawing) if code and code in MM_PER_INSUNIT else None


@dataclass(frozen=True)
class Alignment:
    """local drawing units -> common project metres; rigid plan transform."""
    metres_per_unit: float = 1.
    x_m: float = 0.
    y_m: float = 0.
    angle_deg: float = 0.

    def __post_init__(self):
        for k, lo, hi in (('metres_per_unit', 1e-12, 1e12), ('x_m', -1e9, 1e9),
                          ('y_m', -1e9, 1e9), ('angle_deg', -360., 360.)):
            object.__setattr__(self, k, _number(getattr(self, k), k, lo, hi))

    def to_project(self, point):
        a = math.radians(self.angle_deg); c, s = math.cos(a), math.sin(a)
        x, y = (float(point[i])*self.metres_per_unit for i in (0,1))
        return self.x_m+c*x-s*y, self.y_m+s*x+c*y

    def from_project(self, point):
        a = math.radians(self.angle_deg); c, s = math.cos(a), math.sin(a)
        x, y = point[0]-self.x_m, point[1]-self.y_m
        return (c*x+s*y)/self.metres_per_unit, (-s*x+c*y)/self.metres_per_unit

    def map_to(self, other, point):
        return other.from_project(self.to_project(point))


@dataclass(frozen=True)
class PlantFile:
    id: str
    path: str
    levels: tuple
    alignment: Alignment = Alignment()
    reviewed: str = ''
    unit_code: int = 6

    def __post_init__(self):
        object.__setattr__(self, 'id', _text(self.id, 'Identificador de archivo', 80))
        object.__setattr__(self, 'path', _path(self.path))
        if Path(self.path).suffix.lower() != '.dxf':
            raise ValueError('Solo se admiten archivos DXF de planta.')
        if not isinstance(self.levels, (list, tuple)) or not self.levels:
            raise ValueError('Asigna al menos un nivel al archivo.')
        ids = tuple(sorted(_text(v, 'Nivel', 80) for v in self.levels))
        if len(set(ids)) != len(ids):
            raise ValueError('Nivel repetido en el archivo.')
        object.__setattr__(self, 'levels', ids)
        if not isinstance(self.alignment, Alignment):
            raise ValueError('Correspondencia de coordenadas no válida.')
        if not isinstance(self.reviewed, str) or (self.reviewed and not re.fullmatch('[a-f0-9]{64}', self.reviewed)):
            raise ValueError('Firma de revisión no válida.')
        if type(self.unit_code) is not int or (self.unit_code != 0 and self.unit_code not in MM_PER_INSUNIT):
            raise ValueError('Unidad DXF no compatible.')
        if self.unit_code and not math.isclose(self.alignment.metres_per_unit, MM_PER_INSUNIT[self.unit_code]/1000, rel_tol=1e-10):
            raise ValueError('El factor no coincide con las unidades DXF.')


@dataclass(frozen=True)
class FileProject:
    id: str
    files: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, 'id', _text(self.id, 'Identificador de proyecto', 80))
        if not isinstance(self.files, (list, tuple)) or len(self.files) > 1000 or not all(isinstance(f, PlantFile) for f in self.files):
            raise ValueError('Registro de archivos no válido.')
        files = tuple(self.files)
        if len({f.id for f in files}) != len(files):
            raise ValueError('Identificador de archivo repetido.')
        if len({lid for f in files for lid in f.levels}) != sum(len(f.levels) for f in files):
            raise ValueError('Cada nivel debe tener un único DXF de origen en esta fase.')
        object.__setattr__(self, 'files', files)

    def for_level(self, level_id):
        return next((f for f in self.files if level_id in f.levels), None)


@dataclass(frozen=True)
class Membership:
    project_id: str
    file_id: str
    master_path: str

    def __post_init__(self):
        for key in ('project_id', 'file_id'):
            object.__setattr__(self, key, _text(getattr(self, key), 'Identificador', 80))
        object.__setattr__(self, 'master_path', _path(self.master_path))
        if Path(self.master_path).suffix.lower() != '.dxf':
            raise ValueError('El proyecto principal debe ser DXF.')


def _tags(document, key):
    record = _drawing(document).rootdict.get(key)
    if record is None:
        return None
    if record.dxftype() != 'XRECORD':
        raise ValueError('Registro de proyecto distribuido no válido.')
    tags = tuple(record.tags)
    if any(t.code != 1 or not isinstance(t.value, str) for t in tags):
        raise ValueError('Etiquetas del proyecto distribuido no válidas.')
    return tags


def _read(document, key):
    tags = _tags(document, key)
    if tags is None:
        return None
    try:
        data = json.loads(''.join(t.value for t in tags))
        if type(data.get('schema')) is not int or data.pop('schema') != 1:
            raise ValueError('Versión de registro no compatible.')
        if key == MEMBER:
            return Membership(**data)
        files = []
        for f in data.pop('files'):
            files.append(PlantFile(**{**f, 'alignment': Alignment(**f['alignment'])}))
        return FileProject(files=files, **data)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError(_t('No se puede leer el registro distribuido: ')+_t(str(exc))) from exc


def read_files(document):
    return _read(document, MASTER)


def read_member(document):
    return _read(document, MEMBER)


def validate_registry(document, registry):
    owner = active_path(document)
    if read_member(document) is not None:
        raise ValueError('Un archivo de planta no puede ser también el coordinador.')
    project = read_project(document)
    if project is None or not project.levels:
        raise ValueError('Define primero los niveles en el Gestor de niveles.')
    if not {lid for f in registry.files for lid in f.levels} <= {l.id for l in project.levels}:
        raise ValueError('Hay archivos asignados a niveles inexistentes.')
    paths = [resolve(owner, f.path) for f in registry.files]
    if owner in paths or len(set(paths)) != len(paths):
        raise ValueError('No se admite el coordinador como planta ni rutas de planta duplicadas.')
    # The optional coordination registry must not overlap plant membership.
    root = _drawing(document).rootdict
    if 'INGECAD_ARCH_COORD_DOCUMENT_V1' in root:
        raise ValueError('Desvincula primero este documento de coordinación.')
    if 'INGECAD_ARCH_COORDINATION_V1' in root:
        from .project_coordination import read_coordination
        coordination = read_coordination(document)
        if coordination.project_id != registry.id or set(paths).intersection(resolve(owner, e.path) for e in coordination.entries):
            raise ValueError('El registro de plantas entra en conflicto con los documentos de coordinación.')
    return project


def protect_levels(document, project):
    registry = read_files(document)
    if registry and not {lid for f in registry.files for lid in f.levels} <= {l.id for l in project.levels}:
        raise ValueError('Hay archivos vinculados a los niveles que se eliminarían. Revisa ARCHPROJECTFILES primero.')


class ChangeFileRecord(Command):
    name = 'Proyecto distribuido: archivos y vinculación'

    def __init__(self, document, key, value):
        _check_modelspace(document)
        self.drawing = document.doc
        self.path = active_path(document)
        if key not in (MASTER, MEMBER):
            raise ValueError('Registro desconocido.')
        self.key = key
        previous = _read(document, key)  # fail closed for bad or future record
        if key == MASTER:
            if not isinstance(value, FileProject):
                raise ValueError('Registro principal no válido.')
            validate_registry(document, value)
            if previous and previous.id != value.id:
                raise ValueError('No se puede cambiar el identificador de un proyecto existente.')
        elif value is not None:
            if not isinstance(value, Membership) or read_files(document) is not None:
                raise ValueError('Vinculación de planta no válida.')
            if previous and (previous.project_id, previous.file_id) != (value.project_id, value.file_id):
                raise ValueError('Desvincula explícitamente el archivo antes de cambiar de proyecto o identidad.')
            locate_member(document, value)
        self.value = value
        self.old = _tags(document, key)
        self.new = None if value is None else _json({'schema': 1, **asdict(value)})
        self.applied = False
        self.after = None

    def _guard(self, document, tags):
        if document.doc is not self.drawing or active_path(document) != self.path or _tags(document, self.key) != tags:
            raise ValueError('El dibujo, su ruta o el registro de proyecto ha cambiado.')

    def do(self, document):
        if self.applied:
            raise ValueError('Cambio ya aplicado.')
        self._guard(document, self.old)
        if self.key == MASTER:
            validate_registry(document, self.value)
        elif self.value is not None:
            locate_member(document, self.value)
        root = self.drawing.rootdict
        if self.new is None:
            if self.key in root:
                _remove_created_entry(self.drawing, root, self.key)
        else:
            record = root.get(self.key)
            if record is None:
                record = root.add_xrecord(self.key)
            record.reset([(1, self.new[i:i+240]) for i in range(0, len(self.new), 240)])
        self.after = _tags(document, self.key)
        self.applied = True
        document.mark_dirty_no_revision()

    def undo(self, document):
        if not self.applied:
            raise ValueError('Cambio no aplicado.')
        # Undo after Save As is permitted: original relative metadata is
        # restored, and any changed path is reported by the next validation.
        if document.doc is not self.drawing or _tags(document, self.key) != self.after:
            raise ValueError('El registro de proyecto ha cambiado.')
        root = self.drawing.rootdict
        if self.old is None:
            if self.key in root:
                _remove_created_entry(self.drawing, root, self.key)
        else:
            record = root.get(self.key)
            if record is None:
                record = root.add_xrecord(self.key)
            record.reset(self.old)
        self.applied = False
        document.mark_dirty_no_revision()


def _disk(path):
    """Read exact saved DXF and hash it. Do not rely on XREF render cache."""
    path = Path(path)
    if path.suffix.lower() != '.dxf':
        raise ValueError('No es un DXF.')
    def stamp():
        s = path.stat()
        return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns
    before = stamp()
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            h.update(chunk)
    drawing = ezdxf.readfile(path)
    if before != stamp():
        raise ValueError('El archivo cambió mientras se leía. Repite la comprobación.')
    return drawing, h.hexdigest()


def locate_member(document, membership=None):
    """Resolve coordinator from a plant; verify identity AND exact path."""
    if 'INGECAD_ARCH_COORD_DOCUMENT_V1' in _drawing(document).rootdict:
        raise ValueError('Desvincula primero este documento de coordinación.')
    member = membership if membership is not None else read_member(document)
    if member is None:
        raise ValueError('Este dibujo no está vinculado a un proyecto.')
    source = active_path(document)
    master = resolve(source, member.master_path)
    if master == source:
        raise ValueError('Vínculo circular al propio archivo.')
    drawing, _ = _disk(master)
    registry = read_files(drawing)
    if registry is None or registry.id != member.project_id or read_member(drawing) is not None:
        raise ValueError('El coordinador no corresponde al proyecto vinculado.')
    entry = next((f for f in registry.files if f.id == member.file_id), None)
    if entry is None or resolve(master, entry.path) != source:
        raise ValueError('Este archivo no coincide con la ruta e identidad registradas en el coordinador.')
    project = validate_registry(SimpleNamespace(doc=drawing, path=master), registry)
    if not set(entry.levels) <= {l.id for l in project.levels}:
        raise ValueError('Los niveles del archivo ya no existen en el coordinador.')
    factor = known_factor(document)
    if insunits(_drawing(document)) != entry.unit_code or (factor is not None and not math.isclose(factor, entry.alignment.metres_per_unit, rel_tol=1e-10)):
        raise ValueError('Las unidades de la planta no coinciden con el registro.')
    return master, registry, entry, project


def saved_coordinator(path):
    drawing, _ = _disk(path)
    return SimpleNamespace(doc=drawing, path=Path(path).resolve())


def membership_for(document, master_path):
    source = active_path(document)
    master = Path(master_path).resolve()
    drawing, _ = _disk(master)
    registry = read_files(drawing)
    if not registry or master == source:
        raise ValueError('Selecciona el DXF coordinador previamente registrado y guardado.')
    entries = [f for f in registry.files if resolve(master, f.path) == source]
    if len(entries) != 1:
        raise ValueError('La planta no tiene una asignación única en ese coordinador.')
    member = Membership(registry.id, entries[0].id, relative_path(source, master))
    locate_member(document, member)
    return member


@dataclass(frozen=True)
class Review:
    file: PlantFile
    state: str
    detail: str = ''
    signature: str = ''


def review_files(document, registry=None):
    registry = registry if registry is not None else read_files(document)
    if registry is None:
        raise ValueError('Crea primero el registro con ARCHPROJECTFILES.')
    project = validate_registry(document, registry)
    owner = active_path(document)
    out = []
    for f in registry.files:
        try:
            target = resolve(owner, f.path)
            if not target.is_file():
                out.append(Review(f, 'Ausente', 'Ruta exacta no encontrada.')); continue
            drawing, digest = _disk(target)
            if read_files(drawing) is not None:
                raise ValueError('Un coordinador no puede registrarse como planta.')
            member = read_member(drawing)
            if member is not None and (member.project_id != registry.id or member.file_id != f.id or resolve(target, member.master_path) != owner):
                raise ValueError('La planta pertenece a otro proyecto, ruta o identidad.')
            factor = known_factor(drawing)
            if insunits(drawing) != f.unit_code or (factor is not None and not math.isclose(factor, f.alignment.metres_per_unit, rel_tol=1e-10)):
                raise ValueError('Las unidades DXF han cambiado. Revisa la correspondencia.')
            levels = sorted((asdict(l) for l in project.levels if l.id in f.levels), key=lambda l:l['id'])
            # Reference placement/handle is for views, not interplant mapping.
            for level in levels:
                level.pop('reference', None)
            signature = hashlib.sha256(_json([digest, f.id, f.levels, f.unit_code, asdict(f.alignment), levels, project.datum_m]).encode('ascii')).hexdigest()
            if member is None:
                state, detail = 'Sin vincular', 'Abre la planta, ejecuta ARCHPROJECTLINK y guarda.'
                signature = ''  # no baseline for unverified identity
            else:
                state = 'Revisado' if f.reviewed == signature else 'Cambios pendientes' if f.reviewed else 'Primera revisión'
                detail = 'Archivo guardado; no incluye cambios sin guardar en otras ventanas.'
            out.append(Review(f, state, detail, signature))
        except Exception as exc:
            out.append(Review(f, 'Revisar', str(exc)))
    return tuple(out)


def acknowledge(document, registry, reviewed):
    """Acknowledge ONLY the source revisions the user has just inspected."""
    current = read_files(document)
    if current != registry:
        raise ValueError('El registro ha cambiado. Repite la comprobación.')
    latest = review_files(document, registry)
    wanted = {r.file.id: r.signature for r in reviewed if r.signature}
    found = {r.file.id:r.signature for r in latest if r.signature}
    if any(found.get(key) != sig for key,sig in wanted.items()):
        raise ValueError('Alguna fuente o cota cambió durante la revisión. Repite la comprobación.')
    return replace(registry, files=tuple(replace(f, reviewed=wanted[f.id]) if f.id in wanted else f for f in registry.files))


def import_candidates(document):
    """Group references and zone levels by exact source path, not INSERT xy."""
    from .level_zones import read_zones, read_overrides, scope_status
    project = read_project(document)
    owner = active_path(document)
    if not project:
        raise ValueError('Define primero los niveles en el Gestor de niveles.')
    grouped, issues = {}, []
    def add(ref, level_id):
        if ref is None:
            return
        if reference_status(document, ref) != 'Disponible':
            issues.append(f'{ref.name}: referencia no disponible.'); return
        block = document.doc.blocks.get(ref.name)
        # The classic XREF reader may fall back to another directory or
        # extension. Distributed membership must not adopt that fallback.
        raw_path = xrefs.xref_path_of(block)
        path = resolve(owner, raw_path) if raw_path else None
        if path is None or not path.is_file() or path.suffix.lower() != '.dxf' or path == owner:
            issues.append(f'{ref.name}: ruta DXF exacta no disponible; asigna manualmente.'); return
        grouped.setdefault(path, set()).add(level_id)
    for l in project.levels:
        add(l.reference, l.id)
    for z in (*read_zones(document), *read_overrides(document)):
        if z.scope.reference and scope_status(document, z.scope) != 'Disponible':
            issues.append(f'{z.scope.label}: revisar origen de zona.'); continue
        add(z.scope.reference, z.level_id)
    counts = {}
    for ids in grouped.values():
        for lid in ids:
            counts[lid] = counts.get(lid, 0)+1
    rows = []
    for path, ids in sorted(grouped.items(),key=lambda item:str(item[0])):
        if any(counts[lid] > 1 for lid in ids):
            issues.append(f'{path.name}: nivel compartido por varios archivos; asignar manualmente.'); continue
        try:
            drawing, _ = _disk(path)
            if read_files(drawing) is not None:
                raise ValueError('Es un coordinador.')
            member = read_member(drawing)
            existing = read_files(document)
            if member is not None and (existing is None or member.project_id != existing.id or not any(f.id == member.file_id and resolve(owner,f.path)==path for f in existing.files) or resolve(path,member.master_path) != owner):
                raise ValueError('Tiene otro vínculo; revísalo antes de importar.')
            factor = known_factor(drawing)
            if factor is None:
                raise ValueError('Unidades sin definir; asignar manualmente.')
            rows.append(PlantFile(new_id(), relative_path(owner,path),tuple(ids),Alignment(factor), unit_code=insunits(drawing)))
        except Exception as exc:
            issues.append(f'{path.name}: {exc}')
    return tuple(rows), tuple(dict.fromkeys(issues))
