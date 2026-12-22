# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only export of managed DXF levels as native IngeTrazo 1 scene linework.

No IngeTrazo install is needed in IngeCAD. A level uses its source modelspace
coordinates (not the sheet's XREF placement) and the manager's finished-floor
height. Nested block/reference transforms are retained within that source.
"""
from .textos import _t
from collections import Counter
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import ezdxf
from ezdxf import path as dxf_path
from ezdxf.math import Matrix44, Vec3
from core import xrefs
from core.units import MM_PER_INSUNIT, insunits
from .facade_setup import floor_datums

CURVE_TOLERANCE_M = .001
# Keep architectural dimensions accurately representable by Qt float32.
RECENTER_M = 10000.
SUPPORTED_CRS = (25829, 25830, 25831, 32628, 32629, 32630, 32631)
CURVES = {'ARC', 'CIRCLE', 'ELLIPSE', 'SPLINE'}
POLYLINES = {'LWPOLYLINE', 'POLYLINE'}
ANNOTATIONS = {'DIMENSION', 'TEXT', 'MTEXT', 'ATTRIB', 'ATTDEF', 'LEADER', 'MLEADER', 'MULTILEADER', 'TOLERANCE'}
ANNOTATION_LAYERS = {'ARQ-COTAS', 'ARQ-ROTULOS', 'ARQ-ESTANCIAS', 'ARQ-TEXTOS', 'ARQ-ZONAS-NIVEL', 'DEFPOINTS'}


@dataclass(frozen=True)
class ExportOptions:
    omit_furniture: bool = False
    include_hatch_boundaries: bool = False
    include_nonplot: bool = False
    # Unitless source: explicit project-wide fallback only, never guess.
    unitless_m: float | None = None
    epsg: int | None = None
    ground_alt_m: float = 0.
    # Optional on-demand wall solids; default path remains identical to dev11.
    generate_walls: bool = False
    include_reference: bool = True
    # Additional building geometry is imported only for the optional full model.
    elements: tuple = ()
    merge_wall_junctions: bool = False


@dataclass(frozen=True)
class LevelRow:
    index: int
    name: str
    elevation: float
    handle: str


def level_rows(setup):
    if setup is None or not setup.reference_handles:
        raise ValueError('Configura primero los dibujos en el Gestor de niveles.')
    heights = floor_datums(setup.levels, setup.ground_index)
    if setup.roof_slab_m is not None:
        heights += (heights[-1] + setup.levels[-1].height_m + setup.roof_slab_m,)
    return tuple(LevelRow(i, setup.level_name(i), round(z, 9), handle)
                 for i, (z, handle) in enumerate(zip(heights, setup.reference_handles)))


def _reference_path(doc, owner_path, insert, *, label):
    if not xrefs.is_xref_insert(insert):
        raise ValueError(_t('{a0}: la referencia asignada no es un DXF emplazado.', a0=label))
    block = doc.blocks.get(insert.dxf.name)
    path = xrefs.resolve_path(owner_path, xrefs.xref_path_of(block))
    if path is None:
        raise ValueError(_t('{a0}: archivo no encontrado: {a1}.', a0=label, a1=xrefs.xref_path_of(block)))
    if path.suffix.casefold() != '.dxf':
        raise ValueError(_t('{a0}: utiliza un DXF de planta, no {a1}.', a0=label, a1=path.name))
    return path.resolve()


def _source(document, row):
    entity = document.doc.entitydb.get(row.handle)
    if entity is None or not entity.is_alive or entity.dxf.get('owner') != document.doc.modelspace().layout_key:
        raise ValueError(_t('{a0}: la referencia asignada no está en el espacio modelo.', a0=row.name))
    if not xrefs.is_xref_insert(entity):
        raise ValueError(_t('{a0}: la referencia asignada ya no es un DXF emplazado.', a0=row.name))
    if entity.dxf.name in xrefs.unloaded(document):
        raise ValueError(_t('{a0}: carga primero la referencia {a1}.', a0=row.name, a1=entity.dxf.name))
    return _reference_path(document.doc, document.path, entity, label=row.name)


def _metres(drawing, options, path):
    code = insunits(drawing)
    if code and code in MM_PER_INSUNIT:
        return MM_PER_INSUNIT[code] / 1000.
    if code == 0 and options.unitless_m is not None and math.isfinite(options.unitless_m) and options.unitless_m > 0:
        return options.unitless_m
    raise ValueError(_t('{a0}: unidades de dibujo no definidas o no compatibles. Indica las unidades de los DXF sin unidades.', a0=path.name))


def _layer_exclusion(doc, entity, layer_name, options):
    if not entity.is_alive or entity.dxf.get('invisible', 0):
        return 'oculto'
    if layer_name in doc.layers:
        layer = doc.layers.get(layer_name)
        if layer.is_off() or layer.is_frozen():
            return 'capa oculta'
        if not options.include_nonplot and not layer.dxf.get('plot', 1):
            return 'capa no imprimible'
    upper = layer_name.upper()
    if upper in ANNOTATION_LAYERS:
        return 'capa de anotación'
    if options.omit_furniture and any(s in upper for s in ('MOBILIARIO', 'MUEBLES', 'FURNITURE', 'EQUIPAMIENTO')):
        return 'mobiliario'
    return None


def _closed(points):
    pts = list(points)
    if len(pts) > 2 and pts[0] != pts[-1]:
        pts.append(pts[0])
    return pts


class _Linework:
    def __init__(self, options, root_path):
        self.options = options
        self.root_path = root_path
        self.edges = []
        self.skipped = Counter()
        self.documents = {}
        self.curve = 0

    def read(self, path):
        if path not in self.documents:
            try:
                self.documents[path] = ezdxf.readfile(path)
            except (OSError, ezdxf.DXFError) as exc:
                raise ValueError(_t('No se puede leer {a0}: {a1}', a0=path.name, a1=exc)) from exc
        return self.documents[path]

    def add_run(self, points, matrix, scale, curved):
        pts = []
        for p in points:
            v = matrix.transform(Vec3(p))
            xy = (float(v.x * scale), float(v.y * scale))
            if not all(math.isfinite(c) for c in xy):
                raise ValueError('Se han encontrado coordenadas no finitas en una planta.')
            pts.append(xy)
        if curved and len(pts) > 2:
            self.curve += 1
            cid = self.curve
        else:
            cid = None
        for a, b in zip(pts, pts[1:]):
            if math.dist(a, b) > 1e-8:
                self.edges.append((a, b, cid))

    def walk(self, space, owner, matrix, scale, inherited='0', stack=(), depth=0):
        if depth > 32:
            raise ValueError(_t('Demasiados niveles de bloques o referencias en {a0}.', a0=owner.name))
        doc = space.doc
        # Convert the flattening tolerance to this entity's local units. Use
        # a conservative scale bound so nested nonuniform scales are safe.
        axes = [matrix.transform_direction(Vec3(v)).magnitude for v in ((1,0,0),(0,1,0),(0,0,1))]
        stretch = max(1e-12, math.sqrt(sum(x*x for x in axes)))
        sagitta = CURVE_TOLERANCE_M / (scale * stretch)
        for e in space:
            kind = e.dxftype()
            own_layer = e.dxf.get('layer', '0') or '0'
            layer = inherited if own_layer == '0' else own_layer
            reason = _layer_exclusion(doc, e, layer, self.options)
            if reason:
                self.skipped[reason] += 1
                continue
            if kind == 'INSERT':
                block = doc.blocks.get(e.dxf.name)
                if block is None:
                    raise ValueError(_t('Bloque no encontrado: {a0} ({a1}).', a0=e.dxf.name, a1=owner.name))
                # XCLIP cannot be represented faithfully by an untrimmed
                # line mesh. Refuse rather than silently show extra geometry.
                from ezdxf.xclip import XClip
                if XClip(e).has_clipping_path and XClip(e).is_clipping_enabled:
                    raise ValueError(_t('{a0}: el bloque o referencia {a1} tiene un recorte XCLIP activo; desactívalo en una copia para exportar.', a0=owner.name, a1=e.dxf.name))
                instances = e.multi_insert() if e.mcount > 1 else (e,)
                for instance in instances:
                    transform = instance.matrix44() @ matrix
                    if xrefs.is_xref_block(block):
                        source = _reference_path(doc, owner, e, label=owner.name)
                        key = (source, None)
                        if key in stack:
                            raise ValueError(_t('Referencia circular: {a0}.', a0=source.name))
                        child = self.read(source)
                        self.walk(child.modelspace(), source, transform, scale, '0', stack+(key,), depth+1)
                    else:
                        key = (owner, block.name.casefold())
                        if key in stack:
                            raise ValueError(_t('Bloque circular: {a0} ({a1}).', a0=block.name, a1=owner.name))
                        self.walk(block, owner, transform, scale, layer, stack+(key,), depth+1)
                if e.attribs:
                    self.skipped['atributos de texto'] += len(e.attribs)
                continue
            try:
                if kind == 'LINE':
                    self.add_run((e.dxf.start, e.dxf.end), matrix, scale, False)
                elif kind in CURVES or kind in POLYLINES:
                    if kind == 'POLYLINE' and (e.is_poly_face_mesh or e.is_polygon_mesh):
                        self.skipped[kind + ' malla'] += 1
                        continue
                    p = dxf_path.make_path(e)
                    curved = kind in CURVES or bool(getattr(e, 'has_arc', False))
                    if kind == 'POLYLINE':
                        curved = any(abs(v.dxf.get('bulge', 0.)) > 1e-12 for v in e.vertices)
                    self.add_run(p.flattening(sagitta, segments=8), matrix, scale, curved)
                elif kind in ('SOLID', 'TRACE', '3DFACE'):
                    self.add_run(_closed(e.wcs_vertices()), matrix, scale, False)
                elif kind in ('HATCH', 'MPOLYGON') and self.options.include_hatch_boundaries:
                    for p in dxf_path.from_hatch(e):
                        self.add_run(p.flattening(sagitta, segments=8), matrix, scale, False)
                elif kind in ANNOTATIONS or kind in ('HATCH', 'MPOLYGON'):
                    self.skipped[kind] += 1
                else:
                    self.skipped['no compatible: ' + kind] += 1
            except (ValueError, TypeError, ArithmeticError, ezdxf.DXFError) as exc:
                raise ValueError(_t('{a0}: no se pudo convertir {a1} [{a2}]: {a3}', a0=owner.name, a1=kind, a2=e.dxf.get('handle', '-'), a3=exc)) from exc

    def read_level(self):
        drawing = self.read(self.root_path)
        scale = _metres(drawing, self.options, self.root_path)
        self.walk(drawing.modelspace(), self.root_path, Matrix44(), scale, stack=((self.root_path,None),))
        return scale


def _coordinate_frame(all_xy, options):
    """One offset for the ENTIRE project, never a separate offset per floor.

    IGZ native geographic datum is WGS84 lat/lon and UTM in the anchor's zone.
    Convert only when the user explicitly supplied an appropriate CRS.
    """
    if not all_xy:
        raise ValueError('No hay geometría lineal para exportar.')
    epsg = options.epsg
    if epsg is not None:
        if epsg not in SUPPORTED_CRS:
            raise ValueError('Sistema de coordenadas UTM no admitido.')
        from pyproj import Transformer
        zone = epsg % 100
        utm = 32600 + zone
        to_utm = Transformer.from_crs(epsg, utm, always_xy=True)
        to_wgs = Transformer.from_crs(utm, 4326, always_xy=True)
        # Whole-metre anchor near the model, expressed in native WGS84 UTM.
        minx = min(p[0] for p in all_xy)
        miny = min(p[1] for p in all_xy)
        if not (100000 <= minx <= 900000 and 0 <= miny <= 10000000):
            raise ValueError('Las coordenadas no parecen UTM en metros. Selecciona coordenadas locales o comprueba el EPSG.')
        east, north = to_utm.transform(minx, miny, errcheck=True)
        east, north = math.floor(east), math.floor(north)
        lon, lat = to_wgs.transform(east, north, errcheck=True)
        if not (0 <= lat < 84 and int((lon+180)/6)+1 == zone):
            raise ValueError('El origen no corresponde al huso UTM seleccionado.')
        datum = {'lat': lat, 'lon': lon, 'alt': float(options.ground_alt_m)}
        def local(p):
            x, y = to_utm.transform(*p, errcheck=True)
            return (x-east, y-north)
        return local, (east, north), datum
    if max(abs(c) for p in all_xy for c in p) > RECENTER_M:
        ox = math.floor(min(p[0] for p in all_xy))
        oy = math.floor(min(p[1] for p in all_xy))
    else:
        ox = oy = 0.
    return lambda p: (p[0]-ox, p[1]-oy), (ox, oy), None


@dataclass(frozen=True)
class ExportResult:
    path: Path
    levels: tuple
    offset: tuple
    epsg: int | None

    @property
    def edges(self):
        return sum(row['edges'] for row in self.levels)

    @property
    def walls(self):
        return sum(row.get('wall_groups',0) for row in self.levels)

    @property
    def faces(self):
        return sum(row.get('wall_faces',0) for row in self.levels)

    @property
    def issues(self):
        return tuple(f'{row["name"]}: {issue}' for row in self.levels for issue in (*row.get('wall_issues',()),*row.get('building_issues',())))

    @property
    def building_groups(self):
        return sum(sum(row.get('building_counts',{}).values()) for row in self.levels)


def export_igz(document, setup, destination, *, selected=None, options=ExportOptions(), progress=None):
    """Export only assigned level files; never modify a DXF or the level table."""
    def phase(text, fraction):
        if progress is not None:
            progress.phase(text, fraction)
    phase(_t('Preparando la exportación…'), 0.02)
    rows = level_rows(setup)
    all_rows = rows
    if selected is not None:
        selected = set(selected)
        if selected - {r.index for r in rows}:
            raise ValueError('Selección de niveles no válida.')
        rows = tuple(r for r in rows if r.index in selected)
    if not rows:
        raise ValueError('Selecciona al menos un nivel.')
    if not math.isfinite(options.ground_alt_m):
        raise ValueError('Cota geográfica no válida.')
    destination = Path(destination).absolute()
    if destination.suffix.lower() != '.igz':
        raise ValueError('El destino debe tener extensión .igz.')
    if not options.generate_walls and not options.include_reference:
        raise ValueError('Selecciona al menos una modalidad de geometría.')
    wall_data = {}
    building_data = {}
    if options.elements and not options.generate_walls:
        raise ValueError('El modelo ampliado requiere la modalidad 3D.')
    if options.elements:
        from . import igz_building
        if set(options.elements)-set(igz_building.KINDS):
            raise ValueError('Tipo de elemento 3D no admitido.')
    if options.generate_walls:
        # Import exclusively when the user requests solids. No new drawing hook.
        from . import igz_walls
        levels = igz_walls.WallLevels(document, setup, all_rows)
    sources = []
    for index, row in enumerate(rows):
        phase(_t('Leyendo {a0}…', a0=row.name), 0.05 + 0.20 * index / len(rows))
        source = _source(document, row)
        work = _Linework(options, source)
        scale = work.read_level()
        if options.include_reference and not work.edges:
            raise ValueError(_t('{a0}: no hay geometría lineal visible para exportar ({a1}).', a0=row.name, a1=source.name))
        sources.append((row, source, work, scale))
    soffits = {}
    if options.generate_walls:
        phase(_t('Calculando cubiertas e intradós…'), 0.28)
        # Walls and pillars grow to the inclined roof soffit above them,
        # as in the 2D views; the roof may live in the next level file,
        # even when that level is not part of this export.
        from .igz_roof_support import soffits_by_row
        known = {row.index: (work, scale) for row, _s, work, scale in sources}
        def read_source(row):
            if row.index in known:
                work, scale = known[row.index]
                return work.documents[work.root_path], scale
            source = _source(document, row)
            work = _Linework(options, source)
            drawing = work.read(source)
            return drawing, _metres(drawing, options, source)
        soffits = soffits_by_row(document, setup, all_rows, read_source, options)
    for index, (row, source, work, scale) in enumerate(sources):
        base = 0.32 + 0.38 * index / len(sources)
        if options.generate_walls:
            phase(_t('Generando muros 3D de {a0}…', a0=row.name), base)
            wall_data[row.index] = igz_walls.prepare_level(
                row, work, scale, options, levels, soffits.get(row.index))
        if options.elements:
            phase(_t('Generando el modelo 3D de {a0}…', a0=row.name), base + 0.15 / len(sources))
            building_data[row.index] = igz_building.prepare_level(
                document,row,work,scale,options,levels,wall_data[row.index][0],
                soffits.get(row.index))
    # Reject aliases/hard links to any input, even if they have an IGZ suffix.
    protected = {p for _,_,work,_ in sources for p in work.documents}
    if document.path:
        protected.add(Path(document.path).resolve())
    if any(destination.resolve() == p or (destination.exists() and p.exists() and destination.samefile(p)) for p in protected):
        raise ValueError('El destino coincide con un archivo original del proyecto.')
    all_xy = [p for _,_,work,_ in sources for a,b,_ in work.edges for p in (a,b)]
    if options.generate_walls:
        all_xy.extend(p for shells,_,_,_ in wall_data.values() for shell in shells for p in shell.xy)
    if options.elements:
        all_xy.extend(p for parts,_,_ in building_data.values() for part in parts for p in part.xy)
    phase(_t('Montando capas y grupos…'), 0.74)
    local, offset, datum = _coordinate_frame(all_xy, options)
    groups, layers, report = [], [{'name': 'Layer 0'}], []
    # One IngeTrazo folder per level ('Nivel 0', ..., 'Cubierta'), in
    # level order; every family layer of that level goes inside it.
    folders = []
    curve_offset = 0
    for index, (row, source, work, scale) in enumerate(sources):
        phase(_t('Montando {a0}…', a0=row.name), 0.76 + 0.16 * index / len(sources))
        name = f'Planta {row.name}'
        if row.name not in folders:
            folders.append(row.name)
        edges, seen = [], set()
        for a, b, cid in work.edges:
            p, q = (*local(a), row.elevation), (*local(b), row.elevation)
            if not all(math.isfinite(c) for c in (*p,*q)):
                raise ValueError(_t('{a0}: coordenadas no finitas.', a0=row.name))
            if math.dist(p,q) <= 1e-8:
                continue
            # CAD outlines frequently contain identical edges from blocks.
            key = tuple(sorted((tuple(round(c,9) for c in p),tuple(round(c,9) for c in q))))
            if key in seen:
                continue
            seen.add(key)
            edge = {'a': p, 'b': q}
            if cid is not None:
                edge['curve'] = cid + curve_offset
            edges.append(edge)
        if options.include_reference and not edges:
            raise ValueError(_t('{a0}: no hay aristas útiles tras la conversión.', a0=row.name))
        curve_offset += work.curve
        if options.include_reference:
            groups.append({'name': name, 'uid': uuid4().hex, 'layer': name, 'edges': edges, 'faces': [], 'component': False})
            layers.append({'name': name, 'folder': row.name})
        entry = {'name': row.name, 'layer': name, 'source': source.name, 'z_m': row.elevation,
                 'metres_per_unit': scale, 'edges': len(edges) if options.include_reference else 0,
                 'omitted': dict(work.skipped)}
        if options.generate_walls:
            shells, issues, notes, visible_count = wall_data[row.index]
            merges = []
            if options.merge_wall_junctions:
                from .igz_junctions import merge
                shells, merges, merge_notes = merge(shells,row,local)
                notes.extend(merge_notes)
            wall_groups, details, failures = [], [], set()
            for shell in shells:
                owner = shell.id.split('@93-zone-')[0]
                try:
                    group, volume = igz_walls.native_group(shell, row, local)
                    wall_groups.append((owner, group))
                    details.append((owner, {'id':shell.id,'base_m':shell.base,'height_m':shell.height,
                                    'opening_ids':list(shell.openings),'volume_m3_unmerged':volume,
                                    'faces':len(group['faces']),'curved':shell.curved}))
                except ValueError as exc:
                    failures.add(owner)
                    issues.append(f'{shell.id}: {exc}')
            if failures:
                issues.extend(f'{owner}: se omite el muro completo por precisión de destino.' for owner in sorted(failures))
            wall_groups = [g for owner,g in wall_groups if owner not in failures]
            details = [d for owner,d in details if owner not in failures]
            if wall_groups:
                groups.extend(wall_groups)
                layers.append({'name':igz_walls.wall_layer(row),'folder':row.name})
            entry.update(wall_layer=igz_walls.wall_layer(row), wall_source_count=visible_count,
                         wall_groups=len(wall_groups), wall_openings=sum(len(d['opening_ids']) for d in details),
                         wall_faces=sum(d['faces'] for d in details), wall_details=details,
                         wall_issues=issues,wall_notes=notes)
            if options.merge_wall_junctions:
                entry['wall_unions']=merges
        if options.elements:
            from collections import defaultdict
            parts,issues,notes=building_data[row.index]
            # Commit each source element atomically: a failed panel or frame
            # never leaves a misleading half-generated object.
            batches=defaultdict(list)
            for part in parts:batches[(part.kind,part.owner)].append(part)
            counts=Counter();details=[]
            accepted_openings={oid for d in entry.get('wall_details',()) for oid in d['opening_ids']}
            for (kind,owner),batch in batches.items():
                if kind=='carpentry' and owner not in accepted_openings:
                    issues.append(f'Carpintería {owner}: hueco de muro no exportado.')
                    continue
                try:
                    staged=[(p,*igz_building.to_native(p,row,local)) for p in batch]
                except ValueError as exc:
                    issues.append(f'{igz_building.KINDS[kind][1]} {owner}: {exc}. Se omite el elemento completo.')
                    continue
                for part,g,v in staged:
                    groups.append(g);counts[kind]+=1
                    details.append({'type':kind,'id':part.id,'source_id':owner,'faces':len(g['faces']),'volume_m3_unmerged':v})
            for kind in igz_building.KINDS:
                if kind in counts:
                    layers.append({'name':igz_building.layer_name(kind,row),'folder':row.name})
            entry.update(building_counts=dict(counts),building_details=details,building_issues=issues,building_notes=notes)
        report.append(entry)
    if options.generate_walls and not any(r['wall_groups'] or sum(r.get('building_counts',{}).values()) for r in report):
        issues = '; '.join(f'{r["name"]}: {issue}' for r in report for issue in r['wall_issues'][:3])
        extra_issues='; '.join(issue for r in report for issue in r.get('building_issues',())[:3])
        raise ValueError(_t('No se ha podido generar ningún elemento 3D. ')+(issues or extra_issues or 'Comprueba que los DXF contienen elementos inteligentes visibles.'))
    folders = [f for f in folders if any(l.get('folder') == f for l in layers)]
    scene = {'edges': [], 'faces': [], 'groups': groups, 'layers': layers,
             'layer_folders': folders, 'ifc_namespace': uuid4().hex,
             'plugin_data': {'ingecad_level_export': {'version': 2 if options.generate_walls else 1, 'coordinate_offset_m': offset,
                  'source_epsg': options.epsg, 'levels': report, 'curve_tolerance_m': CURVE_TOLERANCE_M}}}
    if options.generate_walls:
        scene['plugin_data']['ingecad_level_export'].update(mode='walls3d',reference_planes=options.include_reference,
            walls_are_independent=True, junctions_not_boolean_unioned=True, wall_curve_tolerance_m=igz_walls.SAGITTA)
    if options.elements or options.merge_wall_junctions:
        scene['plugin_data']['ingecad_level_export'].update(version=3,mode='building3d',elements=list(options.elements),
            walls_are_independent=not any(r.get('wall_unions') for r in report),
            junctions_not_boolean_unioned=True,orthogonal_wall_unions=options.merge_wall_junctions)
    if datum is not None:
        scene['georef'] = {'datum': datum}
    # A textured face (the chain-link mesh) makes the document an IngeTrazo
    # format-2 ZIP container: document.json plus the image under textures/,
    # exactly as IngeTrazo itself writes it. Untextured stays plain JSON.
    phase(_t('Escribiendo el archivo IGZ…'), 0.95)
    textured = any('texture' in face for group in groups for face in group.get('faces', ()))
    payload = {'igz_format': 2 if textured else 1, 'scene': scene}
    temp = None
    try:
        with NamedTemporaryFile(mode='wb', suffix='.igz', prefix='.arquitectura-',
                                dir=destination.parent, delete=False) as f:
            temp = Path(f.name)
            doc = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            if textured:
                import zipfile
                from .igz_building import TEXTURES
                used={face['texture']['embed'] for group in groups
                      for face in group.get('faces', ()) if 'texture' in face}
                with zipfile.ZipFile(f, 'w') as zf:
                    zf.writestr('document.json', doc, compress_type=zipfile.ZIP_DEFLATED)
                    for member in sorted(used):
                        zf.writestr(member, TEXTURES[member], compress_type=zipfile.ZIP_STORED)
            else:
                f.write(doc.encode('utf-8'))
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, destination)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()
    phase(_t('Modelo generado.'), 1.0)
    return ExportResult(destination, tuple(report), offset, options.epsg)
