# SPDX-License-Identifier: GPL-3.0-or-later
"""CTB-aware printing for native ARCHPLACEFILE external references.

Keep this module independent of Qt.  IngeCAD's plotting context resolves
BYLAYER/BYBLOCK colours to ``Properties.pen`` but ezdxf 1.4.x looks at the
*unresolved* DXF colour when assigning a CTB lineweight.  A referenced line
whose raw colour is BYLAYER (256) consequently plots with its layer's raw
lineweight instead of the user's colour-table pen.  Correct only XREF plotting;
never change the referenced or host drawing.
"""
from __future__ import annotations

import math
from functools import lru_cache


@lru_cache(maxsize=1024)
def _nearest_aci(rgb: tuple[int, int, int]) -> int:
    """Use the same nearest-ACI rule as IngeCAD's plot colour renderer."""
    from ezdxf import colors

    result, best_d = 7, None
    r, g, b = (int(part) for part in rgb)
    for aci in range(1, 256):
        cr, cg, cb = colors.int2rgb(colors.DXF_DEFAULT_COLORS[aci])
        distance = (cr - r) ** 2 + (cg - g) ** 2 + (cb - b) ** 2
        if best_d is None or distance < best_d:
            result, best_d = aci, distance
    return result


def effective_plot_pen(entity, properties) -> int | None:
    """The ACI the selected CTB should use, not the raw 0/256 DXF value.

    Plot properties already resolve BYLAYER and BYBLOCK, including an INSERT's
    inherited pen.  A true-colour entity is plotted against its nearest ACI by
    IngeCAD, so choose the same CTB pen for its lineweight.
    """
    rgb = getattr(entity, "rgb", None)
    if rgb is not None:
        try:
            return _nearest_aci(tuple(int(value) for value in rgb))
        except (TypeError, ValueError, OverflowError):
            pass
    try:
        aci = int(properties.pen)
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
    return aci if 1 <= aci <= 255 else None


def apply_xref_ctb_lineweight(entity, properties, table) -> None:
    """Override a plotted XREF stroke only when CTB supplies a real width.

    An entry set to *use object lineweight* (0) MUST preserve the lineweight
    already resolved from the XREF's entity, its layer, or its parent block.
    The result remains a paper width in millimetres; PDF plotting applies the
    correct scale later via its physical-pen pass.
    """
    pen = effective_plot_pen(entity, properties)
    if pen is None or table is None or getattr(table, "named", False):
        return
    try:
        style = table.style(pen)
        if style is None:
            return
        width = float(style.get_lineweight())
    except (AttributeError, TypeError, ValueError, OverflowError, IndexError):
        return
    if math.isfinite(width) and width > 0.0:
        properties.lineweight = max(0.01, width)


def install_xref_ctb_patch(document, ctb_name: str):
    """Temporarily propagate the selected CTB to placed files while plotting.

    Normal IngeCAD XREF rendering creates a fresh source drawing context with
    no plot style, even when the host printer uses a CTB.  Reuse the source's
    own layers/linetypes while giving it the host's CTB and paper background.
    Restore the original frontend in the print dialog's ``finally`` block.
    """
    try:
        from core import plotstyles
        from render.backend import TolerantFrontend, TolerantRenderContext
    except Exception:
        return lambda: None
    try:
        table = plotstyles.load(ctb_name) if ctb_name else None
    except Exception:
        table = None
    if table is not None and getattr(table, "named", False):
        table = None

    original = TolerantFrontend._draw_xref

    def draw_xref_with_ctb(self, insert, properties):
        from core import xrefs
        from formats import pdf_out

        host = self._host_document
        if host is None:
            host = getattr(insert.doc, "_ingecad_document", None)
        if host is None:
            return
        xdoc = xrefs.referenced_for_insert(host, insert)
        if xdoc is None:
            return

        if self._xref_contexts is None:
            self._xref_contexts = {}
        key = (id(xdoc), ctb_name)
        ctx = self._xref_contexts.get(key)
        if ctx is None:
            # Even without a CTB, a plotted XREF must use export_mode. The
            # native display context otherwise ignores the source Plot flag.
            ctx = (pdf_out._plot_context(xdoc.doc, table) if table is not None
                   else TolerantRenderContext(xdoc.doc, export_mode=True))
            self._xref_contexts[key] = ctx

        ctx.current_layout_properties = self.ctx.current_layout_properties
        host_layers = self.ctx.layers
        prefix = insert.dxf.name + "|"
        ctx.push_state(properties)
        try:
            for copy in xrefs.virtual_entities(insert, host):
                try:
                    host_layer = host_layers.get((prefix + copy.dxf.layer).lower())
                    if host_layer is not None and not host_layer.is_visible:
                        continue
                    # Explicit check before the tolerant property resolver's
                    # fallback, including transformed bulged polylines.
                    layer = xdoc.doc.layers.get(copy.dxf.layer) if copy.dxf.layer in xdoc.doc.layers else None
                    if layer is not None and not layer.dxf.get("plot", 1):
                        continue
                    props = ctx.resolve_all(copy)
                    if not props.is_visible:
                        continue

                    # ezdxf resolves CTB lineweights from copy.dxf.color,
                    # which is 256 for a BYLAYER line.  The CTB must instead
                    # use its final ACI (properties.pen), as it already does
                    # for an explicitly coloured object.
                    apply_xref_ctb_lineweight(copy, props, table)

                    # ACI 7 depends on the screen background.  A source XREF
                    # may have cached white against a dark canvas, whereas
                    # printing always takes place on a white sheet.
                    try:
                        if table is not None and int(getattr(props, "pen", 0)) == 7:
                            plotted = table.pen_color(7, (0, 0, 0))
                            props.color = "#%02x%02x%02x" % tuple(plotted)
                    except Exception:
                        pass

                    self.draw_entity(copy, props)
                except Exception as exc:
                    self.skipped.append(
                        f"{copy.dxftype()} in xref {insert.dxf.name}: {exc}"
                    )
        finally:
            ctx.pop_state()

    TolerantFrontend._draw_xref = draw_xref_with_ctb

    def restore():
        if TolerantFrontend._draw_xref is draw_xref_with_ctb:
            TolerantFrontend._draw_xref = original

    return restore


def install_xref_plot_support() -> bool:
    """Also cover IngeCAD's native PLOT/PUBLISH when Arquitectura is loaded.

    Both native commands call ``pdf_out.build_graphics_scene``.  Install the
    same narrowly-scoped XREF adapter around that render pass. It respects
    source non-plot layers with or without a CTB, leaving screen regen alone.
    Import lazily: headless tools do not have the Qt printing runtime.
    """
    try:
        from formats import pdf_out
        original = pdf_out.build_graphics_scene
        style_for = pdf_out.plot_style_for
    except (ImportError, AttributeError):
        return False
    if getattr(original, "_arquitectura_xref_print_ctb", False):
        return True

    def scene_with_xref_ctb(document, layout_name=None, ctb=None):
        try:
            table = style_for(document, layout_name, ctb)
        except Exception:
            table = None
        name = str(table.path) if table is not None and not getattr(table, "named", False) else ""
        restore = install_xref_ctb_patch(document, name)
        try:
            return original(document, layout_name, ctb)
        finally:
            restore()

    scene_with_xref_ctb._arquitectura_xref_print_ctb = True
    pdf_out.build_graphics_scene = scene_with_xref_ctb
    return True
