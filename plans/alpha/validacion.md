# Validación, economía y lanzamiento

La pregunta de inversión es cuánto trabajo futuro evita una corrección mientras siga siendo válida. La pregunta de producto es cuántos tickets nuevos se resuelven correctamente con el mismo presupuesto. Fijar protocolo y umbrales antes de abrir datos reservados. Distinguir mediciones, simulaciones y metas en todo informe.

## Evidencia de partida

| Estudio realizado sobre la base histórica | Lectura para la implementación |
|---|---|
| [53 firmas](investigacion/muestra.csv). La regla aprendida cubrió 33 de 41 positivas y no añadió ninguna de las 12 internas. El control manual cubrió 34. | Incluir generadores manuales como control fuerte. Una coincidencia de tipos no valida sintaxis, integración o ABI. |
| [Ejecución nativa](investigacion/tiempos.json). Lote de 36 firmas, 31 aciertos y cinco abstenciones. Medianas de 0,037 ms en Python ya cargado, 4,553 ms en proceso Blood nuevo y 21,558 ms en proceso Python nuevo. Compilar costó 2,882 s. | Unas 170 invocaciones para amortizar la compilación frente a lanzar Python cada vez. El intérprete ya cargado fue más rápido en ese microcaso. No incluye selección ni validación del parche. |
| [Mapa histórico](investigacion/fabrica.md). En 85 revisiones con varios archivos, el combinado acertó al menos un destino entre tres en 68,46 %, frente a 63,97 % por frecuencia. Precisión individual de 23,66 %. | El intervalo exploratorio de la diferencia incluye cero. Usar la señal para precarga y orden de revisión. Mantener todas las comprobaciones obligatorias. |
| Lote histórico de desarrollo `finals` con DeepSeek, 26 tareas por tres pasadas. V15 registró 76 éxitos por USD 0,193268. Pi 1.12.0 registró 74 por USD 0,183356. | El coste por éxito fue ligeramente superior en el agente base. Las llamadas incluyen fallos. No se evaluó aprendizaje en ese lote. Conservar los importes como referencia histórica y volver a medir antes de comparar versiones actuales. |

### Escenarios económicos, sin atribuirlos a resultados

A calidad fija, el ahorro de inferencia estimado es `w × r × a − c`. El parámetro `w` es la fracción de gasto repetible, `r` la fracción que se reutiliza bien, `a` el gasto evitado en cada acierto y `c` el sobrecoste amortizado relativo al gasto base. El cálculo no modela CPU, revisión humana, cambios de precio ni pérdida de calidad.

| Perfil supuesto | w | r | a | c | Ahorro frente al agente base | USD por 1.000 éxitos con aquella tarifa | Contra Pi solo si se conserva la relación histórica |
|---|---:|---:|---:|---:|---:|---:|---:|
| Proyecto nuevo | 10 % | 50 % | 60 % | 3 % | 0 % | 2,54 | 2,6 % más caro |
| Repositorio activo | 30 % | 65 % | 70 % | 3 % | 10,65 % | 2,27 | 8,3 % más barato |
| Mantenimiento repetitivo | 60 % | 80 % | 75 % | 3 % | 33 % | 1,70 | 31,2 % más barato |

Con el perfil intermedio, igualar el coste histórico por éxito de Pi requeriría que aproximadamente 12,2 % del gasto inicial fuera repetible. Es una sensibilidad a supuestos, no una previsión de mercado. El coste real debe incluir preparación, workers descartados, errores, almacenamiento y verificación. Una herramienta de USD 0,01 que evita 25 % de un intento de USD 0,001277 requiere al menos 32 aciertos para amortizarse antes de considerar gastos adicionales.

## Protocolo de evaluación

