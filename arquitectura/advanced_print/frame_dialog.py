# SPDX-License-Identifier: GPL-3.0-or-later
"""Review and order model-space frames before publishing."""
from ..textos import _t
import math

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                               QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)


class FrameDialog(QDialog):
    def __init__(self,parent,frames,issues,unit_mm):
        super().__init__(parent)
        self.frames = list(frames)
        self.unit_mm = unit_mm
        self.pages = ()
        self.setWindowTitle(_t('Publicar marcos a PDF'))
        self.resize(800,420)
        root = QVBoxLayout(self)
        root.addWidget(QLabel(_t('Marca las hojas y ordénalas. Deja vacía la última columna para usar la escala detectada.')))
        self.table = QTableWidget(len(frames),5,self)
        self.table.setHorizontalHeaderLabels((_t('Publicar'),_t('Bloque'),_t('Papel (mm)'),_t('Escala detectada'),_t('Escala 1:n (opcional)')))
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        for i,frame in enumerate(frames):
            width,height = frame.paper_mm
            scale = unit_mm/frame.fit_mm_per_unit
            cells = (QTableWidgetItem(),QTableWidgetItem(f'{frame.name} [{frame.handle}]'),
                     QTableWidgetItem(f'{width:g} × {height:g}'),QTableWidgetItem(f'1:{scale:.6g}'),
                     QTableWidgetItem())
            for j,item in enumerate(cells):
                if j!=4:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(i,j,item)
            cells[0].setCheckState(Qt.CheckState.Checked)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.selectRow(0)
        root.addWidget(self.table)
        if issues:
            details = QLabel(_t('{a0} marcos sin geometría imprimible. Pasa el cursor para ver el detalle.', a0=len(issues)))
            details.setToolTip('\n'.join(issues))
            root.addWidget(details)
        bar = QHBoxLayout()
        for title,step in (('Subir',-1),('Bajar',1)):
            button = QPushButton(_t(title))
            button.clicked.connect(lambda _checked=False,offset=step:self._move(offset))
            bar.addWidget(button)
        bar.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(_t('Guardar PDF…'))
        buttons.accepted.connect(self._collect)
        buttons.rejected.connect(self.reject)
        bar.addWidget(buttons)
        root.addLayout(bar)

    def _move(self,step):
        i = self.table.currentRow()
        j = i+step
        if not 0<=i<len(self.frames) or not 0<=j<len(self.frames):
            return
        self.frames[i],self.frames[j] = self.frames[j],self.frames[i]
        for col in range(self.table.columnCount()):
            a,b = self.table.takeItem(i,col),self.table.takeItem(j,col)
            self.table.setItem(i,col,b)
            self.table.setItem(j,col,a)
        self.table.selectRow(j)

    def _collect(self):
        pages = []
        for i,frame in enumerate(self.frames):
            if self.table.item(i,0).checkState()!=Qt.CheckState.Checked:
                continue
            value = self.table.item(i,4).text().strip()
            scale = frame.fit_mm_per_unit
            if value:
                try:
                    denominator = float(value.replace(',','.'))
                    if not math.isfinite(denominator) or denominator<=0.:
                        raise ValueError
                    scale = self.unit_mm/denominator
                    if not math.isfinite(scale):
                        raise ValueError
                except (ValueError,OverflowError):
                    QMessageBox.warning(self,self.windowTitle(),_t('Introduce una escala válida en la hoja {a0}.', a0=i + 1))
                    return
                if scale>frame.fit_mm_per_unit*(1.+1e-9):
                    QMessageBox.warning(self,self.windowTitle(),_t('El marco de la hoja {a0} no cabe a esa escala.', a0=i + 1))
                    return
            pages.append((frame,scale))
        if not pages:
            QMessageBox.warning(self,self.windowTitle(),_t('Marca al menos un formato para publicar.'))
            return
        self.pages = tuple(pages)
        self.accept()
