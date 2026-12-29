# SPDX-License-Identifier: GPL-3.0-or-later
"""Orthographic exterior linework from the architectural XREF geometry."""
from contextlib import contextmanager
from dataclasses import dataclass
import math

from .annotations import text_height, unit_factor
from .axis_walls import AxisWall, _corner_miter_polygons
from .elevation_carpentry import Library, door_mirrored
from .carpentry_models import DOORS, VANO_STYLE, apertures, side_window
from .elevations import _opening_levels
from .facade_elevations import _wall_openings
from .intelligent_stairs import face as depth_plane, positive_range
from .roof_openings import cuts, roof_net_segments
from .roofs import _contains
from .sections import AddSection, LAYERS, edges, intersect, merge, subtract, source_extra
from .section_visibility import railing_components
from .special_walls import shunt_levels

LAYER = 'ARQ-ISOMETRIAS'
ORIENTATIONS = ('NE', 'NO', 'SO', 'SE')
EPS = 1e-7
DIRECTIONS = {'NE':(1,1), 'NO':(-1,1), 'SO':(-1,-1), 'SE':(1,-1)}


@dataclass(frozen=True)
class Isometric:
    lines: tuple
    label: str
    label_point: tuple
    stair_notes: tuple = ()
    warnings: tuple = ()


class AddIsometric(AddSection):
    name = 'Crear vista isométrica'
    touches_blocks = False
    title_prefix = 'ISOMÉTRICA '
    layer_styles = {**LAYERS, LAYER:(153,25)}


def projector(orientation, angle=0.):
    """All three world axes have the same projected scale."""
    x,y = DIRECTIONS[orientation]
    azimuth = math.atan2(y,x)+math.radians(angle)
    c,s = math.cos(azimuth),math.sin(azimuth)

    def project(point):
        x,y,z = point
        forward = c*x+s*y
        return -s*x+c*y, (2**.5*forward+z)/math.sqrt(3.), (2**.5*z-forward)/math.sqrt(3.)
    return project


def _bounds(points):
    xs,ys = zip(*points)
    return min(xs),max(xs),min(ys),max(ys)


def _lerp(a,b,t):
    return tuple(x+(y-x)*t for x,y in zip(a,b))


def _overlap(a,b):
    return a[0]<=b[1]+EPS and b[0]<=a[1]+EPS and a[2]<=b[3]+EPS and b[2]<=a[3]+EPS


