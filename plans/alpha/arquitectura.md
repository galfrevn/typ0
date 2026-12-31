# Arquitectura y contratos de integración

Decisiones de diseño para implementar. Todos los nombres de eventos de Factory en este documento son propuestos. La compatibilidad con la CLI y el SDK existentes es obligatoria.

## Límite entre componentes

```mermaid
flowchart TD
  T[Terminal y SDK] --> H[Harness actual]
  T --> A[Revisión y aceptación por fragmento]
  A --> M[Biblioteca local autorizada]
  M --> C[Comprobación de solo lectura]
  C --> T
  M --> L[Operación aislada]
  L --> D[Diff de candidato]
  T --> Q[Coordinador local o remoto]
  I[GitHub o Linear] --> Q
  W[Web] --> Q
  B[Board] <--> Q
  Q --> R[Runner por intento]
  R --> L
  R --> H
  R --> X[Mediación de inferencia externa]
  R --> D
  D --> V[Verificador independiente]
  V --> P[Revisión del árbol exacto]
  P --> A
  P --> E[Entrega autorizada]
  E --> A
```

Las flechas representan intercambios posibles. Cada acceso se autoriza por separado. La biblioteca comparte decisiones vigentes, sin otorgar acceso al registro completo a los trabajadores.

| Perfil | Límite de ejecución | Qué debe funcionar por separado |
|---|---|---|
| Agente base | Se conserva el bucle actual. Sin inicializar almacenamiento de aprendizaje, coordinador ni auxiliares. | Sesión y SDK sin los demás componentes. |
| Comprobación local | C08 y predicados fijos de solo lectura sobre diff y metadatos permitidos. Entrada acotada, sin scripts, red ni modelo. | Una corrección explícita puede sugerir una comprobación. Tras aprobarla, mostrar una advertencia en el siguiente cambio pertinente, sin Job, cola ni servidor. |
| Operación local | Auxiliar bajo demanda, intérprete restringido, cotas locales F05 y verificación en copia independiente. | Aprender, revisar, revocar y producir un diff con entradas resueltas, sin Factory. Ante ambigüedad devolver el control a la sesión. |
| Aprendizaje con inferencia externa | Solo si el usuario permite enviar el contexto mínimo y fija un presupuesto. F10 media las solicitudes del auxiliar con F05, sin F01. | Conservar la comprobación y la operación local cuando el proveedor no esté disponible. El chat ordinario fuera de estos componentes conserva su ruta actual. |
| Factory local | Coordinador separado y un único dueño de la cola. F06 ejecuta trabajo local sin red ni inferencia de pago. | Funciona con un ejecutor determinista o un modelo local, sin aprendizaje. G06 comprueba además la composición con recetas autorizadas. |
| Factory con inferencia externa | F15 conecta el runner con F10. Toda solicitud externa, incluso gratuita, requiere permiso de salida y mediación. | Si falla la mediación, detener esa ruta. Una alternativa local debe estar autorizada. |
| Remoto y equipo | Mismos contratos y API con identidad verificada. La ubicación, la capacidad de usar un modelo y la autorización de publicación son decisiones independientes. | Transferir autoridad mediante F14. Cerrar el terminal no detiene al coordinador remoto. |

**Elección de implementación.** Puente de CLI e intérprete en Blood. El controlador de referencia se ejecuta fuera del binario con la biblioteca estándar de Python y SQLite, un escritor y transacciones por transición. La terminal nunca importa Python. Compartir semántica entre el registro local y el controlador sin obligar al primero a instalar el segundo. Mantener independiente el contrato del almacén gestionado. La web aprovecha las herramientas existentes del sitio. Sin dependencias nuevas ni ampliaciones de la superficie C.

**C07 por plataforma y perfil.** Definir el protocolo de instalación y reversión con materiales de ejemplo. Se puede cerrar sin artefactos finales. P01 incorpora el protocolo a los criterios de calidad. Cada canal (PA0, PA1, PA2, PF0, PF1, PT0, PW0 y PS0) certifica por separado la versión real de su perfil.

