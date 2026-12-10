"""Funciones de práctica: informes y cálculos que pueden convertirse en métricas.

No se ejecuta ninguna consulta al importar este módulo. No contiene escrituras,
rutas, señales, tareas automáticas ni cambios en las reglas del sistema.

Para practicar en Django Shell:
    from cuentas.Informe import informe_promociones_general
    resultado = informe_promociones_general()

Las funciones globales deben exponerse solo mediante vistas con los permisos
correspondientes. Aquí se presentan los cálculos; no se conectan a la API.

FECHAS: desde <= fecha < hasta, con datetime que incluya zona horaria.
COHORTES: filtrar fecha_asignacion mide entregas del período; filtrar fecha_uso
mide usos del período. Cada función indica cuál de las dos cosas calcula.
DINERO: el total de una reserva es un importe registrado, no prueba de pago.

ÍNDICE PARA ESTUDIAR:
  1. Utilidades: porcentaje, períodos y filtros.
  2. Métricas con acumuladores: dinero, horas, franjas y preferencias.
  3. Métricas de encuestas y beneficios.
  4. Informes por campañas, usuarios, reglas e instalaciones.
  5. Informes de actividad y satisfacción.
  6. Ejemplos de métricas nuevas y condiciones, sin instalarlas en el motor.
  7. Exportación CSV sin escribir archivos ni crear endpoints.
"""

from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import StringIO
from zoneinfo import ZoneInfo
import csv

from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from cuentas.models import Usuario
from reservas.models import (
    AsignacionPromocion,
    EjecucionRegla,
    Encuesta,
    HistorialReserva,
    Promocion,
    Regla,
    Reserva,
    RespuestaEncuesta,
)


ZONA = ZoneInfo("America/Guayaquil")
CENTAVOS = Decimal("0.01")


# ---------------------------------------------------------------------------
# 1. UTILIDADES: estos ejemplos comparten estos pequeños cálculos.
# ---------------------------------------------------------------------------

def calcular_porcentaje(cantidad, total):
    """Porcentaje de presentación, protegido contra división entre cero."""
    if total == 0:
        return 0.0

    porcentaje = Decimal(str(cantidad)) * Decimal("100") / Decimal(str(total))
    return float(porcentaje.quantize(CENTAVOS, rounding=ROUND_HALF_UP))


def calcular_porcentaje_para_metrica(cantidad, total):
    """Sin redondear a dos decimales antes de decidir si cumple un umbral."""
    if total == 0:
        return None

    porcentaje = Decimal(str(cantidad)) * Decimal("100") / Decimal(str(total))
    return str(porcentaje)


def crear_periodo(dias=90):
    """Ventana móvil: devuelve dos datetime con zona horaria."""
    if type(dias) is not int or not 1 <= dias <= 365:
        raise ValueError("El período debe ser un entero entre 1 y 365 días.")

    hasta = timezone.now()
    desde = hasta - timedelta(days=dias)
    return desde, hasta


def filtrar_periodo(consulta, campo, desde=None, hasta=None):
    """Construye filtros sobre un campo elegido por el programador, no por HTTP."""
    for fecha in (desde, hasta):
        if fecha is not None:
            if not isinstance(fecha, datetime) or timezone.is_naive(fecha):
                raise ValueError("Utiliza datetime con zona horaria.")

    if desde is not None and hasta is not None and desde >= hasta:
        raise ValueError("El inicio debe ser anterior al fin del período.")

    if desde is not None:
        consulta = consulta.filter(**{campo + "__gte": desde})

    if hasta is not None:
        consulta = consulta.filter(**{campo + "__lt": hasta})

    return consulta


def consultar_reservas_finalizadas(usuario=None, desde=None, hasta=None):
    """Base para gasto, horas y preferencias: excluye futuras y canceladas."""
    reservas = Reserva.objects.filter(
        estado="CONFIRMADA",
        fin__lte=timezone.now(),
    )

    if usuario is not None:
        reservas = reservas.filter(cliente=usuario)

    reservas = filtrar_periodo(reservas, "fin", desde, hasta)
    return reservas.select_related("cliente", "cancha__complejo")


# ---------------------------------------------------------------------------
# 2. MÉTRICAS BASADAS EN RESERVAS. Reciben las reservas YA filtradas.
#    Estas funciones también aceptan listas de objetos, no solo QuerySets.
# ---------------------------------------------------------------------------

def calcular_metricas_economicas(reservas):
    """Gasto, horas, ticket, duración media y precio efectivo por hora."""
    cantidad = 0
    importe_total = Decimal("0.00")
    minutos_totales = Decimal("0")
    importes = []
    duraciones = []

    for reserva in reservas:
        cantidad += 1
        importe_total += reserva.total
        importes.append(reserva.total)

        segundos = Decimal(str((reserva.fin - reserva.inicio).total_seconds()))
        minutos = segundos / Decimal("60")
        minutos_totales += minutos
        duraciones.append(minutos)

    horas_totales = minutos_totales / Decimal("60")
    ticket_promedio = None
    duracion_promedio = None
    precio_hora = None

    if cantidad > 0:
        ticket_promedio = importe_total / Decimal(cantidad)
        duracion_promedio = minutos_totales / Decimal(cantidad)

    if horas_totales > 0:
        precio_hora = importe_total / horas_totales

    # Mantener decimales sin redondear cuando van a compararse con un umbral.
    # Convertirlos a texto conserva su valor al construir manualmente un JSON.
    return {
        "encuentros": cantidad,
        "gasto_total": str(importe_total),
        "minutos_jugados": str(minutos_totales),
        "horas_jugadas": str(horas_totales),
        "ticket_promedio": str(ticket_promedio) if ticket_promedio is not None else None,
        "duracion_promedio_minutos": str(duracion_promedio) if duracion_promedio is not None else None,
        "precio_hora": str(precio_hora) if precio_hora is not None else None,
        "reserva_mas_cara": str(max(importes)) if importes else None,
        "reserva_mas_barata": str(min(importes)) if importes else None,
        "duracion_maxima_minutos": str(max(duraciones)) if duraciones else None,
    }


