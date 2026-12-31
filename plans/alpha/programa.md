# Programa de ejecución en paralelo

El [backlog](tareas.csv) define 106 entregas de trabajo. Hay siete entradas independientes y ocho canales que pueden publicar versiones diferentes. El hito combinado exige evidencia de las piezas que consume. Una versión del agente básico, una comprobación local y una instalación de Factory tienen criterios de salida propios.

## Primer despacho

Asignar estos siete encargos al inicio. Abrir los demás en cuanto estén aceptados sus prerrequisitos, sin esperar a que cierre una tanda.

| ID | Responsable | Artefacto de salida | Desbloquea |
|---|---|---|---|
| C01 | Integración | Inventario reproducible de base, primer frame, memoria, tamaños y provisión confiable de instrucciones para copias nuevas. | Puente de terminal y preparación de plataforma. |
| C02 | Protocolo | Objetos y mensajes de [arquitectura](arquitectura.md), casos válidos, incompletos, repetidos, obsoletos y sin Job. | Adaptador del proceso, interfaces y contratos por componente. |
| C03 | Seguridad | Actores, fronteras y permisos por propósito. Incluir denegación, revocación y retención. | Aislamiento, control de recursos, aprendizaje consentido e integraciones. |
| C04 | Evaluación independiente | Custodia de selección amplia y examen final por proyecto, tiempo y familia. | Solo estudio ampliado. La selección de una receta local tiene datos propios. |
| C05 | Producto | Prototipos independientes de aviso, memoria, delegación y web con casos de error. | Terminal y web sobre datos rotulados. |
| C06 | Investigación | Repetición temporal local de los [dos registros](auditoria/revision.md). Incluir vida útil, negativos y oportunidades restantes. | Piloto de síntesis, familias y muestreo amplio. G00 funciona incluso sin historial. |
| E01 | Métodos | Protocolo previo a selección, controles incluidos F y F0, costes, unidad de independencia y regla ante datos insuficientes. | L14 con datos locales y C09 sobre repositorios adicionales. |

**C01 es también una condición de trabajo.** Antes de modificar código en un worktree nuevo, el integrador proporciona desde la fuente autorizada las instrucciones de `AGENTS.md`, `docs/blood/SKILL.md`, `language.md` y `traps.md` de esa carpeta, con revisión y huella comprobadas. Están ignoradas por Git. Verificar con una copia limpia sin acceso al directorio original. Si faltan, avanzar en diseño y revisión de contratos, manteniendo la escritura de código pendiente. Completar C01 en el checkout de referencia. No copiar directorios personales ni configuración privada al workspace del candidato.

### Contratos listos para repartir

Al cerrar C02 y C03 se pueden asignar en paralelo F03, F05, F11, F14, V01, V04, L04, L06, L07, C08 e I00. F02 solo necesita C02. U04 requiere C02 y C05. Se puede diseñar cualquier adaptador contra datos simulados desde que exista el contrato. Su certificación exige la combinación real. La lista es ilustrativa. El cálculo siguiente resuelve las dependencias transitivas de cualquier objetivo.

### Consulta de tareas listas

Ejecutar desde la raíz con Python 3.9 o posterior. El CSV inicial es una semilla. Para un tablero externo, usar su exportación con el mismo esquema. La variable opcional `OBJETIVO` limita la consulta a una entrega y sus prerrequisitos, por ejemplo `PA1`. Solo lee el archivo. El resultado no reserva archivos ni concede acceso o gasto.

