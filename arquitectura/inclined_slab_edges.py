# SPDX-License-Identifier: GPL-3.0-or-later
"""Local stepped cantos and horizontal soffit returns of an inclined slab.

Each convex cell uses (x, y, d), with d the *vertical* depth below a
particular roof plane. This affine coordinate system allows clipping a band
by straight planes, preserving the pitch and the exterior tile contour.
The ordinary roof renderer remains the path for roofs without new profiles.
"""
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import math

from .roofs import _edges, _dot, _sub, _cross, _area2
from .roof_rims import InclinedRims, overlap

MARK = 'ROOF_INCLINED_EDGE_V1'
RETURN_MARK = 'ROOF_INCLINED_RETURN_V1'
RETURN = 0  # (0, vertical drop in metres); separate DXF marker from steps
DEFAULT_RETURN_M = .12


def return_profile(drop):
    drop = float(drop)
    if not math.isfinite(drop) or not .001 <= drop <= 2.:
        raise ValueError('Retorno horizontal: distancia vertical entre 0,001 y 2 m.')
    return RETURN, drop


def read_profile(tags):
    from .roof_slab_edges import read as read_edge
    stepped = read_edge(tags, MARK)
    hits = [i for i,t in enumerate(tags) if t.code == 1000 and t.value == RETURN_MARK]
    if not hits:
        return stepped
    i = hits[0]
    if stepped is not None or len(hits) != 1 or i+1 >= len(tags) or tags[i+1].code != 1040:
        raise ValueError('Perfil de retorno horizontal de cubierta incompleto o duplicado.')
    return return_profile(tags[i+1].value)


def profile_tags(profile):
    n, value = profile
    if n == RETURN:
        return ((1000, RETURN_MARK), (1040, value))
    return ((1000, MARK), (1070, n), (1040, value))
EPS = 1e-8  # metres, with coordinates translated near the building
ERROR = ('El remate inclinado no admite este encuentro de faldones o contorno. '
         'Reduce los retranqueos o usa canto recto en el forjado inclinado.')


def active(roof):
    return bool(roof.inclined_slab_m and roof.inclined_edge_profiles)


def normalize(g, profiles):
    from .slabs import _checked_profile
    profiles = tuple(profiles)
    if not profiles:
        return ()
    if len(profiles) != len(g.points):
        raise ValueError('Los bordes inclinados deben corresponder a los lados del apoyo.')
    def normalize_one(p):
        if p is None:
            return None
        n, value = p
        return return_profile(value) if n == RETURN else _checked_profile(n,value)
    result = tuple(normalize_one(p) for p in profiles)
    result = tuple(p if p is not None and p[0] != 1 else None for p in result)
    return result if any(result) else ()


def checked(g, profiles, factor, depth):
    profiles = normalize(g, profiles)
    if profiles and depth:
        if g.mixed is not None:
            from .mixed_roof_edges import mesh as mixed_mesh
            mixed_mesh(g,profiles,factor,depth)
        else:mesh(g, profiles, factor, depth)
    return profiles


def _lerp(a, b, t):
    return tuple(x+(y-x)*t for x,y in zip(a,b))


def _clean(points):
    result=[]
    for p in points:
        if not result or math.dist(result[-1],p)>EPS: result.append(p)
    if len(result)>1 and math.dist(result[0],result[-1])<=EPS:result.pop()
    return tuple(result)


def _dot3(a,b):return sum(x*y for x,y in zip(a,b))


def _cross3(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])


def _unique(points):
    out=[]
    for p in points:
        if not any(math.dist(p,q)<=EPS for q in out):out.append(p)
    return out


def _ordered(points, normal):
    points=_unique(points)
    if len(points)<3:return ()
    n=tuple(v/math.hypot(*normal) for v in normal)
    ref=min(((1.,0.,0.),(0.,1.,0.),(0.,0.,1.)),key=lambda a:abs(_dot3(a,n)))
    u=_cross3(n,ref); u=tuple(v/math.hypot(*u) for v in u); v=_cross3(n,u)
    mid=tuple(math.fsum(p[i] for p in points)/len(points) for i in range(3))
    return tuple(sorted(points,key=lambda p:math.atan2(_dot3(tuple(x-y for x,y in zip(p,mid)),v),_dot3(tuple(x-y for x,y in zip(p,mid)),u))))


def _clip_ring(ring,n,c):
    result=[]; crossings=[]
    for a,b in _edges(ring):
        da,db=_dot3(a,n)-c,_dot3(b,n)-c
        if da<=EPS:result.append(a)
        if (da>EPS and db<-EPS) or (db>EPS and da<-EPS):
            p=_lerp(a,b,da/(da-db));result.append(p);crossings.append(p)
        elif abs(da)<=EPS:crossings.append(a)
    return _clean(result),crossings


