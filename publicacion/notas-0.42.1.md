# Arquitectura 0.42.1

Plugin de arquitectura 2D para IngeCAD, por Alfonso J. Carrillo Sánchez. Probado con IngeCAD 0.8.2.

Versión de corrección sobre la 0.42.0, con dos fallos detectados al probarla en IngeCAD 0.8.2:

- **Error `QMenu iconSize`**: al abrir un dibujo salía en la línea de comandos `AttributeError: 'PySide6.QtWidgets.QMenu' object has no attribute 'iconSize'`. Los iconos de los menús desplegables usan ahora el tamaño de su barra, que manda IngeCAD.
- **Aviso de vistas sin cambios**: al abrir un plano de alzados, secciones o perspectivas automáticas avisaba de cambios en las plantas aunque no los hubiera, porque comparaba tamaño y fecha de los archivos y re-guardar sin tocar nada cambiaba la fecha. Ahora la receta guarda una huella del contenido (geometría, escena y capas), ignorando fechas, handles, vista/zoom y miniatura: re-guardar sin cambios ya no avisa y un cambio real sí. Los planos de vistas generados con versiones anteriores avisarán una última vez; al actualizar y guardar, la receta queda con huella.

> **Trabaja en DXF.** Se recomienda trabajar y guardar en DXF, el formato abierto que usa el plano maestro para exportar alzados y secciones automáticas. Deja el DWG solo para cuando te lo pidan; «Guardar como» propone DXF por defecto y la primera vez verás un aviso.

## Vídeos

Serie de demostración: https://www.youtube.com/playlist?list=PLPAu0JmgyBvg
