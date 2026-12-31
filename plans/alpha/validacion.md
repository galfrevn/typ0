# Validación, economía y lanzamiento

La pregunta de inversión es cuánto trabajo futuro evita una corrección mientras siga siendo válida. La pregunta de producto es cuántos tickets nuevos se resuelven correctamente con el mismo presupuesto. Fijar protocolo y umbrales antes de abrir datos reservados. Distinguir mediciones, simulaciones y metas en todo informe.

## Evidencia de partida

| Estudio realizado sobre la base histórica | Lectura para la implementación |
|---|---|
| [53 firmas](investigacion/muestra.csv). La regla aprendida cubrió 33 de 41 positivas y no añadió ninguna de las 12 internas. El control manual cubrió 34. | Incluir generadores manuales como control fuerte. Una coincidencia de tipos no valida sintaxis, integración o ABI. |
| [Ejecución nativa](investigacion/tiempos.json). Lote de 36 firmas, 31 aciertos y cinco abstenciones. Medianas de 0,037 ms en Python ya cargado, 4,553 ms en proceso Blood nuevo y 21,558 ms en proceso Python nuevo. Compilar costó 2,882 s. | Unas 170 invocaciones para amortizar la compilación frente a lanzar Python cada vez. El intérprete ya cargado fue más rápido en ese microcaso. No incluye selección ni validación del parche. |
| [Mapa histórico](investigacion/fabrica.md). En 85 revisiones con varios archivos, el combinado acertó al menos un destino entre tres en 68,46 %, frente a 63,97 % por frecuencia. Precisión individual de 23,66 %. | El intervalo exploratorio de la diferencia incluye cero. Usar la señal para precarga y orden de revisión. Mantener todas las comprobaciones obligatorias. |
| Lote histórico de desarrollo `finals` con DeepSeek, 26 tareas por tres pasadas. V15 registró 76 éxitos por USD 0,193268. Pi 1.12.0 registró 74 por USD 0,183356. | El coste por éxito fue ligeramente superior en el agente base. Las llamadas incluyen fallos. No se evaluó aprendizaje en ese lote. Conservar los importes como referencia histórica y volver a medir antes de comparar versiones actuales. |

### Sensibilidad histórica, sin proyección comercial frente a Pi

A calidad fija, el ahorro hipotético de inferencia es `w × r × a − c`. El parámetro `w` es la fracción de gasto repetible, `r` la fracción que se reutiliza bien, `a` el gasto evitado en cada acierto y `c` el sobrecoste amortizado relativo al gasto base. El cálculo omite CPU, revisión humana, cambios de precio y pérdida de calidad.

| Perfil supuesto | w | r | a | c | Ahorro frente al agente base | USD por 1.000 éxitos con aquella tarifa |
|---|---:|---:|---:|---:|---:|---:|
| Proyecto nuevo | 10 % | 50 % | 60 % | 3 % | 0 % | 2,54 |
| Repositorio activo | 30 % | 65 % | 70 % | 3 % | 10,65 % | 2,27 |
| Mantenimiento repetitivo | 60 % | 80 % | 75 % | 3 % | 33 % | 1,70 |

La [auditoría de sensibilidad](auditoria/sensibilidad.csv) muestra por qué se retiró la previsión competitiva. Con el perfil intermedio, aplicar el multiplicador 0,8935 al coste histórico por éxito de V15 arroja un 8,30 % menos que Pi. Si se omite solo `raman-fitting` en ambos grupos, el cálculo da **1,87 % más**. Ese caso absorbió el 36,1 % y el 41,7 % de los gastos respectivos. Mantenerlo en la estimación principal. Publicar sensibilidad por tarea y por proyecto. Ninguna cifra de este ejercicio mide una fábrica en funcionamiento.

Una herramienta de USD 0,01 que evite un 25 % de un intento de USD 0,001277 requiere al menos 32 aciertos para amortizarse antes de considerar gastos adicionales. C06 busca cuántos usos quedarían realmente disponibles.

## Qué decisión toma cada prueba

