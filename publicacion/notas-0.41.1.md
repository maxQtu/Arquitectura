# Arquitectura 0.41.1

Plugin de arquitectura 2D para IngeCAD 0.8.0, por Alfonso J. Carrillo Sánchez.

Versión acumulativa desde la 0.41.0, afinada con el trabajo diario en despacho y probada con planos reales.

## Novedades

- **Pilares**: Tab gira el pilar rectangular de 45° en 45° al insertarlo, como los bloques.
- **Protecciones y vallados**: nueva pestaña de vallados con **simple torsión** (malla romboidal entre postes cada 2 m, en planta, alzados, secciones y perspectivas), capa ARQ-VALLADOS.
- **Carpinterías**: nueva puerta **vaivén de cristal**; doble clic en una carpintería la copia exacta y Ctrl+doble clic la edita.
- **Secciones**: el corte se orienta moviendo el ratón, con flechas de vista previa; cajón de persiana en sección; regenerar ya no se bloquea por restos menores de un formato insertado.
- **Escalera de caracol**: radio del vástago editable y vástago prolongado sobre la llegada.
- **Vistas automáticas editables**: alzados, secciones y perspectivas se generan como líneas sueltas editables, conservan lo añadido a mano y la posición donde las muevas al actualizar. Al abrir un DXF de vistas o de memoria de carpintería, si el maestro o las plantas han cambiado, avisa con ventanita y botón Actualizar.
- **Memoria de carpintería**: el DXF con plantas incrustadas se puede actualizar desde el propio archivo, conservando formato y posiciones.
- **Cubiertas**: aleros indicados con pastillas visuales al crear la cubierta; bordes de forjado plano con chaflán, goterón y retorno horizontal; rayado de teja en alzado con forjado plano; limas correctas con forjado inclinado y pendientes distintas.
- **Selección por atributo**: puntos y muros por espesor; icono de cambiar espesor de muros en la barra.
- **GML**: parcela y edificio con contornos por capa dentro de la ventana, tipos y estados completos, configuración recordada por capa; estructura de edificio validada en Catastro.
- **Barras**: Vistas automáticas 2D reordenada y barra Exportar con DXF/DWG con planos incrustados e IngeTrazo.
- **Robustez**: copia `.bak` automática antes de guardar, escritura de escena atómica con rollback, parches que respetan la desactivación del plugin y suite de tests automática.

## Vídeos

Serie de demostración: https://www.youtube.com/playlist?list=PLPAu0JmgyBvg
