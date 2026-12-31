# Arquitectura · 0.41.1-dev.149

**Asistente de IA de IngeCAD**: Arquitectura le da herramientas propias (`ai_tools`, contrato nivel 3), para que el asistente de Opciones > Asistente de IA —y cualquier cliente MCP— conozca el proyecto en vez de adivinarlo de las líneas: `arquitectura_project_info` (niveles con cotas y conteos de muros, huecos, pilares y estancias), `arquitectura_list_rooms` (estancias con nivel y superficie), `arquitectura_list_walls` (muros con nivel, longitud, espesor y extremos) y `arquitectura_create_wall` (crea un muro inteligente recto por su eje, con espesor, altura de tabique y nivel opcionales; se deshace con una sola U y sale en vistas automáticas e IngeTrazo). Coordenadas y espesor van en unidades del dibujo; longitudes, alturas y superficies se devuelven en metros. En un IngeCAD antiguo sin `ai_tools` el complemento se activa como antes, sin esas herramientas.

**Ctrl+doble clic en un muro inteligente** abre sus propiedades (espesor, altura de tabique si la tiene, capa, color, tipo y grosor de línea) y aplica el cambio como un paso deshacible, regenerando encuentros y carpinterías alojadas; el doble clic normal sigue dibujando un muro continuo con su grosor. En la misma ventanita se definen las **capas internas (hojas)** del muro: lista editable con nombre, espesor, material y color ACI de cada hoja, de una cara a la otra (en muro recto, desde la cara derecha mirando en el sentido del eje; en curvo, desde la cara exterior). Las hojas deben sumar el ancho total —si no cuadran, avisa y no aplica— o definirlo con el botón **Ancho total = suma de capas**. Quedan guardadas en los datos del muro (los planos antiguos sin hojas abren igual) y en planta se dibujan las líneas interiores entre hojas, paralelas a las caras, recortadas en los huecos y con el color de la hoja siguiente; están pensadas para sacar después detalles constructivos automáticos a partir de nombre, espesor, material y color de cada hoja. Al cambiar el ancho en esa ventanita se elige con tres botones qué cara queda fija —**Izquierda**, **Centro** o **Derecha**, según el sentido del eje (en muro curvo, izquierda es la cara interior y derecha la exterior)— y mientras la ventanita está abierta se ve en el muro una **línea guía** discontinua en color 9 sobre la cara fija, con marcas **I**/**D** y flecha del sentido; al cerrar desaparece sin dejar entidades.

Nueva herramienta **Techos** junto a **Cubierta** (`ARCHCEILINGCATALOG`, alias `TECHOS`): falso techo **fijo** (verde, a 5 cm del techo del nivel; en cocina 2,30 m), **desmontable** (amarillo claro, 2,30 m) y **de exterior** (marrón, 2,30 m), con altura editable por techo con doble clic y contorno editable con **Ctrl+doble clic** (mover, añadir y quitar vértices sin rehacerlo; si estaba ligado a la estancia queda como contorno propio). Se dibuja clicando dentro de la habitación (detecta el recinto entre muros aunque no haya estancia creada; si la hay, queda ligado a ella), por rectángulo o por polilínea. En planta, contorno discontinuo color 9 y relleno en capa por tipo que se enciende al crear el techo para ver el sombreado y texto mini color 8 en el centro con la altura libre sobre el suelo inferior (`h=2.30`, `h=2.65`…) y debajo la superficie neta de ese techo con el mismo formato, que se actualizan al editar tipo, altura o contorno; la escalera no se descuenta; sí se descuentan los pilares que caigan dentro (rectangulares y circulares, también pegados al borde), del relleno y de la superficie; en secciones, alzados y perspectivas no se dibuja (se dibuja a mano en sección); en IngeTrazo sale como placa. La **memoria de carpintería generada en el propio plano maestro** incluye ahora las **plantas reducidas** a escala 0,4 con sus códigos y rótulos, igual que la generada en un plano aparte; los códigos van solo dentro de las reducidas, nunca sobre las plantas emplazadas, las reducidas no se montan entre sí y llevan marco propio para poder seleccionarlas y borrarlas también sin carpinterías (cubierta); una reducida huérfana de una memoria ya borrada se limpia sola al abrir el dibujo; al actualizarla se regeneran sin duplicar, conservando su posición si se movieron y lo dibujado a mano. El nombre de cada planta en la **tabla resumen** y en el rótulo de la reducida es editable con **doble clic** en la tabla o en el rótulo (P. baja, P. Primera, Sótano…), queda guardado en el maestro y sobrevive a actualizar y reabrir; por defecto sale el nombre del nivel. En **Vistas automáticas 2D**, junto a **Vistas en dibujos aparte**, el botón **Vistas en este dibujo** (`ARCHGENERATEINMASTER`, alias `ARQGENERAR`) dibuja alzados, secciones e isométricas en el propio plano maestro, sin DXF aparte; al repetirlo actualiza las vistas en su sitio sin duplicar y conserva lo dibujado a mano; reconoce los cortes ya generados antes para DXF (guardados en el maestro y en los DXF de vistas de la misma carpeta) y los ofrece como punto de partida, pudiendo añadir, quitar o corregir cortes en el diálogo antes de generar. Al **abrir el plano maestro**, si las plantas cambiaron desde la última generación, sale la misma ventanita de aviso que en una vista (**Aceptar** / **Ahora no**) para actualizar las vistas/secciones y la memoria de carpintería generadas en el propio maestro, con barra de progreso; sin cambios abre en silencio. Lo generado o regenerado en el maestro se puede **seleccionar y mover nada más generarlo**, sin cerrar y reabrir el dibujo, y la generación es un paso deshacible con **U**. La comprobación usa la huella del contenido de las plantas, así que re-guardar una planta sin cambios no avisa. **Cuadro superficies de falsos techos** (`ARCHCEILINGTABLE`, alias `CUADROTECHOS`), en Mediciones y cuadros, se dibuja como bloque con recuadro, título en dos líneas en azul, pastilla de color por tipo y total, suma por planta y tipo con subtotales y total general si hay varias plantas, y se actualiza solo conservando su posición; los cuadros antiguos en texto se convierten al nuevo formato en el mismo sitio.

Al abrir un plano que no es de Arquitectura, el complemento no le añade capas ni lo marca como modificado; las capas iniciales y la escala 1:50 solo se aplican en dibujos que ya son de Arquitectura.

Al seleccionar una **carpintería** (puerta o ventana) en planta ya no aparecen los tres puntos verdes de agarre del muro anfitrión (inicio, centro y fin); esos agarres solo salen al seleccionar el muro directamente.

En **Protecciones y vallados** hay una pestaña nueva, **Pasamanos**, con un primer tipo: **Pasamanos de pared** (`ARCHHANDRAIL`). Se dibuja por puntos sobre la pared (tramos rectos, con quiebros) y el eje del perfil queda separado de ella la distancia indicada (5 cm por defecto al eje, editable; quedan 3 cm libres), a la izquierda del sentido de dibujo; **Tab** cambia de lado y también se puede voltear al editar con doble clic. Altura editable (1,00 m por defecto) y anclajes simples —trazo corto bajo el perfil y vuelta a la pared, sin placa ni línea central— en extremos, a 5 cm antes de cada quiebro en cada tramo y repartidos sin pasar de la separación indicada (1,5 m por defecto). En planta se dibuja el perfil cuadrado de 4×4 cm con su ancho real, quiebros a inglete y los anclajes hasta la pared; en alzados, secciones e isométricas, el perfil cuadrado con extremos rectos e intersecciones a inglete, sin arcos ni círculos y sin que asome el pasamanos de la otra cara del muro. Junto a una rampa recta o un tramo recto de escalera sigue su pendiente a la altura indicada; en pared normal va horizontal. En IngeTrazo sale como perfil cuadrado y anclajes metálicos, y en la memoria/plano de carpintería entra como PM por longitud real (inclinada cuando sigue pendiente).

El **aspecto lo manda IngeCAD** (temas de la 0.8.2): de **Interfaz** se retiran el tema claro/oscuro propio, el tamaño de iconos y el estilo de iconos monocromo/color, con sus comandos `ARCHTHEMELIGHT/ARCHTHEMEDARK`, `ARCHICONSORIGINAL/ARCHICONSMONO` y `ARCHICONS18/24/32`. Un tema claro o unos iconos monocromos guardados por una versión anterior ya no se aplican. Las configuraciones de barras exportadas antes se siguen importando, ignorando el tamaño y el estilo que llevaran guardados.

Nueva barra de iconos **Consulta** con **Medida**, **Longitud**, **Medidas acumuladas** y **Área incluida** (antes repartidas entre Utilidades y Estancias). La herramienta **Objeto** pasa a llamarse **Librería** (menú, barra de catálogos y título del panel), e **Impresión avanzada** se mueve de la barra **Archivos y bloques** a **Utilidades**.

> **Trabaja en DXF.** Se recomienda trabajar y guardar en **DXF**: es un formato abierto y es el que usa el plano maestro para exportar los alzados y las secciones automáticas. Deja el **DWG** solo para cuando te lo pidan; por eso «Guardar como» propone DXF por defecto. Al usar Arquitectura por primera vez verás este aviso una sola vez.

En **secciones**, la cubierta cortada lleva **textos con llamada escalables**: con **forjado plano** se nombran **TEJA CERAMICA PTE=…%**, **BARDO CERAMICO**, **TABIQUE PALOMERO** y **AISLAMIENTO TERMICO**, cada uno con su llamada a su capa; con **forjado inclinado** (o mixto) solo la **teja cerámica con su pendiente**. Las llamadas se colocan en el **faldón del otro lado** (el que baja hacia la derecha de la hoja), en orden de arriba abajo **teja, bardo, tabique palomero y aislamiento**, escalonadas hacia fuera, para que los recuadros no invadan el dibujo ni las llamadas se crucen entre ellas. El texto y su recuadro siguen la escala de anotación del dibujo, también tras regenerar las vistas. Además, el **remate de teja** de la cubierta en proyección cierra en las esquinas del alero, y la **valla de simple torsión seccionada** conserva las líneas verticales de los postes junto a la malla.

En la exportación a IngeTrazo, una cubierta apoyada sobre **forjado plano** incluye ahora también ese forjado horizontal de apoyo (con su tipo de borde por tramo: escalonado, retorno, chaflán o goterón), en vez de mostrar solo los faldones; y en una cubierta con **forjado inclinado**, el **tipo de borde** elegido (escalonado o retorno horizontal) se exporta con su remate real. Con forjado plano, los muros y pilares se recortan a la cota del forjado plano y no suben hasta los faldones.

En escaleras de varios tramos, la ventanita de edición permite dar un **ancho distinto a cada tramo** («Ancho tramo 1», «Ancho tramo 2»…), manteniendo la misma huella, contrahuella y número de peldaños; el ancho extra crece **desde la cara interior hacia el exterior**, ampliando el hueco de la escalera sin estrechar el ojo; el descansillo se adapta al tramo más ancho y planta, alzados, secciones, isométricas, barandillas e IngeTrazo usan el ancho de cada tramo, y la **línea de recorrido y la flecha quedan centradas** en el ancho real de cada tramo en todas las variantes de planta (Completa, Inicio, Intermedio y Llegada). Sin tocarlos, todos siguen con el ancho general.

La herramienta **Interfaz** y sus botones (gestor de iconos, alias y atajos) llevan icono, como el resto de entradas del menú. **Cuadro superficies en parcela** (`ARCHPARCELAREATABLE`, alias `CUADROPARCELA`), en **Mediciones y cuadros**, pregunta con ventanitas cuántas calificaciones tiene la parcela y, por cada una, su nombre y su polilínea; después cesión a ayuntamiento sí/no, ocupación de la vivienda (ventanita y una o varias polilíneas, que se suman) y tratamiento de parcela sí/no (acceso peatonal, acceso de vehículos, terrazas y piscina). El título «CUADRO DE SUPERFICIES EN PARCELA» va más grande que el resto, en proporción fija. El texto sigue la escala de anotación del dibujo y el cuadro se actualiza solo si cambian las polilíneas. Monta el cuadro con la superficie de cada calificación, la ocupación, la superficie descontada la ocupada y la destinada a huerta sobre la primera calificación (huerta = descontada − accesos, con su porcentaje), el total de tratamiento, la cesión si la hay y la parcela neta como suma de calificaciones.

En la exportación a IngeTrazo, las **escaleras** llevan la **huella y la contrahuella** con la misma textura de **pavimento cerámico** del suelo (también la superficie de las rampas y los descansillos); costados e intradós quedan sin textura y la escalera de caracol sigue con peldaños de madera.

En la exportación a IngeTrazo, la cara superior de los **forjados planos** lleva textura de **pavimento cerámico** beige (baldosas de 60 cm con junta fina) y los **faldones de cubierta** textura de **tejas** curvas; cantos e intradós quedan sin textura.

En la exportación a IngeTrazo, la escalera de caracol lleva el **vástago central metálico** y los **peldaños de madera de roble**; las **hojas de las puertas** también van en madera de roble (los marcos siguen metálicos).

En la exportación a IngeTrazo, las capas se organizan en **carpetas por nivel** (Nivel 0, Nivel 1, …, Cubierta), con las capas de muros, pilares, escaleras y demás familias de cada nivel dentro de su carpeta; la cubierta va en su carpeta con la capa Cubierta.

La ventana de «IGZ exportado» lleva un botón **Abrir en IngeTrazo** que abre el archivo recién exportado (busca IngeTrazo en las rutas habituales y en la asociación de .igz; si no lo encuentra, avisa).

En la exportación a IngeTrazo, los muros de altura de nivel y los pilares se prolongan hasta la **cara inferior del forjado inclinado** de cubierta, sin hueco bajo los faldones (como ya hacían alzados, secciones e isométricas).

La exportación a IngeTrazo (modelo 3D ampliado) genera ahora las **barandillas y vallados en 3D**: barrotes con postes y pasamanos, cristal translúcido, peto con albardilla, listones y simple torsión con postes y la malla como textura PNG transparente dentro del IGZ.

Los vallados (peto y simple torsión) se dibujan en la capa **ARQ-VALLADOS** (color 8) y el simple torsión se representa como malla también en secciones e isométricas. Al indicar la línea de corte de sección, el lado de mirada se elige moviendo el ratón y haciendo clic. Las capas ARQ-PROYECCIONES-1 y -2 ya no se crean solas al abrir un dibujo (las que ya estén en un plano se quedan como están). La persiana se dibuja en secciones, la memoria de carpintería acota el ancho de cada hoja de puerta, y en la escalera de caracol se puede editar el radio del vástago central, que sube 1 m sobre la cota de llegada (o la altura de la barandilla si está activada).

La herramienta **Protecciones y vallados** tiene una pestaña nueva, **Pasamanos**, con un pasamanos pegado a la pared (`ARCHHANDRAIL`): se dibuja por puntos sobre la pared, el eje queda separado de ella la distancia indicada (5 cm por defecto al eje, a la izquierda del sentido de dibujo; **Tab** cambia de lado) y lleva anclajes simples a la pared cada 1,5 m como máximo, en extremos y a 5 cm antes de cada quiebro. Altura por defecto 1,00 m, editable con doble clic junto a distancia y separación. En planta se ve el perfil cuadrado de 4×4 cm con los anclajes; en alzados, secciones e isométricas, el perfil cuadrado con extremos rectos e ingletes en los quiebros; en IngeTrazo, perfil y anclajes metálicos; y en la memoria de carpintería entra como PM por longitud. Junto a rampa recta o tramo recto de escalera sigue la pendiente; en pared normal va horizontal.

La herramienta **Protecciones y vallados** reúne dos pestañas: **Barandilla** (barrotes, cristal y listones separadores) y **Vallado** (peto y el nuevo **simple torsión**). El simple torsión se dibuja y edita en planta como una barandilla de barrotes; en alzados y secciones se representa como malla romboidal entre postes, con poste al principio, al final y en cada quiebro, y tramos de 2 m como máximo repartidos a partes iguales. Altura por defecto: 2 m.

**Robustez:** la escritura de la escena de muros es transaccional (si algo falla, el dibujo queda como estaba), antes de guardar se deja una copia `.bak` del archivo anterior, y al desactivar el plugin los comandos inteligentes, el STRETCH de muros y el Guardar como vuelven al comportamiento nativo de IngeCAD. **Guardar como** propone **DXF** por defecto (DWG sigue en la lista de formatos).

Al insertar un **pilar rectangular**, pulsa **Tab** para girarlo 45° cada vez, igual que con los bloques de biblioteca; **Mayús+Tab** aplica simetría y **Ctrl+clic** sigue girando 90°. El giro elegido se mantiene para los siguientes pilares hasta salir del comando.

En **Carpinterías**, selecciona el tipo por nombre y pulsa **Bloque de alzado…** para elegir su DXF de alzado. Dos tipos con el mismo modelo base pueden usar bloques distintos. Actualiza la memoria para aplicar el cambio. El DXF del alzado admite líneas y polilíneas rectas en el plano XY, también dentro de bloques del propio archivo.

Los tipos de puerta y ventana insertados desde el catálogo guardan su nombre en el plano. La memoria asigna códigos separados a nombres distintos aunque compartan el modelo y las medidas. Para una carpintería inteligente ya insertada, haz doble clic y rellena **Nombre en la memoria**. Guarda el plano de origen y actualiza la memoria desde el maestro.

En el **Catálogo de ventanas…**, la casilla de persiana está debajo de la lista, junto a **Dintel**. Usa **Modificar** para guardarla como opción del tipo. Al hacer doble clic en una ventana de un muro inteligente, aparece debajo de **Profundidad de marco**. Guarda la planta antes de actualizar la memoria. El cajón dibujado mide 25 cm de alto, ocupa todo el ancho de la ventana y lleva el rótulo centrado. Para copiar una carpintería existente, usa **Copiar carpintería inteligente**.

En **Sección automática**, **Vistas en dibujos aparte** y **Vistas en este dibujo**, pulsa **Añadir corte en planta** para volver temporalmente al dibujo. Elige la planta, marca los dos extremos del corte e indica el sentido de mirada. La ventana se abre de nuevo con todos los cortes.

El DXF de secciones incluye debajo de las vistas un bloque por cada planta elegida, con las trazas de todos sus cortes, flechas de mirada y rótulos al doble de altura antes de aplicar la escala 0,4. El bloque de planta se puede seleccionar y mover en el DXF generado.

Versión para IngeCAD 0.8.0.

Instala manualmente la carpeta `arquitectura/` con IngeCAD 0.8.0 cerrado. Si ya tienes Arquitectura instalada, guarda primero una copia de su carpeta fuera del directorio de complementos. Ambas versiones usan el identificador `arquitectura`. Si desactivas o actualizas Arquitectura, reinicia IngeCAD: la API de plugins no permite desinstalar todos los parches en caliente.

Sobre copias de planos de prueba, ejecuta `ARCHAUTOVIEWS` en el dibujo maestro y genera el DXF de vistas con un nombre nuevo, sin sobrescribir el original.

Las trazas de los cortes aparecen en el maestro con flechas y rótulos. Guarda el maestro para conservarlas. En el DXF de vistas, selecciona el recuadro de escalera y usa MOVE para desplazarlo junto con su texto. Al regenerar las vistas se conserva su posición. Los alzados e isométricas automáticos recortan la geometría por debajo de 0,00 m.

Actualiza la memoria desde su título para convertir su tabla resumen en un bloque. Puedes moverlo por separado con MOVE. Las siguientes actualizaciones conservarán su ubicación y recalcularán las mediciones. Las vistas automáticas representan las barandillas y los pasamanos visibles en capas propias según los accesorios configurados en planta.

En **Cubierta por aleros seleccionados**, el campo **Tipo de forjado** permite elegir entre plano e inclinado al crear una cubierta o al editarla con doble clic. Para el inclinado, indica el espesor vertical en metros.

`ARCHAUTOVIEWS` pregunta si deseas incluir secciones. Para cada sección, elige la planta, marca dos puntos en el maestro e indica el sentido de mirada. Puedes marcar otro corte o pasar a generar. La ventana de progreso indica cada vista y el guardado del DXF. Las actualizaciones usan los cortes guardados.

En las opciones de cubierta, **Representación de tejas** ofrece sin tejas, rayado y sombreado con patrón. El patrón vectorial sigue los faldones y se recorta en el perímetro y los huecos.

En **Modificar rampa** (tramo recto), **Adaptar a polilínea cerrada** recorta o ensancha el contorno de la rampa a la forma dibujada —por ejemplo, un retranqueo donde cambia el ancho— conservando pendiente, recorrido y cotas; planta, vistas automáticas, barandillas, pasamanos e IngeTrazo siguen ese contorno. **Quitar adaptación** vuelve a la rampa rectangular. Las barandillas y pasamanos van siempre por los laterales, paralelos a la dirección de la rampa siguiendo el retranqueo, sin cruzar el inicio ni la llegada.

Las escaleras entre niveles y las rampas vinculadas usan la cota de desembarco del Gestor de niveles al generar o actualizar vistas. Guarda el maestro después de editar sus niveles. Si faltan dibujos por guardar, los comandos muestran un aviso en una ventana.

Después de actualizar una memoria de carpintería con esta versión, los códigos en planta quedan asociados a sus elementos. Puedes moverlos con MOVE. Las siguientes actualizaciones conservan su posición si el elemento sigue igual.

Al seleccionar un trazo de una puerta o ventana de un muro inteligente, se resalta toda esa carpintería. Con `MOVE` puedes desplazarla a lo largo del muro como un solo elemento.

Las pestañas Puerta y Ventana del catálogo muestran los tipos por nombre en orden alfabético, incluidos los modelos nuevos y personalizados.

En **Memoria de Carpintería**, selecciona las plantas y pulsa **Generar DXF con plantas…**. El archivo nuevo contiene la memoria y un bloque editable por planta a escala 0,4, con sus códigos. Si eliges una memoria existente, se reutilizan sus códigos. El maestro y sus referencias se conservan.

En el DXF de memoria con plantas, los códigos salen en rojo y al doble de altura. El exportador busca un hueco libre junto a cada carpintería. Si falta espacio, coloca el código en el margen con una línea de llamada.

**Autor del complemento: Alfonso José Carrillo Sánchez**  
**IngeCAD:** 0.8.0 (contrato de complementos API 2).  
**Identificador:** `arquitectura`.

Extensión para delineación arquitectónica 2D con elementos inteligentes y documentación de proyectos. No requiere modificar el núcleo de IngeCAD ni instalar un visor 3D propio.

## Funciones principales

- Muros rectos y curvos, encuentros y carpinterías inteligentes; catálogos y edición de elementos.
- Pilares, forjados, cimentaciones, escaleras, rampas, cubiertas y barandillas.
- Falsos techos (`ARCHCEILINGCATALOG`, junto a Cubierta): fijo, desmontable y de exterior, por clic en estancia (ligado a ella), rectángulo o polilínea; contorno discontinuo color 9 y relleno en capa por tipo que se enciende al crearlo. Altura libre editable con doble clic (desmontable/exterior/cocina 2,30 m; fijo a 5 cm del techo del nivel). No salen en secciones, alzados ni perspectivas; salen en IGZ como placa y en el cuadro de superficies de falsos techos (`ARCHCEILINGTABLE`, en Mediciones y cuadros), por planta y tipo con totales.
- Estancias, cuadros de superficies y carpinterías, cotas, textos, líneas y círculos auxiliares, biblioteca de bloques e impresión.
- Gestión de niveles y referencias externas de plantas DXF; generación de alzados, secciones e isométricas 2D en un DXF independiente, con actualización expresa y copia de seguridad.
- Exportación IGZ de plantas por niveles y generación opcional de geometría 3D para IngeTrazo.

## Instalación

Cuando se apruebe su ficha oficial, podrá instalarse desde Herramientas > Gestionar extensiones (`PLUGINS`). Selecciona **Arquitectura**, instala y activa la extensión. El ZIP contiene una única carpeta `arquitectura/`.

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
- Trabaja primero con copias y en DXF, el formato abierto recomendado: el plano maestro exporta alzados y secciones automáticas en DXF. DWG, solo cuando te lo pidan; depende del conversor y de la compatibilidad de datos inteligentes. La generación de dibujos no sustituye la comprobación técnica o normativa del proyecto.

## Licencias y colaboración

Código principal: GPL-3.0-or-later; véase `LICENSE`. La biblioteca incluida `_straight_skeleton` conserva su licencia BSD-3-Clause y sus avisos originales (`_straight_skeleton/LICENSE` y `_straight_skeleton/NOTICE.md`). Consulta los avisos de cada componente y respeta los derechos de terceros.

Repositorio público: https://github.com/maxQtu/Arquitectura  
Incidencias: https://github.com/maxQtu/Arquitectura/issues

**Insertar PDF vectorial** (Utilidades, `ARCHIMPORTPDF`): líneas, rellenos y textos editables como bloque —o descompuestos en entidades sueltas marcando la casilla—, con miniaturas y barra de progreso para elegir página, formato detectado y escala antes de insertar; el fondo de página no entra como trama y las masas de color entran con su color exacto, no en gris. El botón de imprimir de IngeCAD sigue siendo PLOT; Imprimir+ tiene su propio botón, menú y alias `IP`.

**Impresión en coordenadas UTM:** Imprimir+ y la publicación de formatos desplazan la escena a un origen local antes de generar el PDF, para que textos, bloques y líneas no salgan retorcidos por pérdida de precisión con coordenadas grandes. **PASTEORIG** (o ARCHPASTEORIG) pega el portapapeles en su ubicación original, sin pedir punto de inserción, conservando los muros inteligentes.
