# SPDX-License-Identifier: GPL-3.0-or-later
"""Notice on opening an automatic-views DXF whose sources have changed.

The check is scheduled with QTimer.singleShot(0) from the document-open
hook: that fires on the first event-loop turn after IngeCAD finishes
opening the drawing, which is the earliest moment a modal dialog can be
shown safely (inside the hook the window/viewport is not ready yet).
Updating regenerates in place, preserving manual entities, so the open
drawing never has to be closed first.
"""
import json
import os
import tempfile
from pathlib import Path

import ezdxf
from ezdxf import xref

from .automatic_views_2d import RECORD, _record_from_doc, views_changed

_warned = set()


class ReplaceViewsCommand:
    """Swap the whole modelspace for the regenerated+manual merge."""

    name = 'Actualizar vistas automáticas'
    needs_regen = True
    touches_blocks = True

    def __init__(self, document, merged):
        self.document = document
        self.merged = merged
        self._removed = None
        self._added = ()

    def _swap(self, document, source, remove_all):
        drawing = document.doc
        space = drawing.modelspace()
        removed = list(space) if remove_all else list(self._added)
        staging = ezdxf.new('R2018', units=drawing.units)
        if removed:
            loader = xref.Loader(drawing, staging,
                                 conflict_policy=xref.ConflictPolicy.XREF_PREFIX)
            handles = {e.dxf.handle for e in removed}
            loader.load_modelspace(filter_fn=lambda e: e.dxf.handle in handles)
            loader.execute(xref_prefix='ARQ_ANTERIOR')
        for entity in removed:
            space.delete_entity(entity)
        before = {e.dxf.handle for e in space}
        loader = xref.Loader(source, drawing,
                             conflict_policy=xref.ConflictPolicy.XREF_PREFIX)
        loader.load_modelspace()
        loader.execute(xref_prefix='ARQ_VISTAS')
        added = tuple(e for e in space if e.dxf.handle not in before)
        return staging, added

    def do(self, document):
        if document.doc is not self.document.doc:
            raise ValueError('Las vistas pertenecen a otro dibujo.')
        self._removed, self._added = self._swap(document, self.merged, True)
        # Carry the fresh recipe (with new source stamps) into the drawing.
        record = self.merged.rootdict.get(RECORD)
        if record is not None:
            raw = ''.join(t.value for t in record.tags)
            if RECORD in document.doc.rootdict:
                document.doc.rootdict.get(RECORD).reset(
                    [(1, raw[i:i + 200]) for i in range(0, len(raw), 200)])
            else:
                document.doc.rootdict.add_xrecord(RECORD).reset(
                    [(1, raw[i:i + 200]) for i in range(0, len(raw), 200)])
        document.dirty = True

    def undo(self, document):
        if self._removed is None:
            return
        _, self._added = self._swap(document, self._removed, False)
        document.dirty = True


def prepare_views_update(document, progress=None):
    """Build the in-place update command for an open views DXF."""
    from .automatic_views_2d import _build, prepare, update_anchors
    from .view_update_2d import merge_manual, section_note_positions

    if document.path is None:
        raise ValueError('Guarda primero el DXF de vistas.')
    destination = Path(document.path).resolve()
    master, options, meta = _record_from_doc(destination, document.doc)
    if not master.is_file():
        raise ValueError(f'No se encuentra el plano maestro: {master}.')
    if progress is not None:
        progress.phase('Leyendo el plano maestro y las plantas…', 0.05)
    prepared = prepare(master)
    # Work on a copy so merge_manual can delete/import freely.
    fd, temp = tempfile.mkstemp(suffix='.dxf', prefix='.arq-vistas-')
    os.close(fd)
    try:
        document.doc.saveas(temp)
        old_doc = ezdxf.readfile(temp)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    audit = old_doc.audit()
    if audit.errors:
        raise ValueError('El DXF de vistas requiere reparación. '
                         'Repara una copia antes de actualizar.')
    anchors = legacy_boxes = plan_positions = None
    if meta['version'] == 2:
        anchors, legacy_boxes, plan_positions = update_anchors(old_doc, meta)
    note_positions = section_note_positions(old_doc) if anchors else None
    total = (len(options.elevations) + len(options.sections)
             + len(options.isometrics))
    def _report(step, text):
        if progress is not None:
            progress.phase(text, 0.15 + 0.7 * (step / total if total else 1))
    output, counts, warnings = _build(prepared, options, destination,
                                      anchors, note_positions, _report,
                                      legacy_boxes=legacy_boxes,
                                      plan_positions=plan_positions)
    if progress is not None:
        progress.phase('Conservando lo añadido a mano…', 0.9)
    merged, manual_count, _groups, notes = merge_manual(old_doc, output, meta, counts)
    warnings = tuple(dict.fromkeys((*warnings, *notes)))
    record = merged.doc.rootdict.get(RECORD)
    data = json.loads(''.join(t.value for t in record.tags))
    data['warnings'] = warnings
    data['manual_entities'] = manual_count
    raw = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    record.reset([(1, raw[i:i + 200]) for i in range(0, len(raw), 200)])
    if progress is not None:
        progress.phase('Verificando el resultado…', 0.97)
    if merged.doc.audit().errors:
        raise ValueError('La combinación con anotaciones manuales no superó la auditoría DXF.')
    return ReplaceViewsCommand(document, merged.doc), warnings, manual_count


