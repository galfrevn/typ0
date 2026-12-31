# Arquitectura y contratos de integración

Decisiones de diseño para implementar. Todos los nombres de eventos de Factory en este documento son propuestos. La compatibilidad con la CLI y el SDK existentes es obligatoria.

## Límite entre componentes

```mermaid
flowchart TD
  T[Terminal y SDK] --> H[Harness actual]
  T --> Q[Coordinador local o remoto]
  I[GitHub y Linear] --> Q
  W[Web] --> Q
  B[Board] <--> Q
  Q --> R[Runner aislado por intento]
  R --> H
  H <--> L[Ejecutor de operaciones]
  L <--> M[Modelo simbólico por proyecto]
  R --> D[Diff de candidato]
  D --> V[Verificador independiente]
  V --> Q
  Q --> P[Revisión de producto y PR]
  P --> A[Aprendizaje en sombra]
  A --> G[Revisión de la operación]
  G --> M
```

**Ruta inmediata.** Con todo apagado se conserva el bucle actual. Con aprendizaje activo, un proceso auxiliar de confianza consume entradas estructuradas, produce propuestas y termina cuando queda inactivo. Puede usarse con una sola conversación. Un error permite seguir con el agente normal si hay permisos y presupuesto.

**Ruta delegada.** Un controlador separado recibe trabajo, reserva presupuesto, prepara copias, inicia procesos del agente y conserva el estado. Se ejecuta en primer plano o como servicio seleccionado. La CLI se conecta mediante un cliente pequeño. Remoto y local utilizan el mismo contrato. Nunca compiten por la misma cola. Un traslado de propiedad exige detener nuevas asignaciones, drenar trabajos, transferir un checkpoint y cambiar la generación del coordinador.

**Decisión de implementación.** Usar Blood para el puente de la CLI y la ejecución restringida de operaciones. Implementar el coordinador de referencia fuera del binario con biblioteca estándar de Python y el protocolo del SDK. Almacén local SQLite del entorno estándar, si está disponible, con un escritor y transacciones por transición. Verificar disponibilidad al activar el componente y ofrecer ejecución alojada donde falte. El proceso de la terminal nunca importa Python. La web usa las herramientas existentes del sitio. Mantener el contrato de persistencia independiente del motor para el servicio gestionado. Estas elecciones son propuestas, sujetas a la prueba de empaquetado inicial. Sin dependencias nuevas ni ampliaciones de la superficie C.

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

Ejemplo conceptual de tarea ya autorizada. Los valores de revisión y referencias se resuelven antes de aceptar el trabajo. Los clientes externos solo envían el objetivo y sus referencias permitidas. El servidor fija identidad, presupuesto máximo y política.

```json
{
  "v": 1,
  "job_id": "j86",
  "project_id": "cli",
  "origin": {"source": "github", "object": "issue-86", "revision": "r2"},
  "objective": "Registrar el comando interno /inspect ya implementado",
  "base": {"revision": "bfb6daa534b2dd88b8367db5b3311a541aa86d83", "snapshot": "snap-86"},
  "scope": {"read": ["src/"], "write": ["src/commands.blood"], "publish": "review"},
  "policy_ref": "project-policy-7",
  "acceptance_ref": "command-visibility-3",
  "memory_ref": "library-18",
  "depends_on": [],
  "limits": {"workers": 2, "attempts": 3, "seconds": 900, "cost_microusd": 500000}
}
```

Este ejemplo acota el trabajo al registro del comando. Si falta su lógica o se necesita otro archivo, pedir ampliar alcance en una revisión separada. Las cifras del ejemplo son ilustrativas y no fijan el calendario del proyecto.

| Objeto | Identidad y contenido mínimo |
|---|---|
| Proyecto | Organización, repositorio canónico e instalación confiable, política, regiones, permisos, presupuesto y retención. No derivar confianza únicamente de una URL del checkout. |
| Job | Identificador estable, revisión de petición y origen, objetivo, dependencias, base, snapshot de cambios elegidos, alcance, modelo permitido, límites, escenarios públicos y referencias de política. El evaluador oculto queda en el coordinador. |
| Attempt | Job, número, candidato, padre, generación de asignación, propietario, expiración, modelo o receta, workspace, supuestos, reserva, consumo real, causa de salida. |
| Event | Versión, ID, proyecto, job, intento opcional, secuencia monotónica por job, actor, tipo, hora y referencia a contenido saneado. Ordenar por secuencia. |
| Candidate | Base y entradas identificadas por contenido, versión de operación, diff limitado, artefactos permitidos, dependencias efectivamente usadas y supuestos pendientes. |
| Verdict | Candidato, revisión, versión del escenario y del entorno, resultados separados de producto, preservación e infraestructura, coste y evidencia accesible según rol. |
| Decision | Acción, actor verificado, permiso, objeto y versión exactos, motivo, vigencia, ID idempotente. Una decisión de aprendizaje se registra fuera del historial de aprobación del PR. |
| Delivery | Destino, identidad estable de publicación, diff, estado, referencia remota y última reconciliación. Una entrega local es un artefacto revisable. |
| Operation | Contrato de [aprendizaje](aprendizaje.md), manifiesto de dependencias, ejemplos, métricas, procedencia, versión anterior y estado de autorización. |

