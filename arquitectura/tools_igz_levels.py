# SPDX-License-Identifier: GPL-3.0-or-later
"""Dialog and command for exporting managed level reference geometry to IGZ."""
from .textos import _t
from pathlib import Path

import ezdxf
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QHeaderView, QLabel, QMessageBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .abrir_ingetrazo import open_in_ingetrazo
from .actions import _check_modelspace
from .facade_setup import read_managed_setup
from .igz_levels import ExportOptions, export_igz, level_rows, _source

TITLE = 'Exportar a IngeTrazo — plantas y modelo 3D'
FILTER = 'Modelo IngeTrazo (*.igz)'
CRS_CHOICES = (
    ('Coordenadas comunes del proyecto (sin CRS geográfico)', None),
    ('ETRS89 / UTM 29N (EPSG:25829)', 25829),
    ('ETRS89 / UTM 30N (EPSG:25830)', 25830),
    ('ETRS89 / UTM 31N (EPSG:25831)', 25831),
    ('WGS84 / UTM 28N (EPSG:32628)', 32628),
    ('WGS84 / UTM 29N (EPSG:32629)', 32629),
    ('WGS84 / UTM 30N (EPSG:32630)', 32630),
    ('WGS84 / UTM 31N (EPSG:32631)', 32631),
)


