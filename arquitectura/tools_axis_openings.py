# SPDX-License-Identifier: GPL-3.0-or-later
"""First safe axis-opening integration: straight walls only.

These tools create architectural voids directly in the authoritative scene;
legacy carpentry face cutting is deliberately not used for axis projections.
"""
from __future__ import annotations
from .textos import _t

import math

from core.commands import Command
from tools.base import Tool
from .axis_commands import pick_straight_wall_for_opening
from .axis_scene import WallScene
from .axis_scene_dxf import read_scene, read_opening_preview_scene, write_scene
from .actions import _check_modelspace
from .tools import _document, _report
from .geometry import point2
from .carpentry_placement_preview import OpeningPlacementPreview
from .carpentry_reference import LABELS, next_reference, reference_hand, reflected_hand


class AxisOpeningChange(Command):
    name = 'Arquitectura: hueco inteligente en muro'
    needs_regen = True

    def __init__(self, document, wall_id=None, point=None, width=0.9, kind='door', *, remove_id=None, edit_id=None, changes=None, catalog_command='', handing='left', side=1, frame_width=None,
                 frame_depth=None, leaf_thickness=None, corner_remove_id=None, corner_edit_id=None,
                 sill_m=None, height_m=None, custom_model="", shutter=False, type_name=""):
        _check_modelspace(document)
        self.space(document)
        self.wall_id = wall_id
        self.point = tuple(point[:2]) if point is not None else None
        self.width = float(width)
        self.kind = kind
        self.catalog_command = catalog_command
        self.handing = handing
        self.side = side
        self.frame_width = frame_width
        self.frame_depth = frame_depth
        self.leaf_thickness = leaf_thickness
        self.sill_m, self.height_m = sill_m, height_m
        self.custom_model = custom_model
        self.shutter = shutter
        self.type_name = type_name
        self.corner_remove_id=corner_remove_id
        self.corner_edit_id=corner_edit_id
        self.remove_id = remove_id
        self.edit_id = edit_id
        self.changes = changes or {}
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('Hueco ya aplicado')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            if self.corner_remove_id is not None:
                scene.delete_corner_opening(self.corner_remove_id)
            elif self.corner_edit_id is not None:
                scene.edit_corner_opening(self.corner_edit_id,**self.changes)
            elif self.remove_id is not None:
                scene.delete_opening(self.remove_id)
            elif self.edit_id is not None:
                scene.edit_opening(self.edit_id, **self.changes)
            else:
                wall = scene.get(self.wall_id)
                if not hasattr(wall, 'start'):
                    raise ValueError('Solo muros rectos admitidos')
                dx, dy = wall.end[0]-wall.start[0], wall.end[1]-wall.start[1]
                length2 = dx*dx+dy*dy
                station = ((self.point[0]-wall.start[0])*dx +
                           (self.point[1]-wall.start[1])*dy)/length2
                scene.add_opening(self.wall_id, station, self.width, self.kind,
                                  catalog_command=self.catalog_command,
                                  handing=self.handing, side=self.side,
                                  frame_width=self.frame_width, frame_depth=self.frame_depth,
                                  leaf_thickness=self.leaf_thickness,
                                  sill_m=self.sill_m, height_m=self.height_m, custom_model=self.custom_model,
                                  shutter=self.shutter, type_name=self.type_name)
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('El dibujo ha cambiado antes de rehacer')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('El dibujo ha cambiado antes de deshacer')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


