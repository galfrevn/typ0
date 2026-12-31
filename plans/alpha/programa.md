# Programa de ejecución por dependencias

La unidad de planificación es una entrega verificable. Lanzar cualquier tarea cuyas dependencias estén aceptadas y cuyo ámbito tenga un responsable libre. El [CSV](tareas.csv) es la fuente de verdad de las dependencias. Las agrupaciones de este documento sirven para orientar la integración. No hay sprints de duración fija ni obligación de acabar un bloque entero para abrir otro.

## Primer despacho

| ID | Responsable | Primer artefacto para desbloquear a otros |
|---|---|---|
| C01 | Integración | Manifiesto de revisión base, compilador, plataformas, tamaño, uso de memoria, latencia, comandos de reproducción y resultados sin componentes opcionales. |
| C02 | Protocolo | Contratos v1 de [arquitectura](arquitectura.md) y [operaciones](aprendizaje.md), con ejemplos de éxito, abstención, cancelación, precio desconocido, evento duplicado y revisión obsoleta. |
| C03 | Seguridad | Matriz actor × recurso × acción, mapa de fronteras, política de consentimiento, presupuesto, retención y denegación por defecto. |
| C04 | Evaluación independiente | Partición por repositorio y tiempo, manifiesto de escenarios, verificador separado, etiquetas de origen y acceso solo para el equipo evaluador. |
| C05 | Producto | [Recorrido](producto.md) con estados de error, acciones y decisiones, revisado sin depender de un backend operativo. |
| C06 | Investigación | Medición de frecuencia, inventario de generadores y variantes de estructuras sobre proyectos de desarrollo autorizados. |

Por ejemplo, F02 puede arrancar en cuanto se aprueba C02. F01, F03, L01, L04, V04 y R02 necesitan C02 y C03. U04 necesita C02 y C05. El muestreo de C06 no bloquea la cola local ni la interfaz. Los equipos pueden preparar prototipos contra ejemplos del contrato antes de reclamar integración.

### Obtener los paquetes listos

Desde la raíz, esta consulta de solo lectura muestra IDs que se pueden asignar. Requiere Python 3.9 o posterior. Si se utiliza un tablero externo, exportar primero el mismo esquema de estados a una copia local y apuntar la consulta a esa copia. El resultado indica disponibilidad por dependencias. Comprobar también propiedad de archivos, permisos y presupuesto antes de iniciar procesos.

```sh
python3 - <<'PYTHON'
import csv
from graphlib import TopologicalSorter

with open("plans/alpha/tareas.csv", encoding="utf-8") as source:
    jobs = list(csv.DictReader(source))

deps = {job["id"]: set(job["requiere"].split()) for job in jobs}
if len(deps) != len(jobs) or set().union(*deps.values()) - deps.keys():
    raise ValueError("IDs repetidos o dependencias inexistentes")
TopologicalSorter(deps).prepare()
done = {job["id"] for job in jobs if job["estado"] == "aceptada"}
for job in jobs:
    if job["estado"] == "pendiente" and deps[job["id"]] <= done:
        print(job["id"], job["responsable"], job["entrega"])
PYTHON
```

### Encargo por agente

```text
Paquete e ID secundario
Revisión base y contratos que ya pasaron revisión
Archivos permitidos y superficies ajenas de solo lectura
Objetivo verificable tomado de la columna entrega
Escenario positivo, excepción y fallo esperado
Presupuesto, permisos y destino de los artefactos
Evidencia requerida según la columna aceptacion
Responsable de integración y revisor independiente
```

Ejemplo para F02. Partir de la revisión aprobada de C02. Limitar el cambio al adaptador de proceso nuevo en el controlador. Consumir el protocolo documentado del SDK sin tocar archivos de la CLI. Usar respuestas locales simuladas, sin claves ni gasto. Entregar una traza saneada de terminación normal, stream truncado, salida incompatible, señal, coste desconocido y cancelación. El revisor debe poder determinar qué verá la cola en cada caso.

## Cómo repartir el trabajo