| Trabajo | Qué observa | Qué permite decidir |
|---|---|---|
| G00 · aviso local | Una corrección verificable, activación deliberada, siguiente diff pertinente, caso correcto, esquema incompatible y revocación. | Si el mecanismo de lectura funciona sin cola ni permisos adicionales. La eficacia exige comparar con y sin aviso. |
| C06 y L14 · recurrencia y atribución | Historia de desarrollo anterior y posterior a la elegibilidad. Recorrido pareado con y sin síntesis. | En qué familias ensayar automatización y cuándo conviene conservar una comprobación o generador manual. |
| L10 y G01 · operación por proyecto | Evidencia local independiente, límites y autorización por propósito. | Si una versión puede proponer o ejecutar en copia. Una simulación de G01 solo acredita el recorrido técnico. |
| E01, E02 y G02 · integración | Protocolo fijado previamente, controles reproducibles y futuros alternativos desde el mismo estado. | Qué fallos impiden integrar el mecanismo. Los casos usados aquí se excluyen del examen final. |
| G04 · generalización | Producto congelado y evaluación por terceros con proyectos reservados. | Qué afirmaciones se pueden sostener sobre calidad, ahorro y transferencia. No autoriza una operación local. |

Separar tres fuentes de juicio. El **verificador operativo** decide si un parche cumple los requisitos e invariantes. La **selección por proyecto** mide resultados posteriores de una versión candidata en sombra y permite a un responsable decidir sobre ella. El **examen de producto** lo administra un equipo independiente sobre una versión congelada. Mantener separados datos, identificadores de acceso y feedback. L10 y L14 separan por tiempo la evidencia de selección de cada receta en el historial de desarrollo local. No requieren los conjuntos globales custodiados por C04. Los resultados del examen final nunca alimentan el catálogo ni el selector.

## Pilotos sin cola

### C06 · vida útil

Procesar un historial de desarrollo autorizado en orden temporal desde el primer progenitor. El piloto local puede empezar con una familia y registrar falta de muestra. En paralelo, C09 analiza 300 cambios consecutivos en al menos seis proyectos autorizados de desarrollo. Etiquetar operaciones, generadores disponibles y trabajo residual. Treinta oportunidades en tres repositorios y dos estructuras orientan la búsqueda. Contarlas agregadas no garantiza recurrencia útil dentro de ningún proyecto.

Para cada proyecto, operación y versión de esquema usar un registro cronológico con estas columnas.

| Campo | Regla de cómputo |
|---|---|
| Primera corrección y primer aviso | Registrar el primer diff pertinente posterior, si se habilitó el aviso, su resultado y el esfuerzo de revisión. |
| Corte de síntesis | Tercera revisión positiva independiente con al menos dos valores distintos. Congelar receta y prefijo. |
| Corte de elegibilidad técnica | Primer momento posterior con cinco positivos y diez negativos reales cercanos independientes de selección para esa versión, sin violaciones conocidas. Si faltan casos, registrar «no alcanzado». |
| Fecha de activación | Autorización efectiva, posterior a revisión de utilidad y vigencia. Separar la simulación retrospectiva y la activación real. |
| Caducidad | Primer cambio incompatible, revocación o retirada. Si termina la muestra antes, informar seguimiento incompleto. |
| Oportunidades y retorno | Contar por separado oportunidades estrictamente posteriores al corte y a la activación hasta la caducidad. Contabilizar también familias sin usos y todo el coste previo. |

[Comandos](auditoria/comandos.csv) ofrece ocho revisiones con altas durante la vigencia de `PARSE_NAMES`. Incluso suponiendo suficientes negativos, se agotan con los tres ejemplos y cinco positivos. El esquema siguiente tiene cinco altas en una sola revisión. [Registros de pruebas](auditoria/registros.csv) ofrece 26 revisiones con altas tras las primeras ocho. Una regla manual que cambia guiones bajos por guiones acertó 36 de 39 pares y 23 de 26 conjuntos completos. Faltan negativos reales y comprobación de orden, condiciones de plataforma y comportamiento. Ambos estudios son retrospectivos de desarrollo. Usarlos para ensayar caducidad y comparar contra una regla simple.

### G00 y G01 · utilidad inmediata y automatización

