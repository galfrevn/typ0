# Memoria ejecutable para agentes de programación

**Decisión de inversión · 31 de diciembre de 2026 · Base de código bfb6daa**

> Registro de investigación. Las decisiones vigentes están en el [plan](../README.md). Los plazos exploratorios se retiraron.

## 01 / Qué construir

Construir un piloto que aprenda a **completar un cambio de código a partir de otro**. Cuando aparece una declaración nueva, el agente aprende qué registros, adaptadores o tablas suelen acompañarla, calcula un parche y presenta evidencia de su validez. Si reconoce la forma pero carece de evidencia de intención, se abstiene. Cada ejemplo que lo contradice acota la siguiente versión.

**Primera experiencia.** Le pedís al agente una funcionalidad. El modelo diseña e implementa su lógica. El sistema reconoce en el diff una operación ya aprendida, propone la parte mecánica y comprueba que conserva el comportamiento anterior. Cambiás de modelo, cerrás la sesión o te quedás sin red y esa operación sigue disponible con entradas estructuradas. El objetivo es ahorrar pasos del trabajo real.

**Tesis falsable.** En una secuencia de cambios de repositorios, una biblioteca local que aprende relaciones entre fragmentos de código, busca ejemplos que contradigan sus reglas y descarta las que caducan debe bajar el coste acumulado por tarea verificada frente al mejor control automático, manteniendo la calidad. El experimento incluye semanas de poco uso, cambios de esquema y tareas para las que no hay regla.

| Decisión | Alcance |
|---|---|
| Construir ya | Una operación para mantener registros sincronizados. Aprendizaje a partir de pares de cambios y casos cercanos sin cambio. Salida limitada a un diff revisable. |
| Mantener como experimento | Generar un binario Blood para reglas con muchos usos. Compararlo con la misma representación ejecutada por un intérprete pequeño ya cargado. |
| Integrar solo tras medir | Selección automática, ejecución especulativa y promoción de nuevas versiones. Medir el efecto incremental de cada una. |
| Descartar en la primera versión | Compilar conversaciones enteras, leer sesiones privadas por defecto, autoeditar el agente, descargar binarios aprendidos, inyectar todo el catálogo en cada prompt, entrenar pesos o crear un marketplace. |

**La medición de frecuencia puede descartar esta familia.** Si el muestreo de repositorios revela pocas operaciones repetidas o las cubren sus generadores actuales, no se justifica un motor general. Usar esos generadores y conservar la evaluación.

## 02 / Qué enseñan los precedentes

Las fuentes son artículos científicos, preprints, informes de sus creadores y documentación. Los resultados de terceros se citan como tales. No se reprodujeron sus evaluaciones. Los porcentajes entre bancos distintos no son comparables.

### Investigación que afecta a la decisión

