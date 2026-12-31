# Aprendizaje · Del cambio aceptado a la operación reutilizable

La hipótesis central es medible. Una corrección aceptada debe evitar inferencia y errores en solicitudes posteriores antes de que caduque, descontando lo que costó aprender, elegir, ejecutar, validar y mantener la operación. Separar la habilidad de escribir código de la habilidad de reconocer cuándo se puede delegar una parte a un programa.

## El modelo simbólico del proyecto

Inspiración de [NeoCognition](https://neocognition.io/blog/continual-learning-is-world-modeling), adaptada a repositorios. Esta es nuestra propuesta de implementación. La [investigación](investigacion/fabrica.md) delimita lo que se pudo verificar de los antecedentes.

| Capa | Datos y actualización | Qué habilita |
|---|---|---|
| Mapa | Revisión, archivos, símbolos, consumidores, esquemas, generadores, escenarios y relaciones. Distinguir referencias explícitas, coincidencias históricas e inferencias. Contar soporte y desacuerdos por versión. | Ordenar lecturas, anticipar consecuencias, precargar fragmentos y priorizar pruebas. Una coedición estadística jamás concede permiso ni permite omitir verificaciones. |
| Conocimiento | Restricciones, excepciones, ejemplos y contraejemplos con autor, alcance y procedencia. Separar decisiones aprobadas de sugerencias. | Resolver parámetros conocidos, señalar conflictos y evitar repetir una corrección. Ante conflicto gana la política aplicable de mayor autoridad. En empate se pide decisión. |
| Programas | Contratos, parámetros tipados, operaciones permitidas, precondiciones y efectos observables. | Producir una propuesta de parche o una abstención explicable, con independencia del proveedor del modelo. |
| Vigencia | Huellas de entradas, política, entorno, ejecutor y verificador. Índice inverso desde cada dependencia hasta la evidencia que la utiliza. | Invalidar únicamente lo que se puede demostrar afectado. Si falta trazabilidad, repetir validación completa. |

Cada observación se asocia a un proyecto y una revisión. Mantener un historial inmutable de versiones mientras esté autorizado y un puntero transaccional a la elegida. Una revocación prevalece sobre snapshots anteriores. Los workers leen una versión fija durante el intento y la contrastan antes de proponer, antes de publicar y tras reanudar.

## Contrato de una operación

Ejemplo de diseño sobre una copia de estudio de un registro de comandos. La visibilidad interna es un supuesto del escenario. El historial real aporta el cambio de esquema `569fce4`, que retiró `PARSE_NAMES`. Los ejemplos de correspondencias entre C y Blood se ejecutan exclusivamente en copias históricas sin alterar contratos públicos.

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
  "requires": ["unique_anchor", "known_variant", "unused_name", "visibility_resolved"],
  "regions": ["private_registry", "public_menu"],
  "effects": ["insert_row", "remap_index"],
  "preserve": ["old_names", "old_aliases", "unrelated_bytes"],
  "verify_ref": "command-contract-v3",
  "evidence_refs": ["accepted-change-17", "internal-example-4"],
  "on_unknown": "abstain"
}
```

El ejemplo ilustra el contenido. Para ser ejecutable requiere además manifiesto de entradas, fuente normalizada, límites, dueño, origen y permiso resueltos por el anfitrión. El verificador se selecciona desde un catálogo confiable. Los identificadores en la receta no pueden sustituir la política del proyecto.

### Vocabulario inicial

- Leer una región declarada, localizar un ancla única, extraer campos de forma acotada, comparar, copiar, buscar en tabla, insertar o sustituir una fila y recalcular índices dentro del límite.
- Cada valor deriva de un parámetro, una constante con evidencia, una copia o una transformación validada. El intérprete rechaza operaciones desconocidas, ciclos, valores fuera de rango, anclas ambiguas, coincidencias superpuestas y texto inválido.
- Salidas discriminadas `proposed`, `unchanged`, `abstain` y `error`. Incluir motivo, entradas utilizadas, efectos previstos, diff y comprobaciones pendientes. Un fallo de infraestructura permanece separado de una contradicción.
- Aplicar dos veces debe producir el mismo árbol. Si el nombre ya existe y coincide semánticamente, devolver `unchanged`. Si colisiona con otra definición, abstenerse. El ejecutor nunca decide el merge.

## Algoritmo y promoción

1. **Observar.** Con consentimiento, tomar estado anterior y posterior de cambios aceptados, correcciones explícitas y rechazos justificados. Para historial, usar el primer progenitor y congelar el prefijo antes de revelar el objetivo. Para uso en vivo, obtener el diff de la copia y el veredicto de una fuente independiente. Marcar autoría de cambios generados para impedir que una regla se valide repitiéndose a sí misma.
2. **Descubrir.** Agrupar las ediciones por esquema, rol de archivo y estructura. Separar fragmentos invariables y variables. Buscar casos similares donde el destino quedó intacto. Reconocer primero convenciones y generadores ya disponibles. Una excepción confirmada puede suspender de inmediato una operación existente.
3. **Sintetizar.** Como umbral inicial, exigir tres cambios distintos con al menos dos valores distintos. Comparar hasta tres hipótesis locales por oportunidad. Una estricta, otra por partes y otra que exige evidencia del consumidor. Si hace falta razonamiento, pedir al modelo solo los campos abiertos y cargar el coste. Validar cada instrucción del programa resultante.
4. **Buscar desacuerdo.** Construir el caso mínimo donde las hipótesis producen efectos distintos. Por ejemplo, un comando interno con nombre libre. Preferir contrato previo, escenario externo o ejemplo histórico separado. Si no hay respuesta fiable, marcar la región como ambigua. El proponente no arbitra su propia propuesta.
5. **Observar en sombra.** El agente resuelve la tarea normal. La operación calcula en paralelo un resultado sin aplicarlo. Verificar semántica, preservación, coste y oportunidad perdida. Conservar al menos cinco positivos posteriores independientes y diez negativos cercanos por versión como umbral inicial de elegibilidad. Casos sintéticos se identifican aparte. Prohibido usar el conjunto final de evaluación para promover.
6. **Promover.** Requerir cero violaciones conocidas, invariantes válidas, comparación con la versión activa, beneficio verificable y aprobación explícita por proyecto. Una versión candidata puede permanecer en sombra indefinidamente. La activación permite proponer dentro de los permisos actuales. Para aplicar en copias delegadas se requiere el permiso adicional de ejecución.
7. **Elegir.** Índice por proyecto, tipo de edición, esquema, rol y versión. Considerar generador instalado, parche exacto revalidado, regla autorizada, modelo y consulta humana. Descartar opciones incompatibles antes de comparar coste total esperado, latencia y riesgo. Deduplicar resultados equivalentes. Si propuestas válidas discrepan sobre intención, pedir el dato mínimo. Evitar enviar el catálogo completo al modelo.
8. **Ejecutar y contrastar.** Validar parámetros, base, límites y versión. Aplicar el diff en una copia privada y comprobar preservación, idempotencia y criterios de producto. El agente resuelve el resto. Si cambia una entrada, retirar el efecto dependiente y recomponer. Fallback acotado por presupuesto, nunca un bucle modelo-regla sin límite.
9. **Evolucionar.** Un contraejemplo confirmado suspende la versión afectada y produce una reproducción mínima saneada. Competir con la anterior sobre material permitido, más casos posteriores independientes. Actualizar el puntero activo de manera atómica. Volver a la anterior solo si sigue vigente y autorizada. Retirar las versiones que cuestan más de lo que evitan.
10. **Compartir.** Exportar fuente declarativa, esquema, ejemplos permitidos, compatibilidad y procedencia. En otro equipo, revalidar con su propia política en cuarentena. Borrar originales y derivados cuando se revoque el almacenamiento. No compartir reglas aprendidas entre proyectos de forma implícita.

## Desarrollo optimista, especulativo y evolutivo

| Modo | Mecanismo | Cuándo gana y cuándo parar |
|---|---|---|
| Optimista | Mientras el modelo escribe la lógica, preparar el registro condicionado a su firma provisional. Guardar huellas de lecturas y efectos. Antes de combinar comprobar todos los supuestos. | Medir tiempo crítico evitado y trabajo desechado. Con un supuesto inválido descartar ese descendiente y recalcularlo. Nada tentativo toca el árbol del usuario. |
| Especulativo | Con una incertidumbre concreta, abrir ramas hermanas sobre la misma base. Ejecutar primero el escenario más discriminante. Para propuestas equivalentes elegir la más barata que supera todas las pruebas. | Por defecto, un worker local de especulación y hasta tres variantes baratas sin inferencia adicional. Variantes con modelos requieren reserva explícita. Cancelar perdedores, cobrar su consumo y rechazar ganadores sin evidencia completa. |
| Evolutivo | Mantener versión activa y candidatas. Ensayar mutaciones limitadas a reglas, orden de comprobaciones, selección o plan de trabajo con historial de parentesco. | Promover por calidad, cobertura, coste y contraejemplos futuros. Bloquear regresiones, cambios de permisos, alteraciones del evaluador y cambios autónomos del harness. |

Se pueden combinar. Ejemplo, dos registros especulativos se preparan de manera optimista. El escenario de alias elimina uno. Un cambio de esquema invalida el restante. El fallback produce una solución aceptada y una nueva hipótesis para ensayar. La evolución ocurre entre entregas. La carrera decide únicamente el candidato de la entrega actual.

### Qué pasa cuando el mundo cambia

| Cambio observado | Decisión |
|---|---|
| Ninguno | Reutilizar la operación vigente, comprobar el parche completo y revalidar antes de publicar. |
| Documentación ajena al contrato | Conservar evidencia independiente si el manifiesto permite probarlo. Rebasar y comprobar la integración final. |
| Desaparece la tabla que sirve de ancla | Suspender esa variante. Descartar diffs dependientes y pedir al agente resolver el registro nuevo. |
| Nueva restricción de permisos o revocación | Detener incluso intentos iniciados, invalidar decisiones afectadas y impedir publicación pendiente. |
| Cambia compilador o arquitectura | Descartar derivado nativo. Volver al intérprete si la fuente conserva vigencia. |
| Se pierde el verificador | Marcar resultado indeterminado, conservar evidencia diagnóstica y reintentar según límites. Nunca registrar un éxito. |

## Cuándo queda un binario

Entregar ambos caminos. El intérprete fijo sirve de referencia y permite usar una operación con entradas estructuradas sin modelo ni red. Un exportador genera código Blood desde plantillas revisadas y datos validados. Compilar en aislamiento, registrar versión de fuente, compilador, plataforma, política y ejecutor. Comparar salidas, rechazos, consumo y casos límite con el intérprete. Nunca compilar texto libre del modelo.

Para selección automática exigir al menos 10 % de mejora sobre la operación completa y recuperación del coste de compilación antes de la caducidad prevista. Si la diferencia por uso es nula o negativa, no hay amortización. Para distribución independiente se admite exportación explícita por portabilidad con coste informado. El artefacto derivado no amplía permisos. Una versión incompatible o no verificable vuelve al intérprete. Ver el [microensayo](investigacion/memoria.md) para entender por qué el binario aislado puede perder contra una tabla ya cargada.

## Familias que debe cubrir la implementación

1. Registro de comandos con alias, menú y visibilidad. Incluir faltas de información y cambio de estructura.
2. Correspondencias entre prototipos C y declaraciones Blood sobre instantáneas históricas. Incluir funciones internas, tipos ambiguos y preservación de interfaz. No modificar los contratos del producto.
3. Otra estructura de registro en proyectos autorizados y una familia distinta, por ejemplo sincronización de adaptadores o migración de esquema. Comparar con el generador del proyecto. Seleccionar los casos por frecuencia real antes de ajustar las reglas.

Si una familia pierde frente a una herramienta manual, conservar esa herramienta como ruta preferida y documentar el resultado. Una biblioteca llena de operaciones que nadie vuelve a ejecutar no cuenta como mejora.
