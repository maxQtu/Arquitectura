# SPDX-License-Identifier: GPL-3.0-or-later
"""Office defaults: create missing layers once on document open, not on regen."""
from .stair_plan import HIDDEN, DASH, GAP


def ensure_initial_layers(drawing):
    changed=False
    if HIDDEN not in drawing.linetypes:
        drawing.linetypes.new(HIDDEN,dxfattribs={'description':'Escalera - contorno oculto','pattern':[DASH+GAP,DASH,-GAP]})
        changed=True
    for name,color,linetype,plot in (('ARQ-PROYECCIONES-1',9,HIDDEN,True),('ARQ-PROYECCIONES-2',8,'CONTINUOUS',True),('No Imprime',190,'CONTINUOUS',False)):
        if name not in drawing.layers:
            drawing.layers.add(name,color=color,linetype=linetype,plot=plot)
            changed=True
        elif not plot and drawing.layers.get(name).dxf.plot:
            # This layer's purpose is expressly non-plot, including older drawings.
            drawing.layers.get(name).dxf.plot=0
            changed=True
    return changed