def calcular_metricas_franjas(reservas):
    """Frecuencia, dinero y duración por mañana/tarde/noche, según el inicio."""
    franjas = Counter()
    importes = {}
    minutos_por_franja = {}
    total = 0

    for reserva in reservas:
        inicio_local = timezone.localtime(reserva.inicio, ZONA)
        hora = inicio_local.hour

        if hora < 12:
            franja = "MANANA"
        elif hora < 18:
            franja = "TARDE"
        else:
            franja = "NOCHE"

        franjas[franja] += 1
        total += 1

        importe_anterior = importes.get(franja, Decimal("0.00"))
        importes[franja] = importe_anterior + reserva.total

        segundos = Decimal(str((reserva.fin - reserva.inicio).total_seconds()))
        minutos = segundos / Decimal("60")
        minutos_por_franja[franja] = minutos_por_franja.get(franja, Decimal("0")) + minutos

    preferida = None
    if franjas:
        codigo, cantidad = sorted(franjas.items(), key=lambda item: (-item[1], item[0]))[0]
        preferida = {"codigo": codigo, "cantidad": cantidad}

    detalle = []
    for codigo in ("MANANA", "TARDE", "NOCHE"):
        cantidad = franjas[codigo]
        detalle.append({
            "franja": codigo,
            "encuentros": cantidad,
            "porcentaje": calcular_porcentaje(cantidad, total),
            "importe": str(importes.get(codigo, Decimal("0.00"))),
            "minutos": str(minutos_por_franja.get(codigo, Decimal("0"))),
        })

    return {"preferida": preferida, "detalle": detalle}


def calcular_metricas_preferencias(reservas):
    """Favoritos, variedad y porcentaje de actividad concentrada en cada favorito."""
    deportes = Counter()
    complejos = Counter()
    nombres_complejos = {}
    total = 0

    for reserva in reservas:
        deporte = reserva.cancha.deporte
        complejo = reserva.cancha.complejo

        deportes[deporte] += 1
        complejos[complejo.pk] += 1
        nombres_complejos[complejo.pk] = complejo.nombre
        total += 1

    deporte_favorito = None
    complejo_favorito = None

    if deportes:
        codigo, cantidad = sorted(deportes.items(), key=lambda item: (-item[1], item[0]))[0]
        deporte_favorito = {
            "codigo": codigo,
            "cantidad": cantidad,
            "porcentaje": calcular_porcentaje(cantidad, total),
        }

    if complejos:
        identificador, cantidad = sorted(complejos.items(), key=lambda item: (-item[1], item[0]))[0]
        complejo_favorito = {
            "id": identificador,
            "nombre": nombres_complejos[identificador],
            "cantidad": cantidad,
            "porcentaje": calcular_porcentaje(cantidad, total),
        }

    return {
        "deporte_favorito": deporte_favorito,
        "complejo_favorito": complejo_favorito,
        "deportes_distintos": len(deportes),
        "complejos_distintos": len(complejos),
        "encuentros_futbol": deportes["FUTBOL"],
        "porcentaje_futbol": calcular_porcentaje_para_metrica(deportes["FUTBOL"], total),
    }


def calcular_metricas_frecuencia(reservas, ahora=None):
    """Días/semanas activos, separación entre encuentros y racha de días."""
    ahora = ahora or timezone.now()
    dias_activos = set()
    semanas_activas = set()
    inicios = []
    finales = []

    for reserva in reservas:
        fecha = timezone.localtime(reserva.inicio, ZONA).date()
        calendario = fecha.isocalendar()

        dias_activos.add(fecha)
        semanas_activas.add((calendario.year, calendario.week))
        inicios.append(reserva.inicio)
        finales.append(reserva.fin)

    inicios.sort()
    separaciones = []

    for posicion in range(1, len(inicios)):
        segundos = (inicios[posicion] - inicios[posicion - 1]).total_seconds()
        separaciones.append(Decimal(str(segundos)) / Decimal("86400"))

    separacion_promedio = None
    if separaciones:
        separacion_promedio = sum(separaciones, Decimal("0")) / Decimal(len(separaciones))

    racha_actual = 0
    racha_maxima = 0
    dia_anterior = None

    for dia in sorted(dias_activos):
        if dia_anterior is not None and (dia - dia_anterior).days == 1:
            racha_actual += 1
        else:
            racha_actual = 1

        racha_maxima = max(racha_maxima, racha_actual)
        dia_anterior = dia

    ultimo_fin = max(finales) if finales else None
    dias_sin_jugar = None
    if ultimo_fin is not None:
        dias_sin_jugar = max((ahora - ultimo_fin).days, 0)

    return {
        "dias_activos": len(dias_activos),
        "semanas_activas": len(semanas_activas),
        "racha_maxima_dias": racha_maxima,
        "dias_sin_jugar": dias_sin_jugar,
        "separacion_promedio_dias": str(separacion_promedio) if separacion_promedio is not None else None,
        "ultimo_encuentro": ultimo_fin.isoformat() if ultimo_fin else None,
    }


def calcular_metricas_dias_semana(reservas):
    """Preferencia por día y frecuencia de fines de semana."""
    nombres = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
    dias = Counter()
    total = 0

    for reserva in reservas:
        dia = timezone.localtime(reserva.inicio, ZONA).weekday()
        dias[dia] += 1
        total += 1

    fin_semana = dias[5] + dias[6]
    detalle = []

    for numero, nombre in enumerate(nombres):
        detalle.append({
            "dia": nombre,
            "cantidad": dias[numero],
            "porcentaje": calcular_porcentaje(dias[numero], total),
        })

    return {
        "detalle": detalle,
        "encuentros_fin_semana": fin_semana,
        "porcentaje_fin_semana": calcular_porcentaje(fin_semana, total) if total else None,
    }


def calcular_metricas_cancelaciones_reales(reservas):
    """La entrada es una cohorte de reservas de TODOS los estados, no solo finalizadas."""
    total = 0
    canceladas = 0

    for reserva in reservas:
        total += 1
        if reserva.estado == "CANCELADA":
            canceladas += 1

    return {
        "reservas_programadas": total,
        "reservas_canceladas": canceladas,
        "tasa_cancelacion": calcular_porcentaje(canceladas, total) if total else None,
    }


# ---------------------------------------------------------------------------
# 3. MÉTRICAS BASADAS EN RESPUESTAS, ENCUESTAS Y BENEFICIOS.
# ---------------------------------------------------------------------------

