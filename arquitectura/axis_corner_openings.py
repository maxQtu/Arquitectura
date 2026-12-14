# SPDX-License-Identifier: GPL-3.0-or-later
"""Two-axis corner carpentry: persistent ownership and disposable projection.

Supports single endpoint-to-endpoint L junctions on the same layer, including
oblique angles with enough physical clearance for the two opening arms.
A failed edit never leaves a partial opening in the scene.
"""
from __future__ import annotations
from dataclasses import dataclass
import math

from .axis_walls import AxisWall
from .carpentry_catalog import is_corner


@dataclass(frozen=True)
class CornerOpening:
    opening_id: str
    wall_a: str
    wall_b: str
    width_a: float
    width_b: float
    catalog_command: str
    a_start: bool
    b_start: bool
    frame_side: int = 1  # 1=interior, 0=centred, -1=exterior

    def __post_init__(self):
        if not is_corner(self.catalog_command):
            raise ValueError('Tipo de carpinteria de esquina desconocido')
        if self.wall_a == self.wall_b or not self.wall_a or not self.wall_b:
            raise ValueError('La esquina debe enlazar dos ejes diferentes')
        if not all(math.isfinite(x) and x > 0 for x in (self.width_a,self.width_b)):
            raise ValueError('Anchuras de esquina invalidas')
        if isinstance(self.frame_side,bool) or self.frame_side not in (-1,0,1):
            raise ValueError('La posicion del marco debe ser interior, centro o exterior')


def _unit_arm(wall, at_start):
    vertex=wall.start if at_start else wall.end
    far=wall.end if at_start else wall.start
    length=math.dist(vertex,far)
    if length <= 0:
        raise ValueError('Eje de esquina de longitud nula')
    return vertex, ((far[0]-vertex[0])/length,(far[1]-vertex[1])/length), length


def _angle_data(va,vb,a,b):
    cosine=va[0]*vb[0]+va[1]*vb[1]
    cross=va[0]*vb[1]-va[1]*vb[0]
    sine=abs(cross)
    if sine < .20:
        raise ValueError('Esquina casi alineada o demasiado aguda para carpinteria de dos brazos')
    handed=1 if cross>0 else -1
    na=(-handed*va[1], handed*va[0])
    nb=(handed*vb[1],-handed*vb[0])
    return sine,cosine,na,nb


def geometry(scene, corner):
    a,b=scene.get(corner.wall_a),scene.get(corner.wall_b)
    if not isinstance(a,AxisWall) or not isinstance(b,AxisWall):
        raise ValueError('Carpinterias de esquina: solo muros rectos')
    if a.layer != b.layer:
        raise ValueError('La carpinteria de esquina necesita dos muros de la misma capa')
    pa,va,la=_unit_arm(a,corner.a_start)
    pb,vb,lb=_unit_arm(b,corner.b_start)
    if math.dist(pa,pb) > scene.tolerance * 10:
        raise ValueError('Los ejes de la carpinteria de esquina deben compartir extremo')
    sine,cosine,_,_=_angle_data(va,vb,a,b)
    # The inner offset faces intersect farther from the joint at acute
    # angles. A jamb before that intersection would invert/overlap frames.
    inner_a=(b.thickness/2 + a.thickness/2*cosine)/sine
    inner_b=(a.thickness/2 + b.thickness/2*cosine)/sine
    if (corner.width_a <= inner_a + max(.07,scene.tolerance*20) or
            corner.width_b <= inner_b + max(.07,scene.tolerance*20)):
        raise ValueError('Las anchuras no dejan espacio para el marco de esta esquina oblicua')
    if corner.width_a >= la-max(a.thickness,scene.tolerance*10) or corner.width_b >= lb-max(b.thickness,scene.tolerance*10):
        raise ValueError('Las hojas de esquina no caben en los tramos')
    return pa,va,vb,a,b


