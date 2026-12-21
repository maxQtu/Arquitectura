# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan carpentry types based on the user's supplied drawing references."""
from __future__ import annotations
from .textos import _t

import math

from core.i18n import tr

from .geometry import point2
from .carpentry_placement_preview import line_span_fits, jamb_outline
from .carpentry_reference import LABELS, next_reference, reference_hand, reflected_hand
from .carpentry_models import DOOR_LEAF_M, WINDOW_STYLE, VANO_COMMAND, VANO_STYLE
from .doorstyles import WICKET_COMMAND, WICKET_STYLE
from .tools import _positive, _report
from .tools_lines import _LineOpeningTool, LineOpeningEditTool, _install_wall_axis_tab


_CENTER_PROMPT = "Specify opening center, or [Middle/Width]:"


class _CarpentryTool(_LineOpeningTool):
    skip_initial_width_prompt = True
    door_style = "simple"
    window_style = "simple"
    command_name = "ARCHWINDOW"
    default_width_m = 1.2
    fixed_leaf_width_m = None
    fixed_frame_width_m = None
    fixed_leaf_thickness_m = .04
    center_prompt = _CENTER_PROMPT

    def start(self):
        # The existing start establishes the drawing, its units and width.
        super().start()
        self.name = self.command_name
        if not hasattr(self, "_width"):
            return
        base_width = .90 if self.kind == "door" else 1.20
        units_per_metre = self._width / base_width
        self._width = self.default_width_m * units_per_metre
        frame_width_m = self.fixed_frame_width_m
        if frame_width_m is None:
            frame_width_m = .06 if self.kind == "door" else .04
        self._frame_width = frame_width_m * units_per_metre
        self._leaf_thickness = self.fixed_leaf_thickness_m * units_per_metre
        reference_windows = ("casement_single", "casement_double", "sliding_double", WINDOW_STYLE,
                             "casement_floor_single", "casement_floor", "sliding_floor")
        self._frame_depth = ((.10 if self.window_style in ("sliding_double", "sliding_floor", WINDOW_STYLE) else .05)
                             if self.window_style in reference_windows
                             else (.07 if self.window_style.startswith("sliding") else .04)) * units_per_metre
        if self.window_style == VANO_STYLE:
            self._frame_width = self._frame_depth = None
        self._projection = 2.4 * units_per_metre
        if self.fixed_leaf_width_m is not None:
            self._leaf_width = self.fixed_leaf_width_m * units_per_metre
        # Standalone tool commands take their first configured catalogue size.
        # A direct catalogue click overrides this with the *selected* preset.
        from .carpentry_catalog import preferred_widths, preferred_opening
        from .opening_levels import resolved_levels
        self._sill_m, self._height_m, self._shutter = preferred_opening(self.command_name)
        preferred = preferred_widths(self.command_name, 1.0 / units_per_metre)
        if preferred is not None:
            self._width = preferred[0]
        # The catalogs only prefill the normal width question. They never use
        # the double-click copy path, which deliberately skips that question.
        host = getattr(self.ctx.services, 'window', None)
        catalog_pending = getattr(host, '_arquitectura_catalog_carpentry', None) if host else None
        catalog_insert = isinstance(catalog_pending, dict) and catalog_pending.get('command') == self.command_name
        self._custom_model = catalog_pending.get('custom_model','') if catalog_insert else ''
        self._type_name = catalog_pending.get('type_name','') if catalog_insert else ''
        if catalog_insert:
            try:
                candidate_width = float(catalog_pending['width'])
                if math.isfinite(candidate_width) and candidate_width > 0:
                    self._width = candidate_width
                self._sill_m, self._height_m = resolved_levels(catalog_pending.get("sill_m"), catalog_pending.get("height_m"), command=self.command_name, kind=self.kind)
                self._shutter = catalog_pending.get('shutter', False)
            finally:
                host._arquitectura_catalog_carpentry = None
        # A double-click on an existing Architecture opening starts the same
        # insertion command and reuses its current opening width as the prompt
        # default.  The datum is single-use so ordinary command launches keep
        # their normal defaults.
        host = getattr(self.ctx.services, "window", None)
        _install_wall_axis_tab(host)
        # Swing glass: insertion point at the right jamb by default.
        self._insert_ref_mode = 2 if self.door_style == "swing_glass" else 1
        self._original_hand = "right" if self.door_style == "swing_glass" else "left"
        self._axis_handing = reference_hand(self._insert_ref_mode, self._original_hand)
        self._insert_face_override = None  # compatibility with pre-dev23 files
        pending = getattr(host, "_arquitectura_repeat_opening", None) if host is not None else None
        repeat_copy = isinstance(pending, dict) and pending.get("command") == self.command_name
        if repeat_copy:
            try:
                width = float(pending.get("width", 0.0))
                if width > 0:
                    self._width = width
                if self.kind=='door':
                    self._original_hand = pending.get('hinge') or 'left'
                    self._hinge = self._axis_handing = self._original_hand
                self._sill_m, self._height_m = resolved_levels(pending.get("sill_m"), pending.get("height_m"), command=self.command_name, kind=self.kind)
                self._shutter = pending.get('shutter', False)
                self._type_name = pending.get('type_name','')
            finally:
                host._arquitectura_repeat_opening = None
            # A double-click already determines the opening's style and width.
            # Go straight to the destination wall; only explicit new insertions
            # should request width confirmation.
            self._pick_face()
        elif catalog_insert:
            # The user has already chosen the width in the catalog.  Do not
            # show a redundant confirmation before selecting the wall.
            self._accept_width()
        else:
            # No intermediate dimension prompt: the catalogue already owns
            # the preferred dimensions for independently launched tools.
            self._accept_width()

    def _axis_pick(self, point):
        """Use the authoritative axis when a legacy catalogue tool picks it.

        Non-axis LINEs keep the original face-based workflow unchanged.
        """
        if self._stage != 'first':
            return False
        from .axis_scene_dxf import (is_axis_projection, projection_wall_id,
                                     read_scene)
        from .axis_commands import pick_straight_wall_for_opening
        from .axis_walls import CurvedAxisWall
        pick = getattr(self.ctx.services, 'pick_entity', None)
        entity = pick(point) if pick else None
        scene = read_scene(self._doc.doc)
        # A visible sash/leaf may win the host's entity picker even though
        # the cursor is over a genuine intelligent wall. Resolve the physical
        # host from its axis instead of falling back to a legacy loose LINE.
        wall_id = projection_wall_id(entity) if is_axis_projection(entity) else None
        if wall_id is None:
            wall_id = pick_straight_wall_for_opening(scene, point, entity=entity)
        if wall_id is None:
            return False
        if wall_id is None:
            raise ValueError('No se ha encontrado el eje del muro inteligente')
        if isinstance(scene.get(wall_id), CurvedAxisWall):
            raise ValueError('El catalogo solo admite por ahora muros inteligentes rectos')
        if getattr(self,'_custom_model',''):
            from .custom_carpentry import model
            from core.units import insunits, MM_PER_INSUNIT
            code=insunits(self._doc.doc)
            if not code or code not in MM_PER_INSUNIT:
                raise ValueError('Define las unidades del DXF antes de insertar un modelo personalizado.')
            data=model(self._custom_model)
            if not data['resizable'] and not math.isclose(scene.get(wall_id).thickness*scene.metres_per_unit,data['depth_m'],abs_tol=1e-5,rel_tol=1e-7):
                raise ValueError('El espesor de este muro no coincide con el modelo de medidas fijas. Selecciona otro muro.')
        self._axis_host_id = wall_id
        self._stage = 'axis_center'
        self.entity_picker = False
        self._axis_prompt()
        return True

    def _axis_prompt(self):
        if self.kind=='window':
            if self._stage=='axis_center':
                self.prompt('Posicion de la ventana (TAB: posicion y simetria; {jamb}):',
                            jamb=self._insert_ref_label())
            elif self._stage=='axis_side':
                self.prompt('Mueve el cursor hacia la cara interior o exterior y haz clic (TAB: simetria):')
        else:
            self.prompt('Punto de puerta: TAB posicion y simetria ({jamb}):',
                        jamb=self._insert_ref_label())

    def cycle_carpentry_side(self):
        # Tab is always the longitudinal insertion anchor for windows.
        # The frame's wall face is selected using the final mouse click.
        return False

    def _axis_insert(self):
        from .tools_axis_openings import AxisOpeningChange
        center = self._axis_center
        # Keep the selected legacy style as persistent metadata; do not cut
        # ephemeral faces or emit independently movable symbol entities.
        command = AxisOpeningChange(self._doc, self._axis_host_id, center,
                                    self._width, self.kind,
                                    catalog_command=self.command_name,
                                    handing=self._axis_handing, side=self._axis_side,
                                    frame_width=getattr(self,'_frame_width',None),
                                    leaf_thickness=getattr(self,'_leaf_thickness',None) if self.kind == 'door' else None,
                                    frame_depth=getattr(self,'_frame_depth',None) if self.kind == 'window' else None,
                                    sill_m=self._sill_m, height_m=self._height_m, custom_model=self._custom_model,
                                    shutter=self._shutter, type_name=self._type_name)
        self.ctx.execute(command)
        self.ctx.echo(_t('Carpinteria asociada al eje inteligente; hueco y simbolo regenerables.'))
        self.ctx.finish()

    def _axis_on_point(self, point):
        point = point2(point)
        from .axis_scene_dxf import read_scene
        scene = read_scene(self._doc.doc)
        wall = scene.get(self._axis_host_id)
        dx,dy = wall.end[0]-wall.start[0],wall.end[1]-wall.start[1]
        length = math.hypot(dx,dy)
        ux,uy = dx/length,dy/length
        if self._stage == 'axis_center':
            along = (point[0]-wall.start[0])*ux+(point[1]-wall.start[1])*uy
            if self._insert_ref_mode == 1:
                along += self._width/2
            elif self._insert_ref_mode == 2:
                along -= self._width/2
            center = (wall.start[0]+along*ux,wall.start[1]+along*uy)
            # Validate the chosen jamb and width before asking for the opening face.
            from .tools_axis_openings import preview_axis_opening
            if not preview_axis_opening(scene,self._axis_host_id,center,self._width,self.kind,
                    catalog_command=self.command_name,custom_model=getattr(self,'_custom_model',''),
                    handing=getattr(self,'_axis_handing','left'),
                    frame_width=getattr(self,'_frame_width',None),
                    leaf_thickness=getattr(self,'_leaf_thickness',None) if self.kind=='door' else None,
                    frame_depth=getattr(self,'_frame_depth',None) if self.kind=='window' else None,
                    sill_m=getattr(self,'_sill_m',None),height_m=getattr(self,'_height_m',None)):
                raise ValueError('La carpintería no cabe en este punto. Selecciona otro.')
            self._axis_center = center
            if self.window_style == VANO_STYLE or self.door_style == "swing_glass":
                # Always centred in the wall.
                self._axis_side = 0
                self._axis_insert()
                return
            self._axis_side = 1
            self._stage = 'axis_side'
            if self.door_style == WICKET_STYLE:
                self.prompt('Indica el lado de las guías (TAB: cambiar la puerta peatonal de lado):')
            elif self.kind=='door':
                self.prompt('Indica el lado de apertura de la puerta (TAB: invertir bisagra):')
            else:
                self._axis_prompt()
            return
        if self._stage == 'axis_side':
            from .tools_axis_openings import opening_face_for_confirmation
            self._axis_side=opening_face_for_confirmation(wall,point)
            self._axis_insert()

    def _ask_width(self):
        self._stage = "width"
        self.prompt("Opening width in drawing units <{value:g}>:", value=self._width)

    def _accept_width(self):
        if self._first is not None and self._second is not None:
            self._ask_center()
        else:
            self._pick_face()

    def _style_kwargs(self):
        if self.kind == "window":
            return {"window_style": self.window_style, "frame_width": self._frame_width,
                    "frame_depth": self._frame_depth}
        values = {"door_style": self.door_style, "frame_width": self._frame_width,
                  "leaf_thickness": self._leaf_thickness, "projection": self._projection}
        if self.fixed_leaf_width_m is not None:
            values["leaf_width"] = self._leaf_width
        return values

    def _insert_ref_label(self):
        return LABELS[self._insert_ref_mode]

    def cycle_carpentry_reference(self):
        """Cycle opening insertion reference while placing on a wall."""
        if self._stage == 'axis_side':
            self._axis_handing=reflected_hand(self._axis_handing)
            self.ctx.echo(_t('Orientacion longitudinal invertida.'))
            return True
        if self._stage == 'side':
            self._hinge=reflected_hand(self._hinge)
            self.ctx.echo(_t('Orientacion longitudinal invertida.'))
            return True
        if self._stage not in ("center", "axis_center"):
            return False
        axis_mode = self._stage == "axis_center"
        self._insert_ref_mode=next_reference(self._insert_ref_mode)
        self._axis_handing=reference_hand(self._insert_ref_mode,self._original_hand)
        self._hinge=self._axis_handing
        label = tr(self._insert_ref_label())
        self.ctx.echo(tr("Carpentry insertion reference: {reference}.", reference=label))
        if axis_mode:
            self._axis_prompt()
        else:
            self._ask_center()
        return True

    def _ask_center(self):
        super()._ask_center()
        self.prompt('Punto de insercion (TAB: posicion y simetria; {reference}), o [Middle/Width]:',
                    reference=self._insert_ref_label())

    def _center_from_reference(self, point):
        """Convert the picked insertion datum into the actual opening center."""
        from .linework import pair_info
        info = pair_info(self._doc, self._first, self._second)
        point = point2(point)
        a, u = info["start"], info["u"]
        station = (point[0] - a[0]) * u[0] + (point[1] - a[1]) * u[1]
        if self._insert_ref_mode == 1:  # picked point is left jamb
            station += self._width / 2.0
        elif self._insert_ref_mode == 2:  # picked point is right jamb
            station -= self._width / 2.0
        return (a[0] + u[0] * station, a[1] + u[1] * station)

    def _set_center_actual(self, point):
        from .linework import pair_info
        self._center = point2(point)
        self._command()  # Validate dimensions and available span.
        self._info = pair_info(self._doc, self._first, self._second)
        a, u, n = self._info["start"], self._info["u"], self._info["n"]
        station = (self._center[0] - a[0]) * u[0] + (self._center[1] - a[1]) * u[1]
        self._center = (a[0] + u[0] * station + n[0] * self._info["thickness"] / 2,
                        a[1] + u[1] * station + n[1] * self._info["thickness"] / 2)
        self.last_point = self._center
        self._ask_side()

    def _command(self):
        from .linework import add_line_opening
        return add_line_opening(self._doc, self._first, self._second,
                                self._center, self._width, kind=self.kind,
                                hinge=self._hinge, side=self._side,
                                sill_m=self._sill_m, height_m=self._height_m, shutter=self._shutter,
                                type_name=self._type_name,
                                **self._style_kwargs())

    def _set_center(self, point):
        self._set_center_actual(self._center_from_reference(point))

    def _hand_at(self, point, info):
        point = point2(point)
        u = info["u"]
        along = ((point[0] - self._center[0]) * u[0]
                 + (point[1] - self._center[1]) * u[1])
        if abs(along) <= info["epsilon"]:
            raise ValueError("Choose a point towards one jamb, away from the opening center.")
        return "left" if along < 0 else "right"

    def on_point(self, point):
        try:
            if self._stage == 'first':
                if self._axis_pick(point2(point)):
                    return
                if getattr(self,"_custom_model", ""):
                    raise ValueError('La carpintería personalizada requiere un muro inteligente recto.')
            if self._stage in ('axis_center', 'axis_side'):
                return self._axis_on_point(point)
        except (ValueError, KeyError) as exc:
            _report(self.ctx, exc)
            return
        if self._stage != "hinge":
            return super().on_point(point)
        from .linework import pair_info
        try:
            info = pair_info(self._doc, self._first, self._second)
            self._hinge = self._hand_at(point, info)
            self._info = info
            self._ask_side()
        except ValueError as exc:
            _report(self.ctx, exc)

    def _ask_side(self):
        if self.window_style == VANO_STYLE:
            self._commit()
            return
        if self.door_style in ("sliding_interior", "sliding_interior_double", "swing_glass"):
            self._commit()
            return
        self._stage = "side"
        if self.kind == "window":
            self.prompt("Pick the wall face side for the window frame (Enter for opposite face):")
        elif self.door_style == WICKET_STYLE:
            self.prompt('Indica el lado de las guías (TAB: cambiar la puerta peatonal de lado):')
        elif self.door_style == "garage_sectional":
            self.prompt("Pick the sectional door projection side (Enter for opposite side):")
        elif self.door_style == "sliding_exterior":
            self.prompt("Pick the wall side for the external sliding leaf (Enter for opposite side):")
        elif self.door_style == "elevator":
            self.prompt("Pick the wall face side for the elevator panels (Enter for opposite face):")
        elif self.door_style == "sliding_wardrobe":
            self.prompt("Pick the wall face side for the wardrobe panels (Enter for opposite face):")
        else:
            self.prompt('Indica el lado de apertura de la puerta (TAB: invertir bisagra):')

    def on_option(self, text):
        if self._stage == "width":
            try:
                self._width = _positive(text)
                self._accept_width()
            except ValueError as exc:
                _report(self.ctx, exc)
            return True
        if self._stage == "center":
            option = self.option(text)
            if option == "M":
                a, b = self._info["start"], self._info["end"]
                self._set_center_actual(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
                return True
            if option == "W":
                self._ask_width()
                return True
        if self._stage == "hinge":
            self._ask_hand()
            # Let the controller parse typed coordinates as points, just as
            # it does for the opening-side stage. The old direction-only
            # handler consumes all text and would prevent this fallback.
            return False
        return super().on_option(text)

    def on_enter(self):
        if self._stage == "width":
            self._accept_width()
        elif self._stage == "hinge":
            # A preview is not a confirmed selection. Wait for the point that
            # identifies the required jamb instead of silently using a default.
            self._ask_hand()
        elif self._stage == "side":
            self._commit()
        else:
            super().on_enter()

    def _commit(self):
        try:
            self.ctx.execute(self._command())
        except ValueError as exc:
            _report(self.ctx, exc)
            self._stage = "center"
            self._ask_center()
            return
        self.ctx.echo(tr("Opening created; the wall faces are cut at the jambs."))
        self.ctx.finish()

    def _placement_segments(self, cursor):
        if self._stage in ('axis_center','axis_side'):
            try:
                from .axis_scene_dxf import read_opening_preview_scene
                scene=read_opening_preview_scene(self, self._doc.doc)
                wall=scene.get(self._axis_host_id)
                p=point2(cursor)
                if self._stage=='axis_center':
                    dx,dy=wall.end[0]-wall.start[0],wall.end[1]-wall.start[1]
                    length=math.hypot(dx,dy);ux,uy=dx/length,dy/length
                    along=(p[0]-wall.start[0])*ux+(p[1]-wall.start[1])*uy
                    if self._insert_ref_mode==1:along+=self._width/2
                    elif self._insert_ref_mode==2:along-=self._width/2
                    center=(wall.start[0]+along*ux,wall.start[1]+along*uy)
                else:
                    center=self._axis_center
                hand=getattr(self,'_axis_handing','left')
                side=getattr(self,'_axis_side',1)
                if self._stage=='axis_center' and self.kind=='window':
                    side=1
                if self._stage=='axis_side' and self.kind=='window':
                    from .tools_axis_openings import opening_face_for_confirmation
                    try:side=opening_face_for_confirmation(wall,p)
                    except ValueError:side=1
                if self._stage=='axis_side':
                    side_sign=(p[0]-center[0])*(wall.start[1]-wall.end[1])+(p[1]-center[1])*(wall.end[0]-wall.start[0])
                    if abs(side_sign)>1e-9:side=1 if side_sign>0 else -1
                return self._axis_placement(scene,self._axis_host_id,center,self._width,self.kind,
                          catalog_command=self.command_name,handing=hand,side=side,
                          frame_width=self._frame_width,
                          leaf_thickness=self._leaf_thickness if self.kind=='door' else None,
                          frame_depth=self._frame_depth if self.kind=='window' else None,
                          sill_m=getattr(self,"_sill_m",None),height_m=getattr(self,"_height_m",None),custom_model=getattr(self,"_custom_model", ""))
            except (ValueError,KeyError,AttributeError,TypeError,ZeroDivisionError):
                return []
        if self._stage not in ("center", "hinge", "side"):
            return []
        from .symbol_preview import symbol_segments
        info = self._info
        a, u, n, thickness = info["start"], info["u"], info["n"], info["thickness"]
        point = cursor if self._stage == "center" else self._center
        if point is None:
            return []
        if self._stage == "center":
            point = self._center_from_reference(point)
        station = (point[0] - a[0]) * u[0] + (point[1] - a[1]) * u[1]
        center = (a[0] + u[0] * station + n[0] * thickness / 2,
                  a[1] + u[1] * station + n[1] * thickness / 2)
        side, hinge = self._side, self._hinge
        if self._stage == "hinge":
            try:
                hinge = self._hand_at(cursor, info)
            except ValueError:
                # The transverse center is ambiguous. Retain the neutral
                # preview; confirmation at this point will ask for a jamb.
                pass
        if self._stage == "side":
            distance = (cursor[0] - center[0]) * n[0] + (cursor[1] - center[1]) * n[1]
            if abs(distance) > 1e-10:
                side = 1 if distance > 0 else -1
        data = {"kind": self.kind, "width": self._width, "thickness": thickness,
                "hinge": hinge, "side": side, **self._style_kwargs()}
        try:
            result = symbol_segments(data, center, u, n)
        except (ValueError, ZeroDivisionError):
            return self._invalid_placement(jamb_outline(center,u,n,self._width,thickness))
        for sign in (-1, 1):
            mid = (center[0] + sign * u[0] * self._width / 2,
                   center[1] + sign * u[1] * self._width / 2)
            result.append(((mid[0] - n[0] * thickness / 2, mid[1] - n[1] * thickness / 2),
                           (mid[0] + n[0] * thickness / 2, mid[1] + n[1] * thickness / 2)))
        return result if line_span_fits(info,center,self._width) else self._invalid_placement(result)


class InteriorDoorTool(_CarpentryTool):
    kind = "door"
    door_style = "interior"
    command_name = "ARCHDOOR"
    default_width_m = .95


class GlazedInteriorDoorTool(InteriorDoorTool):
    door_style = "interior_glazed"
    command_name = "ARCHDOORGLAZED"


class EntranceDoorTool(InteriorDoorTool):
    door_style = "entrance"
    command_name = "ARCHDOORENTRANCE"


class EntranceFixedDoorTool(EntranceDoorTool):
    door_style = "entrance_fixed"
    command_name = "ARCHDOORENTRANCEFIXED"
    default_width_m = 1.5
    fixed_leaf_width_m = .9

    def _ask_width(self):
        self._stage = "width"
        self.prompt("Total opening width (90 cm leaf + fixed sidelight) in drawing units <{value:g}>:",
                    value=self._width)

    def _accept_width(self):
        # Validate before picking the wall, including a width revision after
        # selection. A preview must never offer a shortened 90 cm door leaf.
        from .doorstyles import parameters
        try:
            parameters(self._width, **self._style_kwargs())
        except ValueError as exc:
            _report(self.ctx, exc)
            self._ask_width()
            return
        super()._accept_width()


class ExteriorLavDoorTool(EntranceDoorTool):
    door_style = "entrance_lav"
    command_name = "ARCHDOOREXTERIORLAV"


class ExteriorComDoorTool(EntranceDoorTool):
    door_style = "entrance_com"
    command_name = "ARCHDOOREXTERIORCOM"


class ExteriorLavB1DoorTool(EntranceFixedDoorTool):
    fixed_leaf_width_m = DOOR_LEAF_M
    door_style = "entrance_lav_b1"
    command_name = "ARCHDOOREXTERIORLAVB1"
    default_width_m = 1.75

    def _ask_width(self):
        self._stage = "width"
        self.prompt("Ancho total (puerta de 95 cm + ventana lateral) <{value:g}>:",value=self._width)


class ExteriorLavB2DoorTool(ExteriorLavB1DoorTool):
    door_style = "entrance_lav_b2"
    command_name = "ARCHDOOREXTERIORLAVB2"


class DoubleInteriorDoorTool(InteriorDoorTool):
    door_style = "interior_double"
    command_name = "ARCHDOORDOUBLE"
    default_width_m = 1.9


class GlazedDoubleInteriorDoorTool(InteriorDoorTool):
    door_style = "interior_double_glazed"
    command_name = "ARCHDOORDOUBLEGLAZED"
    default_width_m = 1.9


class SectionalGarageDoorTool(InteriorDoorTool):
    door_style = "garage_sectional"
    command_name = "ARCHDOORGARAGE"
    default_width_m = 2.5


class SectionalGarageWicketTool(SectionalGarageDoorTool):
    door_style = WICKET_STYLE
    command_name = WICKET_COMMAND


class SlidingInteriorDoorTool(InteriorDoorTool):
    door_style = "sliding_interior"
    command_name = "ARCHDOORSLIDING"


class DoubleSlidingInteriorDoorTool(SlidingInteriorDoorTool):
    """Two symmetric panels slide from the centre towards opposite jambs."""

    door_style = "sliding_interior_double"
    command_name = "ARCHDOORSLIDINGDOUBLE"
    default_width_m = 1.9


class SlidingWardrobeDoorTool(InteriorDoorTool):
    """Equal sliding panels adapt in number while keeping their physical bounds."""

    door_style = "sliding_wardrobe"
    command_name = "ARCHDOORWARDROBE"
    default_width_m = .60

    def _style_kwargs(self):
        from .linework import _wardrobe_limits

        minimum, maximum = _wardrobe_limits(self._doc, self.door_style, None, None)
        return {**super()._style_kwargs(), "wardrobe_leaf_min": minimum,
                "wardrobe_leaf_max": maximum}


class HingedWardrobeDoorTool(SlidingWardrobeDoorTool):
    """Hinged wardrobe inserted at the midpoint of the available wall span."""

    door_style = "hinged_wardrobe"
    fixed_frame_width_m = .05
    fixed_leaf_thickness_m = .02

    def _style_kwargs(self):
        return {**super()._style_kwargs(), "wardrobe_style_version": 2}

    def _ask_hand(self):
        self.prompt("Pick the hinge side for the unpaired wardrobe leaf or [Width]:")

    def _ask_side(self):
        self._stage = "side"
        self.prompt("Specify a point on the wardrobe opening side or [Width]:")

    def _accept_width(self):
        from .doorstyles import parameters

        try:
            parameters(self._width, **self._style_kwargs())
        except ValueError as exc:
            _report(self.ctx, exc)
            self._ask_width()
            return
        super()._accept_width()

    def _ask_center(self):
        from .doorstyles import hinged_wardrobe_layout
        from .linework import pair_info

        self.entity_picker = False
        try:
            info = pair_info(self._doc, self._first, self._second)
            self._info = info
            a, b, n = info["start"], info["end"], info["n"]
            self._center = ((a[0] + b[0]) / 2 + n[0] * info["thickness"] / 2,
                            (a[1] + b[1]) / 2 + n[1] * info["thickness"] / 2)
            self._command()  # Check the centered cut before asking for a hand.
            self.last_point = self._center
            dimensions = self._style_kwargs()
            layout = hinged_wardrobe_layout(
                self._width, self._frame_width, self._leaf_thickness,
                dimensions["wardrobe_leaf_min"], dimensions["wardrobe_leaf_max"])
        except ValueError as exc:
            _report(self.ctx, exc)
            self._center = None
            self._ask_width()
            return
        if layout["leaf_count"] % 2:
            self._stage = "hinge"
            self._ask_hand()
        else:
            self._ask_side()

    def on_option(self, text):
        if self._stage in ("hinge", "side") and self.option(text) == "W":
            self._ask_width()
            return True
        return super().on_option(text)

    def _commit(self):
        try:
            self.ctx.execute(self._command())
        except ValueError as exc:
            _report(self.ctx, exc)
            self._ask_width()
            return
        self.ctx.echo(tr("Opening created; the wall faces are cut at the jambs."))
        self.ctx.finish()


class CenteredSlidingWardrobeDoorTool(SlidingWardrobeDoorTool):
    """Sliding panels centered in the free wall span and through its depth."""

    fixed_frame_width_m = .05
    fixed_leaf_thickness_m = .02

    def _style_kwargs(self):
        return {**super()._style_kwargs(), "wardrobe_style_version": 3}

    def _accept_width(self):
        from .doorstyles import parameters

        try:
            parameters(self._width, **self._style_kwargs())
        except ValueError as exc:
            _report(self.ctx, exc)
            self._ask_width()
            return
        super()._accept_width()

    def _ask_center(self):
        from .linework import pair_info

        self.entity_picker = False
        try:
            info = pair_info(self._doc, self._first, self._second)
            self._info = info
            a, b, n = info["start"], info["end"], info["n"]
            self._center = ((a[0] + b[0]) / 2 + n[0] * info["thickness"] / 2,
                            (a[1] + b[1]) / 2 + n[1] * info["thickness"] / 2)
            self._command()  # Validate the cut and track depth before preview.
            self.last_point = self._center
        except ValueError as exc:
            _report(self.ctx, exc)
            self._center = None
            self._ask_width()
            return
        self._ask_side()

    def _ask_side(self):
        self._stage = "side"
        self.prompt("Pick the front track side for the wardrobe panels or [Width]:")

    def on_option(self, text):
        if self._stage == "side" and self.option(text) == "W":
            self._ask_width()
            return True
        return super().on_option(text)

    def _commit(self):
        try:
            self.ctx.execute(self._command())
        except ValueError as exc:
            _report(self.ctx, exc)
            self._ask_width()
            return
        self.ctx.echo(tr("Opening created; the wall faces are cut at the jambs."))
        self.ctx.finish()


class SlidingExteriorDoorTool(InteriorDoorTool):
    door_style = "sliding_exterior"
    command_name = "ARCHDOOREXTERIORSLIDING"
    default_width_m = 2.5


class ElevatorDoorTool(InteriorDoorTool):
    """A 1.10 m total opening with two centrally sliding panels."""

    door_style = "elevator"
    command_name = "ARCHDOORELEVATOR"
    default_width_m = 1.10
    center_prompt = "Specify opening center, or [Middle] for the available span:"

    def _ask_width(self):
        # The standard setup already converted the fixed physical opening,
        # jamb and leaf dimensions to the document's drawing units.
        self._accept_width()


class SwingGlassDoorTool(InteriorDoorTool):
    """Glass swing leaf: 1.00 x 2.20 m, 2 cm thick, pivot at 10 cm, centred."""

    door_style = "swing_glass"
    command_name = "ARCHDOORSWINGGLASS"
    default_width_m = 1.00
    fixed_frame_width_m = .01
    fixed_leaf_thickness_m = .02


class SingleLeafWindowTool(_CarpentryTool):
    kind = "window"
    # Croquis del usuario: 5 cm en los marcos extremos de las ventanas rectas.
    fixed_frame_width_m = .05
    window_style = "casement_single"
    command_name = "ARCHWINDOW"
    default_width_m = .8


class VanoWindowTool(SingleLeafWindowTool):
    window_style = VANO_STYLE
    command_name = VANO_COMMAND
    default_width_m = 1.0


class DoubleCasementWindowTool(SingleLeafWindowTool):
    window_style = "casement_double"
    command_name = "ARCHWINDOWDOUBLE"
    default_width_m = 1.2


class DoubleSlidingWindowTool(SingleLeafWindowTool):
    window_style = "sliding_double"
    command_name = "ARCHWINDOWSLIDING"
    default_width_m = 1.2


class MontanteSlidingWindowTool(DoubleSlidingWindowTool):
    window_style = "sliding_montante"
    command_name = "ARCHWINDOWSLIDINGMONTANTE"


class FloorSlidingWindowTool(DoubleSlidingWindowTool):
    fixed_frame_width_m = .05  # Same 5/8 cm profile as the corresponding window.
    window_style = "sliding_floor"
    command_name = "ARCHWINDOWFLOOR"
    default_width_m = 1.8


class TripleSlidingFloorWindowTool(FloorSlidingWindowTool):
    fixed_frame_width_m = None  # Preserve pre-dev12 full-height/storefront profile.
    window_style = "sliding_floor_triple"
    command_name = "ARCHWINDOWFLOORTRIPLE"
    default_width_m = 3.0


class FloorCasementWindowTool(DoubleCasementWindowTool):
    fixed_frame_width_m = .05  # Same 5/8 cm profile as the corresponding window.
    window_style = "casement_floor"
    command_name = "ARCHWINDOWFLOORCASEMENT"
    default_width_m = 1.6


class SingleLeafFloorWindowTool(SingleLeafWindowTool):
    fixed_frame_width_m = .05  # Same 5/8 cm profile as the corresponding window.
    window_style = "casement_floor_single"
    command_name = "ARCHWINDOWFLOORSINGLE"
    default_width_m = .9


class ShowcaseWindowTool(SingleLeafWindowTool):
    fixed_frame_width_m = None  # Preserve pre-dev12 full-height/storefront profile.
    """Fixed full-width glazing with end frames and no opening leaves."""

    window_style = "storefront"
    command_name = "ARCHWINDOWSTOREFRONT"
    default_width_m = 2.4


class CarpentryEditTool(LineOpeningEditTool):
    """Edit placement/width; wardrobes adopt the current physical profiles."""

    def start(self):
        host = getattr(self.ctx.services, 'window', None)
        selected = getattr(host, '_arquitectura_edit_opening', None)
        if selected is not None:
            host._arquitectura_edit_opening = None
        if super().start() and selected is not None:
            try:
                self._select_opening(selected)
            except ValueError as exc:
                _report(self.ctx, exc)
                self.ctx.finish()

    def _select_opening(self, entity):
        super()._select_opening(entity)
        if self._stage == 'choice':
            self._choice_prompt()

    def _choice_prompt(self):
        info = self._info
        self.ctx.echo(_t('Escribe Nombre para cambiar el nombre del tipo en la memoria.'))
        if info['kind'] == 'window':
            self.ctx.echo(_t('Escribe Persiana para cambiar el cajón de esta ventana en la memoria.'))
        if info.get("door_style") == "elevator":
            self.prompt("Elevator door property [Position/Flip] <Position>:")
        elif info.get("door_style") == "sliding_interior_double":
            self.prompt("Opening property [Position/Width] <Width>:")
        elif info["kind"] == "window" and info.get("window_style", "simple") == "simple":
            self.prompt("Opening property [Position/Width] <Width>:")
        elif info["kind"] == "window" or info.get("door_style") in (
                "interior_double", "interior_double_glazed", "garage_sectional", "sliding_wardrobe", "hinged_wardrobe"):
            self.prompt("Opening property [Position/Width/Flip] <Width>:")
        elif info.get("door_style") == "sliding_interior":
            self.prompt("Sliding door property [Position/Width/Hand] <Width>:")
        elif info.get("door_style") == "sliding_exterior":
            self.prompt("Sliding door property [Position/Width/Hand/Flip] <Width>:")
        else:
            self.prompt("Opening property [Position/Width/Hinge/Flip] <Width>:")

    def on_option(self, text):
        if self._stage == 'choice' and text.strip().casefold() == 'nombre':
            value = self.ctx.ask_text('Nombre en la memoria (vacío usa el nombre del modelo):',
                                      self._info.get('type_name',''))
            if value is not None:
                self._apply(type_name=value)
            return True
        if self._stage == 'choice' and self._info['kind'] == 'window' and text.strip().casefold() == 'persiana':
            choices = ['Sin persiana', 'Con persiana']
            value = self.ctx.ask_choice('Persiana en la memoria de carpintería', choices,
                                        choices[bool(self._info.get('shutter'))])
            if value is not None:
                self._apply(shutter=value == choices[1])
            return True
        option = self.option(text)
        if self._stage == "choice":
            style = self._info.get("door_style")
            if ((style == "elevator" and option not in ("P", "F"))
                    or (style == "sliding_interior_double" and option not in ("P", "W"))
                    or (style in ("sliding_wardrobe", "hinged_wardrobe")
                        and option not in ("P", "W", "F"))):
                self.ctx.echo(tr("Choose one of the opening properties shown in the prompt."))
                self._choice_prompt()
                return True
            if option == "F" and self._info["kind"] == "window":
                self._apply(side=-self._info["side"])
                return True
            if option == "H" and self._info.get("door_style", "").startswith("sliding"):
                self._stage = "hinge"
                self.prompt("Sliding direction [Left/Right] <{hand}>:",
                            hand=tr("Left") if self._info["hinge"] == "left" else tr("Right"))
                return True
        return super().on_option(text)

    def on_enter(self):
        if self._stage == "choice" and self._info.get("door_style") == "elevator":
            self._stage = "position"
            self.last_point = self._info["center"]
            self.prompt("Specify the new opening center on the same wall span:")
            return
        super().on_enter()

    def preview_segments(self, cursor):
        if (self._stage != "position" or self._info.get("door_style")
                not in ("sliding_wardrobe", "hinged_wardrobe")):
            return []
        from .linework import _wardrobe_limits, wardrobe_profiles
        from .symbol_preview import symbol_segments

        info = self._info
        minimum, maximum = _wardrobe_limits(self._doc, "sliding_wardrobe", None, None)
        frame_width, leaf_thickness = wardrobe_profiles(self._doc)
        try:
            point = point2(cursor)
            along = sum((point[i] - info["center"][i]) * info["u"][i] for i in (0, 1))
            center = tuple(info["center"][i] + along * info["u"][i] for i in (0, 1))
            data = {**info, "door_style": "sliding_wardrobe", "wardrobe_leaf_min": minimum,
                    "wardrobe_leaf_max": maximum, "frame_width": frame_width,
                    "leaf_thickness": leaf_thickness, "wardrobe_style_version": 3}
            return symbol_segments(data, center, info["u"], info["n"])
        except ValueError:
            return []


class CarpentryDoorEditTool(CarpentryEditTool):
    kind = "door"


class CarpentryWindowEditTool(CarpentryEditTool):
    kind = "window"