class _Drawing:
    def __init__(self,project):
        self.project = project
        self.lines = {}
        self.masks = []
        self.capture_contacts=False
        self._peto_surface=False
        self._peto_owner=None
        self.peto_owners=[]
        self.contact_faces=[]
        self.peto_faces=[]
        self.flush_masks=[]
        self.contact_creases=[]
        self.masonry_faces=[]
        self.graphic_details=None
        self.accessory_roles=None
        self._accessory_role=None
        self._detail_active=False

    def line(self,a,b,*,joint=False):
        p,q = self.project(a),self.project(b)
        if math.dist(p[::2],q[::2])>EPS:
            key = tuple(sorted(tuple(round(v,7) for v in t) for t in (p,q)))
            previous = self.lines.get(key)
            self.lines[key] = (p,q,joint and (previous is None or previous[2]))
            if self.accessory_roles is not None and self._accessory_role is not None:
                self.accessory_roles.setdefault(key,self._accessory_role)
            if self.graphic_details is not None:
                if self._detail_active and (previous is None or key in self.graphic_details):self.graphic_details.add(key)
                else:self.graphic_details.discard(key)

    def detail_line(self,a,b):
        previous=self._detail_active;self._detail_active=True
        try:self.line(a,b)
        finally:self._detail_active=previous

    @contextmanager
    def accessory(self,role):
        previous=self._accessory_role
        self._accessory_role=role
        try:
            yield
        finally:
            self._accessory_role=previous

    def contact_crease(self,a,b):
        """An exterior mixed wall/peto fold proved by the plan solid union.

        Only seam suppression may be bypassed, never opaque depth masks.
        Keep depth coordinates so a different rear edge cannot be rescued.
        """
        p,q=self.project(a),self.project(b)
        if math.dist(p[::2],q[::2])>EPS:
            self.contact_creases.append((p,q))
            self.line(a,b)

    def shell(self,ring,*,joint=False):
        for a,b in edges(ring):
            self.line(a,b,joint=joint)

    def surface(self,ring,holes=(),*,outline=False,structural=False,flush=False,masonry=None):
        if self.capture_contacts and masonry:
            self.masonry_faces.append((ring,holes,masonry))
        if self.capture_contacts:
            (self.peto_faces if self._peto_surface else self.contact_faces).append((tuple(ring),tuple(holes)))
            if self._peto_surface:self.peto_owners.append(self._peto_owner)
        if outline:
            self.shell(ring,joint=structural)
            for hole in holes:
                self.shell(hole)
        projected = tuple(map(self.project,ring))
        plane = depth_plane(projected)
        if plane is not None:
            outer,origin,depth,gradient,bb = plane
            voids = tuple(tuple(self.project(p)[::2] for p in hole) for hole in holes)
            mask=(outer,origin,depth,gradient,bb,voids,
                  max(v[1] for v in projected),structural)
            self.masks.append(mask)
            if flush and structural:self.flush_masks.append(mask)

    @staticmethod
    def _inside(point, ring, holes):
        return (_contains(ring,point,EPS) and
                not any(_contains(h,point,EPS,strict=True) for h in holes))

    def _joint_intervals(self,a,b,borders):
        """Find common boundaries with material on opposite sides in one plane."""
        if not borders:
            return []
        dx,dy = b[0]-a[0],b[1]-a[1]
        scale = 16*EPS/math.hypot(dx,dy)
        normal = (-dy*scale,dx*scale)
        uv = ((a[0]+normal[0],a[1]+normal[1]),(b[0]+normal[0],b[1]+normal[1]))
        pq = ((a[0]-normal[0],a[1]-normal[1]),(b[0]-normal[0],b[1]-normal[1]))
        planes = {}
        for ring,gradient,holes in borders:
            key = tuple(round(k,6) for k in gradient)
            # Use the unshifted stations so adjoining runs still share their
            # true ends, even when a witness point is offset from a corner.
            stations = cuts(a,b,(ring,*holes),EPS)
            for l,r in zip(stations,stations[1:]):
                mid=(l+r)/2
                sides=(self._inside(_lerp(*uv,mid),ring,holes),
                       self._inside(_lerp(*pq,mid),ring,holes))
                if any(sides):
                    side = 2 if all(sides) else int(sides[1])
                    planes.setdefault(key,([],[],[]))[side].append((l,r))
        result = []
        for left,right,overlap in planes.values():
            result.extend(intersect(left,right))
            result.extend(intersect(merge(left+right),overlap))
        return result

    def visible(self,*,apply_flush=True,detail_out=None,accessory_out=None):
        from .flush_junctions import MASONRY_ALIGNMENT_M,seams,near_masonry_seams,intervals as flush_intervals
        flush=seams(self) if apply_flush and self.flush_masks else ()
        near=near_masonry_seams(self) if apply_flush else ()
        unique = {}
        for source_key,(p,q,joint) in self.lines.items():
            a,b = p[::2],q[::2]
            bounds = _bounds((a,b))
            covered = []
            borders = []
            dy = q[1]-p[1]
            for ring,origin,depth,gradient,bb,holes,nearest,structural in self.masks:
                if nearest<min(p[1],q[1])-EPS or not _overlap(bounds,bb):
                    continue
                def delta(pt,d):
                    return depth+sum((v-o)*k for v,o,k in zip(pt,origin,gradient))-d-EPS
                value = delta(a,p[1])
                slope = sum((v-u)*k for u,v,k in zip(a,b,gradient))-dy
                if joint and structural and max(abs(value+EPS),abs(value+slope+EPS))<=4*EPS:
                    borders.append((ring,gradient,holes))
                    continue
                nearer = positive_range(0.,1.,value,slope)
                if not nearer:
                    continue
                stations = cuts(a,b,(ring,*holes),EPS)
                for l,r in zip(stations,stations[1:]):
                    mid = _lerp(a,b,(l+r)/2)
                    # The opaque boundary also hides lines strictly behind it.
                    if self._inside(mid,ring,holes):
                        covered.append((max(nearer[0][0],l),min(nearer[0][1],r)))
            joints=self._joint_intervals(a,b,borders)
            if flush:joints.extend(flush_intervals(p,q,flush,spatial=True))
            if joints and self.contact_creases:
                joints=subtract(joints,flush_intervals(p,q,self.contact_creases,spatial=True))
            if near:
                joints.extend(flush_intervals(p,q,near,spatial=True,eps=MASONRY_ALIGNMENT_M,
                                              depth_eps=MASONRY_ALIGNMENT_M))
            covered.extend(joints)
            for l,r in subtract([(0.,1.)],covered):
                start,end = _lerp(a,b,l),_lerp(a,b,r)
                if math.dist(start,end)>EPS:
                    key = tuple(sorted(tuple(round(v,7) for v in pt) for pt in (start,end)))
                    if detail_out is not None:
                        if source_key in self.graphic_details and (key not in unique or key in detail_out):detail_out.add(key)
                        else:detail_out.discard(key)
                    if accessory_out is not None and (role:=self.accessory_roles.get(source_key)):
                        accessory_out.setdefault(key,role)
                    unique.setdefault(key,(start,end))
        return tuple(unique.values())


class _GroundDrawing(_Drawing):
    """Clip the model in world Z before the isometric depth projection."""

    def __init__(self,project,ground):
        super().__init__(project)
        self.ground=ground

    def _intersection(self,a,b):
        point=_lerp(a,b,(self.ground-a[2])/(b[2]-a[2]))
        return (*point[:2],self.ground)

    def line(self,a,b,*,joint=False):
        if a[2]<self.ground:
            if b[2]<self.ground:
                return
            a=self._intersection(a,b)
        elif b[2]<self.ground:
            b=self._intersection(a,b)
        super().line(a,b,joint=joint)

    def _ring_above_ground(self,ring):
        clipped=[]
        for a,b in edges(ring):
            if a[2]>=self.ground:
                clipped.append(a)
            if min(a[2],b[2])<self.ground<max(a[2],b[2]):
                clipped.append(self._intersection(a,b))
        return tuple(clipped)

    def surface(self,ring,holes=(),*,outline=False,structural=False,flush=False,masonry=None):
        if not ring:
            return
        low=min(p[2] for p in ring)
        if low>=self.ground:
            super().surface(ring,holes,outline=outline,structural=structural,flush=flush,masonry=masonry)
            return
        if max(p[2] for p in ring)<=self.ground:
            return
        if outline:
            self.shell(ring,joint=structural)
            for hole in holes:
                self.shell(hole,joint=structural)
        if structural:
            # Draw the cut where it intersects solid material, stopping at
            # openings. Ordinary depth masks still hide the rear cut edges.
            from .peto_contacts import Face, intersection
            face=Face.from_ring(ring,holes)
            if face is not None:
                (x,X),(y,Y),_=face.bounds
                plane=Face.from_ring(((x-1,y-1,self.ground),(X+1,y-1,self.ground),
                                      (X+1,Y+1,self.ground),(x-1,Y+1,self.ground)),())
                for a,b in intersection(face,plane):
                    self.line((*a[:2],self.ground),(*b[:2],self.ground),joint=True)
        clipped=self._ring_above_ground(ring)
        clipped_holes=tuple(h for ring in holes if len(h:=self._ring_above_ground(ring))>=3)
        if len(clipped)>=3:
            super().surface(clipped,clipped_holes,structural=structural,flush=flush,masonry=masonry)


