# Arquitectura · 0.41.0

**Autor del complemento: Alfonso José Carrillo Sánchez**  
**IngeCAD:** 0.8.0 (contrato de complementos API 2).  
**Identificador:** `arquitectura`.

Extensión para delineación arquitectónica 2D con elementos inteligentes y documentación de proyectos. No requiere modificar el núcleo de IngeCAD ni instalar un visor 3D propio.

## Funciones principales

- Muros rectos y curvos, encuentros y carpinterías inteligentes; catálogos y edición de elementos.
- Pilares, forjados, cimentaciones, escaleras, rampas, cubiertas y barandillas.
- Estancias, cuadros de superficies y carpinterías, cotas, textos, líneas y círculos auxiliares, biblioteca de bloques e impresión.
- Gestión de niveles y referencias externas de plantas DXF; generación de alzados, secciones e isométricas 2D en un DXF independiente, con actualización expresa y copia de seguridad.
- Exportación IGZ de plantas por niveles y generación opcional de geometría 3D para IngeTrazo.
- Insertar PDF vectorial (`ARCHIMPORTPDF`, en Utilidades): líneas, polilíneas, círculos, rellenos y textos editables del PDF como bloque, respetando sus capas (OCG) como `ARQ-PDF-<capa>` o agrupando por color y grosor; detecta el formato de la página (A4, A3, A2, A1, A0, carta…, orientación y medidas en mm) y deja elegir la escala del plano antes de insertar (1:50, 1:100, 1:200, 1:20, 1:25 u otra), entrando ya en metros reales; también puede entrar en metros de papel y escalarse después por referencia (dos puntos y distancia real) o por factor. Un PDF escaneado, sin vectores, se ofrece como imagen de fondo (`PDFATTACH`). Los bloques del PDF no se recuperan como bloques —en el PDF ya vienen deshechos en líneas— y las imágenes y degradados no se importan. El lector de PDF es propio, solo con la librería estándar de Python: sin dependencias nuevas.

## Instalación

Cuando se apruebe su ficha oficial, podrá instalarse desde Herramientas > Gestionar extensiones (`PLUGINS`). Selecciona **Arquitectura**, instala y activa la extensión. El ZIP de la release contiene una única carpeta `arquitectura/`.

Para una instalación manual: cierra IngeCAD, conserva una copia del directorio anterior y de los dibujos, y extrae `arquitectura/` en el directorio de complementos del usuario. Activa el complemento al iniciar el programa. No coloques dos versiones con el mismo identificador. El administrador de extensiones no sobrescribe automáticamente una instalación manual; para migrar, con IngeCAD cerrado, guarda una copia fuera de la carpeta de complementos y retira la instalación manual antes de instalar desde el catálogo.

## Primeros pasos

1. Abre un DXF de prueba y usa `ARCHQUICK` para localizar comandos o `ARCHHELP` para consultar la ayuda.
2. Dibuja muros con `ARCHWALL` e inserta puertas y ventanas mediante los menús de Arquitectura.
3. Guarda las plantas. En el dibujo maestro, emplázalas con `ARCHPLACEFILE` (escribe el nombre o pulsa Intro para explorar) y define niveles con `ARCHLEVELMANAGER`.
4. Ejecuta `ARCHAUTOVIEWS` para generar alzados, secciones e isométricas en un archivo DXF independiente. `ARCHUPDATEVIEWS` actualiza explícitamente el archivo y conserva una copia de seguridad.
5. Ejecuta `ARCHEXPORTIGZ` para exportar las plantas de referencia y, opcionalmente, un modelo 3D ampliado para IngeTrazo.

Los textos de Arquitectura y la copia de bloques por doble clic permiten varias inserciones hasta Esc. `AUXCIRC` crea círculos auxiliares por centro y radio.

## Alcance y precauciones

- Las vistas automáticas y la generación IGZ se ejecutan bajo demanda. No se garantiza una velocidad concreta; depende del proyecto y del equipo.
- Las secciones generales conservan la masa gris de corte y la jerarquía gráfica; no incorporan composiciones multicapa de materiales.
- La actualización de vistas conserva anotaciones independientes, no las modificaciones directas sobre entidades generadas. Revisa las cotas y anotaciones después de regenerar; sus referencias no se reasocian automáticamente.
- El modelo 3D ampliado es experimental: carpinterías simplificadas y uniones complejas pendientes. Revisa los avisos sobre referencias externas ausentes y la geometría resultante.
- Trabaja primero con copias. DXF es el formato recomendado; DWG depende del conversor y de la compatibilidad de datos inteligentes. La generación de dibujos no sustituye la comprobación técnica o normativa del proyecto.

## Licencias y colaboración

Código principal: GPL-3.0-or-later; véase `LICENSE`. La biblioteca incluida `_straight_skeleton` conserva su licencia BSD-3-Clause y sus avisos originales (`_straight_skeleton/LICENSE` y `_straight_skeleton/NOTICE.md`). Consulta los avisos de cada componente y respeta los derechos de terceros.

Repositorio público: https://github.com/maxQtu/Arquitectura  
Incidencias: https://github.com/maxQtu/Arquitectura/issues