def check_views_on_open(ctx, document):
    """Schedule the out-of-date notice for an automatic-views DXF."""
    try:
        if document.path is None or RECORD not in document.doc.rootdict:
            return
        key = (str(document.path), id(document.doc))
        if key in _warned:
            return
        _warned.add(key)
        from PySide6.QtCore import QTimer
    except Exception:
        return

    def echo(message):
        fn = getattr(ctx, 'echo', None)
        if callable(fn):
            fn(message)

    def run():
        try:
            changed = views_changed(document.path, document.doc)
        except Exception:
            changed = None
        if changed is None:
            echo('Vistas automáticas: no se pudo comprobar si hay modificaciones '
                 '(fuentes no encontradas o receta antigua).')
            return
        if not changed:
            return
        try:
            from PySide6.QtWidgets import QMessageBox
            from .progress_dialog import Progress, parent_window
            parent = parent_window(ctx)
            box = QMessageBox(parent)
            box.setWindowTitle('Vistas automáticas 2D — Arquitectura')
            box.setIcon(QMessageBox.Icon.Question)
            box.setText('Las vistas tienen modificaciones en el maestro o las plantas.')
            box.setInformativeText(
                'Se regenerarán alzados, secciones e isométricas de este DXF. '
                'Lo añadido a mano (formato, bloques, textos) se conserva en su sitio, '
                'y cada vista mantiene la posición donde la hayas puesto.')
            update = box.addButton('Actualizar', QMessageBox.ButtonRole.AcceptRole)
            box.addButton('Ahora no', QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(update)
            box.exec()
            if box.clickedButton() is not update:
                return
            with Progress(parent, 'Vistas automáticas 2D — Arquitectura',
                          total=100) as progress:
                command, warnings, manual = prepare_views_update(
                    document, progress=progress)
                progress.phase('Aplicando la actualización…', 0.99)
                execute = getattr(ctx, 'execute', None)
                if callable(execute):
                    execute(command)
                else:
                    command.do(document)
                progress.phase('Vistas actualizadas.', 1.0)
            echo(f'Vistas actualizadas desde el maestro '
                 f'({manual} entidades manuales conservadas). '
                 'Guarda el DXF para conservarlas.')
            for warning in warnings:
                echo(f'Vistas automáticas: {warning}')
        except Exception as exc:
            echo(f'Vistas automáticas: no se pudo actualizar ({exc}).')

    QTimer.singleShot(0, run)


_master_warned = set()


def master_pending(document):
    """What generated in this master is out of date: (views, memory).

    Each is True (changed), False (current) or None (not present, or
    cannot be told).  Pure check: opening never modifies the drawing.
    """
    from .automatic_views_2d import master_views_changed
    views = None
    if document.path is not None:
        try:
            views = master_views_changed(document.path, document.doc)
        except Exception:
            views = None
    memory = None
    try:
        from .linked_schedules import records, status
        found = records(document)
        if found:
            states = [status(document, data) for _title, data in found]
            if any(state == 'Pendiente de actualizar' for state in states):
                memory = True
            elif all(state == 'Actualizada' for state in states):
                memory = False
    except Exception:
        memory = None
    return views, memory


def update_master(document, views, memory, progress=None, execute=None):
    """Regenerate what is out of date in the master, with progress."""
    warnings = []
    if views:
        from .automatic_views_2d import (GenerateInMasterCommand,
                                         master_options, prepare)
        options = master_options(document.doc)
        if options is None:
            raise ValueError('No se encuentran las opciones de las vistas '
                             'generadas en el maestro.')
        if progress is not None:
            progress.phase('Leyendo el plano maestro y las plantas…', 0.05)
        prepared = prepare(document.path)
        total = (len(options.elevations) + len(options.sections)
                 + len(options.isometrics)) or 1
        def report(step, text):
            if progress is not None:
                progress.phase(text, 0.15 + 0.65 * min(step, total) / total)
        # Through execute (needs_regen), like the memory refresh below:
        # writing straight into the drawing left the regenerated views
        # unselectable until the master was closed and reopened.
        command = GenerateInMasterCommand(document, prepared, options,
                                          progress=report)
        run = execute if callable(execute) else (
            lambda cmd: cmd.do(document))
        run(command)
        warnings.extend(command.warnings)
    if memory:
        from .linked_schedules import refresh
        if progress is not None:
            progress.phase('Actualizando la memoria de carpintería…', 0.85)
        run = execute if callable(execute) else (
            lambda command: command.do(document))
        updated, failed = refresh(document, run, warnings.append,
                                  only_pending=True)
        if failed and not updated:
            raise ValueError('No se pudo actualizar la memoria de '
                             'carpintería.')
    if progress is not None:
        progress.phase('Actualizado.', 1.0)
    return tuple(dict.fromkeys(warnings))


def check_master_on_open(ctx, document):
    """Schedule the out-of-date notice when opening the master itself.

    Same little window as a generated views DXF: if the plans changed
    since the views/memory drawn in the master were generated, offer
    Actualizar / Ahora no, and update with the modal progress bar.
    No changes (or nothing generated here) opens in silence.
    """
    try:
        if document.path is None:
            return
        # A views/memory DXF has its own notice; never double up.
        if RECORD in document.doc.rootdict:
            return
        from .carpentry_sheet import read_recipe
        if read_recipe(document.doc) is not None:
            return
        key = (str(document.path), id(document.doc))
        if key in _master_warned:
            return
        _master_warned.add(key)
        from PySide6.QtCore import QTimer
    except Exception:
        return

    def echo(message):
        fn = getattr(ctx, 'echo', None)
        if callable(fn):
            fn(message)

    def run():
        views, memory = master_pending(document)
        if views is None and memory is None:
            # Nothing generated in this master, or no baseline yet:
            # stay silent rather than nag on every open.
            return
        if not views and not memory:
            return
        try:
            from PySide6.QtWidgets import QMessageBox
            from .progress_dialog import Progress, parent_window
            parent = parent_window(ctx)
            parts = []
            if views:
                parts.append('las vistas y secciones generadas en el maestro')
            if memory:
                parts.append('la memoria de carpintería')
            box = QMessageBox(parent)
            box.setWindowTitle('Plano maestro — Arquitectura')
            box.setIcon(QMessageBox.Icon.Question)
            box.setText('Hay cambios en las plantas desde la última '
                        'generación.')
            box.setInformativeText(
                'Se actualizarán ' + ' y '.join(parts) + ' en este plano, '
                'conservando lo añadido a mano y la posición de cada vista.')
            update = box.addButton('Aceptar',
                                   QMessageBox.ButtonRole.AcceptRole)
            box.addButton('Ahora no', QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(update)
            box.exec()
            if box.clickedButton() is not update:
                return
            with Progress(parent, 'Plano maestro — Arquitectura',
                          total=100) as progress:
                warnings = update_master(
                    document, bool(views), bool(memory), progress=progress,
                    execute=getattr(ctx, 'execute', None))
            echo('Plano maestro actualizado. Guarda el maestro para '
                 'conservarlo.')
            for warning in warnings:
                echo(f'Plano maestro: {warning}')
        except Exception as exc:
            echo(f'Plano maestro: no se pudo actualizar ({exc}).')

    QTimer.singleShot(0, run)
