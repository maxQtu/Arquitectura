# SPDX-License-Identifier: GPL-3.0-or-later
from .textos import _t
from tools.base import Tool
from .tools import _document, _report
from .actions import _check_modelspace
from .annotations import unit_factor
from .tools_lines import _install_wall_axis_tab
from .railings import (Railing, AddRailing, aligned_centerline, plan_segments, DEFAULT_HEIGHT,
                       DEFAULT_WIDTH, DEFAULT_SPACING, DEFAULT_PETO_WIDTH, DEFAULT_GLASS_WIDTH, DEFAULT_GLASS_SPACING, DEFAULT_TORSION_HEIGHT, DEFAULT_HANDRAIL_DISTANCE, DEFAULT_HANDRAIL_SPACING, SLAT_DEPTH_M, SLAT_PITCH_M, slat_paths, handrail_plan_paths, _p)
from .railing_curves import aligned_curves, outline_paths, preview_paths
from .slab_openings import three_point_bulge
import math


class RailingTool(Tool):
    command='ARCHRAILING'
    kind='tipo'

    def start(self):
        self.name=self.command; self._points=[]; self._segment_modes=[]; self._alignment=1 if self.kind=='pasamanos' else 0
        self._bulges=[]
        self._arc=False
        self._middle=None
        self._active=False; self.last_point=None
        try:
            self._doc=_document(self.ctx); _check_modelspace(self._doc)
            self._factor=unit_factor(self._doc)
            from .structure_catalog import take_dimensions
            width=DEFAULT_PETO_WIDTH if self.kind=="peto" else DEFAULT_GLASS_WIDTH if self.kind=="cristal" else DEFAULT_HANDRAIL_DISTANCE if self.kind=="pasamanos" else DEFAULT_WIDTH
            spacing=DEFAULT_GLASS_SPACING if self.kind=="cristal" else DEFAULT_HANDRAIL_SPACING if self.kind=="pasamanos" else DEFAULT_SPACING
            height=DEFAULT_TORSION_HEIGHT if self.kind=='torsion' else DEFAULT_HEIGHT
            values=take_dimensions(self.ctx,self.command,self._doc) or (height,width,spacing)
            self._height,self._width,self._spacing=values[:3]
            if self.kind=="listones":
                self._width,self._spacing=SLAT_DEPTH_M,SLAT_PITCH_M
            self._coping=values[3] if len(values)>3 else "none"
            self._base_m=values[4] if len(values)>4 else 0.
            _install_wall_axis_tab(getattr(self.ctx.services, "window", None))
            self._active=True; self._ask()
        except ValueError as exc:
            _report(self.ctx,exc); self.ctx.finish()

    def _ask(self):
        label={0:'Centro',1:'Izquierda',-1:'Derecha'}[self._alignment]
        if self.kind=='pasamanos':
            side='izquierda' if self._alignment==1 else 'derecha'
            if not self._points:
                self.prompt(f'Indica el inicio sobre la pared (pasamanos a la {side}; Tab cambia de lado):')
            else:
                self.prompt(f'Indica el siguiente vértice sobre la pared [Quitar/Cerrar] (Intro termina; pasamanos a la {side}, Tab cambia de lado):')
            return
        if not self._points:
            self.prompt(f'Indica el inicio de la barandilla (Tab: {label}):')
        elif self._arc:
            step='un punto de paso' if self._middle is None else 'el final'
            self.prompt(f'Indica {step} del arco [Recta/Quitar] (Tab: {label}):')
        else:
            options='Quitar/Cerrar' if self.kind in ('peto','listones','pasamanos') else 'Arco/Quitar/Cerrar'
            self.prompt(f'Indica el siguiente vértice [{options}] (Intro termina; Tab: {label}):')

    def cycle_wall_axis(self):
        """Reuse the wall/stair Tab event filter and refresh at a fixed cursor."""
        if not self._active: return False
        self._alignment=(1 if self._alignment==-1 else -1) if self.kind=='pasamanos' else {0:1,1:-1,-1:0}[self._alignment]
        if self.kind=='pasamanos':
            self._segment_modes=[self._alignment]*len(self._segment_modes)
        self._ask()
        if self._points:
            refresh=getattr(self.ctx.services,'_preview_now',None)
            if callable(refresh): refresh()
        return True

    def _check(self):
        if _document(self.ctx) is not self._doc: raise ValueError('Continua en el dibujo original.')
        _check_modelspace(self._doc)

    def _railing(self,points,modes,bulges):
        if self.kind=='pasamanos':
            # Clicked points lie on the wall; the axis is offset by the
            # full wall distance to the chosen side of the direction.
            modes=[self._alignment]*(len(points)-1)
            axis=aligned_centerline(points,2*self._width/self._factor,modes)
            return Railing(axis,self.kind,self._height,self._width,self._spacing,
                           coping=self._coping,base_m=self._base_m,side=self._alignment).checked(self._factor)
        width=self._width/self._factor
        # Validate clicked points before offsetting, then validate the real axis.
        points=tuple(points)
        Railing(points,self.kind,self._height,self._width,self._spacing,bulges,coping=self._coping,base_m=self._base_m).checked(self._factor)
        if any(bulges):
            axis,bulges=aligned_curves(points,bulges,width,modes)
        else:
            axis=aligned_centerline(points,width,modes)
        rail=Railing(axis,self.kind,self._height,self._width,self._spacing,bulges,coping=self._coping,base_m=self._base_m).checked(self._factor)
        if rail.kind=='peto':
            from .peto_ends import fit_ends
            rail=fit_ends(rail,points,self._doc,getattr(self.ctx.services,'index',None),self._factor)
        return rail

    def _segments(self,points,modes,bulges):
        rail=self._railing(points,modes,bulges)
        width=self._width/self._factor
        if any(rail.bulges):
            return tuple(preview_paths(outline_paths(rail.points,rail.bulges,width)))
        if rail.kind=='peto':
            from .railing_peto import paths
            rings=paths(rail,self._factor)
            if rail.coping!='none':
                rings+=paths(rail,self._factor,coping=True)
            return tuple((a,b) for ring,_ in rings for a,b in zip(ring,ring[1:]+ring[:1]))
        if rail.kind=='pasamanos':
            return tuple((a,b) for path,_c in handrail_plan_paths(rail,self._factor)
                         for a,b in zip(path,path[1:]))
        if rail.kind=='listones':
            # Keep long-run previews cheap. Final placement uses individual rectangles.
            if sum(math.dist(a,b)*self._factor for a,b in zip(rail.points,rail.points[1:])) <= 20.:
                return tuple((a,b) for ring,_ in slat_paths(rail.points,self._factor) for a,b in zip(ring,ring[1:]+ring[:1]))
        return plan_segments(rail.points,width)

    def on_point(self,point):
        if not self._active: return
        try:
            self._check(); p=_p(point)
            if self._arc and self._middle is None:
                if math.dist(p,self._points[-1])<=1e-9:
                    raise ValueError('Indica otro punto del arco.')
                self._middle=p
                self.last_point=p
                self._ask()
                return
            bulge=three_point_bulge(self._points[-1],self._middle,p) if self._arc else 0.
            candidate=self._points+[p]
            modes=self._segment_modes+([self._alignment] if self._points else [])
            bulges=self._bulges+([bulge] if self._points else [])
            if len(candidate)>=2: self._segments(candidate,modes,bulges)
            self._points=candidate; self._segment_modes=modes; self._bulges=bulges
            self._arc=False; self._middle=None
            self.last_point=p; self._ask()
        except (ValueError,TypeError,ArithmeticError) as exc: _report(self.ctx,ValueError(str(exc)))

    def _finish(self,points,modes,bulges):
        try:
            self._check()
            command=AddRailing(self._doc,self._railing(points,modes,bulges))
            self.ctx.execute(command)
        except (ValueError,ArithmeticError) as exc:
            _report(self.ctx,exc); return
        self._active=False; self.last_point=None
        self.ctx.echo(_t('Pasamanos creado en ARQ-BARANDILLAS.') if self.kind=='pasamanos' else _t('Barandilla creada en ARQ-BARANDILLAS.'))
        self.ctx.finish()

    def on_enter(self):
        if not self._active:return
        if self._arc:
            _report(self.ctx,ValueError('Completa el arco o vuelve a Recta.'))
        elif len(self._points)>=2:
            self._finish(self._points,self._segment_modes,self._bulges)
        else:self.on_cancel()

    def on_option(self,text):
        if not self._active:return False
        option=str(text).strip().lstrip('_').upper()
        if self._points and option in ('A','ARCO','ARC','R','RECTA','LINEA','LÍNEA'):
            if self.kind in ('peto','listones','pasamanos') and option in ('A','ARCO','ARC'):
                _report(self.ctx,ValueError('Este tipo de barandilla admite tramos rectos.'));return True
            self._arc=option in ('A','ARCO','ARC')
            self._middle=None
            self.last_point=self._points[-1]
            self._ask()
            return True
        if option in ('Q','QUITAR','U','UNDO') and self._points:
            if self._middle is not None:
                self._middle=None
            elif self._arc:
                self._arc=False
            else:
                self._points.pop()
                if self._segment_modes:
                    self._segment_modes.pop()
                    self._bulges.pop()
            self.last_point=self._points[-1] if self._points else None;self._ask();return True
        if option in ('C','CERRAR','CLOSE') and (len(self._points)>=3 or len(self._points)==2 and
                                              (self._middle is not None or any(self._bulges))):
            closed=len(self._points)>=3 and math.dist(self._points[0],self._points[-1])<=1e-9
            bulge=0.
            if self._arc and not closed:
                try:
                    if self._middle is None:
                        raise ValueError('Indica un punto de paso para cerrar con un arco.')
                    bulge=three_point_bulge(self._points[-1],self._middle,self._points[0])
                except ValueError as exc:
                    _report(self.ctx,exc)
                    return True
            points=self._points if closed else self._points+[self._points[0]]
            modes=self._segment_modes if closed else self._segment_modes+[self._alignment]
            bulges=self._bulges if closed else self._bulges+[bulge]
            self._finish(points,modes,bulges);return True
        return False

    def preview_segments(self,cursor):
        if not self._active or not self._points:return []
        try:
            p=_p(cursor); new=math.dist(p,self._points[-1])>1e-9
            pts=self._points+[p] if new else self._points
            modes=self._segment_modes+[self._alignment] if new else self._segment_modes
            bulge=three_point_bulge(self._points[-1],self._middle,p) if new and self._middle is not None else 0.
            bulges=self._bulges+[bulge] if new else self._bulges
            return self._segments(pts,modes,bulges) if len(pts)>1 else []
        except (ValueError,TypeError,ArithmeticError):
            return self._segments(self._points,self._segment_modes,self._bulges) if len(self._points)>1 else []

    def drawn_segments(self):
        if len(self._points)<2:return []
        return [(*a,*b) for a,b in self._segments(self._points,self._segment_modes,self._bulges)]

    def on_cancel(self):
        self._active=False;self._points=[];self._segment_modes=[];self.last_point=None;self.ctx.finish()


class GlassRailingTool(RailingTool):
    command='ARCHRAILINGGLASS'
    kind='cristal'


class PetoTool(RailingTool):
    command="ARCHRAILINGPETO"
    kind="peto"


class SeparatorSlatsTool(RailingTool):
    command='ARCHRAILINGSLATS'
    kind='listones'


class TorsionFenceTool(RailingTool):
    command='ARCHRAILINGTORSION'
    kind='torsion'


class HandrailTool(RailingTool):
    command='ARCHHANDRAIL'
    kind='pasamanos'
