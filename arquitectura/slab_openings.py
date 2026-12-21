# SPDX-License-Identifier: GPL-3.0-or-later
"""Intelligent slab openings as independent blocks with transformed footprints."""
from .textos import _t
import math
from core.actions import arc_3p
from core.commands import Command
from ezdxf.math import bulge_to_arc
from .actions import _check_modelspace
from .slabs import LAYER,COLOR,polygon
from .plan_blocks import AddPlanBlock
from .roofs import _point, _edges

APPID='INGECAD_ARCH_SLAB_OPENING'
MARK='slab-opening-v1'
CURVED_MARK='slab-opening-v2'
LINETYPE='ARQ-HUECO-DISCONTINUA'


def rectangle(first,second):
    a,b=_point(first),_point(second)
    x,X=sorted((a[0],b[0])); y,Y=sorted((a[1],b[1]))
    return polygon(((x,y),(X,y),(X,Y),(x,Y)))


def three_point_bulge(start,middle,end):
    v=(middle[0]-start[0],middle[1]-start[1])
    w=(end[0]-start[0],end[1]-start[1])
    span=max(math.hypot(*v),math.hypot(*w))
    if span<=0. or not math.isfinite(span):
        raise ValueError('Indica tres puntos distintos para el arco.')
    v=tuple(x/span for x in v)
    w=tuple(x/span for x in w)
    try:
        _,_,a,b=arc_3p((0.,0.),v,w)
    except ValueError as exc:
        raise ValueError('El punto intermedio y el final deben definir un arco.') from exc
    return math.copysign(math.tan(math.radians((b-a)%360.)/4.),v[0]*w[1]-v[1]*w[0])


def arc_points(a,b,bulge):
    if not bulge:
        return (a,b)
    center,start,_,radius=bulge_to_arc(a,b,bulge)
    sweep=4.*math.atan(abs(bulge))
    if not math.isfinite(radius) or radius<=0. or sweep<=0.:
        raise ValueError('Arco no válido.')
    count=max(2,math.ceil(sweep/math.radians(3.)))
    angles=(start+sweep*i/count for i in range(1,count))
    middle=tuple((center.x+radius*math.cos(t),center.y+radius*math.sin(t)) for t in angles)
    return (a,*(middle if bulge>0. else reversed(middle)),b)


def _curved_polygon(vertices,transform=None):
    points=[]
    for (a,bulge),(b,_) in zip(vertices,vertices[1:]+vertices[:1]):
        if a==b or not math.isfinite(bulge):
            raise ValueError('Cada tramo del hueco debe tener dos extremos distintos.')
        points.extend(arc_points(a,b,bulge)[:-1])
    if transform is not None:
        points=[tuple(transform((*p,0.))) for p in points]
    try:
        return polygon(points)
    except ValueError as exc:
        raise ValueError('El hueco necesita un contorno cerrado y sin cruces.') from exc


class AddSlabOpening(AddPlanBlock):
    def __init__(self,document,first,second=None,*,bulges=()):
        first=tuple(first)
        bulges=tuple(bulges)
        if bulges and (second is not None or len(first)!=len(bulges)):
            raise ValueError('Contorno curvo del hueco no válido.')
        curved=any(bulges)
        pts=tuple(map(_point,first)) if curved else rectangle(first,second) if second is not None else polygon(first)
        if curved and len(pts)<2:
            raise ValueError('Completa el contorno del hueco.')
        origin=pts[0]
        local=tuple((p[0]-origin[0],p[1]-origin[1]) for p in pts)
        attrs={'layer':'0','color':0,'linetype':'CONTINUOUS'}
        arcs=[]
        if curved:
            _curved_polygon(tuple(zip(local,bulges)))
            lines=[]
            for (a,b),bulge in zip(_edges(local),bulges):
                if bulge:
                    center,start,end,radius=bulge_to_arc(a,b,bulge)
                    arcs.append((tuple(center),radius,math.degrees(start)%360.,math.degrees(end)%360.,attrs))
                else:
                    lines.append((a,b,attrs))
            tags=[(1000,CURVED_MARK)]+[(1040,v) for p,bulge in zip(local,bulges) for v in (*p,bulge)]
        else:
            lines=[(a,b,attrs) for a,b in _edges(local)]
            tags=[(1000,MARK)]+[(1040,v) for p in local for v in p]
        super().__init__(document,name='Hueco en forjado',prefix='ARQ_HUECO_FORJADO_',layer=LAYER,color=COLOR,
                         origin=origin,lines=lines,arcs=arcs,appid=APPID,tags=tags)