**Prueba del canal.** Probar instalación limpia desde una fuente verificada, detección de versión y requisitos, activación independiente, uso, cierre, reinicio, migración, reversión, desinstalación y tamaño total. Comprobar los perfiles locales con red desactivada. Para Factory local verificar Python y SQLite antes de activar. Si faltan, informar qué perfil funciona y evitar cualquier transferencia automática a la nube. Un arranque correcto del binario principal acredita únicamente el agente base.

## Mapa del repositorio base

| Superficie existente | Qué aprovechar y qué preservar |
|---|---|
| [ask](../../src/ask.blood), [agent](../../src/agent.blood), [SDK](../../tools/sdk/README.md) | Lanzar el ejecutable con `ask --json-stream -`, entrada UTF-8 cerrada al terminar y entorno explícito. Aceptar campos nuevos. Distinguir fin del proceso, respuesta del agente y éxito de producto. |
| [TUI](../../src/tui.blood), [parser](../../src/commands.blood), [monitor](../../src/monitor.blood) | Enrutar comandos propuestos mediante helpers privados y el caso desconocido antes de resolver skills, con detección de colisión y ruta explícita para la skill. No ampliar el enum público. Monitorizar el cliente, paginar trabajos externos y conservar trabajos existentes. El límite local de seis procesos del monitor no determina la capacidad de la fábrica. |
| [Procesos](../../src/command.blood), [permisos](../../src/permit.blood), [sandbox](../../src/sandbox.blood), [copias](../../src/clone.blood) | Integrar drenaje incremental y cancelación con el bucle de espera. No invocar la ruta bloqueante de comandos desde la UI. Una copia de Git por sí sola no aísla secretos, red ni procesos. |
| [Fleet](../../src/fleet.blood), [reparación](../../tools/repair.sh) | Reutilizar carrera, comprobación y replay para regresiones compatibles. La caché exacta sirve de control. Una función nueva necesita escenarios adicionales. |
| [Adaptadores remotos](../../tools/remote/README.md), [worker](../../tools/worker/README.md) | Conservar transporte y estudiar recuperación. El ejemplo remoto atiende un trabajo sobre una revisión fija. Separar sus permisos de los del evaluador. |
| [Hooks y extensiones](../../tools/extensions/README.md), [ACP](../../src/acp.blood), [MCP](../../src/mcp.blood) | Los hooks y programas externos pueden tener privilegios del usuario. Nunca cargar allí programas aprendidos. Exponer operaciones revisadas con permisos por cliente. |
| [Build](../../.github/workflows/build.yml), [release](../../.github/workflows/release.yml) | Límite estricto de 358.400 bytes por artefacto sujeto al control. Conservar también la meta de menos de 8 MB en reposo y primer frame en pocos milisegundos. Medir componentes opcionales por separado. |

Toda modificación futura en Blood empieza por las guías locales de lenguaje y trampas. Conservar nombres, parámetros y tipos públicos. Todo helper nuevo es privado y único en su namespace. Si falta un contrato, resolver en el adaptador y registrar el límite. Un único responsable integra cada archivo compartido.

## Contrato v1

Intercambio local por JSON delimitado por saltos de línea. El adaptador del SDK traduce eventos actuales sin modificar su formato. API remota autenticada con los mismos objetos y cursor reanudable. Validar UTF-8, límites de profundidad, longitud y número de entradas antes de reservar recursos. Rechazar versiones mayores desconocidas y campos de control no reconocidos. Los campos descriptivos aditivos se pueden ignorar.

Ejemplo de tarea delegada sobre la copia de estudio con visibilidad explícita. La petición omite la visibilidad a propósito. El actor autorizado debe resolverla antes de escribir. Las referencias son ilustrativas y deben resolverse al admitir la tarea. Los clientes externos solo envían el objetivo y sus referencias permitidas. El servidor fija identidad, presupuesto máximo y política.

