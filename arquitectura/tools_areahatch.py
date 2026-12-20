# SPDX-License-Identifier: GPL-3.0-or-later
"""Select interior regions, then orient and space a native line hatch."""
from __future__ import annotations
from .textos import _t

import math
from tools.base import Tool
from .actions import _check_modelspace
from .areahatch import HatchEnclosedAreas, normalized_region, region_key
from .roomdetect import room_boundary_at
from .tools import _document, _report
from .tools_areaincluded import IncludedAreaTool


class HatchEnclosedAreasTool(Tool):
    command = 'ARCHHATCHENCLOSED'
    wants_selection = False
    modifies_selection = False

    def start(self):
        self.name = self.command
        self._regions = []
        self._keys = set()
        self._stage = 'areas'
        self._reference1 = self._reference2 = None
        self._angle = 0.0
        self._interval = 0.20
        self._highlight = []
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt('Rayar area encerrada: selecciona un punto interior (Enter para continuar):')

    def ortho_applies(self):
        return False

    def on_cancel(self):
        self.ctx.finish()

    def _prompt_stage(self):
        messages = {
            'areas': f'Areas seleccionadas: {len(self._regions)}. Otra area (Enter para continuar):',
            'reference1': 'Primer punto de referencia del rayado:',
            'reference2': 'Segundo punto de referencia (direccion base):',
            'angle': 'Angulo adicional respecto a los dos puntos en grados <0>:',
            'interval': 'Intervalo entre lineas de rayado en unidades del plano <0.20>:',
        }
        self.prompt(messages[self._stage])

    def on_point(self, point):
        try:
            xy = (float(point[0]), float(point[1]))
            if not all(math.isfinite(v) for v in xy):
                raise ValueError('Selecciona un punto valido.')
            if self._stage == 'areas':
                boundary = room_boundary_at(self._doc, xy, tolerant_openings=True)
                rows = normalized_region(boundary)
                key = region_key(rows)
                if key in self._keys:
                    raise ValueError('Esta area ya esta seleccionada.')
                if len(self._regions) >= 100:
                    raise ValueError('Maximo 100 areas por operacion.')
                self._keys.add(key)
                self._regions.append(boundary)
                self._highlight.extend(IncludedAreaTool._boundary_segments(boundary.points, boundary.bulges))
            elif self._stage == 'reference1':
                self._reference1 = xy
                self._stage = 'reference2'
            elif self._stage == 'reference2':
                if math.dist(xy, self._reference1) < 1e-10:
                    raise ValueError('El segundo punto debe ser distinto del primero.')
                self._reference2 = xy
                self._stage = 'angle'
            else:
                self.ctx.echo(_t('Introduce el angulo o intervalo en la linea de comandos.'))
                return
        except (ValueError, TypeError, ArithmeticError) as exc:
            _report(self.ctx, exc)
        self._prompt_stage()

    def _number(self, text, label):
        value = float(str(text).strip().replace(',', '.'))
        if not math.isfinite(value):
            raise ValueError(_t('{a0} debe ser un numero finito.', a0=label))
        return value

    def on_option(self, text):
        if self._stage not in ('angle', 'interval'):
            return False
        try:
            if self._stage == 'angle':
                self._angle = self._number(text, 'El angulo')
                self._stage = 'interval'
                self._prompt_stage()
            else:
                interval = self._number(text, 'El intervalo')
                if interval <= 1e-8:
                    raise ValueError('El intervalo debe ser mayor que cero.')
                self._interval = interval
                self._commit()
        except (ValueError, TypeError, OverflowError) as exc:
            _report(self.ctx, exc)
        return True

    def on_enter(self):
        if self._stage == 'areas':
            if not self._regions:
                self.ctx.echo(_t('Selecciona al menos un area cerrada.'))
                return
            self._stage = 'reference1'
            self._prompt_stage()
        elif self._stage in ('reference1', 'reference2'):
            self._prompt_stage()
        elif self._stage == 'angle':
            self._stage = 'interval'
            self._prompt_stage()
        elif self._stage == 'interval':
            self._commit()

    def _commit(self):
        try:
            cmd = HatchEnclosedAreas(self._doc, self._regions, self._reference1,
                                     self._reference2, self._angle, self._interval)
            self.ctx.execute(cmd)
        except (ValueError, ArithmeticError) as exc:
            _report(self.ctx, exc)
            self._prompt_stage()
            return
        self.ctx.echo(_t('Rayado creado en {a0} area(s).', a0=len(cmd.entities)))
        self.ctx.finish()

    def overlay(self, cursor):
        return {'chosen': self._highlight} if self._highlight and self._stage == 'areas' else {}