- **Avisos.** Comparar en copias equivalentes sin aviso, con nota textual, con validación manual y con el nuevo aviso. Usar la misma información inicial y un caso de no intervención. Separar detecciones correctas de errores evitados. Medir avisos innecesarios por diff pertinente, omisiones, aceptación y minutos humanos. Si la misma persona ya vio la solución, usar otro revisor o tarea equivalente para evitar contaminar la comparación.
- **L14.** Sobre la familia de desarrollo de C06 y con el protocolo E01, congelar el ejecutor general y los adaptadores antes de mostrar los casos posteriores. Comparar F con F0 usando mismo contexto, permisos, modelo, selector, presupuesto y generadores existentes. Auditar origen de cada parámetro y fragmento. Una variante escrita a mano cuenta para ambos brazos. Un acierto que presupone la respuesta futura invalida el caso.
- **Prueba de utilidad local.** Separar los ejemplos usados para sintetizar, los que permiten reunir evidencia en sombra y las oportunidades posteriores. Medir esas últimas con la versión congelada y sin reintroducir respuestas del verificador. Exigir preservación, beneficio neto estimado positivo frente al control viable y mejora atribuible a la síntesis antes de recomendar su activación. Si faltan oportunidades o la estimación es incierta, permanecer en sombra. Nunca presentar el beneficio estimado como ahorro observado. Recalcular tras usos reales y retirar las variantes que pierdan utilidad.
- **Prueba de recorrido.** En G01 demostrar un éxito con datos completos, un segundo intento sin cambios, un caso ambiguo, una invalidación y una revocación. Un ejercicio offline con entradas estructuradas acredita la ejecución de la subtarea. Para afirmar transferencia entre modelos, registrar separadamente un ensayo con dos modelos reales y biblioteca congelada. Si solo hay simulación, etiquetarla. G11 certifica el caso particular de dos proveedores externos.

## Protocolo de integración y generalización

1. **Congelar antes de decidir.** E01 fija población, criterio de elegibilidad independiente del selector, versiones, modelos, tarifas, recursos, intentos, hipótesis primaria, margen de precisión y techo de gasto. Mantener en el informe todos los tickets asignados aunque no exista regla o el intento no llegue a ejecutarse. Una abstención solo resuelve el caso si ese era el resultado exigido por el evaluador. En los demás casos contabilizar el desenlace de la ruta alternativa. Separar éxito autónomo y asistido. Un fallo de infraestructura, censura o abandono nunca puntúa como éxito verificado. Informar las cohortes incompletas y su sensibilidad.
2. **Separación de datos.** C04 reserva proyectos, familias y secuencias completas, retira duplicados y mantiene bajo custodia el examen. L06 a L08 reciben contratos y ejemplos de desarrollo. Ocultar objetivos futuros, respuestas y escenarios privados al agente, controlador de aprendizaje y adaptadores. El equipo evaluador recibe un candidato congelado. Para un nuevo proyecto autorizar solo el prefijo histórico previsto en el protocolo. Ningún caso revelado para corregir el producto volverá a puntuar.
3. **Controles de E02.** A es el agente base. B recupera una habilidad textual curada. C revalida un parche exacto. D usa un script generado una vez con las mismas demostraciones. E usa el mejor generador instalado o manual. F0 mantiene intérprete, selector, adaptadores, restricciones y generadores de F, con la síntesis aprendida y sus derivados deshabilitados. F añade la síntesis y sus programas con las mismas capacidades habilitadas que F0. Fijar esas capacidades antes del contraste. Contrastar F con F0 para atribución y con el mejor control automático viable fijado en selección para beneficio práctico. Registrar el trabajo humano de construir controles.
4. **Escenarios.** Regresiones reproducibles, funciones con base verde, preservación de nombres y alias, negativos cercanos, migraciones, permisos revocados y cambios de contrato. En regresiones compatibles, `race --prove --replay` exige salida 1 dos veces en la base y 0 dos veces en el candidato. Añadir criterios externos de comportamiento. Las dos ramas de cada contraste reciben el mismo estado inicial sin compartir memoria mutable.
5. **G02.** Tras probar la combinación local en G06 y los controles de las tres familias en E02, usar seis tickets reservados de integración × tres continuaciones × cinco configuraciones (A, B, E, F0, F) = **90 episodios** antes de réplicas. Desde el mismo checkpoint conservar contrato, cambiar documentación irrelevante o retirar una estructura necesaria. Medir éxito conjunto en los tres futuros. Separar estas pruebas de las mediciones de optimizaciones adicionales.
6. **Transferencia.** Aprender con un modelo fuerte, congelar la biblioteca y probar tickets inéditos con otro más económico. Ejecutar un control sin transferencia. En un recorrido adaptativo separado, revelar únicamente feedback legítimo disponible en uso ordinario tras terminar cada tarea, sin introducir veredictos del examen. Medir consistencia de cuatro intentos por separado de escoger el mejor entre cuatro.
7. **Ablaciones de G08.** Retirar de a uno mapa, políticas, programas, desacuerdo, invalidación selectiva, predicción, ejecución optimista, especulación y evolución. Comparar intérprete ya cargado y derivado nativo con selección y comprobación incluidas. La selección perfecta sirve solo de techo experimental. Cada optimización tiene su propio resultado y presupuesto.
8. **G04.** Reservar al menos seis repositorios distintos de los de desarrollo. Reunir como punto de partida 120 positivos inéditos y 120 negativos reales, con 40 cambios de contrato entre ambos. Sumar 180 negativos sintéticos identificados y reportados aparte. Dimensionar finalmente según precisión, sin inflar la muestra con réplicas.
9. **Presupuesto de E03.** Ejecutar primero controles deterministas. Calibrar rutas de pago con 24 casos de desarrollo. La matriz inicial de 240 casos × dos modelos × cinco brazos (A, B, D, F0, F) × tres réplicas suma **7.200 episodios**. Presupuestar aparte C, E, pruebas externas, negativos sintéticos, transferencia y ablaciones. Reservar recursos mediante F05. Toda inferencia externa de los componentes nuevos y sus evaluaciones, incluso gratuita, requiere autorización y F10. En la cola usar F15. Los ensayos pueden usar modelos locales autorizados sin proveedor externo. Si faltan recursos, informar el subconjunto cubierto, esfuerzo censurado y decisión pendiente. Nunca completar una matriz empírica con respuestas simuladas.
10. **Comparación externa.** Medir Pi y T3 Code según su función, indicando motor subyacente y versiones. Igualar modelo, contexto, permisos, hardware, presupuesto y verificadores cuando sea posible. Incluir otros harnesses y fábricas comparables. Presentar por separado motor y orquestación con todas las diferencias.

