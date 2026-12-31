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

## Qué demostrar frente a las alternativas

[Warp](https://docs.warp.dev/factories/measure-and-improve/self-improvement/) ya propone mejoras a partir de fallos agrupados. [T3 Code](https://t3.codes/docs/workflows) permite persistir y reanudar trabajo. La [extensión comunitaria de Pi](https://pi.dev/packages/pi-continuous-learning?type=extension) aprende patrones y los recupera como instrucciones. Incluir estas configuraciones en el diseño de comparaciones cuando sus entradas y permisos sean equiparables. Dar crédito al motor subyacente de cada interfaz.

La prueba diferencial es seguir una corrección hasta una subtarea nueva, enseñar exactamente qué programa quedó, ejecutarlo sin inferencia con los parámetros ya disponibles y provocar un cambio que lo obligue a abstenerse. Registrar el coste previo de obtener esos parámetros. El [control F0](validacion.md) permite distinguir el trabajo de la síntesis de lo que ya hacía el generador manual. No usar la proyección frente a Pi de la primera propuesta como promesa comercial.

## Distribución

| Experiencia | Qué recibe el usuario | Qué se activa |
|---|---|---|
| Agent | El ejecutable actual, TUI, modo headless y SDK. | Abrir una sesión no crea memoria persistente adicional ni arranca procesos de Factory. |
| Avisos locales | Comprobaciones revisables de solo lectura al detectar una corrección explícita. | Permiso por comprobación. Sin historial obligatorio, scripts del proyecto, cola ni modelo adicional. |
| Operaciones locales | Intérprete bajo demanda, versiones inspeccionables, permisos y borrado propios. | Activación por proyecto con observación y verificación independientes. Proponer un diff y editar en una copia requieren permisos distintos. |
| Factory local | Controlador oficial y workers sobre el mismo agente. | Inicialización explícita, límites, ramas de trabajo, fuentes y escenarios. La máquina debe estar activa. |
| Factory remota y de equipo | Servicio propio o gestionado, web, runners autorizados y conectores. | Alta separada, permisos de equipo, región, presupuesto y datos que pueden salir del equipo local. |

La distribución base conserva un binario. Los auxiliares se entregan como componentes oficiales verificables, compatibles por versión, con instalación offline para los perfiles locales certificados. Factory requiere el entorno de Python con SQLite validado en esa plataforma. Mostrar el tamaño total y comprobar los requisitos antes de activar. Si faltan, mostrar lo que se requiere y pedir la instalación. Ninguna descarga silenciosa. La experiencia integrada debe funcionar sin buscar extensiones de terceros. Un usuario puede delegar sin aprendizaje, aprender sin delegar o activar ambas capacidades en un [perfil combinado probado](programa.md#distribución-y-certificación).

## Interacción propuesta

Los comandos nuevos son diseño. Mantener `/remember` para instrucciones textuales, `/undo` para archivos y la semántica actual de `/diff`, `/review`, `/monitor` y `/check`. Revocar una operación tiene un efecto distinto de deshacer un parche.

### 1. Un aviso útil desde una corrección

Ejemplo simulado en un proyecto de estudio con comandos públicos e internos. En el código de referencia, el menú y el parser comparten tabla. No presentar esta clasificación como una capacidad preexistente. La persona decide si conservar una restricción, y puede ver el caso donde se aplica y otro donde debe callar.

```text
› El comando /trace es interno. Sacalo de la ayuda.

✓ Corrección aceptada para este cambio

  Posible aviso local
  Si un comando marcado como interno aparece en la ayuda, señalar la línea.
  Se aplica a este proyecto mientras conserve el mismo formato de registro.
  [Ver casos]   [Activar aviso]   [Descartar]
```

El siguiente diff muestra la línea afectada, la corrección de origen y las acciones para pausar o revocar. Un aviso no edita, no bloquea el flujo ni dispara una llamada al modelo. Si falta evidencia verificable, ofrecer guardar una nota con permiso. Si la regla caducó, explicar por qué se omitió la comprobación. Capturar una corrección explícita como origen de un aviso es independiente de contar el cambio final aceptado como ejemplo positivo para sintetizar.

### 2. Pasar de comprobar a proponer

Cuando el proyecto acumula cambios independientes, mostrar en `/memory` qué partes se repiten, qué excepciones hay y cuántos usos quedaban al reunir evidencia. Agrupar propuestas por operación. Conservar los generadores del proyecto si resuelven mejor el problema. Incluso con avisos desactivados, U02 ofrece sus propios controles de consentimiento, revocación y borrado.

Una versión sin evidencia suficiente se queda en observación. Cuando pase los [criterios de promoción](aprendizaje.md), mostrar «Permitir propuestas» con permisos concretos, coste y comparación con la alternativa. Una segunda acción habilita «Ejecutar en copia». El usuario puede aceptar una corrección del producto y rechazar ambos permisos.

### 3. Delegación con o sin memoria

`/factory init` propone repositorio, base, política de lectura y escritura, fuente de tareas, verificador confiable, ubicación, modelos, máximo de trabajadores y límites de coste. Vista previa con recursos y accesos. Nada sale del equipo durante esa vista. `/factory` abre el estado. Proponer también «Delegar esta conversación» con un resumen editable, cambios seleccionados y criterios de aceptación. No exportar la sesión entera.

```text
/monitor    Proyecto cli    Local    GitHub · delegar

#84   /audit     interno    PR revisable    registro v1
#85   /report    público    PR revisable    registro v1
#86   /inspect              Esperando decisión

¿Quién debería ver /inspect en /help?
[Interno]   [Público]   [Cancelar tarea]
```

En esta simulación combinada, el intento de #86 termina sin editar. Una respuesta autorizada abre un único intento nuevo para esa revisión tras comprobar la base, la política, la selección local y la vigencia. Si alguna cambió, revalidar antes de usar la respuesta. Si no hay GitHub, devolver el diff local. Si no hay aprendizaje, mostrar quién resolvió el registro en lugar de asignarle una versión. Una respuesta puntual no se convierte en política universal. Abrir cada fila para ver diff, escenarios, supuestos, coste conocido o desconocido, ejecución descartada, pausa y cancelación. Mostrar por separado «el modelo escribió la lógica» y «el registro consumió cero llamadas». Un worker remoto muestra el anfitrión. Cerrar la terminal aclara qué seguirá ejecutándose.

### 4. Memoria inspeccionable

```text
/memory    register_command v1     Activa en cli

Origen     /trace + cambios aceptados + excepciones
Público    Registrar e incluir en /help
Interno    Registrar y ocultar en /help
Sin dato   Preguntar
Esquema    Si cambia el registro, suspender y revisar

[Ver casos] [Comparar versiones] [Pausar] [Revocar] [Borrar]
```

El ejemplo muestra una versión ya validada en una copia de estudio. Mostrar mapa, decisiones y operaciones por separado. Incluir origen, caducidad, última comprobación, usos efectivos, fallos y coste. Informar rangos o ausencia de un control cuando el ahorro sea estimado. Permitir exportar una versión revisada, importar en cuarentena, revertir a una versión compatible y purgar derivados. Revocar en el equipo debe afectar también a propuestas en vuelo.

### 5. Web y equipo

La portada web es una bandeja de decisiones. Primero bloqueos y PRs revisables, luego ejecuciones en curso y salud de los runners. Cada detalle comparte ID con la terminal. Ver cronología, dependencias, escenarios, gastos, procedencia, revisión y acciones permitidas. El panel de aprendizaje explica cuándo se usó una regla y ofrece el contraejemplo que la retiró. Administración configura proyectos, acceso, límites y retención.

GitHub y Linear siguen siendo puntos de entrada para el equipo. Board aporta hilos de discusión y enlaces a evidencia. El controlador consulta respuestas y conserva la responsabilidad de despertar el trabajo aunque no haya workers activos. Separar tableros de equipos que no deben compartir acceso. Una respuesta allí es una entrada a validar. La autorización de gasto, promoción o publicación exige identidad y permisos comprobados. Una vista desactualizada no puede aprobar una versión nueva. Ofrecer aviso y comparación de cambios. Diseñar teclado, lectores de pantalla, tamaños estrechos, estados sin red, sin permisos y sin datos, sin depender del color.

## Vídeo de lanzamiento

Grabar el recorrido más breve que tenga evidencia. Para PA1 basta mostrar una corrección, la siguiente infracción y una excepción válida que pasa en silencio. La campaña integral de P03 necesita los resultados de las capacidades que aparezcan. Mantener el nombre y el copy en la presentación separados del dato medido.

1. Empezar con una funcionalidad incorrecta en un proyecto autorizado. Corregirla y ofrecer una comprobación de solo lectura. Mostrar el próximo cambio que la activa, su origen y el caso en que guarda silencio.
2. Mostrar la fuente de una operación, sus ejemplos posteriores, una excepción, el coste de adquisición y el control sin síntesis. Si el generador existente gana, decirlo. El [estudio de comandos](auditoria/revision.md) sirve para mostrar caducidad. Las entradas del registro de pruebas ya vistas sirven para desarrollo.
3. Cerrar sesión, cambiar a otro modelo real y delegar diez tickets inéditos en una configuración certificada. Deshabilitar la inferencia para la operación con entradas resueltas y mostrar también las llamadas anteriores. Si no se hizo la transferencia real, omitir esa afirmación.
4. Cuando esté validada la especulación, mostrar dos candidatos en copias diferentes. El evaluador rechaza uno que rompe un alias. Ante una intención incompleta, el monitor pide una decisión antes de editar.
5. Cambiar la estructura del registro mientras hay trabajo en curso. Ver retirar la propuesta, impedir una publicación obsoleta y revisar una nueva versión de la operación sobre datos separados.
6. Abrir el PR solo si esa integración está certificada. Enseñar el árbol verificado, una corrección posterior del revisor y cómo se retira una evidencia al revertir. Cerrar con éxitos sobre todos los tickets, tiempo humano, gasto por éxito, ramas descartadas y sensibilidad por caso.

Rotular las simulaciones. Las capturas y cifras reales deben remitir a un ensayo reproducible. Anunciar únicamente combinaciones certificadas, con las limitaciones de acceso y uso por plataforma. La autorización para grabar material de un proyecto y para difundirlo se tramitan por separado.
