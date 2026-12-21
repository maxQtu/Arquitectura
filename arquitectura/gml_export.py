# SPDX-License-Identifier: GPL-3.0-or-later
"""Cadastral INSPIRE GML export from georeferenced closed CAD polygons.

Does not transform local coordinates. Each selected building contour is exported as an independent feature.
Formal schema validation and cadastral approval must be performed externally.
"""
from __future__ import annotations
from .textos import _t

import os
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

GML = 'http://www.opengis.net/gml/3.2'
CP = 'http://inspire.ec.europa.eu/schemas/cp/4.0'
BASE = 'http://inspire.ec.europa.eu/schemas/base/3.3'
BU_CORE = 'http://inspire.ec.europa.eu/schemas/bu-core2d/4.0'
BU_EXT = 'http://inspire.ec.europa.eu/schemas/bu-ext2d/4.0'
XSI = 'http://www.w3.org/2001/XMLSchema-instance'
CRS_CODES = (25829, 25830, 25831, 32628)
CONSTRUCTION_CONDITIONS = ('functional', 'declined', 'ruin', 'underConstruction', 'demolished')
for prefix, uri in (('gml', GML), ('cp', CP), ('base', BASE),
                    ('bu-core2d', BU_CORE), ('bu-ext2d', BU_EXT), ('xsi', XSI)):
    ET.register_namespace(prefix, uri)


def tag(ns, local):
    return f'{{{ns}}}{local}'


def add(parent, ns, local, value=None, **attrs):
    element = ET.SubElement(parent, tag(ns, local), attrs)
    if value is not None:
        element.text = str(value)
    return element


def extract_polygon(entity, *, accept_joined=False):
    """Read one native closed LWPOLYLINE/POLYLINE (straight edges only)."""
    typ = entity.dxftype()
    if typ == 'LWPOLYLINE':
        coords = list(entity.get_points('xyb'))
        if not entity.closed and not (accept_joined and len(coords) >= 4 and
                                      math.dist(coords[0][:2], coords[-1][:2]) < 1e-7):
            raise ValueError('La polilínea no está cerrada.')
        if any(abs(p[2]) > 1e-12 for p in coords):
            raise ValueError('Convierte los arcos de la polilínea en segmentos antes de exportar.')
        points = [(float(x), float(y)) for x, y, _ in coords]
    elif typ == 'POLYLINE':
        if not entity.is_2d_polyline:
            raise ValueError('Selecciona una polilínea 2D cerrada.')
        vertices = list(entity.vertices)
        if not entity.is_closed and not (accept_joined and len(vertices) >= 4 and
                  math.dist(tuple(vertices[0].dxf.location)[:2],
                            tuple(vertices[-1].dxf.location)[:2]) < 1e-7):
            raise ValueError('La polilínea no está cerrada.')
        if any(abs(float(v.dxf.bulge)) > 1e-12 for v in vertices):
            raise ValueError('Convierte los arcos de la polilínea en segmentos antes de exportar.')
        points = [(float(v.dxf.location.x), float(v.dxf.location.y)) for v in vertices]
    else:
        raise ValueError('Selecciona una única polilínea cerrada (LWPOLYLINE o POLYLINE).')
    if len(points) >= 2 and math.dist(points[0], points[-1]) < 1e-7:
        points.pop()
    return points


def _cross(a, b, c):
    return (b[0]-a[0]) * (c[1]-a[1]) - (b[1]-a[1]) * (c[0]-a[0])


def _intersects(a, b, c, d):
    eps = 1e-8
    o1, o2, o3, o4 = _cross(a,b,c), _cross(a,b,d), _cross(c,d,a), _cross(c,d,b)
    if ((o1 > eps and o2 < -eps or o1 < -eps and o2 > eps) and
        (o3 > eps and o4 < -eps or o3 < -eps and o4 > eps)):
        return True
    def within(p, start, end):
        return (abs(_cross(start,end,p)) <= eps and
                min(start[0],end[0])-eps <= p[0] <= max(start[0],end[0])+eps and
                min(start[1],end[1])-eps <= p[1] <= max(start[1],end[1])+eps)
    return any((within(p,x,y) for p,x,y in ((c,a,b),(d,a,b),(a,c,d),(b,c,d))))