```json
{
  "v": 1,
  "job_id": "j86",
  "project_id": "cli",
  "job_revision": 1,
  "origin": {"source": "github", "object": "issue-86", "revision": "r2"},
  "objective": "Registrar el comando /inspect ya implementado",
  "base": {"revision": "study-r4", "tree": "tree-4", "selection": "sel-86", "snapshot": "snap-86"},
  "scope": {"read": ["src/"], "write": ["src/commands.blood"], "publish": "review"},
  "policy_ref": "project-policy-7",
  "acceptance_ref": "command-visibility-3",
  "memory_ref": "library-18",
  "execution_profile": "local_offline",
  "depends_on": [],
  "limits": {"workers": 2, "attempts": 3, "seconds": 900, "cost_microusd": 0}
}
```

Este ejemplo acota el trabajo al registro del comando. La fuente identifica la procedencia del ticket ya importado. El worker no contacta con GitHub. Si falta lógica o se necesita otro archivo, pedir ampliar el alcance en una revisión separada. Los límites ilustran una ejecución, sin condicionar el calendario del proyecto.

| Objeto | Identidad y contenido mínimo |
|---|---|
| Proyecto | Organización, repositorio canónico e instalación confiable, política, regiones, permisos, presupuesto y retención. No derivar confianza únicamente de una URL del checkout. |
| Job | Identificador estable, revisión de petición y origen, objetivo, dependencias, base, snapshot de cambios elegidos, alcance, modelo permitido, límites, escenarios públicos y referencias de política. El evaluador oculto queda en el coordinador. |
| Attempt | ID, Job y revisión, fase, candidato, padre, época de autoridad, generación de asignación, propietario, expiración, modelo o receta, workspace, supuestos, reserva, consumo real y causa de salida. |
| Event | Versión, ID, proyecto, clase e ID de flujo, secuencia monotónica por flujo, actor, tipo, fecha y referencia a contenido saneado. Ordenar por secuencia. Job e intento se incluyen cuando existen. |
| Candidate | Identidad de origen, selección, snapshot de entrada y árbol resultante según F13, versión de operación, diff limitado, artefactos permitidos, dependencias efectivamente usadas y supuestos pendientes. |
| Verdict | Candidato, revisión, versión del escenario y del entorno, resultados separados de producto, preservación e infraestructura, coste y evidencia accesible según rol. |
| Decision | Acción, actor verificado, permiso, objeto y versión exactos, motivo, vigencia, ID idempotente. Una decisión de aprendizaje se registra fuera del historial de aprobación del PR. |
| Delivery | Destino, identidad estable de publicación, diff, estado, referencia remota y última reconciliación. Una entrega local es un artefacto revisable. |
| ProductChange | ID de cambio y proyecto, árbol de origen y final observado, huella de fragmento, revisión, actor verificado, referencia de evidencia, autorización para usarla y hecho anterior si lo hubiera. Candidato, Job, PR y commit son vínculos opcionales. |
| Operation | Contrato de [aprendizaje](aprendizaje.md), manifiesto de dependencias, ejemplos, métricas, procedencia, versión anterior y estado de autorización. |

**Comandos de control.** Crear, consultar, seguir desde secuencia, pausar, responder, reanudar, cancelar, reintentar, aprobar publicación y revocar. Cada mutación lleva identidad, clave de idempotencia y revisión esperada. Una aprobación incluye la huella del candidato y de la base. Un conflicto devuelve la versión actual sin ejecutar la acción.

**Eventos de ejecución.** `job.accepted`, `attempt.leased`, `attempt.progress`, `operation.selected`, `operation.abstained`, `candidate.ready`, `evidence.stale`, `decision.required`, `decision.recorded`, `verification.finished`, `delivery.recorded`, `job.closed`. Emitir estado y motivo en cada transición. La web y la TUI reconstruyen desde snapshot más eventos posteriores. Recuperar huecos desde el último cursor confirmado por flujo. El cierre del Job permite seguir registrando hechos de producto y aprendizaje en sus propios flujos.

### C08 · Qué fue aceptado

