# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional IGZ building geometry; no editor hooks or new dependencies.

Authoritative 2D element metadata supplies the metric datum. Independent
closed shells are deliberately preferred to an unsafe general Boolean.
"""
from .textos import _t
from collections import defaultdict
from dataclasses import dataclass, replace
import math
from types import SimpleNamespace

from ezdxf.math.triangulation import mapbox_earcut_2d
from .igz_walls import SolidWall, native_group, MIN_EDGE, EPS, _unique
from .roof_openings import _overlap
from .roofs import _contains, _segments_intersect
from .slabs import polygon

# kind -> (layer family name, singular label). Layers live in a folder per
# level ('Nivel 0', 'Cubierta', ...), so the layer name carries the level
# too: IngeTrazo layer names are unique across the whole scene.
KINDS = {
    'pillars': ('Pilares', 'Pilar'),
    'slabs': ('Forjados', 'Forjado'),
    'carpentry': ('Carpinterías', 'Carpintería'),
    'stairs': ('Escaleras', 'Escalera'),
    'ramps': ('Rampas', 'Rampa'),
    'railings': ('Barandillas y vallados', 'Barandilla/vallado'),
    'roofs': ('Cubiertas', 'Cubierta'),
    'ceilings': ('Falsos techos', 'Falso techo'),
}


def layer_name(kind, row):
    if kind == 'roofs' and row.name == 'Cubierta':
        return 'Cubierta'
    return f'{KINDS[kind][0]} {row.name}'

@dataclass(frozen=True)
class Part:
    kind: str
    id: str
    faces: tuple
    curved: bool = False
    glass: bool = False
    owner: str = ""
    mesh: bool = False
    material: str = ''
    top_material: str = ''
    riser_material: str = ''

    @property
    def xy(self):
        return (p[:2] for face in self.faces for p in face)


def area2(ring):
    x,y=ring[0]
    return math.fsum((a[0]-x)*(b[1]-y)-(b[0]-x)*(a[1]-y)
                     for a,b in zip(ring,ring[1:]+ring[:1]))


def scaled(ring,factor):
    return tuple((float(p[0])*factor,float(p[1])*factor) for p in ring)


def _ring(points):
    # The native polygon validator discards duplicate/collinear vertices;
    # the exact same vertices must be used for caps and side walls.
    return tuple(polygon(tuple(tuple(p)[:2] for p in points)))


def _level(value,p):
    return float(value(p) if callable(value) else value)


def prism(kind, ident, ring, low, high, holes=(), *, curved=False, glass=False, material='', top_material='', riser_material=''):
    """Triangulate the caps, including voids; use the same boundary for sides.

    Low/high can be affine functions (slope). Every native edge must have
    exactly two oriented incident faces; the native writer checks again.
    """
    ring=_ring(ring)
    voids=tuple(tuple(reversed(_ring(h))) for h in holes)
    for i,h in enumerate(voids):
        if not all(_contains(ring,p,1e-8,strict=True) for p in h) or any(
            _segments_intersect(a,b,c,d,1e-8) for a,b in zip(ring,ring[1:]+ring[:1])
            for c,d in zip(h,h[1:]+h[:1])):
            raise ValueError('Hueco no interior o tangente al contorno.')
        if any(_overlap(h,k,1e-8) for k in voids[:i]):
            raise ValueError('Huecos solapados o tangentes.')
    verts=tuple(p for r in (ring,*voids) for p in r)
    L={p:(*p,_level(low,p)) for p in verts}; H={p:(*p,_level(high,p)) for p in verts}
    if any(not all(math.isfinite(v) for v in (*L[p],*H[p])) or H[p][2]-L[p][2]<MIN_EDGE for p in verts):
        raise ValueError('Espesor nulo, negativo o inferior a la precisión de destino.')
    # Earcut works in a translated frame and returns only input vertices.
    # Translate back via the mapping rather than adding the origin twice.
    origin=ring[0]
    shifted={p:(p[0]-origin[0],p[1]-origin[1]) for p in verts}
    reverse={v:k for k,v in shifted.items()}
    triangles=mapbox_earcut_2d([shifted[p] for p in ring],[[shifted[p] for p in h] for h in voids])
    if not triangles:raise ValueError('No se puede triangular el contorno.')
    faces=[]; total=0.
    for t in triangles:
        tri=tuple(reverse[tuple(v)] for v in t)
        a=area2(tri)
        if a<0:tri=tuple(reversed(tri));a=-a
        if a<=1e-12:raise ValueError('Triángulo degenerado.')
        total+=a
        faces.extend((tuple(H[p] for p in tri),tuple(L[p] for p in reversed(tri))))
    expected=area2(ring)+sum(area2(h) for h in voids)
    if not math.isclose(total,expected,rel_tol=1e-8,abs_tol=1e-10):
        raise ValueError('Triangulación no conserva la superficie neta.')
    for r in (ring,*voids):
        for p,q in zip(r,r[1:]+r[:1]):faces.append((L[p],L[q],H[q],H[p]))
    return Part(kind,str(ident),tuple(faces),curved,glass,material=material,top_material=top_material,riser_material=riser_material)


def soffit_prism(kind, ident, ring, low, flat, soffit, *, curved=False, material=''):
    """Prism whose top follows the inclined roof soffit (pillars).

    Ring edges are subdivided where a roof face boundary crosses them, so
    the top cap meets each slope plane; outside the eaves the top stays at
    the flat level height.  Unlike ``prism`` the collinear subdivision
    points are kept, because their heights differ.
    """
    from .igz_walls import _crossing_stations, _face
    ring=tuple(tuple(p[:2]) for p in ring)
    if area2(ring)<0: ring=tuple(reversed(ring))
    points=[]
    for a,b in zip(ring,ring[1:]+ring[:1]):
        points.append(a)
        for t in sorted(_crossing_stations(a,b,soffit.rings)):
            p=(a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t)
            if math.dist(points[-1],p)>.002 and math.dist(p,b)>.002:
                points.append(p)
    ring=tuple(points)
    def top(p):
        z=soffit.z_at(p)
        return max(flat,z) if z is not None else flat
    tops=tuple(top(p) for p in ring)
    if max(tops)<=flat+.001:
        return prism(kind,ident,ring,low,flat,curved=curved,material=material)
    L=tuple((*p,low) for p in ring); H=tuple((*p,z) for p,z in zip(ring,tops))
    origin=ring[0]
    shifted=[(p[0]-origin[0],p[1]-origin[1]) for p in ring]
    reverse={v:i for i,v in enumerate(shifted)}
    triangles=mapbox_earcut_2d(shifted,[])
    if not triangles: raise ValueError('No se puede triangular el contorno.')
    faces=[]
    for t in triangles:
        tri=tuple(reverse[tuple(v)] for v in t)
        if area2(tuple(ring[i] for i in tri))<0: tri=tuple(reversed(tri))
        faces.extend((tuple(H[i] for i in tri),tuple(L[i] for i in reversed(tri))))
    for i in range(len(ring)):
        j=(i+1)%len(ring)
        face=_face((L[i],L[j],H[j],H[i]))
        if face: faces.append(face)
    return Part(kind,str(ident),tuple(faces),curved,material=material)


def panel(kind, ident, ring, low, high, *, curved=False, step_material=''):
    """A stair/ramp panel with affine underside and upper plane.

    Read the per-vertex ordinates before normalising the polygon winding.
    Triangulation handles concave and mirrored landings consistently.
    """
    if curved and len(ring)==4 and isinstance(low,(list,tuple)) and isinstance(high,(list,tuple)):
        ring,low,high=tuple(ring),tuple(low),tuple(high)
        if area2(ring)<0: ring,low,high=ring[::-1],low[::-1],high[::-1]
        if len(low)!=4 or len(high)!=4 or any(area2((ring[i],ring[(i+1)%4],ring[(i+2)%4]))<=1e-12 for i in range(4)):
            raise ValueError('Panel curvo degenerado o no convexo.')
        L=tuple((*p,float(z)) for p,z in zip(ring,low)); H=tuple((*p,float(z)) for p,z in zip(ring,high))
        if any(not all(math.isfinite(v) for v in (*a,*b)) or b[2]-a[2]<MIN_EDGE for a,b in zip(L,H)):
            raise ValueError('Espesor no válido en panel curvo.')
        # A curved ramp segment may be slightly non-planar; preserve all
        # four design elevations with two planar triangles per cap.
        faces=[]
        for tri in ((0,1,2),(0,2,3)):
            faces.extend((tuple(H[i] for i in tri),tuple(L[i] for i in reversed(tri))))
        for i in range(4):
            j=(i+1)%4;faces.append((L[i],L[j],H[j],H[i]))
        varies=isinstance(low,(list,tuple)) and max(low)-min(low)>1e-9
        return Part(kind,str(ident),tuple(faces),True,top_material=step_material,riser_material=step_material if varies else '')
    def height(values):
        if not isinstance(values,(list,tuple)):return values
        if max(values)-min(values)<1e-10:return values[0]
        # Solve an affine function with a non-collinear triple.
        a=ring[0];za=values[0]
        for i in range(1,len(ring)-1):
            for j in range(i+1,len(ring)):
                x,y=ring[i][0]-a[0],ring[i][1]-a[1];X,Y=ring[j][0]-a[0],ring[j][1]-a[1]
                det=x*Y-y*X
                if abs(det)>1e-10:
                    u=((values[i]-za)*Y-y*(values[j]-za))/det
                    v=(x*(values[j]-za)-(values[i]-za)*X)/det
                    f=lambda p:za+u*(p[0]-a[0])+v*(p[1]-a[1])
                    if any(abs(f(p)-z)>1e-6 for p,z in zip(ring,values)):
                        raise ValueError('Panel alabeado: no se aproxima con un plano falso.')
                    return f
        raise ValueError('Panel degenerado.')
    varies=isinstance(low,(list,tuple)) and max(low)-min(low)>1e-9
    return prism(kind,ident,ring,height(low),height(high),curved=curved,top_material=step_material,riser_material=step_material if varies else '')


def _mesh_png(size=128):
    """Chain-link diamond tile as RGBA PNG bytes, drawn without dependencies.

    Transparent everywhere except the two diagonal wire families; the tile
    repeats seamlessly, so IngeTrazo's planar texture projection (tile size
    in metres) reads as simple-torsion mesh at the 10 cm diamond pitch.
    """
    import struct,zlib
    raw=bytearray()
    half=size//2
    for y in range(size):
        raw.append(0)
        for x in range(size):
            # Distance to the nearest rising/falling diagonal of the tile.
            d=min(abs((x-y)%half),abs((y-x)%half),abs((x+y)%half),abs((-x-y)%half))
            d=min(d,half-d)
            if d<=2:
                raw+=bytes((150,158,160,255))
            elif d==3:
                raw+=bytes((150,158,160,110))
            else:
                raw+=bytes((0,0,0,0))
    def chunk(kind,data):
        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    ihdr=struct.pack('>IIBBBBB',size,size,8,6,0,0,0)
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',ihdr)
            +chunk(b'IDAT',zlib.compress(bytes(raw),9))+chunk(b'IEND',b''))


MESH_PNG=_mesh_png()
import hashlib as _hashlib
MESH_MEMBER='textures/'+_hashlib.sha1(MESH_PNG).hexdigest()[:16]+'-malla-simple-torsion.png'
# One tile covers 20 cm: two 10 cm diamonds per side, as drawn in elevation.
MESH_TILE_M=.20

def _rgba_png(size, pixel):
    """RGBA PNG bytes from a pixel(x, y) -> (r, g, b, a) function."""
    import struct,zlib
    raw=bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            raw+=bytes(pixel(x,y))
    def chunk(kind,data):
        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    ihdr=struct.pack('>IIBBBBB',size,size,8,6,0,0,0)
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',ihdr)
            +chunk(b'IDAT',zlib.compress(bytes(raw),9))+chunk(b'IEND',b''))


def _noise(x,y,seed=0):
    """Deterministic tileable value noise in [0, 1) (wrapped lattice)."""
    def lattice(ix,iy):
        h=(ix*374761393+iy*668265263+seed*974634211)&0xffffffff
        h=(h^(h>>13))*1274126177&0xffffffff
        return ((h^(h>>16))&0xffff)/65536.
    def octave(period):
        fx,fy=x/256*period,y/256*period
        ix,iy=int(fx),int(fy);tx,ty=fx-ix,fy-iy
        sx,sy=tx*tx*(3-2*tx),ty*ty*(3-2*ty)
        a=lattice(ix%period,iy%period);b=lattice((ix+1)%period,iy%period)
        c=lattice(ix%period,(iy+1)%period);d=lattice((ix+1)%period,(iy+1)%period)
        return a+(b-a)*sx+(c-a)*sy+(a-b-c+d)*sx*sy
    return .55*octave(4)+.30*octave(16)+.15*octave(64)


def _concrete_png():
    def pixel(x,y):
        n=_noise(x,y,7); speckle=_noise(x,y,13)
        v=int(168+34*(n-.5)+(18 if speckle>.93 else -14 if speckle<.07 else 0))
        return (v,v-2,v-6,255)
    return _rgba_png(256,pixel)


def _oak_png():
    def pixel(x,y):
        # Vertical grain: wavy stripes across x, long streaks along y.
        warp=10*(_noise(x,y,21)-.5)
        grain=.5+.5*math.sin((x+warp)*math.tau/26+3*_noise(x,y,29))
        streak=_noise(x//3*3,y,37)
        t=.12+.68*grain+.20*streak
        return (int(150+62*t),int(104+44*t),int(58+26*t),255)
    return _rgba_png(256,pixel)


def _pavement_png():
    """Beige ceramic paving: 2x2 large veined tiles with a fine grout joint.

    One texture tile covers 1.20 m, so each baldosa is 60 cm, like the
    reference photo Alfonso sent.
    """
    def pixel(x,y):
        tx,ty=x//128,y//128
        tint=_noise(tx*64+32,ty*64+32,41)-.5
        cloud=_noise(x,y,43)
        vein=1-abs(2*_noise(x,y,47)-1)
        speckle=_noise(x,y,53)
        t=.86+.22*cloud+.14*tint-.07*max(0.,vein-.88)/.12
        if speckle>.94:t-=.12
        r,g,b=224*t,207*t,180*t
        gx=min(x%128,128-x%128);gy=min(y%128,128-y%128)
        joint=min(gx,gy)
        if joint<2:
            r,g,b=172,159,141
        elif joint<3:
            r,g,b=(r+172)/2,(g+159)/2,(b+141)/2
        return (max(0,min(255,int(r))),max(0,min(255,int(g))),
                max(0,min(255,int(b))),255)
    return _rgba_png(256,pixel)


def _roof_tiles_png():
    """Curved clay roof tiles (teja árabe/mixta), drawn without dependencies.

    One texture tile covers 1.40 m: eight channels of 17.5 cm and four
    courses of 35 cm exposed length.
    """
    def pixel(x,y):
        channel=x//32;course=y//64
        tint=_noise(channel*32+16,course*64+32,59)-.5
        weather=_noise(x,y,61)
        phase=(x%32)/32
        curve=math.sin(math.pi*phase)          # ridge highlight, dark valleys
        row=(y%64)/64
        shade=.52+.58*curve
        if row>.93:shade*=.55                  # shadow under the course above
        elif row<.05:shade*=1.08
        t=shade*(.88+.24*weather+.18*tint)
        r,g,b=174*t,98*t,68*t
        if weather>.86:                        # pale weathering patches
            r,g,b=(r+196)/2,(g+178)/2,(b+160)/2
        return (max(0,min(255,int(r))),max(0,min(255,int(g))),
                max(0,min(255,int(b))),255)
    return _rgba_png(256,pixel)


CONCRETE_PNG=_concrete_png()
CONCRETE_MEMBER='textures/'+_hashlib.sha1(CONCRETE_PNG).hexdigest()[:16]+'-hormigon.png'
OAK_PNG=_oak_png()
OAK_MEMBER='textures/'+_hashlib.sha1(OAK_PNG).hexdigest()[:16]+'-roble.png'
PAVEMENT_PNG=_pavement_png()
PAVEMENT_MEMBER='textures/'+_hashlib.sha1(PAVEMENT_PNG).hexdigest()[:16]+'-pavimento-ceramico.png'
ROOF_TILES_PNG=_roof_tiles_png()
ROOF_TILES_MEMBER='textures/'+_hashlib.sha1(ROOF_TILES_PNG).hexdigest()[:16]+'-tejas.png'
# member -> bytes, for every embedded texture the writer may need.
TEXTURES={MESH_MEMBER:MESH_PNG,CONCRETE_MEMBER:CONCRETE_PNG,OAK_MEMBER:OAK_PNG,
          PAVEMENT_MEMBER:PAVEMENT_PNG,ROOF_TILES_MEMBER:ROOF_TILES_PNG}
# material -> (face colour, texture member or None, tile size in metres)
MATERIALS={
    'metal':([0.30,0.33,0.36],None,None),
    'concrete':([0.66,0.65,0.62],CONCRETE_MEMBER,1.0),
    'oak':([0.72,0.53,0.33],OAK_MEMBER,.60),
    'pavement':([0.85,0.79,0.68],PAVEMENT_MEMBER,1.20),
    'roof_tiles':([0.70,0.42,0.29],ROOF_TILES_MEMBER,1.40),
}


def to_native(part,row,local):
    g,v=native_group(part,row,local)
    label=KINDS[part.kind][1]
    g.update(name=f'{label} {part.id} · {row.name}',layer=layer_name(part.kind,row))
    if part.glass:
        for f in g['faces']:
            f.update(color=[0.57,0.78,0.86],opacity=.30)
    elif part.material in MATERIALS:
        color,member,tile=MATERIALS[part.material]
        for f in g['faces']:
            f['color']=list(color)
            if member:
                f['texture']={'embed':member,'sw':tile,'sh':tile}
    if part.top_material in MATERIALS:
        # Only the upward faces carry the finish (paving on a flat slab,
        # tiles on a roof slope); sides and soffit stay plain.
        color,member,tile=MATERIALS[part.top_material]
        for f in g['faces']:
            vs=f['vertices'];nx=ny=nz=0.
            for a,b in zip(vs,vs[1:]+vs[:1]):
                nx+=(a[1]-b[1])*(a[2]+b[2]);ny+=(a[2]-b[2])*(a[0]+b[0])
                nz+=(a[0]-b[0])*(a[1]+b[1])
            length=math.sqrt(nx*nx+ny*ny+nz*nz)
            if length and nz/length>.35:
                f['color']=list(color)
                if member:
                    f['texture']={'embed':member,'sw':tile,'sh':tile}
    if part.riser_material in MATERIALS:
        # Riser (contrahuella): the vertical face whose lower edge sits at
        # the part's lowest underside. Cheeks span low-to-high underside
        # and the back face sits at the high underside, so both stay plain.
        color,member,tile=MATERIALS[part.riser_material]
        zmin=min(v[2] for f in g['faces'] for v in f['vertices'])
        for f in g['faces']:
            vs=f['vertices'];nx=ny=nz=0.
            for a,b in zip(vs,vs[1:]+vs[:1]):
                nx+=(a[1]-b[1])*(a[2]+b[2]);ny+=(a[2]-b[2])*(a[0]+b[0])
                nz+=(a[0]-b[0])*(a[1]+b[1])
            length=math.sqrt(nx*nx+ny*ny+nz*nz)
            if length and abs(nz/length)<.35 and sum(1 for v in vs if abs(v[2]-zmin)<1e-9)>=2:
                f['color']=list(color)
                if member:
                    f['texture']={'embed':member,'sw':tile,'sh':tile}
    if part.mesh:
        # Texture only the tall vertical faces; the thin panel edges stay
        # plain so the wire pattern is not smeared around the rim.
        zs=[p[2] for f in g['faces'] for p in f['vertices']]
        span=max(zs)-min(zs)
        for f in g['faces']:
            fz=[p[2] for p in f['vertices']]
            if max(fz)-min(fz)>span/2:
                f['texture']={'embed':MESH_MEMBER,'sw':MESH_TILE_M,'sh':MESH_TILE_M}
                f['color']=list(MATERIALS['metal'][0])
    return g,v


def _visible(drawing,e,options):
    from .igz_levels import _layer_exclusion
    return _layer_exclusion(drawing,e,e.dxf.layer,options) is None


def _holes_for(ring,holes):
    """Do not silently fill partially intersecting cutouts."""
    out=[]
    for h in holes:
        if not _overlap(ring,h,1e-8):continue
        if not all(_contains(ring,p,1e-8,strict=True) for p in h) or any(
            _segments_intersect(a,b,c,d,1e-8) for a,b in zip(ring,ring[1:]+ring[:1])
            for c,d in zip(h,h[1:]+h[:1])):
            raise ValueError('Un hueco cruza el borde de la pieza; se omite para no rellenarlo.')
        out.append(h)
    return tuple(out)


def _circle(center,radius):
    if radius<=0:raise ValueError('Radio no válido.')
    # Sagitta <= 1 mm, avoid excessively short edges in the native weld.
    n=max(24,math.ceil(math.pi/math.acos(max(-1.,1-min(.001,radius/2)/radius))))
    if n>2048:raise ValueError('Radio demasiado grande.')
    return tuple((center[0]+radius*math.cos(i*math.tau/n),center[1]+radius*math.sin(i*math.tau/n)) for i in range(n))


def carpentry_parts(wall,op,factor,base,height):
    from .opening_levels import resolved_levels
    from .axis_walls import AxisWall
    from .axis_carpentry_styles import _DOORS, _WINDOWS
    from .carpentry_models import SIDE_WINDOWS, VANO_COMMAND
    if op.catalog_command==VANO_COMMAND:return ()
    if op.custom_model or _DOORS.get(op.catalog_command) in SIDE_WINDOWS:
        raise ValueError('Modelo personalizado/puerta con fijo lateral: se conserva solo el hueco.')
    if not isinstance(wall,AxisWall):raise ValueError('Carpintería curva no admitida.')
    width=op.width*factor;thick=wall.thickness*factor
    sill,rise=resolved_levels(op.sill_m,op.height_m,command=op.catalog_command,kind=op.kind)
    rise=min(rise,height-sill)
    if rise<=.01:raise ValueError('Hueco sin altura útil.')
    style=_WINDOWS.get(op.catalog_command,_DOORS.get(op.catalog_command,''))
    frame=op.frame_width*factor if op.frame_width else (width*.06/.95 if op.kind=='door' else width*.05/1.2)
    depth=op.frame_depth*factor if op.frame_depth else (min(width*(.10 if 'sliding' in style else .05)/1.2,thick) if op.kind=='window' else thick*.3)
    leaf=op.leaf_thickness*factor if op.leaf_thickness else width*.04/.95
    if not (.002<=frame<min(width,rise)/3 and .002<=depth<=thick+1e-8):
        raise ValueError('Sección de marco incompatible con el hueco.')
    start=scaled((wall.start,),factor)[0];end=scaled((wall.end,),factor)[0];length=math.dist(start,end)
    u=((end[0]-start[0])/length,(end[1]-start[1])/length);v=(-u[1],u[0])
    origin=(start[0]+u[0]*(op.station*length-width/2),start[1]+u[1]*(op.station*length-width/2))
    center=op.side*(thick-depth)/2 if op.side else 0.
    z=base+sill;Z=z+rise
    result=[]
    def box(name,a,b,y,Y,lo,hi,glass=False):
        def pt(x,d):return (origin[0]+u[0]*x+v[0]*d,origin[1]+u[1]*x+v[1]*d)
        ring=tuple(pt(x,d) for x,d in ((a,y),(b,y),(b,Y),(a,Y)))
        # Frames/mullions are metallic; glazing stays translucent and a
        # solid door leaf is timber (oak, like the slat railings).
        material='' if glass else 'oak' if name.startswith('hoja') else 'metal'
        result.append(prism('carpentry',op.opening_id+' '+name,ring,lo,hi,glass=glass,material=material))
    y=center-depth/2;Y=center+depth/2
    box('jamba A',0,frame,y,Y,z,Z)
    box('jamba B',width-frame,width,y,Y,z,Z)
    box('dintel',frame,width-frame,y,Y,Z-frame,Z)
    bottom=z
    if op.kind=='window':
        box('marco inferior',frame,width-frame,y,Y,z,z+frame);bottom+=frame
    top=Z-frame
    # Generic closed leaf/pane, not a reconstruction of every catalogue detail.
    glazing=op.kind=='window' or 'glazed' in style
    divisions=3 if 'triple' in style else 2 if ('double' in style or 'sliding' in style) else 1
    intervals=[];a=frame
    for i in range(1,divisions):
        mid=frame+(width-2*frame)*i/divisions
        box(f'montante {i}',mid-frame/2,mid+frame/2,y,Y,bottom,top)
        intervals.append((a,mid-frame/2));a=mid+frame/2
    intervals.append((a,width-frame))
    for i,(a,b) in enumerate(intervals,1):
        d=min(depth,.008 if glazing else leaf)
        box(('vidrio ' if glazing else 'hoja ')+str(i),a,b,center-d/2,center+d/2,bottom,top,glazing)
    return tuple(result)


def spiral_parts(stair, factor, base, rise, ident):
    """Spiral stair solids: oak treads and a metallic central post.

    ``SpiralStair.solids`` yields every tread first and the central post
    last, so only the final solid is metal.
    """
    solids=tuple(stair.solids(base,rise))
    return tuple(
        prism('stairs',f'{ident} caracol {i+1}',scaled(ring,factor),low,high,
              curved=True,material='metal' if i==len(solids)-1 else 'oak')
        for i,(ring,low,high) in enumerate(solids))


def railing_parts(rail, factor, base, ident):
    """3D pieces for one plan railing/fence, at its level datum plus base_m.

    One merged Part per material (opaque / glass / mesh) so a long fence is
    a single IngeTrazo group, not hundreds. Dimensions follow the same
    conventions as the elevation projection in railings.project_railings.
    """
    from dataclasses import replace as _replace
    from .railings import bays, mandatory_spans, slat_paths, trim_torsion_ends, BALUSTER_SPACING, HANDRAIL_TUBE_M, handrail_supports
    # Work in metres from here on.
    r=_replace(rail,points=scaled(rail.points,factor),
               view_points=scaled(rail.view_points,factor) if rail.view_points else ())
    z0=base+r.base_m; top=z0+r.height_m; w=r.width_m
    opaque=[]; glass=[]; mesh=[]
    def box(a,b,width,lo,hi,sink=opaque):
        length=math.dist(a,b)
        if length<MIN_EDGE or hi-lo<MIN_EDGE:return
        u=((b[0]-a[0])/length,(b[1]-a[1])/length);v=(-u[1],u[0])
        ring=tuple((p[0]+v[0]*s*width/2,p[1]+v[1]*s*width/2)
                   for p,s in ((a,1),(b,1),(b,-1),(a,-1)))
        sink.extend(prism('railings',ident,ring,lo,hi).faces)
    def post(p,direction,width,lo,hi):
        u=direction;v=(-u[1],u[0])
        ring=tuple((p[0]+u[0]*a+v[0]*b,p[1]+u[1]*a+v[1]*b)
                   for a,b in ((width/2,width/2),(width/2,-width/2),
                               (-width/2,-width/2),(-width/2,width/2)))
        opaque.extend(prism('railings',ident,ring,lo,hi).faces)
    if r.kind=='peto':
        from .railing_peto import cells
        # One Part per cell: mitred cells share corner edges, which a single
        # merged shell would count four times.
        return tuple(Part('railings',str(ident),panel('railings',ident,poly,
                                tuple(base+z for z in (low,)*4),
                                tuple(base+z for z in high)).faces)
                     for poly,low,high,_cap in cells(r,1.))
    elif r.kind=='pasamanos':
        # Square 4x4 cm profile following the walking profile
        # (sloped beside a ramp/stair), mitred at bends, plus one
        # simple square anchor per support: vertical tick under the
        # bar and arm back to the wall. No plate, no round tube.
        from .railings import handrail_profile, handrail_z_at, handrail_outline
        profile=handrail_profile(r)
        tops=[top+z for z in profile]
        outline=handrail_outline(r.points,HANDRAIL_TUBE_M)
        top_ring=tuple((x,y,tops[i]) for (x,y),i in outline)
        bottom_ring=tuple((x,y,tops[i]-HANDRAIL_TUBE_M)
                          for (x,y),i in outline)
        opaque.append(top_ring)
        opaque.append(tuple(reversed(bottom_ring)))
        for (a,b),(c,d) in zip(zip(top_ring,top_ring[1:]+top_ring[:1]),
                               zip(bottom_ring,bottom_ring[1:]+bottom_ring[:1])):
            opaque.append((d,c,b,a))
        for p,q in handrail_supports(r,1.):
            z=top+handrail_z_at(r,p)
            length=math.dist(p,q)
            direction=((q[0]-p[0])/length,(q[1]-p[1])/length) if length>MIN_EDGE else (0.,1.)
            post(p,direction,.016,z-.16,z-HANDRAIL_TUBE_M)
            box(p,q,.016,z-.168,z-.152)
    elif r.kind=='listones':
        for ring,_closed in slat_paths(r.points,1.):
            opaque.extend(prism('railings',ident,ring,z0,top).faces)
    else:
        source=trim_torsion_ends((r,))[0] if r.kind=='torsion' else r
        spans=tuple(bays((source,),1.))
        if not spans:raise ValueError('Recorrido sin tramos.')
        rail_t=min(.03,r.height_m/5); lower=min(.06,r.height_m/4)
        posts={}
        pieces=0
        for _r,a,b in mandatory_spans((source,),1.):
            if r.kind=='torsion':
                box(a,b,.012,top-.012,top)            # top tension wire
                box(a,b,.012,z0+lower,z0+lower+.012)  # bottom wire
            elif r.kind=='cristal':
                box(a,b,max(w,.04),top-rail_t,top)    # handrail
            else:
                box(a,b,w,top-rail_t,top)             # handrail
        for _r,a,b in spans:
            length=math.dist(a,b)
            if length<MIN_EDGE:continue
            u=((b[0]-a[0])/length,(b[1]-a[1])/length)
            for p in (a,b):
                posts.setdefault((round(p[0],6),round(p[1],6)),(p,u))
            # Inner faces of the end posts bound the infill, as in elevation.
            inset=min(w/2,length/4)
            ia=(a[0]+u[0]*inset,a[1]+u[1]*inset); ib=(b[0]-u[0]*inset,b[1]-u[1]*inset)
            if r.kind=='torsion':
                box(ia,ib,.004,z0+lower,top-.012,sink=mesh)
            elif r.kind=='cristal':
                box(ia,ib,w*.8,z0+lower+rail_t,top-rail_t,sink=glass)  # thinner than posts: corner panes must not share an edge
            else:  # tipo: bottom rail and balusters between posts
                box(ia,ib,min(w,.03),z0+lower,z0+lower+rail_t)
                count=max(1,math.ceil(max(0.,length-w)/BALUSTER_SPACING))
                pieces+=count
                if pieces>20000:raise ValueError('Demasiados barrotes en un recorrido; divídelo en tramos.')
                depth=min(w,.02)
                for k in range(1,count):
                    p=(ia[0]+(ib[0]-ia[0])*k/count,ia[1]+(ib[1]-ia[1])*k/count)
                    opaque.extend(prism('railings',ident,
                        tuple((p[0]+u[0]*aa+(-u[1])*bb,p[1]+u[1]*aa+u[0]*bb)
                              for aa,bb in ((.006,depth/2),(.006,-depth/2),
                                            (-.006,-depth/2),(-.006,depth/2))),
                        z0+lower+rail_t,top-rail_t).faces)
        for p,u in posts.values():
            post(p,u,w,z0,top)
    parts=[]
    if opaque:parts.append(Part('railings',str(ident),tuple(opaque),material='oak' if r.kind=='listones' else 'metal'))
    if glass:parts.append(Part('railings',str(ident)+' cristal',tuple(glass),glass=True))
    if mesh:parts.append(Part('railings',str(ident)+' malla',tuple(mesh),mesh=True,material='metal'))
    if not parts:raise ValueError('Sin geometría 3D generable.')
    return tuple(parts)

def component_parts(groups, ident, kind='tipo'):
    """3D pieces from stair/ramp/spiral railing components.

    ``groups`` is the same (solids, bars) geometry the elevation/section
    generators draw: solids are (ring, low, high, start, end) with per-vertex
    metric heights, bars are vertical baluster lines. Glass panes are the
    thin solids of a 'cristal' railing and travel translucide, as in plan
    railings. One Part per solid/baluster: posts and rails share exact
    edges, which a single merged shell would count four times.
    """
    parts=[];count=0
    for solids,bars in groups:
        for ring,low,high,*_ends in solids:
            ring=tuple(tuple(p[:2]) for p in ring)
            if len(ring)<3:continue
            try:
                faces=panel('railings',ident,ring,tuple(low),tuple(high),curved=True).faces
            except ValueError:
                faces=panel('railings',ident,ring,tuple(low),tuple(high)).faces
            thin=min(math.dist(ring[i],ring[(i+1)%len(ring)]) for i in range(len(ring)))
            count+=1
            pane=kind=='cristal' and thin<.03
            parts.append(Part('railings',f'{ident} {count}',tuple(faces),glass=pane,material='' if pane else 'metal'))
        for a,b in bars:
            if b[2]-a[2]<MIN_EDGE:continue
            d=.006
            ring=((a[0]+d,a[1]+d),(a[0]+d,a[1]-d),(a[0]-d,a[1]-d),(a[0]-d,a[1]+d))
            count+=1
            parts.append(Part('railings',f'{ident} {count}',prism('railings',ident,ring,a[2],b[2]).faces,material='metal'))
    if not parts:raise ValueError('Sin geometría 3D generable.')
    return tuple(parts)


def handrail_parts(paths, height, ident):
    """Closed 5 cm handrail following its raked/curved path, as drawn."""
    from .handrails import _mesh
    parts=[]
    for n,(top,bottom) in enumerate(_mesh(paths,height),1):
        faces=[tuple(reversed(top)),tuple(bottom)]
        for i in range(len(top)):
            j=(i+1)%len(top)
            faces.append((top[i],top[j],bottom[j],bottom[i]))
        # Mirrored stairs flip the winding; keep the volume positive.
        origin=faces[0][0]
        volume=math.fsum((face[0][0]-origin[0])*((p[1]-origin[1])*(q[2]-origin[2])-(p[2]-origin[2])*(q[1]-origin[1]))
                         +(face[0][1]-origin[1])*((p[2]-origin[2])*(q[0]-origin[0])-(p[0]-origin[0])*(q[2]-origin[2]))
                         +(face[0][2]-origin[2])*((p[0]-origin[0])*(q[1]-origin[1])-(p[1]-origin[1])*(q[0]-origin[0]))
                         for face in faces for p,q in zip(face[1:-1],face[2:]))
        if volume<0:faces=[tuple(reversed(face)) for face in faces]
        parts.append(Part('railings',f'{ident} pasamanos {n}',tuple(faces),material='metal'))
    if not parts:raise ValueError('Pasamanos sin geometría 3D generable.')
    return tuple(parts)



def _snap3(p):
    return tuple(round(float(v),6)+0. for v in p)


def _convex_part(kind, ident, raw_faces):
    """Closed Part from the convex cells of the inclined-edge mesh.

    The mesh generators label faces for drawing, without a consistent
    winding, and a shared crossing can be computed from either side.
    Snap those copies together, orient every face away from the cell
    centroid and triangulate in the face's dominant projection.
    """
    faces=[]
    for raw in raw_faces:
        face=[]
        for point in raw:
            point=_snap3(point)
            if not face or point!=face[-1]:face.append(point)
        if len(face)>1 and face[0]==face[-1]:face.pop()
        if len(face)>=3:faces.append(tuple(face))
    if len(faces)<4:raise ValueError('Celda de remate de cubierta degenerada.')
    verts=tuple(dict.fromkeys(p for face in faces for p in face))
    centre=tuple(math.fsum(p[k] for p in verts)/len(verts) for k in range(3))
    triangles=[]
    for face in faces:
        normal=[0.,0.,0.]
        for a,b in zip(face,face[1:]+face[:1]):
            normal[0]+=(a[1]-b[1])*(a[2]+b[2])
            normal[1]+=(a[2]-b[2])*(a[0]+b[0])
            normal[2]+=(a[0]-b[0])*(a[1]+b[1])
        if math.hypot(*normal)<=1e-12:raise ValueError('Cara de remate de cubierta degenerada.')
        middle=tuple(math.fsum(p[k] for p in face)/len(face) for k in range(3))
        if sum(normal[k]*(middle[k]-centre[k]) for k in range(3))<0:
            face=tuple(reversed(face));normal=[-v for v in normal]
        drop=max(range(3),key=lambda k:abs(normal[k]))
        axes=tuple(k for k in range(3) if k!=drop)
        projected={tuple(p[k] for k in axes):p for p in face}
        if len(projected)!=len(face):raise ValueError('Cara de remate de cubierta no proyectable.')
        for tri in mapbox_earcut_2d([tuple(p[k] for k in axes) for p in face],[]):
            points=tuple(projected[tuple(v)] for v in tri)
            # Earcut returns CCW in the projection; restore the face winding.
            n=[0.,0.,0.]
            for a,b in zip(points,points[1:]+points[:1]):
                n[0]+=(a[1]-b[1])*(a[2]+b[2]);n[1]+=(a[2]-b[2])*(a[0]+b[0]);n[2]+=(a[0]-b[0])*(a[1]+b[1])
            if sum(n[k]*normal[k] for k in range(3))<0:points=tuple(reversed(points))
            if math.hypot(*n)>1e-12:triangles.append(points)
    if not triangles:raise ValueError('Celda de remate de cubierta sin volumen.')
    return Part(kind,str(ident),tuple(triangles))


def _layered_prism(kind, ident, top_ring, bottom_ring, bottom_z, top_z, holes=()):
    """Prism whose upper and lower outlines differ (flat-roof chamfer)."""
    if top_ring==bottom_ring:
        return prism(kind,ident,bottom_ring,bottom_z,top_z,holes)
    if len(top_ring)!=len(bottom_ring):
        raise ValueError('Contornos superior e inferior del forjado incompatibles.')
    # Both outlines come from the same inset solver, in the same order.
    if area2(top_ring)<0:top_ring=tuple(reversed(top_ring));bottom_ring=tuple(reversed(bottom_ring))
    voids=tuple(tuple(reversed(_ring(h))) for h in holes)
    for ring in (top_ring,bottom_ring):
        for h in voids:
            if not all(_contains(ring,p,1e-8,strict=True) for p in h):
                raise ValueError('Hueco no interior al forjado plano.')
    rings=(top_ring,*voids);verts=tuple(p for r in rings for p in r)
    top={p:(*p,top_z) for p in verts}
    bottom={p:(*p,bottom_z) for p in verts}
    for a,b in zip(top_ring,bottom_ring):bottom[a]=(*b,bottom_z)
    origin=top_ring[0]
    shifted={p:(p[0]-origin[0],p[1]-origin[1]) for p in verts}
    reverse={v:k for k,v in shifted.items()}
    faces=[]
    for tri in mapbox_earcut_2d([shifted[p] for p in top_ring],
                                 [[shifted[p] for p in h] for h in voids]):
        tri=tuple(reverse[tuple(v)] for v in tri)
        if area2(tri)<0:tri=tuple(reversed(tri))
        faces.append(tuple(top[p] for p in tri))
        faces.append(tuple(bottom[p] for p in reversed(tri)))
    for r in rings:
        for a,b in zip(r,r[1:]+r[:1]):
            faces.append((bottom[a],bottom[b],top[b],top[a]))
    return Part(kind,str(ident),tuple(faces))


def _flat_support_parts(roof, index, factor, datum, depth, voids, slabs, chosen, notes, issues):
    """Horizontal slab under a roof set to 'forjado plano'.

    Changing the roof construction to flat only clears the inclined
    thickness; the supporting slab is inferred from the level, exactly
    as the automatic views draw it, including its per-side edge
    profiles (stepped, return, chamfer and drip).
    """
    if depth<MIN_EDGE:
        notes.append(f'Cubierta {index}: sin espesor de forjado plano definido en el nivel.')
        return ()
    from .roof_slab_edges import support_layers
    layers=support_layers(roof,factor,depth)
    outline=scaled(layers[0][0],factor)
    if 'slabs' in chosen:
        from .level_zones import intersection_area
        overlaps=[]
        for sid,slab in slabs:
            overlap=intersection_area(outline,scaled(slab.footprint,factor))
            if overlap>1e-8:overlaps.append(overlap)
        if overlaps:
            if any(math.isclose(a,abs(area2(outline))*.5,rel_tol=1e-7,abs_tol=1e-8) for a in overlaps):
                notes.append(f'Cubierta {index}: forjado plano no duplicado; usa el forjado explícito que cubre su huella.')
            else:
                issues.append(f'Cubierta {index}: forjado plano omitido por solape parcial con forjados; revisar en 3D.')
            return ()
    parts=[]
    for j,(top,bottom,lo,hi) in enumerate(layers,1):
        top,bottom=scaled(top,factor),scaled(bottom,factor)
        holes=_holes_for(bottom,tuple(scaled(h,factor) for h in voids))
        holes=_holes_for(top,holes)
        name=f'{index} forjado plano' if len(layers)==1 else f'{index} forjado plano banda {j}'
        parts.append(_layered_prism('roofs',name,top,bottom,datum-lo,datum-hi,holes))
    return tuple(parts)


def _inclined_profile_parts(roof, index, factor, datum, voids):
    """Inclined slab with its stepped / horizontal-return edge profiles."""
    g=roof.geometry
    if getattr(g,'mixed',None) is not None:
        from .mixed_roof_edges import mesh as mixed_mesh
        origin,cells,_=mixed_mesh(g,roof.inclined_edge_profiles,factor,
                                  g.mixed_depth,holes=tuple(voids))
        return tuple(_convex_part('roofs',f'{index} forjado inclinado banda {c.index+1} pieza {c.patch+1}',
                                  [tuple((origin[0]*factor+p[0],origin[1]*factor+p[1],datum+p[2])
                                         for p in ring) for _,ring in c.faces])
                     for c in cells)
    from .inclined_slab_edges import mesh
    m=mesh(g,roof.inclined_edge_profiles,factor,roof.inclined_slab_m,holes=tuple(voids))
    return tuple(_convex_part('roofs',f'{index} forjado inclinado banda {c.band+1} faldón {c.face+1}',
                              [tuple(m.world(c,p,datum) for p in ring) for _,ring in c.faces])
                 for c in m.cells)

def prepare_level(document, row, work, factor, options, levels, wall_shells,
                  soffit=None):
    """Read source DXF, report per-object failures; no live editor state."""
    from .pillars import pillar_data
    from .pillar_elevations import read_pillars
    from .slabs import APPID as SLAB_APPID, slab_from_entity, layers as slab_layers
    from .slab_openings import read_openings, APPID as HOLE_APPID
    from .slab_grades import heights
    from .axis_scene_dxf import read_scene
    from .intelligent_stairs import APPID as STAIR_APPID, read_stairs, panels
    from .stair_plan import APPID as PLAN_STAIR_APPID, plan_stair_data
    from .spiral_stairs import APPID as SPIRAL_APPID, PLAN_APPID as PLAN_SPIRAL_APPID, spiral_data
    from .ramprun import APPID as RAMP_APPID, SectionRampRoute, read_ramps
    from .roof_elevations import recognize, LAYER as ROOF_LAYER, APPID as ROOF_APPID
    from .roof_detail import TILE_DEPTH
    from .rampcurved import CurvedRampRoute
    from .stair_slab_levels import resolve as resolve_stair
    from .level_zones import read_zones, read_overrides
    d=work.documents[work.root_path];model=d.modelspace()
    # Native readers need only .doc and units; use explicit source unit factor
    # for the optional unitless fallback on a private drawing object.
    source=SimpleNamespace(doc=d,path=work.root_path,name=row.name)
    if not d.units and options.unitless_m is not None:
        # Do not mutate even the in-memory source; native readers that require
        # explicit units are rejected below when appropriate.
        unitless=True
    else:unitless=False
    parts=[];issues=[];notes=[]
    chosen=set(options.elements)
    def attempt(kind,ident,fn):
        try:
            created=tuple(fn())
            parts.extend(replace(p,owner=str(ident)) for p in created)
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RuntimeError) as exc:
            issues.append(f'{KINDS[kind][1]} {ident}: {exc}')
    count=len(levels.setup.levels)
    height=levels.setup.levels[row.index].height_m if row.index<count else None
    rise=levels.rows[row.index+1].elevation-row.elevation if row.index+1<len(levels.rows) else None
    base=row.elevation
    holes=[];holes_ok=True;slabs=[]
    if chosen & {'slabs','stairs','roofs'}:
        try:holes=tuple(read_openings(source))
        except (ValueError,TypeError,KeyError,ArithmeticError) as exc:
            holes_ok=False;issues.append('Huecos de forjado: '+str(exc))
        for e in model.query('LWPOLYLINE POLYLINE'):
            if not e.has_xdata(SLAB_APPID) or not _visible(d,e,options):continue
            try:
                if unitless:raise ValueError('Forjado sin unidades nativas explícitas.')
                slabs.append((e.dxf.handle,slab_from_entity(source,e)))
            except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError) as exc:
                issues.append(f'Forjado {e.dxf.handle}: {exc}');holes_ok=False
    # Resolve relative zones by their native transformed footprints. XY stays
    # in the source coordinate frame; placement is used only for assignment.
    from .level_zones import Resolver,SpatialObject,scope_for,level_for
    local_zones=any(e.has_xdata('INGECAD_ARCH_LEVEL_ZONE') for e in model) or 'INGECAD_ARCH_LEVEL_OVERRIDES_V1' in d.rootdict
    resolver=None;matrix=None;project=None;scope=None
    zoned=local_zones or row.handle.upper() in levels.unsupported_scopes
    if not zoned and levels.zone_context is not None:
        project,zones=levels.zone_context
        if any(z.scope.key==row.handle.upper() for z in zones):
            scope=scope_for(document,row.handle)
            resolver=Resolver(document,scope,project=project,zones=zones,overrides=())
            matrix=document.doc.entitydb.get(row.handle).matrix44()
            if resolver.issue or resolver.conflict:zoned=True
    if zoned and chosen & {'pillars','slabs','stairs','ramps','roofs','railings','ceilings'}:
        issues.append('Zonas locales/excepciones no resueltas: los elementos distintos de muros y sus carpinterías quedan solo en referencia 2D.')
    def assignment(key,rings):
        if resolver is None:return base,height,None
        def transform(p):
            v=matrix.transform((*p,0.));return (v.x,v.y)
        a=resolver.resolve(SpatialObject(key,key,tuple(tuple(transform(p) for p in ring) for ring in rings)))
        if a.level_id is None:raise ValueError(_t('Asignación de nivel: ')+a.status)
        lev=level_for(project,a.level_id)
        return lev.elevation_m,lev.height_m if lev.kind!='roof' else None,lev.id
    def level_rise(z):
        return levels.rows[row.index+1].elevation-z if row.index+1<len(levels.rows) else None
    if 'pillars' in chosen and not zoned:
        for p in read_pillars(model):
            e=d.entitydb.get(p.key.split(':')[-1])
            if not _visible(d,e,options):continue
            def gen(p=p):
                # Circumscribed ring for conservative level classification.
                assign_ring=tuple((p.center[0]+p.radius/math.cos(math.pi/96)*math.cos(i*math.tau/96),p.center[1]+p.radius/math.cos(math.pi/96)*math.sin(i*math.tau/96)) for i in range(96)) if p.circular else p.points
                z,h,_=assignment(p.key,(assign_ring,))
                if h is None:raise ValueError('Altura libre no definida en cubierta.')
                ring=_circle(scaled((p.center,),factor)[0],p.radius*factor) if p.circular else scaled(p.points,factor)
                if soffit is not None:
                    yield soffit_prism('pillars',p.key,ring,z,z+h,soffit,curved=p.circular,material='concrete' if p.circular else '')
                else:
                    yield prism('pillars',p.key,ring,z,z+h,curved=p.circular,material='concrete' if p.circular else '')
            attempt('pillars',p.key,gen)
    if 'slabs' in chosen and not zoned and holes_ok:
        for ident,s in slabs:
            def gen(s=s,ident=ident):
                try:
                    z,_,_=assignment('slab:'+ident,(s.footprint,));pieces=((s,z,()),)
                except ValueError as exc:
                    if resolver is None or 'Cruza límites' not in str(exc):raise
                    from .managed_slab_split import split_slab
                    inverse=matrix.copy();inverse.inverse()
                    fallback=next(l.id for l in project.levels if l.reference==scope.reference)
                    regions=tuple((zone.level_id,zone.ring) for zone in resolver.zones)
                    pieces=tuple((slab,level_for(project,lid).elevation_m,extra) for lid,slab,extra in split_slab(s,regions,fallback,lambda p:tuple(inverse.transform((*p,0.)))[:2]))
                    notes.append(f'Forjado {ident}: {len(pieces)} piezas virtuales por zonas.')
                for j,(slab,z,extra) in enumerate(pieces):
                    for i,(top_ring,ring,lo,hi) in enumerate(slab_layers(slab,factor)):
                        top_ring,ring=scaled(top_ring,factor),scaled(ring,factor)
                        voids=_holes_for(ring,tuple(scaled(h,factor) for h in (*holes,*extra)))
                        low,high=heights(slab,factor,z,lo,hi)
                        name=f'{ident} pieza {j+1} banda {i+1}'
                        if top_ring!=ring:
                            # Chamfered edge: sloped face between outlines.
                            yield replace(_layered_prism('slabs',name,top_ring,ring,low,high,voids),
                                          top_material='pavement' if slab.grade.kind=='flat' else '')
                        else:
                            yield prism('slabs',name,ring,low,high,voids,curved=bool(slab.bulges),top_material='pavement' if slab.grade.kind=='flat' else '')
            attempt('slabs',ident,gen)
    if 'carpentry' in chosen:
        # Reuse the exact resolved wall shell and opening IDs; never insert a
        # frame in a wall that failed, or in a void not actually generated.
        scene=read_scene(d)
        for shell in wall_shells:
            owner=shell.id.split('@93-zone-')[0]
            for oid in shell.openings:
                op=scene.openings.get(oid)
                wall=next((w for w in scene.walls if w.wall_id==owner),None)
                if wall is None or op is None:continue
                if shell.id!=owner:
                    issues.append(f'Carpintería {oid}: muro dividido por zona; modelo de marco omitido.');continue
                attempt('carpentry',oid,lambda w=wall,o=op,s=shell:carpentry_parts(w,o,factor,s.base,s.height))
        notes.append('Carpinterías genéricas simplificadas: marcos metálicos, hojas de puerta de madera y vidrio en ventanas; sin herrajes ni detalles especiales de catálogo.')
    if 'railings' in chosen and not zoned:
        from .railings import read_railings
        for e in model.query('INSERT'):
            if not _visible(d,e,options):continue
            for rail in read_railings(model,entity=e):
                def gen(rail=rail,e=e):
                    xs=[p[0] for p in rail.points];ys=[p[1] for p in rail.points]
                    ring=((min(xs),min(ys)),(max(xs),min(ys)),(max(xs),max(ys)),(min(xs),max(ys)))
                    z,_,_=assignment('railing:'+e.dxf.handle,(ring,))
                    yield from railing_parts(rail,factor,z,e.dxf.handle)
                attempt('railings',e.dxf.handle,gen)
        notes.append(_t('Barandillas y vallados en 3D: postes, pasamanos y barrotes; cristal translúcido; peto con albardilla; listones; simple torsión con postes y malla como textura PNG transparente; barandillas de escalera, rampa y caracol con su tipo (barrotes o cristal) y pasamanos siguiendo la pendiente.'))
    if 'ceilings' in chosen and not zoned:
        from types import SimpleNamespace as _Namespace
        from .ceilings import read_ceilings, refresh_pillar_holes
        for e in model.query('INSERT'):
            if not _visible(d,e,options):continue
            found=[ceiling for _e,ceiling in read_ceilings(model,entity=e)]
            for ceiling in refresh_pillar_holes(_Namespace(doc=d),found):
                def gen(ceiling=ceiling,e=e):
                    z,h,_=assignment('ceiling:'+e.dxf.handle,(ceiling.points,))
                    if h is None:raise ValueError('Altura libre no definida en cubierta.')
                    top=z+ceiling.clear_height_m(h)
                    ring=scaled(ceiling.points,factor)
                    # Prism holes must be strictly interior; a stair hole
                    # flush with the outline exports as a full plate
                    # rather than dropping the ceiling.
                    holes=tuple(scaled(h,factor) for h in ceiling.holes or ()
                                if all(_contains(ring,q,1e-8,strict=True)
                                       for q in scaled(h,factor)))
                    yield prism('ceilings',e.dxf.handle,ring,top-0.02,top,holes=holes)
                attempt('ceilings',e.dxf.handle,gen)
        notes.append(_t('Falsos techos en 3D: placa de 2 cm a su altura libre.'))
    if not zoned and chosen & {'stairs','ramps'}:
        for e in model.query('INSERT'):
            if not _visible(d,e,options):continue
            b=d.blocks.get(e.dxf.name)
            if b is None:continue
            rec=b.block_record;ident=e.dxf.handle
            if 'stairs' in chosen and (rec.has_xdata(STAIR_APPID) or rec.has_xdata(PLAN_STAIR_APPID)):
                def gen(e=e,rec=rec):
                    plan=rec.has_xdata(PLAN_STAIR_APPID)
                    if plan:
                        stair,variant,_=plan_stair_data(e,rec)
                        if variant=='arrival':return
                        stairs=(stair,)
                    else:stairs=tuple(read_stairs(source,e))
                    for stair in stairs:
                        footprints=tuple(ring for ring,_,_ in panels(stair,0.,stair.rise_m or 1.))
                        z,_,_=assignment('stair:'+ident,footprints)
                        target=level_rise(z)
                        if stair.uses_slab_levels:
                            if not holes_ok:raise ValueError('Forjados no válidos para resolver el arranque.')
                            stair,z=resolve_stair(SimpleNamespace(name=row.name,slabs=tuple(s for _,s in slabs)),stair,factor,z,holes,floor_rise=target or 0.)
                        elif plan or stair.rise_m<=0:
                            if target is None:raise ValueError('No hay nivel superior para determinar el desnivel.')
                            stair=replace(stair,rise_m=target)
                        for i,(ring,top,bottom) in enumerate(panels(stair,z,stair.rise_m)):
                            yield panel('stairs',f'{ident} tramo {i+1}',scaled(ring,factor),bottom,top,step_material='pavement')
                        if 'railings' in chosen:
                            from .stair_railings import components,paths
                            from .handrails import WIDTH_M
                            if stair.railing_side!='none':
                                yield from component_parts(components(stair,factor,z,stair.rise_m),ident+' escalera',stair.railing_kind)
                            if stair.handrail_side!='none':
                                yield from handrail_parts(paths(stair,factor,z,stair.rise_m,side=stair.handrail_side,inset_m=1.5*WIDTH_M),stair.railing_height_m,ident+' escalera')
                        elif stair.railing_side!='none' or stair.handrail_side!='none':notes.append(f'Escalera {ident}: barandillas/pasamanos solo en referencia 2D.')
                attempt('stairs',ident,gen)
            if 'stairs' in chosen and (rec.has_xdata(SPIRAL_APPID) or rec.has_xdata(PLAN_SPIRAL_APPID)):
                def gen(e=e):
                    stair=spiral_data(d,e)
                    if stair.settings.variant!='start':return
                    rings=tuple(ring for _,ring in stair.tread_rings(facets=True))+(stair.post(),)
                    z,_,_=assignment('spiral:'+ident,rings)
                    target=level_rise(z)
                    if target is None:raise ValueError('Caracol sin nivel superior asignado.')
                    yield from spiral_parts(stair,factor,z,target,ident)
                    if stair.settings.railing_kind!='none':
                        if 'railings' in chosen:
                            from .spiral_railings import rail_components
                            yield from component_parts(rail_components(stair,factor,z,target),ident+' caracol',stair.settings.railing_kind)
                        else:notes.append(f'Caracol {ident}: barandilla solo en referencia 2D.')
                attempt('stairs',ident,gen)
            if 'ramps' in chosen and rec.has_xdata(RAMP_APPID):
                def gen(e=e):
                    for ramp in read_ramps(source,e,exclude_arrival=True):
                        route=isinstance(ramp,SectionRampRoute)
                        pieces=ramp.pieces if route else (ramp,)
                        start_z,_,_=assignment('ramp:'+ident,tuple(p.footprint for p in pieces))
                        nominal=ramp.rise_m
                        target=nominal
                        if ramp.linked and nominal:
                            if nominal>0 and level_rise(start_z) is not None:target=level_rise(start_z)
                            elif nominal<0 and row.index>0:target=levels.rows[row.index-1].elevation-start_z
                        z=start_z
                        for i,piece in enumerate(pieces):
                            delta=piece.rise_m
                            if isinstance(ramp,CurvedRampRoute):
                                if i in ramp.straight_indices:
                                    j=ramp.straight_indices.index(i)
                                    delta+=(target-nominal)*ramp.inclined_lengths_m[j]/sum(ramp.inclined_lengths_m)
                            elif nominal:delta*=target/nominal
                            Z=z+delta
                            ring=scaled(piece.footprint,factor)
                            axis=scaled(piece.axis,factor)
                            tops=replace(piece,rise_m=delta).top_heights(z,ring,factor)
                            bottoms=tuple(v-piece.thickness_m for v in tops)
                            yield panel('ramps',f'{ident} tramo {i+1}',ring,bottoms,tops,curved=piece.grade_percent is not None,step_material='pavement')
                            if 'railings' in chosen and (piece.railing_side!='none' or piece.handrail_side!='none'):
                                scaled_piece=replace(piece,rise_m=delta)
                                if piece.railing_side!='none':
                                    from .section_ramps import ramp_rails
                                    yield from component_parts(ramp_rails(scaled_piece,ring,z,axis=axis),f'{ident} rampa {i+1}',piece.railing_kind)
                                if piece.handrail_side!='none':
                                    from .handrails import ramp_paths
                                    yield from handrail_parts(ramp_paths(scaled_piece,ring,z,axis=axis),piece.railing_height_m,f'{ident} rampa {i+1}')
                            z=Z
                        if abs(z-start_z-target)>1e-5:raise ValueError('La rampa no alcanza la cota de destino.')
                        if 'railings' not in chosen and any(p.railing_side!='none' or p.handrail_side!='none' for p in pieces):notes.append(f'Rampa {ident}: barandillas/pasamanos solo en referencia 2D.')
                attempt('ramps',ident,gen)
    if 'roofs' in chosen and not zoned:
        if ROOF_LAYER in d.layers and not options.include_nonplot and not d.layers.get(ROOF_LAYER).dxf.get('plot',1):
            roofs=()
        else:roofs=tuple(recognize(model,identify=True))
        for i,roof in enumerate(roofs,1):
            def gen(roof=roof,i=i):
                g=roof.geometry
                depth=levels.setup.levels[row.index].slab_m if row.index<count else levels.setup.roof_slab_m
                depth=depth or 0.
                key='roof:'+min(str(e.dxf.handle) for e in roof.outline) if roof.outline else 'legacy-roof:'+str(i)
                start_z,local_height,_=assignment(key,(getattr(g,'eaves',g.points),))
                datum=start_z+roof.level_offset_m
                if roof.level_mode=='ceiling':
                    if local_height is None:raise ValueError('Cubierta de techo sin altura libre.')
                    depth=roof.inclined_slab_m or (levels.setup.levels[row.index+1].slab_m if row.index+1<count else levels.setup.roof_slab_m) or depth
                    datum=start_z+local_height+depth+roof.level_offset_m
                if roof.peto is not None:
                    ring=scaled(g.points,factor)
                    if not holes_ok:raise ValueError('Tablero sin huecos comprobados.')
                    voids=_holes_for(ring,tuple(scaled(h,factor) for h in dict.fromkeys((*g.holes,*holes))))
                    # Do not suppress a roof deck just because a different
                    # slab exists somewhere on this level.
                    from .level_zones import intersection_area
                    overlaps=[]
                    if 'slabs' in chosen:
                        for sid,slab in slabs:
                            overlap=intersection_area(ring,scaled(slab.footprint,factor))
                            if overlap>1e-8:overlaps.append((sid,overlap))
                    if overlaps:
                        if any(math.isclose(a,abs(area2(ring))*.5,rel_tol=1e-7,abs_tol=1e-8) for _,a in overlaps):
                            notes.append(f'Cubierta {i}: tablero no duplicado; usa el forjado explícito que cubre su huella.')
                        else:issues.append(f'Cubierta {i}: tablero omitido por solape parcial con forjados; revisar en 3D.')
                    elif depth>=MIN_EDGE:yield prism('roofs',f'{i} tablero',ring,datum-depth,datum,voids,top_material='pavement')
                    else:notes.append(f'Cubierta {i}: sin espesor de tablero definido.')
                    if roof.peto*factor>=MIN_EDGE:
                        for j,(outer,inner) in enumerate(g.parapets):
                            yield prism('roofs',f'{i} peto {j+1}',scaled(outer,factor),datum,datum+roof.peto*factor,(scaled(inner,factor),))
                    return
                if not g.faces:raise ValueError('Cubierta sin faldones reconocidos.')
                if not holes_ok and roof.openings is None:raise ValueError('Huecos de cubierta no comprobados.')
                voids=tuple(dict.fromkeys((*g.holes,*(holes if roof.openings is None else ()))))
                allholes=tuple(scaled(h,factor) for h in voids)
                # A roof on a flat slab has no inclined thickness: its
                # supporting horizontal slab must be exported too, or
                # IngeTrazo shows only the floating tile slopes.
                structure_done=False;finish_rings=None
                if not roof.inclined_slab_m and getattr(g,'mixed',None) is None:
                    try:
                        yield from _flat_support_parts(roof,i,factor,datum,depth,voids,slabs,chosen,notes,issues)
                    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as exc:
                        issues.append(f'Cubierta {i}: forjado plano omitido: {exc}')
                elif roof.inclined_edge_profiles:
                    try:
                        yield from _inclined_profile_parts(roof,i,factor,datum,voids)
                        structure_done=True
                        if getattr(g,'mixed',None) is None and not voids:
                            from .inclined_slab_edges import upper_rings
                            finish_rings=upper_rings(roof,factor,holes=voids)
                        notes.append(f'Cubierta {i}: remates de canto del forjado inclinado incluidos.')
                    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as exc:
                        issues.append(f'Cubierta {i}: remate de canto inclinado simplificado: {exc}')
                if roof.openings and roof.inclined_slab_m:
                    notes.append(f'Cubierta {i}: hueco de cubierta sin remate especial de canto.')
                outer=scaled(g.eaves,factor)
                # Verify holes on the footprint; per-face clipping handles
                # cutouts crossing the ridge without filling them.
                inside=_holes_for(outer,allholes)
                usable=_triangles(outer,inside) if inside else ()
                for j,f in enumerate(g.faces,1):
                    ring=scaled(finish_rings[j-1] if finish_rings else f.points,factor)
                    def z(p,f=f):return datum+factor*g.face_height(f,(p[0]/factor,p[1]/factor))
                    if not inside:
                        cells=(ring,)
                    else:
                        cells=tuple(c for a in _triangles(ring,()) for b in usable if (c:=_convex_clip(a,b)))
                    if not cells:continue
                    for k,cell in enumerate(cells,1):
                        if roof.inclined_slab_m and not structure_done:
                            yield prism('roofs',f'{i} faldón {j}.{k} estructura',cell,lambda p:z(p)-roof.inclined_slab_m,z)
                        yield prism('roofs',f'{i} faldón {j}.{k} acabado',cell,z,lambda p:z(p)+TILE_DEPTH,top_material='roof_tiles')
                notes.append(f'Cubierta {i}: faldones por piezas, espesor vertical; sin palomeros ni remates de encuentros; acabado con textura de tejas.')
            attempt('roofs',str(i),gen)
        if not roofs and any(e.has_xdata(ROOF_APPID) for e in model):issues.append('Hay datos de cubierta que el lector nativo no ha reconocido.')
    if any(p!=work.root_path for p in work.documents):notes.append('Los elementos 3D de referencias anidadas no se generan; se conserva su referencia 2D.')
    return parts,issues,notes


def _triangles(ring,holes):
    ring=_ring(ring);holes=tuple(_ring(h) for h in holes)
    out=[]
    for tri in mapbox_earcut_2d(ring,holes):
        t=tuple(tuple(p) for p in tri)
        if area2(t)<0:t=tuple(reversed(t))
        if area2(t)>1e-12:out.append(t)
    expected=abs(area2(ring))-sum(abs(area2(h)) for h in holes)
    if not math.isclose(sum(area2(t) for t in out),expected,rel_tol=1e-8,abs_tol=1e-10):raise ValueError('Triangulación de faldones no conserva el área.')
    return tuple(out)


def _convex_clip(subject,clip):
    # Sutherland-Hodgman: both triangle meshes are CCW.  Clipping is local
    # and preserves the actual roof planes; tiny degenerate cells are rejected.
    pts=subject
    for a,b in zip(clip,clip[1:]+clip[:1]):
        def side(p):return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
        out=[]
        if not pts:return ()
        p=pts[-1];sp=side(p)
        for q in pts:
            sq=side(q)
            if (sp>=-1e-11)!=(sq>=-1e-11):
                t=sp/(sp-sq);out.append(tuple(x+(y-x)*t for x,y in zip(p,q)))
            if sq>=-1e-11:out.append(q)
            p,sp=q,sq
        pts=tuple(out)
    clean=[]
    for p in pts:
        if not clean or math.dist(clean[-1],p)>1e-9:clean.append(p)
    if len(clean)>2 and math.dist(clean[0],clean[-1])<1e-9:clean.pop()
    if len(clean)<3 or abs(area2(tuple(clean)))<1e-10:return ()
    return tuple(clean)