def _clip_solid(faces,n,c,label):
    # Normalized planes keep tolerances invariant across roof pitches.
    size=math.hypot(*n)
    if size<=EPS:return faces if c>=-EPS else ()
    n=tuple(x/size for x in n);c/=size
    values=[_dot3(p,n)-c for _,ring in faces for p in ring]
    if not values or min(values)>EPS:return ()
    if max(values)<=EPS:return faces
    if min(values)>=-EPS:return ()  # zero volume
    out=[];crossings=[]
    for key,ring in faces:
        clipped,pts=_clip_ring(ring,n,c)
        if len(clipped)>=3:out.append((key,clipped))
        crossings.extend(pts)
    cap=_ordered(crossings,n)
    if cap:out.append((label,cap))
    return tuple(out)


def _box(x0,y0,x1,y1,lo,hi):
    a,b,c,d=((x0,y0,lo),(x1,y0,lo),(x1,y1,lo),(x0,y1,lo))
    A,B,C,D=((x0,y0,hi),(x1,y0,hi),(x1,y1,hi),(x0,y1,hi))
    return (('top',(a,b,c,d)),('bottom',(A,B,C,D)),('box',(a,b,B,A)),('box',(b,c,C,B)),('box',(c,d,D,C)),('box',(d,a,A,D)))


@dataclass(frozen=True)
class Cell:
    band: int
    face: int
    plane: tuple  # gx, gy, c; z = gx*x + gy*y + c - d
    faces: tuple  # local (x,y,d), labeled by the clipping plane

    def xyz(self,p):
        x,y,d=p;gx,gy,c=self.plane
        return x,y,gx*x+gy*y+c-d


@dataclass(frozen=True)
class Mesh:
    origin: tuple
    cells: tuple
    depth: float
    # True free outline of the upper roof; the tile renderer keeps its rim.
    rim: tuple

    def world(self,cell,p,base=0.,units=1.):
        x,y,z=cell.xyz(p)
        return (x+self.origin[0])/units,(y+self.origin[1])/units,base+z/units


def _normals(ring):
    out=[]
    for a,b in _edges(ring):
        dx,dy=_sub(b,a);length=math.hypot(dx,dy)
        n=(-dy/length,dx/length);out.append((a,b,n))
    return out