def _wall(drawing, wall, ring, openings, factor, lower, base, top, library, *, support=None, flush=False):
    """Each long wall face has the actual aperture and the cut reveals."""
    def xy(point):
        return tuple(v*factor for v in point)

    polygon = tuple(map(xy,ring))
    if support and not support.affects(polygon):
        support=None
    ranges = []
    if isinstance(wall,AxisWall):
        length = math.dist(wall.start,wall.end)*factor
        direction = tuple((b-a)*factor/length for a,b in zip(wall.start,wall.end))
        start = xy(wall.start)
        for station,info,z,Z in openings:
            left = station*length-info['width']*factor/2
            right = station*length+info['width']*factor/2
            sill_base=support.opening_base(wall,station,info['width'],factor) if support else base
            z,Z = sill_base+z,min(top,sill_base+Z)
            if Z-z>EPS:
                ranges.append((left,right,z,Z,info))
    profiles = []
    for index,(a,b) in enumerate(edges(polygon)):
        def point(t,z):
            return (*_lerp(a,b,t),z)
        gaps = []
        face_bands = []
        holes = []
        if ranges and index in (0,2):
            A,B = (sum((v-origin)*d for v,origin,d in zip(p,start,direction)) for p in (a,b))
            if abs(B-A)>EPS:
                for l,r,z,Z,info in ranges:
                    s,t = sorted(((l-A)/(B-A),(r-A)/(B-A)))
                    s,t = max(0.,s),min(1.,t)
                    if t-s>EPS:
                        gaps.append((s,t,z,Z,info))
                sections=[]
                for s,t,z,Z,info in gaps:
                    if B<A:
                        s,t=t,s
                    panel=(point(s,z),point(t,z),point(t,Z),point(s,Z))
                    hole=panel
                    face_bands.append((*sorted((s,t)),z,Z))
                    if side_window(info):
                        left,right=sorted((A+(B-A)*s,A+(B-A)*t))
                        door,window=apertures(info,left,right,z,Z,1.)
                        split=(door[0] if info.get('handing')=='right' else door[1])
                        at=(split-A)/(B-A)
                        sill=window[2]
                        if min(abs(at-s),abs(t-at))>EPS and z+EPS<sill<Z-EPS:
                            face_bands.pop()
                            face_bands.extend((*sorted(((l-A)/(B-A),(r-A)/(B-A))),low,high)
                                              for l,r,low,high in (door,window))
                            if info.get('handing')=='right':
                                hole=(point(s,sill),point(at,sill),point(at,z),point(t,z),point(t,Z),point(s,Z))
                            else:
                                hole=(point(s,z),point(at,z),point(at,sill),point(t,sill),point(t,Z),point(s,Z))
                    holes.append(hole)
                    sections.append((hole,panel,info))
                profiles.append(sections)
        if support:
            _supported_wall_face(drawing,support,a,b,point,top,holes,face_bands,flush)
        else:
            outline = (point(0.,lower),point(1.,lower),point(1.,top),point(0.,top))
            drawing.surface(outline,tuple(holes),structural=True,masonry='wall')
            for z in (lower,top):
                for s,t in subtract([(0.,1.)],[(s,t) for s,t,l,r in face_bands if l-EPS<=z<=r+EPS]):
                    drawing.line(point(s,z),point(t,z),joint=True)
            if isinstance(wall,AxisWall):
                drawing.line(point(0.,lower),point(0.,top),joint=True)
        for z in shunt_levels(wall,base,top):
            for s,t in subtract([(0.,1.)],[(s,t) for s,t,l,r in face_bands if l-EPS<=z<=r+EPS]):
                drawing.line(point(s,z),point(t,z))
    for (near,near_panel,info),(far,far_panel,_) in zip(*profiles) if len(profiles)==2 else ():
        for (a,b),(c,d) in zip(edges(near),edges(far)):
            drawing.surface((a,b,d,c),outline=True)
        if info.get("window_style") == VANO_STYLE:
            continue
        # The face placement follows the opening's mounting side. Centered
        # openings keep both reveals and use the median plane.
        side = info.get('side',0)
        position = .5
        if info.get('custom_model'):
            from .custom_carpentry import model
            xs=[x for line in model(info['custom_model'])['section'] for x,z in line
                if 0.<=x<=1. and 0.<=z<=1.]
            if xs:
                position+=side*(.5-(min(xs)+max(xs))/2)
        elif info['kind']=='window' and side:
            depth = info.get('frame_depth')
            if depth is None:
                depth = (.10 if info.get('window_style','').startswith('sliding') else .05)/factor
            position += side*(.5-min(depth/wall.thickness,1.)/2)
        panel = tuple(_lerp(a,b,position) for a,b in zip(near_panel,far_panel))
        outline = tuple(_lerp(a,b,position) for a,b in zip(near,far))
        _carpentry(drawing,panel,info,library,outline=outline)
    drawing.surface(tuple((*p,top) for p in polygon),structural=True)
    if support:
        support.draw_bottom(drawing,polygon,top,(start,direction,ranges) if ranges else None)
    if not isinstance(wall,AxisWall) and not support:
        # Curved walls are faceted for occultation. Draw silhouette uprights
        # at the extrema rather than drawing every facet joint.
        left = min(polygon,key=lambda p:drawing.project((*p,0.))[0])
        right = max(polygon,key=lambda p:drawing.project((*p,0.))[0])
        for p in (left,right):
            drawing.line((*p,lower),(*p,top),joint=True)


