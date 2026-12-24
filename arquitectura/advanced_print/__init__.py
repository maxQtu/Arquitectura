"""Advanced printing integrated into Arquitectura.

Preserves the independent Imprimir v0.1.22 state keys for upgrades.
The printing panel is imported on demand so that an unavailable Qt GUI does
not prevent Arquitectura from registering its tools.
"""
from ..textos import _t

def open_print_plugin(ctx, *args, state=None):
    from .dialog import AdvancedPrintDialog, PICK_WINDOW

    host = ctx.host
    if getattr(host, "document", None) is None:
        ctx.echo(_t("No hay ningún dibujo abierto para imprimir."))
        return

    dlg = AdvancedPrintDialog(host)
    if state:
        dlg._apply_state(state)
    result = dlg.exec()
    if result != PICK_WINDOW:
        return

    # IMPORTANT: the modal dialog is now finished before PLOTWINDOW starts.
    # This lets the main canvas receive both mouse clicks.
    state = dlg.runtime_state()

    # PLOTWINDOW is a two-corner rectangle, not a drafting command. ORTHO
    # must not constrain its second corner. Disable it only for this pick and
    # restore the user's exact state afterwards.
    ortho_was_on = bool(getattr(host.tools, "ortho_on", False))
    if ortho_was_on:
        host.tools.ortho_on = False
        try:
            host._update_mode_buttons()
        except Exception:
            pass

    def restore_ortho():
        if ortho_was_on:
            host.tools.ortho_on = True
            try:
                host._update_mode_buttons()
            except Exception:
                pass

    def picked(rect):
        restore_ortho()
        host._plot_window_callback = None
        if rect is None:
            # Selection cancelled: reopen the plugin unchanged.
            open_print_plugin(ctx, state=state)
            return
        state["window"] = rect
        state["area"] = "window"
        open_print_plugin(ctx, state=state)

    host._deactivate_viewport()
    host._plot_window_callback = picked
    host.tools.start_tool("PLOTWINDOW")
    if host.tools.tool is None:
        restore_ortho()
        host._plot_window_callback = None
        open_print_plugin(ctx, state=state)