```sh
python3 - <<'PYTHON'
import csv
import os
from collections import Counter
from graphlib import TopologicalSorter

with open("plans/alpha/tareas.csv", encoding="utf-8") as source:
    rows = list(csv.DictReader(source))
jobs = {r["id"]: r for r in rows}
deps = {k: set(r["requiere"].split()) for k, r in jobs.items()}
if len(jobs) != len(rows) or set().union(*deps.values()) - jobs.keys():
    raise ValueError("IDs duplicados o dependencias inexistentes")
closure = {}
done = set()
for k in TopologicalSorter(deps).static_order():
    closure[k] = deps[k].union(*(closure[j] for j in deps[k]))
    if jobs[k]["estado"] == "aceptada":
        if not deps[k] <= done:
            raise ValueError("Revisar aceptación sin prerrequisitos en " + k)
        done.add(k)
target = os.environ.get("OBJETIVO")
scope = closure[target] | {target} if target else set(jobs)
busy = {r["ambito"] for r in rows if r["estado"] in {"en_curso", "en_revision"}}
ready = {k for k, r in jobs.items() if r["estado"] == "pendiente" and deps[k] <= done}
per_area = Counter(jobs[k]["ambito"] for k in ready)
for k in sorted(ready & scope):
    r = jobs[k]
    area = r["ambito"]
    status = "coordinar escritor" if area in busy or per_area[area] > 1 else "disponible"
    if "C01" not in done and k not in {"C01", "C02", "C03", "C04", "C05", "C06", "E01"}:
        status = "solo diseño hasta C01 · " + status
    print(k, r["responsable"], area, status, r["entrega"])
PYTHON
```

## División del trabajo

`requiere` contiene IDs separados por espacios, todos obligatorios para aceptar la entrega. `ambito` es una clave de coordinación, no una ruta ni un permiso. Dos encargos con el mismo ámbito pueden tener investigadores y revisores concurrentes. Solo uno integra escrituras compartidas. Comprobar además colisiones físicas entre ámbitos distintos. Un único integrador mantiene el estado vivo en el tablero o en una copia del CSV. Los implementadores trabajan fuera de ese archivo.

| Frente | Superficie sugerida | Qué se puede dividir |
|---|---|---|
| C y E | Contratos, guía de contribución, datos de desarrollo y protocolo reservado fuera del checkout | Un responsable por contrato. El custodio del examen no ayuda a los autores a ajustar soluciones. |
| F01 a F15 | Controlador en `tools/factory/` y adaptación sobre `tools/sdk/` | Diario, árboles, límites, mediador, decisiones, cancelación y publicación. Un único dueño de las migraciones. F05, F11, F13 y F14 son reutilizables sin cola. |
| V01 a V05 | Evaluador operativo separado y manifiestos públicos | Por oráculo, mutación y destino aislado. Las pruebas de producto protegidas quedan fuera del proceso del candidato. |
| L00 a L14 | Captura y síntesis en `tools/learning/`, comprobador local, intérprete Blood y registro por proyecto | Separar avisos, familias, síntesis, controles, compilador y portabilidad. Los adaptadores de L06 a L08 no ven el examen. |
| S01 a S03 | Planificador y evidencia de candidatos | Probar cada optimización por separado. Medir la combinación en G08 sin bloquear ningún canal local. |
| U01 a U07 | Puente privado en `src/tui.blood` y vistas en `site/src/` | Un integrador por terminal y web. Separar presentaciones y probarlas sobre eventos simulados antes de conectar. |
| I00 a I14 | Adaptadores por fuente y clientes de `tools/sdk/` | Un dueño por proveedor o protocolo. Contrato de conformidad común y aislamiento entre conectores. |
| R01 a R10 | Transporte en `tools/remote/`, `tools/worker/` y servicio de equipo externo al agente | Una rama por destino. Servicio autogestionado con runner propio de referencia. Sin credenciales de terceros puede avanzar toda su ejecución local. |
| G, P y canales | Integración, informes, soporte, web y distribución | Paralelizar réplicas independientes. Respetar el orden temporal cuando una salida cambie el siguiente ejemplo. |

Los nombres de carpetas nuevas son propuestas. En cada encargo especificar los archivos exactos que se pueden cambiar. Mantener firmas públicas y helpers privados, sin dependencias, paquetes ni archivos C nuevos. Conservar el bucle de espera no bloqueante. Declarar y probar las capacidades opcionales del entorno, incluido Python con SQLite donde corresponda.

### Encargo y cierre por agente