def _supported_wall_face(drawing,support,a,b,point,head,holes,gaps,flush):
    from .roofs import _clip
    axis=tuple(v-u for u,v in zip(a,b))
    size=sum(v*v for v in axis)
    if size<=EPS**2:
        return
    apertures=[tuple((sum((p[i]-a[i])*axis[i] for i in (0,1))/size,p[2]) for p in hole)
               for hole in holes]
    previous=None
    for l,r,low,high in support.runs(a,b):
        if min(low,high)>=head-EPS:
            previous=None
            continue
        if max(low,high)>head:
            meet=l+(r-l)*(head-low)/(high-low)
            if high>head:r,high=meet,head
            else:l,low=meet,head
        outline=(point(l,low),point(r,high),point(r,head),point(l,head))
        normal=(high-low,l-r)
        clipped=[]
        for hole in apertures:
            ring=_clip(_clip(hole,(-1.,0.),-l,EPS),(1.,0.),r,EPS)
            ring=_clip(ring,normal,normal[0]*l+normal[1]*low,EPS)
            if len(ring)>=3:
                clipped.append(tuple(point(t,z) for t,z in ring))
        drawing.surface(outline,tuple(clipped),structural=True,flush=flush,masonry='wall')
        for lo,hi in subtract([(l,r)],[(x,X) for x,X,z,Z in gaps if z-EPS<=head<=Z+EPS]):
            drawing.line(point(lo,head),point(hi,head),joint=True)
        stations={l,r}
        for x,X,z,Z in gaps:
            stations.update(t for t in (x,X) if l<t<r)
        def bottom(t):
            return low+(high-low)*(t-l)/(r-l)
        stations=sorted(stations)
        for x,X in zip(stations,stations[1:]):
            t=(x+X)/2
            if not any(s<=t<=T and z-EPS<=bottom(t)<=Z+EPS for s,T,z,Z in gaps):
                drawing.line(point(x,bottom(x)),point(X,bottom(X)),joint=True)
        if previous is None:
            if l<=EPS or low<head-EPS:
                drawing.line(point(l,low),point(l,head),joint=True)
        elif abs(previous-low)>EPS:
            drawing.line(point(l,previous),point(l,low),joint=True)
        previous=high


def _carpentry(drawing,panel,info,library,*,outline=None):
    a,b,c,d = panel
    width,height = math.dist(a,b),d[2]-a[2]
    paint_panel=getattr(drawing,'carpentry_panel',None)
    if outline is not None and (paint_panel is None or min(width,height)<=EPS):
        drawing.surface(outline,outline=True)
    if min(width,height)<=EPS:
        return
    command=info.get('catalog_command','')
    from .custom_carpentry import place_info
    placement = place_info(library,info,0.,0.,width,height,1.,
                              mirror=command in DOORS and door_mirrored(info,False))
    if placement is not None:
        lines = placement.segments()
    else:
        inset = min(.04,width/4,height/4)
        lower = inset if info['kind']=='window' else 0.
        ring = ((inset,lower),(width-inset,lower),(width-inset,height-inset),(inset,height-inset))
        lines = list(edges(ring))
        style = info.get('window_style',info.get('door_style',''))
        divisions = (1/3,2/3) if 'triple' in style else (.5,) if ('double' in style or 'sliding' in style) else ()
        lines.extend(((width*t,lower),(width*t,height-inset)) for t in divisions)

    def point(p):
        x,z = p
        return (*_lerp(a[:2],b[:2],x/width),a[2]+z)

    if outline is not None and paint_panel is not None:
        paint_panel(outline,point,width,height,info,placement)
    for p,q in lines:
        getattr(drawing,"detail_line",drawing.line)(point(p),point(q))


def _prism(drawing, polygon, low, high, holes=(), *, smooth=False, structural=True, flush=False, masonry=None):
    bottom_z = low if callable(low) else lambda _:low
    top_z = high if callable(high) else lambda _:high
    if isinstance(drawing,_GroundDrawing) and max(map(top_z,polygon))<=drawing.ground+EPS:
        return
    top = tuple((*p,top_z(p)) for p in polygon)
    drawing.surface(top,tuple(tuple((*p,top_z(p)) for p in hole) for hole in holes),
                    outline=True,structural=structural,flush=flush)
    for ring in (polygon,*holes):
        for a,b in edges(ring):
            a0,b0,a1,b1=(*a,bottom_z(a)),(*b,bottom_z(b)),(*a,top_z(a)),(*b,top_z(b))
            drawing.surface((a0,b0,b1,a1),structural=structural,flush=flush,masonry=masonry)
            drawing.line(a0,b0,joint=structural)
            if not smooth:
                drawing.line(a0,a1,joint=structural)
    if smooth:
        for select in (min,max):
            p = select(polygon,key=lambda v:drawing.project((*v,0.))[0])
            drawing.line((*p,bottom_z(p)),(*p,top_z(p)),joint=structural)


def _railings(drawing,railings,factor,base,*,capsule_ends=False):
    from .railing_peto import draw
    for rail in railings:
        if rail.kind=="peto": draw(drawing,rail,factor,base)
    draw_railing_components(drawing,railing_components(railings,factor),base,
                            capsule_ends=capsule_ends)


