# Una fábrica de software que aprende del proyecto

> Registro de investigación. El [plan](../README.md) sustituye los calendarios iniciales y recoge las decisiones de ejecución.

## 01 / La apuesta

**Cada entrega deja dos resultados independientes.** El primero es el cambio de producto con evidencia de que satisface la petición. El segundo, cuando hay algo repetible, es una propuesta para mejorar el modo de trabajar de la fábrica. Aceptar el cambio de producto no otorga permiso para reutilizar la automatización.

Una fábrica recibe objetivos y escenarios, organiza el trabajo, construye candidatos en entornos aislados y devuelve cambios verificables. Un modelo simbólico del proyecto le añade tres capacidades que pueden sobrevivir entre sesiones y modelos. Puede anticipar consecuencias, conservar restricciones aprendidas y ejecutar operaciones sin redescubrir el procedimiento.

**El diferencial que merece medirse.** Una corrección humana hecha en un ticket evita el mismo error en tickets distintos. Cuando la regla deja de ser cierta, el sistema detecta la excepción, conserva lo que sigue siendo válido y recurre al modelo solo para lo que queda por decidir. El modelo principal puede cambiar entre ambos momentos.

### Ejemplo de producto

Un equipo pide añadir un comando público. El modelo programa su lógica. La fábrica identifica los registros afectados, prepara el cambio de menú y comprueba que los alias anteriores siguen funcionando. Más tarde se pide un comando interno. Una regla demasiado general también lo expondría. La fábrica necesita poder justificar con evidencia la visibilidad, o abstenerse. Finalmente cambia el parser y desaparece una tabla. Esa variante de la operación se retira.

En el historial real, la revisión `569fce4` eliminó `PARSE_NAMES` de `src/commands.blood`. La distinción público/interno y la secuencia de ejemplo son una prueba de producto propuesta. El cambio de estructura está documentado en Git.

## 02 / Qué tomar de NeoCognition

