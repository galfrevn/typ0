# Producto · Del chat a la fábrica

## Promesa y posición

El primer usuario ya delega la programación, los builds y la corrección de errores a modelos capaces. Tiene poco que ganar viendo otra ejecución manual. Le importa dejar de explicar las mismas excepciones, delegar cambios en paralelo y saber qué puede aprobar sin releer todas las conversaciones.

El producto sigue siendo un harness de terminal de código abierto. Lo distintivo que queremos probar es la capacidad de convertir decisiones locales en software verificable y recuperar ese trabajo cuando cambia el modelo. La factory aplica esa capacidad a una cola de objetivos.

### Copy a conservar

| Lugar | Texto candidato | Condición de uso |
|---|---|---|
| Encabezado | **Built to be #1.** | Aspiración de producto. Enlazar métricas por dimensión y metodología. |
| Promesa principal | **The coding agent that gets better every time you ship.** | Visión. Hasta demostrar evolución, usar “A terminal coding agent that learns from verified changes.” cuando la función esté disponible. |
| Descripción | An open-source terminal coding agent that learns your codebase, turns experience into executable software, and grows into an autonomous software factory. | Mostrar los límites de la autonomía y distinguir beta de funciones estables. |
| Descripción corta actual | An open-source coding agent for your terminal, packed into a single 0.3 MB binary. | Anteponer el nombre canónico al renderizar. Medir el artefacto oficial por plataforma. |
| Rendimiento | The fastest, lightest terminal coding agent. Runs anywhere. | Acotar superlativos a mediciones reproducibles, fecha y plataformas comparadas. Mostrar una alternativa factual cuando falte respaldo. |
| Campaña | **Small enough to run anywhere. Smart enough to become a factory.** | Vincular densidad de workers con mediciones de memoria, arranque y coste total por tarea. |
| Recorrido | **Start with a coding agent. Grow a software factory.** | Ofrecer una demo desde una instalación limpia. |
| Tecnología | **Intelligence becomes software.** | Enseñar fuente, entradas, límites, contraejemplo y ejecución real. |

Tres secciones para la landing. **Ridiculously efficient** muestra qué se instala y cuánto consume. **Intelligence becomes software** reproduce una corrección que se vuelve una operación. **From agent to factory** sigue un ticket desde su origen hasta la revisión. El primer vídeo debe mostrar código útil. Reservar la comparación de tamaño para explicar cuánto cuesta escalar.

## Distribución

| Experiencia | Qué recibe el usuario | Qué se activa |
|---|---|---|
| Agent | El ejecutable actual, TUI, modo headless y SDK. | Abrir una sesión no crea memoria persistente adicional ni arranca procesos de Factory. |
| Learning | Controles nativos de proyecto y un ejecutor oficial bajo demanda, usable sin una cola. | Consentimiento explícito, alcance de lectura, retención y observación local. Procesamiento de historial solo si se autoriza. |
| Factory local | Controlador oficial y workers sobre el mismo agente. | Inicialización explícita, límites, ramas de trabajo, fuentes y escenarios. La máquina debe estar activa. |
| Factory remota y de equipo | Servicio propio o gestionado, web, runners autorizados y conectores. | Alta separada, permisos de equipo, región, presupuesto y datos que pueden salir del equipo local. |

La distribución base conserva un binario. Los auxiliares se entregan como componentes oficiales verificables, compatibles por versión, con opción de paquete completo offline. Si faltan, mostrar lo que se requiere y pedir la instalación. Ninguna descarga silenciosa. La experiencia integrada debe funcionar sin buscar extensiones de terceros. Un usuario puede delegar sin aprendizaje, o aprender sin delegar.

## Interacción propuesta

Los comandos nuevos son diseño. Mantener `/remember` para instrucciones textuales, `/undo` para archivos y la semántica actual de `/diff`, `/review`, `/monitor` y `/check`. Revocar una operación tiene un efecto distinto de deshacer un parche.

### 1. Conversación normal

Al habilitar observación, mostrar qué se va a guardar. A partir de una corrección, reconocer una excepción y buscar ejemplos autorizados. Evitar interrumpir cada cambio con una solicitud. Agrupar nuevas propuestas por operación.

```text
› Agregá /trace para depurar sesiones.
› Es interno. Sacalo del menú público.

✓ /trace funciona y queda oculto en /help
  Cambio revisado · 2 archivos

  Candidata   register_command v1
  Registra el comando según su visibilidad.
  Si falta el dato, pide una decisión.
  Ver evidencia    Seguir observando    Descartar
```

