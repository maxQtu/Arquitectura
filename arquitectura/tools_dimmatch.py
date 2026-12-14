# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations
from core.i18n import tr
from tools.base import Tool
from .tools import _document,_report

class MatchDimensionTool(Tool):
    entity_picker=True; wants_selection=False
    def start(self):
        self.name='ARCHMATCHDIMENSION'; self._source=None; self._stage='source'
        try:self._doc=_document(self.ctx)
        except ValueError as exc:_report(self.ctx,exc); self.ctx.finish(); return
        self.prompt('Select source dimension:')
    def ortho_applies(self):return False
    def _pick(self,p):
        picker=getattr(self.ctx.services,'pick_entity',None); return picker(p) if picker else None
    def on_point(self,p):
        try:
            from .dimmatch import _validate,match_dimension
            ent=self._pick(p)
            if self._stage=='source':
                _validate(self._doc,ent); self._source=ent; self._stage='target'; self.prompt('Select destination dimension:'); return
            _validate(self._doc,ent,True); self.ctx.execute(match_dimension(self._doc,self._source,ent))
            self.ctx.echo(tr('Dimension properties matched.')); self.ctx.finish(); self._stage='done'
        except ValueError as exc:_report(self.ctx,exc)
    def on_cancel(self):self.ctx.finish()
