# SPDX-License-Identifier: GPL-3.0-or-later
"""Insert straight door and window catalogue styles on intelligent walls.

Corner carpentry types were retired in dev25; only straight wall openings
can be selected for new insertion.
"""
from .textos import _t
from .tools_axis_openings import AxisOpeningTool
from .axis_carpentry_styles import supported_types
from .carpentry_catalog import load_catalog, saved_type_name
from .carpentry_models import VANO_COMMAND

# Centered sliding doors need no separate face pick.
_DOOR_FACELESS = frozenset(('ARCHDOORSLIDING', 'ARCHDOORSLIDINGDOUBLE'))


def _choose_catalog_opening(parent, entries):
    from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout
    from .window_shutters import shutter_checkbox

    dialog = QDialog(parent)
    dialog.setWindowTitle(_t('Carpintería inteligente'))
    form = QFormLayout(dialog)
    choices = QComboBox(dialog)
    for entry in entries:
        choices.addItem(f"{entry['name']} ({entry['width_cm']:g} cm)", entry)
    form.addRow(_t('Tipo de carpintería'), choices)
    shutter = shutter_checkbox(dialog)
    form.addRow(shutter)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=dialog)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)

    def update_shutter():
        entry = choices.currentData()
        window = not entry['command'].startswith('ARCHDOOR')
        form.setRowVisible(shutter, window)
        shutter.setChecked(window and entry.get('shutter', False))

    choices.currentIndexChanged.connect(update_shutter)
    update_shutter()
    if dialog.exec() == QDialog.Accepted:
        return choices.currentData(), shutter.isChecked()
    return None


def catalogue_profile_dimensions(command, kind, scale):
    """Physical catalogue profiles projected to the drawing's native units.

    Ordinary windows and their three matching floor-height variants follow
    the same 5 cm fixed jamb / 8 cm sash references. Profile depth is 5 cm
    (casement) or 10 cm (sliding), independent of the wall and opening width.
    """
    if not scale or scale <= 0:
        raise ValueError('Invalid document units scale')
    reference = command in ('ARCHWINDOW', 'ARCHWINDOWDOUBLE', 'ARCHWINDOWSLIDING',
                            'ARCHWINDOWFLOORSINGLE', 'ARCHWINDOWFLOORCASEMENT',
                            'ARCHWINDOWFLOOR')
    # The centered wardrobe has narrower native profiles than hinged doors.
    frame = (.05 if kind == 'door' and command == 'ARCHDOORWARDROBE'
             else .06 if kind == 'door' else .05 if reference else .04) / scale
    depth = ((.10 if command in ('ARCHWINDOWSLIDING', 'ARCHWINDOWFLOOR') else .05) / scale) if reference else None
    return frame, depth


def catalogue_door_leaf_thickness(command, scale):
    """Original measured leaf depth, independent of wall and opening width."""
    if not scale or scale <= 0:
        raise ValueError('Invalid document units scale')
    return (.02 if command == 'ARCHDOORWARDROBE' else .04) / scale


