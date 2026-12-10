# Reglas configurables y beneficios

Entrar en `/admin/reservas/regla/` como administrador de plataforma o superusuario.
Los administradores de complejo y los clientes no gestionan estas reglas.

## Instalación

Ejecutar `python manage.py migrate` antes de iniciar la aplicación con esta versión.
Si PostgreSQL rechaza crear tablas en `public`, el propietario de la base debe ejecutar,
conectado a esa base: `GRANT USAGE, CREATE ON SCHEMA public TO reservas_user;`.
El permiso `CREATEDB` usado para las pruebas es diferente del permiso de crear tablas
en el esquema de la base habitual. Un respaldo previo se conserva en `backend/backups/`,
carpeta excluida de Git.

## Selector simplificado

Para nuevas condiciones, Admin ofrece los siete datos básicos (encuentros terminados, encuestas después de jugar respondidas, nota promedio, última nota, encuestas de cancelación respondidas y porcentajes de cancelación por precio o por horario) y cuatro opciones de preferencias: deporte más reservado, complejo más reservado y cantidad de encuentros en cada uno. Los nombres indican si se espera una cantidad, una nota de 1 a 5, un porcentaje o una selección.

## Reglas basadas en preferencias

Ejemplo para fútbol:

| Dato | Comparación | Valor |
| --- | --- | --- |
| Deporte más reservado | Exactamente | Fútbol |
| Encuentros en ese deporte | Como mínimo | 5 |

Ejemplo para un complejo:

| Dato | Comparación | Valor |
| --- | --- | --- |
| Complejo más reservado | Exactamente | Elegir Los Arrayanes en el selector |
| Encuentros en ese complejo | Como mínimo | 4 |

Al seleccionar deporte o complejo se muestra un selector con opciones existentes; no se escriben IDs manualmente. Cada preferencia necesita también una condición de cantidad con Como mínimo o Exactamente, de al menos 1. Tanto Admin como el motor rechazan una preferencia sin ese mínimo explícito.

Se usan solo las reservas confirmadas finalizadas dentro del período de la regla. Las canceladas, futuras y de otros usuarios no cuentan. Sin reservas no existe preferencia. Los empates mantienen el criterio del historial: código de deporte en orden alfabético y menor ID de complejo. La auditoría conserva los valores observados y las reservas del período analizado como evidencia.

Estas condiciones definen quién recibe una campaña. No restringen dónde puede utilizarse: una campaña vinculada a una preferencia de fútbol puede usarse en otra cancha según el alcance actual. La migración `0009` registra las nuevas opciones de condición, sin cambiar reglas ni beneficios guardados.

Las condiciones anteriores que usan otras métricas siguen funcionando y pueden editarse en su propia fila, identificadas como «condición existente». No se ofrecen esas métricas en filas nuevas. Este ajuste solo simplifica el formulario; no cambia el cálculo ni los beneficios ya entregados.

## Crear una regla

1. Elegir un código permanente, por ejemplo `FIDELIDAD_PREMIUM`, nombre y período de 1 a 365 días. Las reglas nuevas se muestran desactivadas inicialmente.
2. Definir categoría, título, mensaje y acción de la recomendación.
3. Agregar condiciones en el formulario. Deben cumplirse **todas**. Una regla sin condiciones no genera resultados; Admin impide guardar una regla activa sin condiciones.
4. Para entregar descuentos, marcar `permite_promocion`, elegir una acción de beneficio y guardar la regla **desactivada**.
5. Crear una campaña en `/admin/reservas/promocion/`, seleccionar esa regla y configurar descuento, fechas y cupo.
6. Volver a la regla y activarla. Se exige al menos una campaña activa, vigente y con cupo para guardar una regla de beneficios como activa. Las reglas que solo recomiendan horarios o alternativas no requieren campañas.

Si las campañas vencen, se desactivan o agotan su cupo posteriormente, la regla conserva sus evaluaciones, pero el cliente no ve recomendaciones de descuento sin una campaña elegible. Esta comprobación se hace también al consultar recomendaciones, sin esperar otra actualización. El listado y formulario de reglas en Admin avisan cuando no hay campañas disponibles. Los beneficios ya entregados no se revocan por esta comprobación.

Las recomendaciones internas se conservan para enlazar la auditoría. `EjecucionRegla.evaluacion.beneficio` registra la disponibilidad observada al evaluar; la respuesta de la API filtra las sugerencias sin un beneficio elegible, incluyendo períodos de espera y falta de evidencia nueva.

Ejemplo de condiciones de fidelidad:

| Métrica | Operador | Valor |
| --- | --- | --- |
| Reservas finalizadas | Mayor o igual a | 5 |
| Encuestas de experiencia respondidas | Mayor o igual a | 3 |
| Calificación promedio | Mayor o igual a | 4.5 |

Ejemplo de patrón de precio, basado en todas las respuestas del período:

| Métrica | Operador | Valor |
| --- | --- | --- |
| Encuestas de cancelación respondidas | Mayor o igual a | 3 |
| Cancelaciones por PRECIO: porcentaje | Mayor o igual a | 60 |

Los porcentajes se calculan sobre encuestas de cancelación **respondidas**, no sobre todas las reservas canceladas. Conviene agregar siempre un mínimo de respuestas. Los comentarios libres no intervienen.

Los códigos seleccionables de motivo son `PRECIO`, `HORARIO`, `UBICACION`, `CAMBIO_PLANES`, `INSTALACIONES`, `OTRO`. Las soluciones son `DESCUENTO`, `CAMBIO_HORARIO`, `OTRA_CANCHA`, `MEJORES_INSTALACIONES`, `NADA`, `OTRO`. Los aspectos son `PRECIO`, `INSTALACIONES`, `ATENCION`, `DISPONIBILIDAD`, `NINGUNO`, `OTRO`.

Las métricas de texto solo permiten igualdad. Calificaciones: 1 a 5; cantidades: enteros no negativos; porcentajes: 0 a 100. Cuando no hay respuestas, un promedio, última respuesta o porcentaje es desconocido y no cumple la condición. Un conteo sí puede valer cero.

## Evaluación y conservación de beneficios

El cliente pulsa **Actualizar beneficios**. Se evalúan todas las reglas activas con su propio período. Se reutilizan los cálculos de reglas que compartan período dentro de esa actualización.

- Puede acumular beneficios de distintas reglas.
- Máximo un beneficio disponible, de campaña activa y vigente, por regla. Si su campaña agota el cupo, no se entrega otro automáticamente mientras conserve esa vigencia.
- Cambiar respuestas, editar o desactivar una regla no revoca los beneficios entregados. La vigencia y estado de la campaña siguen controlando si pueden utilizarse.
- Después de utilizar un beneficio, otra entrega de la misma regla exige esperar `espera_dias` desde el uso (30 por defecto) **y** tener evidencia nueva relacionada con sus condiciones, posterior al uso y distinta de la registrada en el beneficio anterior.
- Una respuesta de experiencia nueva no cuenta como evidencia para una regla que solo analiza cancelaciones. Para reglas basadas en reservas, la evidencia es una reserva finalizada después del uso anterior.
- Vencer sin utilizar permite evaluar otra campaña elegible; no garantiza una entrega. Si existe un uso anterior de esa regla, siguen aplicando su espera y evidencia nueva.
- Nunca se vuelve a entregar la misma campaña al mismo usuario, aunque se haya usado o vencido.
- Se elige una campaña elegible por regla, primero la que vence antes y después la de menor ID.
- Una reserva utiliza una sola promoción. Cancelar no devuelve una promoción utilizada.

Las peticiones de actualización del mismo cliente se serializan para evitar duplicados. Al consumir promociones también se bloquea la campaña durante la transacción para respetar el límite global.

## Historial y compatibilidad

`EjecucionRegla.evaluacion` guarda las condiciones, valores observados y referencias a los registros utilizados. `AsignacionPromocion` conserva `regla_origen` y su propia copia de evidencia. Editar una regla no reescribe estas copias.

Las evaluaciones anteriores a esta función se identifican como migradas: no se inventa evidencia histórica que el sistema no guardaba. Un beneficio histórico utilizado requiere igualmente evidencia posterior al uso para repetir.

La migración `0008` convierte los códigos existentes en relaciones con `Regla`, conserva IDs y asignaciones, y crea R01, R02, R04 y R05 con las condiciones anteriores. R01/R02 siguen usando la última cancelación; cambiar a porcentajes es una configuración posterior explícita. Los códigos históricos desconocidos se conservan en reglas inactivas.

La API continúa entregando códigos como `R01` y mantiene las rutas de los informes existentes. La respuesta de actualizar beneficios agrega `bloqueos`, con `TIEMPO_ESPERA` o `SIN_EVIDENCIA_NUEVA`.

Para añadir una métrica completamente nueva, se requiere programar su cálculo y registrarla en `reglas_config.py`. Admin no ejecuta Python ni SQL libre.

## Verificación

Suite habitual: `python manage.py test --keepdb --noinput`.

Las comprobaciones de migración histórica y concurrencia están en `reservas.verificacion_migracion`, se ejecutan explícitamente con un runner y una base temporal de nombre único. No ejecutarlas contra la base habitual.