1. **Frecuencia.** Muestrear 300 cambios consecutivos en al menos seis proyectos de desarrollo autorizados. Etiquetar operaciones repetidas, casos donde ya hay generador y coste residual. Buscar al menos 30 oportunidades en tres repositorios y dos estructuras. Si escasean, revisar la familia y publicar la limitación.
2. **Separación.** Reservar conjuntos disjuntos para enseñar, elegir variantes y evaluar. Separar familias, repositorios y revisiones completas. Retirar duplicados. Solo el prefijo histórico autorizado es visible. El verificador reservado y las respuestas permanecen fuera del proceso, memoria y prompts. Un caso revelado para reparar el sistema deja de puntuar como evidencia futura.
3. **Controles.** A es el agente base. B recupera una habilidad textual curada. C revalida un parche exacto. D usa un script generado una vez con las mismas demostraciones. E usa el mejor generador existente o manual. F usa memoria ejecutable con selección y abstención reales. Fijar el control principal por calidad y coste en selección, antes de evaluar.
4. **Escenarios.** Regresiones con fallo reproducible, funcionalidades sobre base verde, preservación de nombres y alias, negativos cercanos, migraciones, permisos revocados y cambios de contrato. En regresiones compatibles usar `race --prove --replay` para comprobar salida 1 dos veces en la base y 0 dos veces en el candidato. Probar criterios de negocio independientes incluso si el build pasa.
5. **Matriz de integración.** Seis tickets reservados de integración × tres continuaciones × cuatro configuraciones (A, B, E, F) = 72 episodios antes de réplicas. Desde el mismo checkpoint conservar contrato, cambiar documentación irrelevante o retirar una estructura necesaria. Medir éxito conjunto en las tres ramas. No reutilizar estos tickets como examen final.
6. **Transferencia.** Aprender con un modelo fuerte, congelar biblioteca y probar tickets inéditos con otro más económico. Incluir proyectos de control sin biblioteca y un segundo recorrido adaptativo. En este último revelar solo feedback disponible en uso normal tras cada tarea. Medir consistencia de cuatro intentos por separado de escoger el mejor entre cuatro.
7. **Ablaciones.** Retirar de a uno mapa, políticas, programas, desacuerdo, invalidación selectiva, predicción, ejecución optimista, especulación y evolución. Comparar intérprete y derivado nativo. Una selección perfecta sirve únicamente de techo experimental. Incluir gastos de búsqueda y mantenimiento en las rutas reales.
8. **Estudio ampliado.** Reservar al menos seis repositorios de evaluación distintos de los usados en desarrollo. Reunir 120 positivos nuevos y 120 negativos reales, con 40 cambios de contrato distribuidos entre ambos. Sumar 180 negativos sintéticos identificados y reportados aparte. En ningún caso inflar cobertura con copias de ejemplos.
9. **Presupuesto.** Ejecutar primero controles deterministas. Calibrar rutas de pago con 24 casos de desarrollo. Para 240 casos, dos modelos, cuatro brazos de pago (A, B, D, F) y tres réplicas, la matriz suma 5.760 episodios. Contabilizar aparte C, E, controles externos, negativos sintéticos, transferencia y ablaciones. Autorizar un techo antes de comenzar. Si se agota, reportar trabajo censurado y resultados parciales.
10. **Comparación externa.** Medir Pi y T3 Code según su función, indicar el motor subyacente y comparar un mismo modelo cuando sea posible. Añadir otros harnesses y factories como controles cuando permitan igualar contexto, permisos, hardware, presupuesto y verificadores. Publicar configuración y diferencias. Incluir una comparación de orquestación y otra del motor para no atribuir al frontend el rendimiento del modelo.

## Métricas y reglas de decisión

```text
Coste por éxito = gasto de todos los intentos y de mantener la biblioteca
                  / tareas completas con aceptación independiente

Beneficio acumulado de una versión =
    gasto del control pareado en oportunidades equivalentes
    menos gasto de adquisición, selección, inferencia, CPU, almacenamiento,
    evaluación, fallos, recuperación y mantenimiento de la versión
```

Si el denominador es cero, informar «sin éxitos» y gasto total. Separar coste monetario conocido, estimado y ausente. Registrar tokens de entrada, caché, generación, llamadas, minutos humanos, coste de revisión a tarifa explícita, p50 y p95 de latencia, horas de ingeniería, consumo máximo y throughput. Desglosar por tipo de proyecto y ponderar ahorro según recurrencia observada en tráfico consecutivo. No estimar ahorro orgánico directamente sobre una matriz balanceada.