def preview_axis_opening(scene, wall_id, point, width, kind, *,
                         catalog_command='', handing='left', side=1,
                         frame_width=None, frame_depth=None, leaf_thickness=None, sill_m=None,
                         height_m=None, custom_model="", shutter=False, type_name=""):
    """Preview generated symbol and jambs using the exact persistent engine.

    A read-only candidate guards against mutating the model or its history.
    Return no valid strokes for a point where final insertion would fail.
    The placement tool may display a separate, noncommittable red glyph.
    """
    try:
        wall = scene.get(wall_id)
        dx, dy = wall.end[0]-wall.start[0], wall.end[1]-wall.start[1]
        length2 = dx*dx+dy*dy
        station=((point[0]-wall.start[0])*dx+(point[1]-wall.start[1])*dy)/length2
        # Legacy corner records need the original transaction checks.
        if scene.corner_openings:
            ghost=WallScene.from_json(scene.to_json())
            ghost.metres_per_unit = scene.metres_per_unit
            validate=ghost.add_opening
        else:
            ghost=scene
            validate=scene._opening_candidate
        prepared = getattr(scene, '_opening_preview_data', None)
        options = {'_preview_data': prepared} if prepared is not None and not scene.corner_openings else {}
        op=validate(wall_id, station, width, kind,
                             catalog_command=catalog_command, handing=handing,
                             side=side, frame_width=frame_width,
                             frame_depth=frame_depth,leaf_thickness=leaf_thickness,
                             sill_m=sill_m,height_m=height_m,custom_model=custom_model,shutter=shutter,
                             type_name=type_name, **options)
        result=[(a,b) for a,b,_,oid in ghost.opening_symbols(with_owner=True, candidate=op)
                if oid==op.opening_id]
        ux,uy=dx/math.sqrt(length2),dy/math.sqrt(length2)
        nx,ny=-uy,ux
        for v in (station*math.sqrt(length2)-width/2,
                  station*math.sqrt(length2)+width/2):
            result.append(((wall.start[0]+ux*v-nx*wall.thickness/2,
                            wall.start[1]+uy*v-ny*wall.thickness/2),
                           (wall.start[0]+ux*v+nx*wall.thickness/2,
                            wall.start[1]+uy*v+ny*wall.thickness/2)))
        return result
    except (ValueError, KeyError, TypeError, ZeroDivisionError, OverflowError):
        return []


def opening_face_from_pick(wall, point):
    """Window/ventanal reference: near first face, centre, opposite face.

    A click on the axis selects centered glazing, while clicks on either
    physical wall face choose the actual facade. This is independent of the
    axis direction on screen and never scales profile depth with wall width.
    """
    dx=wall.end[0]-wall.start[0]; dy=wall.end[1]-wall.start[1]
    length=math.hypot(dx,dy)
    if length<=0:raise ValueError('Eje de muro de longitud nula')
    signed=((point[0]-wall.start[0])*(-dy)+
            (point[1]-wall.start[1])*dx)/length
    return 0 if abs(signed)<wall.thickness*.12 else (1 if signed>0 else -1)


def next_window_reference(mode):
    """Compatibility entry point for the common four-state TAB cycle."""
    return next_reference(mode)


def opening_face_for_confirmation(wall, point):
    """Pick a real side with the mouse; do not silently accept the centreline."""
    dx=wall.end[0]-wall.start[0]
    dy=wall.end[1]-wall.start[1]
    length=math.hypot(dx,dy)
    if length<=0:raise ValueError('Eje de muro de longitud nula')
    signed=((point[0]-wall.start[0])*(-dy)+
            (point[1]-wall.start[1])*dx)/length
    if abs(signed)<=max(wall.thickness*.02,1e-9):
        raise ValueError('Mueve el cursor hacia la cara interior o exterior del muro y haz clic')
    return 1 if signed>0 else -1


def opening_center_from_reference(wall, point, width, mode=0):
    """Keep the selected jamb or centre (including reflected centre) at the clicked station."""
    dx=wall.end[0]-wall.start[0];dy=wall.end[1]-wall.start[1]
    length=math.hypot(dx,dy)
    if length<=0:raise ValueError('Eje de muro de longitud nula')
    ux,uy=dx/length,dy/length
    station=(point[0]-wall.start[0])*ux+(point[1]-wall.start[1])*uy
    if mode==1:station+=width/2
    elif mode==2:station-=width/2
    return (wall.start[0]+station*ux,wall.start[1]+station*uy)


