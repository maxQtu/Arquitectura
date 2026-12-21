# SPDX-License-Identifier: GPL-3.0-or-later
"""One storey schedule and one DXF assignment per level in the host drawing."""
from .textos import _t
from collections import Counter

from core.commands import Command
from .actions import _check_modelspace
from .annotations import _remove_created_entry
from .building_defaults import DEFAULT_SLAB_M
from .facade_setup import (
    DEFAULT_COUNT, LEVEL_SETUP_RECORD, MAX_BASEMENTS, MAX_FLOORS, ElevationSetup,
    FloorSetup, add_terrain_fields, assigned_sources, floor_datums, floor_name,
    read_level_setup, read_managed_setup, reference_choices, save_level_setup,
    setup_from_view,
)
from .linked_elevations import members, read_links


def linked_groups(document):
    return tuple(rec for rec in read_links(document.doc).values()
                 if not rec.get('project') and rec['mode'] != 'off' and members(document, rec, strict=False))


def _level_map(setup):
    rows = {i-setup.ground_index: (handle, floor.height_m, floor.slab_m)
            for i, (handle, floor) in enumerate(zip(setup.reference_handles, setup.levels))}
    if setup.roof_slab_m is not None and setup.reference_handles:
        rows['roof'] = setup.reference_handles[-1], len(setup.floors), setup.roof_slab_m
    return rows


def level_suggestions(document):
    """Offer the distinct, maximal assignments already used in this DXF."""
    stored = read_level_setup(document) if LEVEL_SETUP_RECORD in document.doc.rootdict else None
    views = tuple(setup_from_view(rec) for rec in linked_groups(document))
    choices = ([stored] if stored and stored.reference_handles else []) + list(views)
    if not choices:
        return (stored,) if stored else ()
    distinct = {}
    for option in choices:
        mapping = _level_map(option)
        key = frozenset(mapping.items())
        previous = distinct.get(key)
        if previous is None or (previous.terrain_m is None and option.terrain_m is not None):
            distinct[key] = option
    return tuple(option for key, option in distinct.items() if not any(key < other for other in distinct))


class ChangeManagedLevels(Command):
    name = 'Gestor de niveles'

    def __init__(self, document, setup, *, plan_only=False):
        _check_modelspace(document)
        if not setup.reference_handles:
            raise ValueError('Asigna un dibujo a cada nivel.')
        from .managed_zones import managed_zones, validate_managed_zone
        for zone in managed_zones(document):validate_managed_zone(document,zone,setup)
        if plan_only:
            # A 2D level is a named XREF, not a reconstructed spatial source.
            available={handle for _,handle in reference_choices(document)}
            if any(handle not in available for handle in setup.reference_handles):
                raise ValueError('Selecciona referencias DXF visibles, cargadas y disponibles.')
        else:
            assigned_sources(document, setup)
        self.drawing = document.doc
        self.setup = setup
        old = self.drawing.rootdict.get(LEVEL_SETUP_RECORD)
        self.previous = tuple(old.tags) if old is not None else None

    def do(self, document):
        if document.doc is not self.drawing:
            raise ValueError('Dibujo distinto.')
        save_level_setup(document, self.setup, managed=True)

    def undo(self, document):
        if document.doc is not self.drawing:
            raise ValueError('Dibujo distinto.')
        root = self.drawing.rootdict
        if self.previous is None:
            _remove_created_entry(self.drawing, root, LEVEL_SETUP_RECORD)
        else:
            root[LEVEL_SETUP_RECORD].reset(self.previous)
        document.dirty = True


def _choose_setup(parent, document, choices):
    from PySide6.QtWidgets import QInputDialog

    if len(choices) <= 1:
        return choices[0] if choices else ElevationSetup(
            (FloorSetup(slab_m=0.),) + (FloorSetup(),)*(DEFAULT_COUNT-1), roof_slab_m=None)
    names = {handle: name for name, handle in reference_choices(document)}
    labels = ['Empezar con una tabla vacía']
    for i, setup in enumerate(choices, 1):
        rows = [f'{setup.level_name(j)} · {names.get(handle, handle)} ({floor.height_m:g} m / {floor.slab_m:g} m)'
                for j, (handle, floor) in enumerate(zip(setup.reference_handles, setup.levels))]
        if setup.roof_slab_m is not None:
            rows.append('Cubierta · '+names.get(setup.reference_handles[-1], setup.reference_handles[-1]))
        labels.append(f'{i}. ' + '; '.join(rows))
    label, ok = QInputDialog.getItem(parent, _t('Gestor de niveles'),
        _t('Las vistas existentes usan configuraciones diferentes. Elige cuál quieres usar como punto de partida.'),
        labels, 0, False)
    if not ok:
        return None
    return choices[labels.index(label)-1] if label != labels[0] else _choose_setup(parent, document, ())