@lru_cache(maxsize=24)
def mesh(g, profiles, factor, depth, wall_edges=(), holes=()):
    """Construct the profiled slab with the unchanged face planes and upper rim.

    This first version handles convex footprints. A concave outline,
    interior opening, or varying offset along one side needs a different
    decomposition; reject explicitly rather than distort the roof.
    """
    if not profiles or not math.isfinite(depth) or not 0.<depth<=2. or not math.isfinite(factor) or factor<=0:raise ValueError(ERROR)
    if g.holes:raise ValueError('Por ahora los remates inclinados requieren una cubierta sin huecos interiores.')
    ring=g.eaves
    if any(_cross(_sub(a,ring[i-1]),_sub(b,a))<=g.epsilon**2 for i,(a,b) in enumerate(_edges(ring))):
        raise ValueError('Por ahora los remates inclinados requieren un contorno convexo.')
    origin=ring[0];origin_m=tuple(v*factor for v in origin)
    def local(p):return tuple((v-o)*factor for v,o in zip(p,origin))
    local_ring=tuple(map(local,ring)); sides=_normals(local_ring)
    rims=InclinedRims(g,(),depth/factor,wall_edges)
    # The unmodified sides have their original perpendicular / flush cut.
    # A side must have one offset, even if split by ridge or wall contacts.
    offsets=[]
    for a,b,n in _normals(ring):
        offsets_here=[]
        for r in rims.rings[0]:
            if overlap(a,b,r.a,r.b,g.epsilon*8) is None:continue
            offsets_here.extend(_dot(_sub(p,q),n)*factor for p,q in ((r.upper_a,r.a),(r.upper_b,r.b)))
        if not offsets_here or max(offsets_here)-min(offsets_here)>EPS*16:raise ValueError(ERROR)
        offsets.append(math.fsum(offsets_here)/len(offsets_here))
    planes=[]
    for face in g.faces:
        s=g.face_slope(face)/100.;gx,gy=(v*s for v in face.normal)
        p=local(face.edge[0]);planes.append((gx,gy,face.height_offset*factor-gx*p[0]-gy*p[1]))
    upper=rims.upper_ring(ring)
    # Separate openings belonging to other parts of the level from holes
    # which actually intersect this roof. Only the latter need a void solver.
    from .roof_openings import _overlap
    if any(_overlap(ring,h,g.epsilon*8) or _overlap(upper,h,g.epsilon*8) for h in holes):
        raise ValueError('Por ahora los remates inclinados requieren una cubierta sin huecos interiores.')
    if any(any(_dot(_sub(p,a),n)<-EPS for p in local_ring) for a,b,n in sides):raise ValueError(ERROR)
    # Returns preserve the original perpendicular edge cut. Their added
    # half-space bounds vertical depth by drop + pitch * inward distance
    # from the upper edge. On the draining face this is exactly a horizontal
    # plane in XYZ, and it meets the original soffit without a height jump.
    # Across a hip the same depth constraint makes a continuous miter.
    returns = []
    for i, p in enumerate(profiles):
        if p is None or p[0] != RETURN:
            continue
        pitch = g.eave_slopes[i] / 100.
        if pitch <= 0.:
            raise ValueError('El retorno horizontal requiere un tramo de alero con pendiente, no un hastial.')
        drop = p[1]
        if not 0. < drop < depth - EPS:
            raise ValueError('La distancia del retorno debe ser menor que el espesor vertical del forjado.')
        a, b, n = sides[i]
        off = offsets[i]
        # At a perpendicular rim the actual vertical depth of the contact
        # exceeds the drop at the upper edge. If the intersection lies beyond
        # the nominal soffit, no horizontal return would be formed.
        if drop >= depth + pitch * off - EPS:
            raise ValueError('La distancia del retorno es demasiado grande para este canto y pendiente.')
        returns.append((i, (-pitch*n[0], -pitch*n[1], 1.), drop-pitch*(_dot(n,a)+off)))
    effective=tuple(p if p is not None and p[0] != RETURN else (1,0.) for p in profiles)
    levels=sorted({Fraction(k,n) for n,_ in effective for k in range(n+1)})
    margin=max(abs(v) for v in offsets)+max((n-1)*s for n,s in effective)+1.
    xs,ys=zip(*local_ring);bounds=min(xs)-margin,min(ys)-margin,max(xs)+margin,max(ys)+margin
    cells=[]; bottom_ring=()
    for index,(lo,hi) in enumerate(zip(levels,levels[1:])):
        band=_box(*bounds,float(lo)*depth,float(hi)*depth)
        for side,((a,b,n),off,(steps,setback)) in enumerate(zip(sides,offsets,effective)):
            # n.p >= n.a + offset(d). The selected riser is vertical;
            # other sides retain their original linear cut through depth.
            k=int((lo+hi)*steps/2)
            offset=off+k*setback;gradient=0. if steps>1 else -off/depth
            band=_clip_solid(band,(-n[0],-n[1],gradient),-_dot(n,a)-offset,('side',side))
            if not band:raise ValueError('Los escalones no caben en el forjado inclinado. Reduce el retranqueo.')
        for side, normal, bound in returns:
            band = _clip_solid(band, normal, bound, ('return', side))
            if not band:
                raise ValueError('El retorno horizontal elimina una banda del forjado. Revisa el espesor y el vuelo.')
        bottom_ring=next((tuple(p[:2] for p in poly) for key,poly in band if key=='bottom'),())
        if len(bottom_ring)<3 or abs(_area2(bottom_ring))<=EPS**2:raise ValueError(ERROR)
        for j,plane in enumerate(planes):
            part=band
            for i,other in enumerate(planes):
                if i==j:continue
                part=_clip_solid(part,(plane[0]-other[0],plane[1]-other[1],0.),other[2]-plane[2],('crease',i))
                if not part:break
            if part:
                if any(key=='box' for key,_ in part):raise ValueError(ERROR)
                cells.append(Cell(index,j,plane,part))
    # Do not silently remove material from the actual bearing footprint.
    # Where the user has specified a separate support outline, the original
    # nominal soffit must still reach it. For old outlines without a flight,
    # test the known supporting wall faces when a view is generated.
    from .roofs import _contains, _at
    from .roof_openings import cuts
    if g.overhang and not all(_contains(bottom_ring,local(p),EPS*16) for p in g.points):
        raise ValueError('El remate invade el contorno de apoyo. Aumenta el vuelo o ajusta el perfil.')
    for a,b in wall_edges:
        a,b=local(a),local(b);v=_sub(b,a)
        stations=cuts(a,b,(local_ring,bottom_ring),EPS)
        for l,r in zip(stations,stations[1:]):
            p=_at(a,v,(l+r)/2.)
            if _contains(local_ring,p,EPS*8) and not _contains(bottom_ring,p,EPS*8):
                raise ValueError('Un remate invade el apoyo de un muro. Aumenta el vuelo o ajusta el perfil.')
    return Mesh(origin_m,tuple(cells),depth,tuple(upper))


def _face(cell,key):
    return next((ring for name,ring in cell.faces if name==key),())