def _draw_handrail_tube(drawing,poly,bottom,top,free_ends,tops=None,
                        capsule_ends=False):
    # Round tube along the axis encoded by the quad, sloped when tops
    # differ. The visible outline is the pair of silhouette generators
    # (offset perpendicular to both the axis and the viewing depth),
    # not the top/underside lines: those lie inside the projected tube
    # and the tube's own facet masks hid one of them, leaving a single
    # line in isometric views. Free ends get the front half of the cap
    # ellipse; in elevations (capsule_ends) the cap is the usual 2D
    # semicircular outline instead of the projected flat cap, which
    # collapsed to a vertical stroke and read as a square end.
    a=((poly[0][0]+poly[3][0])/2,(poly[0][1]+poly[3][1])/2)
    b=((poly[1][0]+poly[2][0])/2,(poly[1][1]+poly[2][1])/2)
    length=math.dist(a,b)
    if length<=EPS:return
    u=((b[0]-a[0])/length,(b[1]-a[1])/length);n=(-u[1],u[0])
    # Tube radius from the quad width: low/high span the slope of a
    # raked tube, so (top-bottom)/2 made a 1 m rise into a 1.04 m tube.
    r=math.dist(poly[0],poly[3])/2
    tops=tops or (top,top)
    centres=[(a[0],a[1],tops[0]-r),(b[0],b[1],tops[1]-r)]
    rings=[]
    for c in centres:
        ring=[(c[0]+n[0]*r*math.cos(k*math.tau/12),
               c[1]+n[1]*r*math.cos(k*math.tau/12),
               c[2]+r*math.sin(k*math.tau/12)) for k in range(12)]
        rings.append(ring)
    for k in range(12):
        j=(k+1)%12
        drawing.surface((rings[0][k],rings[1][k],rings[1][j],rings[0][j]))
    # Depth gradient of the projector: depth(p) = g.p (+ constant),
    # larger is nearer the viewer.
    origin=drawing.project((0.,0.,0.))
    g=tuple(drawing.project(tuple(1. if i==j else 0. for i in range(3)))[1]
            -origin[1] for j in range(3))
    axis=tuple((centres[1][i]-centres[0][i]) for i in range(3))
    axis_len=math.sqrt(sum(v*v for v in axis)) or 1.
    axis=tuple(v/axis_len for v in axis)
    def cross(p,q):
        return (p[1]*q[2]-p[2]*q[1],p[2]*q[0]-p[0]*q[2],
                p[0]*q[1]-p[1]*q[0])
    def unit(v):
        size=math.sqrt(sum(x*x for x in v))
        return tuple(x/size for x in v) if size>EPS else None
    side=unit(cross(axis,g))
    # Outline strokes sit a hair outside the facet masks so the tube
    # does not hide its own silhouette; 0.5 mm at drawing scale.
    rr=r+.0005
    if side is None:
        # End-on tube: the cap circle itself is the outline. Only the
        # nearer end can show; a bend there means the tube turns away
        # and the longitudinal leg already carries the outline.
        depths=[sum(c[i]*g[i] for i in range(3)) for c in centres]
        near=0 if depths[0]>=depths[1] else 1
        if free_ends[near]:
            e1=unit(cross(axis,(0.,0.,1.))) or unit(cross(axis,(1.,0.,0.)))
            e2=cross(axis,e1)
            c=centres[near]
            ring=[tuple(c[i]+rr*(math.cos(k*math.tau/16)*e1[i]
                                 +math.sin(k*math.tau/16)*e2[i])
                        for i in range(3)) for k in range(16)]
            drawing.shell(tuple(ring))
        return
    for sign in (1.,-1.):
        drawing.line(tuple(centres[0][i]+sign*rr*side[i] for i in range(3)),
                     tuple(centres[1][i]+sign*rr*side[i] for i in range(3)))
    if capsule_ends:
        # Screen-plane semicircle at each free end, lifted back to 3D
        # at the centre depth so wall masks still occlude it correctly.
        rows=[]
        for component in (0,2):  # screen x, screen y gradients
            rows.append(tuple(
                drawing.project(tuple(1. if i==j else 0. for i in range(3)))[component]
                -origin[component] for j in range(3)))
        # World vectors projecting to (1,0) and (0,1) on screen at
        # constant depth: solve with the three gradient rows.
        det=sum(rows[0][i]*cross(g,rows[1])[i] for i in range(3))
        if abs(det)<=EPS:return
        right=tuple(v/det for v in cross(g,rows[1]))
        up=tuple(v/det for v in cross(rows[0],g))
        pa,pb=(drawing.project(c)[::2] for c in centres)
        screen_axis=(pb[0]-pa[0],pb[1]-pa[1])
        screen_len=math.hypot(*screen_axis)
        if screen_len<=EPS:
            # End-on in elevation: a plain 4 cm circle at the nearer
            # free end.
            depths=[sum(c[i]*g[i] for i in range(3)) for c in centres]
            near=0 if depths[0]>=depths[1] else 1
            if free_ends[near]:
                c=centres[near]
                ring=[tuple(c[i]+rr*(math.cos(k*math.tau/16)*right[i]
                                     +math.sin(k*math.tau/16)*up[i])
                            for i in range(3)) for k in range(16)]
                drawing.shell(tuple(ring))
            return
        v=(screen_axis[0]/screen_len,screen_axis[1]/screen_len)
        normal=(-v[1],v[0])
        for index,(c,free) in enumerate(zip(centres,free_ends)):
            if not free:continue
            sign=-1. if index==0 else 1.
            arc=[]
            for k in range(9):
                t=k*math.pi/8
                dx=rr*(sign*v[0]*math.sin(t)+normal[0]*math.cos(t))
                dy=rr*(sign*v[1]*math.sin(t)+normal[1]*math.cos(t))
                arc.append(tuple(c[i]+dx*right[i]+dy*up[i] for i in range(3)))
            for p,q in zip(arc,arc[1:]):drawing.line(p,q)
        return
    # Isometric cap: front half of the end ellipse.
    e2=cross(axis,side)
    for c,free in zip(centres,free_ends):
        if not free:continue
        arc=[]
        for k in range(17):
            t=k*math.tau/16
            offset=tuple(rr*(math.cos(t)*side[i]+math.sin(t)*e2[i])
                         for i in range(3))
            if sum(offset[i]*g[i] for i in range(3))>=-1e-9:
                arc.append(tuple(c[i]+offset[i] for i in range(3)))
        for p,q in zip(arc,arc[1:]):drawing.line(p,q)


def _draw_handrail_bracket(drawing,poly,bottom,top):
    # Simple anchor: short vertical tick under the tube, then back
    # to the wall. No plate.
    q=((poly[0][0]+poly[3][0])/2,(poly[0][1]+poly[3][1])/2)
    p=((poly[1][0]+poly[2][0])/2,(poly[1][1]+poly[2][1])/2)
    drawing.line((p[0],p[1],top-.04),(p[0],p[1],bottom))
    drawing.line((p[0],p[1],bottom),(q[0],q[1],bottom))


