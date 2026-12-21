# SPDX-License-Identifier: GPL-3.0-or-later
"""Small interactive batch tools; no observers or work on mouse movement."""
from __future__ import annotations
from .textos import _t

import math
from tools.base import Tool
from .actions import _check_modelspace
from .axis_batch_edit import (BatchAxisChange, aligned_walls, face_side,
                              normal, opening_changes, preview_changes,
                              unlocked, wall_changes)
from .axis_scene_dxf import (is_axis_projection, projection_opening_id,
                            read_scene, selected_axis_ids)
from .axis_walls import AxisWall
from .geometry import point2
from .tools import _document, _positive, _report


class AxisBatchTool(Tool):
    command = ''
    title = ''
    operation = ''
    openings = False
    source_needed = False
    modes = ()
    entity_picker = True
    target_windows_directional = True

    def start(self):
        self.name = self.command
        self._targets = {}
        self._walls, self._openings = {}, {}
        self._preview = []
        self._mode = 0
        self._source = None
        self._source_side = None
        self._value = None
        self._stage = 'source' if self.source_needed else 'targets'
        self.accepts_target_windows = not self.source_needed and self.operation != 'align'
        try:
            self.document = _document(self.ctx)
            _check_modelspace(self.document)
            self._revision = self.document.revision
            self._scene = read_scene(self.document.doc)
            if not (self._scene.openings if self.openings else self._scene.walls):
                raise ValueError('No hay elementos inteligentes editables en el dibujo activo.')
            from .tools_lines import _install_wall_axis_tab
            _install_wall_axis_tab(getattr(self.ctx.services, 'window', None))
            if self.operation in ('thickness','distance'):
                default = (next(iter(self._scene.walls)).thickness if self.operation=='thickness'
                           else .30/self._scene.metres_per_unit)
                label = ('Nuevo espesor (unidades del dibujo):' if self.operation=='thickness'
                         else 'Distancia desde extremo del eje hasta jamba próxima (unidades del dibujo):')
                answer = self.ctx.ask_text(label, f'{default:.10g}')
                if answer is None:
                    self.ctx.finish(); return
                self._value = _positive(answer)
            self._check_revision()
            if not self.source_needed:
                get = getattr(self.ctx.services,'selected_entities',None)
                if callable(get):
                    # Respect pickfirst; it can also contain unrelated native CAD.
                    ids = self._entity_keys(get(), target=True)
                    if ids:
                        try:
                            self._set_targets(dict.fromkeys(ids))
                        except (ValueError, KeyError) as exc:
                            _report(self.ctx,exc)
            self._show_prompt()
        except (ValueError, KeyError, AttributeError) as exc:
            _report(self.ctx,exc); self.ctx.finish()

    def _check_revision(self):
        if (_document(self.ctx) is not self.document or
                self.document.revision != self._revision):
            raise ValueError('El dibujo ha cambiado; cancela y repite la selección.')
        _check_modelspace(self.document)

    def _local(self, entity):
        # Never interpret owner IDs of an XREF, even if they happen to match
        # IDs in the active drawing. Native blocks/ordinary CAD are not edited.
        return (entity is not None and getattr(entity,'is_alive',False)
                and getattr(entity,'doc',None) is self.document.doc
                and entity.dxf.owner == self.document.doc.modelspace().layout_key
                and is_axis_projection(entity))

    def _entity_keys(self, entities, *, target):
        from .tools_axis_native import _selected_jambs
        entities = [e for e in entities if self._local(e)]
        if target:
            # Native target-window lookup may return locked entities. Omit
            # these from candidates; the transaction rechecks logical layers.
            entities = [e for e in entities if not self.document.doc.layers.get(e.dxf.layer).is_locked()]
        contour = [e for e in entities if not projection_opening_id(e)]
        jambs = _selected_jambs(self._scene, contour)
        if self.openings:
            ids = [projection_opening_id(e) or jambs.get(id(e)) for e in entities]
            return tuple(dict.fromkeys(k for k in ids if k is not None))
        return selected_axis_ids(self._scene, [e for e in contour if id(e) not in jambs])

    def _pick_face(self, key, entity, point):
        wall = self._scene.get(key)
        if not isinstance(wall,AxisWall):
            raise ValueError('La alineación de caras requiere muros rectos.')
        a, b = tuple(entity.dxf.start)[:2], tuple(entity.dxf.end)[:2]
        dx, dy = b[0]-a[0], b[1]-a[1]
        nx, ny = normal(wall)
        if abs(dx*nx+dy*ny) > max(self._scene.tolerance*10,math.hypot(dx,dy)*1e-8):
            raise ValueError('Selecciona una cara longitudinal, no un remate del muro.')
        midpoint = ((a[0]+b[0])/2,(a[1]+b[1])/2)
        return face_side(wall, midpoint)

    def _show_prompt(self):
        if self._stage=='source':
            self.prompt('Selecciona la cara de referencia:' if self.operation=='align' else
                        'Selecciona la carpintería de origen:' if self.openings else
                        'Selecciona el muro de origen:')
            return
        mode = f' · Tab: {self.modes[self._mode]}' if self.modes else ''
        kind = 'carpinterías' if self.openings else 'caras' if self.operation=='align' else 'muros'
        self.prompt(f'{len(self._targets)} seleccionados{mode} · Selecciona {kind} [U: retirar último/Intro: aplicar/Esc: cancelar]:')

    def _plan(self, targets, mode):
        if not targets:
            return {}, {}
        if self.openings:
            openings = opening_changes(self._scene, targets, self.operation,
                                       source_id=self._source,distance=self._value,mode=mode)
            unlocked(self.document, ['ARQ-CARPINTERIAS',*(self._scene.get(op.wall_id).layer for op in openings.values())])
            return {},openings
        if self.operation=='align':
            walls = aligned_walls(self._scene,self._source,self._source_side,targets)
        else:
            walls = wall_changes(self._scene,targets,self._value,source_id=self._source,
                                 fixed=(0,1,-1)[mode])
        unlocked(self.document, [*(self._scene.get(k).layer for k in walls),*(w.layer for w in walls.values())])
        return walls,{}

    def _set_targets(self, targets, mode=None):
        mode = self._mode if mode is None else mode
        walls, openings = self._plan(targets, mode)
        preview = preview_changes(self._scene, walls, openings)
        self._targets,self._mode = targets,mode
        self._walls,self._openings,self._preview = walls,openings,preview

    def on_point(self, point):
        try:
            self._check_revision()
            pick = getattr(self.ctx.services,'pick_entity',None)
            entity = pick(point) if callable(pick) else None
            keys = self._entity_keys([entity],target=self._stage=='targets')
            if len(keys)!=1:
                raise ValueError('Selecciona un elemento inteligente local y desbloqueado (no una planta emplazada).')
            key=keys[0]
            if self._stage=='source':
                if self.openings and (key not in self._scene.openings or self._scene.openings[key].custom_model):
                    raise ValueError('Selecciona una carpintería de catálogo no personalizada.')
                if self.operation=='align':
                    self._source_side=self._pick_face(key,entity,point2(point))
                self._source=key
                self._stage='targets'
                self.accepts_target_windows=self.operation!='align'
            else:
                targets=dict(self._targets)
                if key in targets:
                    del targets[key]
                else:
                    if key==self._source:
                        raise ValueError('El origen no se modifica.')
                    targets[key]=self._pick_face(key,entity,point2(point)) if self.operation=='align' else None
                self._set_targets(targets)
            self._show_prompt()
        except (ValueError, KeyError, AttributeError) as exc:
            _report(self.ctx,exc)

    def on_target_entities(self, entities, rect):
        if self._stage!='targets' or not self.accepts_target_windows:
            return
        try:
            self._check_revision()
            targets=dict(self._targets)
            for key in self._entity_keys(entities,target=True):
                if key!=self._source:
                    if self.shift:
                        targets.pop(key,None)
                    else:
                        targets[key]=None
            self._set_targets(targets)
            self._show_prompt()
        except (ValueError, KeyError, AttributeError) as exc:
            _report(self.ctx,exc)

    def on_option(self, text):
        if self._stage=='targets' and str(text).strip().upper() in ('U','DESHACER','RETIRAR'):
            try:
                self._check_revision()
                if self._targets:
                    targets=dict(self._targets);targets.pop(next(reversed(targets)))
                    self._set_targets(targets)
                self._show_prompt()
            except (ValueError, KeyError, AttributeError) as exc:
                _report(self.ctx,exc)
            return True
        return False

    def cycle_batch_option(self):
        if self._stage!='targets' or not self.modes:
            return False
        try:
            self._check_revision()
            self._set_targets(dict(self._targets),(self._mode+1)%len(self.modes))
            self._show_prompt()
        except (ValueError, KeyError, AttributeError) as exc:
            _report(self.ctx,exc)
        return True

    def on_key(self, key):
        return self.cycle_batch_option() if key=='Tab' else False

    def on_enter(self):
        if not self._targets:
            self.ctx.finish();return
        try:
            self._check_revision()
            cmd=BatchAxisChange(self.document,self._scene,walls=self._walls,openings=self._openings,name=self.title)
            if cmd.changed:
                self.ctx.execute(cmd)
                self.ctx.echo(_t('{a0} elementos procesados en una operación.', a0=len(self._walls) if not self.openings else len(self._openings)))
            else:
                self.ctx.echo(_t('No hay cambios que aplicar.'))
            self.ctx.finish()
        except (ValueError, KeyError, AttributeError) as exc:
            _report(self.ctx,exc)

    def preview_segments(self,cursor):
        return self._preview

    def ortho_applies(self):
        return False


