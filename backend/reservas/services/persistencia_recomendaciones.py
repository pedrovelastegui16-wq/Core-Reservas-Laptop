from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from reservas.models import Regla, Recomendacion, EjecucionRegla
from .motor_reglas import generar_recomendaciones
from .campanas import disponibilidad_beneficio


@transaction.atomic
def guardar_recomendaciones(cliente, dias=90):
    resultado = generar_recomendaciones(cliente, dias)
    ahora = timezone.now()
    datos_por_regla = {item["regla"]: item for item in resultado["recomendaciones"]}
    evaluaciones = {item["regla"]: item for item in resultado.get("evaluaciones", [])}
    Recomendacion.objects.filter(cliente=cliente, activa=True, vence_en__lte=ahora).update(activa=False)
    Recomendacion.objects.filter(cliente=cliente, activa=True).exclude(regla_id__in=datos_por_regla).update(activa=False)
    guardadas, nuevas = [], 0
    reglas = list(Regla.objects.filter(activa=True))
    for regla in reglas:
        datos = datos_por_regla.get(regla.codigo)
        recomendacion = None
        if datos:
            recomendacion = Recomendacion.objects.filter(cliente=cliente, regla=regla, activa=True, vence_en__gt=ahora).first()
            campos = ("categoria", "titulo", "motivo", "accion_sugerida", "prioridad")
            if recomendacion and any(getattr(recomendacion, campo) != datos[campo] for campo in campos):
                recomendacion.activa = False
                recomendacion.save(update_fields=["activa"])
                recomendacion = None
            if recomendacion is None:
                recomendacion = Recomendacion(cliente=cliente, regla=regla,
                    **{campo: datos[campo] for campo in campos}, evidencia=datos.get("evidencia", {}),
                    vence_en=ahora + timedelta(days=regla.vigencia_recomendacion_dias))
                recomendacion.full_clean()
                recomendacion.save()
                nuevas += 1
            elif recomendacion.evidencia != datos.get("evidencia", {}):
                recomendacion.evidencia = datos.get("evidencia", {})
                recomendacion.save(update_fields=["evidencia"])
            guardadas.append(recomendacion)
        evaluacion = dict(evaluaciones.get(regla.codigo, {}))
        detalle = f"Regla {regla.codigo}: {'cumplida' if datos else 'no cumplida'} en {regla.periodo_dias} días."
        if datos and regla.permite_promocion:
            estado, _, visible = disponibilidad_beneficio(cliente, regla, datos.get("evidencia", {}), ahora)
            evaluacion["beneficio"] = {"estado": estado, "visible_cliente": visible}
            detalle += f" Disponibilidad del beneficio: {estado}."
        ejecucion = EjecucionRegla(cliente=cliente, regla=regla, cumplida=bool(datos),
            detalle=detalle, recomendacion=recomendacion, evaluacion=evaluacion)
        ejecucion.full_clean()
        ejecucion.save()
    guardadas.sort(key=lambda r: (r.prioridad, r.regla_id))
    return {"periodo_dias": dias, "recomendaciones": guardadas, "nuevas": nuevas,
            "ejecuciones_registradas": len(reglas)}