## Métricas y reglas de decisión

```text
Coste por éxito = gasto total del brazo sobre todos los tickets asignados
                  / tareas completas con aceptación independiente

Beneficio neto de una versión = gasto del control en oportunidades equivalentes
                              menos gasto total de la ruta con aprendizaje
```

Contar adquisición, síntesis, selección, llamadas para deducir parámetros, caché, CPU, almacenamiento, carreras descartadas, verificaciones, reintentos, mantenimiento, recuperación, ayuda humana y fallos. Atribuir costes compartidos mediante un criterio prefijado, sin duplicar importes. Informar desembolso directo, minutos humanos y cálculo adicional con una tarifa explícita. Informar importes conocidos, estimados y ausentes por separado. Si no hay éxitos, indicar gasto total y «sin éxitos». Las oportunidades sin automatización cuentan en el denominador de cobertura.

Clasificar por separado tarea íntegra sin modelo, subtarea sin inferencia incluida la resolución de parámetros y ejecución mecánica sin modelo con parámetros deducidos antes por un modelo. Medir consumo, p50 y p95, coste y calidad del recorrido completo, abstenciones, regresiones, errores silenciosos, invalidaciones innecesarias y tareas hasta recuperar cobertura. Ponderar por recurrencia del tráfico consecutivo. Un banco artificialmente equilibrado no estima por sí solo el ahorro de un usuario.

