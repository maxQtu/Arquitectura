# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-element projection settings and optional nonprinting envelopes."""
from .textos import _t
from .actions import _check_modelspace
from .overhead_projections import (elements,Rule,ChangeRule,ChangeBoundary,
    BOUNDARY_APPID,BOUNDARY_LAYER,_polyline_sides)
from .project_files import locate_member


def options_command(ctx,*args):
    from PySide6.QtCore import Qt,QPointF
    from PySide6.QtGui import QPainter,QPen,QColor
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QComboBox,
        QListWidget,QListWidgetItem,QCheckBox,QDialogButtonBox,QInputDialog,QMessageBox,QWidget)
    try:
        d=ctx.document;_check_modelspace(d);_,_,entry,project=locate_member(d)
        rows=tuple(elements(d,include_hidden=True))
        if not rows:raise ValueError('No hay forjados o cubiertas inteligentes en este dibujo.')
        sel={e.dxf.handle for e in ctx.selection}
        matches=[e for e in rows if any(o.dxf.handle in sel for o in e.owners)]
        if len(matches)==1:element=matches[0]
        else:
            labels=[e.label for e in rows];text,ok=QInputDialog.getItem(ctx.host,_t('Proyecciones superiores'),_t('Forjado o cubierta:'),labels,0,False)
            if not ok:return
            element=rows[labels.index(text)]
        old=element.rule
        dlg=QDialog(ctx.host);dlg.setWindowTitle(_t('Proyección superior — ')+element.label);dlg.resize(780,570)
        layout=QVBoxLayout(dlg)
        intro=QLabel(_t('Configura el elemento original de esta planta. Guarda este DXF y actualiza la planta inferior con ARCHPLANTPROJECTIONS. No se modifican archivos cerrados.'),dlg)
        intro.setWordWrap(True);layout.addWidget(intro)
        form=QFormLayout();mode=QComboBox(dlg)
        for label,value in (('Solo vuelos (por defecto)','flights'),('Todo el perímetro','all'),('Bordes seleccionados','selected'),('Desactivar proyección','off')):mode.addItem(label,value)
        mode.setCurrentIndex(mode.findData(old.mode));form.addRow(_t('Representación'),mode)
        dest=QComboBox(dlg);dest.addItem(_t('Automático: nivel inmediatamente inferior compatible'),'')
        origins=[l for l in project.levels if l.id in entry.levels]
        for l in sorted(project.levels,key=lambda x:x.elevation_m,reverse=True):
            if l.kind!='roof' and l.id not in entry.levels and any(l.elevation_m<a.elevation_m-1e-7 and set(l.blocks)&set(a.blocks) for a in origins):
                blocks=', '.join(b.name for b in project.blocks if b.id in l.blocks)
                dest.addItem(f'{l.name} ({blocks}) · {l.elevation_m:+.2f} m',l.id)
        if old.destination and dest.findData(old.destination)<0:dest.addItem('Destino anterior (revisar): '+old.destination,old.destination)
        dest.setCurrentIndex(max(0,dest.findData(old.destination)));form.addRow(_t('Nivel de destino'),dest)
        holes=QCheckBox(_t('Proyectar también el perímetro de patios y huecos asociados'),dlg);holes.setChecked(old.holes);form.addRow(holes)
        layout.addLayout(form)
        note=QLabel(_t('En modo Bordes seleccionados, marca los tramos en la lista. Si se modifica el contorno, vuelve a confirmarlos. Las curvas se muestran mediante una aproximación.'),dlg);note.setWordWrap(True);layout.addWidget(note)
        edges=QListWidget(dlg)
        for i,s in enumerate(element.sides):
            a,b=s[0],s[-1];item=QListWidgetItem(f'{i+1:02d}   ({a[0]:.3f}, {a[1]:.3f}) → ({b[0]:.3f}, {b[1]:.3f})',edges)
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if old.signature==element.signature and i in old.sides else Qt.CheckState.Unchecked)
        class Preview(QWidget):
            def __init__(self):super().__init__(dlg);self.setMinimumSize(320,270)
            def paintEvent(self,event):
                p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.fillRect(self.rect(),QColor('#f6f7f8'))
                xs,ys=zip(*[v for side in element.sides for v in side]);cx=(min(xs)+max(xs))/2;cy=(min(ys)+max(ys))/2
                scale=min((self.width()-50)/max(max(xs)-min(xs),1e-9),(self.height()-50)/max(max(ys)-min(ys),1e-9))
                def pt(v):return QPointF(self.width()/2+(v[0]-cx)*scale,self.height()/2-(v[1]-cy)*scale)
                for i,side in enumerate(element.sides):
                    selected=edges.item(i).checkState()==Qt.CheckState.Checked
                    p.setPen(QPen(QColor('#2874a9' if selected else '#4c4c4c'),3 if selected else 1.4))
                    for a,b in zip(side,side[1:]):p.drawLine(pt(a),pt(b))
                    a,b=side[(len(side)-1)//2],side[len(side)//2];m=pt(((a[0]+b[0])/2,(a[1]+b[1])/2));p.setPen(QColor('#202020'));p.drawText(m+QPointF(5,-5),str(i+1))
                p.end()
        preview=Preview();horizontal=QHBoxLayout();horizontal.addWidget(preview,1);horizontal.addWidget(edges,1);layout.addLayout(horizontal,1)
        def refresh(*_):
            edges.setEnabled(mode.currentData()=='selected');holes.setEnabled(mode.currentData()!='off');dest.setEnabled(mode.currentData()!='off');preview.update()
        edges.itemChanged.connect(refresh);mode.currentIndexChanged.connect(refresh);refresh()
        footer=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel,dlg);layout.addWidget(footer)
        def accept():
            try:
                if ctx.document is not d:raise ValueError('Ha cambiado el dibujo activo.')
                selected=tuple(i for i in range(edges.count()) if edges.item(i).checkState()==Qt.CheckState.Checked) if mode.currentData()=='selected' else ()
                rule=Rule(mode.currentData(),holes.isChecked(),dest.currentData(),selected,element.signature if selected else '')
                if rule!=old:ctx.execute(ChangeRule(d,element,rule))
                dlg.accept();ctx.echo(_t('Configuración de proyección guardada en el dibujo activo. Guarda este DXF y sincroniza su planta inferior.'))
            except Exception as exc:QMessageBox.warning(dlg,_t('Proyecciones superiores'),_t(str(exc)))
        footer.accepted.connect(accept);footer.rejected.connect(dlg.reject);dlg.exec()
    except Exception as exc:ctx.echo(_t('Proyecciones superiores: ')+_t(str(exc)))