1. Un revisor autorizado registra `product.reviewed` con resultado por fragmento. Una corrección explícita produce `product.corrected` y puede originar una vista previa de comprobación. Un rechazo no aporta una muestra positiva. Un comentario, un diff sin confirmar o un PR abierto tampoco cuentan como aceptación.
2. Registrar `product.accepted` solo después de contrastar el contenido final con la fuente autorizada. En local, el usuario confirma los fragmentos exactos que conserva. En remoto, reconciliar la rama de destino y el árbol resultante incluso si el revisor modificó la propuesta o hubo squash. Si el fragmento cambió, conservar la corrección y exigir evidencia actual antes de usarla. Si la atribución es dudosa, abstenerse.
3. Deduplicar hechos por origen e ID estable y muestras por proyecto, cambio, revisión y fragmento. Para puntuar independencia, agrupar fragmentos y reintentos del mismo cambio lógico. Un duplicado con contenido distinto se bloquea. Los sucesos fuera de orden requieren reconciliar antes de entrenar. `product.reverted` identifica el hecho anterior y retira su evidencia. Suspender y revisar los derivados afectados. Una reversión no enseña automáticamente la regla opuesta. Incluir reversión parcial y deshacer local en esa revisión.
4. `learning.proposed`, `learning.approved` y `learning.revoked` son decisiones por proyecto, objeto, versión y propósito. Distinguir observar, persistir, advertir en solo lectura, proponer un diff, editar en copia y compartir. Capturar ejemplos persistentes exige consentimiento previo. La autorización para aprender nunca concede publicación. Una revocación afecta también al trabajo en curso.

**Prueba del contrato.** Abrir PR, corregir solo un fragmento, integrar con squash, duplicar la notificación y revertirlo. Antes de la integración no hay positivos. Después hay una sola muestra del fragmento final autorizado. La reversión elimina su contribución sin borrar la evidencia independiente. Repetir localmente con confirmación y deshacer, sin Job, base de datos de Factory ni red.

## Ciclo y fallos

1. **Admisión.** Deduplicar por proyecto, fuente, objeto y revisión. Una edición relevante crea una nueva revisión y deja sin efecto aprobaciones previas. Rechazar ciclos en el grafo de dependencias. Registrar presupuesto y cancelar descendientes incompatibles al cambiar un padre.
2. **Asignación.** De `queued` a `preflight` y luego a `running` solo con reserva y concesión temporal vigentes. Asociar cada reserva al intento por clave idempotente. Si cae un proceso entre reserva y asignación, conciliar ambas antes de conceder más saldo. El worker presenta época y generación en cada resultado. Vencida la concesión, invalidar la generación, confirmar retirada o aislamiento, conciliar y reasignar. Los workers nunca publican directamente.
3. **Ejecución.** Cuando se usa el agente, F02 captura eventos `start`, `text`, `tool_start`, `tool_end`, `result`. Los textos y etiquetas son efímeros por defecto. Validar estado del proceso y resultado final único. Manejar salida temprana sin evento, señal, stream truncado, bloqueo por permisos, cancelación y proveedor sin precios. Un error sin causa estructurada queda indeterminado. El estado `ok` no sustituye un veredicto.
4. **Control.** En `waiting_input` aplicar F12. En `paused` detener admisión y drenar o cancelar intentos según política. Al reanudar comprobar base, permisos, biblioteca y saldo. En cancelación retirar el entorno por F11, rechazar resultados tardíos y conciliar reservas. Volver a intentar fallos transitorios con espera creciente y límite. Un rechazo de producto exige cambiar el candidato.
5. **Validación.** `verifying` ejecuta controles sobre copia limpia. Un cambio de base obliga a recomponer el diff y verificar el resultado. Una tarea dependiente cruza esta barrera también sobre la combinación final. Fallos de infraestructura no puntúan como éxito ni como contraejemplo.
6. **Entrega.** `reviewable` requiere evidencia vigente. Publicar solo con permiso de destino. Guardar intención de publicación en la misma transacción que el evento y reconciliar antes de repetir una petición cuyo resultado se desconoce. Buscar rama y PR por clave estable. Si persiste la incertidumbre, pedir revisión. Finales explícitos `delivered`, `failed`, `cancelled` y `superseded`. Un PR abierto no implica aceptación del producto.
7. **Recuperación.** Reiniciar desde checkpoint y diario. Reanudar desde una fase reproducible, sin suponer que el modelo conserva una sesión. Reconciliar entregas, facturación y procesos huérfanos antes de lanzar más trabajo. Una cancelación posterior a la publicación registra el efecto ya ocurrido.