1. El integrador registra ID y subtarea, base, worktree, versión del contrato, archivos exclusivos, responsable, revisor distinto del autor, presupuesto y permisos. Separar implementación de arbitraje y publicación.
2. Entregar ejemplos válidos y fallos esperables. Se permite avanzar con un simulador aislado contra un contrato propuesto. No marcar integración aceptada hasta usar la versión acordada. Coordinar las modificaciones de contratos antes de integrar consumidores.
3. Reportar diff mínimo, comando de reproducción, evidencia saneada, coste, impacto de versión, resultados negativos y reversión. No confirmar pruebas temporales, datos privados ni claves en Git. Volver a verificar el árbol combinado ante cambios de base.
4. Usar estados `pendiente`, `en_curso`, `en_revision`, `bloqueada`, `rechazada`, `aceptada`. Una investigación con conclusión negativa puede entregar un informe aceptado. Una prueba simulada no satisface un encargo de certificación real. Ante un cambio incompatible, reabrir las aceptaciones dependientes y suspender habilitaciones afectadas.
5. Ampliar paralelismo según cuota, tasa de revisión y capacidad del equipo. No usar más workers para ocultar incertidumbre. Las tareas que requieren datos, infraestructura o permisos ausentes conservan su motivo de bloqueo, sin cerrar otras rutas.

**Ejemplo F02.** Limitar el cambio al adaptador de proceso. Reproducir localmente salida parcial, señal, pregunta, rechazo, precio desconocido y resultado incompatible. El revisor compara contra C02. F12 verifica aparte que ninguna herramienta pueda escribir durante la fase inicial. La respuesta final con esquema por sí sola no protege el árbol.

## Rutas independientes

```mermaid
flowchart LR
  A[Corrección autorizada] --> B[G00 Aviso local]
  B --> PA1[PA1 Avisos]
  D[Desarrollo y control F0] --> E[G01 Operación local]
  E --> PA2[PA2 Operaciones]
  F[Cola y runner aislado] --> J[G05 Factory local]
  J --> PF0[PF0 Factory]
  E --> K[G06 Combinación]
  J --> K
  K --> PF1[PF1 Ambas capacidades]
  K --> G02[G02 Contraste integrado]
  G02 --> G04[G04 Estudio sellado]
  J --> G03[G03 Equipo con GitHub]
```

El diagrama muestra recorridos de producto. El CSV incluye los demás contratos y criterios requeridos. El número de predecesores indica paquetes distintos, sin contar el propio objetivo. No representa horas, personas ni pasos en serie.

| Hito | Predecesores | Demostración y límite |
|---|---:|---|
| G00 | 11 | Una corrección, un aviso aprobado para el siguiente diff, un caso donde calla y revocación. Sin historial, modelo, intérprete de edición ni cola. |
| G01 | 27 | Operación local frente a F0, abstención y deriva. Sin mapa estadístico, nube, avisos, exportador ni cola. El usuario puede gestionar permisos y borrado en U02 sin U06. |
| G05 | 24 | Delegación offline, respuesta en intento nuevo, cancelación y revisión del árbol exacto. Funciona sin aprendizaje. |
| G06 | 38 | Operación y cola combinadas. Un cambio de contrato invalida la propuesta en vuelo sin conceder permisos nuevos. |
| G02 y G04 | 43 y 47 | Primero contraste integrado, después evaluación de producto. El equipo que aplica L14 usa una selección temporal de desarrollo sin consultar C04. Ver [validación](validacion.md). |
| G03, G07 y G09 | Por combinación | GitHub con equipo autogestionado, extensión con Board y aprendizaje compartido con web se certifican según las combinaciones exactas del CSV. |

### Condiciones que dependen del modo de ejecución

El grafo identifica dependencias de implementación. Además, el coordinador comprueba las siguientes condiciones en cada ejecución. Aunque falten, el equipo puede usar entradas locales o simulaciones identificadas para los trabajos que las admitan.

