# SPDX-License-Identifier: GPL-3.0-or-later
"""Section markers in the open master drawing, owned by a view DXF."""
from .textos import _t
from hashlib import sha256
import os
from pathlib import Path

from core.actions import EraseCommand
from core.commands import CompositeCommand

from .independent_views import project_trace
from .plan_blocks import AddPlanBlock
from .planar_geometry import Cut
from .section_plans import section_reference
from .sections import TRACE, LAYERS


TRACE_APPID = 'INGECAD_ARCH_SECTION_TRACE'


def section_trace_command(document, prepared, sections, destination):
    """Replace this output's changed traces as one undoable master edit."""
    destination = Path(destination).resolve()
    try:
        relative = os.path.relpath(destination, prepared.document.path.parent)
    except ValueError:
        relative = str(destination)
    owner = sha256(os.path.normcase(relative).encode()).hexdigest()
    existing = {}
    for entity in document.doc.modelspace().query('INSERT'):
        if not entity.has_xdata(TRACE_APPID):
            continue
        tags = entity.get_xdata(TRACE_APPID)
        if len(tags) == 2 and tags[0] == (1000, owner) and tags[1].code == 1000:
            existing.setdefault(tags[1].value, []).append(entity)

    commands = []
    setup = prepared.setup
    for spec in sections:
        scope = section_reference(setup, spec)
        trace = project_trace(prepared.document, prepared.building, scope, Cut(spec.a, spec.b, spec.side), spec.label)
        signature = sha256(repr(trace).encode()).hexdigest()
        if existing.get(signature):
            existing[signature].pop()
            continue
        commands.append(AddPlanBlock(
            document, name='Traza de sección', prefix='ARQ_TRAZA_SECCION_',
            layer=TRACE, color=LAYERS[TRACE][0], origin=trace.origin,
            lines=((a,b,{'layer':'0','color':0}) for a,b in trace.lines), texts=trace.texts,
            appid=TRACE_APPID, tags=((1000,owner),(1000,signature)),
        ))

    obsolete = [entity for entities in existing.values() for entity in entities]
    changed_layers = {entity.dxf.layer for entity in obsolete}
    if commands:
        changed_layers.add(TRACE)
    for layer in changed_layers:
        if layer in document.doc.layers and document.doc.layers.get(layer).is_locked():
            raise ValueError(_t('Capa bloqueada: ')+layer)
    if obsolete:
        commands.append(EraseCommand(obsolete))
    if commands:
        command = CompositeCommand('Marcar cortes de sección en el maestro', commands)
        command.touches_blocks = True
        return command