### F12 · Preguntar antes de editar

El [modo headless](../../src/ask.blood) rechaza solicitudes de permisos y preguntas interactivas. `--schema` valida una respuesta al terminar el turno, cuando ya pudieron ejecutarse herramientas. Usar una fase previa con snapshot de solo lectura y sin efectos externos salvo inferencia expresamente autorizada. Si bastan datos estructurados, resolver esa fase sin modelo. Si interviene el agente, F02 lee `result.value` y contrasta estado de salida, esquema y límites. Ignorar texto libre para tomar decisiones.

```json
{
  "status": "needs_input",
  "field": "visibility",
  "choices": ["internal", "public"]
}
```

- El controlador comprueba por su cuenta campos, procedencia y permisos contra el contrato de la operación. Un resultado `ready` con valores inventados no satisface esa comprobación. Si faltan datos, generar una pregunta desde el catálogo autorizado y emitir `decision.required`. Una denegación de permisos exige revisión de alcance por el responsable, nunca una mera respuesta de producto.
- Terminar el intento, destruir el entorno y dejar el Job en espera. Vincular la pregunta a ID, revisión de tarea, fase, intento, base, selección, política, operación y caducidad. Validar identidad del actor, propósito y vigencia antes de grabar una respuesta una sola vez. Una respuesta atrasada sobre otra base obliga a reevaluar y, si corresponde, volver a preguntar.
- Crear un intento nuevo con la decisión validada. Volver a preparar la instantánea y autorizar la fase editable únicamente si el contrato está completo. Si aparece otra ambigüedad durante la edición, descartar la copia y repetir el flujo dentro del presupuesto. En #86 sin visibilidad, probar una sola pregunta, cero ediciones anticipadas y cero publicaciones si se cancela. Una respuesta duplicada no crea dos intentos.

### F05, F10 y F15 · Control del gasto