class WallThicknessTool(AxisBatchTool):
    command='ARCHWALLTHICKNESS'
    title='Arquitectura: cambiar espesor de muros'
    operation='thickness'
    modes=('Eje fijo','Cara izquierda fija','Cara derecha fija')


class WallMatchTool(AxisBatchTool):
    command='ARCHWALLMATCH'
    title='Arquitectura: igualar muros'
    operation='match'
    source_needed=True
    modes=WallThicknessTool.modes


class WallAlignTool(AxisBatchTool):
    command='ARCHWALLALIGN'
    title='Arquitectura: alinear caras de muros'
    operation='align'
    source_needed=True


class OpeningMatchTool(AxisBatchTool):
    command='ARCHOPENMATCH'
    title='Arquitectura: igualar carpinterías'
    openings=True
    operation='match'
    source_needed=True


class OpeningCenterTool(AxisBatchTool):
    command='ARCHOPENCENTER'
    title='Arquitectura: centrar carpinterías'
    openings=True
    operation='center'


class OpeningDistanceTool(AxisBatchTool):
    command='ARCHOPENDISTANCE'
    title='Arquitectura: posicionar carpinterías'
    openings=True
    operation='distance'
    modes=('Desde inicio del eje','Desde final del eje')


class OpeningFlipTool(AxisBatchTool):
    command='ARCHDOORFLIP'
    title='Arquitectura: cambiar apertura de puertas'
    openings=True
    operation='flip'
    modes=('Invertir mano','Invertir cara','Invertir mano y cara')


