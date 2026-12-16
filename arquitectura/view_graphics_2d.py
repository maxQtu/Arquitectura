# SPDX-License-Identifier: GPL-3.0-or-later
"""Presentation only, used by the explicit automatic DXF export.

Silhouettes are inferred from the same projected opaque masks as hidden-line
removal. Never create an edge not already visible; split only its styling.
No external polygon library, and no work on the live canvas.
"""
import math
from .planar_geometry import merge, subtract, intersect
from .roof_openings import cuts
from .roofs import _contains

OUTLINE='ARQ-VISTAS-CONTORNO'
CARPENTRY='ARQ-VISTAS-CARPINTERIAS'
DATUM='ARQ-VISTAS-NIVELES'
GRADE='ARQ-ALZADOS-TERRENO'
ACCESSORY_LAYERS={'railing':'ARQ-BARANDILLAS','handrail':'ARQ-PASAMANOS'}
STROKE_ORDER=('railing','handrail','outline','body','detail')
STYLES={OUTLINE:(7,35),CARPENTRY:(7,13),DATUM:(7,13),GRADE:(9,18),
        **{layer:(153,18) for layer in ACCESSORY_LAYERS.values()},
        'ARQ-ALZADOS':(7,18),'ARQ-ISOMETRIAS':(7,18),
        'ARQ-SECCIONES':(7,50),'ARQ-SECCIONES-DETALLES':(7,18),
        'ARQ-SECCIONES-FONDO':(8,9),'ARQ-CUBIERTAS-RAYADO':(9,9),
        'ARQ-CUBIERTAS-DETALLE':(9,13),'ARQ-SECCIONES-MASA':(254,0)}


def key(a,b):
    return tuple(sorted(tuple(round(v,7) for v in p) for p in (a,b)))


def _lerp(a,b,t):return tuple(x+(y-x)*t for x,y in zip(a,b))


class MaskIndex:
    """Coarse bounded grid; exact bbox check follows. Coordinates in metres."""
    def __init__(self,masks):
        self.masks=tuple(masks);self.cells={}
        if not self.masks:return
        boxes=[m[4] for m in self.masks]
        self.x=min(b[0] for b in boxes);self.y=min(b[2] for b in boxes)
        n=max(1,min(48,int(math.sqrt(len(boxes)))))
        self.dx=max(1e-5,(max(b[1] for b in boxes)-self.x)/n)
        self.dy=max(1e-5,(max(b[3] for b in boxes)-self.y)/n);self.n=n
        for i,b in enumerate(boxes):
            for k in self._cells(b):self.cells.setdefault(k,[]).append(i)
    def _cells(self,b):
        if not self.masks:return
        x,X,y,Y=b
        a,A=[max(0,min(self.n,int((v-self.x)/self.dx))) for v in (x,X)]
        c,C=[max(0,min(self.n,int((v-self.y)/self.dy))) for v in (y,Y)]
        for i in range(a,A+1):
            for j in range(c,C+1):yield i,j
    def query(self,b):
        ids={i for k in self._cells(b) for i in self.cells.get(k,())}
        return [self.masks[i] for i in sorted(ids) if (lambda q:q[0]<=b[1] and b[0]<=q[1] and q[2]<=b[3] and b[2]<=q[3])(self.masks[i][4])]


def _inside(p,mask,eps):
    return _contains(mask[0],p,eps) and not any(_contains(h,p,eps,strict=True) for h in mask[5])


def styled_lines(lines,masks,details=(),accessories=None):
    """Return (a,b,kind). Details take precedence over contour inference.

    Compare two nearby witness lines on either side of an existing visible
    stroke, splitting at projected face boundaries. Internal seams have
    material on both sides, open space on neither. A finite witness distance
    is necessary; sub-0.1mm features are deliberately not promoted.
    """
    index=MaskIndex(masks);details=set(details);eps=1e-7;accessories=accessories or {}
    for a,b in lines:
        length=math.dist(a,b)
        if (role:=accessories.get(key(a,b))):
            yield a,b,role;continue
        if key(a,b) in details:
            yield a,b,'detail';continue
        if length<1e-4 or not index.masks:
            yield a,b,'body';continue
        step=min(1e-5,length*.02)
        nx=-(b[1]-a[1])*step/length;ny=(b[0]-a[0])*step/length
        bb=(min(a[0],b[0])-step,max(a[0],b[0])+step,min(a[1],b[1])-step,max(a[1],b[1])+step)
        near=index.query(bb)
        if not near:
            yield a,b,'body';continue
        coverage=[]
        for sign in (-1,1):
            p=(a[0]+nx*sign,a[1]+ny*sign);q=(b[0]+nx*sign,b[1]+ny*sign)
            spans=[]
            for mask in near:
                ts=cuts(p,q,(mask[0],*mask[5]),eps)
                spans.extend((l,r) for l,r in zip(ts,ts[1:]) if _inside(_lerp(p,q,(l+r)/2),mask,eps))
            coverage.append(merge(spans))
        exterior=merge(subtract(coverage[0],coverage[1])+subtract(coverage[1],coverage[0]))
        # Absorb microscopic transitions at ends; never discard a stroke.
        exterior=merge([(0. if l*length<step*4 else l,1. if (1-r)*length<step*4 else r) for l,r in exterior if (r-l)*length>step*4])
        for ranges,kind in ((exterior,'outline'),(subtract([(0.,1.)],exterior),'body')):
            for l,r in ranges:
                if r>l:yield _lerp(a,b,l),_lerp(a,b,r),kind


