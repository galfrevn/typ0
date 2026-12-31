# Alpha · Inteligencia que se convierte en software

**Plan de implementación revisado.** Rama `alpha`, plan auditado `df47b85`, base de producto `bfb6daa534b2dd88b8367db5b3311a541aa86d83`. Este directorio documenta el diseño, la evidencia previa y el trabajo pendiente. La presencia de un contrato o una pantalla aquí no significa que ya esté implementado.

Queremos que una corrección hecha hoy evite trabajo y errores en tickets futuros, incluso cuando cambien la sesión, el modelo o el agente. El proyecto conserva las operaciones que demostraron ser útiles y sabe retirar las que perdieron validez. El usuario empieza programando en la terminal y puede delegar un backlog con los mismos criterios de calidad.

**Primer resultado para el usuario.** Una sola corrección explícita permite proponer un aviso de solo lectura. El usuario revisa la condición, el caso que debe ignorar y el permiso. La próxima vez puede detectar el error sin abrir una fábrica ni habilitar ediciones automáticas.

**La unidad de valor es una tarea nueva resuelta correctamente.** Una entrega puede producir dos cambios independientes. Uno modifica el producto. El otro propone mejorar la manera de construirlo. Aceptar el primero nunca habilita el segundo.

## Cómo usar este plan

| Documento | Para qué abrirlo |
|---|---|
| [Producto y experiencia](producto.md) | Posicionamiento, distribución, recorrido en la terminal, web, ejemplos y vídeo de lanzamiento. |
| [Arquitectura y contratos](arquitectura.md) | Límites de procesos, protocolo, almacenamiento, permisos, verificación, concurrencia y despliegue. |
| [Aprendizaje y ejecución](aprendizaje.md) | Modelo simbólico, síntesis, predicción, especulación, evolución, binarios y transferencia entre modelos. |
| [Programa de ejecución](programa.md) | Cómo abrir los primeros frentes, repartir archivos, integrar y resolver bloqueos. |
| [Backlog importable](tareas.csv) | Una fila por paquete de trabajo con ID, dependencias, superficie, responsabilidad, resultado y prueba de aceptación. |
| [Validación y lanzamiento](validacion.md) | Ensayos, comparaciones, economía, seguridad, criterios de promoción y retirada. |
| [Resolución de la auditoría](auditoria/resolucion.md) | Trazabilidad de seis bloqueos y diez correcciones, decisiones de revisión y pruebas pendientes. Incluye el [informe original](auditoria/revision.md) con los datos del historial. |
| [Estudio de memoria](investigacion/memoria.md) y [estudio de fábricas](investigacion/fabrica.md) | Papers, competidores, pilotos locales, datos, límites y referencias originales. |

## Primer despacho

El [programa](programa.md#primer-despacho) tiene **106 paquetes de trabajo, siete puntos de partida y ocho canales de entrega**. C01 prepara copias y mediciones. C02 fija el protocolo. C03 define permisos. C04 custodia el examen. C05 prueba la experiencia. C06 mide recurrencia local. E01 fija cómo comparar. Se pueden distribuir ahora mismo. La consulta incluida en el programa calcula qué queda desbloqueado, detecta ámbitos de escritura compartidos y permite filtrar por objetivo.

| Resultado independiente | Objetivo para el equipo | Qué no lo bloquea |
|---|---|---|
| Primer aviso local | G00 → PA1 | Historial, síntesis, proveedores y cola. |
| Operación en copia | G01 → PA2 | Fábrica, avisos, exportación nativa y estudio global. |
| Delegación local | G05 → PF0 | Aprendizaje, credenciales externas y conectores. |
| Aprendizaje y delegación juntos | G06 → PF1 | Cloud, tablero, especulación y comparación pública. |
| Agente base, equipo, web y servicio gestionado | PA0, PT0, PW0 y PS0 | Certificaciones de destinos ajenos al perfil que se entrega. |

El alcance contiene asimismo conectores, optimizaciones, estudios y material de lanzamiento. Cada certificación cubre la combinación ensayada. **Estar implementado, estar autorizado para actuar y haber demostrado ahorro son tres estados distintos.** P04 conserva el inventario completo y los resultados negativos. Los responsables de cada canal deciden qué versión pueden distribuir con evidencia vigente.

## Decisiones que gobiernan el trabajo

1. **Un producto.** El harness conserva su uso inmediato desde la terminal. Aprender es una capacidad oficial que el usuario habilita por proyecto. Factory es un modo opcional que se activa bajo demanda. El chat básico funciona sin cuenta propia, servicio residente ni configuración de una fábrica.
2. **Un contrato común.** Una conversación puede convertirse en tarea conservando intención, base y permisos. La terminal, el SDK, los conectores y la web se apoyan en los mismos eventos. Cada tarea delegada tiene un único coordinador.
3. **Conocimiento portable.** Guardar mapa, decisiones y programas versionados con procedencia. El código nativo es un derivado local regenerable. El conocimiento autorizado se puede compartir sin transportar chats, credenciales ni ejecutables opacos.
4. **Autonomía graduada.** Observar, proponer, ejecutar en copia, abrir PR. Cada paso requiere su propia autorización. La integración en la rama protegida y el despliegue del código del usuario siguen en manos del responsable.
5. **Comparar contra lo mejor disponible.** Si un generador existente resuelve mejor el trabajo, usarlo. Una regla puede perder, quedar en observación o retirarse. Registrar también los fallos y el coste de aprender.
6. **Distribución honesta.** El tamaño anunciado corresponde al agente base. Medir y publicar aparte los componentes opcionales, almacenamiento, consumo agregado y coste de infraestructura.

## Qué tiene que pasar de punta a punta

En una copia de estudio, un equipo corrige la visibilidad de un comando. El usuario aprueba un aviso local. En una familia con suficientes usos futuros, el agente aprende de cambios finales aceptados y casos independientes. Una operación candidata supera casos independientes, se autoriza en ese proyecto y se reutiliza en tickets inéditos. Otro modelo puede usarla. Ante una ambigüedad, la fábrica termina el intento de lectura y pide el dato que falta. Solo una respuesta vigente permite un nuevo intento de edición. Si desaparece una tabla a mitad del trabajo, descarta el parche dependiente, conserva evidencia aún válida y vuelve a verificar. El revisor recibe el diff, sus pruebas y el coste real. Puede aprobar el producto, revocar la regla y reconstruir toda la decisión.

Demostrar el recorrido combinado desde la terminal, la cola local y un entorno remoto autorizado. Probar también cada capacidad aislada. El historial de comandos sirve para invalidación y el registro de pruebas para contrastar una regla manual. La evidencia de ahorro debe proceder de tareas nuevas. El [programa](programa.md) distingue la primera integración de la cobertura completa. **El alcance incluye web, servicio gestionado, ejecución remota, interoperabilidad y evaluación pública.** Ningún hito depende de un número de horas. Se avanza cuando pasan las pruebas correspondientes.

## Punto de partida

Ya existen [comandos y subagentes](../../GUIDE.md), [SDK y eventos](../../tools/sdk/README.md), [ejecución remota](../../tools/remote/README.md), [worker de ejemplo](../../tools/worker/README.md), [extensiones](../../tools/extensions/README.md) y [reutilización de parches exactos](../../tools/repair.sh). Falta conectar esas piezas con un coordinador durable, conocimiento ejecutable, evaluación independiente e interfaces de supervisión. El piloto del historial encontró señales útiles para precargar contexto y abstenerse. Todavía no midió el ahorro de una fábrica funcionando.