def detect_pair(scene, point):
    from .axis_walls import CurvedAxisWall
    pairs=[]
    walls=[w for w in scene.walls if not isinstance(w,CurvedAxisWall)]
    for i,a in enumerate(walls):
        for b in walls[i+1:]:
            if a.layer!=b.layer:
                continue
            for ia,pa in ((True,a.start),(False,a.end)):
                for ib,pb in ((True,b.start),(False,b.end)):
                    if math.dist(pa,pb)>scene.tolerance*10:continue
                    _,va,_=_unit_arm(a,ia)
                    _,vb,_=_unit_arm(b,ib)
                    try:
                        sine,cosine,_,_=_angle_data(va,vb,a,b)
                    except ValueError:
                        continue
                    # Accept picks on either face near the joint, including
                    # the inner mitre of oblique Ls.
                    inner_a=(b.thickness/2 + a.thickness/2*cosine)/sine
                    inner_b=(a.thickness/2 + b.thickness/2*cosine)/sine
                    handed=1 if va[0]*vb[1]-va[1]*vb[0]>0 else -1
                    na=(-handed*va[1],handed*va[0])
                    inside=(pa[0]+inner_a*va[0]+na[0]*a.thickness/2,
                            pa[1]+inner_a*va[1]+na[1]*a.thickness/2)
                    distance=min(math.dist(pa,point),math.dist(inside,point))
                    if distance>max(a.thickness,b.thickness)*2.0:
                        continue
                    pairs.append((distance,a.wall_id,b.wall_id,ia,ib))
    if not pairs:
        raise ValueError('Selecciona una esquina L de dos muros inteligentes rectos')
    pairs.sort()
    first=pairs[0]
    # Two adjacent L joints in a three-wall chain may both lie inside the
    # original thickness-based hit radius. Prefer the actual nearer joint.
    # A true three-way joint at ONE vertex must remain ambiguous.
    if len(pairs)>1 and pairs[1][0]-first[0]<=max(scene.tolerance*20,1e-6):
        raise ValueError('Seleccion ambigua: acerca el cursor a la esquina deseada')
    _,wa,wb,ia,ib=first
    return wa,wb,ia,ib


def corner_face_from_cursor(scene,wall_a,wall_b,a_start,b_start,point):
    """Pick interior/exterior by pointing into/away from the L's wedge.

    This is invariant under reversing axis directions and mirroring the L.
    Avoid silently choosing a face when the mouse is on the bisector datum.
    """
    a,b=scene.get(wall_a),scene.get(wall_b)
    vertex,va,_=_unit_arm(a,a_start)
    other,vb,_=_unit_arm(b,b_start)
    if math.dist(vertex,other)>scene.tolerance*10:
        raise ValueError('Los muros no comparten esquina')
    _,_,na,nb=_angle_data(va,vb,a,b)
    dx,dy=point[0]-vertex[0],point[1]-vertex[1]
    signed=dx*(na[0]+nb[0])+dy*(na[1]+nb[1])
    if abs(signed)<max(scene.tolerance*2,1e-8):
        raise ValueError('Mueve el raton a un lado de la esquina para elegir la cara')
    return 1 if signed>0 else -1

def _cut_segment(a,b,vertex,axis,normal,width,half,eps,behind=None):
    """Clip the interval within the open arm's rectangular footprint."""
    def local(p):
        q=(p[0]-vertex[0],p[1]-vertex[1])
        return q[0]*axis[0]+q[1]*axis[1],q[0]*normal[0]+q[1]*normal[1]
    u0,v0=local(a);u1,v1=local(b)
    lo,hi=0.,1.
    if behind is None:
        behind=2*half+2*eps
    for x0,x1,mn,mx in ((u0,u1,-behind,width),(v0,v1,-half-2*eps,half+2*eps)):
        dx=x1-x0
        if abs(dx)<1e-12:
            if x0 < mn-eps or x0 > mx+eps:return [(a,b)]
            continue
        t0,t1=(mn-x0)/dx,(mx-x0)/dx
        lo=max(lo,min(t0,t1));hi=min(hi,max(t0,t1))
        if lo >= hi-eps:return [(a,b)]
    keep=[]
    for t0,t1 in ((0.,lo),(hi,1.)):
        if t1-t0>eps:
            def pt(t):return (a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t)
            keep.append((pt(t0),pt(t1)))
    return keep


def cut_projection(segments, scene, corner):
    vertex,va,vb,a,b=geometry(scene,corner)
    # Apply both arms to the union-boundary, not the authoritative axes.
    sine,_,_,_=_angle_data(va,vb,a,b)
    for wall,vec,width in ((a,va,corner.width_a),(b,vb,corner.width_b)):
        n=(-vec[1],vec[0]);out=[]
        # The outer mitre can lie behind the axis vertex for acute angles.
        # Preserve the 90-degree clip exactly; expand only for oblique Ls.
        other=b if wall is a else a
        behind=(None if abs(va[0]*vb[0]+va[1]*vb[1])<1e-9 else
                (wall.thickness+other.thickness)/sine+2*scene.tolerance)
        for p,q,owner in segments:
            # The mitre lines of the L may be owned by either arm.
            for x,y in _cut_segment(p,q,vertex,vec,n,width,wall.thickness/2,scene.tolerance,behind):
                out.append((x,y,owner))
        segments=out
    for wall,vec,width in ((a,va,corner.width_a),(b,vb,corner.width_b)):
        n=(-vec[1],vec[0]);h=wall.thickness/2
        def at(s):return (vertex[0]+vec[0]*width+n[0]*s,vertex[1]+vec[1]*width+n[1]*s)
        segments.append((at(-h),at(h),wall.wall_id))
    return segments


