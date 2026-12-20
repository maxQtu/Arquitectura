# SPDX-License-Identifier: GPL-3.0-or-later
"""User-editable door and window preset catalogues, backed by existing tools.

A preset chooses a registered insertion command and its initial dimensions;
all CAD geometry continues to be created by the original IngeCAD tools.
"""
from __future__ import annotations
from .textos import _t

import json
import math
from pathlib import Path
import unicodedata
from .opening_levels import default_levels, resolved_levels
from .carpentry_models import DOORS as EXTERIOR_DOORS, SIDE_WINDOWS, WINDOW, WINDOW_STYLE, VANO_COMMAND, VANO_STYLE
from .doorstyles import WICKET_COMMAND
from .carpentry_type import type_name

# Command, label, default width in cm, icon, group. Each is a real plugin tool.
TYPES = (
    ('ARCHDOORENTRANCE', 'Puerta exterior', 95, 'door_entrance.svg', 'door'),
    ('ARCHDOORENTRANCEFIXED', 'Puerta de entrada con fijo', 150, 'door_fixed.svg', 'door'),
    ('ARCHDOOREXTERIORLAV', 'Puerta exterior lav', 95, 'door_entrance.svg', 'door'),
    ('ARCHDOOREXTERIORCOM', 'Puerta exterior com', 95, 'door_entrance.svg', 'door'),
    ('ARCHDOOREXTERIORLAVB1', 'Puerta exterior lav b1', 175, 'door_fixed.svg', 'door'),
    ('ARCHDOOREXTERIORLAVB2', 'Puerta exterior lav b2', 175, 'door_fixed.svg', 'door'),
    ('ARCHDOOR', 'Puerta interior', 95, 'door_interior.svg', 'door'),
    ('ARCHDOORDOUBLE', 'Puerta interior doble', 176, 'door_double.svg', 'door'),
    ('ARCHDOORGLAZED', 'Puerta interior acristalada', 95, 'door_glazed.svg', 'door'),
    ('ARCHDOORDOUBLEGLAZED', 'Puerta doble acristalada', 176, 'door_double_glazed.svg', 'door'),
    ('ARCHDOORGARAGE', 'Puerta seccional de garaje', 280, 'door_garage.svg', 'door'),
    (WICKET_COMMAND, 'Puerta seccional de garaje con puerta peatonal', 280, 'door_garage.svg', 'door'),
    ('ARCHDOORSLIDING', 'Puerta corredera de una hoja', 95, 'door_slide1.svg', 'door'),
    ('ARCHDOORSLIDINGDOUBLE', 'Puerta corredera de dos hojas', 176, 'door_slide2.svg', 'door'),
    ('ARCHDOORWARDROBE', 'Puerta de armario corredera', 140, 'door_wardrobe.svg', 'door'),
    ('ARCHDOOREXTERIORSLIDING', 'Puerta exterior corredera', 400, 'door_slide_ext.svg', 'door'),
    ('ARCHDOORELEVATOR', 'Puerta de ascensor', 110, 'door_elevator.svg', 'door'),
    ('ARCHDOORSWINGGLASS', 'Vaivén de cristal', 100, 'door_glazed.svg', 'door'),
    ('ARCHWINDOW', 'Ventana de una hoja', 80, 'win_1.svg', 'window'),
    ('ARCHWINDOWDOUBLE', 'Ventana abatible de dos hojas', 120, 'win_2case.svg', 'window'),
    ('ARCHWINDOWSLIDING', 'Ventana corredera de dos hojas', 120, 'win_2slide.svg', 'window'),
    (WINDOW, 'Ventana corredera de dos hojas montante', 120, 'win_2slide.svg', 'window'),
    (VANO_COMMAND, 'Vano', 100, 'win_vano.svg', 'window'),
    ('ARCHWINDOWFLOORSINGLE', 'Ventanal de una hoja', 90, 'win_floor1.svg', 'floor'),
    ('ARCHWINDOWFLOOR', 'Ventanal corredera de dos hojas', 180, 'win_floor2.svg', 'floor'),
    ('ARCHWINDOWFLOORTRIPLE', 'Ventanal corredera de tres hojas', 240, 'win_floor3.svg', 'floor'),
    ('ARCHWINDOWFLOORCASEMENT', 'Ventanal abatible de dos hojas', 140, 'win_floorcase.svg', 'floor'),
    ('ARCHWINDOWSTOREFRONT', 'Escaparate', 100, 'win_store.svg', 'floor'),
)
INFO = {item[0]: item for item in TYPES}
GROUPS = {'door': ('Puertas',), 'glazing': ('Ventanas', 'Ventanales')}

# Revised factory opening WIDTHS. The user's custom presets always win.
# A one-time upgrade only changes unmodified factory entries and never
# touches custom names, widths or models.
_FACTORY_WIDTHS_BEFORE_03936_DEV20 = {'ARCHDOORENTRANCE': 90, 'ARCHDOORENTRANCEFIXED': 140, 'ARCHDOOR': 82, 'ARCHDOORDOUBLE': 140, 'ARCHDOORGLAZED': 82, 'ARCHDOORDOUBLEGLAZED': 140, 'ARCHDOORGARAGE': 250, 'ARCHDOORSLIDING': 82, 'ARCHDOORSLIDINGDOUBLE': 160, 'ARCHDOORWARDROBE': 60, 'ARCHDOOREXTERIORSLIDING': 180, 'ARCHDOORELEVATOR': 110, 'ARCHWINDOW': 120, 'ARCHWINDOWDOUBLE': 120, 'ARCHWINDOWSLIDING': 120, 'ARCHWINDOWFLOORSINGLE': 120, 'ARCHWINDOWFLOOR': 180, 'ARCHWINDOWFLOORTRIPLE': 240, 'ARCHWINDOWFLOORCASEMENT': 140, 'ARCHWINDOWSTOREFRONT': 180}
_FACTORY_DEFAULT_REVISION = 51