def calcular_metricas_satisfaccion(respuestas):
    """Promedio, buenas/malas experiencias, intención de volver y mejora."""
    calificaciones = []
    volverian = 0
    no_volverian = 0
    buenas = 0
    malas = 0
    aspectos = Counter()
    ultima = None

    for respuesta in respuestas:
        if respuesta.encuesta.tipo != "EXPERIENCIA":
            continue

        if respuesta.calificacion is not None:
            calificaciones.append(respuesta.calificacion)
            if respuesta.calificacion >= 4:
                buenas += 1
            if respuesta.calificacion <= 2:
                malas += 1

        if respuesta.volveria_reservar is True:
            volverian += 1
        elif respuesta.volveria_reservar is False:
            no_volverian += 1

        if respuesta.aspecto_mejorar:
            aspectos[respuesta.aspecto_mejorar] += 1

        if ultima is None or (respuesta.fecha_respuesta, respuesta.pk) > (ultima.fecha_respuesta, ultima.pk):
            ultima = respuesta

    cantidad = len(calificaciones)
    promedio = None
    if cantidad:
        promedio = Decimal(sum(calificaciones)) / Decimal(cantidad)

    return {
        "experiencias_con_nota": cantidad,
        "calificacion_promedio": str(promedio) if promedio is not None else None,
        "experiencias_buenas": buenas,
        "experiencias_malas": malas,
        "porcentaje_buenas": calcular_porcentaje(buenas, cantidad) if cantidad else None,
        "porcentaje_malas": calcular_porcentaje_para_metrica(malas, cantidad),
        "volverian": volverian,
        "no_volverian": no_volverian,
        "porcentaje_volverian": calcular_porcentaje(volverian, volverian + no_volverian) if volverian + no_volverian else None,
        "aspectos": dict(aspectos),
        "ultima_nota": ultima.calificacion if ultima else None,
    }


def calcular_metricas_motivos(respuestas):
    """Analiza todas las respuestas de cancelación y las parejas motivo/solución."""
    motivos = Counter()
    soluciones = Counter()
    combinaciones = Counter()
    total = 0

    for respuesta in respuestas:
        if respuesta.encuesta.tipo != "CANCELACION":
            continue

        motivos[respuesta.motivo_cancelacion] += 1
        soluciones[respuesta.hubiera_evitado] += 1
        pareja = (respuesta.motivo_cancelacion, respuesta.hubiera_evitado)
        combinaciones[pareja] += 1
        total += 1

    detalle = []
    for (motivo, solucion), cantidad in sorted(combinaciones.items(), key=lambda item: (-item[1], item[0])):
        detalle.append({
            "motivo": motivo,
            "solucion": solucion,
            "cantidad": cantidad,
            "porcentaje": calcular_porcentaje(cantidad, total),
        })

    precio_descuento = combinaciones[("PRECIO", "DESCUENTO")]

    return {
        "respuestas_cancelacion": total,
        "motivos": dict(motivos),
        "soluciones": dict(soluciones),
        "combinaciones": detalle,
        "precio_y_descuento": precio_descuento,
        "porcentaje_precio_y_descuento": calcular_porcentaje_para_metrica(precio_descuento, total),
    }


def calcular_metricas_participacion(encuestas):
    """Tasa de respuesta y tiempo desde que se generó la encuesta hasta responder."""
    total = 0
    respondidas = 0
    segundos_totales = Decimal("0")
    tiempos_validos = 0

    for encuesta in encuestas:
        total += 1
        respuesta = getattr(encuesta, "respuesta", None)
        if respuesta is None:
            continue

        respondidas += 1
        segundos = Decimal(str((respuesta.fecha_respuesta - encuesta.fecha_creacion).total_seconds()))

        if segundos >= 0:
            segundos_totales += segundos
            tiempos_validos += 1

    promedio_horas = None
    if tiempos_validos:
        promedio_horas = segundos_totales / Decimal(tiempos_validos) / Decimal("3600")

    return {
        "generadas": total,
        "respondidas": respondidas,
        "pendientes": total - respondidas,
        "tasa_respuesta": calcular_porcentaje(respondidas, total) if total else None,
        "tiempo_promedio_horas": str(promedio_horas) if promedio_horas is not None else None,
    }


def calcular_metricas_beneficios(asignaciones, ahora=None):
    """Acumula usos, ahorro y demora de uso. No modifica ninguna asignación."""
    ahora = ahora or timezone.now()
    entregadas = 0
    utilizadas = 0
    disponibles_por_estado = 0
    vencidas_sin_uso = 0
    revocadas = 0
    descuento_total = Decimal("0.00")
    segundos_hasta_uso = Decimal("0")
    tiempos_validos = 0
    usuarios = set()
    usuarios_que_usaron = set()

    for asignacion in asignaciones:
        entregadas += 1
        usuarios.add(asignacion.cliente_id)

        if asignacion.estado == "UTILIZADA":
            utilizadas += 1
            usuarios_que_usaron.add(asignacion.cliente_id)
            descuento_total += asignacion.descuento_aplicado

            if asignacion.fecha_uso is not None:
                segundos = Decimal(str((asignacion.fecha_uso - asignacion.fecha_asignacion).total_seconds()))
                if segundos >= 0:
                    segundos_hasta_uso += segundos
                    tiempos_validos += 1

        elif asignacion.estado == "REVOCADA":
            revocadas += 1

        elif asignacion.promocion.fecha_fin <= ahora:
            vencidas_sin_uso += 1

        else:
            disponibles_por_estado += 1

    promedio_horas = None
    if tiempos_validos:
        promedio_horas = segundos_hasta_uso / Decimal(tiempos_validos) / Decimal("3600")

    return {
        "entregadas": entregadas,
        "utilizadas": utilizadas,
        "revocadas": revocadas,
        "disponibles_por_estado_no_vencidas": disponibles_por_estado,
        "vencidas_sin_uso": vencidas_sin_uso,
        "usuarios_beneficiados": len(usuarios),
        "usuarios_que_usaron": len(usuarios_que_usaron),
        "porcentaje_asignaciones_usadas": calcular_porcentaje(utilizadas, entregadas),
        "porcentaje_usuarios_que_usaron": calcular_porcentaje(len(usuarios_que_usaron), len(usuarios)),
        "descuento_total": str(descuento_total),
        "demora_promedio_horas": str(promedio_horas) if promedio_horas is not None else None,
    }
    # DISPONIBLE y no vencida no garantiza cupo ni campaña activa.
    # Para disponibilidad efectiva, utilizar informe_beneficios_disponibles().