class AxisOpeningTool(OpeningPlacementPreview, Tool):
    kind = 'door'

    def start(self):
        self.name = 'ARCHAXISDOOR' if self.kind == 'door' else 'ARCHAXISWINDOW'
        try:
            self.document = _document(self.ctx)
            _check_modelspace(self.document)
            from .tools_lines import _default_scale
            scale = _default_scale(self.ctx, self.document)
            if scale is None:
                self.ctx.finish()
                return
            self.width = (0.90 if self.kind == 'door' else 1.20) / scale
        except (ValueError, AttributeError) as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self._insert_ref_mode=1  # left/start jamb by default
        self._insert_handing="left"
        self._insert_stage='pick_wall' if self.kind=='window' else None
        self._insert_wall_id=None
        self._insert_center=None
        # Legacy attribute remains harmless for files created by dev22.
        self._insert_face_override=None
        try:
            from .tools_lines import _install_wall_axis_tab
            services=getattr(self.ctx,'services',None)
            _install_wall_axis_tab(getattr(services,'window',None))
        except (ImportError,AttributeError):
            pass
        self._opening_prompt()

    def _opening_prompt(self):
        if self.kind=='window':
            stage=getattr(self,'_insert_stage','pick_wall')
            labels=LABELS
            if stage=='pick_wall':
                self.prompt('Selecciona un muro inteligente recto para insertar la ventana:')
            elif stage=='axis_center':
                self.prompt('Indica posicion de ventana (TAB: posicion y simetria; actual {mode}):',
                            mode=labels[getattr(self,'_insert_ref_mode',0)])
            elif stage=='axis_side':
                self.prompt('Mueve el raton hacia la cara interior o exterior del muro y haz clic (TAB: simetria):')
            return
        labels=LABELS
        mode=getattr(self,'_insert_ref_mode',0)
        self.prompt('Indica punto de insercion (TAB: posicion y simetria; {mode}), ancho {value:g}:',
                    mode=labels[mode],value=self.width)

    def cycle_carpentry_side(self):
        # Tab is for the *longitudinal* reference. The wall face is chosen
        # later using the mouse, never through a keyboard toggle.
        return False

    def cycle_carpentry_reference(self):
        stage=getattr(self,'_catalog_door_stage',None)
        if stage=='side':
            self._catalog_handing=reflected_hand(self._catalog_handing)
            self.ctx.echo(_t('Orientacion longitudinal invertida.'))
            return True
        if self.kind=='window':
            stage=getattr(self,'_insert_stage',None)
            if stage=='axis_side':
                self._insert_handing=reflected_hand(self._insert_handing)
                self.ctx.echo(_t('Orientacion longitudinal invertida.'))
                return True
            if stage!='axis_center':return False
        self._insert_ref_mode=next_reference(getattr(self,'_insert_ref_mode',1))
        self._insert_handing=reference_hand(self._insert_ref_mode)
        self.ctx.echo(_t('Referencia de carpinteria: ')+LABELS[self._insert_ref_mode])
        self._opening_prompt()
        return True

    def _picked_entity(self, point):
        services=getattr(self.ctx,'services',None)
        pick=getattr(services,'pick_entity',None)
        if not callable(pick):return None
        try:return pick(point)
        except (AttributeError,TypeError,ValueError):return None

    def on_point(self, point):
        try:
            p=point2(point)
            scene=read_scene(self.document.doc)
            if self.kind=='window':
                stage=getattr(self,'_insert_stage','pick_wall')
                if stage=='pick_wall':
                    wall_id=pick_straight_wall_for_opening(scene,p,entity=self._picked_entity(p))
                    if wall_id is None:
                        raise ValueError('Selecciona una cara de un muro inteligente recto')
                    self._insert_wall_id=wall_id
                    self._insert_stage='axis_center'
                    self._opening_prompt()
                    return
                wall=scene.get(self._insert_wall_id)
                if stage=='axis_center':
                    center=opening_center_from_reference(wall,p,self.width,
                                                        getattr(self,'_insert_ref_mode',0))
                    # Non-destructive validation before the final face pick.
                    if not preview_axis_opening(scene,self._insert_wall_id,center,self.width,'window',
                            catalog_command=getattr(self,'catalog_command',''),
                            handing=getattr(self,'_insert_handing','left'),
                            frame_width=getattr(self,'frame_width',None),
                            frame_depth=getattr(self,'frame_depth',None)):
                        raise ValueError('La ventana no cabe en esa posicion del muro')
                    self._insert_center=center
                    self._insert_stage='axis_side'
                    self._opening_prompt()
                    return
                if stage=='axis_side':
                    face=opening_face_for_confirmation(wall,p)
                    self.ctx.execute(AxisOpeningChange(self.document,self._insert_wall_id,
                        self._insert_center,self.width,'window',side=face,
                        handing=getattr(self,'_insert_handing','left'),
                        catalog_command=getattr(self,'catalog_command',''),
                        frame_width=getattr(self,'frame_width',None),
                        frame_depth=getattr(self,'frame_depth',None)))
                    self.ctx.echo(_t('Ventana asociada al muro; posicion y cara confirmadas.'))
                    self.ctx.finish()
                    return
                raise ValueError('Etapa de insercion desconocida')
            wall_id=pick_straight_wall_for_opening(scene,p,entity=self._picked_entity(p))
            if wall_id is None:
                raise ValueError('No se detecta un muro inteligente recto en ese punto. Haz clic sobre una de sus caras; si el muro es de lineas CAD normales, debe crearse como muro inteligente.')
            wall=scene.get(wall_id)
            center=opening_center_from_reference(wall,p,self.width,
                                                  getattr(self,'_insert_ref_mode',0))
            self.ctx.execute(AxisOpeningChange(self.document,wall_id,center,
                                               self.width,self.kind,side=1,
                                               handing=getattr(self,"_insert_handing","left")))
            self.ctx.echo(_t('Hueco asociado al eje del muro; regenerado.'))
            self.ctx.finish()
        except (ValueError,KeyError) as exc:
            _report(self.ctx,exc)

    def _placement_segments(self, cursor):
        if self.kind == 'window' and getattr(self, '_insert_stage', 'pick_wall') == 'pick_wall':
            return []
        try:
            p=point2(cursor)
            scene=read_opening_preview_scene(self, self.document.doc)
            if self.kind=='window':
                stage=getattr(self,'_insert_stage','pick_wall')
                wall_id=self._insert_wall_id
                wall=scene.get(wall_id)
                if stage=='axis_center':
                    center=opening_center_from_reference(wall,p,self.width,
                                                        getattr(self,'_insert_ref_mode',0))
                    face=1
                elif stage=='axis_side':
                    center=self._insert_center
                    try:face=opening_face_for_confirmation(wall,p)
                    except ValueError:face=1
                else:return []
                return self._axis_placement(scene,wall_id,center,self.width,'window',
                    catalog_command=getattr(self,'catalog_command',''),
                    custom_model=getattr(self,'custom_model',''),
                    sill_m=getattr(self,'sill_m',None) if getattr(self,'custom_model','') else None,
                    height_m=getattr(self,'height_m',None) if getattr(self,'custom_model','') else None,side=face,
                    handing=getattr(self,'_insert_handing','left'),
                    frame_width=getattr(self,'frame_width',None),
                    frame_depth=getattr(self,'frame_depth',None))
            host=pick_straight_wall_for_opening(scene,p,entity=self._picked_entity(p))
            if host is None:return []
            wall=scene.get(host)
            center=opening_center_from_reference(wall,p,self.width,
                                                  getattr(self,'_insert_ref_mode',0))
            return self._axis_placement(scene,host,center,self.width,self.kind,
                catalog_command=getattr(self,'catalog_command',''),
                    custom_model=getattr(self,'custom_model',''),
                    sill_m=getattr(self,'sill_m',None) if getattr(self,'custom_model','') else None,
                    height_m=getattr(self,'height_m',None) if getattr(self,'custom_model','') else None,
                handing=getattr(self,'_insert_handing',getattr(self,'handing','left')),side=getattr(self,'side',1),
                frame_width=getattr(self,'frame_width',None),
                frame_depth=getattr(self,'frame_depth',None),
                leaf_thickness=getattr(self,'leaf_thickness',None))
        except (ValueError,AttributeError,KeyError,TypeError):
            return []

    def on_enter(self):
        self.ctx.finish()