| Trabajo | Qué sabemos y qué cambia |
|---|---|
| [Voyager](https://arxiv.org/abs/2305.16291) y [LATM](https://arxiv.org/abs/2305.17126), 2023 | Las bibliotecas de programas y el reparto entre un modelo que fabrica herramientas y otro que las utiliza ya tienen antecedentes. Probar portabilidad entre modelos y medir cuánto cuesta elegir la herramienta. |
| [NeoCognition, Symbolic World Models](https://neocognition.io/blog/continual-learning-is-world-modeling) | El informe separa mapa, conocimiento y programas. En contabilidad informa que Opus pasa de 88 a 91 % y de USD 12,29 a 2,81 por tarea evaluada. No extrapolar el ahorro a programación ni ignorar el coste de aprendizaje. |
| [SkillCache, §§ 7 y 8](https://arxiv.org/html/2611.10022v1) | Compila una traza y conserva el razonamiento residual. En 87 tareas repetidas reduce tokens un 81 % con Sonnet y un 74 % con Opus. Entrega la cápsula correcta a cada tarea. Deja abiertas la recuperación entre muchas, la invalidación y la protección persistente. El experimento central debe empezar antes de seleccionar la herramienta. |
| [SkillCompiler](https://arxiv.org/abs/2610.39508) y [SkVM](https://arxiv.org/abs/2604.03088) | Separar operaciones ejecutables, reutilizar recursos, materializar programas y recompilar ya son líneas activas. La compilación por sí sola tiene escaso valor como novedad. |
| [TraceCompiler](https://arxiv.org/abs/2608.02680) | Distingue constantes, parámetros, salidas y decisiones residuales. En un flujo de AppWorld resuelve 15 de 21 ejemplos y escala el resto. Registrar la procedencia de cada dato y admitir relaciones solo con evidencia. |
| [Break It Down, Pass It On](https://arxiv.org/abs/2608.20274) | En sus pruebas, las habilidades de subtarea se transfieren mejor que las de tarea completa, y el texto supera al código en transferencia. Conservar instrucciones breves para la intención y especializar operaciones exactas. |
| [SkillsBench v4](https://arxiv.org/abs/2602.12670v4) y [SWE-Skills-Bench v2](https://arxiv.org/abs/2603.15401v2) | El primero halla 33,9 → 50,5 % con habilidades curadas en ocho dominios. En el segundo, dedicado al software, 92 de 98 habilidades carecen de efecto significativo y la media cambia de 76,6 a 76,9 %. El dominio y el control son decisivos. |
| [HSE](https://arxiv.org/html/2610.35616v1) y [AFTER](https://arxiv.org/abs/2606.23127) | Hay transferencia de procedimientos entre modelos y entornos. HSE incluso prueba con Pi. Congelar la biblioteca antes de evaluar un modelo nuevo y contabilizar el trabajo del modelo que la creó. |
| [SWE-ContextBench](https://arxiv.org/abs/2602.08316) y [SWE-Bench-CL](https://arxiv.org/abs/2507.00014) | Proporcionan tareas relacionadas y orden temporal. Medir deriva y olvido en revisiones sucesivas. Una memoria textual bien seleccionada es un control imprescindible. |
| [Counterfactual Trace Auditing](https://arxiv.org/abs/2605.11946) | La tasa de éxito puede ocultar cambios de comportamiento. Observar trabajo duplicado, edición de archivos ajenos, verificaciones omitidas y retorno al modelo. |
| [Refazer](https://www.microsoft.com/en-us/research/publication/learning-syntactic-program-transformations-examples/), [Blue-Pencil](https://www.microsoft.com/en-us/research/video/blue-pencil-modeless-program-synthesis/) y [Getafix](https://engineering.fb.com/2018/11/06/developer-tools/getafix-how-facebook-tools-learn-to-fix-bugs-automatically/) | Aprender transformaciones de ediciones y del historial precede a los LLM. Tomar en serio una regla manual y el análisis estructural como rivales. |
| [Síntesis con contraejemplos](https://arxiv.org/abs/1407.5397) y [desambiguación por ejemplos](https://www.microsoft.com/en-us/research/publication/user-interaction-models-for-disambiguation-in-programming-by-example/) | Buscar el caso mínimo donde dos programas compatibles discrepan es una idea conocida. La hipótesis aquí es que pagar por esa evidencia selectivamente mejora el coste de mantener automatizaciones en repositorios vivos. |

### Qué se puede conseguir hoy

| Alternativa | Lo que ya ofrece | Implicación |
|---|---|---|
| [Pi y Durable](https://pi.dev/), [extensión de optimización](https://pi.dev/packages/pi-autoresearch?name=todo), [Claude Code](https://code.claude.com/docs/en/workflows), [T3 Code](https://t3.codes/docs/workflows) | Extensiones, flujos persistentes o programables, optimización iterativa. La extensión de Pi es de terceros. | Ser invocable desde otras herramientas por entrada y salida estándar. Ofrecer una razón medible para delegar. |
| [Sico de Microsoft](https://github.com/microsoft/Sico/blob/main/docs/technical_report.md) y [Rote](https://github.com/trevhud/rote) | Compilan procedimientos a acciones parametrizadas o flujos con partes deterministas. | Tratar la fuente y el contrato como activos portables. El ejecutable es un derivado local. |
| [agent-jit-runtime](https://pypi.org/project/agent-jit-runtime/) | Extrae Python con comprobaciones y recuperación. El autor informa un 24 % menos de tokens y aproximadamente un 6 % menos de dólares en soporte repetitivo. En 15 tareas de AppWorld no compiló nada. | Medir frecuencia real, reconocimiento y coste neto. No confundir tokens cacheados con ahorro monetario. |
| [AgentJIT](https://github.com/agent-jit/AgentJIT) y [sus pruebas](https://github.com/agent-jit/AgentJIT/blob/main/docs/superpowers/specs/2026-07-06-benchmark-findings.md) | Proyecto distinto del anterior. En 24 proyectos Go sintéticos todos compilaban, pero un script acertó 8 migraciones y la herramienta manual 24. | Una compilación verde es una comprobación débil. Exigir verificación del comportamiento solicitado y de lo que debía quedar intacto. |
| [Etchplan](https://github.com/Egoist-Machines/etchplan) y [agent-compiler](https://github.com/woustachemaxd/agent-compiler) | Ya documentan observación, ejecución en paralelo sin aplicar, revisión o retirada de rutinas. | El desafío es verificar ediciones útiles en estados nuevos del repositorio, incluidos los que deben permanecer sin cambios. |

**Posicionamiento.** La contribución defendible sería publicar un sistema y un banco reproducible que midan cuántos cambios nuevos puede completar un agente después de aprender de diffs anteriores, cuánto trabajo evita y cuándo deja de merecer confianza. Hay antecedentes para cada componente. La revisión no demuestra prioridad ni exclusividad.

## 03 / Dos pruebas propias

### A. ¿Una regla local aprende algo que se pueda reutilizar?

Elegimos una relación del repositorio visible en Git. Cuando se añade un prototipo C a `csrc/sys.h`, ¿también aparece una declaración en `src/sys.blood` y podemos anticipar sus tipos? Algunos símbolos son de uso interno y exponerlos sería un error. Es un caso retrospectivo, elegido tras estudiar el proyecto. No se propuso ni aplicó ningún cambio a sus contratos públicos.

Se ordenaron las 23 revisiones que modificaron la cabecera por la cadena del primer progenitor hasta `bfb6daa`. Las primeras siete forman el periodo inicial. En las 16 siguientes aparecieron 53 símbolos elegibles en 14 revisiones. Para cada revisión, se aprenden pares únicamente del padre. Se oculta el archivo objetivo de esa revisión hasta puntuar. El resto del código de la misma revisión se considera disponible, como si el agente ya hubiera escrito el consumidor del nuevo símbolo. **Es completar un cambio parcial, no predecir un commit entero.**

| Método | Coinciden de 41 esperadas | Propuestas de más entre 12 internas | Esperadas sin resolver |
|---|---:|---:|---:|
| Copiar un patrón de tipos completo previamente observado | 24 | 3 | 17 |
| Mismo patrón y además uso visible en Blood | 23 | 0 | 18 |
| Aprender y recombinar correspondencias de tipos, con uso visible | **33** | **0** | **8** |
| Regla manual para enteros y buffers, con uso visible | **34** | **0** | **7** |

**Qué aprendimos.** Descomponer la firma permitió cubrir diez casos más con la misma comprobación. Por ejemplo, se pudo recombinar la firma de `sys_wire_send`. La comprobación descartó tres propuestas de más, incluidas `sys_proc_shutdown` y `sys_wire_tick`, y dejó fuera un acierto de la regla completa, `sys_clone`. La presencia de una llamada constituye una señal muy fuerte en esta muestra. La escribió un humano en el piloto. Por sí sola detectó 36 de los 41 casos positivos y ninguno de los 12 negativos, pero no genera tipos.

La regla aprendida acertó 33/41, un 80,5 % de cobertura positiva. La manual llegó a 34/41. En un proyecto aislado con una convención tan estable, usaría el generador manual si ya existe. El valor por demostrar es obtener buenas reglas para muchos proyectos sin escribir un generador por cada uno.

**Límites.** Se comparan símbolo, nombre, resultado, orden, tipos y mutabilidad. No se prueban nombres de parámetros, sintaxis completa, integración ni ABI. La detección por expresiones regulares, la agrupación de puntero con longitud y las condiciones de uso son ingeniería manual. La tabla se infiere mediante conteos y se rechaza si hay conflicto. La regla manual y las otras variantes se exploraron en esta muestra. Los ejemplos de una revisión están correlacionados. Cero fallos sobre doce negativos no estima seguridad de producción. No hay LLM de control ni ahorro de inferencia medido.

### B. ¿Debería quedar un binario?

Se congelaron ocho correspondencias aprendidas en la séptima revisión, `5bd71ec812`. Con ellas se generó y compiló un programa temporal en Blood 0.0.26, sin acceder a la red. Se le pasaron en un lote las 36 firmas normalizadas con uso visible. Obtuvo 31 coincidencias, 5 abstenciones y el mismo resultado que ambas variantes de Python. La tabla congelada dispone de menos ejemplos que la actualizada de la prueba A.

| Ejecutor del mismo lote | Mediana de 31 pasadas |
|---|---:|
| Python 3.15.2 en el proceso ya iniciado | 0,037 ms |
| Ejecutable Blood en un proceso nuevo | 4,553 ms |
| Python en un proceso nuevo con `-S` | 21,558 ms |

Medición en macOS ARM64, tres calentamientos y orden barajado por ronda. Se incluye el arranque de los procesos externos y sus tuberías. Se excluyen Git, extracción y normalización, generación de parche y verificación. La ejecución en proceso es una referencia de diseño, no una comparación justa entre lenguajes. Una compilación local tardó 2,882 s y produjo 119.043 bytes sin empaquetado específico. No se midió el compilador en frío de forma controlada.

**Decisión.** Frente a lanzar ese Python en cada ocasión, recuperar solo la compilación exigiría unas 170 invocaciones de ese lote. Frente a la tabla ya cargada no hay punto de equilibrio en esta medición. Empezar con un ejecutor fijo que recibe datos. Permitir exportar un binario independiente cuando aporte distribución o rendimiento demostrado. No instalar un compilador en cada máquina.

### Economía del proyecto

En el lote local `build/bench/iteraciones/intentos.csv` con `lote=finals` y `agente=v15`, los 78 intentos de DeepSeek tuvieron una mediana de siete solicitudes y USD 0,001277 de coste registrado. El coste total informado fue USD 0,193268 con 76 aciertos. Son 26 tareas repetidas tres veces con condiciones particulares. **No miden recurrencia orgánica.** Sirven para evitar una mala inversión.

Si producir una herramienta cuesta USD 0,01 y cada reutilización evita un 25 % de ese gasto mediano, hacen falta **32 aciertos útiles** para recuperar la inversión, incluso suponiendo coste cero de detección, verificación y fallos. Una regla inferida localmente sin modelo cambia esa cuenta. Es el motivo para empezar por aprendizaje barato, diferido y por fragmentos.

## 04 / La demostración y el activo público

**Escena 1.** Un agente termina un cambio real y el registro se completa de la forma habitual. Se ven el diff y el coste de aprender. **Escena 2.** Un segundo modelo implementa otro comando. Con la inferencia ya desconectada, el ejecutor registrado completa la parte repetitiva y conserva los alias anteriores. **Escena 3.** Se sustituye la estructura del registro por la de una revisión posterior. La herramienta detecta la incompatibilidad y explica qué supuesto dejó de cumplirse. **Escena 4.** Una corrección aceptada alimenta una nueva versión. Repetir con un comando reservado que no se haya usado para construirla.

Publicaría conjuntos de tres casos con una misma intención aparente. Uno admite el cambio, otro debe dejar el código intacto y el tercero exige aprender de nuevo. Incluir versiones de referencia, entradas saneadas, presupuesto, verificador, curva de aprendizaje y contraejemplos, según las licencias de cada proyecto. Distribuir un protocolo sencillo de entrada y salida para que Pi, Claude Code, Codex o cualquier laboratorio puedan competir sin adoptar el producto. No enviar información privada ni publicar sin autorización.

**La pregunta científica.** ¿Cuánta inferencia futura evita una corrección aceptada antes de que caduque, descontando todo el trabajo gastado en aprenderla, elegirla y mantenerla? Una mejora replicable en esa curva tendría más valor que contar cuántas reglas guarda el agente.

## 05 / Datos de la investigación

- [53 observaciones históricas](muestra.csv). Agrupar por revisión y contar los resultados de cada método. `match` identifica un acierto, `miss` un positivo omitido, `abstain` un negativo respetado y `spurious` una propuesta indebida. La columna `all_names` considera solo el nombre.
- [Mediciones del lote nativo](tiempos.json). Incluyen la revisión, la tabla congelada, la plataforma y las 31 muestras por ejecutor. Para estimar la amortización, dividir el tiempo de compilación por la diferencia positiva entre medianas externas y redondear hacia arriba.

Estos adjuntos conservan los resultados. El trabajo de reproducibilidad del [programa](../programa.md) incluye reconstruir el estudio a partir del historial. Los scripts de prueba locales y los ejecutables temporales quedan fuera del repositorio.