def draw_railing_components(drawing,components,base,*,capsule_ends=False):
    components=tuple(components)
    tube_ends={}
    for _,poly,_low,_high,kind,_tops in components:
        if kind=='tube':
            for pt in (((poly[0][0]+poly[3][0])/2,(poly[0][1]+poly[3][1])/2),
                       ((poly[1][0]+poly[2][0])/2,(poly[1][1]+poly[2][1])/2)):
                tube_ends[pt]=tube_ends.get(pt,0)+1
    with drawing.accessory('railing'):
        for _,poly,low,high,kind,tops in components:
            if kind in ('tube','bracket'):
                if kind=='tube':
                    free=tuple(tube_ends.get(pt,0)<=1 for pt in
                               (((poly[0][0]+poly[3][0])/2,(poly[0][1]+poly[3][1])/2),
                                ((poly[1][0]+poly[2][0])/2,(poly[1][1]+poly[2][1])/2)))
                    _draw_handrail_tube(drawing,poly,base+low,base+high,free,
                                        None if tops is None else tuple(base+t for t in tops),
                                        capsule_ends=capsule_ends)
                else:
                    _draw_handrail_bracket(drawing,poly,base+low,base+high)
                continue
            bottom,top = base+low,base+high
            if kind=='frame':
                _prism(drawing,poly,bottom,top,structural=False)
                continue
            left,right = _lerp(poly[0],poly[-1],.5),_lerp(poly[1],poly[2],.5)
            if kind=='glass':
                # The pane contributes an outline without masking through it.
                drawing.shell(((*left,bottom),(*right,bottom),(*right,top),(*left,top)))
            elif kind=='rail':
                drawing.line((*left,bottom),(*right,bottom))
            elif kind=='mesh':
                from .railings import mesh_segments,TORSION_MESH_M
                length=math.dist(left,right)
                if length>EPS:
                    for (x0,z0),(x1,z1) in mesh_segments(0.,length,bottom,top,TORSION_MESH_M):
                        a=_lerp(left,right,x0/length);b=_lerp(left,right,x1/length)
                        drawing.line((*a,z0),(*b,z1))
            else:
                centre = _lerp(left,right,.5)
                drawing.line((*centre,bottom),(*centre,top))


def _roof(drawing, roof, factor, base, depth, separate_slab, holes, *, wall_edges=(),lower_inner=True):
    if roof.inclined_slab_m:
        from .roof_detail import draw_inclined_roof
        draw_inclined_roof(drawing,roof,factor,base,1.,holes,wall_edges=wall_edges)
        return
    geometry = roof.geometry
    def scaled(points):
        return tuple(tuple(v*factor for v in p) for p in points)
    plan_holes = tuple(dict.fromkeys((*holes,*geometry.holes)))
    if depth and not separate_slab:
        from .roof_slab_edges import draw_support
        draw_support(drawing,roof,factor,base,depth,plan_holes)
    if roof.peto is not None:
        height = roof.peto*factor
        if height>EPS:
            for outer,inner in geometry.parapets:
                _prism(drawing,scaled(outer),base,base+height,(scaled(inner),),flush=True)
        return
    def roof_point(p,z):
        x,y = p
        return x*factor,y*factor,base+z*factor
    for f in geometry.faces:
        def level(p):
            return geometry.face_height(f,p)
        # Project whole openings on the face plane. Only portions inside the
        # face outline can affect its visibility.
        drawing.surface(tuple(roof_point(p,level(p)) for p in f.points),
                        tuple(tuple(roof_point(p,level(p)) for p in ring) for ring in geometry.holes))
    for a,b in roof_net_segments(geometry,include_inner=lower_inner):
        drawing.line(roof_point(a,geometry.height_at(a)),roof_point(b,geometry.height_at(b)))
    for a,b in edges(geometry.eaves):
        stations = cuts(a,b,tuple(f.points for f in geometry.faces),geometry.epsilon*8)
        for s,t in zip(stations,stations[1:]):
            p,q = _lerp(a,b,s),_lerp(a,b,t)
            h,k = geometry.height_at(p),geometry.height_at(q)
            if max(h,k)*factor>EPS:
                drawing.surface((roof_point(p,0.),roof_point(q,0.),roof_point(q,k),roof_point(p,h)),
                                structural=True,flush=True)
        drawing.line(roof_point(a,0.),roof_point(b,0.))
        if geometry.height_at(a)*factor>EPS:
            drawing.line(roof_point(a,0.),roof_point(a,geometry.height_at(a)))


def _roof_shunts(drawing,source,factor,base,metres_per_unit):
    footprints=_corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',EPS))
    roof=source.roof.geometry
    for wall,polygon in zip(source.walls,footprints):
        ring=tuple((x*factor,y*factor) for x,y in polygon)
        top=base+wall.height_m/metres_per_unit
        _prism(drawing,ring,base,top,structural=False)
        for level in shunt_levels(wall,base,top,metres_per_unit):
            drawing.shell(tuple((*p,level) for p in ring))
        if source.roof.peto is not None:
            continue
        for a,b in edges(tuple(polygon)):
            limits=cuts(a,b,tuple(face.points for face in roof.faces)+roof.holes,roof.epsilon*8)
            for l,r in zip(limits,limits[1:]):
                mid=_lerp(a,b,(l+r)/2)
                if (not _contains(roof.eaves,mid,roof.epsilon) or
                        any(_contains(h,mid,roof.epsilon,strict=True) for h in roof.holes)):
                    continue
                p,q=_lerp(a,b,l),_lerp(a,b,r)
                z,Z=(base+roof.height_at(v)*factor for v in (p,q))
                if min(z,Z)>=top-EPS:
                    continue
                if z>top:
                    p,z=_lerp(p,q,(z-top)/(z-Z)),top
                elif Z>top:
                    q,Z=_lerp(p,q,(top-z)/(Z-z)),top
                drawing.line((p[0]*factor,p[1]*factor,z),(q[0]*factor,q[1]*factor,Z))


