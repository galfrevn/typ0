# Revisión crítica de Alpha

**Base revisada** · `alpha@df47b85` · Historial de producto hasta `bfb6daa` · Tres revisores especializados y un contraste independiente. Archivo histórico. Las referencias de línea corresponden a la versión anterior. La [resolución de los hallazgos](resolucion.md) indica qué cambió en el plan vigente y qué falta probar.

**Decisión recomendada.** Mantener todos los frentes como posibilidades de entrega. Separar la prueba de aprendizaje, la automatización de trabajo y el servicio gestionado. El valor de una corrección tiene que aparecer en la próxima tarea relevante, aunque nunca vuelva a repetirse lo suficiente para automatizar una edición.

En las referencias de este informe, los documentos del plan viven en `plans/alpha/`. Las líneas corresponden a la revisión indicada. Los cálculos se hicieron leyendo el historial y datos locales. Las pruebas de integración que se proponen aún no se ejecutaron.

## Seis bloqueos antes de escalar

| Qué falla | Evidencia y efecto | Corrección y criterio de salida |
|---|---|---|
| 1. El caso elegido agota su vida útil | `aprendizaje.md:58-63`, `validacion.md:28`. Ocho revisiones con altas antes de retirar la tabla. Tres de entrenamiento y cinco posteriores dejan cero altas elegibles. | C06 debe contar reutilizaciones por proyecto, operación y versión de esquema **después** de la primera fecha de elegibilidad. Exigir beneficio acumulado positivo en tareas inéditas para justificar automatizar la familia. Conservar el caso original para invalidación. |
| 2. Un PR entregado puede enseñar un cambio rechazado | `arquitectura.md:80-96`, `aprendizaje.md:58`. El plan distingue publicación de aceptación, pero el protocolo no define cómo reconciliar el cambio del revisor, un squash o una reversión. | Añadir hechos de revisión, corrección, aceptación y reversión con ID estable, actor, árbol final, fragmento y versión. Mantener autorización de aprendizaje separada. Editar el PR, integrar con squash, duplicar el evento y revertirlo. Se aprende una vez del resultado autorizado y se retira la evidencia revocada. |
| 3. El worker no puede conducir el diálogo prometido | `arquitectura.md:93`, `src/agent.blood:1179-1184`, `src/ask.blood:217-218`, `tools/sdk/agent.py:18-25`. El modo headless excluye la pregunta interactiva, rechaza permisos y cierra la entrada. | F02 debe admitir resultado tipado `needs_input` con `--schema`. El controlador valida antes de cualquier edición, guarda lo pendiente, libera el proceso y reanuda con un nuevo intento. En #86, exigir una pregunta, cero publicaciones prematuras y revalidación si cambió la base. Una respuesta de producto no concede permisos. |
| 4. Cancelar un proceso no asegura cancelar el intento | `tools/sdk/agent.py:18-36`, `src/agent.blood:2874-2883`, `csrc/proc.c:332,365`. El adaptador actual permite herencia de entorno. Existen trabajos desacoplados y sesiones distintas. | F03 y F06 deben incluir entorno mínimo explícito, perfil efímero, `--no-save`, prohibición de trabajos fuera del aislamiento y retirada comprobada del entorno de ejecución. Probar cierre brusco con descendientes y marcadores ficticios. Cero supervivientes y cero datos en el perfil real. |
| 5. Falta la pieza que impone el gasto | `arquitectura.md:100-101`, `tareas.csv:10-14`, `GUIDE.md:100`, `src/ask.blood:485-508`. Hay reservas por intento. El CLI admite sobrepasar el límite con llamadas en curso y puede registrar coste parcial. | Asignar una tarea de mediación de inferencia antes de F06 de pago. Reservar una cota por solicitud y reintento, sin credenciales directas en el worker. Con precio desconocido, mantener el compromiso pendiente o rechazar la llamada. Probar dos workers con saldo para uno y una respuesta perdida. |
| 6. El plan permite confundir programación manual con aprendizaje | `tareas.csv:26-31,56`. Las familias pueden construirse sin el sintetizador. El piloto C/Blood usó una condición humana y el método manual ganó 34 a 33. La integración de componentes por sí sola no identifica quién resolvió la tarea. | Congelar capacidades generales antes de mostrar el proyecto de prueba. Comparar el mismo ejecutor, selector y generadores con y sin síntesis. Registrar por fragmento qué se dedujo y qué venía escrito. Exigir mejora sobre tickets nuevos con parámetros no extraídos de la solución. |

## Lo que muestran los datos

### 1. Comandos y coste de esperar