def prepare_polygon(points, epsg):
    """Centimetre rounded UTM polygon: reject invalid/self-intersecting contours."""
    if epsg not in CRS_CODES:
        raise ValueError('EPSG no admitido para el formato catastral español.')
    pts = [(round(float(x), 2), round(float(y), 2)) for x, y in points]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    if len(pts) < 3 or len(set(pts)) < 3 or len(set(pts)) != len(pts):
        raise ValueError('El contorno debe tener al menos tres vértices distintos.')
    for x,y in pts:
        if not (math.isfinite(x) and math.isfinite(y) and 100000 <= x <= 900000
                and 2500000 <= y <= 5000000):
            raise ValueError('Las coordenadas no parecen UTM georreferenciadas en metros. No se exporta un plano local.')
    for i in range(len(pts)):
        if math.dist(pts[i], pts[(i+1)%len(pts)]) < .01:
            raise ValueError('Hay segmentos degenerados o menores de un centímetro.')
        for j in range(i+1,len(pts)):
            if j in (i, (i+1)%len(pts)) or i == (j+1)%len(pts):
                continue
            if _intersects(pts[i],pts[(i+1)%len(pts)],pts[j],pts[(j+1)%len(pts)]):
                raise ValueError('El polígono se cruza o se toca a sí mismo.')
    double_area = sum(pts[i][0]*pts[(i+1)%len(pts)][1] -
                      pts[(i+1)%len(pts)][0]*pts[i][1] for i in range(len(pts)))
    area = abs(double_area)/2
    if area < .01:
        raise ValueError('El área del polígono es demasiado pequeña.')
    # Official building example: exterior clockwise.
    if double_area > 0:
        pts.reverse()
    pts.append(pts[0])
    return pts, area


def _geometry(parent, points, epsg, prefix, building=False):
    srs = f'http://www.opengis.net/def/crs/EPSG/0/{epsg}'
    def surface(target):
        surf = add(target, GML, 'Surface', **{tag(GML,'id'):f'Surface_{prefix}', 'srsName':srs})
        patches = add(surf,GML,'patches')
        patch = add(patches,GML,'PolygonPatch')
        ring = add(add(patch,GML,'exterior'),GML,'LinearRing')
        add(ring,GML,'posList', ' '.join(f'{x:.2f} {y:.2f}' for x,y in points),
            srsDimension='2', count=str(len(points)))
    if building:
        geom = add(parent,BU_EXT,'geometry')
        body = add(geom,BU_CORE,'BuildingGeometry')
        surface(add(body,BU_CORE,'geometry'))
        add(body,BU_CORE,'horizontalGeometryEstimatedAccuracy','0.10',uom='m')
        add(body,BU_CORE,'horizontalGeometryReference','footPrint')
        add(body,BU_CORE,'referenceGeometry','true')
    else:
        multi = add(add(parent,CP,'geometry'),GML,'MultiSurface',
                    **{tag(GML,'id'):f'MultiSurface_{prefix}', 'srsName':srs})
        surface(add(multi,GML,'surfaceMember'))


