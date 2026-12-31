# Aprendizaje · De una corrección a una operación

El primer resultado útil puede ser una advertencia revisable en el siguiente cambio. Para justificar una automatización hay que medir si quedan suficientes oportunidades de reutilizarla antes de que caduque. La [evaluación](validacion.md) separa la utilidad de avisar, la de producir un cambio y la de distribuir una capacidad.

## Primera corrección en una sesión local

**G00** debe funcionar sin cola, cuenta de equipo, modelo adicional, scripts del proyecto ni permisos de escritura en el checkout. L00 usa predicados de lectura predefinidos, acotados y revisados. El intérprete de transformaciones, el índice de coediciones y la compilación son independientes.

| Paso | Acción observable | Si falta evidencia |
|---|---|---|
| C08 y L01 | El usuario permite observar una corrección concreta y selecciona el fragmento relevante. Registrar identidad del proyecto, revisión, árbol, actor y procedencia autorizada. | Sin permiso de captura, no conservar contenido ni derivados. Un PR abierto por sí solo no aporta un positivo. |
| L00 | Mostrar una vista previa de la condición, alcance, fragmento que la dispara y un caso parecido donde debe callar. Ejecutarla en el ejemplo corregido y el contraejemplo. | Si la intención no se puede verificar, ofrecer guardar una nota revisada con permiso de persistencia. Evitar convertir una preferencia puntual en regla general. |
| Autorización | Ofrecer guardar y habilitar el aviso en este proyecto. Registrar la decisión sobre esta versión y este propósito. | Rechazar o cerrar deja el aviso inactivo. Una aprobación de código no concede permiso para alertar. |
| Siguiente diff | Comprobar esquema y vigencia. Examinar solo entradas permitidas del diff y metadatos declarados. Mostrar línea, restricción y origen una vez por infracción y revisión. | Si faltan datos o se agota el límite, abstenerse con motivo. Una comprobación omitida nunca se presenta como superada. |
| Revisión | El usuario puede confirmar, descartar, corregir, pausar, revocar o borrar. Revocar suspende derivados y propuestas en curso. Avisar qué perdió vigencia. | Una reversión de producto retira la evidencia afectada. La decisión contraria necesitaría una justificación propia. |

**Ejemplo de desarrollo.** En un registro ficticio con visibilidad explícita, el usuario corrige una entrada interna publicada en la ayuda. La comprobación autorizada compara la visibilidad declarada con el menú. Un nuevo nombre interno expuesto dispara una advertencia. Una entrada pública correcta guarda silencio. Sin dato de visibilidad, el resultado es indeterminado. Cambiar el formato suspende el chequeo. Demostrar los cuatro resultados y la revocación sin modificar el árbol. Un aviso no bloquea el trabajo ni dispara por sí mismo una solicitud al modelo.

Medir desde la primera corrección hasta el siguiente diff pertinente. Registrar errores confirmados, falsos avisos, omisiones, cambios de decisión y minutos de revisión. Contar detección y prevención por separado. Atribuir una reducción de errores solo al contrastar recorridos comparables con y sin el aviso.

## De dónde sale la evidencia

Aplicar el contrato C08 de [arquitectura](arquitectura.md) con o sin Job. Distinguir una instrucción humana explícita que permite proponer una comprobación de un fragmento de código aceptado que puede alimentar la síntesis.

- Enlazar `product.reviewed`, `product.corrected`, `product.accepted` y `product.reverted` con ID idempotente, revisión anterior, actor autorizado, árbol final y fragmentos afectados. Un cambio integrado por squash se reconcilia contra el resultado final. Si un fragmento no se puede atribuir, excluirlo. Un evento tardío no resucita la versión retirada.
- Mantener `learning.proposed`, `learning.approved` y `learning.revoked` separados de las decisiones de producto. Distinguir observación, persistencia, aviso, propuesta de diff y ejecución en copia. Controlar también el permiso de compartir. Cada propósito conserva alcance y versión.
- Deducir como máximo una observación independiente por cambio lógico. Agrupar reintentos, ramas del mismo checkpoint, replicaciones y notificaciones duplicadas. Una sugerencia producida por la propia operación no se convierte por repetición en prueba independiente.
- Registrar la procedencia de cada valor usado, incluida toda inferencia previa. Excluir secretos, chats no autorizados y soluciones futuras. Una reversión, una retirada de consentimiento o un borrado se propagan por el índice de dependencias. Revalidar las versiones que pierdan soporte antes de volver a usarlas.

## Modelo simbólico del proyecto