**Comandos de control.** Crear, consultar, seguir desde secuencia, pausar, responder, reanudar, cancelar, reintentar, aprobar publicación y revocar. Cada mutación lleva identidad, clave de idempotencia y revisión esperada. Una aprobación incluye la huella del candidato y de la base. Un conflicto devuelve la versión actual sin ejecutar la acción.

**Eventos mínimos.** `job.accepted`, `attempt.leased`, `attempt.progress`, `operation.selected`, `operation.abstained`, `candidate.ready`, `evidence.stale`, `decision.required`, `verification.finished`, `delivery.recorded`, `learning.proposed`, `job.closed`. Emitir estado y motivo en cada transición. La web y la TUI reconstruyen desde snapshot más eventos posteriores. Recuperar huecos desde el último cursor confirmado.

## Ciclo y fallos

1. **Admisión.** Deduplicar por proyecto, fuente, objeto y revisión. Una edición relevante crea una nueva revisión y deja sin efecto aprobaciones previas. Rechazar ciclos en el grafo de dependencias. Registrar presupuesto y cancelar descendientes incompatibles al cambiar un padre.
2. **Asignación.** Pasar de `queued` a `running` mediante una transacción de reserva y una concesión temporal renovable. El worker presenta su generación en cada resultado. Vencida la concesión, reconciliar, liberar recursos confirmados y reasignar con generación superior. Un worker tardío no puede publicar.
3. **Ejecución.** Capturar eventos `start`, `text`, `tool_start`, `tool_end`, `result`. Los textos y labels son efímeros por defecto. Validar estado del proceso y resultado final único. Manejar salida temprana sin evento, señal, stream truncado, bloqueo por permisos, cancelación y proveedor sin precios. El estado `ok` no sustituye un veredicto.
4. **Control.** En `waiting_input` guardar la duda mínima y soltar el worker. En `paused` detener admisión y definir si se drenan o cancelan intentos. Al reanudar comprobar base, permisos, biblioteca y saldo. En cancelación cortar el árbol de procesos, rechazar eventos tardíos y conciliar reservas. Volver a intentar fallos transitorios con espera creciente y límite. Un rechazo de producto exige cambiar el candidato.
5. **Validación.** `verifying` ejecuta controles sobre copia limpia. Un cambio de base obliga a recomponer el diff y verificar el resultado. Una tarea dependiente cruza esta barrera también sobre la combinación final. Fallos de infraestructura no puntúan como éxito ni como contraejemplo.
6. **Entrega.** `reviewable` requiere evidencia vigente. Publicar solo con permiso de destino. Guardar intención de publicación en la misma transacción que el evento y reconciliar antes de repetir una petición cuyo resultado se desconoce. Buscar rama y PR por clave estable. Si persiste la incertidumbre, pedir revisión. Finales explícitos `delivered`, `failed`, `cancelled` y `superseded`. Un PR abierto no implica aceptación del producto.
7. **Recuperación.** Reiniciar desde checkpoint y diario. Reanudar desde una fase reproducible, sin suponer que el modelo conserva una sesión. Reconciliar entregas, facturación y procesos huérfanos antes de lanzar más trabajo. Una cancelación posterior a la publicación registra el efecto ya ocurrido.

## Operación segura