Cada ID representa una responsabilidad, no una persona. Se puede subdividir por caso, proveedor, sistema operativo, repositorio o mecanismo. Un coordinador de integración asigna IDs secundarios y consolida evidencia. Separar equipos de generación, evaluación reservada y publicación. Aumentar agentes de un frente no les da acceso a los recursos de otro.

| Paquetes | Superficie propuesta de implementación | División paralela |
|---|---|---|
| C01 a C07 | Contratos, guía de contribución, CI y mediciones en entornos aislados | Una medición por plataforma, una revisión por contrato y un equipo independiente para el muestreo. |
| F01 a F09 | `tools/factory/` para coordinación, adaptador sobre `tools/sdk/` | Separar diario, planificación, reservas, transporte, cancelación y publicación. Un dueño de migraciones. |
| V01 a V05 | Verificador de confianza fuera del workspace del candidato, manifiestos y datos reservados fuera de la distribución | Un agente por escenario, mutación y entorno. El árbitro tiene una identidad independiente. |
| L01 a L13 | `tools/learning/` para captura y síntesis, ejecutor Blood separado, biblioteca privada por proyecto | Separar mapa, reglas, intérprete, familias, búsqueda de desacuerdos, promoción y compilador. |
| S01 a S03 | Planificador de candidatos y validez de evidencia dentro del controlador | Un grupo por mecanismo. Compartir el libro de reservas y el contrato de resultado. |
| U01 a U05 | Puente privado en `src/tui.blood`, vista de monitor, cliente web en `site/src/` | Un integrador de TUI mantiene los cambios compartidos. Probar estados y accesibilidad fuera de la ruta crítica. |
| I01 a I05 | Adaptadores aislados por fuente y clientes en `tools/sdk/` | Un responsable por proveedor, otro para detección de eventos duplicados y bucles entre fuentes. |
| R01 a R06 | Transporte sobre `tools/remote/`, `tools/worker/` y servicio separado de la CLI | Un equipo por destino y otro para el plano de control. Misma batería de conformidad para todos. |
| E01, E02 y G01 a G04 | Instrumentación de ejecución, almacenamiento de evidencia saneada e informes | Paralelizar réplicas con cuotas. Serializar las secuencias donde el aprendizaje de una tarea cambia la siguiente. |
| P01 a P04 | Empaquetado, guía, sitio, materiales públicos, operación y reversión | Evidencia de plataformas y revisión editorial separadas. Una única autoridad de publicación. |

Las rutas nuevas son destinos propuestos. Antes de cada implementación, delimitar los archivos en su encargo y consultar las instrucciones del repositorio. No crear paquetes, dependencias ni archivos C adicionales. No modificar contratos públicos en `src/`. Si falta una capacidad de plataforma, registrar la limitación y mantener disponible la ruta soportada.

### Disciplina de integración

1. Al iniciar un paquete, fijar ID, revisión de partida, rutas exclusivas, contrato consumido, pruebas de salida, presupuesto y revisor. Crear rama y worktree separados para el ejecutor. Los agentes de lectura no necesitan copia editable.
2. Un único escritor por archivo compartido. Entregar cambios de contratos primero y mantener consumidores compatibles con la versión previa. Si varios equipos deben tocar `src/tui.blood`, integrarlos en serie mediante su responsable. Las demás superficies pueden avanzar en paralelo.
3. Registrar en el coordinador de trabajo el estado, dueño y evidencia. El CSV es una semilla importable. Para evitar conflictos masivos, un solo integrador actualiza su estado si se usa como registro vivo. Estados sugeridos `pendiente`, `en_curso`, `bloqueada`, `en_revision`, `aceptada`, `rechazada`. Las dependencias se separan por espacios y todas son obligatorias.
4. Una entrega incluye diff mínimo, evidencia de aceptación, consumo, fallos reproducibles, compatibilidad, impacto en datos y ruta de reversión. Usar comprobaciones temporales sin confirmar pruebas ni registros privados en Git. Ejecutar la verificación de integración sobre el árbol combinado. Si cambia la base, renovar la evidencia correspondiente.
5. Si falta un proveedor, credenciales, cuota o acceso autorizado a un proyecto, avanzar con simuladores declarados. Mantener la certificación real como pendiente. Sustituir un proveedor o cambiar un umbral exige registrar la decisión y volver a ejecutar los controles pertinentes.
6. Regular el paralelismo por capacidad de revisión, cuotas, saturación de disco, errores de proveedor y colas de integración. Aumentar trabajadores solo mientras mejore la tasa de tareas correctas por unidad de coste. Cancelar ramas duplicadas y medir trabajo desperdiciado.