class RemoveSlabOpeningCrosses(Command):
    name = 'Quitar cruces de huecos de forjado'
    needs_regen = True
    touches_blocks = True

    def __init__(self, document):
        _check_modelspace(document)
        self.drawing = document.doc
        self.changes = []
        names = {e.dxf.name for e in self.drawing.modelspace().query('INSERT')
                 if e.has_xdata(APPID) and e.dxf.name.startswith('ARQ_HUECO_FORJADO_')}
        for name in sorted(names):
            block = self.drawing.blocks.get(name)
            if block is None or not block.block_record.has_xdata(APPID):
                continue
            for line in block.query('LINE'):
                if line.dxf.linetype == LINETYPE and line.dxf.color == 9:
                    self.changes.append((block, line))

    def do(self, document):
        if document.doc is not self.drawing:
            raise ValueError('Utiliza el dibujo original.')
        changed_blocks = {block.block_record_handle for block, _ in self.changes}
        for insert in self.drawing.modelspace().query('INSERT'):
            block = self.drawing.blocks.get(insert.dxf.name)
            if block is not None and block.block_record_handle in changed_blocks:
                layer = self.drawing.layers.get(insert.dxf.layer)
                if layer.is_locked():
                    raise ValueError(_t('La capa {a0} está bloqueada.', a0=insert.dxf.layer))
        for block, line in self.changes:
            block.unlink_entity(line)
        document.dirty = True

    def undo(self, document):
        for block, line in self.changes:
            block.add_entity(line)
        document.dirty = True


def remove_crosses_command(ctx, *args):
    if ctx.document is None:
        ctx.echo(_t('Abre primero el dibujo de la planta.'))
        return
    try:
        command = RemoveSlabOpeningCrosses(ctx.document)
        if not command.changes:
            ctx.echo(_t('No hay cruces de huecos de forjado en este dibujo.'))
            return
        ctx.execute(command)
    except ValueError as exc:
        ctx.echo(_t(str(exc)))
        return
    ctx.echo(_t('Diagonales eliminadas de los huecos de forjado: {a0}.', a0=len(command.changes)))


def read_openings(document):
    """Read opening contours in WCS, sampling the arcs for polygon operations."""
    from .roomdetect import _visible
    drawing=getattr(document,'doc',document)
    for e in drawing.modelspace().query('INSERT'):
        if not _visible(drawing,e) or not e.has_xdata(APPID): continue
        try:
            tags=e.get_xdata(APPID)
            mark=next(t.value for t in tags if t.code==1000)
            values=[float(t.value) for t in tags if t.code==1040]
            # Includes moved, copied, rotated, scaled and mirrored inserts.
            matrix=e.matrix44()
            if mark==CURVED_MARK and len(values)>=6 and len(values)%3==0:
                vertices=tuple(((x,y),bulge) for x,y,bulge in zip(values[::3],values[1::3],values[2::3]))
                yield _curved_polygon(vertices,matrix.transform)
            elif mark==MARK and len(values)>=6 and len(values)%2==0:
                points=[tuple(matrix.transform((x,y,0))) for x,y in zip(values[::2],values[1::2])]
                yield polygon(points)
            else:
                raise ValueError('contorno no válido')
        except (ValueError,TypeError,ArithmeticError,StopIteration) as exc:
            raise ValueError(_t('Hueco en forjado {a0}: {a1}', a0=e.dxf.handle, a1=exc)) from exc


def _cross_lines(block):
    return tuple(line for line in block.query('LINE')
                 if line.dxf.linetype==LINETYPE and line.dxf.color==9)


def local_opening(entity):
    """The opening is independent of its optional graphical X."""
    tags=entity.get_xdata(APPID)
    mark=next((t.value for t in tags if t.code==1000),None)
    values=[float(t.value) for t in tags if t.code==1040]
    if mark==MARK and len(values)>=6 and len(values)%2==0:
        return polygon(tuple(zip(values[::2],values[1::2])))
    if mark==CURVED_MARK and len(values)>=6 and len(values)%3==0:
        return _curved_polygon(tuple(((x,y),b) for x,y,b in zip(values[::3],values[1::3],values[2::3])))
    raise ValueError('Contorno de hueco no válido.')


