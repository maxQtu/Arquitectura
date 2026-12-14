# Arquitectura 0.41.0

Primera versión pública de Arquitectura para IngeCAD. La incorporación al catálogo oficial requiere la aceptación de su ficha.

**Autor:** Alfonso José Carrillo Sánchez  
**Compatibilidad comprobada:** IngeCAD 0.8.0, API 2 (Linux). La validación final de Windows y DWG no se ha repetido en este paquete.  
**Licencia principal:** GPL-3.0-or-later; biblioteca straight skeleton BSD-3-Clause con sus avisos.

## Funcionalidades

- Delineación arquitectónica: muros y carpinterías inteligentes, pilares, forjados, cimentaciones, escaleras, rampas, cubiertas y barandillas.
- Estancias y superficies, cotas, textos, líneas y círculos auxiliares, biblioteca de bloques e impresión.
- Gestión de niveles y referencias externas, emplazamiento de archivos por nombre o explorador.
- Alzados, secciones e isométricas 2D bajo demanda, jerarquía gráfica y actualización con respaldo y conservación de anotaciones independientes.
- Exportación IGZ de plantas y, opcionalmente, un modelo 3D ampliado experimental a IngeTrazo.

## Identidad gráfica

- Colección renovada de 167 símbolos vectoriales con 165 variantes monocromas, diseñada a partir de las funciones del complemento. Compatible con temas claro y oscuro y tamaños de 18, 24 y 32 px.

## Instalación

Adjunto instalable: `Arquitectura_0.41.0.zip`. Contiene la carpeta `arquitectura/`. Una vez aprobada la ficha oficial, estará disponible desde el administrador de extensiones de IngeCAD (`PLUGINS`). No instalar encima de una copia manual sin hacer respaldo previo.

Consultar el README del código. Probar primero sobre copias de dibujos. Se recomienda DXF; DWG depende del conversor y no se ha repetido su validación para esta candidata. El exportador 3D ampliado conserva sus limitaciones experimentales. Las secciones generales no incluyen materiales multicapa.

## Código fuente de los iconos

La herramienta reproducible `tools/GENERAR_ICONOS.py` y el índice de símbolos se incluyen en el repositorio de código fuente, no en el instalador.