class AxisDoorTool(AxisOpeningTool):
    kind = 'door'


class AxisWindowTool(AxisOpeningTool):
    kind = 'window'


class AxisOpeningDeleteTool(Tool):
    def start(self):
        self.name = 'ARCHAXISOPENDELETE'
        try:
            self.document = _document(self.ctx)
            _check_modelspace(self.document)
        except (ValueError, AttributeError) as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self._ask_next()

    def _ask_next(self):
        self.prompt('Selecciona otra carpinteria inteligente para eliminar (Esc: salir):')

    def on_point(self, point):
        try:
            p = point2(point)
            scene = read_scene(self.document.doc)
            matches=[]
            for co in scene.corner_openings.values():
                from .axis_corner_openings import geometry
                vertex,*_=geometry(scene,co)
                distance=math.dist(p,vertex)
                if distance<=max(co.width_a,co.width_b)*.8:
                    matches.append((distance,co.opening_id))
            for opening in scene.openings.values():
                wall = scene.get(opening.wall_id)
                x = wall.start[0] + (wall.end[0]-wall.start[0])*opening.station
                y = wall.start[1] + (wall.end[1]-wall.start[1])*opening.station
                distance = math.dist(p, (x,y))
                if distance <= max(opening.width/2, wall.thickness):
                    matches.append((distance, opening.opening_id))
            if len(matches) != 1:
                raise ValueError('Selecciona el centro de un unico hueco inteligente')
            target=matches[0][1]
            self.ctx.execute(AxisOpeningChange(self.document,
                corner_remove_id=target if target in scene.corner_openings else None,
                remove_id=target if target in scene.openings else None))
            self.ctx.echo(_t('Hueco eliminado; las caras del muro se han reconstruido.'))
            # Conservar la orden activa: la siguiente seleccion lee la escena
            # regenerada, sin guardar referencias a entidades DXF obsoletas.
            self._ask_next()
        except (ValueError, KeyError) as exc:
            _report(self.ctx, exc)
            self._ask_next()

    def on_enter(self):
        # El borrado continuo termina solo mediante Esc; Intro no desactiva.
        self._ask_next()


