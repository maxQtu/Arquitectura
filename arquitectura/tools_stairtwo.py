# SPDX-License-Identifier: GPL-3.0-or-later
from .tools_stairrun import StairRunTool
from .tools import _document, _report
from .stairrun import stair_geometry
from .stairtwo import DEFAULT_RETURN_EYE_CM, DEFAULT_TWO_EYE_CM, two_geometry, AddStairTwo


class StairTwoTool(StairRunTool):
    command='ARCHSTAIRTWO'
    return_only = False

    def start(self):
        self._turn=None
        super().start()

    def _configure_catalogue(self,values):
        self._set_eye(values,10,DEFAULT_TWO_EYE_CM)
        pattern = values[9] if len(values)>9 else None
        self._landing_pattern = None if pattern=='one' else pattern
        if self._landing_pattern is not None and self._variant is None:
            self._variant = 'complete'
        elif self._landing_pattern is None and self._variant=='complete':
            self._variant = None
        return True

    def _set_eye(self,values,index,default):
        cm = values[index] if len(values)>index else default
        self._gap = cm/100./self._factor

    def _alignment_prompt(self):
        if self._turn is not None:
            self.prompt('Escalera dos tramos: indica el final del segundo tramo (L o ida y vuelta):')
        else:
            label={0:'Eje',1:'Izquierda',-1:'Derecha'}[self._alignment]
            text='indica el inicio' if self._stage=='start' else 'indica dirección y longitud del primer tramo'
            self.prompt(f'Escalera dos tramos: {text} [Tab: {label}]:')

    def cycle_wall_axis(self):
        if self._turn is not None: return False
        return super().cycle_wall_axis()

    def on_point(self,point):
        if self._stage in ('start', 'cut'): return super().on_point(point)
        if self._stage!='end': return
        try:
            if _document(self.ctx) is not self._doc: raise ValueError('El dibujo activo ha cambiado.')
            if self._turn is None:
                stair_geometry(self._start,point,self._width,self._tread,self._alignment)
                self._turn=tuple(point[:2]); self.last_point=self._turn
                self._counter_key=None; self._alignment_prompt()
                refresh=getattr(self.ctx.services,'_preview_now',None)
                if callable(refresh): refresh()
            else:
                self._finish_second(point)
        except (ValueError,ArithmeticError) as exc: _report(self.ctx,exc)

    def _finish_second(self,point):
        self._complete(AddStairTwo,point,self._start,self._turn,point,
                       self._width,self._tread,self._gap,self._alignment)

    def _geometry(self,cursor):
        if self._turn is None: return stair_geometry(self._start,cursor,self._width,self._tread,self._alignment)[1]
        try: return self._plan_geometry(cursor)[1]
        except (ValueError,ArithmeticError): return stair_geometry(self._start,self._turn,self._width,self._tread,self._alignment)[1]

    def _two_geometry(self,cursor):
        return two_geometry(self._start,self._turn,cursor,self._width,self._tread,
                            self._gap,self._alignment,landing_pattern=self._landing_pattern,
                            return_only=self.return_only)

    def _plan_geometry(self, cursor):
        n,m,_,lines = self._two_geometry(cursor)
        return (n, m), lines

    def _make_plan(self,cursor):
        from .stair_plan import StairPlan
        counts,lines = self._plan_geometry(cursor)
        return StairPlan(lines,counts,self._width,self._tread,landing_pattern=self._landing_pattern)

    def _run_counter_text(self,cursor):
        if self._turn is None: return super()._run_counter_text(cursor)
        try:
            n,m,reverse,_ = self._two_geometry(cursor)
            if self._landing_pattern is not None:
                from .stair_winders import division_count
                parts = division_count(self._landing_pattern)
                return (f'<b>{n+m+parts+1} peldaños</b><br>'
                        f'Tramo 1: {n} · Giro: {parts} · Tramo 2: {m+1}')
            return (f'<b>{n+m+2} peldaños</b><br>Tramo 1: {n+1} · Tramo 2: {m+1}<br>'
                    f'{"Ida y vuelta" if reverse else "En L"} · Meseta: {self._width*self._factor:.2f} m')
        except (ValueError,ArithmeticError): return '<b>Indica el segundo tramo</b>'


class StairPlanTwoTool(StairTwoTool):
    command = "ARCHSTAIR2DTWO"
    plan_only = True


class StairWinderTool(StairTwoTool):
    command = 'ARCHSTAIRWINDER'
    return_only = True
    eye_index = 10

    def _configure_catalogue(self, values):
        from .stair_winders import PATTERNS
        self._set_eye(values,self.eye_index,DEFAULT_RETURN_EYE_CM)
        if len(values)>9:
            self._landing_pattern = values[9]
        else:
            labels = [label for label,_ in PATTERNS]
            choice = self.ctx.ask_choice('División del descanso',labels,labels[0])
            if choice not in labels:
                return False
            self._landing_pattern = dict(PATTERNS)[choice]
        if self._variant is None:
            self._variant = 'complete'
        return True

    def _alignment_prompt(self):
        if self._turn is not None:
            self.prompt('Escalera ida y vuelta: marca el final del tramo de vuelta por el lado deseado:')
        else:
            super()._alignment_prompt()

    def _finish_second(self, point):
        self._complete(None,point)

    def _geometry(self, cursor):
        if self._turn is None:
            return super()._geometry(cursor)
        try:
            return self._plan_geometry(cursor)[1]
        except (ValueError,ArithmeticError):
            return stair_geometry(self._start,self._turn,self._width,self._tread,self._alignment)[1]

    def _run_counter_text(self,cursor):
        from .stair_winders import division_count
        if self._turn is None:
            return super()._run_counter_text(cursor)
        try:
            (n,m),_ = self._plan_geometry(cursor)
        except (ValueError,ArithmeticError):
            return '<b>Indica el tramo de vuelta</b>'
        parts = division_count(self._landing_pattern)
        return (f'<b>{n+m+parts+1} peldaños</b><br>'
                f'Tramo 1: {n} · Giro: {parts} · Tramo 2: {m+1}')


class StairPlanWinderTool(StairWinderTool):
    command = 'ARCHSTAIR2DWINDER'
    plan_only = True
