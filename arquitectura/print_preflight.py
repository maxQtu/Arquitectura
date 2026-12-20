# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive print safety, separate from project coordination UI."""
from .textos import _t
LEGACY_RECORDS = (
    'INGECAD_ARCH_AUTO_ELEVATIONS_V1', 'INGECAD_ARCH_FACADES_V1',
    'INGECAD_ARCH_PROJECT_MEMBER_V1', 'INGECAD_ARCH_PROJECT_FILES_V1',
    'INGECAD_ARCH_PROJECT_LEVELS_V1', 'INGECAD_ARCH_LEVEL_SETUP_V1',
    'INGECAD_ARCH_PLANT_REFERENCES_V1', 'INGECAD_ARCH_COORDINATION_V1',
    'INGECAD_ARCH_COORD_DOCUMENT_V1',
)
SCHEDULE_APPID = 'INGECAD_ARQ_CARPENTRY_MEMORY'


def confirm_print(window,parent):
    """2D transition: warn at output, never regenerate or save project DXFs."""
    manager=getattr(window,'plugins',None)
    if manager is not None and not manager.is_active('arquitectura'):return True
    document=getattr(window,'document',None)
    if document is None:return True
    root=document.doc.rootdict
    # Stable on-disk keys only: ordinary printing needs no project geometry.
    legacy=any(key in root for key in LEGACY_RECORDS)
    if not legacy and SCHEDULE_APPID not in document.doc.appids:return True
    from PySide6.QtWidgets import QMessageBox
    text=('La actualización automática de proyectos y memorias está desactivada en Arquitectura 2D.\n\n'
          'Comprueba que los planos, referencias y memorias existentes están actualizados. '
          'La impresión no regenerará vistas ni guardará otros archivos DXF.\n\n¿Imprimir igualmente?')
    return QMessageBox.question(parent,_t('Revisión antes de imprimir'),_t(text),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes


def install_print_preflight():
    """Wrap only interactive native PLOT/PUBLISH output actions, once.

    No modification to core files or render calls. Warnings only on
    actual output actions, never preview. Imprimir+ calls confirm_print directly.
    """
    from functools import wraps
    try:
        from views.print_dialog import PrintDialog
        from views.publish_dialog import PublishDialog
    except ImportError:return False
    for cls,names in ((PrintDialog,('_to_pdf','_to_printer')),(PublishDialog,('_publish',))):
        for name in names:
            original=getattr(cls,name,None)
            if original is None or getattr(original,'_arch_coord_preflight',False):continue
            def wrap(fn,output):
                @wraps(fn)
                def checked(self,*a,**kw):
                    if output=='_publish':
                        from views import publish_dialog
                        selection=getattr(publish_dialog,'publish_selection',None)
                        if selection is not None and not selection(self):return fn(self,*a,**kw)
                    if confirm_print(self.window,self):return fn(self,*a,**kw)
                checked._arch_coord_preflight=True
                return checked
            setattr(cls,name,wrap(original,name))
    return True