[Detalle por revisión](comandos.csv). Se comparó la tabla de nombres entre revisiones consecutivas del primer progenitor. Durante la vigencia de `PARSE_NAMES` hubo nueve nombres nuevos repartidos en ocho revisiones. Tomar cada revisión como una oportunidad independiente evita contar dos comandos del mismo cambio como dos experiencias distintas. La octava alta llegó en `17a1e77`. La siguiente modificación del archivo en `569fce4` retiró la tabla. Incluso otorgando los diez negativos exigidos, no queda otra alta en ese esquema. Si se dispusiera de otras fuentes de ejemplos independientes, habría que estimar la fecha real de activación con esos datos.

Después del cambio, solo `1b9992e` añadió comandos al archivo hasta la base estudiada. Sus cinco altas son parte de una sola revisión. La tabla compartida de parser, menú y ayuda en `src/commands.blood:35-37,79-84,105-115` tampoco representa el supuesto de visibilidad interna de la demo. Y `/export` ya existe. Usar un escenario de estudio explícito con nombres libres.

**Mejora de producto.** Una corrección puede proponer inmediatamente una comprobación de solo lectura. Al aprobarla, aplicarla al siguiente diff pertinente mostrando la línea y el contraejemplo. La edición automática conserva umbrales independientes. Medir errores repetidos evitados y también falsas alarmas, tiempo de revisión y coste de las comprobaciones. No contar como ahorro una advertencia que nadie necesitó.

### 2. Una segunda familia real y un control barato

[Observaciones de registro](registros.csv). En `tools/ci/smoke.c:1870-1884`, recorrer cronológicamente el primer progenitor y separar la tabla `CASES` antes de extraer funciones nuevas con forma `static void nombre(void)`. Ignorar la creación inicial de la tabla. Se observaron 34 revisiones con altas. Separar las primeras ocho con altas para usar el mismo punto de corte optimista del ensayo anterior. En las 26 restantes hubo 39 altas.

Una regla manual que sustituye guiones bajos por guiones en el nombre de la función acertó **36 de 39** pares de nombre y función. En **23 de 26** revisiones con altas acertó el conjunto completo de pares añadidos. Las excepciones fueron `pull_request → pr`, `connect_server → connect` y `web_search → search`.

El estudio se diseñó después de inspeccionar el repositorio. Mide coincidencia retrospectiva de pares, sin inferencia, compilación ni comprobación del orden, condiciones de plataforma o semántica. La extracción no encontró funciones candidatas sin registro durante ese tramo. No aporta los negativos requeridos ni valida una regla de edición. Este material ya está visto y sirve para desarrollo. La siguiente prueba debe incluir casos inéditos, alias y funciones auxiliares que nunca deban registrarse, en otro conjunto. Si gana una comprobación simple, distribuir esa comprobación.

### 3. Sensibilidad económica

[Sensibilidad por tarea](sensibilidad.csv). Fuente local no versionada `build/bench/iteraciones/intentos.csv`, lote `finals`, 26 tareas, tres pasadas. Confirmados los totales históricos de `validacion.md:12-24`. El perfil intermedio multiplica el coste por éxito de V15 por 0,8935 y lo compara con el coste observado de Pi. Un signo negativo en la tabla significa menor coste proyectado de V15.

| Escenario | V15 histórico por éxito, USD | Pi histórico por éxito, USD | Diferencia proyectada |
|---|---:|---:|---:|
| Todos los casos | 0,0025430 | 0,0024778 | −8,30 % |
| Se retira solo raman-fitting de ambos brazos como sensibilidad | 0,0016468 | 0,0014444 | +1,87 % |

Ese caso concentra el 36,1 % y 41,7 % de los gastos respectivos. Mantenerlo en el cálculo principal. La inversión del signo muestra que usar esa tabla como predicción comercial es frágil. El experimento de aprendizaje sigue pendiente.

## Diez correcciones antes de ampliar el alcance operativo