def obtener_metricas_ampliadas(usuario, dias=90):
    """Ejemplo completo que filtra cada fuente antes de llamar a los cálculos."""
    desde, hasta = crear_periodo(dias)
    reservas = list(consultar_reservas_finalizadas(usuario, desde, hasta))

    programadas = Reserva.objects.filter(cliente=usuario)
    programadas = filtrar_periodo(programadas, "inicio", desde, hasta)

    respuestas = RespuestaEncuesta.objects.filter(encuesta__reserva__cliente=usuario)
    respuestas = filtrar_periodo(respuestas, "fecha_respuesta", desde, hasta)
    respuestas = list(respuestas.select_related("encuesta"))

    encuestas = Encuesta.objects.filter(reserva__cliente=usuario)
    encuestas = filtrar_periodo(encuestas, "fecha_creacion", desde, hasta)
    encuestas = encuestas.select_related("respuesta")

    asignaciones = AsignacionPromocion.objects.filter(cliente=usuario)
    asignaciones = filtrar_periodo(asignaciones, "fecha_asignacion", desde, hasta)
    asignaciones = asignaciones.select_related("promocion")

    return {
        "periodo_dias": dias,
        "economia": calcular_metricas_economicas(reservas),
        "franjas": calcular_metricas_franjas(reservas),
        "preferencias": calcular_metricas_preferencias(reservas),
        "frecuencia": calcular_metricas_frecuencia(reservas, hasta),
        "dias_semana": calcular_metricas_dias_semana(reservas),
        "cancelaciones_reservas": calcular_metricas_cancelaciones_reales(programadas),
        "experiencias": calcular_metricas_satisfaccion(respuestas),
        "cancelaciones_encuestas": calcular_metricas_motivos(respuestas),
        "participacion": calcular_metricas_participacion(encuestas),
        "beneficios": calcular_metricas_beneficios(asignaciones, hasta),
    }


# ---------------------------------------------------------------------------
# 4. INFORMES DE PROMOCIONES, CON CONSULTAS Y BUCLES EXPLÍCITOS.
# ---------------------------------------------------------------------------

def informe_promociones_general(desde=None, hasta=None):
    """Usuarios beneficiados y uso de las asignaciones ENTREGADAS en el período."""
    asignaciones = AsignacionPromocion.objects.all()
    asignaciones = filtrar_periodo(asignaciones, "fecha_asignacion", desde, hasta)
    asignaciones = asignaciones.select_related("promocion")
    return calcular_metricas_beneficios(asignaciones)


def informe_por_campana(desde=None, hasta=None):
    """Resumen de campañas con asignaciones entregadas en el período."""
    asignaciones = filtrar_periodo(AsignacionPromocion.objects.all(), "fecha_asignacion", desde, hasta)

    resultado = (
        asignaciones
        .values("promocion_id", "promocion__codigo", "promocion__nombre")
        .annotate(
            entregadas=Count("id"),
            usuarios_asignados=Count("cliente_id", distinct=True),
            usuarios_utilizaron=Count("cliente_id", filter=Q(estado="UTILIZADA"), distinct=True),
            asignaciones_utilizadas=Count("id", filter=Q(estado="UTILIZADA")),
            ahorro=Sum("descuento_aplicado", filter=Q(estado="UTILIZADA")),
        )
        .order_by("promocion__codigo")
    )

    informe = []

    for fila in resultado:
        asignados = fila["usuarios_asignados"]
        utilizados = fila["usuarios_utilizaron"]

        informe.append({
            "codigo_campana": fila["promocion__codigo"],
            "nombre": fila["promocion__nombre"],
            "usuarios_asignados": asignados,
            "usuarios_utilizaron": utilizados,
            "porcentaje_usuarios": calcular_porcentaje(utilizados, asignados),
            "entregadas": fila["entregadas"],
            "asignaciones_utilizadas": fila["asignaciones_utilizadas"],
            "descuento_total": str(fila["ahorro"] or Decimal("0.00")),
        })

    return informe


def informe_todas_las_campanas():
    """Incluye campañas con cero entregas: la consulta comienza en Promocion."""
    campanas = Promocion.objects.annotate(
        entregadas=Count("asignaciones"),
        utilizadas=Count("asignaciones", filter=Q(asignaciones__estado="UTILIZADA")),
        usuarios=Count("asignaciones__cliente_id", distinct=True),
    ).order_by("codigo")

    informe = []

    for campana in campanas:
        cupo = None
        if campana.limite_usos is not None:
            cupo = max(campana.limite_usos - campana.utilizadas, 0)

        informe.append({
            "codigo": campana.codigo,
            "activa": campana.activa,
            "regla": campana.regla_objetivo_id,
            "entregadas": campana.entregadas,
            "utilizadas": campana.utilizadas,
            "usuarios": campana.usuarios,
            "porcentaje_uso": calcular_porcentaje(campana.utilizadas, campana.entregadas),
            "cupo_restante": cupo,
        })

    return informe


def informe_promociones_por_usuario(desde=None, hasta=None):
    """Qué promociones recibió y usó cada persona, con porcentaje individual."""
    asignaciones = filtrar_periodo(AsignacionPromocion.objects.all(), "fecha_asignacion", desde, hasta)
    asignaciones = asignaciones.select_related("cliente", "promocion").order_by("cliente_id", "id")
    usuarios = {}

    for asignacion in asignaciones:
        identificador = asignacion.cliente_id

        if identificador not in usuarios:
            usuarios[identificador] = {
                "usuario_id": identificador,
                "usuario": asignacion.cliente.username,
                "recibidas": [],
                "utilizadas": [],
                "descuento_total": Decimal("0.00"),
            }

        fila = usuarios[identificador]
        fila["recibidas"].append({
            "asignacion_id": asignacion.pk,
            "campana": asignacion.promocion.codigo,
            "estado": asignacion.estado,
        })

        if asignacion.estado == "UTILIZADA":
            fila["utilizadas"].append({
                "campana": asignacion.promocion.codigo,
                "reserva_id": asignacion.reserva_utilizada_id,
                "descuento": str(asignacion.descuento_aplicado),
                "fecha_uso": asignacion.fecha_uso,
            })
            fila["descuento_total"] += asignacion.descuento_aplicado

    informe = []

    for fila in usuarios.values():
        recibidas = len(fila["recibidas"])
        utilizadas = len(fila["utilizadas"])
        fila["cantidad_recibidas"] = recibidas
        fila["cantidad_utilizadas"] = utilizadas
        fila["porcentaje_utilizacion"] = calcular_porcentaje(utilizadas, recibidas)
        fila["descuento_total"] = str(fila["descuento_total"])
        informe.append(fila)

    return informe


def informe_usuarios_sin_usar_beneficios():
    """Beneficiados que no han utilizado ninguna de sus asignaciones."""
    usuarios = Usuario.objects.annotate(
        recibidas=Count("promociones_asignadas"),
        utilizadas=Count("promociones_asignadas", filter=Q(promociones_asignadas__estado="UTILIZADA")),
    ).filter(recibidas__gt=0, utilizadas=0).order_by("username")

    informe = []
    for usuario in usuarios:
        informe.append({"usuario": usuario.username, "recibidas": usuario.recibidas})
    return informe


