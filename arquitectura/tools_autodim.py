# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations
from core.i18n import tr
from tools.base import Tool
from .tools import _default_scale, _document, _report


class AutomaticDimensionTool(Tool):
    entity_picker=True
    wants_selection=False
    pick_prompt = 'Select a stair, railing, slab opening or closed enclosure, or pick an internal point [Tab: exterior; Esc to finish]:'
    exterior_prompt = 'Select a railing, slab opening or closed outline [Tab: interior; Esc to finish]:'

    def start(self):
        self.name='ARCHAUTODIMENSION'
        self._exterior=False
        try:
            self._doc=_document(self.ctx)
            self._factor=_default_scale(self.ctx,self._doc)
            if self._factor is None:
                self.ctx.finish(); return
            from .tools_lines import _install_wall_axis_tab
            _install_wall_axis_tab(getattr(self.ctx.services, "window", None))
        except ValueError as exc:
            _report(self.ctx,exc); self.ctx.finish(); return
        self._mode_prompt()

    def _mode_prompt(self):
        self.prompt(self.exterior_prompt if self._exterior else self.pick_prompt)

    def on_key(self,key):
        return self.cycle_dimension_option() if key == 'Tab' else False

    def cycle_dimension_option(self):
        self._exterior=not self._exterior
        self._mode_prompt()
        return True

    def ortho_applies(self): return False

    def on_point(self,point):
        try:
            picker=getattr(self.ctx.services,'pick_entity',None)
            entity=picker(point) if picker else None
            from .autodim import automatic_dimensions_at_point, automatic_exterior_dimensions

            aperture = getattr(self.ctx.services,'pick_tolerance',None)
            tolerance = aperture() if callable(aperture) else None
            cmd = (automatic_exterior_dimensions(self._doc, entity, self._factor,
                                                  point=point,tolerance=tolerance) if self._exterior
                   else automatic_dimensions_at_point(self._doc, point, self._factor,
                                                       entity=entity,tolerance=tolerance))
            self.ctx.execute(cmd)
            self.ctx.echo(tr('Automatic dimensions created: {count}.', count=len(cmd.commands)))
        except ValueError as exc:
            _report(self.ctx,exc)
        self._mode_prompt()

    def on_enter(self):
        self._mode_prompt()

    def on_cancel(self): self.ctx.finish()
