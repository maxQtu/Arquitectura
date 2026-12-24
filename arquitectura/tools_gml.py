# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive polygon selection for parcel and building GML exports."""
from __future__ import annotations
from .textos import _t
from .lugares import start_path

from core.i18n import tr
from tools.base import Tool
from .tools import _document, _report
from .actions import _check_modelspace
from .gml_export import (extract_polygon, generate_gml, generate_building_gml,
                         prepare_polygon, save_gml, CRS_CODES, CONSTRUCTION_CONDITIONS)


class _GmlExportTool(Tool):
    wants_selection=True
    modifies_selection=False
    kind='parcel'

    def start(self):
        self.name = 'ARCHGMLPARCEL' if self.kind == 'parcel' else 'ARCHGMLBUILDING'
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()

    def selection_prompt(self):
        return ('Selecciona una polilínea cerrada y pulsa Enter para exportar parcela:'
                if self.kind == 'parcel' else
                'Selecciona los polígonos cerrados de vivienda y anexos; pulsa Enter:')

    def on_selection(self, entities):
        try:
            if self.kind == 'parcel' and len(entities) != 1:
                raise ValueError('Selecciona una polilínea cerrada para parcela.')
            polygons = [extract_polygon(entity, accept_joined=(self.kind == 'building')) for entity in entities]
            pts = polygons[0] if polygons else None
            from PySide6.QtCore import QSettings
            from PySide6.QtWidgets import (QDialog,QFormLayout,QComboBox,QLineEdit,
                                           QDialogButtonBox,QSpinBox,QLabel,QFileDialog,QMessageBox,
                                           QTableWidget,QTableWidgetItem,QHeaderView,
                                           QDoubleSpinBox,QPushButton,QHBoxLayout,QWidget)
            owner=getattr(self.ctx.services,'window',None)
            dlg=QDialog(owner)
            dlg.setWindowTitle(_t('Exportar GML de ')+(_t('parcela') if self.kind=='parcel' else _t('edificio')))
            form=QFormLayout(dlg)
            advice=QLabel(_t('Requiere coordenadas UTM reales en metros; no transforma dibujos locales.'))
            advice.setWordWrap(True)
            form.addRow(advice)
            codes=QComboBox(dlg)
            for code in CRS_CODES:
                label = {25829: 'UTM 29N (EPSG:25829)',
                         25830: 'UTM 30N (EPSG:25830)',
                         25831: 'UTM 31N (EPSG:25831)',
                         32628: 'UTM 28N (EPSG:32628)'}[code]
                codes.addItem(label, code)
            codes.setCurrentIndex(1)
            form.addRow(_t('Sistema de referencia:'),codes)
            identity=QLineEdit(dlg)
            identity.setPlaceholderText(_t('Referencia catastral de parcela (14 caracteres)'))
            identity.setMaxLength(14)
            form.addRow(_t('Referencia catastral de parcela:'),identity)
            floors=None
            condition = None
            if self.kind=='building':
                floors=QSpinBox(dlg)
                floors.setRange(1,150)
                floors.setValue(1)
                form.addRow(_t('Número de plantas del edificio:'),floors)
                condition = QComboBox(dlg)
                for label, value in [('Funcional', 'functional'),
                                     ('Deficiente', 'declined'), ('Ruina', 'ruin')]:
                    condition.addItem(label, value)
                form.addRow(_t('Estado de conservación:'),condition)
            group_choices = []
            area_fields = []
            if self.kind == 'building':
                description = QLabel(_t('Clasifica cada contorno y revisa su superficie construida (m²). '
                                     'Se propone inicialmente la superficie de la huella, que puede diferir de la construida real, especialmente con varias plantas. '
                                     'Las piscinas descubiertas no requieren este dato.'))
                description.setWordWrap(True)
                form.addRow(_t(description))
                table = QTableWidget(0, 4, dlg)
                table.setHorizontalHeaderLabels((_t('Contorno'), _t('Capa CAD'), _t('Tipo'), _t('Sup. construida (m²)')))
                table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
                included = {str(e.dxf.handle) for e in entities}
                def add_row(entity, polygon):
                    i = table.rowCount()
                    table.insertRow(i)
                    table.setItem(i, 0, QTableWidgetItem(str(i + 1)))
                    table.setItem(i, 1, QTableWidgetItem(str(entity.dxf.layer)))
                    combo = QComboBox(table)
                    for label, value in [('Vivienda','dwelling'),('Anexo edificado','annex'),
                                         ('Porche cubierto','porch'),('Aparcamiento','garage'),
                                         ('Almacén','store'),('Terraza','TERRAZA'),
                                         ('Comercio','COMERCIO'),
                                         ('Elementos comunes','ELEMENTOS_COMUNES'),
                                         ('Religioso','RELIGIOSO'),('Sanidad','SANIDAD'),
                                         ('Enseñanza','ENSENANZA'),('Deportivo','DEPORTIVO'),
                                         ('Piscina descubierta','pool')]:
                        combo.addItem(label, value)
                    table.setCellWidget(i, 2, combo)
                    group_choices.append(combo)
                    area_edit = QDoubleSpinBox(table)
                    area_edit.setRange(0.01, 100000000.0)
                    area_edit.setDecimals(2)
                    area_edit.setSuffix(' m²')
                    try:
                        _pts, area_m2 = prepare_polygon(polygon, codes.currentData())
                        area_edit.setValue(round(area_m2, 2))
                    except Exception:
                        area_edit.setValue(0.01)
                    table.setCellWidget(i, 3, area_edit)
                    saved = QSettings('IngeCAD', 'Arquitectura').value(
                        'gml/' + str(entity.dxf.layer))
                    if saved:
                        saved_type, _, saved_area = str(saved).partition('|')
                        pos = combo.findData(saved_type)
                        if pos >= 0:
                            combo.setCurrentIndex(pos)
                        try:
                            area_edit.setValue(float(saved_area))
                        except ValueError:
                            pass
                    combo.currentIndexChanged.connect(
                        lambda _index, edit=area_edit, typ=combo: edit.setEnabled(typ.currentData() != 'pool'))
                    area_fields.append(area_edit)
                    polygons.append(polygon) if i >= len(polygons) else None
                    table.setMinimumHeight(min(350, 70 + 35 * table.rowCount()))
                for entity, polygon in zip(list(entities), list(polygons)):
                    add_row(entity, polygon)
                # Add contours by layer, without picking overlapping polylines.
                layer_row = QWidget(dlg); layer_layout = QHBoxLayout(layer_row)
                layer_layout.setContentsMargins(0, 0, 0, 0)
                layer_combo = QComboBox(layer_row)
                by_layer = {}
                for entity in self._doc.current_space():
                    if entity.dxftype() not in ('LWPOLYLINE', 'POLYLINE'):
                        continue
                    if bool(entity.dxf.get('invisible', 0)):
                        continue
                    try:
                        polygon = extract_polygon(entity, accept_joined=True)
                    except Exception:
                        continue
                    by_layer.setdefault(str(entity.dxf.layer), []).append((entity, polygon))
                for layer in sorted(by_layer, key=str.casefold):
                    layer_combo.addItem(f'{layer} ({len(by_layer[layer])})', layer)
                add_button = QPushButton(_t('Añadir contornos de la capa'), layer_row)
                def add_layer():
                    for entity, polygon in by_layer.get(layer_combo.currentData(), ()):
                        if str(entity.dxf.handle) in included:
                            continue
                        included.add(str(entity.dxf.handle))
                        add_row(entity, polygon)
                add_button.clicked.connect(add_layer)
                layer_layout.addWidget(layer_combo, 1)
                layer_layout.addWidget(add_button)
                form.addRow(_t('Añadir por capa:'), layer_row)
                form.addRow(table)
            buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
            form.addRow(buttons)
            buttons.accepted.connect(dlg.accept)
            buttons.rejected.connect(dlg.reject)
            if dlg.exec()!=QDialog.Accepted:
                self.ctx.finish()
                return
            if self.kind=='parcel' and len(identity.text().strip()) != 14:
                raise ValueError('La referencia identificadora de parcela debe tener 14 caracteres.')
            if self.kind == 'building':
                dwellings = [p for p, combo in zip(polygons, group_choices)
                             if combo.currentData() == 'dwelling']
                annexes = [p for p, combo in zip(polygons, group_choices)
                           if combo.currentData() == 'annex']
                pools = [p for p, combo in zip(polygons, group_choices)
                         if combo.currentData() == 'pool']
                porches = [p for p, combo in zip(polygons, group_choices)
                           if combo.currentData() == 'porch']
                garages = [p for p, combo in zip(polygons, group_choices)
                           if combo.currentData() == 'garage']
                stores = [p for p, combo in zip(polygons, group_choices)
                          if combo.currentData() == 'store']
                group_labels = {'dwelling':'VIVIENDA','annex':'ANEXOS',
                                'porch':'PORCHE','garage':'APARCAMIENTO',
                                'store':'ALMACEN','TERRAZA':'TERRAZA',
                                'COMERCIO':'COMERCIO',
                                'ELEMENTOS_COMUNES':'ELEMENTOS_COMUNES',
                                'RELIGIOSO':'RELIGIOSO','SANIDAD':'SANIDAD',
                                'ENSENANZA':'ENSENANZA','DEPORTIVO':'DEPORTIVO'}
                built_areas = {name: [] for name in group_labels.values()}
                for combo, area_widget in zip(group_choices, area_fields):
                    name = group_labels.get(combo.currentData())
                    if name:
                        built_areas[name].append(area_widget.value())
                extra = {name: [p for p, combo in zip(polygons, group_choices)
                                 if combo.currentData() == name]
                         for name in ('TERRAZA','COMERCIO','ELEMENTOS_COMUNES',
                                      'RELIGIOSO','SANIDAD','ENSENANZA','DEPORTIVO')}
                settings = QSettings('IngeCAD', 'Arquitectura')
                for row, combo in enumerate(group_choices):
                    settings.setValue('gml/' + table.item(row, 1).text(),
                        f'{combo.currentData()}|{area_fields[row].value():.2f}')
                content, summary = generate_building_gml(dwellings, annexes,
                    epsg=codes.currentData(), identifier=identity.text(),
                    floors=floors.value(), condition=condition.currentData(),
                    pools=pools, porches=porches, garages=garages, stores=stores,
                    gross_floor_areas=built_areas, extra_groups=extra,
                    contour_names={group_labels[combo.currentData()]:
                        [table.item(row, 1).text() for row, c in enumerate(group_choices)
                         if c.currentData() == combo.currentData()]
                        for combo in group_choices
                        if combo.currentData() in group_labels})
                area = sum(summary.values())
            else:
                content, area = generate_gml(self.kind, pts, epsg=codes.currentData(),
                    identifier=identity.text(), floors=1)
            file_name='parcela_' if self.kind=='parcel' else 'edificio_'
            path,_=QFileDialog.getSaveFileName(owner,_t('Guardar archivo GML'),
                start_path(self.ctx.host,file_name+identity.text().strip()+'.gml'),'GML (*.gml)')
            if path:
                dest=save_gml(path,content)
                self.ctx.echo(_t('Exportado: {a0} | superficie total: {a1:.2f} m² | EPSG:{a2}', a0=dest, a1=area, a2=codes.currentData()))
                QMessageBox.information(owner,_t('Exportar GML'),
                    _t('Archivo guardado. Comprueba su esquema y valida el resultado en la Sede del Catastro.'))
        except (ValueError,OSError,TypeError) as exc:
            _report(self.ctx,exc)
        finally:
            self.ctx.finish()


class ParcelGmlTool(_GmlExportTool):
    kind='parcel'


class BuildingGmlTool(_GmlExportTool):
    kind='building'
    wants_selection=False

    def start(self):
        super().start()
        if getattr(self, '_doc', None) is not None:
            self.on_selection([])