def upper_rings(roof,factor,wall_edges=(),holes=()):
    """Exact face footprints in source units, shared by spatial tile strokes."""
    m=mesh(roof.geometry,roof.inclined_edge_profiles,factor,roof.inclined_slab_m,tuple(wall_edges),tuple(holes))
    tops={c.face:_face(c,'top') for c in m.cells if c.band==0}
    return tuple(tuple(((p[0]+m.origin[0])/factor,(p[1]+m.origin[1])/factor) for p in tops.get(i,()))
                 for i in range(len(roof.geometry.faces)))


def draw(drawing,roof,factor,base,units,wall_edges=(),holes=()):
    """Render external slab and tile faces in the same piecewise planar model."""
    m=mesh(roof.geometry,roof.inclined_edge_profiles,factor*units,roof.inclined_slab_m,tuple(wall_edges),tuple(holes))
    from .roof_detail import TILE_DEPTH
    tile=TILE_DEPTH/units
    by_key={(c.band,c.face):c for c in m.cells}
    for cell in m.cells:
        def world(ring):return tuple(m.world(cell,p,base,units) for p in ring)
        def raised(p):return p[0],p[1],p[2]+tile
        for name,ring in cell.faces:
            if name=='top' and cell.band==0:
                pts=world(ring)
                drawing.surface(pts,outline=True)
                drawing.surface(tuple(map(raised,pts)),outline=True)
            elif isinstance(name,tuple) and name[0]=='side':
                side=name[1]; non_eave=roof.geometry.eave_slopes[side]==0.
                drawing.surface(world(ring),outline=True,structural=True,flush=non_eave)
                if cell.band==0:
                    pts=_unique(p for p in ring if abs(p[2])<=EPS)
                    if len(pts)>=2:
                        a,b=max(((p,q) for p in pts for q in pts),key=lambda ab:math.dist(*ab))
                        p,q=world((a,b))
                        drawing.surface((p,q,raised(q),raised(p)),outline=True,structural=True)
            elif isinstance(name,tuple) and name[0]=='return':
                pts=world(ring)
                drawing.surface(pts,structural=True)
                drawing.shell(pts,joint=True)
            elif name=='bottom':
                next_cell=by_key.get((cell.band+1,cell.face)); void=_face(next_cell,'top') if next_cell else ()
                # Band contacts are interior, so draw only the exposed ledge.
                if void:
                    area=abs(_area2(tuple(p[:2] for p in ring)));inner=abs(_area2(tuple(p[:2] for p in void)))
                    if abs(area-inner)<=EPS*max(1.,area):continue
                drawing.surface(world(ring),(world(void),) if void else (),structural=True)
                drawing.shell(world(ring),joint=True)
                if void:drawing.shell(world(void),joint=True)
    return m


def _section_polygon(m,cell,cut,base):
    points=[]
    for _,ring in cell.faces:
        for a,b in _edges(ring):
            a=m.world(cell,a,base);b=m.world(cell,b,base)
            x,y=cut.xy(a[:2]);X,Y=cut.xy(b[:2]); z,Z=a[2],b[2]
            if abs(y)<=EPS:points.append((x,z))
            if y*Y<0.:points.append((x+(X-x)*y/(y-Y),z+(Z-z)*y/(y-Y)))
    from .roof_elevations import _hull
    # Local hull avoids numerical loss on distant survey coordinates.
    pts=tuple((x, z-base) for x,z in points)
    if len(pts)<3:return ()
    poly=_hull(pts)
    from .roofs import _clip
    poly=_clip(_clip(poly,(-1.,0.),0.,EPS),(1.,0.),cut.length,EPS)
    return tuple((x,z+base) for x,z in poly) if len(poly)>=3 and abs(_area2(poly))>EPS**2 else ()


def section(roof,cut,factor,base,wall_edges=(),holes=()):
    """Exact intersection of the same volume with the vertical cut plane."""
    m=mesh(roof.geometry,roof.inclined_edge_profiles,factor,roof.inclined_slab_m,tuple(wall_edges),tuple(holes))
    solids=tuple(p for cell in m.cells if (p:=_section_polygon(m,cell,cut,base)))
    from .flush_junctions import cut_seams,trim
    seams=cut_seams(solids,solids)
    lines=tuple(ab for poly in solids for line in _edges(poly) for ab in trim(line,seams))
    # Tile bottom profile: exact intersection with the unchanged upper faces.
    from .planar_geometry import intervals
    top=[]
    for face,ring in zip(roof.geometry.faces,upper_rings(roof,factor,wall_edges,holes)):
        def pt(t):
            p=cut.point(t,factor)
            return t,base+roof.geometry.face_height(face,p)*factor
        if ring:
            for a,b in intervals(cut,ring,factor):top.append((pt(a),pt(b)))
    return solids,lines,tuple(sorted(top))