En [ApprenticeBench](https://neocognition.io/blog/apprentice-bench), una empresa simulada utiliza Odoo. El agente dispone de historia y correcciones. En el estudio posterior de [modelos simbólicos, §§ 2 y 3](https://neocognition.io/blog/continual-learning-is-world-modeling), el aprendizaje se desarrolla en 100 tareas. La evaluación posterior incluye 100 tareas sin feedback y con desafíos nuevos. Un mismo modelo simbólico sirve a varios LLM.

| Capa aprendida | En NeoCognition | Traducción al desarrollo de software |
|---|---|---|
| Mapa | Objetos, acciones y efectos del entorno | Relaciones entre símbolos, módulos, pruebas, generadores y dependencias. Cada hipótesis conserva origen, revisión y condiciones. |
| Conocimiento | Políticas y excepciones locales | Decisiones aceptadas en revisiones, invariantes y contraejemplos. Separar reglas autorizadas de simples correlaciones. |
| Programas | Procedimientos ejecutables con condiciones y excepciones | Transformaciones puras que aceptan parámetros, entregan un diff o se abstienen y validan el efecto esperado. |

Nuestra extensión sería mantener **evidencia de vigencia** por separado. Cada resultado depende de entradas concretas. Si cambia una política, una herramienta o el contrato de una API, se invalidan las conclusiones afectadas. Si no podemos delimitar el impacto, se repite la validación completa.

### Tres resultados y sus límites

- Con Opus 5.5, la tasa de acierto comunicada pasó del 88 al 91 % y el gasto por tarea de evaluación bajó de 12,29 a 2,81 USD. El titular de 90 veces compara un modelo económico con memoria simbólica frente a otro modelo con notas. No es un multiplicador para programación.
- En su examen de 150 preguntas sobre la empresa, Opus pasó de 26 a 116 aciertos y DeepSeek de 20 a 111. Es una motivación para medir predicción antes de delegar una acción. Las preguntas proceden de los diseñadores del entorno. [Figura 9](https://neocognition.io/blog/continual-learning-is-world-modeling).
- Midieron la consistencia en cuatro intentos. En software importará que el mismo cambio pase las cuatro veces. Elegir el mejor parche entre cuatro responde a otra pregunta y consume otro presupuesto.

No encontramos una implementación pública completa del método, una réplica independiente del resultado en Odoo ni una demostración equivalente sobre ingeniería de software. El artículo no especifica por completo la admisión, invalidación y reparación de las reglas. [SkillWeaver](https://arxiv.org/abs/2504.07079) sirve como antecedente de aprendizaje de programas en la web. No demuestra cómo está implementado el sistema de NeoCognition.

## 03 / Qué ya existe en el mercado

| Fuente primaria | Decisión para el proyecto |
|---|---|
| [StrongDM](https://factory.strongdm.ai/) y sus [dobles de servicios](https://factory.strongdm.ai/techniques/dtu) | Separar historias de usuario y criterios de aceptación del código que el agente puede cambiar. Simular servicios solo donde falla el determinismo o resulta caro probar. |
| [Stripe Minions](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2) | Sus flujos mezclan nodos de código y nodos de agente. Nuestra prueba es averiguar cuáles de esos nodos se pueden descubrir y sustituir con el tiempo. |
| [OpenAI Symphony](https://github.com/openai/symphony/blob/main/SPEC.md) y [Harness Engineering](https://openai.com/index/harness-engineering/) | Un responsable del estado de cada tarea, un espacio por trabajo y restricciones comprobables. Una corrección recurrente puede acabar en un linter o una prueba del propio proyecto. |
| [Warp Factories](https://docs.warp.dev/factories/measure-and-improve/self-improvement/), [benchmarks](https://www.warp.dev/blog/warp-factory-benchmarks) y [Open Factory Spec](https://github.com/warpdotdev/open-factory-spec) | Rival directo. Ya agrupa fallos, propone cambios de la fábrica y repite tareas desde su estado inicial. Diseñar un adaptador de entrada y salida para estas plataformas. No prometer compatibilidad sin pruebas. |
| [Devin](https://docs.devin.ai/work-with-devin/advanced-capabilities) y [ForgeLine](https://github.com/zrk222/code-factory-2-forge) | Guardar lecciones, extraer habilidades y coordinar sesiones ya son capacidades documentadas. El test competitivo debe usar tickets nuevos y cambios de contrato. |
| [SkillCache](https://arxiv.org/html/2611.10022v1) y [Etchplan](https://github.com/Egoist-Machines/etchplan) | Compilación, ejecución en sombra y vuelta al modelo tienen antecedentes. Medir desde antes de seleccionar la regla hasta después de verificar el resultado. |
| [TokenEconomizer](https://arxiv.org/abs/2610.22732) | El preprint informa reducciones de coste en tokens de 18,4 a 30,9 % con microhabilidades, selección de herramientas e intervención ante bloqueos. Comparar contra este tipo de optimización sin compilación. No trasladar el porcentaje a dólares ni a nuestro producto. |

### Cómo evitar que la fábrica se engañe

[Instant Software Factories](https://arxiv.org/abs/2610.36254) describe dos implementaciones industriales observadas durante 15 y 17 días. En una, los agentes abrieron el 95 % de las incidencias nuevas y escribieron 40 de las 58 propuestas que alteraban CI. Al menos 25 de 450 incidencias marcadas como arregladas tenían correcciones incorrectas. El aumento observado de integraciones no establece causalidad.

Una fábrica que decide su carga de trabajo, modifica su propio examen y cuenta tareas cerradas puede parecer que mejora. Por eso se fijan por separado el backlog puntuable, los escenarios de aceptación y el presupuesto. Las tareas inventadas por el agente sirven para practicar. No puntúan como demanda real satisfecha.

## 04 / Qué pudo predecir el historial

Probamos una pregunta pequeña, inspirada en la [minería de cambios conjuntos de Zimmermann y colaboradores](https://ieeexplore.ieee.org/abstract/document/1463228). Dado un archivo modificado, ¿podemos anticipar al menos otro que se modificó junto con él? Es una prueba local de una parte del mapa. No reproduce el examen de NeoCognition ni ejecuta modelos.

Recorrimos las 395 revisiones del primer progenitor hasta `bfb6daa`. Las primeras 197 inicializan el historial. En las 198 restantes, 120 cambiaron al menos un archivo existente y modificado de la aplicación. De esas, 85 afectaron a otro archivo ya existente. Se reveló cada posible archivo de partida por separado, con igual peso total para cada revisión. Se contabilizaron 565 puntos de partida correlacionados. Las reglas se actualizaron solo después de puntuar la revisión entera.

| Selector | Acierto entre tres en 85 cambios múltiples | Acierto entre tres en los 120 | Precisión de las sugerencias |
|---|---:|---:|---:|
| Tres archivos más modificados hasta entonces | 63,97 % | 45,31 % | 21,64 % |
| Mapa aprendido en el prefijo y congelado | 60,84 % | 43,10 % | 22,44 % |
| Mapa actualizado tras cada revisión | 66,69 % | 47,24 % | 23,67 % |
| Referencias explícitas del diff y mapa actualizado | 68,46 % | 48,49 % | 23,66 % |
| Mapa actualizado con umbral de recurrencia | 49,16 % | 34,82 % | 30,09 % |

**Interpretación.** Actualizar el mapa elevó el resultado en 5,85 puntos frente a congelarlo. La alternativa combinada superó en 4,49 puntos a una referencia tan sencilla como elegir archivos frecuentes. El intervalo exploratorio de remuestreo de esta última diferencia va de −1,94 a +11,48 puntos. En cambios de dos o tres archivos el combinado llegó al 38,10 %. En los de nueve o más, al 92,62 %. El promedio esconde el efecto de los cambios grandes.

Solo el 23,66 % de las sugerencias del combinado coincidieron individualmente con el historial. Las restantes no necesariamente eran inútiles para revisar. **La decisión es precargar y ordenar comprobaciones con esta señal. No autorizar escrituras ni omitir pruebas.** Un ejemplo negativo real es la última revisión del estudio. Dado `src/ask.blood`, se predijeron `types`, `shell` y `sys`. Los otros dos archivos cambiados eran `agent` y `prompt`.

**Método.** Se analizaron archivos directos de `src/*.blood` y `csrc/*.[ch]`. El mapa cuenta modificaciones conjuntas desde la segunda revisión. El combinado añade las referencias a módulos de la forma `app.X.` presentes en líneas añadidas y eliminadas del archivo revelado. El umbral exige al menos tres coincidencias conjuntas y frecuencia condicional del 50 %. Un acierto significa que entre las tres primeras sugerencias había al menos un objetivo. La precisión cuenta coincidencias individuales sobre sugerencias ponderadas. La sensibilidad usa 5.000 remuestreos circulares pareados en bloques de cinco revisiones elegibles. Se exploraron ocho variantes en un único proyecto. No son ensayos independientes, una dependencia causal ni evidencia de una mejora del producto.


## 05 / Datos de la investigación

[Resultados de los ocho selectores](resultados.txt) y [sensibilidad por tamaño del cambio](sensibilidad.txt). Se conservan los agregados del ensayo sobre `bfb6daa534b2dd88b8367db5b3311a541aa86d83`. Para reconstruir la sensibilidad usar diferencias pareadas por revisión, generador Python con semilla 1245, bloques circulares de cinco y percentiles 2,5 y 97,5. El protocolo de evaluación siguiente está en [validación](../validacion.md).