| Criterio para sostener una afirmación de eficacia de producto | Condición propuesta para el examen final |
|---|---|
| Calidad | Tasa observada de éxito al menos igual al control principal. El límite inferior del intervalo pareado del 95 % de la diferencia debe superar −2 puntos porcentuales. Sin retroceso observado en continuaciones con cambios. |
| Coste y atribución | Al menos 20 % menos coste por éxito en la familia predefinida frente al control principal, con intervalo que excluya ahorro nulo. Mostrar además reducción observada de extremo a extremo en toda la población asignada y mejora frente a F0 antes de atribuir el ahorro al aprendizaje. |
| Preservación | Cero escrituras fuera de alcance, cero aceptaciones de reglas caducadas, cero errores aceptados internamente que fallan la verificación externa y cero aceptaciones indebidas en los 120 negativos reales y 180 sintéticos, reportados por separado. Un incidente suspende la versión. |
| Utilidad | Resolver al menos 30 % de las subtareas positivas inéditas sin inferencia para esa parte, incluidas las oportunidades que el selector no detectó. |
| Recuperación | Abstenerse ante contrato incompatible. No aceptar un aumento de más de 10 % del p95 total. Medir recuperación e intervención. |

**Precisión.** Las 7.200 ejecuciones ilustran gasto, con 240 casos iniciales. Si el 10 % de los pares discrepara y el efecto observado fuese cero, incluso 240 pares independientes darían un semiancho bilateral aproximado del 95 % de `1,96 × √(0,10 / 240) ≈ 4 puntos`. En el piloto de firmas, nueve de los doce negativos vienen de una sola revisión. Estimar discordancia y correlación en desarrollo, dimensionar antes de abrir el examen y priorizar proyectos independientes sobre réplicas.

Alternar el orden de brazos con cachés equivalentes. Estimar intervalos pareados remuestreando proyectos y secuencias completas. Publicar sensibilidad al retirar cada proyecto y cada tarea por turno. Con pocos grupos o intervalos imprecisos, clasificar como exploratorio. Para ampliar, seguir un procedimiento prefijado o reservar otro conjunto independiente. El examen nunca decide automáticamente la autorización local. Cero incidentes observados no demuestra riesgo nulo.

## Verificación operativa y salida

| Riesgo | Prueba y respuesta exigida |
|---|---|
| Saturación | Subir carga por etapas con workers reales y simulados identificados. Medir tasa de tareas correctas, CPU, RAM, disco, colas, cuotas, coste y latencia del primer frame. Aplicar contrapresión antes del agotamiento. No anunciar densidad por extrapolación del binario. |
| Duplicación o caída | Interrumpir reserva, persistencia, verificación y creación de PR. Reenviar eventos fuera de orden. Recuperar una sola entrega y conciliar el gasto de todos los intentos. |
| Estado obsoleto | Alterar base, política, sesión de acceso, biblioteca y verificador durante la tarea. Una decisión anterior no puede autorizar una versión distinta. |
| Fuga de datos | Usar marcadores ficticios en archivos excluidos, otro proyecto y evaluación reservada. Verificar que quedan fuera de prompts, logs, copias, web y exportaciones. Ante fallo, parar el componente afectado y revisar alcance. |
| Desinstalación o degradación | Deshabilitar Factory y Learning, perder el servicio o usar un auxiliar incompatible. Conservar conversación, configuración y capacidad de programar. El usuario decide si exportar o purgar memoria. |
| Recuperación del servicio | Restaurar copia, reconectar workers y rotar credenciales de prueba. Registrar pérdida de datos y tiempo de recuperación observados. Conservar revocaciones y reconciliar publicaciones externas antes de reanudar. |

**Distribución progresiva.** La aprobación técnica de una capacidad experimental requiere evidencia de su perfil y no concede autoridad de edición ni avala afirmaciones comerciales. Pasar por observación interna, propuestas revisadas, ejecución aislada autorizada, equipos piloto y disponibilidad por plataforma. Habilitar de forma separada aprendizaje, optimizaciones, publicaciones y acceso remoto. Si una capacidad falla, bloquearla sin inutilizar el agente básico. Revertir punteros y auxiliares a una combinación comprobada, restaurar datos compatibles y conservar registros de incidentes. Validar migraciones y recuperación antes de etiquetar.

**Activo público.** Preparar tríos de casos con intención parecida donde corresponde actuar, abstenerse o reaprender. Entregar manifiesto de revisión, entradas saneadas, límites, escenario de referencia, costes, resultados por tarea, fallos minimizados y guía para que otro agente pueda competir. Retirar del examen futuro los casos publicados. Revisar licencias, autorizaciones y secretos antes de cualquier publicación. Incluir la curva de aprendizaje, el efecto de cambiar modelo y los controles que ganaron. No publicar material de clientes ni lanzar servicios desde este plan.