1. **Grafo y distribución.** En `tareas.csv:57-64` G01 requiere 31 predecesores transitivos, entre ellos F01 a F09, sin C06 ni C07. G02 requiere 43, incluido L12. P04 requiere los otros 62. Conservar el hito de integración total y añadir puertas separadas para capacidad local, equipos y plataforma gestionada. Comprobar que, sin credenciales de Board, se puede publicar una versión local validada.
2. **Idempotencia.** En `aprendizaje.md:37,54`, mover la condición de nombre libre a la rama de inserción. Una definición equivalente devuelve `unchanged`, una colisión devuelve abstención y solo una ausencia permite insertar. Probar las tres posibilidades en la misma base.
3. **Árbol verificado.** En `arquitectura.md:60,75-84,94-95` y `producto.md:60`, fijar árbol de partida, fragmentos locales autorizados, resultado verificado y árbol a publicar. Un cambio de HEAD o de la selección invalida la aprobación. Probar dos modificaciones del mismo archivo y excluir la privada.
4. **Recuperación.** En `arquitectura.md:29,91-96`, restaurar un backup antiguo podría reactivar permisos revocados. Mantener autoridad independiente de los snapshots o invalidar todas las asignaciones previas y exigir resincronización. Probar restauración y reconexión simultánea del dueño anterior.
5. **Optimismo.** En `aprendizaje.md:73-77` falta la fuente fiable de la firma provisional. `src/ask.blood:456-464` expone etiquetas y estadísticas. Solicitar intención estructurada o extraerla desde una copia estable y limitar a ruta secuencial cuando falte. Medir trabajo desechado y latencia de extremo a extremo.
6. **Preparación de worktrees.** `programa.md:77` presupone instrucciones que no viajan en Git. `.gitignore:5-6` excluye las guías locales y las reglas del agente. Entregar el conjunto autorizado y versionado por un canal confiable. Verificar desde una copia limpia antes de editar Blood.
7. **Empaquetado.** En `producto.md:29-33`, `arquitectura.md:31` y C07, comprobar instalación limpia offline, aprendizaje por separado, controlador con Python y SQLite, reinicio, desinstalación y coste real de cada perfil. Fallar solo la capacidad no soportada en esa plataforma. El tamaño de la CLI no cubre el sistema completo.
8. **Evaluación.** Definir oportunidades antes de enrutar. Incluir todos los tickets asignados, abstenciones, fallbacks, correcciones humanas y llamadas que dedujeron parámetros. Separar el verificador operativo, la selección de recetas y el examen final sellado. Un caso usado para ajustar un método sale del conjunto final.
9. **Precisión estadística.** Las 5.760 ejecuciones previstas en `validacion.md:35-36` no son 5.760 casos independientes. Con 240 pares independientes, 10 % de discordancia hipotética y efecto cero, el semiancho aproximado de un intervalo bilateral al 95 % es 1,96 × √(0,10/240), unos 4 puntos. El margen objetivo es 2. Estimar discordancia y agrupación en desarrollo. Nueve de los doce negativos del piloto C/Blood proceden de una sola revisión. Informar incertidumbre antes de promover.
10. **Servicios externos.** La [integración documentada de Board con Agent Factory](https://github.com/vercel/board/blob/main/packages/board/docs/03-guides/05-agent-factory.md) consulta hilos durante la ejecución. La respuesta por sí sola no despierta workers, y un canal lógico no constituye una frontera de acceso. Probar reanudación sin workers activos y aislamiento entre dos equipos. Mantener publicación y decisiones autorizadas en el controlador.

## Qué construir primero

- **En paralelo desde el inicio.** C06 con vida útil y ejemplos negativos, C02 con estados de decisión y aceptación, C03 con fronteras de ejecución, E01 con población fija y C01 con arranque reproducible. Trabajar en prototipos independientes sin bloquear el primer contraste.
- **Primer hito de valor.** Leer un cambio corregido y ofrecer una comprobación revisable. Comparar en orden temporal contra instrucciones de texto, una comprobación manual y el mismo sistema sin aprendizaje. Probar un ticket inédito con otro modelo y un cambio de contrato que obligue a abstenerse. No requiere cola, servicio cloud ni exportador nativo.
- **Segundo hito.** Generar una operación para los casos que justifiquen el gasto. Ejecutar mediante intérprete restringido, en sombra y después con autorización. Probar recuperación, costes y revisión del árbol exacto. Medir gasto acumulado hasta caducar.
- **Tercer hito.** Integrar un origen de trabajo y un destino aislado, verificación externa, pausa, respuesta, cancelación y un único PR. Habilitar otros conectores, web, servicio de equipo y despliegue gestionado mediante certificaciones independientes.
- **Habilitación por evidencia.** Compilación nativa si vence al intérprete ya cargado o resuelve distribución offline. Coediciones solo para ordenar lecturas, con control de frecuencia. Especulación si reduce tiempo crítico sin degradar coste y calidad. Mantener las capacidades que pierdan en la comparativa como experimentos documentados.

## Diferenciación

[Warp](https://docs.warp.dev/factories/measure-and-improve/self-improvement/) ya agrupa fallos y propone mejoras revisables. [T3 Code](https://t3.codes/docs/workflows) ofrece flujos con estado, pausa y reanudación. La [extensión comunitaria de Pi](https://pi.dev/packages/pi-continuous-learning?type=extension) aprende convenciones de proyecto y las recupera para el modelo. Son antecedentes documentados, sin comparativa directa en esta auditoría.

La demostración diferenciadora sería permitir que otra persona inspeccione el origen de una operación, cambie de modelo, compruebe una subtarea con la inferencia desconectada y provoque una excepción que frene una edición indebida. Publicar cuántas veces ayudó, cuántas veces molestó y cuánto ahorró después de todos sus gastos.
