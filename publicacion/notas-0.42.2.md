# Arquitectura 0.42.2

Versión de corrección sobre la 0.42.1, con los dos puntos señalados por Marco Sumari al probarla en IngeCAD:

- El paquete se genera desde el árbol del repositorio, archivo a archivo: la 0.42.1 salió de un árbol local anterior y le faltaban la interfaz en inglés (`i18n/en`), `lugares.py` y el arreglo de los muros al guardar en DWG con caracteres como Ω. Un test nuevo compara el ZIP con el repositorio para que no vuelva a pasar.
- Al abrir un plano que no es de Arquitectura ya no se añaden las capas iniciales ni queda marcado como modificado; solo se crean en planos que ya llevan trabajo de Arquitectura.

Sin cambios de herramientas respecto a la 0.42.1. Actualizar el complemento exige reiniciar IngeCAD.