class AxisCarpentryCatalogTool(AxisOpeningTool):
    def start(self):
        self.name='ARCHAXISCARPENTRYCATALOG'
        from PySide6.QtWidgets import QApplication
        parent=QApplication.activeWindow()
        entries=[]
        for category in ('door','glazing'):
            try: presets=load_catalog(category)
            except (OSError,ValueError,KeyError,TypeError): presets=[]
            entries.extend(presets)
        accepted={t[0] for t in supported_types()}
        entries=[entry for entry in entries if entry['command'] in accepted]
        if not entries:
            self.ctx.echo(_t('No hay tipos de carpinteria recta disponibles'))
            self.ctx.finish();return
        selected=_choose_catalog_opening(parent,entries)
        if selected is None:
            self.ctx.finish();return
        entry,self.shutter=selected
        self.kind='door' if entry['command'].startswith('ARCHDOOR') else 'window'
        super().start()
        if not hasattr(self,'document'):return
        from .tools_lines import _default_scale
        scale=_default_scale(self.ctx,self.document)
        if not scale:
            self.ctx.finish();return
        self.catalog_command=entry['command']
        self.type_name=saved_type_name(entry)
        self.custom_model=entry.get('custom_model','')
        if self.custom_model:
            from core.units import insunits, MM_PER_INSUNIT
            code=insunits(self.document.doc)
            if not code or code not in MM_PER_INSUNIT:
                self.ctx.echo(_t('Define las unidades del DXF antes de insertar un modelo personalizado.'))
                self.ctx.finish();return
        self.sill_m=entry['sill_m'];self.height_m=entry['height_m']
        self.width=float(entry['width_cm'])/100.0/scale
        self.frame_width,self.frame_depth=catalogue_profile_dimensions(self.catalog_command,self.kind,scale)
        self.leaf_thickness=catalogue_door_leaf_thickness(self.catalog_command,scale) if self.kind=='door' else None
        self.name='ARCHAXISCARPENTRYCATALOG'
        self._opening_prompt()

    def _door_position(self, wall, point):
        """Project a face selection onto its authoritative centreline."""
        from .tools_axis_openings import opening_center_from_reference
        return opening_center_from_reference(wall,point,self.width,
                                             getattr(self,'_insert_ref_mode',0))

    def _door_face(self, wall, point):
        """Interpret the cursor in the local axis basis, not screen XY."""
        dx=wall.end[0]-wall.start[0]
        dy=wall.end[1]-wall.start[1]
        vx=point[0]-self._catalog_center[0]
        vy=point[1]-self._catalog_center[1]
        signed=dx*vy-dy*vx
        length2=dx*dx+dy*dy
        if abs(signed)<=length2**.5*1e-9:
            raise ValueError('Indica un lado distinto al centro de la puerta')
        return -1 if signed<0 else 1

    def _commit_catalog_opening(self):
        from .tools_axis_openings import AxisOpeningChange
        self.ctx.execute(AxisOpeningChange(
            self.document,self._catalog_wall_id,self._catalog_center,
            self.width,'door',catalog_command=self.catalog_command,type_name=self.type_name,
                            custom_model=getattr(self,'custom_model',''),
                            sill_m=getattr(self,'sill_m',None) if getattr(self,'custom_model','') else None,height_m=getattr(self,'height_m',None) if getattr(self,'custom_model','') else None,
            handing=self._catalog_handing,side=self._catalog_side,
            frame_width=self.frame_width,leaf_thickness=self.leaf_thickness))
        self.ctx.echo(_t('Puerta asociada al eje inteligente; bisagra y apertura guardadas.'))
        self.ctx.finish()

    def on_point(self, point):
        from .axis_scene_dxf import read_scene
        from .axis_commands import pick_straight_wall_for_opening
        from .tools_axis_openings import AxisOpeningChange, preview_axis_opening
        from .geometry import point2
        from .tools import _report
        try:
            p=point2(point)
            scene=read_scene(self.document.doc)
            stage=getattr(self,'_catalog_door_stage',None)
            if stage=='side':
                wall=scene.get(self._catalog_wall_id)
                self._catalog_side=self._door_face(wall,p)
                self._commit_catalog_opening()
                return
            if self.kind=='window':
                from .tools_axis_openings import (opening_center_from_reference,
                    opening_face_for_confirmation)
                stage=getattr(self,'_insert_stage','pick_wall')
                if stage=='pick_wall':
                    wall_id=pick_straight_wall_for_opening(scene,p,entity=self._picked_entity(p))
                    if wall_id is None:
                        raise ValueError('Selecciona una cara de un muro inteligente recto')
                    self._insert_wall_id=wall_id
                    self._insert_stage='axis_center'
                    self._opening_prompt()
                    return
                wall_id=self._insert_wall_id
                wall=scene.get(wall_id)
                if stage=='axis_center':
                    center=opening_center_from_reference(wall,p,self.width,
                                                         getattr(self,'_insert_ref_mode',0))
                    if not preview_axis_opening(scene,wall_id,center,self.width,'window',
                            catalog_command=self.catalog_command,
                            custom_model=getattr(self,'custom_model',''),
                            sill_m=getattr(self,'sill_m',None) if getattr(self,'custom_model','') else None,height_m=getattr(self,'height_m',None) if getattr(self,'custom_model','') else None,
                            handing=getattr(self,'_insert_handing','left'),
                            frame_width=self.frame_width,frame_depth=self.frame_depth):
                        raise ValueError('La carpinteria no cabe en esa posicion del muro')
                    if self.catalog_command == VANO_COMMAND:
                        self.ctx.execute(AxisOpeningChange(
                            self.document, wall_id, center, self.width, 'window',
                            catalog_command=VANO_COMMAND, side=0,
                            sill_m=self.sill_m, height_m=self.height_m, shutter=self.shutter, type_name=self.type_name))
                        self.ctx.echo(_t('Vano asociado al muro inteligente.'))
                        self.ctx.finish()
                        return
                    self._insert_center=center
                    self._insert_stage='axis_side'
                    self._opening_prompt()
                    return
                if stage=='axis_side':
                    face=opening_face_for_confirmation(wall,p)
                    self.ctx.execute(AxisOpeningChange(self.document,wall_id,self._insert_center,
                        self.width,'window',catalog_command=self.catalog_command,
                            custom_model=getattr(self,'custom_model',''),
                            sill_m=getattr(self,'sill_m',None) if getattr(self,'custom_model','') else None,height_m=getattr(self,'height_m',None) if getattr(self,'custom_model','') else None,
                        side=face,handing=getattr(self,'_insert_handing','left'),frame_width=self.frame_width,
                        frame_depth=self.frame_depth,shutter=self.shutter,type_name=self.type_name))
                    self.ctx.echo(_t('Ventana del catalogo asociada al muro con su cara elegida.'))
                    self.ctx.finish()
                    return
                raise ValueError('Etapa de insercion desconocida')
            wall_id=pick_straight_wall_for_opening(scene,p,entity=self._picked_entity(p))
            if wall_id is None:
                raise ValueError('No se detecta un muro inteligente recto en ese punto. Haz clic sobre una de sus caras; si el muro es de lineas CAD normales, debe crearse como muro inteligente.')
            if self.kind=='door':
                wall=scene.get(wall_id)
                center=self._door_position(wall,p)
                # Use exactly the same validation as final insertion: a
                # rejected opening must not enter the hand/face wizard.
                preview=preview_axis_opening(scene,wall_id,center,self.width,'door',
                    catalog_command=self.catalog_command,
                            custom_model=getattr(self,'custom_model',''),
                            sill_m=getattr(self,'sill_m',None) if getattr(self,'custom_model','') else None,height_m=getattr(self,'height_m',None) if getattr(self,'custom_model','') else None,
                    handing=getattr(self,'_insert_handing','left'),
                    frame_width=self.frame_width,
                    leaf_thickness=self.leaf_thickness)
                if not preview:
                    raise ValueError('El hueco no cabe en el tramo seleccionado; elige otro punto')
                self._catalog_wall_id=wall_id
                self._catalog_center=center
                self._catalog_handing=getattr(self,'_insert_handing','left')
                self._catalog_side=1
                if self.catalog_command in _DOOR_FACELESS:
                    self._commit_catalog_opening()
                else:
                    self._catalog_door_stage='side'
                    self.prompt('Indica la cara de apertura de la puerta (TAB: invertir bisagra):')
                return
            from .tools_axis_openings import opening_center_from_reference,opening_face_from_pick
        except (ValueError,KeyError) as exc:
            _report(self.ctx,exc)

    def _placement_segments(self, cursor):
        stage=getattr(self,'_catalog_door_stage',None)
        if self.kind!='door' or stage!='side':
            return super()._placement_segments(cursor)
        try:
            from .axis_scene_dxf import read_opening_preview_scene
            from .geometry import point2
            scene=read_opening_preview_scene(self, self.document.doc)
            wall=scene.get(self._catalog_wall_id)
            p=point2(cursor)
            hand=self._catalog_handing
            side=self._catalog_side
            try:
                side=self._door_face(wall,p)
            except ValueError:
                pass
            return self._axis_placement(scene,self._catalog_wall_id,
                self._catalog_center,self.width,'door',
                catalog_command=self.catalog_command,
                            custom_model=getattr(self,'custom_model',''),
                            sill_m=getattr(self,'sill_m',None) if getattr(self,'custom_model','') else None,height_m=getattr(self,'height_m',None) if getattr(self,'custom_model','') else None,
                handing=hand,side=side,frame_width=self.frame_width,
                leaf_thickness=self.leaf_thickness)
        except (ValueError,KeyError,AttributeError,TypeError,ZeroDivisionError):
            return []