- **Presupuesto compartido.** Reservar antes de iniciar cada intento, incluidas ramas descartadas, aprendizaje y verificaciones. Cuotas por proyecto, proveedor, organización y job. Limitar tokens, pasos, CPU, memoria, tiempo, bytes y concurrencia. Si el coste es desconocido, marcarlo, aplicar cota máxima verificable o detener la ruta de pago. Evitar usar el límite reportado por el proveedor como única barrera.
- **Aislamiento.** Crear snapshot mínimo por intento, sin historial futuro, secretos, directorio personal, memoria ajena, casos privados ni hooks del checkout. El controlador de confianza media las llamadas al modelo. El ejecutor aprendido recibe solo datos acotados, sin shell, red o credenciales. Las comprobaciones del proyecto corren en otro entorno restringido. Si la plataforma no puede garantizarlo, deshabilitar esa ruta y explicar la alternativa.
- **Transferencia.** Transportar al verificador únicamente el parche permitido y su manifiesto. Rechazar rutas absolutas, escapes, enlaces no autorizados, cambios de modos, archivos generados protegidos, binarios, submódulos y diferencias de normalización que excedan la política. Volver a comprobar el árbol resultante. El candidato carece de acceso a la definición de aceptación y al publicador.
- **Estado.** Persistir proyectos, jobs, intentos, eventos, reservas, decisiones, metadatos de artefactos y entregas. Contenido grande separado por proyecto, con cuotas, caducidad, referencias y limpieza de huérfanos. Escritura temporal, validación, publicación atómica y recuperación tras caída. Migraciones versionadas, copia previa y restauración ensayada. Nunca incorporar datos de ejecución al repositorio por defecto.
- **Privacidad.** Filtro de secretos antes de persistir o compartir. Negar por defecto la captura de conversaciones, razonamiento, variables de entorno y archivos ignorados. Acceso de lectura, ejecución, aprobación, publicación y administración separado. Registrar auditoría mínima, exportar y borrar con propagación a derivados, réplicas y caducidad de copias. Acotar almacenamiento por organización y proyecto.
- **Observabilidad.** Relacionar cada evento con job, intento, política y versiones. Exponer antigüedad de cola, expiraciones, errores de runner, incertidumbre de coste, estado de verificación, latencia y tasa de abstención. Pausa global por operador y desactivación por proyecto, operación, modelo o conector. Probar pérdida de almacenamiento y restauración sin reabrir entregas.

## Integraciones y alojamiento

| Frontera | Implementación y prueba de compatibilidad |
|---|---|
| GitHub | Instalación con permisos mínimos. Issue o etiqueta autorizada crea intención. Validar eventos, deduplicar, enlazar estados y crear una rama y PR por entrega autorizada. Reconciliar comentarios, revisiones, cierre y nueva base. Evitar ciclos de eventos propios. |
| Linear | Mapear equipo, estado, issue y revisión al mismo Job. Si hay espejo en GitHub, designar fuente canónica y vincular el otro ID. Recibir cancelación y devolver enlace a evidencia. |
| Vercel Board | Adaptador opcional por proyecto. Leer y responder hilos, adjuntar enlaces y solicitar decisiones. Publicar resúmenes saneados con ID estable. Separar ámbitos de confianza. El controlador mantiene el seguimiento y la reanudación. Simular duplicados y caída del servicio. |
| Vercel Agent Factory | Si otro orquestador posee el trabajo, exponer el agente como worker. Conservar propiedad externa, cancelación y correlación. Validar contra una versión concreta antes de anunciar compatibilidad. La [guía de Board](https://github.com/vercel/board/blob/main/packages/board/docs/03-guides/05-agent-factory.md) documenta discusión y consulta, no garantiza un adaptador para ejecutores propios. |
| Agentes externos | SDK por stdio primero. Adaptadores ACP y MCP con capacidades reducidas. Comprobar [AI SDK Harnesses](https://github.com/vercel/ai/blob/main/content/docs/03-ai-sdk-harnesses/01-overview.mdx) y [Open Factory Spec](https://github.com/warpdotdev/open-factory-spec) en procesos opcionales. Si una interfaz exige dependencias incompatibles, ofrecer el protocolo de proceso y documentar qué queda sin certificar. |
| Runners | Local aislado, contenedor Docker, SSH, VM, Kubernetes, Vercel Sandbox y adaptación del worker existente. Cada destino publica capacidades y límites. Probar instantánea, cancelación, aislamiento, recogida de artefactos, limpieza y coste. No enviar trabajo sensible a un destino sin validar. |
| Equipo | API, servicio autogestionable y opción gestionada. Autenticación, membresía, roles, identidad de runner de corta duración, cuotas, almacenamiento durable por proyecto, TLS, secretos gestionados, auditoría y reconciliación. Arranque por proyecto piloto, prueba de recuperación, soporte de salida y exportación. |

Para cada integración fijar versión, permisos, límites, propietario, ejemplo, prueba de conexión y prueba de desconexión. Distinguir ejecución simulada, comprobación en entorno de prueba autorizado y soporte publicado. Ningún conector es obligatorio para operar localmente.
