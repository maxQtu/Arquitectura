# Arquitectura 0.42.3

Versión de corrección sobre la 0.42.2, con un solo arreglo:

- Con IngeCAD 0.8.3 no se podía guardar con Arquitectura encendido: ni con Ctrl+S, ni con el botón, ni con QSAVE. La 0.8.3 guarda en segundo plano y el adaptador del plugin que hace la copia `.bak` antes de guardar no aceptaba ese aviso nuevo. Ahora lo acepta y lo reenvía, manteniendo la copia `.bak` previa.

Sin cambios de herramientas respecto a la 0.42.2. Actualizar el complemento exige reiniciar IngeCAD.