def _opening_at(scene, point):
    """Resolve only a nearby opening center, never arbitrary projection lines."""
    matches = []
    for co in scene.corner_openings.values():
        from .axis_corner_openings import geometry
        vertex,*_=geometry(scene,co)
        distance=math.dist(point,vertex)
        if distance<=max(co.width_a,co.width_b)*.8:
            matches.append((distance,co.opening_id))
    for opening in scene.openings.values():
        wall = scene.get(opening.wall_id)
        x = wall.start[0] + (wall.end[0] - wall.start[0])*opening.station
        y = wall.start[1] + (wall.end[1] - wall.start[1])*opening.station
        distance = math.dist(point, (x, y))
        if distance <= max(opening.width/2, wall.thickness):
            matches.append((distance, opening.opening_id))
    if not matches:
        raise ValueError('No se ha encontrado una carpinteria inteligente')
    matches.sort()
    if len(matches)>1 and abs(matches[1][0]-matches[0][0]) < 1e-7:
        raise ValueError('Seleccion ambigua entre varios huecos')
    return matches[0][1]


def _edit_opening_dialog(document, opening, wall):
    from PySide6.QtWidgets import (QApplication, QWidget, QDialog,
                                   QDoubleSpinBox, QComboBox, QDialogButtonBox, QFormLayout, QLineEdit)
    from .window_shutters import shutter_checkbox
    parent = QApplication.activeWindow()
    dlg = QDialog(parent if isinstance(parent, QWidget) else None)
    dlg.setWindowTitle(_t('Editar puerta inteligente') if opening.kind=='door' else _t('Editar ventana inteligente'))
    form = QFormLayout(dlg)
    fields = form.parentWidget()
    length = math.dist(wall.start, wall.end)
    width = QDoubleSpinBox(fields)
    width.setDecimals(5); width.setRange(.00001, 1000000.0)
    width.setValue(opening.width)
    form.addRow(_t('Anchura (unidades del dibujo)'), width)
    station = QDoubleSpinBox(fields)
    station.setDecimals(5); station.setRange(.00001, max(.00002,length))
    station.setValue(opening.station*length)
    form.addRow(_t('Distancia desde inicio del eje'), station)
    hand = QComboBox(fields)
    hand.addItem('Normal' if opening.kind=='window' or opening.custom_model else 'Bisagra en extremo inicial', 'left')
    hand.addItem('Simetrica' if opening.kind=='window' or opening.custom_model else 'Bisagra en extremo final', 'right')
    hand.setCurrentIndex(hand.findData(opening.handing))
    side = QComboBox(fields)
    side.addItem(_t('Lado izquierdo del eje'), 1)
    if opening.kind=='window' and not opening.custom_model:
        side.addItem(_t('Centro'), 0)
    side.addItem(_t('Lado derecho del eje'), -1)
    side.setCurrentIndex(side.findData(opening.side))
    if opening.custom_model or opening.kind=='window':
        form.addRow(_t('Orientación longitudinal'),hand)
    if opening.kind=='door':
        if not opening.custom_model: form.addRow(_t('Bisagra'),hand)
        form.addRow(_t('Giro hacia'),side)
    else:
        form.addRow(_t('Posicion del marco'),side)
    from .axis_carpentry_styles import supported_types
    styles=QComboBox(fields)
    styles.addItem(_t('Simbolo basico'), '')
    for cmd,label,_,_,group in supported_types():
        if (group=='door') == (opening.kind=='door'):
            styles.addItem(label,cmd)
    styles.setCurrentIndex(max(0,styles.findData(opening.catalog_command)))
    if opening.custom_model:
        from .custom_carpentry import model
        custom = model(opening.custom_model)
        styles.clear()
        styles.addItem(custom['name'],opening.catalog_command)
        styles.setEnabled(False)
        width.setEnabled(custom['resizable'])
    form.addRow(_t('Tipo de carpinteria'),styles)
    type_name = QLineEdit(opening.type_name, fields)
    type_name.setObjectName('carpentryTypeName')
    type_name.setMaxLength(120)
    type_name.setPlaceholderText(_t('Usar el nombre del modelo'))
    form.addRow(_t('Nombre en la memoria'), type_name)
    from .opening_levels import resolved_levels
    sill_value, height_value = resolved_levels(opening.sill_m, opening.height_m, command=opening.catalog_command, kind=opening.kind)
    sill = QDoubleSpinBox(fields); sill.setDecimals(3); sill.setRange(0, 30); sill.setSuffix(' m'); sill.setValue(sill_value)
    height = QDoubleSpinBox(fields); height.setDecimals(3); height.setRange(.01, 30); height.setSuffix(' m'); height.setValue(height_value)
    form.addRow(_t('Altura desde suelo') if opening.kind == 'door' else _t('Altura desde suelo (antepecho)'), sill)
    form.addRow(_t('Altura de carpintería'), height)
    if opening.custom_model:
        height.setEnabled(custom['resizable'])
    profile_fields = {}
    if not opening.custom_model:
        details = [
            ('frame_width', 'Ancho de marco', opening.width*.49),
            ('leaf_thickness', 'Espesor de hoja', wall.thickness) if opening.kind=='door' else
            ('frame_depth', 'Profundidad de marco', wall.thickness),
        ]
        for key,label,maximum in details:
            spin = QDoubleSpinBox(fields)
            spin.setDecimals(5)
            spin.setRange(0,max(.00001,maximum))
            spin.setSpecialValueText(_t('Automático'))
            spin.setToolTip(_t('Usa la medida predeterminada del modelo de carpintería.'))
            spin.setValue(getattr(opening,key) or 0)
            form.addRow(_t(label),spin)
            profile_fields[key] = spin
    shutter = None
    if opening.kind=='window':
        shutter = shutter_checkbox(dlg, opening.shutter)
        form.addRow(shutter)
    buttons=QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=dlg)
    buttons.accepted.connect(dlg.accept); buttons.rejected.connect(dlg.reject)
    form.addRow(buttons)
    if dlg.exec()!=QDialog.Accepted:
        return None
    return dict(station=station.value()/length, width=width.value() if width.isEnabled() else opening.width,
                handing=hand.currentData(), side=side.currentData(),
                catalog_command=styles.currentData(),
                type_name=type_name.text(),
                sill_m=sill.value(), height_m=height.value() if height.isEnabled() else opening.height_m,
                shutter=shutter.isChecked() if shutter is not None else False,
                **{key: spin.value() for key,spin in profile_fields.items()})


