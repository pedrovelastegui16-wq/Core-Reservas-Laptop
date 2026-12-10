"""Disponibilidad compartida por Admin, recomendaciones y asignación."""
from datetime import datetime, timedelta
from django.db.models import Count, F, Q
from django.utils import timezone
from reservas.models import Promocion, AsignacionPromocion


def campanas_con_cupo(codigo_regla, ahora=None):
    ahora = ahora or timezone.now()
    return Promocion.objects.filter(regla_objetivo_id=codigo_regla, activa=True,
        fecha_inicio__lte=ahora, fecha_fin__gt=ahora).annotate(
            usos=Count("asignaciones", filter=Q(asignaciones__estado="UTILIZADA"))
        ).filter(Q(limite_usos__isnull=True) | Q(usos__lt=F("limite_usos"))).order_by("fecha_fin", "id")


def hay_evidencia_nueva(evidencia, anterior, desde):
    for fuente, filas in evidencia.items():
        ids_anteriores = {fila["id"] for fila in anterior.get(fuente, [])}
        for fila in filas:
            if fila["id"] not in ids_anteriores and datetime.fromisoformat(fila["fecha"]) > desde:
                return True
    return False


def disponibilidad_beneficio(cliente, regla, evidencia, ahora=None):
    """Retorna estado, beneficio existente o campaña elegible, y visibilidad."""
    ahora = ahora or timezone.now()
    anteriores = AsignacionPromocion.objects.filter(cliente=cliente, regla_origen=regla)
    existente = anteriores.filter(estado="DISPONIBLE", promocion__activa=True,
        promocion__fecha_inicio__lte=ahora, promocion__fecha_fin__gt=ahora).first()
    campanas = campanas_con_cupo(regla.codigo, ahora)
    if existente:
        return "ASIGNADA", existente, campanas.filter(pk=existente.promocion_id).exists()
    utilizada = anteriores.filter(estado="UTILIZADA").order_by("-fecha_uso", "-id").first()
    if utilizada:
        if ahora < utilizada.fecha_uso + timedelta(days=regla.espera_dias):
            return "TIEMPO_ESPERA", None, False
        if not hay_evidencia_nueva(evidencia, utilizada.evidencia, utilizada.fecha_uso):
            return "SIN_EVIDENCIA_NUEVA", None, False
    campana = campanas.exclude(asignaciones__cliente=cliente).first()
    return ("NUEVA", campana, True) if campana else ("SIN_CAMPANA", None, False)


def recomendacion_visible(recomendacion, ahora=None):
    if not recomendacion.regla.activa:
        return False
    if not recomendacion.regla.permite_promocion:
        return True
    return disponibilidad_beneficio(recomendacion.cliente, recomendacion.regla,
                                   recomendacion.evidencia, ahora)[2]