def informe_beneficios_disponibles(usuario):
    """Disponibilidad efectiva: estado, campaña activa, fechas y cupo global."""
    ahora = timezone.now()
    candidatos = AsignacionPromocion.objects.filter(
        cliente=usuario,
        estado="DISPONIBLE",
        promocion__activa=True,
        promocion__fecha_inicio__lte=ahora,
        promocion__fecha_fin__gt=ahora,
    ).select_related("promocion")

    candidatos = list(candidatos)
    ids_campanas = [asignacion.promocion_id for asignacion in candidatos]
    conteos = (
        AsignacionPromocion.objects
        .filter(promocion_id__in=ids_campanas, estado="UTILIZADA")
        .values("promocion_id")
        .annotate(cantidad=Count("id"))
    )
    usos_por_campana = {fila["promocion_id"]: fila["cantidad"] for fila in conteos}
    informe = []

    for asignacion in candidatos:
        campana = asignacion.promocion
        usos = usos_por_campana.get(campana.pk, 0)
        if campana.limite_usos is not None and usos >= campana.limite_usos:
            continue

        informe.append({
            "asignacion_id": asignacion.pk,
            "codigo": campana.codigo,
            "vence": campana.fecha_fin,
            "valor_descuento": str(campana.valor_descuento),
            "tipo_descuento": campana.tipo_descuento,
        })

    return informe


def informe_beneficios_vencidos():
    """Vencidos sin uso. VENCIDA se deduce de la fecha; no es un estado guardado."""
    asignaciones = AsignacionPromocion.objects.filter(
        estado="DISPONIBLE",
        promocion__fecha_fin__lte=timezone.now(),
    ).select_related("cliente", "promocion").order_by("promocion__fecha_fin", "id")

    informe = []
    for asignacion in asignaciones:
        informe.append({
            "usuario": asignacion.cliente.username,
            "campana": asignacion.promocion.codigo,
            "fecha_vencimiento": asignacion.promocion.fecha_fin,
        })
    return informe


def informe_descuentos_por_regla():
    """El origen registrado en la asignación identifica la regla que la justificó."""
    filas = (
        AsignacionPromocion.objects
        .values("regla_origen_id", "regla_origen__nombre")
        .annotate(
            entregadas=Count("id"),
            utilizadas=Count("id", filter=Q(estado="UTILIZADA")),
            usuarios=Count("cliente_id", distinct=True),
            ahorro=Sum("descuento_aplicado", filter=Q(estado="UTILIZADA")),
        )
        .order_by("regla_origen_id")
    )

    informe = []
    for fila in filas:
        informe.append({
            "regla": fila["regla_origen_id"],
            "nombre": fila["regla_origen__nombre"],
            "usuarios": fila["usuarios"],
            "entregadas": fila["entregadas"],
            "utilizadas": fila["utilizadas"],
            "porcentaje_uso": calcular_porcentaje(fila["utilizadas"], fila["entregadas"]),
            "ahorro": str(fila["ahorro"] or Decimal("0.00")),
        })
    return informe


def informe_descuentos_por_complejo(desde=None, hasta=None):
    """Atribuye descuentos al complejo donde se USARON, no donde se asignaron."""
    usadas = AsignacionPromocion.objects.filter(estado="UTILIZADA")
    usadas = filtrar_periodo(usadas, "fecha_uso", desde, hasta)
    filas = usadas.values(
        "reserva_utilizada__cancha__complejo_id",
        "reserva_utilizada__cancha__complejo__nombre",
    ).annotate(usos=Count("id"), usuarios=Count("cliente_id", distinct=True), ahorro=Sum("descuento_aplicado"))

    informe = []
    for fila in filas.order_by("-usos", "reserva_utilizada__cancha__complejo_id"):
        informe.append({
            "complejo_id": fila["reserva_utilizada__cancha__complejo_id"],
            "complejo": fila["reserva_utilizada__cancha__complejo__nombre"],
            "usos": fila["usos"],
            "usuarios": fila["usuarios"],
            "descuento_total": str(fila["ahorro"]),
        })
    return informe


def informe_usos_por_mes(desde=None, hasta=None):
    """Usos y ahorro agrupados por mes local, incluyendo el año."""
    usadas = AsignacionPromocion.objects.filter(estado="UTILIZADA")
    usadas = filtrar_periodo(usadas, "fecha_uso", desde, hasta)
    filas = (
        usadas.annotate(mes=TruncMonth("fecha_uso", tzinfo=ZONA))
        .values("mes")
        .annotate(usos=Count("id"), usuarios=Count("cliente_id", distinct=True), ahorro=Sum("descuento_aplicado"))
        .order_by("mes")
    )

    informe = []
    for fila in filas:
        informe.append({
            "mes": fila["mes"].strftime("%Y-%m"),
            "usos": fila["usos"],
            "usuarios": fila["usuarios"],
            "descuento_total": str(fila["ahorro"]),
        })
    return informe


# ---------------------------------------------------------------------------
# 5. INFORMES DE RESERVAS, ENCUESTAS Y REGLAS.
# ---------------------------------------------------------------------------

def informe_reservas_por_estado(desde=None, hasta=None):
    """Cohorte por fecha de inicio programada; incluye todos los estados."""
    reservas = filtrar_periodo(Reserva.objects.all(), "inicio", desde, hasta)
    total = reservas.count()
    filas = reservas.values("estado").annotate(cantidad=Count("id")).order_by("estado")
    informe = []

    for fila in filas:
        informe.append({
            "estado": fila["estado"],
            "cantidad": fila["cantidad"],
            "porcentaje": calcular_porcentaje(fila["cantidad"], total),
        })
    return informe


def informe_reservas_por_grupo(agrupacion="complejo", desde=None, hasta=None):
    """Encuentros terminados agrupados por usuario, deporte, cancha o complejo."""
    campos = {
        "usuario": ("cliente_id", "cliente__username"),
        "deporte": ("cancha__deporte",),
        "cancha": ("cancha_id", "cancha__nombre"),
        "complejo": ("cancha__complejo_id", "cancha__complejo__nombre"),
    }
    if agrupacion not in campos:
        raise ValueError("Agrupación no permitida.")

    reservas = consultar_reservas_finalizadas(desde=desde, hasta=hasta)
    filas = (
        reservas.values(*campos[agrupacion])
        .annotate(encuentros=Count("id"), importe=Sum("total"), ticket_promedio=Avg("total"))
        .order_by("-encuentros", *campos[agrupacion])
    )
    informe = []

    for fila in filas:
        resultado = {campo: fila[campo] for campo in campos[agrupacion]}
        resultado["encuentros"] = fila["encuentros"]
        resultado["importe"] = str(fila["importe"])
        resultado["ticket_promedio"] = str(fila["ticket_promedio"])
        informe.append(resultado)
    return informe