def generate_gml(kind, polygon, *, epsg, identifier, floors=1):
    if kind not in ('parcel','building'):
        raise ValueError('Tipo GML desconocido.')
    identifier = identifier.strip().upper()
    if not re.fullmatch(r'[A-Z0-9_-]{1,64}', identifier):
        raise ValueError('Indica un identificador sin espacios (letras, números, guion o guion bajo).')
    pts, area = prepare_polygon(polygon, int(epsg))
    if kind == 'building' and not (1 <= floors <= 150):
        raise ValueError('El número de plantas debe estar entre 1 y 150.')
    # Keep parcel namespace registrations identical to the original exporter.
    for prefix, uri in (('cp', CP), ('base', BASE),
                        ('bu-core2d', BU_CORE), ('bu-ext2d', BU_EXT)):
        ET.register_namespace(prefix, uri)
    root = ET.Element(tag(GML,'FeatureCollection'), {tag(GML,'id'):'ES.ARQUITECTURA.EXPORT'})
    today = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
    if kind == 'parcel':
        prefix = 'ES.SDGC.CP.'+identifier
        parcel = add(add(root,GML,'featureMember'),CP,'CadastralParcel',
                     **{tag(GML,'id'):prefix})
        add(parcel,CP,'areaValue',f'{area:.2f}',uom='m2')
        add(parcel,CP,'beginLifespanVersion',today)
        add(parcel,CP,'endLifespanVersion',**{tag(XSI,'nil'):'true',
            'nilReason':'http://inspire.ec.europa.eu/codelist/VoidReasonValue/Unpopulated'})
        _geometry(parcel,pts,epsg,prefix)
        ident=add(parcel,CP,'inspireId')
        base=add(ident,BASE,'Identifier')
        add(base,BASE,'localId',identifier)
        add(base,BASE,'namespace','ES.SDGC.CP')
        add(parcel,CP,'label',identifier)
        add(parcel,CP,'nationalCadastralReference',identifier)
        ref=add(parcel,CP,'referencePoint')
        point=add(ref,GML,'Point',**{tag(GML,'id'):'ReferencePoint_'+prefix,
                                     'srsName':f'http://www.opengis.net/def/crs/EPSG/0/{epsg}'})
        add(point,GML,'pos',f'{sum(x for x,y in pts[:-1])/len(pts[:-1]):.2f} '
                            f'{sum(y for x,y in pts[:-1])/len(pts[:-1]):.2f}')
    else:
        prefix='ES.LOCAL.BU.'+identifier
        building=add(add(root,GML,'featureMember'),BU_EXT,'Building',
                     **{tag(GML,'id'):prefix})
        add(building,BU_CORE,'beginLifespanVersion',today)
        add(building,BU_CORE,'conditionOfConstruction','functional')
        ident=add(add(building,BU_CORE,'inspireId'),BASE,'Identifier')
        add(ident,BASE,'localId',identifier)
        add(ident,BASE,'namespace','ES.LOCAL.BU')
        _geometry(building,pts,epsg,prefix,building=True)
        add(building,BU_EXT,'numberOfFloorsAboveGround',str(floors))
    ET.indent(root,space='  ')
    return ET.tostring(root,encoding='utf-8',xml_declaration=True),area




# The cadastral buildings profile is NOT the parcels profile.  Spain's
# BuildingExtended2D export uses the 2.0 namespaces of the supplied reference.
BU_CAD_CORE = 'http://inspire.jrc.ec.europa.eu/schemas/bu-core2d/2.0'
BU_CAD_EXT = 'http://inspire.jrc.ec.europa.eu/schemas/bu-ext2d/2.0'
BU_CAD_BASE = 'urn:x-inspire:specification:gmlas:BaseTypes:3.2'
for _prefix, _uri in (('bu-core2d', BU_CAD_CORE), ('bu-ext2d', BU_CAD_EXT),
                      ('base', BU_CAD_BASE)):
    ET.register_namespace(_prefix, _uri)


def _cadastral_envelope(parent, polygons, epsg):
    coordinates = [point for poly in polygons for point in poly]
    min_x = min(x for x, _ in coordinates)
    max_x = max(x for x, _ in coordinates)
    min_y = min(y for _, y in coordinates)
    max_y = max(y for _, y in coordinates)
    envelope = add(add(parent, GML, 'boundedBy'), GML, 'Envelope',
                   srsName=f'urn:ogc:def:crs:EPSG::{epsg}')
    add(envelope, GML, 'lowerCorner', f'{min_x:.2f} {min_y:.2f}')
    add(envelope, GML, 'upperCorner', f'{max_x:.2f} {max_y:.2f}')


def _cadastral_identifier(parent, local_id):
    block = add(add(parent, BU_CAD_CORE, 'inspireId'), BU_CAD_BASE, 'Identifier')
    add(block, BU_CAD_BASE, 'localId', local_id)
    add(block, BU_CAD_BASE, 'namespace', 'ES.SDGC.BU')