def _edit_levels(parent, document, setup):
    from PySide6.QtWidgets import (
        QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
        QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox, QTableWidget,
        QTableWidgetItem, QVBoxLayout,
    )

    dialog = QDialog(parent)
    dialog.setWindowTitle(_t('Gestor de niveles — Arquitectura'))
    dialog.resize(780, 470)
    layout = QVBoxLayout(dialog)
    info = QLabel(_t('Opcional: asigna a cada nivel un dibujo emplazado para organizar las plantas 2D. '
                  'La memoria de carpintería aprovecha este orden y las alturas de planta para las mediciones de escaleras. '
                  'No es necesario configurar niveles para dibujar en 2D.'))
    info.setWordWrap(True)
    layout.addWidget(info)
    form = QFormLayout()
    count = QSpinBox(dialog)
    count.setRange(1, MAX_FLOORS)
    count.setValue(len(setup.floors))
    form.addRow(_t('Plantas sobre rasante, incluida la baja'), count)
    below = QSpinBox(dialog)
    below.setRange(0, MAX_BASEMENTS)
    below.setValue(setup.ground_index)
    form.addRow(_t('Plantas bajo rasante'), below)
    roof = QCheckBox(_t('Añadir nivel de cubierta'), dialog)
    roof.setChecked(setup.roof_slab_m is not None)
    form.addRow(roof)
    layout.addLayout(form)

    table = QTableWidget(0, 5, dialog)
    table.setHorizontalHeaderLabels((_t('Nivel'), _t('Dibujo emplazado'), _t('Altura libre (m)'), _t('Forjado supletorio (m)'), _t('Cota provisional (m)')))
    table.verticalHeader().hide()
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    for col in (0, 1):
        table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
    layout.addWidget(table)
    note = QLabel(_t('Cotas orientativas calculadas desde la planta baja. No se regeneran vistas espaciales.'))
    note.setWordWrap(True)
    layout.addWidget(note)
    options = QFormLayout()
    terrain, terrain_level = add_terrain_fields(options, dialog, setup.terrain_m)
    terrain.setText(_t('Cota de terreno (informativa)'))
    layout.addLayout(options)

    choices = reference_choices(document)
    handles = setup.reference_handles or (None,)*(len(setup.levels)+(setup.roof_slab_m is not None))
    saved = {i-setup.ground_index: (setup.level_name(i), handles[i], floor.height_m, floor.slab_m)
             for i, floor in enumerate(setup.levels)}
    if setup.roof_slab_m is not None:
        saved['roof'] = setup.level_name(len(setup.levels)), handles[-1], 0., setup.roof_slab_m
    fields = {}

    def spin(lo, hi, value):
        control = QDoubleSpinBox(table)
        control.setDecimals(3)
        control.setSingleStep(.05)
        control.setRange(lo, hi)
        control.setValue(value)
        control.setKeyboardTracking(False)
        return control

    def draft():
        return {key: (name.text().strip(), ref.currentData(), height.value() if height else 0., slab.value())
                for key, (name, ref, height, slab) in fields.items()}

    def datums(*_):
        rows = draft()
        floors = [FloorSetup(h, s) for key, (_, _, h, s) in rows.items() if key != 'roof']
        values = floor_datums(floors, below.value())
        if 'roof' in rows:
            values += (values[-1]+floors[-1].height_m+rows['roof'][3],)
        for row, value in enumerate(values):
            table.item(row, 4).setText(f'{value:+.3f}'.replace('.', ','))

    def resize(*_):
        saved.update(draft())
        fields.clear()
        keys = list(range(-below.value(), count.value()))
        if roof.isChecked():
            keys.append('roof')
        table.setRowCount(0)
        table.setRowCount(len(keys))
        for row, key in enumerate(keys):
            default_name = 'Cubierta' if key == 'roof' else floor_name(key)
            name, handle, height, slab = saved.get(key, (default_name, None, FloorSetup().height_m,
                                                        0. if key==0 and below.value()==0 else DEFAULT_SLAB_M))
            name_edit = QLineEdit(name, table)
            name_edit.setMaxLength(80)
            combo = QComboBox(table)
            combo.addItem(_t('Selecciona el dibujo…'), None)
            for label, item in choices:
                combo.addItem(label, item)
            if handle is not None and combo.findData(handle) < 0:
                combo.addItem(_t('Referencia no disponible [{a0}]', a0=handle), handle)
            combo.setCurrentIndex(max(0, combo.findData(handle)))
            free = None if key == 'roof' else spin(.3, 50., height)
            thickness = spin(0., 2., slab)
            fields[key] = name_edit, combo, free, thickness
            for col, control in enumerate(fields[key]):
                if control is not None:
                    table.setCellWidget(row, col, control)
            if not free:
                table.setItem(row, 2, QTableWidgetItem('—'))
            table.setItem(row, 4, QTableWidgetItem(''))
            if free:
                free.valueChanged.connect(datums)
            thickness.valueChanged.connect(datums)
        datums()

    count.valueChanged.connect(resize)
    below.valueChanged.connect(resize)
    roof.toggled.connect(resize)
    resize()

    accepted = []
    def draft_setup():
        rows = draft()
        if any(not label for label, *_ in rows.values()):
            raise ValueError('Escribe un nombre para cada nivel.')
        handles = tuple(row[1] for row in rows.values())
        if not choices:
            raise ValueError('Emplaza primero los DXF de planta en este dibujo.')
        if any(not handle for handle in handles):
            raise ValueError('Selecciona un DXF para cada nivel.')
        duplicates = Counter(handles)
        if any(n>1 for n in duplicates.values()):
            raise ValueError('Un mismo emplazamiento solo puede asignarse a un nivel.')
        floors = tuple(FloorSetup(h, s) for key, (_, _, h, s) in rows.items() if key != 'roof')
        base = below.value()
        new = ElevationSetup(floors[base:], basements=floors[:base],
            roof_slab_m=rows['roof'][3] if 'roof' in rows else None,
            reference_handles=handles, level_names=tuple(row[0] for row in rows.values()),
            north_angle=setup.north_angle,
            terrain_m=terrain_level.value() if terrain.isChecked() else None)
        return new

    def accept():
        try:
            accepted.append(ChangeManagedLevels(document,draft_setup(),plan_only=True))
        except (ValueError, KeyError, OSError) as exc:
            QMessageBox.warning(dialog, _t('Gestor de niveles'), _t(str(exc)))
            return
        dialog.accept()

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(_t('Guardar niveles'))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_t('Cancelar'))
    def export():
        from .tools_igz_levels import export_levels_dialog, TITLE
        import ezdxf
        try:
            export_levels_dialog(dialog,document,draft_setup())
        except (ValueError,KeyError,TypeError,OSError,ezdxf.DXFError,RuntimeError) as exc:
            QMessageBox.warning(dialog,TITLE,_t(str(exc)))

    export_button = buttons.addButton(_t('Exportar a IngeTrazo…'), QDialogButtonBox.ButtonRole.ActionRole)
    export_button.setObjectName('exportLevelsIgz')
    export_button.setToolTip(_t('Exporta la tabla actual sin guardar cambios en el gestor.'))
    export_button.clicked.connect(export)
    buttons.accepted.connect(accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return accepted[0] if dialog.exec() == QDialog.DialogCode.Accepted else None


def manage_levels_command(ctx, *args):
    try:
        document = ctx.document
        if document is None:
            raise ValueError('Abre el dibujo donde están emplazadas las plantas.')
        _check_modelspace(document)
        stored = read_managed_setup(document)
        setup = stored or _choose_setup(ctx.host, document, level_suggestions(document))
        if setup is None:
            return
        chosen = _edit_levels(ctx.host, document, setup)
        if chosen is None:return
        command=chosen
        if ctx.document is not document:raise ValueError('Ha cambiado el dibujo activo.')
        if command.setup != stored:
            ctx.execute(command)
            ctx.echo(_t('Niveles guardados. Las referencias 2D se actualizan manualmente.'))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        ctx.echo(_t('Gestor de niveles · ') + _t(str(exc)))