class WallSplitTool(AxisBatchTool):
    """One-point split using the existing native BREAK axis engine."""
    command='ARCHWALLSPLIT'
    title='Arquitectura: dividir muro inteligente'
    operation='split'
    source_needed=True

    def start(self):
        super().start()
        self.accepts_target_windows=False

    def _show_prompt(self):
        self.prompt('Selecciona el muro recto que quieres dividir:' if self._stage=='source' else
                    'Indica el punto de división del muro [Esc: cancelar]:')

    def on_point(self,point):
        try:
            self._check_revision()
            if self._stage=='source':
                pick=getattr(self.ctx.services,'pick_entity',None)
                keys=self._entity_keys([pick(point) if callable(pick) else None],target=True)
                if len(keys)!=1:
                    raise ValueError('Selecciona una cara de un muro inteligente local y desbloqueado.')
                key=keys[0];wall=self._scene.get(key)
                if not isinstance(wall,AxisWall):
                    raise ValueError('Para dividir un muro curvo utiliza BREAK.')
                if any(key in (c.wall_a,c.wall_b) for c in self._scene.corner_openings.values()):
                    raise ValueError('No se admite dividir un muro con carpintería antigua de esquina.')
                self._source=key;self._stage='cut';self.entity_picker=False
                self._show_prompt();return
            if read_scene(self.document.doc).to_json()!=self._scene.to_json():
                raise ValueError('El dibujo ha cambiado; repite la selección.')
            wall=self._scene.get(self._source)
            layers=[wall.layer]
            if any(op.wall_id==wall.wall_id for op in self._scene.openings.values()):
                layers.append('ARQ-CARPINTERIAS')
            unlocked(self.document,layers)
            from .axis_break import break_axis
            from .axis_commands import AxisWallBreakChange
            parts=break_axis(wall,point2(point),point2(point),tolerance=self._scene.tolerance)
            if len(parts)!=2:
                raise ValueError('El punto de división debe estar dentro del tramo del muro.')
            self.ctx.execute(AxisWallBreakChange(self.document,wall.wall_id,parts))
            self.ctx.echo(_t('Muro dividido; carpinterías conservadas en sus tramos.'))
            self.ctx.finish()
        except (ValueError, KeyError, AttributeError) as exc:
            _report(self.ctx,exc)

    def preview_segments(self,cursor):
        if self._stage!='cut':
            return []
        wall=self._scene.get(self._source)
        nx,ny=normal(wall)
        x,y=point2(cursor)
        t=(x-wall.start[0])*ny-(y-wall.start[1])*nx
        if not 0<t<math.dist(wall.start,wall.end):
            return []
        x,y=wall.start[0]+t*ny,wall.start[1]-t*nx
        half=wall.thickness/2
        return [((x+nx*half,y+ny*half),(x-nx*half,y-ny*half))]