def edit_intelligent_opening(ctx, document, opening, wall):
    """Open the same editor from a command selection or a double-click."""
    _check_modelspace(document)
    if wall.layer in document.doc.layers and document.doc.layers.get(wall.layer).is_locked():
        raise ValueError(_t('Capa bloqueada: {a0}', a0=wall.layer))
    changes = _edit_opening_dialog(document, opening, wall)
    if changes is not None:
        ctx.execute(AxisOpeningChange(document, edit_id=opening.opening_id, changes=changes))
        ctx.echo(_t('Carpintería y hueco regenerados.'))


class AxisOpeningEditTool(Tool):
    """Edit a hosted carpentry object, with a single host undo transaction."""
    def start(self):
        self.name = 'ARCHAXISOPENEDIT'
        try:
            self.document=_document(self.ctx)
            _check_modelspace(self.document)
        except (ValueError, AttributeError) as exc:
            _report(self.ctx,exc)
            self.ctx.finish()
            return
        self.prompt('Selecciona el centro de una puerta o ventana inteligente:')

    def on_point(self, point):
        try:
            scene=read_scene(self.document.doc)
            opening_id=_opening_at(scene, point2(point))
            if opening_id in scene.corner_openings:
                raise ValueError('Las carpinterias de esquina estan retiradas. '
                                 'Usa Eliminar carpinteria inteligente para quitar esta del dibujo.')
            else:
                opening=scene.openings[opening_id]
                edit_intelligent_opening(self.ctx, self.document, opening, scene.get(opening.wall_id))
            self.ctx.finish()
        except (ValueError, KeyError, AttributeError) as exc:
            _report(self.ctx, exc)

    def on_enter(self):
        self.ctx.finish()