Registrar propuestas innecesarias, abstenciones correctas e incorrectas, fallos silenciosos, errores humanos repetidos, casos obsoletos rechazados, invalidaciones de más, tareas hasta recuperar cobertura, coste de aprendizaje por versión y trabajo especulativo descartado. Distinguir subtarea sin inferencia de ticket íntegramente resuelto sin modelo.

| Umbral propuesto para promover aprendizaje | Decisión |
|---|---|
| Calidad | Éxito observado al menos igual al mejor control automático viable. Para declarar no inferioridad, intervalo pareado del 95 % que excluya pérdida superior a 2 puntos porcentuales. Sin retroceso observado en continuaciones con cambios. |
| Coste | Al menos 20 % menos gasto acumulado por éxito en la familia elegible frente al mejor control de calidad comparable, con intervalo que excluya ahorro nulo. Informar también flujo completo. |
| Preservación | Cero escrituras fuera de alcance, cero aceptaciones de reglas caducadas, cero propuestas erróneas que superan el control interno y fallan el externo, cero aceptaciones indebidas en los 300 negativos. Un incidente suspende la versión. |
| Utilidad | Resolver al menos 30 % de las subtareas positivas inéditas sin llamada al modelo para esa parte, incluyendo en el denominador las oportunidades no detectadas. |
| Recuperación | Abstenerse ante contrato incompatible. No aceptar un aumento de más de 10 % del p95 total. Medir tiempo de recuperación y necesidad de intervención. |

Alternar el orden de los métodos en condiciones equivalentes. Estimar intervalos remuestreando proyectos y secuencias completas, con análisis de sensibilidad retirando cada proyecto por turno. Si la muestra no permite decidir, conservar observación y ampliar datos. Cero incidentes en una muestra no prueba riesgo nulo. Congelar los criterios antes del examen. Un umbral revisado requiere un nuevo conjunto reservado.

## Verificación operativa y salida

| Riesgo | Prueba y respuesta exigida |
|---|---|
| Saturación | Subir carga por etapas con workers reales y simulados identificados. Medir tasa de tareas correctas, CPU, RAM, disco, colas, cuotas, coste y latencia del primer frame. Aplicar contrapresión antes del agotamiento. No anunciar densidad por extrapolación del binario. |
| Duplicación o caída | Interrumpir reserva, persistencia, verificación y creación de PR. Reenviar eventos fuera de orden. Recuperar una sola entrega y conciliar el gasto de todos los intentos. |
| Estado obsoleto | Alterar base, política, sesión de acceso, biblioteca y verificador durante la tarea. Una decisión anterior no puede autorizar una versión distinta. |
| Fuga de datos | Usar marcadores ficticios en archivos excluidos, otro proyecto y evaluación reservada. Verificar que quedan fuera de prompts, logs, copias, web y exportaciones. Ante fallo, parar el componente afectado y revisar alcance. |
| Desinstalación o degradación | Deshabilitar Factory y Learning, perder el servicio o usar un auxiliar incompatible. Conservar conversación, configuración y capacidad de programar. El usuario decide si exportar o purgar memoria. |
| Recuperación del servicio | Restaurar copia, reconectar workers y rotar credenciales de prueba. Registrar pérdida de datos y tiempo de recuperación observados. Conservar revocaciones y reconciliar publicaciones externas antes de reanudar. |

**Distribución progresiva.** Pasar por observación interna, propuestas revisadas, ejecución aislada autorizada, equipos piloto y disponibilidad por plataforma. Habilitar de forma separada aprendizaje, optimizaciones, publicaciones y acceso remoto. Si una capacidad falla, bloquearla sin inutilizar el agente básico. Revertir punteros y auxiliares a una combinación comprobada, restaurar datos compatibles y conservar registros de incidentes. Validar migraciones y recuperación antes de etiquetar.

**Activo público.** Preparar tríos de casos con intención parecida donde corresponde actuar, abstenerse o reaprender. Entregar manifiesto de revisión, entradas saneadas, límites, escenario de referencia, costes, resultados por tarea, fallos minimizados y guía para que otro agente pueda competir. Retirar del examen futuro los casos publicados. Revisar licencias, autorizaciones y secretos antes de cualquier publicación. Incluir la curva de aprendizaje, el efecto de cambiar modelo y los controles que ganaron. No publicar material de clientes ni lanzar servicios desde este plan.