def _migrate_factory_widths(items):
    factory_by_command={command: (name, float(width))
                        for command,name,width,_,_ in TYPES}
    changed=False
    migrated=[]
    for entry in items:
        current=dict(entry)
        command=current['command']
        factory=factory_by_command.get(command)
        previous=_FACTORY_WIDTHS_BEFORE_03936_DEV20.get(command)
        if (not current.get('custom_model') and factory and previous is not None and
                current['name'] == factory[0] and
                current['width_cm'] == float(previous) and
                current.get('width_b_cm',float(previous)) == float(previous)):
            current['width_cm']=factory[1]
            current['width_b_cm']=factory[1]
            changed=True
        migrated.append(current)
    return migrated,changed


def is_corner(command):
    return command.startswith(('ARCHWINDOWCORNER', 'ARCHFLOORCORNER'))


def defaults(kind):
    groups = ('door',) if kind == 'door' else ('window', 'floor')
    return [validate_type({'name': label, 'command': command, 'width_cm': float(width),
                           'width_b_cm': float(width)}, kind)
            for command, label, width, icon, group in TYPES if group in groups]


def catalog_path(kind):
    if kind not in ('door', 'glazing'):
        raise ValueError('Tipo de catálogo desconocido.')
    filename = 'arquitectura_puertas.json' if kind == 'door' else 'arquitectura_ventanas.json'
    from .lugares import config_file
    return config_file(filename)


def validate_type(item, kind):
    name = type_name(str(item['name']))
    command = str(item['command'])
    groups = ('door',) if kind == 'door' else ('window', 'floor')
    if command not in INFO or INFO[command][4] not in groups:
        raise ValueError('El tipo de carpintería no está registrado en este catálogo.')
    if not name or len(name) > 120:
        raise ValueError('El nombre debe contener entre 1 y 120 caracteres.')
    width = float(item['width_cm'])
    width_b = float(item.get('width_b_cm', width))
    if not all(math.isfinite(x) and 1 <= x <= 3000 for x in (width, width_b)):
        raise ValueError('Las dimensiones deben estar entre 1 y 3000 cm.')
    result = {'name': name, 'command': command, 'width_cm': width, 'width_b_cm': width_b}
    sill, height = resolved_levels(item.get('sill_m'), item.get('height_m'), command=command)
    result.update(sill_m=sill, height_m=height)
    from .window_shutters import validate_shutter
    if validate_shutter(item.get('shutter', False), 'window' if kind == 'glazing' else 'door'):
        result['shutter'] = True
    if item.get('custom_model'):
        from .custom_carpentry import canonical,model,check_model
        payload=canonical(item['custom_model'])
        data=check_model(payload,'door' if kind=='door' else 'window',command)
        if not data['resizable'] and (not math.isclose(width/100,data['width_m'],abs_tol=1e-5) or not math.isclose(height,data['height_m'],abs_tol=1e-5)):
            raise ValueError('Las dimensiones de un modelo fijo deben conservarse.')
        if data['name']!=name:
            payload=canonical(dict(data,name=name))
        result.update(custom_model=payload,width_b_cm=width)
    return result


def saved_type_name(entry):
    """Keep distinct preset names without changing the keys of stock models."""
    name = entry['name']
    if entry.get('custom_model') or name == INFO[entry['command']][1]:
        return ''
    return name


def _validate_all(items, kind):
    result = [validate_type(item, kind) for item in items]
    labels = [item['name'].casefold() for item in result]
    if len(labels) != len(set(labels)):
        raise ValueError('No puede haber dos elementos con el mismo nombre.')
    return result


def load_catalog(kind, path=None):
    path = Path(path) if path is not None else catalog_path(kind)
    if not path.exists():
        return defaults(kind)
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('items'), list):
        raise ValueError('El archivo de catálogo no tiene un formato válido.')
    # Pre-dev25 user catalogues can contain retired corner presets. Filter
    # them in memory so all regular/custom doors and windows remain usable.
    # Do not alter the user's original JSON until they explicitly save edits.
    visible_items = [item for item in data['items']
                     if not (isinstance(item, dict) and
                             is_corner(str(item.get('command', ''))))]
    retired_in_file = len(visible_items) != len(data['items'])
    entries = _validate_all(visible_items, kind)
    stored_revision = data.get('defaults_revision', 0)
    revision = stored_revision if isinstance(stored_revision, int) else 0
    if revision < _FACTORY_DEFAULT_REVISION:
        if revision<20:
            entries, _ = _migrate_factory_widths(entries)
        commands={item['command'] for item in entries}
        names={item['name'].casefold() for item in entries}
        introduced = (VANO_COMMAND,)
        if revision < 50:
            introduced += (WICKET_COMMAND,)
        if revision < 49:
            introduced += (*EXTERIOR_DOORS, WINDOW)
        entries.extend(item for item in defaults(kind)
                       if item['command'] in introduced
                       and item['command'] not in commands and item['name'].casefold() not in names)
        # Save the migration marker even for customized catalogues: otherwise
        # a future manual reversion to an old nominal width would be changed
        # again on the next load. A read-only home still works in memory.
        # Keep obsolete corner entries in the untouched user file for
        # backward compatibility; saving from the catalogue UI later
        # intentionally writes only the currently supported types.
        if not retired_in_file:
            try:
                save_catalog(kind, entries, path)
            except OSError:
                pass
    return entries


def save_catalog(kind, items, path=None):
    path = Path(path) if path is not None else catalog_path(kind)
    validated = _validate_all(items, kind)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps({'version': 1, 'defaults_revision': _FACTORY_DEFAULT_REVISION, 'items': validated}, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)



