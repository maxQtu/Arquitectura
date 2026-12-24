# SPDX-License-Identifier: GPL-3.0-or-later
"""Embedded location plans for the cuts in an automatic views DXF."""
from .textos import _t
from ezdxf import bbox, xref
from ezdxf.enums import TextEntityAlignment

from .independent_views import project_trace
from .planar_geometry import Cut
from .sections import LAYERS, TRACE
from .xref_export import embed_references


PLAN_APPID = 'INGECAD_ARCH_SECTION_PLAN'
PLAN_SCALE = 0.4


def section_reference(setup, spec):
    handle = spec.reference_handle or setup.reference_handles[setup.ground_index]
    if handle not in setup.reference_handles:
        raise ValueError(_t('{a0}: la referencia elegida para el corte ya no está en el maestro.', a0=spec.label))
    return handle


def add_section_plans(prepared, sections, drawing, target, *, top, gap):
    """Place one editable block per source reference, below the generated views."""
    master = prepared.document
    by_reference = {}
    for spec in sections:
        by_reference.setdefault(section_reference(prepared.setup, spec), []).append(spec)

    loader = xref.Loader(master.doc, drawing, conflict_policy=xref.ConflictPolicy.XREF_PREFIX)
    blocks = {}
    for index, handle in enumerate(by_reference, 1):
        block = drawing.blocks.new(f'ARQ_PLANTA_CORTE_{index:02d}')
        loader.load_modelspace(block, filter_fn=lambda entity, key=handle: entity.dxf.handle == key)
        blocks[handle] = block
    loader.execute(xref_prefix='ARQ_REF_CORTE')
    embed_references(drawing, master.path, target)

    if TRACE not in drawing.layers:
        color, weight = LAYERS[TRACE]
        drawing.layers.add(TRACE, color=color, lineweight=weight)
    drawing.appids.new(PLAN_APPID)
    left = 0.
    for handle, specs in by_reference.items():
        block = blocks[handle]
        inserts = block.query('INSERT')
        if len(inserts) != 1:
            raise ValueError(_t('{a0}: no se pudo copiar la referencia de planta.', a0=specs[0].label))
        source = inserts[0]
        origin = source.dxf.insert
        source.translate(-origin.x, -origin.y, -origin.z)
        for spec in specs:
            trace = project_trace(master, prepared.building, handle, Cut(spec.a, spec.b, spec.side), spec.label)
            x, y = trace.origin[0] - origin.x, trace.origin[1] - origin.y
            for a, b in trace.lines:
                block.add_line((x + a[0], y + a[1]), (x + b[0], y + b[1]), dxfattribs={'layer': TRACE})
            for value, (tx, ty), height in trace.texts:
                text = block.add_text(value, dxfattribs={'layer': TRACE, 'height': 2 * height})
                text.set_placement((x + tx, y + ty), align=TextEntityAlignment.MIDDLE_CENTER)

        plan = drawing.modelspace().add_blockref(block.name, (0., 0.), dxfattribs={
            'xscale': PLAN_SCALE, 'yscale': PLAN_SCALE, 'zscale': PLAN_SCALE,
        })
        plan.set_xdata(PLAN_APPID, [(1000, handle)])
        bounds = bbox.extents([plan])
        plan.translate(left - bounds.extmin.x, top - bounds.extmax.y, 0.)
        left += bounds.size.x + gap
        yield 'Sección ' + specs[0].label, plan, bbox.extents([plan])