def _poslist(parent, pts):
    ring = add(add(parent, GML, 'exterior'), GML, 'LinearRing')
    add(ring, GML, 'posList', ' '.join(f'{x:.2f} {y:.2f}' for x, y in pts),
        srsDimension='2', count=str(len(pts)))


def _polygons_overlap(a, b):
    def inside(point, poly):
        x, y = point; result = False
        for (x1, y1), (x2, y2) in zip(poly, poly[1:]):
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                result = not result
        return result
    def orient(p, q, r):
        return (q[0]-p[0])*(r[1]-p[1]) - (q[1]-p[1])*(r[0]-p[0])
    for p1, p2 in zip(a, a[1:]):
        for p3, p4 in zip(b, b[1:]):
            if orient(p1,p2,p3)*orient(p1,p2,p4) < 0 and orient(p3,p4,p1)*orient(p3,p4,p2) < 0:
                return True
    return inside(a[0], b) or inside(b[0], a)


def _footprint_patches(records):
    # Catastro/Registradores reject overlapping patches (uses stacked by
    # floor): keep the largest contour of each overlapping group as the
    # footprint; disjoint annexes keep their own patch. Use names for every
    # contour are still written on the Building.
    kept = []
    for record in sorted(records, key=lambda r: -abs(sum(
            r[2][i][0]*r[2][i+1][1] - r[2][i+1][0]*r[2][i][1]
            for i in range(len(r[2])-1)))):
        if not any(_polygons_overlap(record[2], other) for other in kept):
            kept.append(record[2])
    return kept


def _cadastral_building(root, *, identifier, name, polygons, epsg, floors, stamp, condition, gross_floor_area, names=()):
    local_id = identifier
    feature_id = 'ES.SDGC.BU.' + identifier + '_BU'
    building = add(add(root, GML, 'featureMember'), BU_CAD_EXT, 'Building',
                   **{tag(GML, 'id'): feature_id})
    for contour_name in names:
        add(building, GML, 'name', contour_name)
    _cadastral_envelope(building, polygons, epsg)
    add(building, BU_CAD_CORE, 'beginLifespanVersion', stamp)
    add(building, BU_CAD_CORE, 'conditionOfConstruction', condition)
    _cadastral_identifier(building, identifier)
    geometry = add(building, BU_CAD_EXT, 'geometry')
    body = add(geometry, BU_CAD_CORE, 'BuildingGeometry')
    surface = add(add(body, BU_CAD_CORE, 'geometry'), GML, 'Surface',
                  **{tag(GML, 'id'): 'Surface_ES.SDGC.BU.' + identifier,
                     'srsName': f'urn:ogc:def:crs:EPSG::{epsg}'})
    patches = add(surface, GML, 'patches')
    for pts in polygons:
        _poslist(add(patches, GML, 'PolygonPatch'), pts)
    add(body, BU_CAD_CORE, 'horizontalGeometryEstimatedAccuracy', '0.1', uom='m')
    add(body, BU_CAD_CORE, 'horizontalGeometryReference', 'footPrint')
    add(body, BU_CAD_CORE, 'referenceGeometry', 'true')
    add(building, BU_CAD_EXT, 'numberOfFloorsAboveGround', str(floors))


def _cadastral_open_pool(root, *, identifier, index, points, epsg, stamp):
    local_id = f'{identifier}_OC_{index}'
    feature_id = 'ES.SDGC.BU.' + local_id
    construction = add(add(root, GML, 'featureMember'), BU_CAD_EXT,
                       'OtherConstruction', **{tag(GML, 'id'): feature_id})
    _cadastral_envelope(construction, [points], epsg)
    add(construction, BU_CAD_CORE, 'beginLifespanVersion', stamp)
    add(construction, BU_CAD_CORE, 'conditionOfConstruction',
        **{tag(XSI, 'nil'): 'true', 'nilReason': 'other:unpopulated'})
    _cadastral_identifier(construction, local_id)
    add(construction, BU_CAD_EXT, 'constructionNature', 'openAirPool')
    polygon = add(add(construction, BU_CAD_EXT, 'geometry'), GML, 'Polygon',
                  **{tag(GML, 'id'): 'Polygon_' + feature_id,
                     'srsName': f'urn:ogc:def:crs:EPSG::{epsg}'})
    _poslist(polygon, points)