def symbol_strokes(scene,corner):
    """Regenerate the old L symbols between the actual offset-face mitres.

    Template U increases along A and negative U lies outside wall B;
    template V increases along B and negative V lies outside wall A.
    For non-90-degree angles cross-profile distances are measured NORMAL
    to their own wall rather than being accidentally scaled by the angle.
    """
    from .corner_symbols import CORNER_SYMBOLS
    vertex,va,vb,a,b=geometry(scene,corner)
    sine,cosine,na,nb=_angle_data(va,vb,a,b)
    half_a,half_b=a.thickness/2,b.thickness/2
    along_a=(half_b + half_a*cosine)/sine
    along_b=(half_a + half_b*cosine)/sine
    inner=(vertex[0]+va[0]*along_a+na[0]*half_a,
           vertex[1]+va[1]*along_a+na[1]*half_a)
    outer=(2*vertex[0]-inner[0],2*vertex[1]-inner[1])
    variant=('fixed_sliding' if corner.catalog_command.endswith('MIXED') else
             'sliding_sliding' if corner.catalog_command.endswith('SLIDING') else 'fixed_fixed')
    # Place the *frame*, not the masonry, on the chosen pair of faces.
    # In the original 90-degree symbol the profile extends outwards from
    # its zero-line by 4 cm (fixed) or 7 cm (sliding).  Both parallel
    # offsets must intersect at ONE shared corner for oblique angles.
    frame_depth=.04 if variant=='fixed_fixed' else .07
    def offset_intersection(offset_a,offset_b):
        run=(offset_b+offset_a*cosine)/sine
        return (vertex[0]+va[0]*run+na[0]*offset_a,
                vertex[1]+va[1]*run+na[1]*offset_a)
    if corner.frame_side==1:
        base_offset_a,base_offset_b=half_a,half_b
        anchor=inner
        far=outer
    else:
        if corner.frame_side==0:
            base_offset_a=base_offset_b=frame_depth/2
        else:
            base_offset_a=-half_a+frame_depth
            base_offset_b=-half_b+frame_depth
        anchor=offset_intersection(base_offset_a,base_offset_b)
        far=offset_intersection(base_offset_a-a.thickness,base_offset_b-b.thickness)
    reach_a=corner.width_a-((anchor[0]-vertex[0])*va[0]+(anchor[1]-vertex[1])*va[1])
    reach_b=corner.width_b-((anchor[0]-vertex[0])*vb[0]+(anchor[1]-vertex[1])*vb[1])

    def section(raw, thick):
        # -0.30 is the historical outer face (30-cm reference wall);
        # all nearer negative values are native frame/leaf dimensions.
        if abs(raw)<.001:return 0.0
        if abs(raw+.3)<.001:return -thick
        return raw

    def distance(raw,reach):
        if abs(raw)<.001:return 0.0
        if abs(raw-1.2)<.001:return reach
        return raw*reach/1.2

    def pt(u,v):
        if u>=-.001 and v<=.001:  # profile on A, transverse to A
            along=distance(u,reach_a)
            outside=section(v,a.thickness)
            return (anchor[0]+va[0]*along+na[0]*outside,
                    anchor[1]+va[1]*along+na[1]*outside)
        if u<=.001 and v>=-.001:  # profile on B, transverse to B
            along=distance(v,reach_b)
            outside=section(u,b.thickness)
            return (anchor[0]+vb[0]*along+nb[0]*outside,
                    anchor[1]+vb[1]*along+nb[1]*outside)
        # Only small frame-joint segments have both local coordinates
        # negative. Bilinear mitre correction joins the perpendicular
        # profile boundaries exactly to the outer masonry-face mitre.
        negative_u=section(u,b.thickness)
        negative_v=section(v,a.thickness)
        correction=(far[0]-anchor[0]+b.thickness*nb[0]+a.thickness*na[0],
                    far[1]-anchor[1]+b.thickness*nb[1]+a.thickness*na[1])
        blend=(negative_u*negative_v)/(a.thickness*b.thickness)
        return (anchor[0]+nb[0]*negative_u+na[0]*negative_v+blend*correction[0],
                anchor[1]+nb[1]*negative_u+na[1]*negative_v+blend*correction[1])

    def outside_jamb(vector,width):
        along=width-((outer[0]-vertex[0])*vector[0]+(outer[1]-vertex[1])*vector[1])
        return (outer[0]+vector[0]*along,outer[1]+vector[1]*along)

    floor=corner.catalog_command.startswith('ARCHFLOOR')
    lines=[];seen=set()
    def append_segment(p,q,style=None):
        if math.dist(p,q)<=scene.tolerance:
            return
        key=(tuple(sorted((tuple(round(x,7) for x in p),tuple(round(x,7) for x in q)))),
             None if style is None else style.get('linetype'))
        if key not in seen:
            seen.add(key)
            lines.append((p,q,corner.wall_a,corner.opening_id,style))

    def old_outer_sill(u0,v0,u1,v1):
        eps=.002
        horizontal=(abs(v0+.3)<eps and abs(v1+.3)<eps and
                    min(u0,u1)>-eps and max(u0,u1)>1.19)
        vertical=(abs(u0+.3)<eps and abs(u1+.3)<eps and
                  min(v0,v1)>-eps and max(v0,v1)>1.19)
        return horizontal or vertical

    def old_outer_mitre_connector(u0,v0,u1,v1):
        # The two short edges of the original 30-cm exterior mitre are
        # likewise replaced by the common-angle outside sill. They match
        # that sill at 90 degrees, but leave conspicuous forked strokes
        # at oblique angles unless removed.
        eps=.002
        return (abs(u0+.3)<eps and abs(v0+.3)<eps and
                ((abs(u1+.3)<eps and abs(v1)<eps) or
                 (abs(v1+.3)<eps and abs(u1)<eps))) or (                abs(u1+.3)<eps and abs(v1+.3)<eps and
                ((abs(u0+.3)<eps and abs(v0)<eps) or
                 (abs(v0+.3)<eps and abs(u0)<eps)))

    def old_corner_stub(u0,v0,u1,v1):
        # The historical 90-degree template includes tiny returns from the
        # origin onto each profile.  In an oblique L these turn into two
        # misaligned diagonal whiskers, especially conspicuous on ventanals.
        eps=.002
        def zero(u,v):return abs(u)<eps and abs(v)<eps
        def negative_axis(u,v):
            return (-.12<u< -eps and abs(v)<eps) or (-.12<v< -eps and abs(u)<eps)
        return (zero(u0,v0) and negative_axis(u1,v1)) or (zero(u1,v1) and negative_axis(u0,v0))

    def corrected_profile_endpoint(u,v,other_u,other_v):
        if abs(cosine)<=1e-5:
            return pt(u,v)
        # The 90-degree symbol extends its longitudinal profiles to a
        # rectangular origin. At an oblique joint each profile must instead
        # finish at the INTERSECTION of its physical offset lines, keeping
        # the profile exactly parallel to its host axis (no bent whiskers).
        if (abs(v-other_v)<.002 and v<=.002 and
                other_u>.4 and u<.002):
            level=section(v,a.thickness)
            return offset_intersection(base_offset_a+level,
                                       base_offset_b+section(v,b.thickness))
        if (abs(u-other_u)<.002 and u<=.002 and
                other_v>.4 and v<.002):
            level=section(u,b.thickness)
            return offset_intersection(base_offset_a+section(u,a.thickness),
                                       base_offset_b+level)
        return pt(u,v)

    for u0,v0,u1,v1 in CORNER_SYMBOLS[(floor,variant)]:
        if not floor and (old_outer_sill(u0,v0,u1,v1) or
                          old_outer_mitre_connector(u0,v0,u1,v1)):
            continue
        if abs(cosine)>1e-5 and old_corner_stub(u0,v0,u1,v1):
            continue
        append_segment(corrected_profile_endpoint(u0,v0,u1,v1),
                       corrected_profile_endpoint(u1,v1,u0,v0))
    # Both windows and their floor-height equivalents use the very same
    # exterior two-arm sill. The only difference is its DXF line style.
    # Neither underlying wall outline nor persistent axes are changed.
    for vec,width in ((va,corner.width_a),(vb,corner.width_b)):
        style=({'linetype':'ARQ-APERTURA',
                'ltscale':max(width-.10,.05)} if floor else None)
        append_segment(outer,outside_jamb(vec,width),style)
    return lines


def symbol_segments(scene,corner):
    """Existing 4-tuple interface for scene preview/legacy tests."""
    return [(p,q,owner,op_id) for p,q,owner,op_id,_ in symbol_strokes(scene,corner)]