def preferred_widths(command, scale):
    """First configured preset for an individual command, in drawing units.

    Direct catalogue insertion passes its *selected* preset separately. This
    lookup is only for starting a tool by command, toolbar or keyboard.
    An invalid/unreadable user catalogue must not prevent CAD insertion.
    """
    item = INFO.get(command)
    if item is None or not (math.isfinite(scale) and scale > 0):
        return None
    kind = 'door' if item[4] == 'door' else 'glazing'
    try:
        entries = load_catalog(kind)
    except (ValueError, OSError, TypeError, KeyError, json.JSONDecodeError):
        entries = defaults(kind)
    for entry in entries:
        if entry['command'] == command and not entry.get('custom_model'):
            try:
                a = float(entry['width_cm']) / (100.0 * scale)
                b = float(entry.get('width_b_cm', entry['width_cm'])) / (100.0 * scale)
            except (TypeError, ValueError, OverflowError, ZeroDivisionError):
                return None
            if all(math.isfinite(value) and value > 0 for value in (a, b)):
                return a, b
    return None


def preferred_opening(command):
    """Default dimensions and shutter for individually launched carpentry tools."""
    kind = 'door' if str(command).startswith('ARCHDOOR') else 'glazing'
    try:
        entries = load_catalog(kind)
    except (ValueError, OSError, TypeError, KeyError):
        entries = defaults(kind)
    for entry in entries:
        if entry['command'] == command and not entry.get('custom_model'):
            return entry['sill_m'], entry['height_m'], entry.get('shutter', False)
    return (*default_levels(command), False)


def preferred_levels(command):
    return preferred_opening(command)[:2]


def preview_wall_opening(width, thickness, extension=.22, existing=()):
    """Visible wall faces and both jamb cuts in catalogue-only previews.

    Coordinates use the same local opening axis as doorstyles/windowstyles.
    The two cut lines close the empty wall ends, rather than modifying any
    geometry that gets inserted into the CAD document.
    """
    half_width = float(width) / 2.0
    half_thickness = float(thickness) / 2.0
    segments = [
        ((-half_width-extension, -half_thickness), (-half_width, -half_thickness)),
        ((half_width, -half_thickness), (half_width+extension, -half_thickness)),
        ((-half_width-extension, half_thickness), (-half_width, half_thickness)),
        ((half_width, half_thickness), (half_width+extension, half_thickness)),
        ((-half_width, -half_thickness), (-half_width, half_thickness)),
        ((half_width, -half_thickness), (half_width, half_thickness)),
    ]
    # Several door symbols already draw a full-width jamb. Avoid doubling
    # coincident strokes, which otherwise look thicker in their thumbnails.
    def same(a, b):
        return all(abs(x-y) < 1e-8 for x,y in zip(a,b))
    def already_drawn(a,b):
        return any((same(a,p) and same(b,q)) or
                   (same(a,q) and same(b,p)) for p,q in existing)
    return [(a,b) for a,b in segments if not already_drawn(a,b)]


def _catalog_name_key(entry):
    name = unicodedata.normalize('NFC',entry[1]['name']).casefold()
    # Accents share the base letter. Spanish ñ follows n and precedes o.
    letters = unicodedata.normalize('NFD',name.replace('ñ','n\uffff'))
    return ''.join(c for c in letters if not unicodedata.combining(c)),name