def informe_horas_por_complejo(desde=None, hasta=None):
    """Ejemplo de agrupación en Python con acumuladores decimales."""
    complejos = {}
    reservas = consultar_reservas_finalizadas(desde=desde, hasta=hasta)

    for reserva in reservas:
        complejo = reserva.cancha.complejo
        if complejo.pk not in complejos:
            complejos[complejo.pk] = {
                "complejo_id": complejo.pk,
                "nombre": complejo.nombre,
                "encuentros": 0,
                "minutos": Decimal("0"),
                "importe": Decimal("0.00"),
            }

        fila = complejos[complejo.pk]
        segundos = Decimal(str((reserva.fin - reserva.inicio).total_seconds()))
        fila["minutos"] += segundos / Decimal("60")
        fila["importe"] += reserva.total
        fila["encuentros"] += 1

    informe = []
    for fila in complejos.values():
        horas = fila["minutos"] / Decimal("60")
        precio_hora = fila["importe"] / horas if horas else None
        informe.append({
            "complejo_id": fila["complejo_id"],
            "nombre": fila["nombre"],
            "encuentros": fila["encuentros"],
            "horas": str(horas),
            "importe": str(fila["importe"]),
            "precio_hora": str(precio_hora) if precio_hora is not None else None,
        })

    informe.sort(key=lambda fila: (-fila["encuentros"], fila["complejo_id"]))
    return informe


def informe_cancelaciones_por_actor(desde=None, hasta=None):
    """Distingue quién canceló de a quién pertenecía la reserva."""
    eventos = HistorialReserva.objects.filter(evento="CANCELACION")
    eventos = filtrar_periodo(eventos, "fecha", desde, hasta)
    eventos = eventos.select_related("actor", "reserva__cliente").order_by("-fecha", "-id")
    informe = []

    for evento in eventos:
        informe.append({
            "reserva_id": evento.reserva_id,
            "cliente": evento.reserva.cliente.username,
            "actor": evento.actor.username,
            "cancelada_por_el_cliente": evento.actor_id == evento.reserva.cliente_id,
            "fecha": evento.fecha,
            "motivo": evento.motivo,
        })
    return informe


def informe_motivos_cancelacion(desde=None, hasta=None):
    """Porcentajes sobre respuestas de cancelación, no sobre reservas canceladas."""
    respuestas = RespuestaEncuesta.objects.filter(encuesta__tipo="CANCELACION")
    respuestas = filtrar_periodo(respuestas, "fecha_respuesta", desde, hasta)
    total = respuestas.count()
    filas = respuestas.values("motivo_cancelacion").annotate(cantidad=Count("id")).order_by("-cantidad", "motivo_cancelacion")
    informe = []

    for fila in filas:
        informe.append({
            "motivo": fila["motivo_cancelacion"],
            "cantidad": fila["cantidad"],
            "porcentaje": calcular_porcentaje(fila["cantidad"], total),
        })
    return informe


def informe_combinaciones_cancelacion(desde=None, hasta=None):
    """Motivo PRECIO y solución DESCUENTO juntos, y las demás combinaciones."""
    respuestas = RespuestaEncuesta.objects.filter(encuesta__tipo="CANCELACION")
    respuestas = filtrar_periodo(respuestas, "fecha_respuesta", desde, hasta)
    respuestas = respuestas.select_related("encuesta")
    return calcular_metricas_motivos(respuestas)["combinaciones"]


def informe_distribucion_calificaciones(desde=None, hasta=None):
    """Devuelve las cinco notas, incluyendo las que tienen cero respuestas."""
    respuestas = RespuestaEncuesta.objects.filter(encuesta__tipo="EXPERIENCIA")
    respuestas = filtrar_periodo(respuestas, "fecha_respuesta", desde, hasta)
    filas = respuestas.values("calificacion").annotate(cantidad=Count("id"))
    cantidades = {fila["calificacion"]: fila["cantidad"] for fila in filas}
    total = respuestas.count()
    informe = []

    for nota in range(1, 6):
        cantidad = cantidades.get(nota, 0)
        informe.append({
            "calificacion": nota,
            "cantidad": cantidad,
            "porcentaje": calcular_porcentaje(cantidad, total),
        })
    return informe


def informe_satisfaccion_por_grupo(agrupacion="complejo", minimo=3, desde=None, hasta=None):
    """Promedios por usuario/cancha/complejo con una muestra mínima."""
    campos = {
        "usuario": ("encuesta__reserva__cliente_id", "encuesta__reserva__cliente__username"),
        "cancha": ("encuesta__reserva__cancha_id", "encuesta__reserva__cancha__nombre"),
        "complejo": ("encuesta__reserva__cancha__complejo_id", "encuesta__reserva__cancha__complejo__nombre"),
    }
    if agrupacion not in campos or type(minimo) is not int or minimo < 1:
        raise ValueError("Agrupación o muestra mínima inválida.")

    respuestas = RespuestaEncuesta.objects.filter(encuesta__tipo="EXPERIENCIA")
    respuestas = filtrar_periodo(respuestas, "fecha_respuesta", desde, hasta)
    filas = (
        respuestas.values(*campos[agrupacion])
        .annotate(
            cantidad=Count("id"),
            promedio=Avg("calificacion"),
            volverian=Count("id", filter=Q(volveria_reservar=True)),
            malas=Count("id", filter=Q(calificacion__lte=2)),
        )
        .filter(cantidad__gte=minimo)
        .order_by("-promedio", *campos[agrupacion])
    )
    informe = []

    for fila in filas:
        resultado = {campo: fila[campo] for campo in campos[agrupacion]}
        resultado["respuestas"] = fila["cantidad"]
        resultado["promedio"] = round(float(fila["promedio"]), 2) if fila["promedio"] is not None else None
        resultado["porcentaje_volverian"] = calcular_porcentaje(fila["volverian"], fila["cantidad"])
        resultado["porcentaje_malas"] = calcular_porcentaje(fila["malas"], fila["cantidad"])
        informe.append(resultado)
    return informe


def informe_encuestas_por_usuario():
    """Solo encuestas existentes: esta consulta no genera las que falten."""
    filas = Encuesta.objects.values("reserva__cliente_id", "reserva__cliente__username").annotate(
        generadas=Count("id"),
        respondidas=Count("id", filter=Q(respuesta__isnull=False)),
        pendientes=Count("id", filter=Q(respuesta__isnull=True)),
    ).order_by("reserva__cliente_id")
    informe = []

    for fila in filas:
        informe.append({
            "usuario_id": fila["reserva__cliente_id"],
            "usuario": fila["reserva__cliente__username"],
            "generadas": fila["generadas"],
            "respondidas": fila["respondidas"],
            "pendientes": fila["pendientes"],
            "tasa_respuesta": calcular_porcentaje(fila["respondidas"], fila["generadas"]),
        })
    return informe