def roof_with_shunts_elevation(document,source,u,d,base,lower_lines):
    """Join the exposed shunt faces to the elevation at the tile surface."""
    from .roof_opening_elevations import merge_projected_lines
    from .roof_detail import COPING_DRIP, COPING_HIGH, COPING_OVERHANG, TILE_DEPTH, shunt_tile_returns
    from .roof_shunt_geometry import project_shunts

    def project(p):
        x,y,z=p
        return x*u[0]+y*u[1],x*d[0]+y*d[1],z

    drawing=_Drawing(project)
    roof=source.roof
    factor=source.factor
    units=unit_factor(document)
    if roof.peto is None:
        tile_depth=TILE_DEPTH/units
        _roof(drawing,roof,factor,base+tile_depth,0.,True,())
        drawing.lines.clear()
        project_shunts(drawing,source,factor,base,(),roof_depth=tile_depth,metres_per_unit=units)
    else:
        _roof(drawing,roof,factor,base,0.,True,())
        if roof.peto*factor>EPS:
            # The front coping hides the top of the masonry and anything
            # behind its raised edge in the orthographic view.
            plan=[project((x*factor,y*factor,base)) for x,y in roof.geometry.outer]
            overhang=COPING_OVERHANG/units
            left=min(p[0] for p in plan)-overhang
            right=max(p[0] for p in plan)+overhang
            near=max(p[1] for p in plan)+overhang
            head=base+roof.peto*factor
            drip=min(COPING_DRIP/units,roof.peto*factor)
            ring=((left,near,head-drip),(right,near,head-drip),
                  (right,near,head+COPING_HIGH/units),(left,near,head+COPING_HIGH/units))
            projected_coping=tuple((x*u[0]+y*d[0],x*u[1]+y*d[1],z) for x,y,z in ring)
            drawing.surface(projected_coping,outline=True)
        project_shunts(drawing,source,factor,base,(),metres_per_unit=units)
    tolerance=max(EPS,source.factor*getattr(source.roof.geometry,'epsilon',0.)*8)
    shunt_lines=merge_projected_lines(drawing.visible(),tolerance)
    if roof.peto is None:
        geometry=roof.geometry
        plan_tolerance=geometry.epsilon*8
        footprints=_corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',EPS))
        # Re-entrant roof graphs can classify an inclined hip as a ridge.
        hips=geometry.hips+tuple((a,b) for a,b in geometry.ridges
                                 if abs(geometry.height_at(a)-geometry.height_at(b))>plan_tolerance)

        def crosses_hip(polygon,a,b):
            stations=cuts(a,b,(tuple(polygon),),plan_tolerance)
            return any(_contains(polygon,_lerp(a,b,t),plan_tolerance) for t in stations)

        hip_spans=[]
        for polygon in footprints:
            if any(crosses_hip(polygon,a,b) for a,b in hips):
                xs=[project((x*factor,y*factor,base))[0] for x,y in polygon]
                hip_spans.append((min(xs),max(xs)))
        lower_lines=shunt_tile_returns(lower_lines,shunt_lines,hip_spans,tile_depth,
                                       max(tolerance,.001/units))
    return merge_projected_lines((*lower_lines,*shunt_lines),tolerance)


