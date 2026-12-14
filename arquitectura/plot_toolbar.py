# SPDX-License-Identifier: GPL-3.0-or-later
"""Route the standard toolbar's Plot action to Arquitectura printing."""


def install_plot_toolbar(host):
    from PySide6.QtWidgets import QToolBar, QWidget

    if not isinstance(host, QWidget):
        return
    toolbar=host.findChild(QToolBar,'standard_toolbar')
    if toolbar is None:
        return
    actions=[action for action in toolbar.actions()
             if action.toolTip().endswith(' (PLOT)')]
    if len(actions)!=1:
        return
    action=actions[0]
    if action.property('arquitectura_plot_toolbar'):
        return

    def plot(_checked=False):
        command='IMPRIMIRPLUS' if host.plugins.is_active('arquitectura') else 'PLOT'
        host._invoke_command(command)

    # IngeCAD connects this action directly to its native PLOT dispatcher.
    action.triggered.disconnect()
    action.triggered.connect(plot)
    action.setProperty('arquitectura_plot_toolbar',True)
