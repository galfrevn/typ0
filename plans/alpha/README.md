# Alpha · Inteligencia que se convierte en software

**Plan de implementación completo.** Rama `alpha`, base `bfb6daa534b2dd88b8367db5b3311a541aa86d83`. Este directorio documenta el diseño, la evidencia previa y el trabajo pendiente. La presencia de un contrato o una pantalla aquí no significa que ya esté implementado.

Queremos que una corrección hecha hoy evite trabajo y errores en tickets futuros, incluso cuando cambien la sesión, el modelo o el agente. El proyecto conserva las operaciones que demostraron ser útiles y sabe retirar las que perdieron validez. El usuario empieza programando en la terminal y puede delegar un backlog con los mismos criterios de calidad.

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
| [Estudio de memoria](investigacion/memoria.md) y [estudio de fábricas](investigacion/fabrica.md) | Papers, competidores, pilotos locales, datos, límites y referencias originales. |

**Para empezar**, abrir el [primer despacho](programa.md#primer-despacho). Los seis paquetes iniciales cubren base técnica, protocolo, seguridad, evaluación, producto y frecuencia de oportunidades. Los demás se habilitan al aceptar sus dependencias.

## Decisiones que gobiernan el trabajo

1. **Un producto.** El harness conserva su uso inmediato desde la terminal. Aprender es una capacidad oficial que el usuario habilita por proyecto. Factory es un modo opcional que se activa bajo demanda. El chat básico funciona sin cuenta propia, servicio residente ni configuración de una fábrica.
2. **Un contrato común.** Una conversación puede convertirse en tarea conservando intención, base y permisos. La terminal, el SDK, los conectores y la web se apoyan en los mismos eventos. Cada tarea delegada tiene un único coordinador.
3. **Conocimiento portable.** Guardar mapa, decisiones y programas versionados con procedencia. El código nativo es un derivado local regenerable. El conocimiento autorizado se puede compartir sin transportar chats, credenciales ni ejecutables opacos.
4. **Autonomía graduada.** Observar, proponer, ejecutar en copia, abrir PR. Cada paso requiere su propia autorización. La integración en la rama protegida y el despliegue del código del usuario siguen en manos del responsable.
5. **Comparar contra lo mejor disponible.** Si un generador existente resuelve mejor el trabajo, usarlo. Una regla puede perder, quedar en observación o retirarse. Registrar también los fallos y el coste de aprender.
6. **Distribución honesta.** El tamaño anunciado corresponde al agente base. Medir y publicar aparte los componentes opcionales, almacenamiento, consumo agregado y coste de infraestructura.

## Qué tiene que pasar de punta a punta

Un equipo corrige la visibilidad de un comando. El agente aprende de ese ejemplo y de otros cambios aprobados. Una operación candidata supera casos independientes, se autoriza en ese proyecto y se reutiliza en tickets inéditos. Otro modelo puede usarla. En una tarea ambigua pide una sola decisión. Si desaparece una tabla a mitad del trabajo, descarta el parche dependiente, conserva evidencia aún válida y vuelve a verificar. El revisor recibe el diff, sus pruebas y el coste real. Puede aprobar el producto, revocar la regla y reconstruir toda la decisión.

El mismo recorrido debe funcionar desde una terminal, desde la cola local y desde un entorno remoto autorizado. El [programa](programa.md) distingue la primera integración de la cobertura completa. **El alcance incluye web, servicio gestionado, ejecución remota, interoperabilidad y evaluación pública.** Ningún hito depende de un número de horas. Se avanza cuando pasan las pruebas correspondientes.

## Punto de partida

Ya existen [comandos y subagentes](../../GUIDE.md), [SDK y eventos](../../tools/sdk/README.md), [ejecución remota](../../tools/remote/README.md), [worker de ejemplo](../../tools/worker/README.md), [extensiones](../../tools/extensions/README.md) y [reutilización de parches exactos](../../tools/repair.sh). Falta conectar esas piezas con un coordinador durable, conocimiento ejecutable, evaluación independiente e interfaces de supervisión. El piloto del historial encontró señales útiles para precargar contexto y abstenerse. Todavía no midió el ahorro de una fábrica funcionando.