## Hitos de integración

```mermaid
flowchart LR
  A[Contratos y políticas] --> B[Controlador y verificación]
  A --> C[Memoria y operaciones]
  A --> D[Interfaces y conectores]
  B --> G1[G01 Flujo local]
  C --> G1
  D --> G1
  G1 --> G2[G02 Evaluación integrada]
  E[Especulación y controles] --> G2
  G1 --> G3[G03 Flujo de equipo]
  F[Runners y servicio] --> G3
  G2 --> G4[G04 Estudio ampliado]
  G2 --> P1[P01 Resiliencia]
  G3 --> P1
  G4 --> P2[P02 Reproducción]
  P2 --> P3[P03 Comunicación]
  P1 --> P3
  P3 --> P4[P04 Distribución]
```

| Hito | Prueba que debe presenciar el revisor |
|---|---|
| G01 · local | En un proyecto sin configuración se puede programar. Se activa observación, se aprende y revisa una operación, se cambia de modelo, se resuelve un caso inédito, se frena uno ambiguo y se revoca la automatización. El usuario conserva el parche. |
| G02 · comportamiento integrado | En el mismo punto guardado se bifurcan tres futuros. Se contrastan cuatro configuraciones, los mecanismos optimistas y especulativos, la evolución y el binario opcional. Se publican los costes de todas las variantes en el informe interno. |
| G03 · equipo | Una tarea externa se procesa con la terminal cerrada. Se pierde un worker, se recupera la tarea, se responde una duda desde otra vista y se produce un único PR. Un intento con permisos revocados falla antes de escribir. |
| G04 · generalización | El equipo independiente registra resultados sobre repositorios reservados y modelos diferentes. La muestra y los intervalos permiten decidir qué promover, mantener experimental o retirar. Este trabajo puede avanzar mientras se certifica el alojamiento. |
| P01 a P04 · entrega | Se verifican plataformas y reversión, se permite reproducir resultados, se revisan claims contra evidencia y se decide el canal de cada capacidad. Publicación externa únicamente con aprobación. |

Un resultado negativo puede cerrar una investigación con evidencia. No equivale a que la función haya pasado su criterio ni autoriza anunciarla. Cada capacidad del alcance conserva estado, motivo, dueño y acción para desbloquearla. Los datos longitudinales requieren observar revisiones sucesivas. Mil ejecuciones correlacionadas del mismo cambio no sustituyen esa evidencia.

## Comprobaciones de repositorio

Desde la raíz y con las herramientas ya provistas, usar la [guía de contribución](../../CONTRIBUTING.md). En cada plataforma soportada preservar el punto de comparación previo a introducir cambios. El siguiente bloque se reserva para las ramas que modifican el producto.

```sh
export PATH="$HOME/.blood/bin:$PATH"
blood check
tools/build.sh
name=$(awk -F'"' '/^pub const NAME: str/ {print $2}' src/main.blood)
bin="./build/$name"
"$bin" --version
wc -c < "$bin"
cc -o build/smoke tools/ci/smoke.c
build/smoke "$bin"
```

Verificar también el sitio con `bun run tsc --noEmit` desde `site/`, medir el puente con eventos lentos y comprobar que el flujo simple sigue sin procesos auxiliares. El rechazo de CI por tamaño, una fuga de datos o una regresión de interacción bloquea la promoción correspondiente. Revertir el cambio responsable y mantener la última combinación compatible.