def opening_diagonals(ring):
    """Clip the two diagonal symbols to the actual opening, including concavities."""
    from .roof_openings import cuts
    from .roofs import _contains,_at,_sub
    xs,ys=zip(*ring)
    a,b,c,d=(min(xs),min(ys)),(max(xs),min(ys)),(max(xs),max(ys)),(min(xs),max(ys))
    if len(ring)==4:a,b,c,d=ring
    eps=max(1e-9,math.hypot(max(xs)-min(xs),max(ys)-min(ys))*1e-9)
    for p,q in ((a,c),(b,d)):
        v=_sub(q,p);ts=cuts(p,q,(ring,),eps)
        for l,r in zip(ts,ts[1:]):
            if _contains(ring,_at(p,v,(l+r)/2),eps,strict=True) and math.dist(_at(p,v,l),_at(p,v,r))>eps:
                yield _at(p,v,l),_at(p,v,r)


class SetOpeningCrosses(Command):
    """Copy-on-write: even copied INSERTs can display different crosses."""
    name='Modificar cruces de hueco seleccionado'
    needs_regen=True
    touches_blocks=True

    def __init__(self,document,entity,enabled=None):
        from uuid import uuid4
        from .slabs import _unlocked
        _check_modelspace(document); self.space(document)
        self.drawing=document.doc;self.entity=entity
        if (entity is None or not entity.is_alive or entity.dxftype()!='INSERT' or not entity.has_xdata(APPID)
                or entity.doc is not self.drawing or entity.dxf.owner!=self._space.block_record_handle):
            raise ValueError('Selecciona el contorno de un hueco inteligente de forjado.')
        _unlocked(self.drawing,entity.dxf.layer)
        self.before=entity.dxf.name; block=self.drawing.blocks.get(self.before)
        if block is None or not block.block_record.has_xdata(APPID) or not self.before.startswith('ARQ_HUECO_FORJADO_'):
            raise ValueError('Bloque de hueco no válido.')
        self.ring=local_opening(entity)
        self.enabled=not bool(_cross_lines(block)) if enabled is None else bool(enabled)
        self.changed=self.enabled!=bool(_cross_lines(block))
        self.after='ARQ_HUECO_FORJADO_'+uuid4().hex; self._record=None
        self.entities=[entity]

    def do(self,document):
        from .slabs import _unlocked
        if (document.doc is not self.drawing or not self.entity.is_alive or self.entity.dxf.owner!=self._space.block_record_handle
                or self.entity.dxf.name!=self.before):raise ValueError('El hueco ya no está en el dibujo original.')
        _unlocked(self.drawing,self.entity.dxf.layer)
        if not self.changed:return
        if self.after not in self.drawing.blocks:
            old=self.drawing.blocks.get(self.before)
            if old is None:raise ValueError('No se encuentra el bloque del hueco.')
            block=self.drawing.blocks.new(self.after,base_point=old.block.dxf.base_point)
            try:
                block.block_record.set_xdata(APPID,list(old.block_record.get_xdata(APPID)))
                crosses=set(line.dxf.handle for line in _cross_lines(old))
                for e in old:
                    if e.dxf.handle not in crosses:block.add_entity(e.copy())
                if self.enabled:
                    from .annotations import unit_factor
                    f=unit_factor(document)
                    if LINETYPE not in self.drawing.linetypes:
                        self.drawing.linetypes.new(LINETYPE,dxfattribs={'description':'Hueco de forjado - discontinuo','pattern':[.25/f,.15/f,-.10/f]})
                    for a,b in opening_diagonals(self.ring):
                        block.add_line(a,b,dxfattribs={'layer':'0','color':9,'linetype':LINETYPE})
                self._record=block.block_record
            except Exception:
                self.drawing.blocks.delete_block(self.after,safe=False);raise
        elif self.drawing.blocks.get(self.after).block_record is not self._record:
            raise ValueError('El bloque de cruces ya no está disponible.')
        self.entity.dxf.name=self.after;document.dirty=True

    def undo(self,document):
        if not self.changed:return
        if document.doc is not self.drawing or not self.entity.is_alive or self.entity.dxf.owner!=self._space.block_record_handle or self.entity.dxf.name!=self.after:
            raise ValueError('El hueco ya no está en el dibujo original.')
        self.entity.dxf.name=self.before;document.dirty=True