def build_isometric(document, sources, orientation, angle=0., *, extras=None, basements=0, terrain_m=None):
    """Convert actual floor geometry to editable 2D orthographic DXF lines."""
    from .roof_support import RoofSoffit, add_extensions, pillar_ring

    if (orientation not in ORIENTATIONS or not sources or sources[0].roof is not None
            or any(s.roof is not None for s in sources[:-1])):
        raise ValueError('Selecciona una orientación y al menos una planta.')
    from .managed_zones import load_zoned_building
    building=load_zoned_building(document,sources)
    if building is not None:
        from .independent_views import build_project_isometric
        return build_project_isometric(document,building,orientation,angle,terrain_m=terrain_m)
    from .wall_top import resolve_stacked
    sources=resolve_stacked(sources)
    if extras is None:
        extras = [source_extra(document,s)[0] for s in sources]
    if len(extras)!=len(sources):
        raise ValueError('Datos incompletos de la isométrica.')
    project=projector(orientation,angle)
    if terrain_m is None:
        drawing=_Drawing(project)
    else:
        # The internal stack starts at the underside of its first slab.
        # Terrain is specified relative to the finished ground-floor datum.
        ground_floor=sum(s.slab_depth_m for i,s in enumerate(sources[:basements+1])
                         if i or basements or s.slabs)
        ground_floor+=sum(s.height_m for s in sources[:basements])
        drawing=_GroundDrawing(project,ground_floor+terrain_m)
    drawing.capture_contacts=any(r.kind=="peto" for source in sources for r in source.railings)
    tiles=[]
    from .roof_tiles import strokes as tile_strokes,visible as visible_tiles
    from .roof_detail import TILE_DEPTH,HATCH_LAYER
    library = Library()
    unit = unit_factor(document)
    datum = 0.
    for i,(source,holes) in enumerate(zip(sources,extras)):
        factor = source.factor*unit
        depth = source.slab_depth_m if i or source.slabs or basements else 0.
        base = datum+depth
        top = base+source.height_m

        def scaled(points):
            return tuple(tuple(v*factor for v in p) for p in points)

        from .slab_grades import draw as draw_slab
        from .slab_returns import with_returns
        for slab in with_returns(source.slabs,factor,holes):
            draw_slab(drawing,slab,factor,base,holes)
        if source.roof is not None:
            wall_edges=()
            if source.roof.inclined_slab_m and i:
                from .roof_rims import wall_faces
                wall_edges=wall_faces(sources[i-1],sources[i-1].factor/source.factor)
            perforated=source.roof.openings is not None and bool(source.roof.geometry.holes) and not source.roof.inclined_slab_m
            if perforated:
                from .level_roofs import draw_level_roof
                draw_level_roof(drawing,source.roof,factor,base,depth,bool(source.slabs),wall_edges=wall_edges)
            else:
                _roof(drawing,source.roof,factor,base,depth,source.slabs,holes,wall_edges=wall_edges)
            tiles.extend(tile_strokes(source.roof,factor,base,tile_depth=TILE_DEPTH if source.roof.inclined_slab_m or perforated else 0.,wall_edges=wall_edges,holes=holes))
            if source.roof.inclined_slab_m:
                from .roof_detail import TILE_DEPTH
                from .roof_shunt_geometry import project_shunts
                project_shunts(drawing,source,factor,base,holes,roof_depth=TILE_DEPTH)
            else:
                _roof_shunts(drawing,source,factor,base,1.)
            # Terminal roof levels may contain independent parapets as well.
            # Recover their solid-union corners before the common depth test.
            from .isometric_junctions import Volume,add_junctions
            from .railing_peto import cells
            volumes=[Volume(poly,base+lo,base+h[0],thickness=rail.width_m,peto=True)
                     for rail in source.railings if rail.kind=="peto"
                     for poly,lo,h,cap in cells(rail,factor) if not cap]
            if volumes:add_junctions(drawing,volumes)
        else:
            following=sources[i+1] if i+1<len(sources) else None
            pitched=following and following.roof and following.roof.inclined_slab_m
            from .isometric_junctions import Volume,add_junctions
            from .wall_slab_support import for_source
            support=for_source(source,factor,base,holes)
            volumes=[];protected=[]
            footprints = _corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',1e-7))
            for wall,polygon in zip(source.walls,footprints):
                openings = [(station,info,lo*unit,hi*unit)
                            for station,info in _wall_openings(source.scene,wall.wall_id)
                            for lo,hi in [_opening_levels(document,info)]]
                height = top if wall.height_m is None else base+wall.height_m
                lower=base if source.slabs else datum
                _wall(drawing,wall,polygon,openings,factor,lower,base,height,library,support=support)
                if support is None:
                    volumes.append(Volume(scaled(polygon),lower,height,not isinstance(wall,AxisWall),wall.thickness*factor))
                if isinstance(wall,AxisWall):
                    from .intelligent_stairs import quad
                    length=math.dist(wall.start,wall.end)
                    for station,info,lo,hi in openings:
                        a=_lerp(wall.start,wall.end,max(0.,station-info["width"]/(2*length)))
                        b=_lerp(wall.start,wall.end,min(1.,station+info["width"]/(2*length)))
                        if math.dist(a,b)>EPS:
                            protected.append((scaled(quad(a,b,wall.thickness*1.001)),base+lo,base+hi))
            for pillar in source.pillars:
                polygon = pillar.points
                if pitched:
                    polygon = pillar_ring(pillar,drawing)
                elif pillar.circular:
                    polygon = tuple((pillar.center[0]+pillar.radius*math.cos(j*math.tau/48),
                                     pillar.center[1]+pillar.radius*math.sin(j*math.tau/48)) for j in range(48))
                _prism(drawing,scaled(polygon),base,top,smooth=pillar.circular)
                volumes.append(Volume(scaled(polygon),base,top,pillar.circular))
            # Include solid parapet bodies in the same height-step analysis.
            from .railing_peto import cells
            for rail in source.railings:
                if rail.kind=="peto":
                    volumes.extend(Volume(poly,base+low,base+high[0],thickness=rail.width_m,peto=True) for poly,low,high,cap in cells(rail,factor) if not cap)
            add_junctions(drawing,volumes,protected=protected)
            if pitched:
                add_extensions(drawing,source,factor,RoofSoffit(following.roof,following.factor*unit),top)
        if source.roofs:
            from .level_roofs import draw_additional
            for roof in source.roofs:
                pos=draw_additional(drawing,sources,i,roof,factor,base,depth)
                from .roof_rims import wall_faces
                walls=wall_faces(pos.support,pos.support.factor/source.factor) if pos.support is not None else ()
                tiles.extend(tile_strokes(roof,factor,pos.base,wall_edges=walls))
        _railings(drawing,source.railings,factor,base)
        if source.spirals:
            from .spiral_stairs import draw_spirals, rise_for
            draw_spirals(drawing, source.spirals, factor, base, rise_for(sources, i))
        from .intelligent_stairs import draw_stairs
        from .stair_slab_levels import resolve
        rise=source.height_m+sources[i+1].slab_depth_m if i+1<len(sources) else 0.
        for stair in source.stairs:
            if stair.uses_slab_levels:
                resolved,stair_base=resolve(source,stair,factor,base,holes,floor_rise=rise)
                draw_stairs(drawing,(resolved,),factor,stair_base)
        projected = tuple(stair for stair in source.stairs if not stair.uses_slab_levels
                          and (stair.plan_only or stair.landing_pattern is not None))
        if projected:
            from dataclasses import replace
            if rise>0.:
                projected = tuple(replace(stair,rise_m=rise) for stair in projected)
            draw_stairs(drawing,projected,factor,base)
        datum = top
    from .peto_contacts import add_contacts
    add_contacts(drawing)
    visible = drawing.visible()
    if not visible:
        raise ValueError('No hay geometría arquitectónica visible para generar la isométrica.')
    left,right,bottom,_ = _bounds(tuple(p for ab in visible for p in ab))
    def rebase(p):
        return (p[0]-left)/unit,(p[1]-bottom)/unit
    lines = tuple((rebase(a),rebase(b),LAYER) for a,b in visible)
    if tiles:lines+=tuple((rebase(a),rebase(b),HATCH_LAYER) for a,b in visible_tiles(drawing,tiles))
    label_gap = max(.50/unit,1.5*text_height(document,text_type='heading'))
    return Isometric(lines,orientation,((right-left)/(2*unit),-label_gap))
