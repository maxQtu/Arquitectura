# SPDX-License-Identifier: GPL-3.0-or-later
"""Small migrations for legacy 2D section drawings, no geometry generation."""
MASS='ARQ-SECCIONES-MASA'
MASS_COLOR=254
TRACE='ARQ-SECCIONES-TRAZAS'

def upgrade_section_mass_color(drawing):
    """Update the old ByLayer fill color, preserving layer state and other colors."""
    if MASS not in drawing.layers:
        return False
    layer = drawing.layers.get(MASS)
    if layer.color != 9 or layer.dxf.hasattr('true_color'):
        return False
    layer.color = MASS_COLOR
    return True

