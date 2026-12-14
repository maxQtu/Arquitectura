# SPDX-License-Identifier: GPL-3.0-or-later
import math
from .tools_stairtwo import StairTwoTool, StairWinderTool
from .tools import _document,_report
from .stairrun import stair_geometry
from .stairtwo import two_geometry
from .stairthree import three_geometry, AddStairThree, return_three_geometry
from .stair_winders import three_landing_patterns, division_count

class StairThreeTool(StairTwoTool):
    command='ARCHSTAIRTHREE'
    def start(self):
        self._second=None
        super().start()
    def _configure_catalogue(self, values):
        first, second = values[9:11] if len(values)>10 else (None,None)
        self._landing_pattern,self._exit_pattern = three_landing_patterns(first,second)
        if self._landing_pattern is not None and self._variant is None:
            self._variant = 'complete'
        elif self._landing_pattern is None and self._variant=='complete':
            self._variant = None
        return True
    def _alignment_prompt(self):
        if self._second is not None:
            self.prompt('Escalera tres tramos: indica el final del tercer tramo:')
        elif self._turn is not None:
            self.prompt('Escalera tres tramos: indica el segundo tramo perpendicular:')
        else:
            label={0:'Eje',1:'Izquierda',-1:'Derecha'}[self._alignment]
            text='indica el inicio' if self._stage=='start' else 'indica el final del primer tramo'
            self.prompt(f'Escalera tres tramos: {text} [Tab: {label}]:')
    def _second_point(self,point):
        x,y=self._start; dx,dy=self._turn[0]-x,self._turn[1]-y
        d=math.hypot(dx,dy); ux,uy=dx/d,dy/d
        n,_=stair_geometry(self._start,self._turn,self._width,self._tread,self._alignment)
        off=self._alignment*self._width/2
        r=-(point[0]-x)*uy+(point[1]-y)*ux
        a=n*self._tread+self._width/2
        return x+ux*a-uy*r,y+uy*a+ux*r
    def _partial(self,point):
        p=self._second_point(point)
        n,m,rev,lines=two_geometry(self._start,self._turn,p,self._width,self._tread,.20/self._factor,self._alignment,
                                   landing_pattern=self._landing_pattern)
        if m*self._tread<.20/self._factor-1e-9*self._tread: raise ValueError('Hueco central mínimo: 20 cm.')
        return n,m,lines,p
    def on_point(self,point):
        if self._turn is None or self._stage != "end": return super().on_point(point)
        try:
            if _document(self.ctx) is not self._doc: raise ValueError('El dibujo activo ha cambiado.')
            if self._second is None:
                n,m,lines,p=self._partial(point)
                self._second=p; self.last_point=p; self._counter_key=None; self._alignment_prompt()
                refresh=getattr(self.ctx.services,'_preview_now',None)
                if callable(refresh): refresh()
            else:
                self._complete(AddStairThree, point, self._start, self._turn, self._second,
                               point, self._width, self._tread, .20/self._factor, self._alignment)
        except (ValueError,ArithmeticError) as exc: _report(self.ctx,exc)
    def _geometry(self,cursor):
        if self._turn is None: return super()._geometry(cursor)
        try:
            if self._second is None: return self._partial(cursor)[2]
            return self._plan_geometry(cursor)[1]
        except (ValueError,ArithmeticError):
            if self._second is not None: return self._partial(self._second)[2]
            return stair_geometry(self._start,self._turn,self._width,self._tread,self._alignment)[1]
    def _plan_geometry(self, cursor):
        n, m, k, lines = three_geometry(self._start, self._turn, self._second, cursor,
                                       self._width, self._tread, .20/self._factor, self._alignment,
                                       landing_pattern=self._landing_pattern,exit_landing_pattern=self._exit_pattern)
        return (n, m, k), lines

    def _make_plan(self, cursor):
        from .stair_plan import StairPlan
        counts,lines = self._plan_geometry(cursor)
        return StairPlan(lines,counts,self._width,self._tread,landing_pattern=self._landing_pattern,
                         exit_landing_pattern=self._exit_pattern)

    def _run_counter_text(self,cursor):
        if self._turn is None: return super()._run_counter_text(cursor)
        try:
            if self._second is None:
                n,m,_,_=self._partial(cursor); counts=(n+1,m+1)
                patterns=(self._landing_pattern,)
            else:
                counts=tuple(n+1 for n in self._plan_geometry(cursor)[0])
                patterns=(self._landing_pattern,self._exit_pattern)
            extras = tuple(division_count(p)-1 for p in patterns if p is not None)
            details = ' · '.join(f'Tramo {i+1}: {v}' for i,v in enumerate(counts))
            if any(extras):
                details += '<br>' + ' · '.join(f'Descanso {i+1}: +{v}' for i,v in enumerate(extras) if v)
            else:
                details += f'<br>Meseta: {self._width*self._factor:.2f} m'
            return f'<b>{sum(counts)+sum(extras)} peldaños</b><br>{details}'
        except (ValueError,ArithmeticError): return '<b>Indica un tramo válido</b>'