Una corrección aislada puede invalidar una hipótesis. Para activar una operación nueva exigir [evidencia de promoción](aprendizaje.md). Mostrar entonces «Activar en este proyecto». Explicar los archivos que podrá proponer cambiar y cuánto costó aprender. Denegar mantiene disponible el flujo normal.

### 2. Delegación

`/factory init` propone repositorio, base, política de lectura y escritura, fuente de tareas, verificador confiable, ubicación, modelos, máximo de trabajadores y límites de coste. Vista previa con recursos y accesos. Nada sale del equipo durante esa vista. `/factory` abre el estado. Proponer también «Delegar esta conversación» con un resumen editable, cambios seleccionados y criterios de aceptación. No exportar la sesión entera.

```text
/monitor    Proyecto cli    Local    GitHub · delegar

#84   /audit     interno    PR revisable    registro v1
#85   /export    público    PR revisable    registro v1
#86   /inspect              Esperando decisión

¿Quién debería ver /inspect en /help?
[Interno]   [Público]   [Devolver al agente]
```

Al decidir, reanudar solo #86 tras comprobar su revisión. Una respuesta puntual no se convierte en política universal. Abrir cada fila para ver diff, escenarios, supuestos, coste conocido o desconocido, ejecución descartada, pausa y cancelación. Mostrar por separado «el modelo escribió la lógica» y «el registro consumió cero llamadas». Un worker remoto muestra el anfitrión. Cerrar la terminal aclara qué seguirá ejecutándose.

### 3. Memoria inspeccionable

```text
/memory    register_command v1     Activa en cli

Origen     /trace + cambios aceptados + excepciones
Público    Registrar e incluir en /help
Interno    Registrar y ocultar en /help
Sin dato   Preguntar
Esquema    Si cambia el registro, suspender y revisar

[Ver casos] [Comparar versiones] [Pausar] [Revocar] [Borrar]
```

Mostrar mapa, decisiones y operaciones por separado. Incluir origen, caducidad, última comprobación, usos efectivos, fallos y coste. Informar rangos o ausencia de un control cuando el ahorro sea estimado. Permitir exportar una versión revisada, importar en cuarentena, revertir a una versión compatible y purgar derivados. Revocar en el equipo debe afectar también a propuestas en vuelo.

### 4. Web y equipo

La portada web es una bandeja de decisiones. Primero bloqueos y PRs revisables, luego ejecuciones en curso y salud de los runners. Cada detalle comparte ID con la terminal. Ver cronología, dependencias, escenarios, gastos, procedencia, revisión y acciones permitidas. El panel de aprendizaje explica cuándo se usó una regla y ofrece el contraejemplo que la retiró. Administración configura proyectos, acceso, límites y retención.

GitHub y Linear siguen siendo puntos de entrada para el equipo. Board aporta hilos de discusión y enlaces a evidencia. Una respuesta allí es una entrada a validar. La autorización de gasto, promoción o publicación exige identidad y permisos comprobados. Una vista desactualizada no puede aprobar una versión nueva. Ofrecer aviso y comparación de cambios. Diseñar teclado, lectores de pantalla, tamaños estrechos, estados sin red, sin permisos y sin datos, sin depender del color.

## Vídeo de lanzamiento

1. Abrir un issue real autorizado. Enseñar el comportamiento incorrecto y la tarea de código. Un modelo fuerte implementa el cambio. El revisor corrige una excepción.
2. Enseñar la operación resultante, los ejemplos adicionales que la justifican y la prueba que rechaza la generalización incorrecta. Mostrar cuánto costó llegar ahí.
3. Cerrar la sesión. Cambiar a un modelo más económico y delegar diez tickets inéditos. Mostrar una operación con entradas ya resueltas y el acceso al modelo deshabilitado. El resto de la tarea puede requerir inferencia.
4. Mostrar dos candidatos en copias distintas. Uno incumple un alias previo y el evaluador lo descarta. El usuario resuelve una ambigüedad en el monitor.
5. Cambiar el esquema a mitad de una tarea. Ver retirar la versión vieja, recuperar por la vía normal y validar una versión corregida con un caso reservado.
6. Abrir el PR y su evidencia. Cerrar con tareas correctas sobre el total, minutos humanos, coste por éxito, trabajo descartado y comparación pareada. Si falla una tarea, se ve. Usar la misma base, presupuesto y verificador del informe publicado.

El guion es una prueba de producto. Rotular toda simulación y sustituirla por capturas reales antes de anunciar resultados. Mantener trazabilidad entre cada cifra visible y el registro reproducible del ensayo.