def informe_ultimas_experiencias():
    """Una respuesta por cliente: la más reciente, no todas sus malas notas."""
    respuestas = RespuestaEncuesta.objects.filter(encuesta__tipo="EXPERIENCIA")
    respuestas = respuestas.select_related("encuesta__reserva__cliente")
    respuestas = respuestas.order_by("encuesta__reserva__cliente_id", "-fecha_respuesta", "-id")
    vistos = set()
    informe = []

    for respuesta in respuestas:
        usuario = respuesta.encuesta.reserva.cliente
        if usuario.pk in vistos:
            continue

        vistos.add(usuario.pk)
        informe.append({
            "usuario": usuario.username,
            "calificacion": respuesta.calificacion,
            "volveria": respuesta.volveria_reservar,
            "aspecto": respuesta.aspecto_mejorar,
            "fecha": respuesta.fecha_respuesta,
        })
    return informe


def informe_actividad_y_opiniones(desde=None, hasta=None):
    """Combina dos agregaciones independientes para no multiplicar las sumas."""
    reservas = consultar_reservas_finalizadas(desde=desde, hasta=hasta)
    actividad = reservas.values("cliente_id").annotate(encuentros=Count("id"), importe=Sum("total"))
    actividad_por_usuario = {fila["cliente_id"]: fila for fila in actividad}

    respuestas = RespuestaEncuesta.objects.filter(encuesta__tipo="EXPERIENCIA")
    respuestas = filtrar_periodo(respuestas, "fecha_respuesta", desde, hasta)
    opiniones = respuestas.values("encuesta__reserva__cliente_id").annotate(respuestas=Count("id"), promedio=Avg("calificacion"))
    opiniones_por_usuario = {fila["encuesta__reserva__cliente_id"]: fila for fila in opiniones}

    informe = []
    for usuario in Usuario.objects.filter(rol="CLIENTE").order_by("username"):
        actividad_usuario = actividad_por_usuario.get(usuario.pk, {})
        opiniones_usuario = opiniones_por_usuario.get(usuario.pk, {})
        promedio = opiniones_usuario.get("promedio")

        informe.append({
            "usuario": usuario.username,
            "encuentros": actividad_usuario.get("encuentros", 0),
            "importe": str(actividad_usuario.get("importe") or Decimal("0.00")),
            "respuestas": opiniones_usuario.get("respuestas", 0),
            "promedio": round(float(promedio), 2) if promedio is not None else None,
        })
    return informe


def informe_evaluaciones_por_regla():
    """Cuenta ejecuciones históricas y personas distintas: son medidas diferentes."""
    filas = EjecucionRegla.objects.values("regla_id", "regla__nombre").annotate(
        evaluaciones=Count("id"),
        cumplidas=Count("id", filter=Q(cumplida=True)),
        usuarios_evaluados=Count("cliente_id", distinct=True),
        usuarios_cumplieron=Count("cliente_id", filter=Q(cumplida=True), distinct=True),
    ).order_by("regla_id")
    informe = []

    for fila in filas:
        informe.append({
            "regla": fila["regla_id"],
            "nombre": fila["regla__nombre"],
            "evaluaciones": fila["evaluaciones"],
            "cumplidas": fila["cumplidas"],
            "usuarios_evaluados": fila["usuarios_evaluados"],
            "usuarios_cumplieron": fila["usuarios_cumplieron"],
            "porcentaje_ejecuciones_cumplidas": calcular_porcentaje(fila["cumplidas"], fila["evaluaciones"]),
        })
    return informe


def informe_ultima_evaluacion_por_usuario_regla():
    """Estado de la última evaluación, sin contar diez actualizaciones como diez usuarios."""
    ejecuciones = EjecucionRegla.objects.select_related("cliente", "regla").order_by(
        "cliente_id", "regla_id", "-fecha_ejecucion", "-id",
    )
    vistos = set()
    informe = []

    for ejecucion in ejecuciones:
        pareja = (ejecucion.cliente_id, ejecucion.regla_id)
        if pareja in vistos:
            continue

        vistos.add(pareja)
        informe.append({
            "usuario": ejecucion.cliente.username,
            "regla": ejecucion.regla_id,
            "cumplida": ejecucion.cumplida,
            "fecha": ejecucion.fecha_ejecucion,
            "beneficio": ejecucion.evaluacion.get("beneficio"),
        })
    return informe


def informe_reglas_y_campanas():
    """Disponibilidad general; no garantiza elegibilidad de cada usuario."""
    from reservas.services.campanas import campanas_con_cupo

    informe = []
    for regla in Regla.objects.all().order_by("codigo"):
        codigos = list(campanas_con_cupo(regla.codigo).values_list("codigo", flat=True))
        informe.append({
            "codigo": regla.codigo,
            "activa": regla.activa,
            "permite_promocion": regla.permite_promocion,
            "campanas_disponibles": codigos,
            "sin_campana": regla.permite_promocion and not codigos,
        })
    return informe


def informe_comparar_periodos(desde_anterior, hasta_anterior, desde_actual, hasta_actual):
    """Variación de encuentros y gasto entre dos ventanas elegidas explícitamente."""
    anteriores = consultar_reservas_finalizadas(desde=desde_anterior, hasta=hasta_anterior)
    actuales = consultar_reservas_finalizadas(desde=desde_actual, hasta=hasta_actual)
    resumen_anterior = calcular_metricas_economicas(anteriores)
    resumen_actual = calcular_metricas_economicas(actuales)

    cantidad_anterior = resumen_anterior["encuentros"]
    cantidad_actual = resumen_actual["encuentros"]
    variacion = None

    if cantidad_anterior:
        variacion = calcular_porcentaje(cantidad_actual - cantidad_anterior, cantidad_anterior)

    return {
        "anterior": resumen_anterior,
        "actual": resumen_actual,
        "diferencia_encuentros": cantidad_actual - cantidad_anterior,
        "variacion_porcentual_encuentros": variacion,
    }


# ---------------------------------------------------------------------------
# 6. PROPUESTAS DE MÉTRICAS: estas definiciones NO modifican el catálogo real.
#    Para instalarlas hay que añadir cada definición a METRICAS, su opción a
#    METRICAS_ADMIN, calcularla en el servicio adecuado y extraerla en el motor.
#    La evidencia debe corresponder al dato: reservas, experiencias o cancelaciones.
# ---------------------------------------------------------------------------