def apply_styles(drawing,entities):
    """Native BYLAYER plot weights, not display-only pixel thickness."""
    for layer,(color,weight) in STYLES.items():
        if layer in drawing.layers:
            entry=drawing.layers.get(layer);entry.color=color;entry.dxf.lineweight=weight
    for entity in entities:
        if entity.dxf.layer in STYLES:
            entity.dxf.color=256;entity.dxf.lineweight=-1


def add_levels(document,entities,lines,levels,terrain_m=None):
    """Metric reference datums outside the geometry; stagger close labels.

    Mark project levels (including split zones), not alleged intersections
    of the cut with every level. Leader starts always at the exact elevation.
    """
    from .annotations import unit_factor,text_height
    from ezdxf.enums import TextEntityAlignment
    drawing=document.doc;space=drawing.modelspace();uf=unit_factor(document)
    points=[p for a,b in lines for p in (a,b)]
    if not points:return
    x=min(p[0] for p in points);low=min(p[1] for p in points);high=max(p[1] for p in points)
    h=text_height(document,text_type='body');span=max(.25/uf,h*1.7)
    groups={}
    for name,z in levels:
        y=z/uf
        if low-1e-6/uf<=y<=high+1e-6/uf:groups.setdefault(round(z,7),[]).append(name)
    if terrain_m is not None and low-1e-6/uf<=terrain_m/uf<=high+1e-6/uf:
        groups.setdefault(round(terrain_m,7),[]).append('Terreno')
    if not groups:return
    if DATUM not in drawing.layers:drawing.layers.add(DATUM,color=7,lineweight=13)
    attrs={'layer':DATUM,'color':256,'lineweight':-1}
    previous=None
    def line(a,b):
        if math.dist(a,b)>1e-10:entities.append(space.add_line(a,b,dxfattribs=attrs))
    # Text extends LEFT, away from the building. A short tick touches the
    # true datum; a separate leader rises only when labels would overlap.
    for z,names in sorted(groups.items()):
        y=z/uf;yy=y if previous is None else max(y,previous+h*1.55);previous=yy
        right=x-span*.4;knee=x-span;left=x-2*span
        line((right,y),(knee,y));line((right,y),(right-span*.2,y+span*.16));line((right,y),(right-span*.2,y-span*.16))
        line((knee,y),(left,yy));line((left,yy),(left-span*.22,yy))
        label=f'{z:+.2f} m  '+ ' / '.join(dict.fromkeys(names))
        t=space.add_text(label,dxfattribs={**attrs,'height':h})
        t.set_placement((left-span*.30,yy),align=TextEntityAlignment.MIDDLE_RIGHT);entities.append(t)


def clean_strokes(strokes):
    """Merge coincident collinear intervals with a 1 micrometre tolerance.

    No bridge over real gaps and no topology changes at non-collinear
    intersections. Prioritise contour over ordinary body and fine detail.
    Operates only on projected strokes, in metric coordinates.
    """
    buckets={};small=[];tol=1e-6
    for a,b,kind in strokes:
        length=math.dist(a,b)
        if length<tol:
            small.append((a,b,kind));continue
        ux,uy=(b[0]-a[0])/length,(b[1]-a[1])/length
        if ux<-1e-12 or (abs(ux)<=1e-12 and uy<0):ux,uy=-ux,-uy
        offset=-uy*a[0]+ux*a[1]
        k=(round(ux,9),round(uy,9),round(offset,6))
        # A rounded key alone is not evidence of collinearity, especially
        # in georeferenced drawings. Check both endpoints against the base.
        groups=buckets.setdefault(k,[]);group=None
        for g in groups:
            o,u,v,ranges=g
            if max(abs((p[0]-o[0])*(-v)+(p[1]-o[1])*u) for p in (a,b))<=tol:
                group=g;break
        if group is None:
            group=(a,ux,uy,{kind:[] for kind in STROKE_ORDER});groups.append(group)
        o,u,v,ranges=group
        l,r=sorted((p[0]-o[0])*u+(p[1]-o[1])*v for p in (a,b));ranges[kind].append((l,r))
    for groups in buckets.values():
        for o,u,v,ranges in groups:
            covered=[]
            for kind in STROKE_ORDER:
                intervals=subtract(merge(ranges[kind]),covered)
                for l,r in intervals:yield (o[0]+u*l,o[1]+v*l),(o[0]+u*r,o[1]+v*r),kind
                covered=merge(covered+intervals)
    yield from small
