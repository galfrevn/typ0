# Resolución de la auditoría de Alpha

El [informe histórico](revision.md) analiza el plan `df47b85`. Este documento registra lo que se decidió tras contrastar las objeciones entre arquitectura, aprendizaje y distribución. Los IDs remiten a [tareas.csv](../tareas.csv). Resolver una discrepancia de diseño no demuestra que la implementación futura pase su ensayo. Todas las tareas siguen pendientes.

## Seis bloqueos

| Bloqueo | Decisión vigente y responsables | Evidencia que deben entregar |
|---|---|---|
| B1 · La regla caduca antes de su primer uso | C06, L00, G00, L14. Aviso revisable desde la primera corrección. Medir las oportunidades que sobreviven al umbral por versión. | Reproducir cero altas posteriores en el registro antiguo. Medir incidencias, silencios correctos y coste. Una recurrencia escasa no justifica automatizar. |
| B2 · Aprender de un cambio que nadie aceptó | C08, L01, F09, I01. Registro independiente del Job con aceptación y reversión por fragmento. | Confirmar y deshacer en local. En remoto editar, integrar con squash, duplicar el evento y revertir. Una sola muestra del estado final, retirada al revertir. |
| B3 · El agente headless no puede preguntar durante el turno | F02, F12, U03. Fase de lectura separada y campos contrastados por el controlador. | Probar un resultado que declara estar listo con un dato inventado. Impedir edición. Una decisión válida abre un intento nuevo y una duplicada no crea otro. |
| B4 · Descendientes y entorno sobreviven a la cancelación | F03, F11, F06. Alcance destruible por intento, perfil efímero y entorno explícito. | Matar el proceso principal mientras hay descendientes. Comprobar destrucción, ausencia de credenciales heredadas y limpieza antes de reasignar. |
| B5 · Falta aplicar el techo de gasto | F05, F10, F15, G10, G11. Mediación de cada salida del auxiliar, incluso gratuita. Reserva durable y conciliación ante coste desconocido. | Dos solicitudes, saldo para una, respuesta perdida y reintento. Verificar que no se reutiliza una reserva incierta y que el worker carece de claves directas. |
| B6 · Una regla escrita a mano parece aprendizaje | L05, L14, E01, E02, G02, G04. Congelar adaptadores y comparar con el mismo sistema sin síntesis, F0. | Procedencia de cada parámetro y coste total de los dos recorridos con población fijada antes de seleccionar. Los controles manuales participan en ambos. |

## Diez correcciones

| Hallazgo | Resolución | Comprobación pendiente de producto |
|---|---|---|
| M1 · Todo bloquea la salida | P01, P04 y los [ocho canales](../programa.md#distribución-y-certificación). Inventario separado del permiso para distribuir. | Entregar avisos y Factory local por separado con todos los conectores externos desactivados. |
| M2 · Nombre libre e idempotencia incompatibles | L04, L06. Separar definición equivalente, colisión y ausencia. La [demo](../producto.md) usa una copia con visibilidad explícita y nombres de estudio. | Segunda ejecución sin cambios, colisión rechazada y alias preservados. |
| M3 · El PR podría incluir otro árbol | F13, V03, F08, F09. Autorizar el resultado exacto y volver a comprobar el destino. | Con dos cambios del mismo archivo, excluir el privado y mover la base. Entregar solo el árbol verificado o detener. |
| M4 · Restaurar permisos viejos | F14. Conservar autoridad vigente fuera de la copia o exigir reautorización local. | Restaurar una copia anterior y reconectar al dueño antiguo. Ninguna autorización revocada vuelve a servir. |
| M5 · Firma provisional incierta | S01, S02. Exigir intención estructurada o instantánea estable. Sin señal, ejecutar secuencialmente. | Dos cambios de firma invalidan las propuestas anteriores. Medir gasto descartado y latencia crítica. |
| M6 · Guías ausentes en worktrees | C01. Provisión de reglas autorizadas antes de escribir código en cada copia. | Arranque limpio sin acceso a la carpeta inicial, con versión y huellas de las cuatro referencias. |
| M7 · La CLI arranca aunque falte el controlador | C07 y P01 definen el método. PA0, PA1, PA2, PF0, PF1, PT0, PW0 y PS0 verifican sus artefactos. | Probar cada perfil, ausencia de requisitos, migración, reinicio y baja. Declarar los costes y tamaños reales. |
| M8 · Denominador y contaminación | E01, C04, L14, G04. Separar operación diaria, selección temporal para promoción y examen final de producto. | Informar todos los tickets asignados, fallos y abstenciones. Verificar que los datos del examen no vuelven al selector. |
| M9 · Repeticiones confundidas con precisión | E03 tras E02, G04. Calibrar discordancia y agrupación antes de fijar el tamaño final. | Reportar intervalos por proyecto y secuencia. Clasificar como exploratorio si no se alcanza la precisión. |
| M10 · Integraciones con garantías diferentes | I00, I03, G07. Reanuda el controlador. Aislar ámbitos de confianza y certificar cada combinación. | Probar dos organizaciones, ausencia de workers activos, eventos duplicados, revocación y pérdida de conexión. |

## Decisiones que cambiaron en la revisión cruzada

- **Disponibilidad inmediata y seguridad.** La observación de una corrección permite sugerir un aviso acotado. Para conservarlo hace falta consentimiento. La promoción de un programa que cambia código tiene un umbral independiente. Fijar una comprobación de lectura permite mostrar valor pronto sin bajar el umbral de escritura.
- **La respuesta estructurada llega al final.** Validar el esquema de salida después de un turno con herramientas no protege las ediciones. Por eso F12 ejecuta la primera fase sin permiso de escritura desde el inicio.
- **Evidencia y dependencias.** L10 implementa el mecanismo de autorización, L14 lo ensaya en sombra sobre datos de desarrollo. L10 no depende del resultado de L14 para construirse. Una operación concreta sí requiere evidencia favorable y revisada antes de activarse. La selección de una versión local no recibe el examen de C04.
- **Evitar ciclos de distribución.** C07 aporta un protocolo antes de construir. El ensayo real corresponde al perfil terminado. El entorno ausente de un proveedor solo condiciona su certificación. Una instalación con dos capacidades o conectores debe superar además la prueba de combinación.
- **Paralelizar sin colisiones.** La consulta de [despacho](../programa.md#consulta-de-tareas-listas) considera a todos los candidatos de un ámbito incluso al filtrar por objetivo. U02, U03 y U06 se pueden diseñar en paralelo pero el escritor de la terminal debe coordinar sus cambios.

## Qué hacer con los pilotos

Los [comandos](comandos.csv) son un buen ejemplo de deriva. Los [registros](registros.csv) establecen una referencia manual de 36 aciertos de 39. Faltan negativos reales, validación semántica y beneficio demostrado. La [sensibilidad](sensibilidad.csv) desaconseja usar los porcentajes frente a Pi como pronóstico. Conservar los resultados retrospectivos y usar otros casos para evaluar generalización.

La [evaluación](../validacion.md) añade el control F0. El contraste integrado pasa a 90 episodios previstos y el ejemplo de estudio ampliado a 7.200 antes de extras. Estas cifras ayudan a estimar recursos. No son medidas de eficacia, compromisos de gasto ni prerrequisitos de los perfiles locales. La compilación, predicción estadística, ejecución optimista, especulación y evolución siguen incluidas con evaluación separada en G08.
