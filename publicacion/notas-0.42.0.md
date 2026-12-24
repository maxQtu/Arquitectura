# Arquitectura 0.42.0

Plugin de arquitectura 2D para IngeCAD, por Alfonso J. Carrillo Sánchez. Probado con IngeCAD 0.8.2.

Versión acumulativa desde la 0.41.1, afinada con el trabajo diario en despacho y probada con planos reales. Incluye la revisión a fondo de Marco Sumari y sus parches.

> **Trabaja en DXF.** Se recomienda trabajar y guardar en DXF, el formato abierto que usa el plano maestro para exportar alzados y secciones automáticas. Deja el DWG solo para cuando te lo pidan; «Guardar como» propone DXF por defecto y la primera vez verás un aviso.

## Novedades

- **Aspecto de IngeCAD**: Arquitectura sigue los temas nuevos de IngeCAD 0.8.2; iconos visibles en tema claro y «Ajustar a papel» sin cortar en Imprimir. De Interfaz se retiran tema claro/oscuro propio, tamaño y estilo de iconos: manda IngeCAD.
- **Convivencia y robustez** (parches de Marco): abrir un plano ajeno no lo modifica, los muros no se pierden al guardar DWG con caracteres especiales, Ctrl+X, pegar, RECORTAR, ALARGAR y LONGITUD conviven con el plugin, F4/F5 vuelven a IngeCAD, selección por captura mucho más rápida en planos con muchos bloques e interfaz en inglés.
- **Impresión UTM**: Imprimir+ ya no retuerce textos, bloques ni líneas en coordenadas UTM. Nuevo **PASTEORIG**: pega en la ubicación original sin pedir punto, conservando muros inteligentes.
- **Doble clic**: en pilares copia con sus características y Ctrl+doble clic edita sus dimensiones (cruz en color 9); en un bloque genérico, Ctrl+doble clic abre el editor de bloques.
- **Vistas y memoria**: se puede añadir una sección, alzado o isométrica nueva a un DXF ya generado sin perder las existentes ni lo añadido a mano; barra de progreso al actualizar vistas y memoria de carpintería.
- **Exportación a IngeTrazo**: barandillas y vallados en 3D (barrotes, cristal, peto, listones y simple torsión con malla como textura), barandillas de escalera, rampa y caracol, muros y pilares hasta el intradós inclinado y recortados a la cota del forjado plano, remates de borde de cubierta, botón «Abrir en IngeTrazo», capas en carpetas por nivel, barra de progreso y materiales: metal, hormigón en pilares redondos, roble en listones, peldaños y hojas de puerta, pavimento cerámico en forjados planos, escaleras y rampas, y tejas en cubierta. La línea de intersección entre muros sale en perspectivas e IngeTrazo.
- **Cuadro de superficies en parcela**: calificaciones, cesión, ocupación, tratamiento con acceso peatonal, vehículos, terrazas, piscina y acera perimetral; texto adaptable a escala y actualización automática al cambiar las polilíneas.
- **Escaleras**: ancho diferente por tramo manteniendo la misma huella, creciendo hacia el exterior, con línea de recorrido y flecha centradas.
- **Secciones**: chaflán de forjado plano bien cortado y en proyección, listones separadores, remate de teja, línea de la valla de simple torsión seccionada y llamadas escalables de cubierta (teja cerámica con pendiente y, en forjado plano, bardo cerámico, tabique palomero y aislamiento térmico) sin invadir el dibujo ni cruzarse.
- **Barras**: nueva barra **Consulta** con Medida, Longitud, Medidas acumuladas y Área incluida; Objeto pasa a llamarse **Librería** e Impresión avanzada se mueve a Utilidades. Iconos en Interfaz y en las entradas de menú que quedaban sin icono.

## Vídeos

Serie de demostración: https://www.youtube.com/playlist?list=PLPAu0JmgyBvg
