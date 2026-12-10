"""Evalúa condiciones configuradas, sin ejecutar expresiones del administrador."""
from datetime import timedelta
from decimal import Decimal
from operator import eq, ge, le
from django.utils import timezone
from reservas.models import Regla, RespuestaEncuesta, Reserva, HistorialReserva
from reservas.reglas_config import METRICAS, validar_condicion, validar_minimos_preferencias
from django.core.exceptions import ValidationError
from .estadisticas import obtener_estadisticas_encuestas
from .historial_estadisticas import obtener_estadisticas_historial


def metricas_desde_estadisticas(encuestas, historial):
    cancelaciones = encuestas["cancelaciones"]
    experiencias = encuestas["experiencias"]
    ultima = cancelaciones.get("ultima_respuesta") or {}
    experiencia = experiencias.get("ultima_respuesta") or {}
    total = cancelaciones["cantidad_respuestas"]
    deporte = historial.get("deporte_favorito") or {}
    complejo = historial.get("complejo_favorito") or {}
    metricas = {
        "reservas_finalizadas": historial["reservas_finalizadas"],
        "cancelaciones_recientes": historial.get("cancelaciones_recientes", 0),
        "cancelaciones_respondidas": total,
        "ultimo_motivo": ultima.get("motivo_cancelacion"),
        "ultima_solucion": ultima.get("hubiera_evitado"),
        "experiencias_respondidas": experiencias["cantidad_respuestas"],
        "calificacion_promedio": experiencias["calificacion_promedio"],
        "ultima_calificacion": experiencia.get("calificacion"),
        "ultimo_aspecto": experiencia.get("aspecto_mejorar"),
        "deporte_favorito": deporte.get("codigo"),
        "complejo_favorito": str(complejo["id"]) if complejo.get("id") else None,
        "reservas_deporte_favorito": deporte.get("cantidad"),
        "reservas_complejo_favorito": complejo.get("cantidad"),
    }
    motivos = {fila["motivo_cancelacion"]: fila["cantidad"] for fila in cancelaciones.get("motivos", [])}
    for motivo in ("precio", "horario", "ubicacion", "cambio_planes", "instalaciones", "otro"):
        cantidad = motivos.get(motivo.upper(), 0)
        metricas[f"cantidad_{motivo}"] = cantidad
        metricas[f"porcentaje_{motivo}"] = cantidad * 100 / total if total else None
    return metricas


def evaluar_una_regla(regla, encuestas, historial):
    metricas = metricas_desde_estadisticas(encuestas, historial)
    resultados = []
    condiciones = list(regla.condiciones.all())
    error_configuracion = None
    try:
        validar_minimos_preferencias([{"metrica": c.metrica, "operador": c.operador, "valor": c.valor} for c in condiciones])
    except ValidationError as error:
        error_configuracion = " ".join(error.messages)
    for condicion in condiciones:
        actual = metricas[condicion.metrica]
        try:
            esperado = validar_condicion(condicion.metrica, condicion.operador, condicion.valor)
        except ValidationError as error:
            resultados.append({"metrica": condicion.metrica, "operador": condicion.operador,
                "valor": condicion.valor, "actual": actual, "cumplida": False, "error": " ".join(error.messages)})
            continue
        comparable = Decimal(str(actual)) if actual is not None and isinstance(esperado, Decimal) else actual
        cumple = actual is not None and {"EQ": eq, "GTE": ge, "LTE": le}[condicion.operador](comparable, esperado)
        resultados.append({"metrica": condicion.metrica, "operador": condicion.operador,
                           "valor": condicion.valor, "actual": actual, "cumplida": cumple})
    return {"regla": regla.codigo, "nombre": regla.nombre, "periodo_dias": regla.periodo_dias,
            "permite_promocion": regla.permite_promocion, "espera_dias": regla.espera_dias,
            "cumplida": not error_configuracion and bool(resultados) and all(r["cumplida"] for r in resultados),
            "condiciones": resultados, "error_configuracion": error_configuracion}