def boundary_command(ctx,*args):
    from PySide6.QtWidgets import QInputDialog,QMessageBox
    try:
        d=ctx.document;_check_modelspace(d);locate_member(d)
        actions=['Añadir contorno auxiliar','Sustituir todos los contornos auxiliares','Eliminar todos los contornos auxiliares']
        choice,ok=QInputDialog.getItem(ctx.host,_t('Envolvente inferior'),_t('Operación:'),actions,0,False)
        if not ok:return
        if choice==actions[2]:
            cmd=ChangeBoundary(d,clear=True)
            if not cmd.changed:ctx.echo(_t('No hay contornos auxiliares.'));return
            if QMessageBox.question(ctx.host,_t('Envolvente inferior'),_t('¿Eliminar solo los contornos auxiliares? No se modifican los originales.'),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        else:
            candidates=[]
            for e in d.doc.modelspace().query('LWPOLYLINE POLYLINE'):
                if e.has_xdata(BOUNDARY_APPID) or e.has_xdata('INGECAD_ARCH_PLANT_REFERENCE') or e.has_xdata('INGECAD_ARCH_PLANT_PROJECTION') or e.has_xdata('INGECAD_ARCH_LEVEL_ZONE'):continue
                try:
                    sides=_polyline_sides(d,e)
                    from .slabs import polygon
                    polygon(tuple(p for side in sides for p in side[:-1]))
                except (ValueError,TypeError,ArithmeticError):continue
                candidates.append(e)
            sel={e.dxf.handle for e in ctx.selection};chosen=tuple(e for e in candidates if e.dxf.handle in sel)
            if not chosen:
                if not candidates:raise ValueError('Dibuja primero una polilínea cerrada de la envolvente inferior y selecciónala.')
                labels=[f'{e.dxf.handle} · {e.dxf.layer} · inicio {_polyline_sides(d,e)[0][0]}' for e in candidates]
                text,ok=QInputDialog.getItem(ctx.host,_t('Envolvente inferior'),_t('Selecciona una polilínea cerrada (puedes preseleccionar varias antes del comando):'),labels,0,False)
                if not ok:return
                chosen=(candidates[labels.index(text)],)
            cmd=ChangeBoundary(d,chosen,clear=choice==actions[1])
        if ctx.document is not d:raise ValueError('Ha cambiado el dibujo activo.')
        if cmd.changed:ctx.execute(cmd)
        ctx.echo(_t('Envolvente auxiliar actualizada en ')+BOUNDARY_LAYER+_t('. Ejecuta ARCHPLANTPROJECTIONS y guarda la planta.'))
    except Exception as exc:ctx.echo(_t('Envolvente inferior: ')+_t(str(exc)))