def show_catalog(ctx, kind):
    """Select a preset and start an existing interactive insertion tool."""
    from PySide6.QtCore import Qt, QSize
    from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QPen
    from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
        QListWidget, QListWidgetItem, QPushButton, QDialogButtonBox, QFormLayout,
        QLineEdit, QDoubleSpinBox, QComboBox, QMessageBox, QFileDialog, QInputDialog, QTabBar)
    from .window_shutters import shutter_checkbox

    owner = getattr(ctx, 'host', None)
    title = 'Carpinterías'
    try:
        items = load_catalog(kind)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        QMessageBox.warning(owner, _t(title), _t('No se pudo abrir el catálogo: ') + _t(str(exc)))
        return
    dlg = QDialog(owner)
    dlg.setWindowTitle(_t(title) + _t(' — Arquitectura'))
    # Spacious catalog: show more previews without a noisy text header.
    dlg.resize(1180, 800)
    dlg.setMinimumSize(880, 580)
    layout = QVBoxLayout(dlg)
    from .catalog_appearance import catalog_tabs
    add_btn = QPushButton(_t('Nuevo tipo'), dlg)
    tabs = catalog_tabs(dlg, ('Puerta', 'Ventana'), add_btn)
    tabs.setCurrentIndex(0 if kind == 'door' else 1)
    layout.addWidget(tabs)
    search = QLineEdit(dlg)
    search.setPlaceholderText(_t('Buscar por nombre o tipo...'))
    layout.addWidget(search)
    # Only glazing has an actual filter.  Creating an unlaid-out child
    # QComboBox for doors left a floating widget over the search field.
    group_box = QComboBox(dlg)
    group_box.addItem(_t('Todos'), 'all')
    group_box.addItem(_t('Ventanas'), 'window')
    group_box.addItem(_t('Ventanales'), 'floor')
    layout.addWidget(group_box)
    group_box.setVisible(kind == 'glazing')
    entries = QListWidget(dlg)
    from .catalog_appearance import style_catalog_list
    style_catalog_list(entries)
    entries.setViewMode(QListWidget.IconMode)
    entries.setIconSize(QSize(174, 112))
    entries.setGridSize(QSize(225, 170))
    entries.setResizeMode(QListWidget.Adjust)
    entries.setWordWrap(True)
    layout.addWidget(entries, 1)

    def vertical_spin(parent, value, minimum):
        spin = QDoubleSpinBox(parent)
        spin.setRange(minimum, 30.0)
        spin.setDecimals(3)
        spin.setSingleStep(.10)
        spin.setSuffix(' m')
        spin.setValue(value)
        return spin

    def width_spin(parent, value_cm, *, metres, precision=1):
        divisor = 100 if metres else 1
        spin = QDoubleSpinBox(parent)
        spin.setDecimals(precision+(2 if metres else 0))
        spin.setRange(1/divisor,3000/divisor)
        spin.setSingleStep(.01 if metres else 1.)
        spin.setSuffix(' m' if metres else ' cm')
        spin.setValue(value_cm/divisor)
        return spin

    # Optional override for this insertion, without modifying the saved type.
    vertical = QHBoxLayout()
    vertical.addWidget(QLabel(_t('Altura desde suelo:')))
    insert_sill = vertical_spin(dlg, 0.0 if kind == 'door' else 1.10, 0.0)
    vertical.addWidget(insert_sill)
    vertical.addWidget(QLabel(_t('Altura carpintería:')))
    insert_height = vertical_spin(dlg, 2.20 if kind == 'door' else 1.10, .01)
    vertical.addWidget(insert_height)
    head_label = QLabel(dlg)
    vertical.addWidget(head_label)
    insert_shutter = None
    if kind == 'glazing':
        insert_shutter = shutter_checkbox(dlg)
        vertical.addSpacing(16)
        vertical.addWidget(insert_shutter)
    vertical.addStretch(1)
    layout.addLayout(vertical)
    layout.addWidget(QLabel(_t('Medidas respecto al suelo terminado de la planta. Para guardar los valores del tipo, usa Modificar.')))
    bar = QHBoxLayout()
    custom_btn = QPushButton(_t('Crear carpintería personalizada…'))
    custom_btn.setToolTip(_t('Seleccionar planta, alzado y sección dibujados a escala real y sus puntos de referencia'))
    edit_btn = QPushButton(_t('Modificar'))
    remove_btn = QPushButton(_t('Eliminar'))
    elevation_btn = QPushButton(_t('Bloque de alzado…'))
    elevation_btn.setToolTip(_t('Asociar un DXF de alzado a la tipología seleccionada'))
    section_btn = QPushButton(_t('Bloque de sección…'))
    section_btn.setToolTip(_t('Asociar un DXF de sección a la tipología seleccionada'))
    for btn in (add_btn, edit_btn, remove_btn, elevation_btn, section_btn, custom_btn):
        bar.addWidget(btn)
    bar.addStretch(1)
    layout.addLayout(bar)
    footer = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    footer.button(QDialogButtonBox.Ok).setText(_t('Insertar carpintería'))
    layout.addWidget(footer)
    icon_dir = Path(__file__).parent / 'icons'
    previews = {}

    def _window_segments(command):
        """Build the very same profile geometry used by the insertion tools.

        Returns local 2D segments, with an optional dashed flag for overhead
        lines. No DXF document or Qt widget needs to be created for this.
        """
        from . import windowstyles
        styles = {
            'ARCHWINDOW': 'casement_single',
            'ARCHWINDOWDOUBLE': 'casement_double',
            'ARCHWINDOWSLIDING': 'sliding_double',
            WINDOW: WINDOW_STYLE,
            VANO_COMMAND: VANO_STYLE,
            'ARCHWINDOWFLOORSINGLE': 'casement_floor_single',
            'ARCHWINDOWFLOOR': 'sliding_floor',
            'ARCHWINDOWFLOORTRIPLE': 'sliding_floor_triple',
            'ARCHWINDOWFLOORCASEMENT': 'casement_floor',
            'ARCHWINDOWSTOREFRONT': 'storefront',
        }
        if command not in styles:
            return []
        class PreviewBlock:
            def __init__(self): self.lines=[]
            def add_line(self, a, b, dxfattribs=None):
                self.lines.append((tuple(a[:2]),tuple(b[:2]),
                                   (dxfattribs or {}).get('linetype') == windowstyles.LINETYPE_NAME))
                return None
        width = INFO[command][2] / 100 if command == VANO_COMMAND else (
            1.7 if command == 'ARCHWINDOWFLOORTRIPLE' else 1.2)
        block = PreviewBlock()
        profile = {'width':width,'thickness':.30,
                   'window_style':styles[command], 'side':1}
        if command in ('ARCHWINDOW', 'ARCHWINDOWDOUBLE', 'ARCHWINDOWSLIDING', WINDOW):
            profile.update(frame_width=.05, frame_depth=.10 if command in ('ARCHWINDOWSLIDING',WINDOW) else .05)
        windowstyles.draw(block, profile)
        # Wall fragments and the two transverse jamb cuts at the opening.
        # These lines exist only in catalogue thumbnails, not the DXF symbol.
        for start, end in preview_wall_opening(width, .30, .26,
                                               ((a,b) for a,b,_ in block.lines)):
            block.lines.append((start, end, False))
        return block.lines

    def _door_shapes(command):
        """Build door geometry directly from the insertion symbol definitions."""
        from . import doorstyles
        styles = {
            'ARCHDOORENTRANCE': 'entrance',
            'ARCHDOORENTRANCEFIXED': 'entrance_fixed',
            **EXTERIOR_DOORS,
            'ARCHDOOR': 'interior',
            'ARCHDOORDOUBLE': 'interior_double',
            'ARCHDOORGLAZED': 'interior_glazed',
            'ARCHDOORDOUBLEGLAZED': 'interior_double_glazed',
            'ARCHDOORGARAGE': 'garage_sectional',
            WICKET_COMMAND: doorstyles.WICKET_STYLE,
            'ARCHDOORSLIDING': 'sliding_interior',
            'ARCHDOORSLIDINGDOUBLE': 'sliding_interior_double',
            'ARCHDOORWARDROBE': 'sliding_wardrobe',
            'ARCHDOOREXTERIORSLIDING': 'sliding_exterior',
            'ARCHDOORELEVATOR': 'elevator',
            'ARCHDOORSWINGGLASS': 'swing_glass',
        }
        style = styles.get(command)
        if not style:
            return []
        class PreviewBlock:
            def __init__(self):
                self.shapes = []
            def add_line(self, a, b, dxfattribs=None):
                attrs = dict(dxfattribs or {})
                self.shapes.append(('line', tuple(a[:2]), tuple(b[:2]),
                                    attrs.get('linetype') == doorstyles.LINETYPE_NAME))
                return None
            def add_arc(self, center, radius, start_angle, end_angle, dxfattribs=None):
                attrs = dict(dxfattribs or {})
                self.shapes.append(('arc', tuple(center[:2]), float(radius), float(start_angle),
                                    float(end_angle), attrs.get('linetype') == doorstyles.LINETYPE_NAME))
                return None
            def add_lwpolyline(self, points, close=False, dxfattribs=None):
                pts = [tuple(point[:2]) for point in points]
                attrs = dict(dxfattribs or {})
                self.shapes.append(('poly', pts, bool(close),
                                    attrs.get('linetype') == doorstyles.LINETYPE_NAME))
                return None
        block = PreviewBlock()
        width = 1.20
        data = {
            'width': width,
            'thickness': .24,
            'door_style': style,
            'frame_width': .06,
            'leaf_thickness': .04,
            'side': 1,
            'hinge': 'left',
        }
        if style in SIDE_WINDOWS:
            data.update(width=1.75,leaf_width=.83)
        elif style == 'entrance_fixed':
            data['leaf_width'] = .82
        elif style == 'garage_sectional':
            data.update(width=2.50, thickness=.24, projection=.35)
        elif style == doorstyles.WICKET_STYLE:
            data.update(width=2.50, thickness=.24, projection=.95)
        elif style == 'sliding_interior_double':
            data.update(width=1.76)
        elif style == 'sliding_exterior':
            data.update(width=1.80, frame_width=.08)
        elif style == 'elevator':
            data.update(width=1.10, thickness=.18, leaf_thickness=.04)
        elif style == 'swing_glass':
            data.update(width=1.00, thickness=.12, leaf_thickness=.02, hinge='right')
        elif style == 'sliding_wardrobe':
            data.update(width=.70, thickness=.12, frame_width=.03,
                        leaf_thickness=.025, wardrobe_leaf_min=.35,
                        wardrobe_leaf_max=.55, wardrobe_style_version=3)
        doorstyles.draw(block, data)
        # Wall fragments and jamb closures around the opening. The door
        # profiles sometimes already include a jamb: don't draw it twice.
        existing = ((shape[1],shape[2]) for shape in block.shapes
                    if shape[0] == 'line')
        for start,end in preview_wall_opening(data['width'], data['thickness'],
                                              existing=existing):
            block.shapes.append(('line', start, end, False))
        return block.shapes

    def render_preview(command, size, payload=""):
        """Use insertion geometry for glazing and doors."""
        key = (command, size.width(), size.height(),payload)
        if key in previews:
            return previews[key]
        pm = QPixmap(size)
        pm.fill(QColor('#ffffff'))
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.Antialiasing, True)
        group = INFO[command][4]
        if payload:
            from .custom_carpentry import model
            data=model(payload)
            points=[(a[0]*data['width_m'],a[1]*data['depth_m']) for line in data['plan'] for a in line]
            xs,ys=zip(*points)
            scale=min((size.width()-20)/max(max(xs)-min(xs),.001),(size.height()-18)/max(max(ys)-min(ys),.001))
            mid_x,mid_y=(max(xs)+min(xs))/2,(max(ys)+min(ys))/2
            from PySide6.QtCore import QPointF
            pen=QPen(QColor('#35485b'));pen.setWidthF(1.7);painter.setPen(pen)
            def pixel(p): return QPointF(size.width()/2+(p[0]-mid_x)*scale,size.height()/2-(p[1]-mid_y)*scale)
            for a,b in zip(points[::2],points[1::2]): painter.drawLine(pixel(a),pixel(b))
            painter.end();previews[key]=pm;return pm
        segments = _window_segments(command) if group in ('window', 'floor') else None
        shapes = _door_shapes(command) if group == 'door' else None
        if segments:
            xs = [pt[0] for p,q,_ in segments for pt in (p,q)]
            ys = [pt[1] for p,q,_ in segments for pt in (p,q)]
            low_x, high_x = min(xs), max(xs)
            low_y, high_y = min(ys), max(ys)
            scale = min((size.width()-22)/max(high_x-low_x,.001),
                        (size.height()-18)/max(high_y-low_y,.001))
            mid_x, mid_y = (low_x+high_x)/2, (low_y+high_y)/2
            from PySide6.QtCore import QPointF
            for a,b,dashed in segments:
                pen = QPen(QColor('#687582' if dashed else '#35485b'))
                pen.setWidthF(1.6 if dashed else 1.9)
                if dashed:
                    pen.setStyle(Qt.DashLine)
                painter.setPen(pen)
                painter.drawLine(QPointF(size.width()/2+(a[0]-mid_x)*scale,
                                         size.height()/2+(a[1]-mid_y)*scale),
                                 QPointF(size.width()/2+(b[0]-mid_x)*scale,
                                         size.height()/2+(b[1]-mid_y)*scale))
            painter.end()
            previews[key] = pm
            return pm
        if shapes:
            xs, ys = [], []
            for shape in shapes:
                kind = shape[0]
                if kind == 'line':
                    _, a, b, _ = shape
                    xs.extend((a[0], b[0])); ys.extend((a[1], b[1]))
                elif kind == 'poly':
                    _, pts, _, _ = shape
                    xs.extend(pt[0] for pt in pts); ys.extend(pt[1] for pt in pts)
                elif kind == 'arc':
                    _, center, radius, _a0, _a1, _ = shape
                    xs.extend((center[0]-radius, center[0]+radius))
                    ys.extend((center[1]-radius, center[1]+radius))
            if xs and ys:
                low_x, high_x = min(xs), max(xs)
                low_y, high_y = min(ys), max(ys)
                scale = min((size.width()-22)/max(high_x-low_x,.001),
                            (size.height()-18)/max(high_y-low_y,.001))
                mid_x, mid_y = (low_x+high_x)/2, (low_y+high_y)/2
                from PySide6.QtCore import QPointF, QRectF
                for shape in shapes:
                    kind = shape[0]
                    if kind == 'line':
                        _, a, b, dashed = shape
                        pen = QPen(QColor('#687582' if dashed else '#35485b'))
                        pen.setWidthF(1.6 if dashed else 1.9)
                        if dashed:
                            pen.setStyle(Qt.DashLine)
                        painter.setPen(pen)
                        painter.drawLine(QPointF(size.width()/2+(a[0]-mid_x)*scale,
                                                 size.height()/2+(a[1]-mid_y)*scale),
                                         QPointF(size.width()/2+(b[0]-mid_x)*scale,
                                                 size.height()/2+(b[1]-mid_y)*scale))
                    elif kind == 'poly':
                        _, pts, closed, dashed = shape
                        pen = QPen(QColor('#687582' if dashed else '#35485b'))
                        pen.setWidthF(1.6 if dashed else 1.9)
                        if dashed:
                            pen.setStyle(Qt.DashLine)
                        painter.setPen(pen)
                        qpts = [QPointF(size.width()/2+(pt[0]-mid_x)*scale,
                                        size.height()/2+(pt[1]-mid_y)*scale) for pt in pts]
                        for p0, p1 in zip(qpts, qpts[1:]):
                            painter.drawLine(p0, p1)
                        if closed and len(qpts) > 1:
                            painter.drawLine(qpts[-1], qpts[0])
                    elif kind == 'arc':
                        _, center, radius, start_angle, end_angle, dashed = shape
                        pen = QPen(QColor('#687582' if dashed else '#35485b'))
                        pen.setWidthF(1.6 if dashed else 1.9)
                        if dashed:
                            pen.setStyle(Qt.DashLine)
                        painter.setPen(pen)
                        left = size.width()/2 + (center[0] - radius - mid_x) * scale
                        top = size.height()/2 + (center[1] - radius - mid_y) * scale
                        diameter = 2 * radius * scale
                        rect = QRectF(left, top, diameter, diameter)
                        start = int(-16 * start_angle)
                        span = int(-16 * ((end_angle - start_angle) % 360 or 360))
                        painter.drawArc(rect, start, span)
            painter.end()
            previews[key] = pm
            return pm
        from .interface_theme import _light_icon
        icon_path = icon_dir / INFO[command][3]
        try:
            from PySide6.QtSvg import QSvgRenderer
            from PySide6.QtCore import QRectF
            from PySide6.QtCore import QByteArray
            renderer = QSvgRenderer(QByteArray(icon_path.read_bytes().replace(b"#D4D4D4", b"#4B4540")))
            if renderer.isValid():
                bounds = renderer.viewBoxF()
                ratio = (bounds.width()/bounds.height()) if bounds.height() else 1
                avail_w, avail_h = size.width()-26, size.height()-22
                draw_h = min(avail_h,avail_w/ratio)
                draw_w = draw_h*ratio
                renderer.render(painter, QRectF((size.width()-draw_w)/2,
                    (size.height()-draw_h)/2,draw_w,draw_h))
            else:
                painter.drawPixmap(13,11,_light_icon(QIcon(str(icon_path)), QSize(size.width()-26,size.height()-22)).pixmap(size.width()-26,size.height()-22))
        except ImportError:
            painter.drawPixmap(13,11,_light_icon(QIcon(str(icon_path)), QSize(size.width()-26,size.height()-22)).pixmap(size.width()-26,size.height()-22))
        painter.end()
        previews[key] = pm
        return pm

    def selected():
        item = entries.currentItem()
        return item.data(Qt.UserRole) if item else None

    def sync_vertical():
        i = selected()
        if i is not None:
            item = items[i]
            insert_sill.setValue(item['sill_m'])
            insert_height.setValue(item['height_m'])
        if insert_shutter is not None:
            insert_shutter.setEnabled(i is not None)
            insert_shutter.setChecked(i is not None and items[i].get('shutter', False))
        insert_sill.setEnabled(i is not None)
        custom=items[i].get('custom_model') if i is not None else None
        if custom:
            from .custom_carpentry import model
            insert_height.setEnabled(model(custom)['resizable'])
        else: insert_height.setEnabled(i is not None)
        supports_blocks = i is not None and not custom and items[i]['command'] != VANO_COMMAND
        elevation_btn.setEnabled(supports_blocks)
        section_btn.setEnabled(supports_blocks)
        update_head()

    def update_head():
        head_label.setText(f'Dintel: {insert_sill.value()+insert_height.value():.3f} m'.replace('.', ','))

    def rebuild(preferred=None):
        entries.clear()
        query = search.text().casefold().strip()
        group_filter = group_box.currentData() if kind == 'glazing' else 'all'
        for i, item in sorted(enumerate(items),key=_catalog_name_key):
            meta = INFO[item['command']]
            if group_filter not in ('all', meta[4]):
                continue
            if query and query not in (item['name'] + ' ' + meta[1]).casefold():
                continue
            size_label = f"{item['width_cm']:g} × {item['width_b_cm']:g} cm" if is_corner(item['command']) else f"{item['width_cm']:g} cm"
            size_label += f" · H {item['height_m']:g} m"
            if item.get('shutter'): size_label += ' · Persiana'
            if item.get('custom_model'): size_label += ' · Personalizada'
            widget_item = QListWidgetItem(QIcon(render_preview(item['command'], QSize(174, 112),item.get('custom_model',''))),
                item['name'] + '\n' + size_label)
            widget_item.setData(Qt.UserRole, i)
            entries.addItem(widget_item)
            if i == preferred:
                entries.setCurrentItem(widget_item)
        if entries.currentItem() is None and entries.count():
            entries.setCurrentRow(0)

    def edit_dialog(original=None):
        if original and original.get('custom_model'):
            from .custom_carpentry import model
            data=model(original['custom_model'])
            editor=QDialog(dlg);editor.setWindowTitle(_t('Modificar tipo personalizado'))
            form=QFormLayout(editor)
            name=QLineEdit(original['name'],editor);form.addRow(_t('Nombre'),name)
            width = width_spin(editor,original['width_cm'],metres=True,precision=4)
            width.setEnabled(data['resizable'])
            form.addRow(_t('Ancho'),width)
            sill=vertical_spin(editor,original['sill_m'],0);form.addRow(_t('Antepecho'),sill)
            height=vertical_spin(editor,original['height_m'],.01);height.setEnabled(data['resizable']);form.addRow(_t('Altura'),height)
            form.addRow(QLabel(_t('Geometría independiente guardada. Para otra geometría, crea un nuevo modelo.')))
            shutter = None
            if kind == 'glazing':
                shutter = shutter_checkbox(editor, original.get('shutter', False))
                form.addRow(shutter)
            buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);form.addRow(buttons)
            buttons.accepted.connect(editor.accept);buttons.rejected.connect(editor.reject)
            if editor.exec()!=QDialog.Accepted:return None
            try:
                return validate_type(dict(original,name=name.text(),width_cm=round(100*width.value(),4) if data['resizable'] else original['width_cm'],
                    sill_m=sill.value(),height_m=height.value() if data['resizable'] else original['height_m'],
                    shutter=shutter.isChecked() if shutter is not None else False),kind)
            except ValueError as exc:
                QMessageBox.warning(dlg,_t(title),_t(str(exc)));return None
        editor = QDialog(dlg)
        editor.setWindowTitle(_t('Modificar carpintería') if original else _t('Nuevo tipo de carpintería'))
        form = QFormLayout(editor)
        name = QLineEdit(editor)
        name.setText(original['name'] if original else '')
        command_combo = QComboBox(editor)
        valid_groups = ('door',) if kind == 'door' else ('window', 'floor')
        for command, label, cm, _, group in TYPES:
            if group in valid_groups:
                command_combo.addItem(label, command)
        if original:
            command_combo.setCurrentIndex(command_combo.findData(original['command']))
        metres = original is not None
        width = width_spin(editor,original['width_cm'] if metres else 120,metres=metres)
        form.addRow(_t('Nombre:'), name)
        form.addRow(_t('Modelo:'), command_combo)
        form.addRow(_t('Longitud / ancho:'), width)
        sill, height = (resolved_levels(original.get('sill_m'), original.get('height_m'), command=original['command'])
                        if original else default_levels(command_combo.currentData()))
        sill_spin = vertical_spin(editor, sill, 0.0)
        height_spin = vertical_spin(editor, height, .01)
        form.addRow(_t('Altura desde suelo:') if kind == 'door' else _t('Altura desde suelo (antepecho):'), sill_spin)
        form.addRow(_t('Altura de carpintería:'), height_spin)
        shutter = None
        if kind == 'glazing':
            shutter = shutter_checkbox(editor, bool(original and original.get('shutter')))
            form.addRow(shutter)
        if not original:
            def reset_model_levels():
                a, b = default_levels(command_combo.currentData())
                sill_spin.setValue(a); height_spin.setValue(b)
            command_combo.currentIndexChanged.connect(lambda _: reset_model_levels())
        footer_edit = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        form.addRow(footer_edit)
        footer_edit.accepted.connect(editor.accept)
        footer_edit.rejected.connect(editor.reject)
        if editor.exec() != QDialog.Accepted:
            return None
        try:
            value_cm = round(100*width.value(),1) if metres else width.value()
            candidate = validate_type({'name': name.text(), 'command': command_combo.currentData(),
                'width_cm': value_cm, 'width_b_cm': value_cm,
                'sill_m': sill_spin.value(), 'height_m': height_spin.value(),
                'shutter': shutter.isChecked() if shutter is not None else False}, kind)
            if any(it is not original and it['name'].casefold() == candidate['name'].casefold() for it in items):
                raise ValueError('Ya existe otra carpintería con ese nombre.')
            return candidate
        except ValueError as exc:
            QMessageBox.warning(dlg, _t(title), _t(str(exc)))
            return None

    def persist(candidate, undo):
        try:
            save_catalog(kind, candidate)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(dlg, _t(title), _t('No se pudo guardar: ') + _t(str(exc)))
            undo()
            return False
        return True

    def add():
        item = edit_dialog()
        if item is not None:
            items.append(item)
            if persist(items, lambda: items.pop()):
                search.clear()
                if kind == 'glazing': group_box.setCurrentIndex(0)
                rebuild(len(items)-1)

    def modify():
        i = selected()
        if i is None: return
        item = edit_dialog(items[i])
        if item is not None:
            old = items[i]
            items[i] = item
            if persist(items, lambda: items.__setitem__(i, old)):
                rebuild(i)

    def remove():
        i = selected()
        if i is None: return
        if QMessageBox.question(dlg, _t(title), _t('¿Eliminar «{a0}» del catálogo?', a0=items[i]['name'])) != QMessageBox.Yes:
            return
        old = items.pop(i)
        if persist(items, lambda: items.insert(i, old)):
            rebuild()

    def associate_elevation():
        i = selected()
        if i is None: return
        if items[i].get('custom_model'):return
        from .elevation_carpentry import DEFAULTS, Library, save_override, library_root
        entry=items[i]
        command=entry['command']
        type_name=saved_type_name(entry)
        library=Library()
        choices=['Elegir un DXF…',
                 'Usar el alzado del modelo base' if type_name else 'Restaurar asociación automática',
                 'Usar dibujo esquemático (sin bloque)']
        current=library.overrides.get(library.association_key(command,type_name),DEFAULTS.get(command))
        target=f"Tipo: {entry['name']}\nModelo base: {INFO[command][1]}" if type_name else f"Modelo: {INFO[command][1]}"
        choice,ok=QInputDialog.getItem(dlg,_t('Bloque de alzado'),
            target+_t('\nAlzado actual: ')+str(current or 'Dibujo esquemático'),choices,0,False)
        if not ok: return
        try:
            if choice==choices[0]:
                root=library_root()
                filename,_=QFileDialog.getOpenFileName(dlg,_t('Seleccionar bloque de alzado'),str(root or Path.home()),'Archivos DXF (*.dxf *.DXF)')
                if not filename: return
                save_override(command,filename,type_name=type_name)
            elif choice==choices[1]: save_override(command,None,reset=True,type_name=type_name)
            else: save_override(command,None,type_name=type_name)
            QMessageBox.information(dlg,_t('Bloque de alzado'),_t('Alzado guardado para «')+entry['name']+_t('». Actualiza la memoria para aplicarlo.'))
        except Exception as exc:
            QMessageBox.warning(dlg,_t('Bloque de alzado'),_t('No se pudo guardar la asociación: ')+_t(str(exc)))

    def associate_section():
        i=selected()
        if i is None: return
        if items[i].get('custom_model'):return
        from .section_block_library import SectionLibrary, save_override
        from .elevation_carpentry import library_root
        command=items[i]['command']
        library=SectionLibrary()
        current=library.overrides.get(command,{}).get('name','Sección automática')
        choices=['Elegir DXF de sección…','Restaurar sección automática']
        choice,ok=QInputDialog.getItem(dlg,_t('Bloque de sección'),
            _t('Modelo: ')+INFO[command][1]+_t('\nActual: ')+current+
            _t('\nSe aplica a todas las carpinterías de este modelo.\n')+
            _t('Dibuja el hueco completo en XY: X = espesor del muro, Y = altura del hueco. ')+
            _t('El borde izquierdo corresponde a la cara de colocación. ')+
            _t('Admite líneas y polilíneas rectas.'),choices,0,False)
        if not ok: return
        try:
            if choice==choices[0]:
                root=library_root()
                filename,_=QFileDialog.getOpenFileName(dlg,_t('Seleccionar bloque de sección'),str(root or Path.home()),'Archivos DXF (*.dxf *.DXF)')
                if not filename: return
                save_override(command,filename)
            else: save_override(command,reset=True)
            QMessageBox.information(dlg,_t('Bloque de sección'),_t('Asociación guardada. Actualiza las secciones vinculadas.'))
        except Exception as exc:
            QMessageBox.warning(dlg,_t('Bloque de sección'),_t('No se pudo guardar la asociación: ')+_t(str(exc)))

    elevation_btn.clicked.connect(associate_elevation)
    section_btn.clicked.connect(associate_section)
    add_btn.clicked.connect(add)
    custom_btn.clicked.connect(lambda: dlg.done(42))
    edit_btn.clicked.connect(modify)
    remove_btn.clicked.connect(remove)
    search.textChanged.connect(lambda _: rebuild())
    group_box.currentIndexChanged.connect(lambda _: rebuild())
    def switch_catalog(index):
        nonlocal kind, items
        target = 'door' if index == 0 else 'glazing'
        if target == kind:
            return
        try:
            replacement = load_catalog(target)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            QMessageBox.warning(dlg, _t(title), _t('No se pudo abrir el catálogo: ') + _t(str(exc)))
            tabs.blockSignals(True)
            tabs.setCurrentIndex(0 if kind == 'door' else 1)
            tabs.blockSignals(False)
            return
        kind, items = target, replacement
        group_box.setVisible(kind == 'glazing')
        rebuild()
        sync_vertical()
    tabs.currentChanged.connect(switch_catalog)
    entries.currentItemChanged.connect(lambda *_: sync_vertical())
    insert_sill.valueChanged.connect(lambda _: update_head())
    insert_height.valueChanged.connect(lambda _: update_head())
    footer.accepted.connect(dlg.accept)
    footer.rejected.connect(dlg.reject)
    entries.itemDoubleClicked.connect(lambda _: dlg.accept())
    rebuild()
    result=dlg.exec()
    if result==42:
        if owner is None:
            QMessageBox.warning(dlg,_t(title),_t('No hay un dibujo activo.'));return
        owner._arquitectura_custom_category=kind
        ctx.start_tool('ARCHCUSTOMCARPENTRY')
        return
    if result != QDialog.Accepted:
        return
    i = selected()
    if i is None:
        return
    item = items[i]
    try:
        from .tools import _default_scale
        document = getattr(ctx, 'document', None) or getattr(owner, 'document', None)
        if document is None:
            raise ValueError('Abre primero un dibujo.')
        scale = _default_scale(ctx, document)
        if scale is None:
            return
        # Explicitly use a NEW pending field: the existing double-click copy
        # mechanism skips its width prompt and must remain unchanged.
        owner._arquitectura_catalog_carpentry = {
            'command': item['command'], 'width': item['width_cm']/100.0/scale,
            'width_b': item['width_cm']/100.0/scale,
            'sill_m': insert_sill.value(), 'height_m': (item['height_m'] if not insert_height.isEnabled() else insert_height.value()),
            'custom_model': item.get('custom_model',''),
            'type_name': saved_type_name(item),
            'shutter': insert_shutter.isChecked() if insert_shutter is not None else False,
        }
        ctx.start_tool(item['command'])
        ctx.echo(_t('{a0}: medidas del catalogo aplicadas; selecciona el muro.', a0=item['name']))
    except (ValueError, AttributeError) as exc:
        QMessageBox.warning(owner, _t(title), _t(str(exc)))
