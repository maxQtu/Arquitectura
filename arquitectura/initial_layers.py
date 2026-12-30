# SPDX-License-Identifier: GPL-3.0-or-later
"""Office defaults: create missing layers once on document open, not on regen."""
from .stair_plan import HIDDEN, DASH, GAP


#: what an Architecture command leaves in a drawing: its XDATA applications
#: (all named INGECAD_ARCH..., INGECAD_ARQ... or ARQ_...) and its ARQ- layers.
_OWN_PREFIXES = ("INGECAD_ARCH", "INGECAD_ARQ", "ARQ_")


def is_architecture_drawing(drawing):
    """True when the drawing already holds Architecture work."""
    try:
        if any(str(app.dxf.name).upper().startswith(_OWN_PREFIXES)
               for app in drawing.appids):
            return True
        return any(str(layer.dxf.name).upper().startswith("ARQ-")
                   for layer in drawing.layers)
    except (AttributeError, TypeError):
        return False


def ensure_initial_layers(drawing):
    changed=False
    if HIDDEN not in drawing.linetypes:
        drawing.linetypes.new(HIDDEN,dxfattribs={'description':'Escalera - contorno oculto','pattern':[DASH+GAP,DASH,-GAP]})
        changed=True
    # ARQ-PROYECCIONES-1/-2 are NOT created here any more (dev.137):
    # Alfonso works with his own pen layers from his template, and no
    # tool draws on the projection layers; they only survive in
    # drawings that already have them.
    for name,color,linetype,plot in (('No Imprime',190,'CONTINUOUS',False),):
        if name not in drawing.layers:
            drawing.layers.add(name,color=color,linetype=linetype,plot=plot)
            changed=True
        elif not plot and drawing.layers.get(name).dxf.plot:
            # This layer's purpose is expressly non-plot, including older drawings.
            drawing.layers.get(name).dxf.plot=0
            changed=True
    return changed