def datos_recomendacion(regla, encuestas, historial):
    titulo, mensaje, accion = regla.titulo_recomendacion, regla.mensaje, regla.accion_sugerida
    if regla.personalizacion == "HORARIO":
        franja = (historial.get("franja_preferida") or {}).get("codigo")
        texto = {"MANANA": "la mañana", "TARDE": "la tarde", "NOCHE": "la noche"}.get(franja, "otros horarios")
        mensaje += f" Podemos priorizar opciones en {texto}."
    if regla.personalizacion == "INSTALACIONES":
        ultima = encuestas["experiencias"].get("ultima_respuesta") or {}
        if ultima.get("aspecto_mejorar") == "INSTALACIONES":
            titulo, accion = "Explorar otras instalaciones", "BUSCAR_OTRA_CANCHA"
    return {"regla": regla.codigo, "categoria": regla.categoria, "titulo": titulo,
            "motivo": mensaje, "accion_sugerida": accion, "prioridad": regla.prioridad}


def evaluar_reglas(estadisticas_encuestas, estadisticas_historial):
    recomendaciones = []
    for regla in Regla.objects.filter(activa=True).prefetch_related("condiciones"):
        if evaluar_una_regla(regla, estadisticas_encuestas, estadisticas_historial)["cumplida"]:
            recomendaciones.append(datos_recomendacion(regla, estadisticas_encuestas, estadisticas_historial))
    return recomendaciones


def evidencia_periodo(cliente, dias):
    ahora = timezone.now()
    inicio = ahora - timedelta(days=dias)
    respuestas = list(RespuestaEncuesta.objects.filter(
        encuesta__reserva__cliente=cliente, fecha_respuesta__gte=inicio, fecha_respuesta__lte=ahora,
    ).values("id", "fecha_respuesta", "encuesta__tipo", "motivo_cancelacion").order_by("fecha_respuesta", "id"))
    def filas(items, campo):
        return [{"id": r["id"], "fecha": r[campo].isoformat()} for r in items]
    cancelaciones = [r for r in respuestas if r["encuesta__tipo"] == "CANCELACION"]
    experiencias = [r for r in respuestas if r["encuesta__tipo"] == "EXPERIENCIA"]
    fuentes = {
        "cancelaciones": filas(cancelaciones, "fecha_respuesta"),
        "experiencias": filas(experiencias, "fecha_respuesta"),
        "ultima_cancelacion": filas(cancelaciones[-1:], "fecha_respuesta"),
        "ultima_experiencia": filas(experiencias[-1:], "fecha_respuesta"),
        "reservas": filas(Reserva.objects.filter(cliente=cliente, estado="CONFIRMADA", fin__gte=inicio, fin__lte=ahora).values("id", "fin"), "fin"),
        "historial": filas(HistorialReserva.objects.filter(reserva__cliente=cliente, evento="CANCELACION", fecha__gte=inicio, fecha__lte=ahora).values("id", "fecha"), "fecha"),
    }
    for motivo in ("PRECIO", "HORARIO", "UBICACION", "CAMBIO_PLANES", "INSTALACIONES", "OTRO"):
        fuentes[f"motivo:{motivo}"] = filas([r for r in cancelaciones if r["motivo_cancelacion"] == motivo], "fecha_respuesta")
    return fuentes


def generar_recomendaciones(cliente, dias=90):
    cache = {}
    recomendaciones, evaluaciones = [], []
    for regla in Regla.objects.filter(activa=True).prefetch_related("condiciones"):
        periodo = regla.periodo_dias
        if periodo not in cache:
            cache[periodo] = (obtener_estadisticas_encuestas(cliente, periodo),
                              obtener_estadisticas_historial(cliente, periodo), evidencia_periodo(cliente, periodo))
        encuestas, historial, fuentes = cache[periodo]
        evaluacion = evaluar_una_regla(regla, encuestas, historial)
        usadas = {METRICAS[c.metrica][4] for c in regla.condiciones.all()}
        evaluacion["evidencia"] = {fuente: fuentes[fuente] for fuente in sorted(usadas)}
        evaluaciones.append(evaluacion)
        if evaluacion["cumplida"]:
            datos = datos_recomendacion(regla, encuestas, historial)
            datos["evidencia"] = evaluacion["evidencia"]
            recomendaciones.append(datos)
    return {"periodo_dias": dias, "cantidad_recomendaciones": len(recomendaciones),
            "recomendaciones": recomendaciones, "evaluaciones": evaluaciones}
