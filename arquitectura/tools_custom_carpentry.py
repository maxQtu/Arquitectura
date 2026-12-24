# SPDX-License-Identifier: GPL-3.0-or-later
"""Three-view interactive definition, leaving the source DXF untouched."""
from .textos import _t
from tools.base import Tool
from .tools import _document, _report
from .actions import _check_modelspace
from .annotations import unit_factor
from .geometry import point2
from .custom_carpentry import (entity_segments, plan_reference, view_reference,
                              build_model, model, BASE_COMMANDS)


class CustomCarpentryTool(Tool):
    wants_selection=True
    modifies_selection=False

    def start(self):
        self.name='ARCHCUSTOMCARPENTRY'
        self.view='plan'
        self.stage='select'
        self.refs=[]
        self.views={}
        host=getattr(self.ctx.services,'window',None)
        self.category=getattr(host,'_arquitectura_custom_category',None)
        if host is not None:
            host._arquitectura_custom_category=None
        try:
            self.document=_document(self.ctx)
            _check_modelspace(self.document)
            from core.units import insunits, MM_PER_INSUNIT
            code=insunits(self.document.doc)
            if not code or code not in MM_PER_INSUNIT:
                raise ValueError('Define las unidades del DXF (por ejemplo m, cm o mm) antes de crear el modelo.')
            self.factor=unit_factor(self.document)
        except (ValueError,AttributeError) as exc:
            _report(self.ctx,exc)
            self.ctx.finish()

    def selection_prompt(self):
        label={'plan':'PLANTA','elevation':'ALZADO','section':'SECCIÓN'}[self.view]
        return f'Selecciona únicamente los trazos de {label} de la carpintería (Intro para confirmar; Esc cancela):'

    def on_selection(self,entities):
        try:
            self.lines=entity_segments(entities,self.factor)
        except (ValueError,TypeError,AttributeError,RuntimeError,NotImplementedError) as exc:
            _report(self.ctx,exc)
            self.ctx.finish()
            return
        self.stage='refs'
        self.refs=[]
        self._ask_point()

    def _ask_point(self):
        prompts={
            'plan':('PLANTA: jamba inicial P1 en el eje del hueco:',
                    'PLANTA: jamba final P2 en el mismo eje:',
                    'PLANTA: punto hacia la cara de referencia/apertura:'),
            'elevation':('ALZADO: esquina inferior izquierda del hueco:',
                         'ALZADO: esquina superior derecha del hueco:'),
            'section':('SECCIÓN: esquina inferior izquierda del hueco (lado de la cara de referencia):',
                       'SECCIÓN: esquina superior derecha del hueco (espesor del muro y altura del alzado, sin incluir las guías):'),
        }
        self.prompt(prompts[self.view][len(self.refs)])

    def ortho_applies(self):
        return False

    def on_point(self,point):
        if self.stage!='refs': return
        p=point2(point)
        self.refs.append(p)
        n=3 if self.view=='plan' else 2
        if len(self.refs)<n:
            self._ask_point();return
        try:
            if self.view=='plan':
                self.views[self.view]=plan_reference(self.lines,*self.refs)
            else:
                self.views[self.view]=view_reference(self.lines,*self.refs,section=self.view=='section')
        except ValueError as exc:
            _report(self.ctx,exc)
            self.refs=[]
            self._ask_point()
            return
        if self.view=='section':
            self._save();return
        self.view='elevation' if self.view=='plan' else 'section'
        self.stage='select'
        self.refs=[]
        services=self.ctx.services
        if not hasattr(services,'request_selection'):
            _report(self.ctx,ValueError('El visor no permite solicitar la siguiente selección.'))
            self.ctx.finish();return
        services.clear_selection()
        services.request_selection()

    def preview_segments(self,cursor):
        if self.stage=='refs' and self.refs:
            return [(a,b) for a,b in zip(self.refs,self.refs[1:]+[point2(cursor)])]
        return []

    def on_enter(self):
        # Enter must never accept an unspecified insertion reference.
        if self.stage=='refs': self._ask_point()

    def _save(self):
        from .carpentry_catalog import load_catalog,save_catalog,validate_type
        try:
            families={'Puerta':'door','Ventana':'window','Ventanal':'floor'}
            choices=['Puerta'] if self.category=='door' else ['Ventana','Ventanal'] if self.category=='glazing' else list(families)
            family=choices[0] if len(choices)==1 else self.ctx.ask_choice('Familia de carpintería',choices,choices[0])
            if family is None:return
            group=families[family]
            name=self.ctx.ask_text('Nombre de la nueva carpintería:',family+' personalizada')
            if name is None:return
            modes=['Medidas fijas (sin deformación)','Redimensionable (escala de los trazos)']
            mode=self.ctx.ask_choice('Modo dimensional:',modes,modes[0])
            if mode is None:return
            payload=build_model(name,group,mode==modes[1],self.views['plan'],self.views['elevation'],self.views['section'],self.factor)
            data=model(payload)
            sill=self.ctx.ask_text('Altura desde suelo terminado en metros:','1.10' if group=='window' else '0.00')
            if sill is None:return
            kind='door' if group=='door' else 'glazing'
            entry=validate_type(dict(name=data['name'],command=BASE_COMMANDS[group],width_cm=data['width_m']*100,
                height_m=data['height_m'],sill_m=float(sill.replace(',','.')),custom_model=payload),kind)
            items=load_catalog(kind)
            save_catalog(kind,[*items,entry])
            self.ctx.echo(_t('{a0}: modelo guardado ({a1:.3f} × {a2:.3f} m; muro {a3:.3f} m). Abre el catálogo para insertarlo.', a0=data['name'], a1=data['width_m'], a2=data['height_m'], a3=data['depth_m']))
        except (ValueError,TypeError,KeyError,OSError) as exc:
            _report(self.ctx,exc)
        finally:
            self.stage='done'
            self.ctx.finish()
