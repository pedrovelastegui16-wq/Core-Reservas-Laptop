from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from reservas.models import AsignacionPromocion
from .persistencia_recomendaciones import guardar_recomendaciones
from .campanas import disponibilidad_beneficio


@transaction.atomic
def asignar_promociones_personalizadas(cliente, dias=90):
    # Serializa actualizaciones del mismo cliente, incluso desde pestañas distintas.
    get_user_model().objects.select_for_update().get(pk=cliente.pk)
    resultado = guardar_recomendaciones(cliente, dias)
    ahora = timezone.now()
    asignaciones, reglas_sin_campana, bloqueos = [], [], []
    nuevas = 0
    for recomendacion in resultado["recomendaciones"]:
        regla = recomendacion.regla
        if not regla.permite_promocion:
            continue
        estado, objeto, _ = disponibilidad_beneficio(cliente, regla, recomendacion.evidencia, ahora)
        if estado == "ASIGNADA":
            asignaciones.append(objeto)
            continue
        if estado in ("TIEMPO_ESPERA", "SIN_EVIDENCIA_NUEVA"):
            bloqueos.append({"regla": regla.codigo, "motivo": estado})
            continue
        if estado == "SIN_CAMPANA":
            reglas_sin_campana.append(regla.codigo)
            continue
        asignacion = AsignacionPromocion(cliente=cliente, promocion=objeto,
            regla_origen=regla, recomendacion=recomendacion, evidencia=recomendacion.evidencia,
            motivo_asignacion=recomendacion.motivo)
        asignacion.full_clean()
        asignacion.save()
        asignaciones.append(asignacion)
        nuevas += 1
    return {"nuevas": nuevas, "cantidad_asignaciones": len(asignaciones), "asignaciones": asignaciones,
            "reglas_sin_campana": reglas_sin_campana, "bloqueos": bloqueos}