- **F05** proporciona límites locales de CPU, memoria, bytes, tiempo, procesos y concurrencia sin F01. Para gastos compartidos mantiene un libro durable con reservas atómicas por proyecto, actor y ejecución. El controlador de Factory añade el vínculo a Job sin exigirlo al auxiliar local.
- **F10** es la única salida a proveedores de inferencia desde el auxiliar de aprendizaje o un intento delegado. El mediador de confianza conserva las credenciales, valida el destino y la política de datos e impone límites de entrada y salida. Autorizar cada solicitud por identidad, ámbito, generación vigente, ID de petición, modelo y cota de coste. Reservar antes de enviar. La suma de saldo comprometido y gastado debe caber en todos los límites. Sin cota verificable se rechaza el gasto. Aplicar también a reintentos, reparaciones de esquema, subagentes, evaluaciones y candidatos descartados.
- **F15** conecta F10 con la cola y las concesiones. Descontar la cota de cada llamada de la reserva del intento sin duplicar el cargo. Para ambas rutas, si se pierde la respuesta, mantener el compromiso hasta conciliar. No reenviar a ciegas una solicitud con efecto desconocido. La CLI puede sobrepasar `--max-cost` en una llamada en curso y [declarar gasto parcial](../../GUIDE.md#costs-and-context). El saldo del mediador prevalece.
- **Prueba.** Dos solicitudes compiten por el último saldo. Solo una sale. El proveedor omite precio y se pierde la respuesta. Ningún reintento puede gastar el importe retenido. Repetir sin F01 en el auxiliar local y con reanudación en Factory.

### F11 · Retirada de un intento

El [adaptador Python existente](../../tools/sdk/agent.py) sirve de referencia para el protocolo. El lanzador de confianza debe establecer entorno mínimo, directorio personal efímero, configuración autorizada, `--no-save`, descriptores explícitos y rutas permitidas. Aislar también herramientas, procesos descendientes y sesiones desacopladas. Denegar trabajos persistentes, credenciales reales del usuario, hooks y acceso directo a proveedores. Eliminar un PID o un worktree no garantiza la retirada.

Cancelar o perder la concesión bloquea nuevas llamadas y entregas. Retirar el entorno completo antes de liberar capacidad. Si el runner no confirma la destrucción, ponerlo en cuarentena y retener la contabilización pendiente. Comprobar corte abrupto con descendientes, un intento de `detach` y marcadores ficticios. Exigir cero procesos supervivientes, marcadores heredados o cambios al perfil real. Si la plataforma no acredita aislamiento, desactivar la ejecución afectada.

### F13 · Autorizar el árbol exacto

Identificar por contenido y conservar por separado el árbol base, la selección local aprobada por fragmento, el snapshot de entrada, la vista mínima entregada al worker, el diff devuelto y el árbol final reconstruido por un componente de confianza. Construir el snapshot aplicando solo lo seleccionado a la base. Etiquetar los cambios autorizados como **solo contexto** o **incluidos en entrega**. Reconstruir el árbol a publicar sin los de solo contexto y verificar precisamente ese árbol, incluida la composición con otras tareas. Si el candidato necesita un cambio excluido, detener la entrega.

El veredicto y la aprobación se vinculan a la identidad del árbol verificado, base y selección, destino, política y versión del evaluador. Antes de entregar, comparar el árbol reconstruido con el aprobado, revisar revocaciones y exigir la revisión esperada del destino. Si cambian base, política o selección, invalidar la aprobación, reconstruir, verificar y pedir otra decisión. En destinos sin publicación condicional segura, mantener la entrega como artefacto local revisable. Probar dos cambios en un mismo archivo, uno privado, y mover HEAD durante la validación. Solo puede entregarse el contenido permitido que pasó el control.

### F14 · Recuperación y cambio de propietario

Mantener época de autoridad y revocaciones fuera del snapshot restaurable. El emisor de concesiones, el mediador y el publicador exigen una época vigente. Para traspasar control, detener nuevas asignaciones, drenar o retirar intentos, reconciliar operaciones externas, cerrar la época anterior y autorizar al nuevo dueño. En una restauración, invalidar concesiones, credenciales temporales y aprobaciones previas. Recuperar las revocaciones y obligaciones de borrado antes de volver a usar datos.

Sin autoridad independiente disponible, permanecer suspendido hasta resincronización y reautorización explícitas por el operador. En local se admite autoridad bajo control del usuario y separada de la copia, sin servicio externo obligatorio. Si se desconoce el estado del dueño anterior, bloquear acciones con efectos hasta demostrar su retirada. Probar un backup anterior a la revocación de una regla y la reconexión simultánea del controlador previo. Ninguno debe ejecutar, gastar ni publicar con la autoridad caducada.

## Operación segura

- **Presupuesto compartido.** Aplicar los límites de F05 a los intentos, las operaciones aprendidas y sus verificaciones. El aviso L00 usa cotas fijas de lectura, sin lanzar intentos ni exigir F05. Reservar antes de iniciar cada intento. Incluir cuotas por organización, proveedor y Job cuando proceda.
- **Aislamiento.** Crear snapshot mínimo por intento, sin historial futuro, secretos, perfil del usuario, memoria ajena, casos privados ni hooks del checkout. El ejecutor aprendido recibe solo datos acotados, sin shell, red o credenciales. Las comprobaciones del proyecto corren en otro entorno restringido. Si la plataforma no puede garantizarlo, deshabilitar esa ruta y explicar la alternativa.
- **Transferencia.** Transportar al verificador únicamente el parche permitido y su manifiesto. Rechazar rutas absolutas, escapes, enlaces no autorizados, cambios de modos, archivos generados protegidos, binarios, submódulos y diferencias de normalización que excedan la política. Volver a comprobar el árbol resultante. El candidato carece de acceso a la definición de aceptación y al publicador.
- **Estado de Factory.** Persistir proyectos, jobs, intentos, eventos, reservas, decisiones, metadatos de artefactos y entregas. Contenido grande separado por proyecto, con cuotas, caducidad, referencias y limpieza de huérfanos. Escritura temporal, validación, publicación atómica y recuperación tras caída. Migraciones versionadas, copia previa y restauración ensayada. Nunca incorporar datos de ejecución al repositorio por defecto.
- **Privacidad.** Filtro de secretos antes de persistir o compartir. Negar por defecto la captura de conversaciones, razonamiento, variables de entorno y archivos ignorados. Acceso de lectura, ejecución, aprobación, publicación y administración separado. Registrar auditoría mínima, exportar y borrar con propagación a derivados, réplicas y caducidad de copias. Acotar almacenamiento por organización y proyecto.
- **Observabilidad.** Relacionar cada evento con proyecto, política y versiones, además de Job e intento cuando existan. Exponer antigüedad de cola, expiraciones, errores de runner, incertidumbre de coste, estado de verificación, latencia y tasa de abstención. Pausa global por operador y desactivación por proyecto, operación, modelo o conector. Probar pérdida de almacenamiento y restauración sin reabrir entregas.

## Integraciones y alojamiento

| Frontera | Implementación y prueba de compatibilidad |
|---|---|
| GitHub | Instalación con permisos mínimos. Issue o etiqueta autorizada crea intención. Validar eventos, deduplicar, enlazar estados y crear una rama y PR por entrega autorizada. Reconciliar comentarios, revisiones, cierre y nueva base. Evitar ciclos de eventos propios. |
| Linear | Mapear equipo, estado, issue y revisión al mismo Job. Si hay espejo en GitHub, designar fuente canónica y vincular el otro ID. Recibir cancelación y devolver enlace a evidencia. |
| Vercel Board | Adaptador opcional por proyecto. Leer y responder hilos, adjuntar enlaces y solicitar decisiones. Publicar resúmenes saneados con ID estable. El canal lógico no es frontera de autorización. Usar espacios de confianza separados y validar al actor en el controlador. La integración documentada con Agent Factory consulta hilos durante la ejecución. El controlador debe recoger respuestas también sin workers activos y reanudar por F12. Probar dos organizaciones aisladas, duplicados y caída de Board. |
| Vercel Agent Factory | Si otro orquestador posee el trabajo, exponer el agente como worker. Conservar propiedad externa, cancelación y correlación. Validar contra una versión concreta antes de anunciar compatibilidad. La [guía de Board](https://github.com/vercel/board/blob/main/packages/board/docs/03-guides/05-agent-factory.md) documenta discusión y consulta, no garantiza un adaptador para ejecutores propios. |
| Agentes externos | SDK por stdio primero. Adaptadores ACP y MCP con capacidades reducidas. Comprobar [AI SDK Harnesses](https://github.com/vercel/ai/blob/main/content/docs/03-ai-sdk-harnesses/01-overview.mdx) y [Open Factory Spec](https://github.com/warpdotdev/open-factory-spec) en procesos opcionales. Si una interfaz exige dependencias incompatibles, ofrecer el protocolo de proceso y documentar qué queda sin certificar. |
| Runners | Local aislado, contenedor Docker, SSH, VM, Kubernetes, Vercel Sandbox y adaptación del worker existente. Cada destino publica capacidades y límites. Probar instantánea, cancelación, aislamiento, recogida de artefactos, limpieza y coste. No enviar trabajo sensible a un destino sin validar. |
| Equipo | API, servicio autogestionable y opción gestionada. Autenticación, membresía, roles, identidad de runner de corta duración, cuotas, almacenamiento durable por proyecto, TLS, secretos gestionados, auditoría y reconciliación. Arranque por proyecto piloto, prueba de recuperación, soporte de salida y exportación. |

Para cada integración fijar versión, permisos, límites, propietario, ejemplo, prueba de conexión y prueba de desconexión. Distinguir ejecución simulada, comprobación en entorno de prueba autorizado y soporte publicado. Ningún conector es obligatorio para operar localmente.

Certificar cada combinación declarada. La prueba de transporte a un runner remoto no concede salida del contexto a un modelo externo. Para ofrecerla se exige además validar F10 en el recorrido directo (G11) o F15 en el delegado (G10) con el proveedor y perfil correspondientes. Distinguir las credenciales del servicio de integración de las de inferencia. Ninguna llega al código del candidato.