class StairPlanThreeTool(StairThreeTool):
    command = "ARCHSTAIR2DTHREE"
    plan_only = True


class StairWinderThreeTool(StairWinderTool):
    command = 'ARCHSTAIRWINDERTHREE'
    eye_index = 11

    def start(self):
        self._second = None
        super().start()

    def _configure_catalogue(self, values):
        if not super()._configure_catalogue(values):
            return False
        if len(values)>10:
            self._exit_pattern = values[10]
        else:
            keys = ('one','two','three-entry','four','five','six')
            labels = [str(n) for n in range(1,7)]
            choice = self.ctx.ask_choice('Partes del segundo descanso',labels,'2')
            if choice not in labels:
                return False
            self._exit_pattern = keys[labels.index(choice)]
        return True

    def _alignment_prompt(self):
        if self._second is not None:
            self.prompt('Marca el final del tercer tramo por el exterior. Marca el borde del descanso para terminar ahí:')
        elif self._turn is not None:
            self.prompt('Marca el final del tramo de vuelta y el lado por el que gira:')
        else:
            super()._alignment_prompt()

    def _finish_second(self, point):
        if self._second is None:
            self._plan_geometry(point)
            self._second = tuple(point[:2])
            self.last_point = self._second
            self._counter_key = None
            self._alignment_prompt()
            refresh = getattr(self.ctx.services,'_preview_now',None)
            if callable(refresh):
                refresh()
        else:
            self._complete(None,point)

    def _plan_geometry(self, cursor):
        if self._second is None:
            return super()._plan_geometry(cursor)
        n,m,k,lines = return_three_geometry(self._start,self._turn,self._second,cursor,self._width,
                            self._tread,self._alignment,landing_pattern=self._landing_pattern,
                            exit_landing_pattern=self._exit_pattern,gap=self._gap)
        return (n,m,k),lines

    def _make_plan(self, cursor):
        from .stair_plan import StairPlan
        counts,lines = self._plan_geometry(cursor)
        return StairPlan(lines,counts,self._width,self._tread,landing_pattern=self._landing_pattern,
                         exit_landing_pattern=self._exit_pattern)

    def _geometry(self, cursor):
        if self._second is None:
            return super()._geometry(cursor)
        try:
            return self._plan_geometry(cursor)[1]
        except (ValueError,ArithmeticError):
            return super()._plan_geometry(self._second)[1]

    def _run_counter_text(self,cursor):
        if self._second is None:
            return super()._run_counter_text(cursor)
        try:
            plan = self._make_plan(cursor)
            n,m,k = plan.counts
            return f'<b>{plan.riser_count} peldaños</b><br>Rectos: {n} · {m} · {k}'
        except (ValueError,ArithmeticError):
            return '<b>Indica la salida por el exterior</b>'


class StairPlanWinderThreeTool(StairWinderThreeTool):
    command = 'ARCHSTAIR2DWINDERTHREE'
    plan_only = True