Inspiración de [NeoCognition](https://neocognition.io/blog/continual-learning-is-world-modeling). La [investigación](investigacion/fabrica.md) delimita qué resultados se pudieron verificar. La implementación propuesta separa cuatro clases de información.

| Capa | Datos | Uso |
|---|---|---|
| Mapa | Revisión, archivos, símbolos, consumidores, esquemas, generadores, escenarios y relaciones con procedencia. Distinguir referencias explícitas e inferencias. | El selector básico usa estructura. L02 evalúa aparte si precargar por coedición supera ordenar por frecuencia. La correlación carece de autoridad para editar u omitir pruebas. |
| Conocimiento | L03 conserva decisiones, restricciones, excepciones y contraejemplos con autor, alcance y versión. | Resolver parámetros conocidos. Ante conflicto prevalece la política aplicable de mayor autoridad. Si persiste la ambigüedad, pedir decisión. |
| Programas | Contratos, parámetros tipados, precondiciones, transformaciones cerradas y efectos observables. | Producir un diff o una abstención explicable con independencia del modelo. |
| Vigencia | Huellas de entradas, política, entorno, ejecutor y verificador. Índice desde dependencia a evidencias y derivados. | Retirar resultados afectados. Si la trazabilidad es parcial, repetir validación completa. |

Conservar versiones mientras esté autorizado, con un puntero transaccional a la elegida. Comprobar vigencia al seleccionar, reanudar, proponer, aplicar y publicar. Una revocación prevalece sobre snapshots anteriores, incluso al recuperar una copia de respaldo.

## Contrato de una operación

Ejemplo de diseño en una copia de estudio. La interfaz del producto real comparte el registro entre parser, menú y ayuda. El ejemplo requiere un esquema que permita visibilidad separada.

```json
{
  "operation": "register_command",
  "version": 2,
  "previous": 1,
  "state": "shadow",
  "project": "cli",
  "schema": "command-registry-v2",
  "parameters": {
    "name": "command_name",
    "visibility": ["internal", "public"],
    "category": "known_category",
    "position": "bounded_index",
    "description": "bounded_text"
  },
  "requires": ["unique_anchor", "known_variant", "visibility_resolved"],
  "when_present": {"equivalent": "unchanged", "conflict": "abstain"},
  "when_absent": {"effects": ["insert_row", "remap_index"]},
  "regions": ["private_registry", "public_menu"],
  "preserve": ["old_names", "old_aliases", "unrelated_bytes"],
  "verify_ref": "command-contract-v3",
  "evidence_refs": ["accepted-change-17", "internal-example-4"],
  "on_unknown": "abstain"
}
```

Para ejecutar, el anfitrión aporta manifiesto de entradas, fuente normalizada, límites, dueño, origen, permiso y verificador de un catálogo de confianza. Las referencias declaradas por una receta no conceden permisos.

**L04.** Leer regiones autorizadas, localizar un ancla única, extraer campos acotados, comparar, copiar, buscar en tabla, insertar o sustituir una fila y recalcular índices dentro del límite. Cada valor deriva de entrada, constante justificada, copia o transformación permitida. Rechazar instrucciones desconocidas, ciclos, parámetros fuera de rango, ambigüedad, solapamientos y texto inválido. Procesar en aislamiento sin shell, red, secretos ni acceso de escritura al checkout.

| Condición, en orden | Resultado |
|---|---|
| Entrada incompleta, esquema dudoso, ancla ambigua o permiso inexistente | `abstain` con motivo. Si falta intención, el anfitrión resuelve `needs_input` antes de mutar. |
| El nombre ya existe con definición y efectos equivalentes | `unchanged`, sin diff. |
| Hay una colisión con un nombre, definición o alias no equivalente | `abstain`, sin diff. |
| Está ausente y se cumplen las restricciones | `proposed` con diff limitado, evidencias, efectos esperados y comprobaciones pendientes. |
| Error de infraestructura en cualquier fase | `error` sin efectos parciales. Queda fuera de los contraejemplos semánticos y cuenta en el coste. |

Verificar que aplicar dos veces produce el mismo árbol y la segunda salida es `unchanged`. Una inserción parcial sin su efecto de menú no se considera equivalente. Verificar además alias, orden, categorías y bytes ajenos. La integración final pertenece al responsable del producto.

## De ejemplos a una propuesta local

**G01** ensaya el recorrido completo en una copia, sin depender del controlador de Factory. Requiere aislamiento, presupuestos locales y validación independiente. Usar entradas estructuradas para ejecución offline. Toda inferencia externa del auxiliar, incluso gratuita, exige permiso de salida y mediación F10. Si se delega en cola, F15 conecta el intento con F10. Sin esas garantías, seguir la ruta local autorizada o abstenerse. El chat ordinario conserva su propio flujo.

1. **Descubrir.** C06 y L01 agrupan cambios aceptados por proyecto, esquema, rol de archivo y familia. Congelar cada prefijo antes de revelar el objetivo. Buscar casos similares en que el destino quedó intacto. Detectar generadores existentes. Calcular oportunidades después del umbral y hasta el siguiente cambio incompatible.
2. **Sintetizar.** L05 requiere al menos tres cambios positivos independientes con dos valores distintos. Separar lo constante y lo variable. Comparar hasta tres hipótesis, una estricta, una por partes y otra con evidencia del consumidor. Validar todas las instrucciones. Etiquetar qué parte del programa fue inferida y cuál aportó el adaptador. El modelo puede resolver únicamente los campos abiertos, con gasto identificado y autorización.
3. **Buscar desacuerdo.** L09 construye el caso mínimo donde las hipótesis difieren. Contrastar con un contrato previo, un escenario independiente o evidencia histórica distinta del objetivo. Si no hay respuesta fiable, excluir la zona ambigua. El proponente nunca valida su propia solución.
4. **Ensayar en sombra.** L10 congela la versión candidata y registra su corte temporal. Calcular resultados sin usarlos en el producto. Exigir al menos **cinco positivos posteriores independientes y diez negativos reales cercanos independientes** de selección, sin contar datos usados para sintetizar o ajustar la versión. Excluir mutaciones sintéticas y réplicas del recuento. Evaluar preservación, coste, abstención y oportunidad perdida. Ajustar la operación crea una nueva versión con corte propio.
5. **Medir utilidad futura.** L14 usa la familia local de C06 y el protocolo E01, sin depender de L06 a L08 ni del corpus global. Reproduce cronológicamente oportunidades de desarrollo no usadas para ajustar y compara F con F0, el mismo sistema sin síntesis. Registrar un corte de elegibilidad tras completar las condiciones anteriores. Medir por separado gasto de adquisición, posibles reutilizaciones posteriores y beneficio neto hasta caducar. Reportar cuántas oportunidades quedan al tomar la decisión. Sin datos suficientes, conservar en sombra o retirar. Ver [criterios de validación](validacion.md).
6. **Autorizar.** L10 consume evidencia revisada, preservación, comparación con la versión anterior y el mejor control viable, vigencia y permiso explícito para proponer en ese proyecto. Habilitar ejecución en copia requiere decisión adicional. El informe de selección puede justificar una prueba autorizada con beneficio estimado. Solo los usos nuevos después de habilitarla miden retorno efectivo. No usar el examen final del producto para activar una regla.
7. **Elegir.** L11 filtra por proyecto, tipo de edición, esquema, rol y versión. Considerar generador instalado, parche exacto revalidado, receta autorizada, modelo y consulta humana. Excluir rutas incompatibles y comparar coste completo, latencia y riesgo. Deduplicar resultados equivalentes. Si discrepan sobre intención, pedir el dato mínimo. Evitar enviar al modelo el catálogo completo.
8. **Ejecutar y contrastar.** En una copia privada, validar parámetros, entradas, permisos, límites y versión. Comprobar semántica, preservación, idempotencia y árbol final independiente. El agente puede resolver el resto. Recalcular si cambian las entradas. Acotar reintentos y gasto, sin ciclos modelo-regla.
9. **Evolucionar.** Una contradicción confirmada suspende la versión afectada. Conservar reproducción mínima saneada si está permitido. Competir con la anterior en datos autorizados antes de mover el puntero activo de forma atómica. Solo volver a versiones aún vigentes y autorizadas. Retirar las que cuestan más de lo que evitan.
10. **Compartir.** L13 exporta fuente declarativa, esquema, ejemplos permitidos, compatibilidad y procedencia. Revalidar en cuarentena antes de usar en otro equipo. Nunca importar el permiso de ejecución ni compartir reglas implícitamente entre proyectos. El cambio de modelo en un mismo proyecto puede utilizar una versión congelada sin exportar datos.

No bloquear el desarrollo del motor L10 esperando un resultado positivo. Debe poder rechazar versiones sin evidencia. El control L14 puede ejecutar la ruta candidata en sombra con permisos de ensayo aislados. G01 puede demostrar el mecanismo sobre datos simulados rotulados si carece de suficientes casos naturales. Esa demostración deja inactiva la versión real.

## Desarrollo optimista, especulativo y evolutivo

| Modo | Mecanismo | Cuándo parar |
|---|---|---|
| S01 · Optimista | Adelantar una propuesta solo a partir de intención estructurada autorizada o de una firma extraída de un snapshot estable del primer cambio. Guardar identidad de lectura, supuestos y efectos. | Los eventos `tool_end` pueden omitir ruta y firma. Sin entrada fiable seguir secuencialmente. Invalidar descendientes ante cualquier supuesto roto. Ensayar dos cambios de firma seguidos y medir tiempo crítico evitado y trabajo descartado. |
| S02 · Especulativo | Comparar ramas sobre la misma base. Priorizar el caso discriminante. Por defecto un worker local y hasta tres variantes baratas sin inferencia adicional. | Exigir reserva previa para variantes con modelo y F15 para inferencia externa en cola. Cancelar y contabilizar perdedoras. Elegir solo entre propuestas que pasan todas las pruebas. Desactivar si empeora coste o calidad. |
| S03 · Evolutivo | Comparar versiones activas y candidatas de recetas, orden de pruebas y selección con historial de parentesco. | Promover por calidad, cobertura y coste en solicitudes posteriores. Bloquear regresiones, cambios de permisos, edición del evaluador o alteración autónoma del harness. |

Los tres experimentos se pueden combinar. Dos registros provisionales se preparan en paralelo. Una comprobación de alias elimina uno. Un cambio de esquema invalida el otro. La ruta ordinaria entrega un parche y deja una hipótesis nueva para el próximo ensayo. La competencia de versiones ocurre entre entregas.

| Cambio observado | Decisión |
|---|---|
| Ninguno | Verificar el parche completo y revalidar antes de publicar. |
| Documentación ajena al contrato | Reutilizar evidencia si se prueba independencia. Rebasar y verificar el árbol combinado. |
| Desaparece el ancla | Suspender esa variante, descartar diffs dependientes y resolver el registro nuevo. |
| Restricción de permisos o revocación | Detener intentos afectados, invalidar decisiones e impedir publicación pendiente. |
| Cambia compilador o arquitectura | Descartar derivado nativo. Volver al intérprete si la fuente conserva vigencia. |
| Se pierde el verificador | Resultado indeterminado. Conservar diagnóstico permitido y reintentar dentro de límites. |

## Cuándo queda un binario

L12 se desarrolla y certifica por separado. El intérprete fijo es la referencia y permite ejecutar una operación con entradas estructuradas sin modelo ni red. El exportador genera Blood desde plantillas revisadas y datos validados. Compilar en aislamiento y registrar versiones de fuente, compilador, plataforma, política y ejecutor. Comparar salidas, rechazos, consumo y límites con el intérprete. Nunca compilar texto libre del modelo.

Para selección automática exigir al menos 10 % de mejora sobre la operación completa frente al intérprete ya cargado y recuperación del coste de compilación antes de la caducidad prevista. Si la diferencia por uso es nula o negativa, no hay amortización. La distribución independiente admite exportación explícita por portabilidad con coste informado. Una versión incompatible vuelve al intérprete si sigue autorizada. El [microensayo](investigacion/memoria.md) muestra por qué medir desde un proceso en frío puede cambiar la conclusión.

## Adaptadores y aprendizaje genuino

| Familia | Evidencia que aporta | Límite |
|---|---|---|
| L06 · Registro de comandos | Escenario de prueba con alias, visibilidad explícita y casos ambiguos. El cambio histórico `569fce4` retira `PARSE_NAMES` y permite ensayar caducidad. | [Ocho revisiones con altas](auditoria/comandos.csv) agotan el mínimo positivo. Ninguna adicional antes del cambio de esquema. |
| L07 · C y Blood | Correspondencias históricas entre prototipos, uso desde consumidores y declaraciones, incluidos internos y tipos ambiguos. | Solo en copias históricas, sin tocar contratos públicos. Comprobar por separado semántica y ABI. |
| Registro de pruebas de desarrollo | El [ensayo sobre CASES](auditoria/registros.csv) tiene alias y más recurrencia. Una regla manual acertó 36 de 39 pares en el tramo posterior. | Material ya inspeccionado. Faltan negativos naturales, orden y condiciones de plataforma. Sirve de control, nunca como examen final. |
| L08 · Otros proyectos | Otra estructura de registro y una familia distinta como sincronización de adaptadores o migración de esquema. | Requiere proyectos autorizados, casos inéditos y comparación con generadores instalados. |

L06 a L08 pueden avanzar con esquemas y ejemplos públicos de desarrollo. La atribución a L05 requiere un contraste pareado frente a F0 desde L14. Cuando una herramienta manual gane, conservarla como ruta preferida y documentar la excepción o el resultado negativo.
