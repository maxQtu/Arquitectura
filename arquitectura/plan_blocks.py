# SPDX-License-Identifier: GPL-3.0-or-later
"""Undoable native blocks with local line and text geometry."""
from .textos import _t
import uuid
from core.commands import Command
from ezdxf.entities import Insert
from ezdxf.enums import TextEntityAlignment
from .actions import _check_modelspace


class AddPlanBlock(Command):
    needs_regen = True
    touches_blocks = True

    def __init__(self, document, *, name, prefix, layer, color, origin, lines,
                 linetype=None, appid=None, tags=(), texts=(), arcs=(),
                 linetype_description='Hueco de forjado - discontinuo', block_xdata=()):
        _check_modelspace(document)
        self.name=name; self.drawing=document.doc; self.space(document)
        self.layer=layer; self.color=color; self.lines=tuple(lines)
        self.texts=tuple(texts)
        self.arcs=tuple(arcs)
        self.linetype_description = linetype_description
        self.block_xdata = tuple(block_xdata)
        self.linetype=linetype; self.appid=appid; self.tags=tuple(tags)
        self.block_name=prefix+uuid.uuid4().hex
        self.entity=Insert.new(dxfattribs={'name':self.block_name,'insert':(*origin,0),'layer':layer,'color':256})
        if appid: self.entity.set_xdata(appid,self.tags)
        self.entities=[self.entity]; self.applied=False; self._block=None
        self._created_layer=False

    def _cleanup_layer(self):
        if self._created_layer and self.layer in self.drawing.layers:
            if str(self.drawing.header.get('$CLAYER','0')).casefold()!=self.layer.casefold() and not any(
                str(e.dxf.get('layer','0')).casefold()==self.layer.casefold() for b in self.drawing.blocks for e in b):
                self.drawing.layers.remove(self.layer); self._created_layer=False

    def define(self, *, base_point=(0,0,0)):
        block=self.drawing.blocks.new(self.block_name,base_point=base_point)
        try:
            if self.linetype:
                name, pattern = self.linetype
                if name not in self.drawing.linetypes:
                    self.drawing.linetypes.new(name, dxfattribs={
                        'description': self.linetype_description, 'pattern': pattern,
                    })
            if self.appid:
                if self.appid not in self.drawing.appids:
                    self.drawing.appids.new(self.appid)
                block.block_record.set_xdata(self.appid, self.tags)
            for appid, tags in self.block_xdata:
                if appid not in self.drawing.appids:
                    self.drawing.appids.new(appid)
                block.block_record.set_xdata(appid, tags)
            for a,b,attrs in self.lines: block.add_line(a,b,dxfattribs=attrs)
            for center,radius,a,b,attrs in self.arcs:
                block.add_arc(center,radius,a,b,dxfattribs=attrs)
            for value,point,height,*rotation in self.texts:
                text=block.add_text(value,dxfattribs={'height':height,'layer':'0','color':0,
                                                      'rotation':rotation[0] if rotation else 0.})
                text.set_placement(point,align=TextEntityAlignment.MIDDLE_CENTER)
        except Exception:
            self.drawing.blocks.delete_block(self.block_name,safe=False)
            raise
        self._block=block.block_record

    def do(self,document):
        if document.doc is not self.drawing or self.applied: raise ValueError('Operacion de bloque no valida.')
        layers=self.drawing.layers
        if self.layer in layers and layers.get(self.layer).is_locked(): raise ValueError(_t('La capa {a0} esta bloqueada.', a0=self.layer))
        created=False
        try:
            if self.layer not in layers:
                layers.add(self.layer,color=self.color); self._created_layer=True
            if self.block_name not in self.drawing.blocks:
                self.define()
                created=True
            elif self.drawing.blocks.get(self.block_name).block_record is not self._block:
                raise ValueError('El nombre del bloque ya esta ocupado.')
            self._space.add_entity(self.entity)
        except Exception:
            if self.entity.dxf.get('owner')==self._space.block_record_handle: self._space.unlink_entity(self.entity)
            if created: self.drawing.blocks.delete_block(self.block_name,safe=False); self._block=None
            self._cleanup_layer(); raise
        self.applied=True; self.removed_handles=[]; document.dirty=True

    def undo(self,document):
        if document.doc is not self.drawing: raise ValueError('Utiliza el dibujo original.')
        if not self.applied: return
        self._space.unlink_entity(self.entity); self.removed_handles=[self.entity.dxf.handle]
        try: self.drawing.blocks.delete_block(self.block_name,safe=True); self._block=None
        except Exception: pass  # Independent copies can still need the block.
        self._cleanup_layer(); self.applied=False; document.dirty=True