def generate_building_gml(dwellings, annexes, *, epsg, identifier,
                          floors=1, condition='functional', pools=(),
                          porches=(), garages=(), stores=(),
                          gross_floor_areas=None, extra_groups=None, contour_names=None):
    """Create cadastral Building footprints and optional uncovered pools.

    Dwellings, enclosed annexes, permanent roofed porches, built garages and
    storage buildings are Building features. Their labels are recorded only in
    stable internal identifiers; the GML does not claim official cadastral use
    classifications. Only uncovered pools are OtherConstruction(openAirPool).
    The user must classify open structures according to their actual coverage.
    """
    identifier = str(identifier).strip().upper()
    if not re.fullmatch(r'[A-Z0-9]{14}', identifier):
        raise ValueError('Introduce los 14 caracteres alfanuméricos de la referencia catastral de la parcela.')
    if condition not in CONSTRUCTION_CONDITIONS:
        raise ValueError('Estado de conservación no válido: funcional, deficiente o ruina.')
    if type(floors) is not int or not (1 <= floors <= 150):
        raise ValueError('El número de plantas debe estar entre 1 y 150.')
    epsg = int(epsg)
    extra_groups = dict(extra_groups or {})
    if not (dwellings or annexes or porches or garages or stores or pools
            or any(extra_groups.values())):
        raise ValueError('Añade al menos un contorno.')
    if sum(map(len, (dwellings, annexes, porches, garages, stores, pools))) + sum(map(len, extra_groups.values())) > 200:
        raise ValueError('Se admiten hasta 200 recintos por GML.')
    # One built-floor-area figure per selected footprint. For older API callers,
    # approximate footprint * floors; the GUI asks the user to confirm figures.
    source_groups = (('VIVIENDA', dwellings), ('ANEXOS', annexes),
                     ('PORCHE', porches), ('APARCAMIENTO', garages),
                     ('ALMACEN', stores),
                     *((name, polys) for name, polys in extra_groups.items()),
                     ('PISCINAS', pools))
    if gross_floor_areas is not None:
        if not isinstance(gross_floor_areas, dict):
            raise ValueError('Las superficies construidas deben indicarse por tipo de edificio.')
        for group_name, polygons in source_groups:
            if group_name == 'PISCINAS' or not polygons:
                continue
            values = gross_floor_areas.get(group_name)
            if values is None or len(values) != len(polygons):
                raise ValueError(_t('Falta la superficie construida de {a0}.', a0=group_name))
            for value in values:
                if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) <= 0:
                    raise ValueError('La superficie construida debe ser un número positivo en m².')
    # One Building whose Surface carries every contour as a PolygonPatch,
    # named by use: the structure Registradores accepts (checked against a
    # GMLWeb-generated file on 2026-12-18).
    records = []
    seen = {}
    area_summary = {}
    for name, polygons in source_groups:
        area_total = 0.0
        for index, polygon in enumerate(polygons):
            points, footprint_area = prepare_polygon(polygon, epsg)
            edges = frozenset(tuple(sorted((points[i], points[i+1])))
                              for i in range(len(points)-1))
            built_area = (float(gross_floor_areas[name][index])
                          if gross_floor_areas is not None and name != 'PISCINAS'
                          else footprint_area * floors)
            records.append((name, index + 1, points, built_area))
            area_total += footprint_area
        if polygons:
            area_summary[name] = area_total
    # The cadastral building profile uses distinct historical namespace URIs.
    for prefix, uri in (('base', BU_CAD_BASE), ('bu-core2d', BU_CAD_CORE),
                        ('bu-ext2d', BU_CAD_EXT)):
        ET.register_namespace(prefix, uri)
    root = ET.Element(tag(GML, 'FeatureCollection'),
                      {tag(GML, 'id'): 'ES.SDGC.BU'})
    root.set(tag(XSI, 'schemaLocation'),
             'http://inspire.jrc.ec.europa.eu/schemas/bu-ext2d/2.0 '
             'http://inspire.ec.europa.eu/draft-schemas/bu-ext2d/2.0/BuildingExtended2D.xsd')
    stamp = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
    building_records = [r for r in records if r[0] != 'PISCINAS']
    if building_records:
        names = []
        counters = {}
        for name, index, points, gross_area in building_records:
            counters[name] = counters.get(name, 0) + 1
            given = (contour_names or {}).get(name) or ()
            names.append(given[index - 1] if index - 1 < len(given)
                         else f'{name.title()} {counters[name]}')
        _cadastral_building(root, identifier=identifier, name='BU',
            polygons=_footprint_patches(building_records), epsg=epsg,
            floors=floors, stamp=stamp, condition=condition,
            gross_floor_area=sum(r[3] for r in building_records), names=names)
    for name, index, points, gross_area in records:
        if name == 'PISCINAS':
            _cadastral_open_pool(root, identifier=identifier, index=index,
                                 points=points, epsg=epsg, stamp=stamp)
    content = ET.tostring(root, encoding='unicode')
    # Catastro only loads the building GML with the full INSPIRE namespace
    # header and ISO-8859-1 encoding (checked against GMLWeb output).
    header = ('<?xml version="1.0" encoding="ISO-8859-1"?>\n'
        '<gml:FeatureCollection gml:id="ES.SDGC.BU" '
        'xmlns:ad="urn:x-inspire:specification:gmlas:Addresses:3.0" '
        'xmlns:base="urn:x-inspire:specification:gmlas:BaseTypes:3.2" '
        'xmlns:bu-base="http://inspire.jrc.ec.europa.eu/schemas/bu-base/3.0" '
        'xmlns:bu-core2d="http://inspire.jrc.ec.europa.eu/schemas/bu-core2d/2.0" '
        'xmlns:bu-ext2d="http://inspire.jrc.ec.europa.eu/schemas/bu-ext2d/2.0" '
        'xmlns:cp="urn:x-inspire:specification:gmlas:CadastralParcels:3.0" '
        'xmlns:el-bas="http://inspire.jrc.ec.europa.eu/schemas/el-bas/2.0" '
        'xmlns:el-cov="http://inspire.jrc.ec.europa.eu/schemas/el-cov/2.0" '
        'xmlns:el-tin="http://inspire.jrc.ec.europa.eu/schemas/el-tin/2.0" '
        'xmlns:el-vec="http://inspire.jrc.ec.europa.eu/schemas/el-vec/2.0" '
        'xmlns:gco="http://www.isotc211.org/2005/gco" '
        'xmlns:gmd="http://www.isotc211.org/2005/gmd" '
        'xmlns:gml="http://www.opengis.net/gml/3.2" '
        'xmlns:gmlcov="http://www.opengis.net/gmlcov/1.0" '
        'xmlns:gn="urn:x-inspire:specification:gmlas:GeographicalNames:3.0" '
        'xmlns:gsr="http://www.isotc211.org/2005/gsr" '
        'xmlns:gss="http://www.isotc211.org/2005/gss" '
        'xmlns:gts="http://www.isotc211.org/2005/gts" '
        'xmlns:swe="http://www.opengis.net/swe/2.0" '
        'xmlns:xlink="http://www.w3.org/1999/xlink" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:schemaLocation="http://inspire.jrc.ec.europa.eu/schemas/bu-ext2d/2.0 '
        'http://inspire.ec.europa.eu/draft-schemas/bu-ext2d/2.0/BuildingExtended2D.xsd">')
    content = re.sub(r'<gml:FeatureCollection[^>]*>', header, content, count=1)
    return content.encode('iso-8859-1', 'replace'), area_summary


def save_gml(path, content):
    dest=Path(path)
    if dest.suffix.lower() != '.gml':
        dest=dest.with_name(dest.name + '.gml')   # "parcela_1.2" keeps its ".2"
    temporary=dest.with_name(f'.{dest.name}.{os.getpid()}.tmp')
    try:
        temporary.write_bytes(content)
        os.replace(temporary, dest)
    finally:
        temporary.unlink(missing_ok=True)
    return dest
