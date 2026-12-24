# SPDX-License-Identifier: GPL-3.0-or-later
"""Experimental on-demand solid walls for IGZ export (no editor hooks).

Build native polygon-face groups, not a second live model. All lengths are
metres after reading the authoritative axes/openings. Each wall is an
independent closed shell: joints are not boolean-unioned. No new dependency.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
import math
import struct
from uuid import uuid4

from .textos import _t
from .axis_walls import AxisWall, CurvedAxisWall, _corner_miter_polygons
from .axis_scene_dxf import read_scene, _RECORD
from .opening_levels import resolved_levels

# IngeTrazo layer folders are per level (row.name, e.g. 'Nivel 0' or
# 'Cubierta'); each family is a layer inside its level folder.
def wall_layer(row):
    return f'Muros {row.name}'
SAGITTA = .001  # metres, for circular wall faces
MIN_EDGE = .0002  # IngeTrazo welds positions at approximately 0.1 mm
EPS = 1e-8


def _lerp(a, b, t):
    return tuple(x+(y-x)*t for x,y in zip(a,b))


def _dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def _cross(a,b):
    return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])


def _delta(a,b):
    return tuple(x-y for x,y in zip(a,b))


def _unique(values):
    out=[]
    for value in sorted(values):
        if not out or value-out[-1]>EPS:
            out.append(value)
    return out


def _visible(drawing, wall, options):
    if wall.layer not in drawing.layers:
        return True
    layer=drawing.layers.get(wall.layer)
    return not (layer.is_off() or layer.is_frozen() or
                (not options.include_nonplot and not layer.dxf.get('plot',1)))


@dataclass(frozen=True)
class SolidWall:
    id: str
    base: float
    height: float
    faces: tuple
    openings: tuple
    curved: bool=False
    creases: tuple=()  # plan points whose vertical edge is a wall junction

    @property
    def xy(self):
        return (p[:2] for face in self.faces for p in face)


def _face(points):
    """Quad/triangle with consecutive duplicate vertices removed."""
    out=[]
    for p in points:
        if not out or math.dist(out[-1],p)>EPS: out.append(p)
    if len(out)>2 and math.dist(out[0],out[-1])<=EPS: out.pop()
    return tuple(out) if len(out)>=3 else None


def _shell(sections, zs, voids):
    """Boundary of a station-by-height occupancy grid (no internal faces).

    At each station the two points run from the right side to the left side
    of the directed wall. Its quad is CCW; bottom faces are reversed. All
    adjacent cells share the *same* vertices, including around door/window
    jambs, so there are no T junctions in the topology.  A level in ``zs``
    may instead be a per-section pair of heights: the top row then follows
    the inclined roof soffit, and cells with no rise are left out so the
    flat ceiling cap shows beside the extension.
    """
    def level(j,i):
        z=zs[j]
        return z[i] if isinstance(z,tuple) else (z,z)
    ns, nz = len(sections)-1, len(zs)-1
    occupied=set()
    for i in range(ns):
        for j in range(nz):
            if any(a<=i<b and z<=j<Z for a,b,z,Z in voids): continue
            lo=level(j,i)+level(j,i+1); hi=level(j+1,i)+level(j+1,i+1)
            if max(hi)-min(lo)<=EPS: continue
            occupied.add((i,j))
    faces=[]
    for i,j in sorted(occupied):
        a,d=sections[i]; b,c=sections[i+1]
        lo0,lo1=level(j,i),level(j,i+1)
        hi0,hi1=level(j+1,i),level(j+1,i+1)
        p,q=(*a,lo0[0]),(*b,lo1[0]); r,s=(*c,lo1[1]),(*d,lo0[1])
        P,Q=(*a,hi0[0]),(*b,hi1[0]); R,S=(*c,hi1[1]),(*d,hi0[1])
        if (i,j-1) not in occupied: faces.append((s,r,q,p))
        if (i,j+1) not in occupied:
            # A soffit cap can be non-planar across the wall thickness.
            if abs((P[2]+R[2])-(Q[2]+S[2]))>1e-9:
                faces.extend(((P,Q,R),(P,R,S)))
            else: faces.append((P,Q,R,S))
        for quad in ((p,q,Q,P),(r,s,S,R)):
            face=_face(quad)
            if face: faces.append(face)
        if (i-1,j) not in occupied:
            face=_face((s,p,P,S))
            if face: faces.append(face)
        if (i+1,j) not in occupied:
            face=_face((q,r,R,Q))
            if face: faces.append(face)
    if not faces:
        raise ValueError('El muro no tiene volumen después de descontar huecos.')
    return tuple(faces)


def _check_quad(q, label):
    # Four oriented convex corners: a skewed or mitred end must not invert
    # the shell. Work in a local frame to avoid cancellation at UTM coords.
    for i in range(4):
        a,b,c=q[i-1],q[i],q[(i+1)%4]
        u,v=_delta(b,a),_delta(c,b)
        if u[0]*v[1]-u[1]*v[0]<=1e-12:
            raise ValueError(f'{label}: contorno del muro invertido o degenerado.')


def _top_level(sections, base, height, soffit):
    """Per-section top heights reaching the soffit, or None if flat."""
    if soffit is None: return None
    flat=base+height; tops=[]
    for right,left in sections:
        pair=[]
        for p in (right,left):
            z=soffit.z_at(p)
            pair.append(max(flat,z) if z is not None else flat)
        tops.append(tuple(pair))
    if max(z for pair in tops for z in pair)<=flat+.001: return None
    return tuple(tops)


def _crossing_stations(a,b,rings):
    """Parameters where segment a-b crosses any ring edge (metres)."""
    out=[]
    for ring in rings:
        for c,d in zip(ring,ring[1:]+ring[:1]):
            u=_delta(b,a); v=_delta(d,c)
            det=u[0]*v[1]-u[1]*v[0]
            if abs(det)<=1e-12: continue
            w=_delta(c,a)
            t=(w[0]*v[1]-w[1]*v[0])/det
            s=(w[0]*u[1]-w[1]*u[0])/det
            if 0.<t<1. and 0.<=s<=1.: out.append(t)
    return out


def wall_solid(wall, footprint, openings, scale, base, height, *, notes=None,
               soffit=None, junction_rings=()):
    """Exact straight footprints and rectangular hosted voids; sampled arcs."""
    notes=[] if notes is None else notes
    if not (math.isfinite(height) and height>=MIN_EDGE and math.isfinite(base)):
        raise ValueError('Altura no válida para el muro.')
    curved=isinstance(wall,CurvedAxisWall)
    if curved:
        if openings:
            raise ValueError('Huecos en muro curvo no admitidos en esta revisión.')
        cx,cy=(v*scale for v in wall.center)
        outer=(wall.radius+wall.thickness/2)*scale
        inner=(wall.radius-wall.thickness/2)*scale
        step=2*math.acos(max(-1.,1-min(SAGITTA,outer/2)/outer))
        n=max(1,math.ceil(math.radians(wall.sweep)/min(math.radians(3),step)))
        if n>4096:
            raise ValueError('Arco demasiado grande para la tolerancia de exportación.')
        sections=[]
        for i in range(n+1):
            angle=math.radians(wall.start_angle+wall.sweep*i/n)
            c,s=math.cos(angle),math.sin(angle)
            sections.append(((cx+outer*c,cy+outer*s),(cx+inner*c,cy+inner*s)))
        zs=[base,base+height]
        top=_top_level(sections,base,height,soffit)
        if top is not None: zs.append(top)
        return SolidWall(wall.wall_id,base,height,_shell(sections,zs,[]),(),True)
    if not isinstance(wall,AxisWall):
        raise ValueError('Tipo de muro no admitido.')
    length=math.dist(wall.start,wall.end)*scale
    start=tuple(v*scale for v in wall.start)
    end=tuple(v*scale for v in wall.end)
    direction=tuple((b-a)/length for a,b in zip(start,end))
    poly=tuple(tuple(v*scale for v in p) for p in footprint)
    _check_quad(poly,wall.wall_id)
    a,b,c,d=poly
    stations=tuple(_dot(_delta(p,start),direction) for p in poly)
    # Both faces have a common interval in which the full wall thickness
    # exists. Normal openings must stay inside it, even at a skewed end.
    low=max(stations[0],stations[3]); high=min(stations[1],stations[2])
    cuts=[]; levels=[0.,height]; boxes=[]; ids=[]
    for op in openings:
        mid=op.station*length
        x,X=mid-op.width*scale/2,mid+op.width*scale/2
        sill,rise=resolved_levels(op.sill_m,op.height_m,command=op.catalog_command,kind=op.kind)
        head=sill+rise
        if op.sill_m is None:
            notes.append(f'{wall.wall_id}/{op.opening_id}: altura/antepecho por defecto del catálogo histórico.')
        if x<low+MIN_EDGE or X>high-MIN_EDGE:
            raise ValueError(f'{op.opening_id}: el hueco alcanza un extremo o inglete del muro.')
        if sill>=height-EPS:
            raise ValueError(f'{op.opening_id}: el antepecho queda por encima del muro.')
        if head>height+EPS:
            notes.append(f'{wall.wall_id}/{op.opening_id}: hueco abierto hasta la coronación; supera la altura del muro.')
        head=min(head,height)
        sill=0. if sill<EPS else sill
        head=height if abs(head-height)<EPS else head
        if head-sill<MIN_EDGE or X-x<MIN_EDGE:
            raise ValueError(f'{op.opening_id}: hueco inferior a la precisión de IngeTrazo.')
        cuts.extend((x,X)); levels.extend((sill,head)); boxes.append((x,X,sill,head)); ids.append(op.opening_id)
    cuts=_unique(cuts); levels=_unique(levels)
    junction_cuts=[]
    if junction_rings:
        # Split both faces where another wall's footprint crosses them.
        # At a re-entrant corner the two exterior faces cross at a point
        # that is a vertex of neither ring; without the split that
        # intersection line lies inside both faces and IngeTrazo hides
        # it. The split makes it a real edge of each wall.
        rings=[tuple(tuple(v*scale for v in p) for p in ring)
               for ring in junction_rings]
        extra=[]
        for p,q,s0,s1 in ((a,b,stations[0],stations[1]),(d,c,stations[3],stations[2])):
            extra.extend(s0+t*(s1-s0) for t in _crossing_stations(p,q,rings))
        for x in sorted(extra):
            if low+.002<x<high-.002 and all(abs(x-y)>.002 for y in cuts):
                cuts.append(x); junction_cuts.append(x)
        cuts=sorted(cuts)
    if soffit is not None:
        # Stations where a roof face boundary crosses either wall face, so
        # the top edge follows each slope plane exactly instead of cutting
        # across a hip or ridge.
        extra=[]
        for p,q,s0,s1 in ((a,b,stations[0],stations[1]),(d,c,stations[3],stations[2])):
            extra.extend(s0+t*(s1-s0) for t in _crossing_stations(p,q,soffit.rings))
        for x in sorted(extra):
            if low+.002<x<high-.002 and all(abs(x-y)>.002 for y in cuts):
                cuts.append(x)
        cuts=sorted(cuts)
    sections=[(a,d)]
    for x in cuts:
        sections.append((_lerp(a,b,(x-stations[0])/(stations[1]-stations[0])),
                         _lerp(d,c,(x-stations[3])/(stations[2]-stations[3]))))
    sections.append((b,c))
    voids=[]
    for x,X,z,Z in boxes:
        find=lambda value,arr: min(range(len(arr)),key=lambda i:abs(value-arr[i]))
        voids.append((1+find(x,cuts),1+find(X,cuts),find(z,levels),find(Z,levels)))
    zs=[base+z for z in levels]
    top=_top_level(sections,base,height,soffit)
    if top is not None: zs.append(top)
    faces=_shell(sections,zs,voids)
    creases=tuple(point for x in junction_cuts
                  for point in sections[1+cuts.index(x)])
    return SolidWall(wall.wall_id,base,height,faces,tuple(ids),creases=creases)


class WallLevels:
    """Resolve nominal heights and the existing managed relative-level zones.

    The sheet placement is used ONLY to classify a zone. The exported XY
    coordinates remain in the common source DXF frame, as in dev11.
    """
    def __init__(self,document,setup,rows):
        self.document=document
        self.setup=setup
        self.rows=rows
        self.zone_context=None
        self.resolvers={}
        # All expensive imports/classification are confined to 3D export.
        from .managed_zones import managed_zones,_zone_level,validate_managed_zone
        zones=managed_zones(document)
        from .level_zones import read_zones, read_overrides
        other_zones=[z for z in read_zones(document) if z.offset_m is None]
        overrides=read_overrides(document)
        self.unsupported_scopes={z.scope.key for z in other_zones}|{o.scope.key for o in overrides}
        if zones:
            from .project_levels import project_from_managed_setup
            from .level_zones import level_for
            project=project_from_managed_setup(document,setup)
            mapped=[]; extra=[]
            for z in zones:
                validate_managed_zone(document,z,setup)
                level=_zone_level(level_for(project,z.level_id),z)
                extra.append(level);mapped.append(replace(z,level_id=level.id))
            self.zone_context=(replace(project,levels=project.levels+tuple(extra)),tuple(mapped))

    def parts(self,row,wall,ops):
        n=len(self.setup.levels)
        height=self.setup.levels[row.index].height_m if row.index<n else None
        if row.handle.upper() in self.unsupported_scopes:
            raise ValueError('Existen asignaciones espaciales independientes o excepciones manuales no admitidas en este exportador.')
        if self.zone_context is None or not any(z.scope.key==row.handle.upper() for z in self.zone_context[1]):
            return ((wall,ops,row.elevation,height),)
        project,zones=self.zone_context
        from .level_zones import Resolver,SpatialObject,scope_for,level_for
        from .level_connections import wall_parts
        from .annotations import unit_factor
        if row.handle not in self.resolvers:
            scope=scope_for(self.document,row.handle)
            resolver=Resolver(self.document,scope,project=project,zones=zones,overrides=())
            matrix=self.document.doc.entitydb.get(row.handle).matrix44()
            self.resolvers[row.handle]=(scope,resolver,matrix)
        scope,resolver,matrix=self.resolvers[row.handle]
        if resolver.issue or resolver.conflict:
            raise ValueError('Revisa las zonas de nivel: emplazamiento modificado o perímetros solapados.')
        def transform(p):
            v=matrix.transform((*p,0.));return (v.x,v.y)
        footprint=wall.polygon() if isinstance(wall,CurvedAxisWall) else wall.quad()
        assignment=resolver.resolve(SpatialObject('wall:'+wall.wall_id,wall.wall_id,(tuple(map(transform,footprint)),)))
        if assignment.level_id is not None:
            level=level_for(project,assignment.level_id)
            return ((wall,ops,level.elevation_m,level.height_m if level.kind!='roof' else None),)
        if assignment.status=='Cruza límites':
            fallback=next(l.id for l in project.levels if l.reference==scope.reference)
            regions=tuple((z.level_id,z.ring) for z in resolver.zones)
            result=[]
            for lid,part,openings in wall_parts(wall,regions,unit_factor(self.document),ops,transform=transform,fallback=fallback):
                level=level_for(project,lid)
                result.append((part,openings,level.elevation_m,level.height_m))
            return tuple(result)
        raise ValueError('Asignación de nivel no resuelta: '+assignment.status)

    def height(self,row,wall,base,nominal):
        if wall.next_slab:
            # Target is the underside of the SECOND higher slab, using the
            # same nominal heights/thicknesses as the dev11 level stack.
            if row.index+2>=len(self.rows) or row.index+1>=len(self.setup.levels):
                raise ValueError('Muro de doble altura sin forjado superior de destino.')
            top=(self.rows[row.index+1].elevation+self.setup.levels[row.index+1].height_m)
            height=top-base
        else:
            height=wall.height_m if wall.height_m is not None else nominal
        if height is None or not .1<=height<=50.:
            raise ValueError('Altura de muro no definida o fuera de rango (0,10–50 m).')
        return height


def prepare_level(row,work,scale,options,levels,soffit=None):
    """Return solid shells and explicit warnings; never silently fill a void."""
    drawing=work.documents[work.root_path]
    scene=read_scene(drawing)
    issues=[]; notes=[]; shells=[]; pieces=[]
    root_id=work.root_path
    for p,d in work.documents.items():
        if p!=root_id and _RECORD in d.rootdict:
            issues.append(f'{p.name}: muros de referencia anidada conservados solo como línea 2D.')
    # The level table does not assign nested XREFs a separate floor height.
    if any(e.has_xdata('INGECAD_ARCH_LEVEL_ZONE') for e in drawing.modelspace()) or 'INGECAD_ARCH_LEVEL_OVERRIDES_V1' in drawing.rootdict:
        issues.append('El DXF de planta tiene zonas/excepciones locales: no se generan sus muros 3D para evitar alturas erróneas.')
        return [],issues,notes,len(scene.walls)
    unsupported={wid for corner in scene.corner_openings.values() for wid in (corner.wall_a,corner.wall_b)}
    by_wall=defaultdict(list)
    for op in scene.openings.values():by_wall[op.wall_id].append(op)
    visible=[w for w in scene.walls if _visible(drawing,w,options)]
    for wall in visible:
        try:
            if wall.wall_id in unsupported:
                raise ValueError('Carpintería de esquina: pendiente de soporte 3D; muro conservado en planta.')
            parts=levels.parts(row,wall,tuple(by_wall[wall.wall_id]))
            staged=[]
            for part,ops,base,nominal in parts:
                staged.append((part,ops,base,levels.height(row,part,base,nominal)))
            pieces.extend(staged)
        except ValueError as exc:
            issues.append(f'{wall.wall_id}: {exc}')
    # Preserve the same mitred physical footprints used by the 2D wall engine.
    # A virtual split across levels remains a separate solid on each side.
    footprints=_corner_miter_polygons(tuple(p[0] for p in pieces),scene.tolerance)
    by_owner=defaultdict(list)
    for index,((wall,ops,base,height),footprint) in enumerate(zip(pieces,footprints)):
        try:
            # As in the 2D views, only level-height walls grow to the
            # inclined soffit; an explicit height or a double-height wall
            # keeps its own top.
            grow=soffit if wall.height_m is None and not wall.next_slab else None
            shell=wall_solid(wall,footprint,ops,scale,base,height,notes=notes,
                             soffit=grow,
                             junction_rings=tuple(ring for j,ring in enumerate(footprints)
                                                  if j!=index))
            by_owner[wall.wall_id.split('@93-zone-')[0]].append(shell)
        except ValueError as exc:
            issues.append(f'{wall.wall_id}: {exc}')
            by_owner[wall.wall_id.split('@93-zone-')[0]].append(None)
    # If one part of a virtual wall fails, omit the entire wall, not a misleading fragment.
    for owner,parts in by_owner.items():
        if all(p is not None for p in parts):shells.extend(parts)
        else:issues.append(f'{owner}: se omite el muro completo por un tramo no válido.')
    if soffit is not None:
        notes.append(_t('Muros y pilares prolongados hasta la cara inferior del forjado inclinado de cubierta.'))
    if not scene.walls:
        notes.append('No se han encontrado muros inteligentes en el DXF de origen.')
    return shells,issues,notes,len(visible)


def _float32(p):
    return tuple(struct.unpack('f',struct.pack('f',v))[0] for v in p)


def _normal(face):
    origin=face[0]
    n=(0.,0.,0.)
    for p,q in zip(face[1:-1],face[2:]):
        d=_cross(_delta(p,origin),_delta(q,origin))
        n=tuple(a+b for a,b in zip(n,d))
    norm=math.sqrt(_dot(n,n))
    if norm<=1e-12:raise ValueError('Cara degenerada en la precisión de destino.')
    return tuple(v/norm for v in n)


def native_group(shell,row,local):
    """Emit and validate native IngeTrazo face/edge JSON in its precision.

    Edges are explicit (including soft coplanar subdivisions); each edge
    belongs to exactly two oppositely directed faces. A conservative check
    rejects walls that would collapse under the native float32 weld.
    """
    faces=[tuple((*local(p[:2]),p[2]) for p in face) for face in shell.faces]
    seen={}; incidence=defaultdict(list); normals=[]
    for i,face in enumerate(faces):
        if any(not all(math.isfinite(v) for v in p) for p in face):
            raise ValueError('Coordenadas no finitas.')
        rounded=tuple(_float32(p) for p in face)
        if len(set(rounded))!=len(face):raise ValueError('Vértices colapsados en precisión de destino.')
        normals.append(_normal(rounded))
        for p,q in zip(face,face[1:]+face[:1]):
            if math.dist(_float32(p),_float32(q))<MIN_EDGE:
                raise ValueError('Arista inferior a la precisión de destino (0,2 mm).')
            key=tuple(sorted((p,q)))
            incidence[key].append((i,p==key[0]))
        # Distinct coordinates must not land on the same native weld cell.
        for p,r in zip(face,rounded):
            k=tuple(round(v*10000) for v in r)
            prev=seen.setdefault(k,p)
            if prev!=p:raise ValueError('Vértices distintos coinciden en la rejilla de IngeTrazo.')
    # The native reader also welds close neighbours across cell boundaries.
    for k,p in seen.items():
        for dx in (-1,0,1):
            for dy in (-1,0,1):
                for dz in (-1,0,1):
                    q=seen.get((k[0]+dx,k[1]+dy,k[2]+dz))
                    if q is not None and q!=p and math.dist(_float32(p),_float32(q))<.0001:
                        raise ValueError('Vértices demasiado próximos para la soldadura de IngeTrazo.')
    edges=[]
    for (p,q),adj in incidence.items():
        if len(adj)!=2 or adj[0][1]==adj[1][1]:
            raise ValueError('La malla no forma un volumen cerrado coherente.')
        a,b=(normals[t[0]] for t in adj)
        dot=_dot(a,b)
        edge={'a':p,'b':q}
        vertical=abs(p[0]-q[0])<EPS and abs(p[1]-q[1])<EPS
        # A junction split is coplanar within this wall, but it is the
        # intersection line with the crossing wall: keep it visible.
        crease=vertical and any(math.dist(local(point),p[:2])<1e-6
                                for point in getattr(shell,'creases',()))
        if not crease and (dot>1-1e-7 or (shell.curved and vertical and dot>math.cos(math.radians(4)))):
            edge['soft']=True
        edges.append(edge)
    # Solid orientation and positive signed volume, evaluated around a local
    # origin so large source coordinates cannot cancel small volumes.
    origin=faces[0][0]
    volume=math.fsum(_dot(_delta(face[0],origin),_cross(_delta(p,origin),_delta(q,origin)))/6
                    for face in faces for p,q in zip(face[1:-1],face[2:]))
    if volume<=1e-10:raise ValueError('Volumen nulo o invertido.')
    group={'name':f'Muro {shell.id} · {row.name}','uid':uuid4().hex,'layer':wall_layer(row),
           'edges':edges,'faces':[{'vertices':face} for face in faces],'component':False}
    return group,volume