METRICAS_DE_EJEMPLO = {
    "gasto_total": ("Dinero total gastado", "numero", 0, None, "reservas"),
    "horas_jugadas": ("Horas jugadas", "numero", 0, None, "reservas"),
    "ticket_promedio": ("Importe promedio por reserva", "numero", 0, None, "reservas"),
    "duracion_promedio_minutos": ("Duración promedio en minutos", "numero", 0, None, "reservas"),
    "deportes_distintos": ("Deportes distintos practicados", "entero", 0, None, "reservas"),
    "complejos_distintos": ("Complejos distintos visitados", "entero", 0, None, "reservas"),
    "dias_activos": ("Días con encuentros", "entero", 0, None, "reservas"),
    "semanas_activas": ("Semanas con encuentros", "entero", 0, None, "reservas"),
    "racha_maxima_dias": ("Racha máxima de días jugando", "entero", 0, None, "reservas"),
    "porcentaje_futbol": ("Encuentros de fútbol (%)", "numero", 0, 100, "reservas"),
    "porcentaje_malas": ("Experiencias con nota 1 o 2 (%)", "numero", 0, 100, "experiencias"),
    "precio_y_descuento": ("Cancelaciones por precio que pedían descuento", "entero", 0, None, "cancelaciones"),
    "porcentaje_precio_y_descuento": ("Precio y descuento conjuntamente (%)", "numero", 0, 100, "cancelaciones"),
}


def extraer_metricas_nuevas(resumen):
    """Ejemplo de conexión: estadísticas estructuradas -> diccionario del evaluador."""
    economia = resumen["economia"]
    preferencias = resumen["preferencias"]
    frecuencia = resumen["frecuencia"]
    experiencias = resumen["experiencias"]
    cancelaciones = resumen["cancelaciones_encuestas"]

    return {
        "gasto_total": economia["gasto_total"],
        "horas_jugadas": economia["horas_jugadas"],
        "ticket_promedio": economia["ticket_promedio"],
        "duracion_promedio_minutos": economia["duracion_promedio_minutos"],
        "deportes_distintos": preferencias["deportes_distintos"],
        "complejos_distintos": preferencias["complejos_distintos"],
        "dias_activos": frecuencia["dias_activos"],
        "semanas_activas": frecuencia["semanas_activas"],
        "racha_maxima_dias": frecuencia["racha_maxima_dias"],
        "porcentaje_futbol": preferencias["porcentaje_futbol"],
        "porcentaje_malas": experiencias["porcentaje_malas"],
        "precio_y_descuento": cancelaciones["precio_y_descuento"],
        "porcentaje_precio_y_descuento": cancelaciones["porcentaje_precio_y_descuento"],
    }


def evaluar_condiciones_numericas_de_ejemplo(metricas, condiciones):
    """Evaluador didáctico de métricas numéricas; no crea reglas ni beneficios.

    condiciones = [
        {"metrica": "gasto_total", "operador": "GTE", "valor": "100"},
        {"metrica": "horas_jugadas", "operador": "GTE", "valor": "5"},
    ]

    El motor real conserva validación de catálogo, evidencia y campañas.
    """
    from operator import eq, ge, le

    operaciones = {"EQ": eq, "GTE": ge, "LTE": le}
    resultados = []

    for condicion in condiciones:
        nombre = condicion["metrica"]
        operador = condicion["operador"]
        if nombre not in METRICAS_DE_EJEMPLO or operador not in operaciones:
            raise ValueError("Métrica u operador no admitido en este ejemplo.")

        esperado = Decimal(str(condicion["valor"]))
        _, tipo, minimo, maximo, _ = METRICAS_DE_EJEMPLO[nombre]
        if not esperado.is_finite() or esperado < minimo or (maximo is not None and esperado > maximo):
            raise ValueError("Valor esperado fuera del rango de la métrica.")
        if tipo == "entero" and esperado != esperado.to_integral_value():
            raise ValueError("Esta métrica necesita un entero.")

        actual = metricas.get(nombre)
        cumplida = False
        if actual is not None:
            numero_actual = Decimal(str(actual))
            if numero_actual.is_finite():
                cumplida = operaciones[operador](numero_actual, esperado)

        resultados.append({
            "metrica": nombre,
            "actual": actual,
            "operador": operador,
            "esperado": str(esperado),
            "cumplida": cumplida,
        })

    return {"cumplida": bool(resultados) and all(fila["cumplida"] for fila in resultados), "condiciones": resultados}


# Ejemplos de condiciones futuras. Son datos de práctica, no reglas instaladas.
CONDICIONES_DE_EJEMPLO = {
    "gasto_frecuente": [
        {"metrica": "gasto_total", "operador": "GTE", "valor": "100"},
        {"metrica": "horas_jugadas", "operador": "GTE", "valor": "5"},
    ],
    "variedad_deportiva": [
        {"metrica": "deportes_distintos", "operador": "GTE", "valor": "3"},
    ],
    "participacion_constante": [
        {"metrica": "semanas_activas", "operador": "GTE", "valor": "4"},
        {"metrica": "dias_activos", "operador": "GTE", "valor": "8"},
    ],
    "precio_y_descuento_recurrentes": [
        {"metrica": "precio_y_descuento", "operador": "GTE", "valor": "3"},
        {"metrica": "porcentaje_precio_y_descuento", "operador": "GTE", "valor": "60"},
    ],
}


# ---------------------------------------------------------------------------
# 7. EXPORTACIÓN PURA. Devuelve texto CSV; no guarda un archivo ni crea una vista.
# ---------------------------------------------------------------------------

def generar_csv(filas, columnas):
    """columnas = [(clave_del_diccionario, encabezado), ...]."""
    salida = StringIO(newline="")
    escritor = csv.writer(salida)
    escritor.writerow([titulo for _, titulo in columnas])

    for fila in filas:
        valores = []
        for clave, _ in columnas:
            valor = fila.get(clave)
            texto = "" if valor is None else str(valor)
            if texto.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
                texto = "'" + texto
            valores.append(texto)
        escritor.writerow(valores)

    return salida.getvalue()


# Ejemplo de uso MANUAL (no se ejecuta):
# filas = informe_por_campana()
# texto_csv = generar_csv(filas, [
#     ("codigo_campana", "Campaña"),
#     ("usuarios_asignados", "Usuarios beneficiados"),
#     ("usuarios_utilizaron", "Usuarios que usaron"),
#     ("porcentaje_usuarios", "Uso (%)"),
# ])
