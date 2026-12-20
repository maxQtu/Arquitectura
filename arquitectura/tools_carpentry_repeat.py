# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive insertion of a copied straight intelligent door or window.

The original AxisOpening is the authoritative source for its catalogue model,
width and profile dimensions.  As in the normal intelligent carpentry catalog,
placement and orientation are chosen *after* double-clicking the source:
windows: wall -> longitudinal position -> wall face;
doors: position -> opening face (when relevant), with the original handing.
Only the final confirmation creates an undoable AxisOpeningChange.
"""
from __future__ import annotations
from .textos import _t

from tools.base import Tool

from .carpentry_models import VANO_COMMAND
from .carpentry_placement_preview import OpeningPlacementPreview
from .actions import _check_modelspace
from .axis_commands import pick_straight_wall_for_opening
from .axis_scene_dxf import read_scene
from .geometry import point2
from .tools import _document, _report
from .carpentry_reference import LABELS, next_reference, reference_hand, reflected_hand
from .tools_axis_catalog import _DOOR_FACELESS
from .tools_axis_openings import (
    AxisOpeningChange, opening_center_from_reference,
    opening_face_from_pick, opening_face_for_confirmation, preview_axis_opening,
)


class RepeatAxisCarpentryTool(OpeningPlacementPreview, Tool):
    """Repeat the model and size, allowing a new position and orientation."""

    def start(self):
        self.name = 'ARCHCARPENTRYREPEAT'
        try:
            self.document = _document(self.ctx)
            _check_modelspace(self.document)
        except (ValueError, KeyError, AttributeError, TypeError) as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self._insert_stage = 'pick_source'
        self.entity_picker = True
        self.prompt('Selecciona la carpintería inteligente que quieres copiar:')

    def _begin_repeat(self, source):
        self.source = source
        self._insert_ref_mode = 1  # jamba inicial por defecto
        self._insert_wall_id = None
        self._insert_center = None
        self._insert_handing = source.handing
        self._insert_side = source.side
        self._insert_stage = 'pick_wall' if source.kind == 'window' else 'pick_position'
        self.entity_picker = False
        try:
            from .tools_lines import _install_wall_axis_tab
            _install_wall_axis_tab(getattr(self.ctx.services, 'window', None))
        except (ImportError, AttributeError):
            pass
        self._ask_stage()

    def _ask_stage(self):
        stage = self._insert_stage
        labels = LABELS
        if stage == 'pick_wall':
            self.prompt('Selecciona el muro inteligente recto para copiar la ventana (Esc: cancelar):')
        elif stage in ('pick_position', 'axis_center'):
            self.prompt('Indica la posicion de la carpinteria (Tab: {reference}; Esc: cancelar):',
                        reference=labels[self._insert_ref_mode])
        elif stage == 'axis_side':
            if self.source.kind == 'window':
                self.prompt('Elige la posicion del marco: cara interior, centro o exterior (TAB: simetria; Intro: conservar la elegida):')
            else:
                self.prompt('Elige con el raton la cara hacia la que abre la puerta (TAB: simetria; Intro: conservar la elegida):')

    def cycle_carpentry_reference(self):
        if not hasattr(self,'source'):
            return False
        if self._insert_stage=='axis_side':
            self._insert_handing=reflected_hand(self._insert_handing)
            self.ctx.echo(_t('Orientacion longitudinal invertida.'))
            return True
        if self._insert_stage not in ('pick_position','axis_center'):
            return False
        self._insert_ref_mode=next_reference(self._insert_ref_mode)
        self._insert_handing=reference_hand(self._insert_ref_mode,self.source.handing)
        self._ask_stage()
        return True

    def _picked_entity(self, p):
        picker = getattr(getattr(self.ctx, 'services', None), 'pick_entity', None)
        if not callable(picker):
            return None
        try:
            return picker(p)
        except (ValueError, AttributeError, TypeError):
            return None

    def _pick_wall_and_center(self, point, scene):
        p = point2(point)
        wall_id = pick_straight_wall_for_opening(scene, p, entity=self._picked_entity(p))
        if wall_id is None:
            raise ValueError('Selecciona una cara de un muro inteligente recto')
        wall = scene.get(wall_id)
        center = opening_center_from_reference(wall, p, self.source.width,
                                               self._insert_ref_mode)
        return wall_id, center

    def _appearance(self, handing=None, side=None):
        source = self.source
        return dict(catalog_command=source.catalog_command,
                    custom_model=source.custom_model,
                    handing=self._insert_handing if handing is None else handing,
                    side=self._insert_side if side is None else side,
                    frame_width=source.frame_width,
                    frame_depth=source.frame_depth,
                    leaf_thickness=source.leaf_thickness,
                    sill_m=source.sill_m, height_m=source.height_m, shutter=source.shutter,
                    type_name=source.type_name)

    def _preview(self, scene, wall_id, center, *, handing=None, side=None, display=False):
        if scene.openings.get(self.source.opening_id) != self.source:
            return []
        preview = self._axis_placement if display else preview_axis_opening
        return preview(scene, wall_id, center,
                                    self.source.width, self.source.kind,
                                    **self._appearance(handing=handing, side=side))

    def _require_valid(self, scene, wall_id, center):
        if not self._preview(scene, wall_id, center):
            raise ValueError('La carpinteria no cabe en esa posicion del muro')

    def _door_face(self, wall, point):
        p = point2(point)
        dx, dy = wall.end[0]-wall.start[0], wall.end[1]-wall.start[1]
        vx, vy = p[0]-self._insert_center[0], p[1]-self._insert_center[1]
        value = dx*vy-dy*vx
        if abs(value) <= max(1e-10, (dx*dx+dy*dy)**.5*1e-9):
            raise ValueError('Mueve el cursor hacia uno de los lados de la carpinteria')
        return -1 if value < 0 else 1

    def _door_has_face(self):
        return (self.source.catalog_command or 'ARCHDOOR') not in _DOOR_FACELESS

    def _confirm(self, *, handing=None, side=None):
        appearance = self._appearance(handing=handing, side=side)
        scene = read_scene(self.document.doc)
        if scene.openings.get(self.source.opening_id) != self.source:
            raise ValueError('La carpinteria de origen ha cambiado o ya no existe')
        if not preview_axis_opening(scene, self._insert_wall_id, self._insert_center,
                                    self.source.width, self.source.kind, **appearance):
            raise ValueError('La carpinteria no cabe en esa posicion del muro')
        self.ctx.execute(AxisOpeningChange(self.document,
                                           self._insert_wall_id, self._insert_center,
                                           self.source.width, self.source.kind,
                                           **appearance))
        self.ctx.echo(_t('Carpinteria copiada e insertada; la original se conserva.'))
        self.ctx.finish()

    def _after_position(self):
        if self.source.catalog_command == VANO_COMMAND:
            self._confirm(side=0)
            return
        if self.source.kind == 'window' or self._door_has_face():
            self._insert_stage = 'axis_side'
        else:
            self._confirm()
            return
        self._ask_stage()

    def _placement_segments(self, cursor):
        if not hasattr(self, 'source'):
            return []
        try:
            stage = self._insert_stage
            if stage == 'pick_wall':
                return []  # igual que la insercion nueva: primero se selecciona el muro
            from .axis_scene_dxf import read_opening_preview_scene
            scene = read_opening_preview_scene(self, self.document.doc)
            p = point2(cursor)
            if stage == 'pick_position':
                wall_id, center = self._pick_wall_and_center(p, scene)
                return self._preview(scene, wall_id, center, display=True)
            wall_id, center = self._insert_wall_id, self._insert_center
            wall = scene.get(wall_id)
            if stage == 'axis_center':
                center = opening_center_from_reference(wall, p, self.source.width,
                                                       self._insert_ref_mode)
                return self._preview(scene, wall_id, center, display=True)
            if stage == 'axis_side':
                try:
                    side = ((opening_face_for_confirmation(wall,p) if self.source.custom_model else opening_face_from_pick(wall,p)) if self.source.kind == 'window'
                            else self._door_face(wall,p))
                except ValueError:
                    side = self._insert_side
                return self._preview(scene, wall_id, center, side=side, display=True)
        except (ValueError, KeyError, AttributeError, TypeError, ZeroDivisionError):
            pass
        return []

    def on_point(self, point):
        try:
            stage = self._insert_stage
            p = point2(point)
            if stage == 'pick_source':
                from .carpentry_doubleclick import axis_opening_from_projection
                source = axis_opening_from_projection(self.document, self._picked_entity(p))
                if source is None:
                    raise ValueError('Selecciona una puerta o ventana de un muro inteligente.')
                self._begin_repeat(source)
                return
            scene = read_scene(self.document.doc)
            if stage == 'pick_wall':
                wall_id, _ = self._pick_wall_and_center(p, scene)
                self._insert_wall_id = wall_id
                self._insert_stage = 'axis_center'
                self._ask_stage()
                return
            if stage in ('pick_position', 'axis_center'):
                if stage == 'pick_position':
                    wall_id, center = self._pick_wall_and_center(p, scene)
                else:
                    wall_id = self._insert_wall_id
                    center = opening_center_from_reference(scene.get(wall_id), p,
                                                           self.source.width,
                                                           self._insert_ref_mode)
                self._require_valid(scene, wall_id, center)
                self._insert_wall_id, self._insert_center = wall_id, center
                self._after_position()
                return
            wall = scene.get(self._insert_wall_id)
            if stage == 'axis_side':
                side = ((opening_face_for_confirmation(wall,p) if self.source.custom_model else opening_face_from_pick(wall,p)) if self.source.kind == 'window'
                        else self._door_face(wall,p))
                self._confirm(side=side)
        except (ValueError, KeyError, AttributeError, TypeError) as exc:
            _report(self.ctx, exc)

    def on_enter(self):
        # Enter after choosing the position keeps the current hand and face.
        if self._insert_stage == 'axis_side':
            try:
                self._confirm()
            except (ValueError, KeyError, AttributeError, TypeError) as exc:
                _report(self.ctx, exc)
        else:
            self.ctx.finish()