def _options_dialog(parent, document, setup):
    rows = level_rows(setup)
    dialog = QDialog(parent)
    dialog.setWindowTitle(TITLE)
    dialog.resize(820, 760)
    layout = QVBoxLayout(dialog)
    info = QLabel(_t('Crea un IGZ independiente por niveles, con plantas de referencia y, opcionalmente, un modelo 3D. '
                  'Las plantas mantienen sus coordenadas de origen; se ignoran los desplazamientos, giros y escalas '
                  'de presentación del dibujo maestro. Exporta los DXF guardados, no las ediciones pendientes de guardar.'))
    info.setWordWrap(True)
    layout.addWidget(info)
    table = QTableWidget(len(rows), 4, dialog)
    table.setObjectName('igzLevelTable')
    table.setHorizontalHeaderLabels((_t('Exportar'), _t('Nivel'), _t('DXF de origen'), _t('Cota (m)')))
    table.verticalHeader().hide()
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
    for i, row in enumerate(rows):
        pick = QTableWidgetItem('')
        pick.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
        pick.setCheckState(Qt.CheckState.Checked)
        table.setItem(i, 0, pick)
        try:
            source = _source(document, row).name
        except (ValueError, KeyError, OSError) as exc:
            source = str(exc)
            pick.setCheckState(Qt.CheckState.Unchecked)
        for col, value in ((1,row.name),(2,source),(3,f'{row.elevation:+.3f}'.replace('.', ','))):
            item = QTableWidgetItem(value)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            table.setItem(i,col,item)
    layout.addWidget(table)
    form = QFormLayout()
    mode = QComboBox(dialog)
    mode.setObjectName('igzExportMode')
    mode.addItem(_t('Plantas 2D por niveles (predeterminado)'), False)
    mode.addItem(_t('Generar muros 3D con huecos (experimental)'), True)
    mode.addItem(_t('Modelo 3D ampliado (experimental)'), 'building')
    form.addRow(_t('Modalidad:'), mode)
    reference = QCheckBox(_t('Conservar plantas 2D de referencia'), dialog)
    reference.setObjectName('igzKeepReference')
    reference.setChecked(True)
    reference.setEnabled(False)
    form.addRow(reference)
    from PySide6.QtWidgets import QGridLayout, QWidget
    element_box = QWidget(dialog)
    element_layout = QGridLayout(element_box)
    element_layout.setContentsMargins(0,0,0,0)
    elements = {}
    for i,(key,label) in enumerate((('pillars','Pilares'),('slabs','Forjados y huecos'),
                                    ('carpentry','Carpinterías simplificadas'),('stairs','Escaleras'),
                                    ('ramps','Rampas'),('roofs','Cubiertas'),
                                    ('railings','Barandillas y vallados'),('ceilings','Falsos techos'))):
        pick = QCheckBox(_t(label),element_box)
        pick.setObjectName('igzElement_'+key);pick.setChecked(True)
        elements[key] = pick
        element_layout.addWidget(pick,i//2,i%2)
    merge_walls = QCheckBox(_t('Unir encuentros ortogonales sencillos sin huecos'),element_box)
    merge_walls.setObjectName('igzMergeWalls');merge_walls.setChecked(True)
    element_layout.addWidget(merge_walls,4,0,1,2)
    form.addRow(element_box)
    furniture = QCheckBox(_t('Excluir capas de mobiliario y equipamiento'), dialog)
    furniture.setObjectName('igzOmitFurniture')
    hatch = QCheckBox(_t('Incluir contornos de sombreados (sin relleno)'), dialog)
    hatch.setObjectName('igzHatchBoundaries')
    nonplot = QCheckBox(_t('Incluir capas no imprimibles'), dialog)
    nonplot.setObjectName('igzNonplot')
    form.addRow(furniture)
    form.addRow(hatch)
    form.addRow(nonplot)
    unitless = QComboBox(dialog)
    for label, value in (('No interpretar automáticamente', None),('Metros',1.),('Centímetros',.01),('Milímetros',.001)):
        unitless.addItem(label,value)
    unitless.setObjectName('igzUnitless')
    form.addRow(_t('Si un DXF no tiene unidades:'),unitless)
    crs = QComboBox(dialog)
    crs.setObjectName('igzCrs')
    for label, value in CRS_CHOICES:
        crs.addItem(label,value)
    form.addRow(_t('Sistema de coordenadas:'),crs)
    alt = QDoubleSpinBox(dialog)
    alt.setRange(-10000.,10000.)
    alt.setDecimals(3)
    alt.setEnabled(False)
    alt.setObjectName('igzGroundAltitude')
    crs.currentIndexChanged.connect(lambda _: alt.setEnabled(crs.currentData() is not None))
    form.addRow(_t('Altitud del nivel 0 (solo UTM; m):'),alt)
    layout.addLayout(form)
    note = QLabel()
    def update_mode():
        solids = bool(mode.currentData())
        reference.setEnabled(solids)
        full = mode.currentData() == "building"
        element_box.setVisible(full)
        if not solids:
            reference.setChecked(True)
        for control in (furniture,hatch):
            control.setEnabled(reference.isChecked())
        text = ('Genera grupos sólidos independientes por muro inteligente, con huecos de puertas y ventanas. '
                'Usa las alturas libres nominales y las alturas propias de los muros. Los encuentros no se fusionan; '
                'no genera pilares, forjados, carpinterías, escaleras ni cubiertas. Si algún muro no es compatible, '
                'se avisa en el resultado. ' if solids else
                'Se exporta geometría de referencia en planta, no volúmenes: líneas, polilíneas, curvas segmentadas y bloques expandidos. ')
        if full:
            text = ('Genera muros con huecos y las familias seleccionadas, como grupos sólidos editables. '
                    'Los marcos y cubiertas se simplifican; los encuentros complejos permanecen independientes. '
                    'Se avisa de las piezas no admitidas. No se realizan cálculos 3D mientras dibujas. ')
        note.setText(_t(text)+_t('Se omiten cotas, textos, imágenes y capas ocultas. '
                     'En coordenadas alejadas se aplica un único origen local común. Selecciona UTM solo si conoces el CRS.'))
    mode.currentIndexChanged.connect(lambda _: update_mode())
    reference.toggled.connect(lambda _: update_mode())
    update_mode()
    note.setWordWrap(True)
    layout.addWidget(note)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(_t('Exportar IGZ…'))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_t('Cancelar'))
    result = []
    def accept():
        selected = tuple(row.index for i,row in enumerate(rows) if table.item(i,0).checkState()==Qt.CheckState.Checked)
        if not selected:
            QMessageBox.warning(dialog,TITLE,_t('Selecciona al menos un nivel.'))
            return
        result.append((selected, ExportOptions(furniture.isChecked(),hatch.isChecked(),nonplot.isChecked(),
                                              unitless.currentData(),crs.currentData(),alt.value(),
                                              generate_walls=bool(mode.currentData()),
                                              include_reference=reference.isChecked(),
                                              elements=tuple(k for k,c in elements.items() if c.isChecked()) if mode.currentData()=='building' else (),
                                              merge_wall_junctions=mode.currentData()=='building' and merge_walls.isChecked())))
        dialog.accept()
    buttons.accepted.connect(accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return result[0] if dialog.exec() == QDialog.DialogCode.Accepted else None


def export_levels_dialog(parent, document, setup):
    """The manager can pass its draft schedule; no command changes the DXF."""
    _check_modelspace(document)
    selection = _options_dialog(parent, document, setup)
    if selection is None:
        return None
    selected, options = selection
    original = Path(document.path) if document.path else Path('Proyecto.dxf')
    suggested = original.with_name(original.stem+('_modelo3D.igz' if options.elements or options.merge_wall_junctions else '_muros3D.igz' if options.generate_walls else '_niveles.igz'))
    chosen, _ = QFileDialog.getSaveFileName(parent,TITLE,str(suggested),FILTER)
    if not chosen:
        return None
    destination = Path(chosen)
    if destination.suffix.lower() != '.igz':
        destination = destination.with_name(destination.name+'.igz')
        if destination.exists() and QMessageBox.question(parent,TITLE,_t('¿Reemplazar {a0}?', a0=destination.name)) != QMessageBox.StandardButton.Yes:
            return None
    from .progress_dialog import Progress
    with Progress(parent, TITLE, total=100) as progress:
        progress.phase(_t('Generando el modelo 3D…' if options.generate_walls else 'Exportando plantas…'), 0.01)
        result = export_igz(document,setup,destination,selected=selected,options=options,progress=progress)
    details = '\n'.join(f'{r["layer"]}: {r["z_m"]:+.3f} m · {r["edges"]} aristas' for r in result.levels)
    if options.generate_walls:
        details += '\n\nMuros 3D (grupos independientes):'
        for r in result.levels:
            details += f'\n{r["name"]}: {r["wall_groups"]} grupos · {r["wall_openings"]} huecos · {r["wall_faces"]} caras'
            for issue in r['wall_issues']:
                details += '\n  AVISO: '+issue
            for note in r['wall_notes']:
                details += '\n  Nota: '+note
        if options.merge_wall_junctions:
            details += '\nEncuentros ortogonales simples fusionados: '+str(sum(len(r.get('wall_unions',())) for r in result.levels))
        details += '\nLos demás encuentros permanecen independientes. Revisa las alturas y no uses la suma de volúmenes como medición definitiva.'
    if options.elements:
        details += '\n\nModelo 3D ampliado (experimental):'
        for r in result.levels:
            details += '\n'+r['name']+': '+(', '.join(f'{k}: {v}' for k,v in r.get('building_counts',{}).items()) or 'sin grupos adicionales')
            for issue in r.get('building_issues',()):details += '\n  AVISO: '+issue
            for note in r.get('building_notes',()):details += '\n  Nota: '+note
    if result.offset != (0.,0.):
        details += f'\n\nOrigen común (m): X={result.offset[0]:.3f}, Y={result.offset[1]:.3f}.'
    if result.epsg:
        details += f'\nGeorreferenciación UTM a partir de EPSG:{result.epsg}.'
    unsupported = sum(n for r in result.levels for kind,n in r['omitted'].items() if kind.startswith('no compatible:') or kind.endswith(' malla'))
    if unsupported:
        details += f'\n\nAviso: {unsupported} entidades no compatibles se han omitido. El detalle se conserva en los metadatos IGZ.'
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning if result.issues else QMessageBox.Icon.Information)
    box.setWindowTitle(TITLE)
    summary = f'IGZ exportado: {result.path.name}\n{len(result.levels)} niveles · {result.edges} aristas de planta.'
    if options.generate_walls:
        summary += f'\n{result.walls} grupos de muro 3D · {sum(r["wall_openings"] for r in result.levels)} huecos.'
        if result.building_groups:
            summary += f'\n{result.building_groups} grupos adicionales de arquitectura 3D.'
        if result.issues:
            summary += f'\nExportación parcial: {len(result.issues)} avisos. Revisa el detalle de los elementos no generados.'
        notes = sum(len(r['wall_notes']) for r in result.levels)
        if notes:
            summary += f'\n{notes} notas de alturas/geometría en el detalle.'
    box.setText(summary)
    box.setInformativeText(_t('Abre el archivo en IngeTrazo. Los DXF originales permanecen intactos.'))
    box.setDetailedText(details)
    open_button = box.addButton(_t('Abrir en IngeTrazo'), QMessageBox.ButtonRole.ActionRole)
    box.addButton(QMessageBox.StandardButton.Ok)
    while True:
        box.exec()
        if box.clickedButton() is not open_button:
            break
        opened, warning = open_in_ingetrazo(result.path)
        if opened:
            break
        QMessageBox.warning(parent, TITLE, warning)
    return result


def export_igz_command(ctx, *args):
    try:
        document = ctx.document
        if document is None:
            raise ValueError('Abre el dibujo maestro con las plantas emplazadas.')
        setup = read_managed_setup(document)
        result = export_levels_dialog(ctx.host,document,setup)
        if result is not None:
            ctx.echo(_t('IGZ exportado: {a0} · {a1} niveles · {a2} aristas de planta.', a0=result.path, a1=len(result.levels), a2=result.edges) +
                     (_t(' · {a0} grupos de muro 3D · {a1} avisos.', a0=result.walls, a1=len(result.issues)) if result.walls else ''))
    except (ValueError,KeyError,TypeError,OSError,ezdxf.DXFError,RuntimeError) as exc:
        ctx.echo(_t('Exportación IGZ · ')+_t(str(exc)))
        QMessageBox.warning(ctx.host,TITLE,_t(str(exc)))