- Ninguna inferencia externa de los auxiliares, incluida una llamada gratuita, sin F10 verificado y autorización de datos y gasto. Si pasa por la cola también requiere F15. Rige para evaluaciones, pruebas de conectores y optimizaciones. El agente ordinario fuera de esos componentes conserva su funcionamiento.
- G10 y G11 son las pruebas por primera vez en sus respectivos entornos autorizados. No requieren certificarse a sí mismas antes de ensayar. Para ofrecer una combinación en producción exigir su propia evidencia vigente. En I14, un editor ACP exige además I13. Un cliente de terminal necesita el perfil base compatible.
- El permiso de un proveedor, un contrato aprobado y la identificación del propietario de la cola son condiciones independientes. Nunca enviar información a un destino alternativo por falta de credenciales. Para cada perfil remoto, ejecutar su verificación externa y comprobar la destrucción de los recursos en el destino real.
- Los casos sintéticos y los controles históricos permiten demostrar un mecanismo. Solo la evidencia natural posterior, verificada y aprobada para ese proyecto, habilita una operación aprendida. Los umbrales del examen global regulan afirmaciones generales de producto.

## Distribución y certificación

P04 mantiene el inventario global de cada fila del CSV y sus excepciones. No hay una barrera universal de salida. C07 define el método de instalación y P01 el protocolo de calidad antes de que existan todos los artefactos. Cada canal los ejecuta **sobre la versión que pretende entregar**. P02 y P03 reúnen investigación y campaña globales. Cada canal trae su propia documentación, evidencia y soporte sin esperar la campaña.

| Canal | Qué probar en su entorno de destino |
|---|---|
| PA0 · base | Sin componentes instalados. Usar chat y SDK. Confirmar nombre canónico, arranque, tamaño, memoria, skills y compatibilidad de comandos. |
| PA1 · avisos | G00 desde una instalación limpia. Persistencia mínima, retirada y borrado sin controlador ni automatización. |
| PA2 · operaciones | G01 con ejecución aislada y controles de consentimiento propios. Sin evidencia natural suficiente, entregar solo modo de observación experimental, sin activar recetas ni prometer eficacia. |
| PF0 · fábrica | G05 sin memoria. Comprobar Python y SQLite, denegar si faltan, reanudar intentos e inspeccionar diff tras reiniciar. |
| PF1 · combinación | G06, derechos diferenciados, asociación del producto aceptado y suspensión de derivados. Para incluir avisos en el mismo paquete comprobar también PA1 y la combinación real. |
| PT0 · autogestionado | Instalación y baja por equipo, pérdida de runner y restauración con terminal cerrada. Sin exigir interfaz web ni proveedor específico. |
| PW0 · web | Dos usuarios, dos vistas y una única decisión aplicable. Recuperar eventos, permisos y accesibilidad. Biblioteca compartida solo si se certificó G09. |
| PS0 · gestionado | Entorno de prueba autorizado con separación de organizaciones, cuotas, operación, soporte, restauración y exportación. Validar región y revocaciones. |

En perfiles locales hacer instalación, uso, reinicio y desinstalación sin red en una máquina limpia con los requisitos declarados. Medir el tamaño de todo lo necesario y distinguir dependencias preexistentes. Simular también ausencia de requisitos, migración y reversión. En servicios, probar pérdida de conectividad, cierre de sesión, coste de recursos, recuperación y destino de datos. Llevar evidencia de preparación por versión. Una modificación del núcleo también exige repetir las comprobaciones del agente base.

**Registro operativo de P04.** Mantener por separado el estado de implementación, el resultado experimental, la conformidad técnica y la autorización de activación. En cada entrada incluir ID de tarea, componente y versión exacta, revisión del núcleo, perfil, combinación, sistema y arquitectura, política y permisos, revisión del verificador, evidencia, responsable, revisor, fecha y caducidad. Estados de conformidad `pendiente`, `simulada`, `certificada`, `bloqueada`, `revocada`. La aprobación para distribuir o activar se registra por actor, destino y versión. Una fila aceptada del backlog nunca concede por sí misma esa aprobación.

I00 normaliza las pruebas externas. I01 a I03, I05 a I07 y los clientes I09 a I14 acreditan superficies independientes. R03, R04 y R07 a R10 acreditan destinos independientes. I08 prueba un espejo de dos fuentes. Dos certificados individuales no prueban interoperabilidad. Para anunciar una combinación adicional, abrir una subtarea específica que reproduzca su flujo, caída y revocación sobre las versiones concretas. Revalidar solo lo afectado por cambios de contrato, política, versión o plataforma. Ante duda, suspender la combinación y recuperar el último conjunto válido sin revivir permisos.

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
