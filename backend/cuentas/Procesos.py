# # GUÍA DE PRÁCTICA: RESERVAS, ESTADÍSTICAS, REGLAS E INFORMES
# # Todo este archivo está comentado. Importarlo no consulta ni modifica la base.
# # Para practicar: copia un bloque, quita UN nivel de comentario y adáptalo.
# # Los comentarios explicativos tienen dos signos # para conservarlos al copiar.
# # No se conecta automáticamente con views.py, urls.py, Admin ni las migraciones.
# # Los ejercicios de escritura están identificados; probarlos en una BD de pruebas.
# # El gasto_total y las horas_jugadas de los ejemplos NO están implementados en el core.
# # Los códigos de reglas/campañas de los ejemplos son ficticios.
# #
# # ÍNDICE (buscar el código con Ctrl+F)
# # A. CONCEPTOS Y CONSULTAS: A01-A05
# # B. INFORMES DE PROMOCIONES: B01-B12
# # C. INFORMES DE RESERVAS Y USUARIOS: C01-C10
# # D. ENCUESTAS Y SATISFACCIÓN: D01-D07
# # E. ESTADÍSTICAS Y PREFERENCIAS: E01-E04
# # F. REGLAS, CONDICIONES Y MÉTRICAS: F01-F07
# # G. API, FECHAS, PERMISOS Y CSV: G01-G05
# # H. PRUEBAS Y SIMULACROS: H01-H03
# #
# # A01. ELEGIR LA TABLA INICIAL
# # "Quién recibió/usó descuentos" -> AsignacionPromocion.
# # "Cuántas reservas/horas/importes" -> Reserva.
# # "Cuántas cancelaciones ocurrieron" -> HistorialReserva, evento CANCELACION.
# # "Por qué canceló / cómo calificó" -> RespuestaEncuesta.
# # "Preguntas pendientes" -> Encuesta, respuesta__isnull=True.
# # "Qué reglas cumple" -> servicios del motor; el historial -> EjecucionRegla.
# # "Qué campañas existen, incluso sin asignaciones" -> Promocion.
# #
# # RELACIONES QUE DEBES RECORDAR
# # Reserva.cliente -> cuentas.Usuario; Reserva.cancha -> complejos.Cancha.
# # Reserva.cancha.complejo -> complejos.Complejo.
# # Encuesta.reserva -> Reserva; RespuestaEncuesta.encuesta -> Encuesta (uno a uno).
# # AsignacionPromocion.cliente -> Usuario; .promocion -> Promocion.
# # AsignacionPromocion.reserva_utilizada -> Reserva (opcional hasta el uso).
# # AsignacionPromocion.regla_origen -> Regla (copia estable de su origen).
# # CondicionRegla.regla_id contiene el ID numérico de Regla.
# # Recomendacion.regla_id y Promocion.regla_objetivo_id contienen su CÓDIGO.
# #
# # A02. FILTRAR, SELECCIONAR Y ORDENAR. Solo lectura.
# def ejemplo_consultas(usuario):
#     from reservas.models import Reserva
#     from django.db.models import Q
#     propias = Reserva.objects.filter(cliente=usuario)
#     confirmadas = propias.filter(estado="CONFIRMADA")
#     distintas = propias.exclude(estado="CANCELADA")
#     # La consulta comienza en Reserva: el doble __ recorre sus relaciones.
#     futbol = propias.filter(cancha__deporte="FUTBOL")
#     alternativas = propias.filter(Q(cancha__deporte="FUTBOL") | Q(cancha__deporte="TENIS"))
#     return {
#         "confirmadas": confirmadas.count(),
#         "no_canceladas": distintas.count(),
#         "futbol": futbol.count(),
#         "alternativas": alternativas.count(),
#         "ultimas": list(propias.values("id", "cancha__nombre", "estado").order_by("-inicio", "-id")[:5]),
#     }
#
# # A03. CONTAR PERSONAS, NO ASIGNACIONES
# def ejemplo_distinct():
#     from reservas.models import AsignacionPromocion
#     asignaciones = AsignacionPromocion.objects.all()
#     return {
#         "asignaciones": asignaciones.count(),
#         "usuarios": asignaciones.order_by().values("cliente_id").distinct().count(),
#     }
# # order_by() vacío elimina ordenaciones que pueden interferir en un DISTINCT.
# # Ejemplo: cliente IDs 5,5,8 -> tres asignaciones, dos personas.
#
# # A04. AGRUPAR VS RESUMIR
# def ejemplo_agrupar_y_resumir():
#     from django.db.models import Count, Sum
#     from reservas.models import Reserva
#     por_estado = Reserva.objects.values("estado").annotate(cantidad=Count("id")).order_by("estado")
#     resumen = Reserva.objects.aggregate(cantidad=Count("id"), importe=Sum("total"))
#     return {"por_estado": list(por_estado), "resumen": resumen}
# # values + annotate -> un resultado por grupo.
# # aggregate -> un resultado general. Sum/Avg pueden devolver None sin datos.
# # No usar Sum(distinct=True) para corregir joins duplicados: elimina importes
# # iguales aunque pertenezcan a reservas distintas. Agregar cada tabla por separado.
#
# # A05. CONVENCIÓN DE FECHAS PARA ESTOS INFORMES
# # Los argumentos desde/hasta son datetime CON zona horaria.
# # Usamos desde <= fecha < hasta. Para incluir todo diciembre:
# # desde = 1 de diciembre 00:00; hasta = 1 de enero 00:00, en zona local.
# # No utilizar "31 diciembre 00:00" como fin de todo el día.
# # Fechas diferentes: inicio/fin de reserva; fecha del evento de cancelación;
# # fecha_respuesta; fecha_asignacion; fecha_uso; fecha_inicio/fin de campaña.
# # La pantalla de estadísticas del core usa su propia ventana inclusiva hasta ahora.
#
# # B01. USUARIOS QUE RECIBIERON BENEFICIOS Y CUÁNTOS LOS USARON
# def informe_beneficiados(desde=None, hasta=None):
#     from reservas.models import AsignacionPromocion
#     qs = AsignacionPromocion.objects.all()
#     if desde is not None:
#         qs = qs.filter(fecha_asignacion__gte=desde)
#     if hasta is not None:
#         qs = qs.filter(fecha_asignacion__lt=hasta)
#     recibieron = qs.order_by().values("cliente_id").distinct().count()
#     usaron = qs.filter(estado="UTILIZADA").order_by().values("cliente_id").distinct().count()
#     return {"usuarios_beneficiados": recibieron, "usuarios_que_usaron": usaron,
#             "porcentaje_usuarios": round(usaron / recibieron * 100, 2) if recibieron else 0}
# # Cohorte por fecha_asignacion: de los que recibieron EN ese período,
# # cuántos usaron esas asignaciones, incluso después. Incluye entregas revocadas
# # en el denominador porque sí se entregaron. No confundir con uso EN el período.
# # Ejemplo: tres beneficiados, dos usuarios usaron -> 66.67%.
#
# # B02. TASA DE USO DE ASIGNACIONES (NO DE PERSONAS)
# def informe_tasa_asignaciones():
#     from reservas.models import AsignacionPromocion
#     qs = AsignacionPromocion.objects.all()
#     total = qs.count()
#     usadas = qs.filter(estado="UTILIZADA").count()
#     return {"entregadas": total, "utilizadas": usadas,
#             "porcentaje": round(usadas / total * 100, 2) if total else 0}
# # Una persona puede tener cinco entregas y usar una. No es la misma tasa de B01.
#
# # B03. CAMPAÑAS RECIBIDAS Y UTILIZADAS POR CADA USUARIO (DETALLE)
# def informe_detalle_por_usuario():
#     from reservas.models import AsignacionPromocion
#     usuarios = {}
#     qs = AsignacionPromocion.objects.select_related("cliente", "promocion").order_by("cliente_id", "id")
#     for asignacion in qs:
#         fila = usuarios.setdefault(asignacion.cliente_id, {
#             "usuario_id": asignacion.cliente_id, "usuario": asignacion.cliente.username,
#             "recibidas": [], "utilizadas": [],
#         })
#         detalle = {"asignacion_id": asignacion.pk, "campana": asignacion.promocion.codigo,
#                    "estado": asignacion.estado, "fecha_asignacion": asignacion.fecha_asignacion}
#         fila["recibidas"].append(detalle)
#         if asignacion.estado == "UTILIZADA":
#             fila["utilizadas"].append({"campana": asignacion.promocion.codigo,
#                 "reserva_id": asignacion.reserva_utilizada_id, "fecha_uso": asignacion.fecha_uso,
#                 "descuento": str(asignacion.descuento_aplicado)})
#     for fila in usuarios.values():
#         fila["porcentaje_asignaciones_usadas"] = round(len(fila["utilizadas"]) / len(fila["recibidas"]) * 100, 2)
#     return list(usuarios.values())
# # Solo incluye usuarios que recibieron alguna promoción. No muestra contraseñas.
#
# # B04. INFORME POR CAMPAÑA, INCLUYENDO CAMPAÑAS SIN ENTREGAS
# def informe_por_campana():
#     from django.db.models import Count, Q, Sum
#     from reservas.models import Promocion
#     qs = Promocion.objects.annotate(
#         entregadas=Count("asignaciones"),
#         usuarios=Count("asignaciones__cliente_id", distinct=True),
#         utilizadas=Count("asignaciones", filter=Q(asignaciones__estado="UTILIZADA")),
#         usuarios_que_usaron=Count("asignaciones__cliente_id", filter=Q(asignaciones__estado="UTILIZADA"), distinct=True),
#         ahorro=Sum("asignaciones__descuento_aplicado", filter=Q(asignaciones__estado="UTILIZADA")),
#     ).order_by("codigo")
#     return [{"codigo": p.codigo, "entregadas": p.entregadas, "usuarios": p.usuarios,
#         "utilizadas": p.utilizadas, "usuarios_que_usaron": p.usuarios_que_usaron,
#         "porcentaje_uso": round(p.utilizadas / p.entregadas * 100, 2) if p.entregadas else 0,
#         "descuento_total": str(p.ahorro or 0)} for p in qs]
# # Se comienza desde Promocion para no excluir campañas sin asignaciones.
#
# # B05. USUARIOS CON PROMOCIONES, PERO SIN NINGUNA UTILIZADA
# def usuarios_sin_uso():
#     from django.db.models import Count, Q
#     from cuentas.models import Usuario
#     return list(Usuario.objects.annotate(
#         recibidas=Count("promociones_asignadas"),
#         usadas=Count("promociones_asignadas", filter=Q(promociones_asignadas__estado="UTILIZADA")),
#     ).filter(recibidas__gt=0, usadas=0).values("id", "username", "recibidas").order_by("username"))
#
# # B06. BENEFICIOS DISPONIBLES REALES DE UN CLIENTE
# def beneficios_disponibles(usuario):
#     from django.utils import timezone
#     from reservas.models import AsignacionPromocion
#     ahora = timezone.now()
#     # El helper exige una regla. Aquí se comprueba el cupo de cada campaña
#     # para incluir también asignaciones históricas sin regla, si las hubiera.
#     filas = []
#     qs = AsignacionPromocion.objects.filter(cliente=usuario, estado="DISPONIBLE",
#         promocion__activa=True, promocion__fecha_inicio__lte=ahora,
#         promocion__fecha_fin__gt=ahora).select_related("promocion")
#     for a in qs:
#         usos = a.promocion.asignaciones.filter(estado="UTILIZADA").count()
#         if a.promocion.limite_usos is None or usos < a.promocion.limite_usos:
#             filas.append({"id": a.pk, "codigo": a.promocion.codigo, "vence": a.promocion.fecha_fin})
#     return filas
# # Para grandes volúmenes agrupar usos por campaña en una sola consulta,
# # como hace MisPromocionesView. "DISPONIBLE" por sí solo no prueba vigencia/cupo.
#
# # B07. ENTREGAS VENCIDAS SIN UTILIZAR
# def promociones_vencidas_sin_uso():
#     from django.utils import timezone
#     from reservas.models import AsignacionPromocion
#     return list(AsignacionPromocion.objects.filter(estado="DISPONIBLE",
#         promocion__fecha_fin__lte=timezone.now()).values(
#             "id", "cliente__username", "promocion__codigo", "promocion__fecha_fin").order_by("promocion__fecha_fin"))
# # VENCIDA no es un estado almacenado: se deduce de la fecha de campaña.
#
# # B08. RANKING DE USUARIOS POR DESCUENTO UTILIZADO
# def ranking_ahorro(limite=10):
#     from django.db.models import Sum, Count
#     from reservas.models import AsignacionPromocion
#     return list(AsignacionPromocion.objects.filter(estado="UTILIZADA").values("cliente_id", "cliente__username")
#         .annotate(ahorro=Sum("descuento_aplicado"), usos=Count("id"))
#         .order_by("-ahorro", "cliente_id")[:limite])
#
# # B09. USOS OCURRIDOS DURANTE UN PERÍODO
# def promociones_usadas_en_periodo(desde, hasta):
#     from django.db.models import Count, Sum
#     from reservas.models import AsignacionPromocion
#     qs = AsignacionPromocion.objects.filter(estado="UTILIZADA", fecha_uso__gte=desde, fecha_uso__lt=hasta)
#     return qs.aggregate(usos=Count("id"), usuarios=Count("cliente_id", distinct=True), ahorro=Sum("descuento_aplicado"))
# # A diferencia de B01, filtra por fecha_uso, no por fecha_asignacion.
#
# # B10. EVOLUCIÓN MENSUAL DEL USO
# def usos_por_mes():
#     from django.db.models import Count, Sum
#     from django.db.models.functions import TruncMonth
#     from zoneinfo import ZoneInfo
#     from reservas.models import AsignacionPromocion
#     return list(AsignacionPromocion.objects.filter(estado="UTILIZADA")
#         .annotate(mes=TruncMonth("fecha_uso", tzinfo=ZoneInfo("America/Guayaquil")))
#         .values("mes").annotate(usos=Count("id"), usuarios=Count("cliente_id", distinct=True),
#             descuento=Sum("descuento_aplicado")).order_by("mes"))
#
# # B11. CUPOS RESTANTES Y CAMPAÑAS MÁS UTILIZADAS
# def ranking_campanas():
#     from django.db.models import Count, Q
#     from reservas.models import Promocion
#     qs = Promocion.objects.annotate(usos=Count("asignaciones", filter=Q(asignaciones__estado="UTILIZADA"))).order_by("-usos", "id")
#     return [{"codigo": p.codigo, "usos": p.usos,
#              "cupo_restante": max(p.limite_usos-p.usos, 0) if p.limite_usos is not None else None} for p in qs]
# # None significa sin límite, no cero cupos. Asignar no consume cupo: utilizar sí.
#
# # B12. BENEFICIOS ENTREGADOS/UTILIZADOS POR REGLA DE ORIGEN
# def beneficios_por_regla():
#     from django.db.models import Count, Q
#     from reservas.models import AsignacionPromocion
#     return list(AsignacionPromocion.objects.values("regla_origen_id", "regla_origen__nombre").annotate(
#         entregadas=Count("id"), usuarios=Count("cliente_id", distinct=True),
#         utilizadas=Count("id", filter=Q(estado="UTILIZADA"))).order_by("regla_origen_id"))
# # Puede existir el grupo None para datos históricos sin regla de origen.
#
# # C01. RESUMEN DE RESERVAS POR ESTADO
# def reservas_por_estado(desde, hasta):
#     from django.db.models import Count
#     from reservas.models import Reserva
#     return list(Reserva.objects.filter(inicio__gte=desde, inicio__lt=hasta)
#         .values("estado").annotate(cantidad=Count("id")).order_by("estado"))
# # CONFIRMADA incluye futuras, en curso y terminadas. No existe estado FINALIZADA.
#
# # C02. FINALIZADAS, EN CURSO Y FUTURAS
# def resumen_temporal():
#     from django.db.models import Count, Q
#     from django.utils import timezone
#     from reservas.models import Reserva
#     ahora = timezone.now()
#     return Reserva.objects.filter(estado="CONFIRMADA").aggregate(
#         finalizadas=Count("id", filter=Q(fin__lte=ahora)),
#         en_curso=Count("id", filter=Q(inicio__lte=ahora, fin__gt=ahora)),
#         futuras=Count("id", filter=Q(inicio__gt=ahora)))
#
# # C03. RANKING DE USUARIOS POR ACTIVIDAD E IMPORTE FINAL REGISTRADO
# def ranking_reservas(desde, hasta):
#     from django.db.models import Count, Sum
#     from django.utils import timezone
#     from reservas.models import Reserva
#     return list(Reserva.objects.filter(estado="CONFIRMADA", fin__gte=desde, fin__lt=hasta,
#         fin__lte=timezone.now()).values("cliente_id", "cliente__username")
#         .annotate(encuentros=Count("id"), importe=Sum("total")).order_by("-encuentros", "cliente_id"))
# # Importe registrado NO demuestra pago efectivo: no existe un módulo de pagos.
#
# # C04. AGRUPACIÓN SEGURA POR DEPORTE, CANCHA O COMPLEJO
# def reservas_por_instalacion(agrupacion, desde, hasta):
#     from django.db.models import Count, Sum
#     from django.utils import timezone
#     from reservas.models import Reserva
#     permitidas = {"deporte": ("cancha__deporte",),
#         "cancha": ("cancha_id", "cancha__nombre"),
#         "complejo": ("cancha__complejo_id", "cancha__complejo__nombre")}
#     if agrupacion not in permitidas:
#         raise ValueError("Agrupación no permitida")
#     return list(Reserva.objects.filter(estado="CONFIRMADA", fin__gte=desde, fin__lt=hasta,
#         fin__lte=timezone.now()).values(*permitidas[agrupacion])
#         .annotate(cantidad=Count("id"), importe=Sum("total")).order_by("-cantidad", *permitidas[agrupacion]))
# # Agrupar por ID además de nombre impide unir instalaciones homónimas.
#
# # C05. CLIENTES SIN RESERVAS, INCLUYENDO LOS QUE TIENEN CERO
# def clientes_sin_reservas():
#     from django.db.models import Exists, OuterRef
#     from cuentas.models import Usuario
#     from reservas.models import Reserva
#     subconsulta = Reserva.objects.filter(cliente_id=OuterRef("pk"))
#     return list(Usuario.objects.filter(rol="CLIENTE").annotate(tiene_reservas=Exists(subconsulta))
#         .filter(tiene_reservas=False).values("id", "username").order_by("username"))
#
# # C06. CANCELACIONES OCURRIDAS EN UN PERÍODO Y SUS ACTORES
# def cancelaciones_del_periodo(desde, hasta):
#     from reservas.models import HistorialReserva
#     return list(HistorialReserva.objects.filter(evento="CANCELACION", fecha__gte=desde, fecha__lt=hasta)
#         .values("reserva_id", "reserva__cliente__username", "actor__username", "fecha", "motivo").order_by("-fecha", "-id"))
# # El propietario es reserva.cliente. Quien cancela es actor: pueden ser distintos.
#
# # C07. TASA DE CANCELACIÓN DE UNA COHORTE DE RESERVAS
# def tasa_cancelacion(desde, hasta):
#     from reservas.models import Reserva
#     qs = Reserva.objects.filter(inicio__gte=desde, inicio__lt=hasta)
#     total = qs.count()
#     canceladas = qs.filter(estado="CANCELADA").count()
#     return {"reservas_programadas": total, "canceladas": canceladas,
#             "porcentaje": round(canceladas / total * 100, 2) if total else 0}
# # Cohorte por inicio programado. No dividir eventos cancelados EN diciembre
# # entre reservas creadas o programadas en otro período: serían conjuntos distintos.
#
# # C08. HORAS E IMPORTE POR USUARIO SIN JOINS QUE DUPLIQUEN SUMAS
# def horas_e_importes(desde, hasta):
#     from decimal import Decimal
#     from django.utils import timezone
#     from reservas.models import Reserva
#     filas = {}
#     qs = Reserva.objects.filter(estado="CONFIRMADA", fin__gte=desde, fin__lt=hasta,
#         fin__lte=timezone.now()).select_related("cliente")
#     for r in qs:
#         fila = filas.setdefault(r.cliente_id, {"usuario": r.cliente.username, "horas": Decimal("0"), "importe": Decimal("0")})
#         fila["horas"] += Decimal(str((r.fin-r.inicio).total_seconds())) / Decimal("3600")
#         fila["importe"] += r.total
#     return [{"usuario": f["usuario"], "horas": str(f["horas"]), "importe": str(f["importe"])} for f in filas.values()]
#
# # C09. COMPARAR DOS PERÍODOS
# def comparar_periodos(desde_a, hasta_a, desde_b, hasta_b):
#     from django.utils import timezone
#     from reservas.models import Reserva
#     base = Reserva.objects.filter(estado="CONFIRMADA", fin__lte=timezone.now())
#     anterior = base.filter(fin__gte=desde_a, fin__lt=hasta_a).count()
#     actual = base.filter(fin__gte=desde_b, fin__lt=hasta_b).count()
#     return {"anterior": anterior, "actual": actual, "diferencia": actual-anterior,
#             "variacion_porcentual": round((actual-anterior)/anterior*100, 2) if anterior else None}
# # Base anterior cero -> variación relativa no definida; no afirmar crecimiento 0%.
#
# # C10. DETALLE DEL PRECIO ORIGINAL, DESCUENTO Y TOTAL FINAL
# def detalle_economico(reserva_id):
#     from decimal import Decimal
#     from django.db.models import Sum
#     from reservas.models import Reserva, DetallePrecio, AsignacionPromocion
#     reserva = Reserva.objects.get(pk=reserva_id)
#     original = DetallePrecio.objects.filter(reserva=reserva).aggregate(total=Sum("subtotal"))["total"]
#     descuento = AsignacionPromocion.objects.filter(reserva_utilizada=reserva, estado="UTILIZADA").aggregate(total=Sum("descuento_aplicado"))["total"] or Decimal("0")
#     return {"subtotal_original": str(original) if original is not None else None,
#             "descuento": str(descuento), "total_final": str(reserva.total)}
# # No sumar detalles de precio y beneficios en el mismo JOIN sin controlar duplicados.
#
# # D01. ENCUESTAS GENERADAS: RESPONDIDAS Y PENDIENTES POR TIPO
# def estado_encuestas():
#     from django.db.models import Count, Q
#     from reservas.models import Encuesta
#     return list(Encuesta.objects.values("tipo").annotate(
#         total=Count("id"), respondidas=Count("id", filter=Q(respuesta__isnull=False)),
#         pendientes=Count("id", filter=Q(respuesta__isnull=True))).order_by("tipo"))
# # Consultar tablas no genera encuestas faltantes. El servicio de pendientes sí
# # crea las de experiencia de reservas finalizadas; aclarar qué universo se informa.
#
# # D02. TASA DE RESPUESTA DE ENCUESTAS GENERADAS EN UN PERÍODO
# def tasa_respuesta(desde, hasta):
#     from reservas.models import Encuesta
#     qs = Encuesta.objects.filter(fecha_creacion__gte=desde, fecha_creacion__lt=hasta)
#     total = qs.count()
#     respondidas = qs.filter(respuesta__isnull=False).count()
#     return {"generadas": total, "respondidas": respondidas,
#             "porcentaje": round(respondidas/total*100, 2) if total else 0}
# # Cuenta respuestas actuales a esas encuestas, incluso si contestaron después.
# # Para medir "contestadas antes de hasta", agregar respuesta__fecha_respuesta__lt=hasta.
#
# # D03. MOTIVOS DE CANCELACIÓN CON PORCENTAJES
# def motivos_cancelacion(desde, hasta):
#     from django.db.models import Count
#     from reservas.models import RespuestaEncuesta
#     qs = RespuestaEncuesta.objects.filter(encuesta__tipo="CANCELACION", fecha_respuesta__gte=desde, fecha_respuesta__lt=hasta)
#     total = qs.count()
#     filas = list(qs.values("motivo_cancelacion").annotate(cantidad=Count("id")).order_by("-cantidad", "motivo_cancelacion"))
#     for fila in filas:
#         fila["porcentaje"] = round(fila["cantidad"]/total*100, 2) if total else 0
#     return filas
# # El denominador son encuestas de cancelación RESPONDIDAS, no todas las reservas.
#
# # D04. COMBINACIONES DE MOTIVO Y SOLUCIÓN, NO SOLO LA ÚLTIMA
# def patrones_cancelacion(desde, hasta):
#     from django.db.models import Count
#     from reservas.models import RespuestaEncuesta
#     return list(RespuestaEncuesta.objects.filter(encuesta__tipo="CANCELACION",
#         fecha_respuesta__gte=desde, fecha_respuesta__lt=hasta)
#         .values("motivo_cancelacion", "hubiera_evitado").annotate(cantidad=Count("id"))
#         .order_by("-cantidad", "motivo_cancelacion", "hubiera_evitado"))
# # PRECIO + DESCUENTO es una combinación; contar PRECIO solo no demuestra esa solución.
#
# # D05. SATISFACCIÓN POR CANCHA O COMPLEJO, CON MUESTRA MÍNIMA
# def satisfaccion_por_instalacion(desde, hasta, agrupacion="complejo", minimo=3):
#     from django.db.models import Avg, Count, Q
#     from reservas.models import RespuestaEncuesta
#     campos = {"complejo": ("encuesta__reserva__cancha__complejo_id", "encuesta__reserva__cancha__complejo__nombre"),
#               "cancha": ("encuesta__reserva__cancha_id", "encuesta__reserva__cancha__nombre")}
#     if agrupacion not in campos or minimo < 1:
#         raise ValueError("Agrupación o muestra mínima inválida")
#     return list(RespuestaEncuesta.objects.filter(encuesta__tipo="EXPERIENCIA",
#         fecha_respuesta__gte=desde, fecha_respuesta__lt=hasta).values(*campos[agrupacion])
#         .annotate(respuestas=Count("id"), promedio=Avg("calificacion"),
#             volverian=Count("id", filter=Q(volveria_reservar=True)))
#         .filter(respuestas__gte=minimo).order_by("-promedio", *campos[agrupacion]))
# # El promedio sin respuestas es None; no convertirlo en una mala nota cero.
#
# # D06. EXPERIENCIAS MALAS Y USUARIOS QUE LAS REPORTARON
# def malas_experiencias(desde, hasta):
#     from reservas.models import RespuestaEncuesta
#     return list(RespuestaEncuesta.objects.filter(encuesta__tipo="EXPERIENCIA", calificacion__lte=2,
#         fecha_respuesta__gte=desde, fecha_respuesta__lt=hasta).values(
#             "id", "encuesta__reserva__cliente__username", "calificacion", "aspecto_mejorar", "comentario").order_by("-fecha_respuesta", "-id"))
# # Son respuestas individuales, no necesariamente la última de cada usuario.
#
# # D07. ÚLTIMA RESPUESTA DE UN CLIENTE
# def ultima_experiencia(usuario):
#     from reservas.models import RespuestaEncuesta
#     return (RespuestaEncuesta.objects.filter(encuesta__reserva__cliente=usuario, encuesta__tipo="EXPERIENCIA")
#         .order_by("-fecha_respuesta", "-id").values("calificacion", "volveria_reservar", "aspecto_mejorar").first())
# # Devuelve None cuando el cliente no tiene experiencias respondidas.
#
# # E01. REUTILIZAR LAS ESTADÍSTICAS YA EXISTENTES
# def estadisticas_personales(usuario, dias=90):
#     from reservas.services.historial_estadisticas import obtener_estadisticas_historial
#     from reservas.services.estadisticas import obtener_estadisticas_encuestas
#     return {"historial": obtener_estadisticas_historial(usuario, dias),
#             "encuestas": obtener_estadisticas_encuestas(usuario, dias)}
# # No duplicar cálculos si la función del core ya responde el enunciado.
#
# # E02. HORARIO FAVORITO: EJEMPLO DE AGRUPACIÓN EN PYTHON
# def horario_favorito(usuario, desde, hasta):
#     from collections import Counter
#     from zoneinfo import ZoneInfo
#     from django.utils import timezone
#     from reservas.models import Reserva
#     conteo = Counter()
#     for r in Reserva.objects.filter(cliente=usuario, estado="CONFIRMADA", fin__gte=desde,
#         fin__lt=hasta, fin__lte=timezone.now()):
#         hora = timezone.localtime(r.inicio, ZoneInfo("America/Guayaquil")).hour
#         conteo["MANANA" if hora < 12 else "TARDE" if hora < 18 else "NOCHE"] += 1
#     if not conteo:
#         return None
#     franja, cantidad = sorted(conteo.items(), key=lambda item: (-item[1], item[0]))[0]
#     return {"franja": franja, "cantidad": cantidad}
#
# # E03. FAVORITOS POR DEPORTE Y COMPLEJO
# def preferencias(usuario, dias=90):
#     from reservas.services.historial_estadisticas import obtener_estadisticas_historial
#     datos = obtener_estadisticas_historial(usuario, dias)
#     return {"deporte": datos["deporte_favorito"], "complejo": datos["complejo_favorito"]}
# # Cuenta reservas, no horas. Empates: código alfabético y menor ID de complejo.
# # Una sola reserva puede definir un favorito; las reglas deben exigir muestra.
#
# # E04. TODOS LOS CLIENTES CON SUS TOTALES, INCLUSO CON CERO
# def resumen_clientes():
#     from django.db.models import Count, Sum, Q
#     from django.utils import timezone
#     from cuentas.models import Usuario
#     filtro = Q(reservas__estado="CONFIRMADA", reservas__fin__lte=timezone.now())
#     qs = Usuario.objects.filter(rol="CLIENTE").annotate(
#         finalizadas=Count("reservas", filter=filtro), importe=Sum("reservas__total", filter=filtro))
#     return [{"usuario": u.username, "finalizadas": u.finalizadas, "importe": str(u.importe or 0)} for u in qs.order_by("username")]
# # No añadir otro JOIN multivaluado (p.ej. promociones) a estas sumas sin separar consultas.
#
# # F01. EVALUAR SIN GUARDAR / ACTUALIZAR GUARDANDO (DIFERENCIA)
# def evaluar_sin_guardar(usuario):
#     from reservas.services.motor_reglas import generar_recomendaciones
#     return generar_recomendaciones(usuario)
#
# def actualizar_guardando(usuario):
#     # ESCRITURA SI SE COPIA Y LLAMA: registra evaluaciones/recomendaciones/beneficios.
#     from reservas.services.asignacion_promociones import asignar_promociones_personalizadas
#     return asignar_promociones_personalizadas(usuario)
# # Se evalúan todas las reglas activas con su período. ALL/AND, no solo la primera.
#
# # F02. PRESETS DE CONDICIONES PARA CONFIGURAR REGLAS
# # No crean nada: son datos de ejemplo. Copiar solo el preset que se quiera practicar.
# PRESETS_REGLAS = {
#     "fidelidad": [
#         {"metrica": "reservas_finalizadas", "operador": "GTE", "valor": "5"},
#         {"metrica": "experiencias_respondidas", "operador": "GTE", "valor": "3"},
#         {"metrica": "calificacion_promedio", "operador": "GTE", "valor": "4"},
#     ],
#     "precio_recurrente": [
#         {"metrica": "cancelaciones_respondidas", "operador": "GTE", "valor": "3"},
#         {"metrica": "porcentaje_precio", "operador": "GTE", "valor": "60"},
#     ],
#     "horario_recurrente": [
#         {"metrica": "cancelaciones_respondidas", "operador": "GTE", "valor": "3"},
#         {"metrica": "porcentaje_horario", "operador": "GTE", "valor": "60"},
#     ],
#     "mala_experiencia": [
#         {"metrica": "ultima_calificacion", "operador": "LTE", "valor": "2"},
#     ],
#     "insatisfaccion_promedio": [
#         {"metrica": "experiencias_respondidas", "operador": "GTE", "valor": "3"},
#         {"metrica": "calificacion_promedio", "operador": "LTE", "valor": "2.5"},
#     ],
#     "futbol_frecuente": [
#         {"metrica": "deporte_favorito", "operador": "EQ", "valor": "FUTBOL"},
#         {"metrica": "reservas_deporte_favorito", "operador": "GTE", "valor": "5"},
#     ],
#     "actividad_frecuente": [
#         {"metrica": "reservas_finalizadas", "operador": "GTE", "valor": "10"},
#     ],
# }
# # Para complejo: complejo_favorito EQ str(complejo.pk) Y
# # reservas_complejo_favorito GTE 4. Elegir un complejo existente, no inventar ID.
# # Las métricas históricas ocultas (último motivo/solución) no se ofrecen en
# # nuevas filas de Admin; no confundir el catálogo del motor con su selector simple.
#
# # F03. CREAR REGLA BORRADOR Y SUS CONDICIONES (ESCRITURA AL LLAMAR)
# def crear_regla_borrador(codigo, nombre, condiciones, beneficio=False):
#     from django.db import transaction
#     from reservas.models import Regla, CondicionRegla
#     from reservas.reglas_config import validar_condicion, validar_minimos_preferencias
#     for c in condiciones:
#         validar_condicion(c["metrica"], c["operador"], c["valor"])
#     validar_minimos_preferencias(condiciones)
#     if not condiciones:
#         raise ValueError("Debe incluir al menos una condición")
#     with transaction.atomic():
#         regla = Regla(codigo=codigo, nombre=nombre, activa=False, periodo_dias=90,
#             categoria="GENERAL", titulo_recomendacion=nombre, mensaje="Recomendación basada en tu actividad.",
#             accion_sugerida="EVALUAR_DESCUENTO" if beneficio else "BUSCAR_ALTERNATIVAS",
#             permite_promocion=beneficio, espera_dias=30)
#         regla.full_clean()
#         regla.save()
#         for datos in condiciones:
#             condicion = CondicionRegla(regla=regla, **datos)
#             condicion.full_clean()
#             condicion.save()
#         return regla
# # Requiere copiar también PRESETS_REGLAS si se utiliza como argumento.
# # No activar regla de beneficios hasta tener campaña vigente con cupo.
#
# # F04. CREAR CAMPAÑA Y ACTIVAR LA REGLA (ESCRITURA AL LLAMAR)
# def crear_campana_y_activar(regla, codigo_campana):
#     from decimal import Decimal
#     from datetime import timedelta
#     from django.db import transaction
#     from django.utils import timezone
#     from reservas.models import Promocion
#     with transaction.atomic():
#         if not regla.permite_promocion:
#             raise ValueError("La regla debe permitir promociones")
#         ahora = timezone.now()
#         campana = Promocion(regla_objetivo=regla, codigo=codigo_campana, nombre="Beneficio de práctica",
#             tipo_descuento="PORCENTAJE", valor_descuento=Decimal("15"), activa=True,
#             fecha_inicio=ahora-timedelta(minutes=1), fecha_fin=ahora+timedelta(days=30), limite_usos=100)
#         campana.full_clean()
#         campana.save()
#         if not regla.condiciones.exists():
#             raise ValueError("La regla necesita condiciones")
#         regla.activa = True
#         regla.full_clean()
#         regla.save(update_fields=["activa"])
#         return campana
#
# # F05. INFORME DEL HISTORIAL DE EVALUACIONES
# def informe_evaluaciones():
#     from django.db.models import Count, Q
#     from reservas.models import EjecucionRegla
#     return list(EjecucionRegla.objects.values("regla_id", "regla__nombre").annotate(
#         evaluaciones=Count("id"), cumplidas=Count("id", filter=Q(cumplida=True)),
#         usuarios_evaluados=Count("cliente_id", distinct=True),
#         usuarios_cumplieron=Count("cliente_id", filter=Q(cumplida=True), distinct=True)).order_by("regla_id"))
# # Una persona puede actualizar diez veces: diez ejecuciones, una persona.
# # Cumplir una regla NO demuestra que recibió promoción; consultar AsignacionPromocion.
#
# # F06. MÉTRICA NUEVA: GASTO TOTAL (PLANTILLA DE INTEGRACIÓN, NO INSTALADA)
# # 1) En obtener_estadisticas_historial, importe_total ya suma reservas finalizadas.
# #    Agregar al return EXISTENTE, conservando todos sus otros campos:
# #    "gasto_total": str(importe_total),
# # 2) Dentro de METRICAS en reglas_config.py, ANTES de construir METRICAS_CHOICES:
# METRICA_GASTO_TOTAL = {
#     "gasto_total": ("Dinero total gastado", "numero", 0, None, "reservas"),
# }
# # 3) Agregar a METRICAS_ADMIN:
# OPCION_GASTO_TOTAL = ("gasto_total", "Dinero total gastado (USD)")
# # 4) En el diccionario metricas de metricas_desde_estadisticas:
# #    "gasto_total": historial.get("gasto_total"),
# # 5) Agregar ayuda de importe al formulario y generar/aplicar migración:
# #    .\.venv\Scripts\python.exe manage.py makemigrations reservas
# #    .\.venv\Scripts\python.exe manage.py migrate
# # 6) Crear condición gasto_total GTE 100 y probar 80, 100, 120 y ausencia de datos.
# # NO basta pegar METRICA_GASTO_TOTAL en cualquier archivo: integrar la entrada
# # en el catálogo real y copiar la extracción en el motor. Son puntos distintos.
#
# # F07. MÉTRICA NUEVA: HORAS JUGADAS Y PORCENTAJE DE FÚTBOL
# # Horas: en historial_estadisticas, al return agregar
# # "horas_jugadas": str(minutos_totales / Decimal("60")),
# METRICA_HORAS = {"horas_jugadas": ("Horas jugadas", "numero", 0, None, "reservas")}
# # Agregar selector y extracción historial.get("horas_jugadas") como F06.
# # No redondear antes de comparar un umbral si eso cambia la elegibilidad.
#
# def calcular_porcentaje_futbol(reservas_finalizadas):
#     # Integrar este cálculo en el servicio del historial, con el queryset ya
#     # filtrado por usuario, estado y período; no usar todas las reservas.
#     total = reservas_finalizadas.count()
#     futbol = reservas_finalizadas.filter(cancha__deporte="FUTBOL").count()
#     return futbol / total * 100 if total else None
#
# METRICA_PORCENTAJE_FUTBOL = {
#     "porcentaje_futbol": ("Encuentros de fútbol (%)", "numero", 0, 100, "reservas"),
# }
# # Devolver porcentaje_futbol en historial, registrar catálogo/selector y extraerlo
# # en el motor. Combinar porcentaje_futbol GTE 60 con reservas_finalizadas GTE 5.
#
# # G01. VALIDAR FECHAS DE UNA API. Copiar imports y clase juntos a serializers.py.
# from rest_framework import serializers
#
# class FiltroInformeSerializer(serializers.Serializer):
#     desde = serializers.DateField()
#     hasta = serializers.DateField()
#
#     def validate(self, datos):
#         from datetime import datetime, time, timedelta
#         from zoneinfo import ZoneInfo
#         if datos["desde"] > datos["hasta"]:
#             raise serializers.ValidationError("La fecha inicial debe ser anterior o igual a la final.")
#         if (datos["hasta"]-datos["desde"]).days > 365:
#             raise serializers.ValidationError("Consulta como máximo un año por petición.")
#         if datos["hasta"].year == 9999:
#             raise serializers.ValidationError("Fecha final fuera del rango permitido.")
#         zona = ZoneInfo("America/Guayaquil")
#         datos["inicio"] = datetime.combine(datos["desde"], time.min, tzinfo=zona)
#         datos["fin_exclusivo"] = datetime.combine(datos["hasta"]+timedelta(days=1), time.min, tzinfo=zona)
#         return datos
# # El usuario escribe fechas inclusivas; internamente se construye fin exclusivo.
#
# # G02. ENDPOINT GLOBAL SOLO PARA PLATAFORMA. Depende de B01 y G01.
# # En el proyecto real, importar el servicio y serializer desde sus archivos.
# from rest_framework.views import APIView
# from rest_framework.response import Response
# from rest_framework.permissions import IsAuthenticated
# from rest_framework.exceptions import PermissionDenied
# from cuentas.permisos import es_admin_plataforma
#
# class InformeBeneficiadosView(APIView):
#     permission_classes = [IsAuthenticated]
#
#     def get(self, request):
#         if not es_admin_plataforma(request.user):
#             raise PermissionDenied("No tienes permiso para consultar datos globales.")
#         filtro = FiltroInformeSerializer(data=request.query_params)
#         filtro.is_valid(raise_exception=True)
#         return Response(informe_beneficiados(filtro.validated_data["inicio"], filtro.validated_data["fin_exclusivo"]))
#
# # En urlpatterns de reservas/urls.py, importar la vista y agregar:
# # path("informes/beneficiados/", InformeBeneficiadosView.as_view(), name="informe-beneficiados")
# # URL final por el prefijo del proyecto: /api/informes/beneficiados/?desde=2026-12-01&hasta=2026-12-31
# # No reemplazar urlpatterns completo; añadir una entrada a la lista existente.
#
# # G03. RESPETAR EL ALCANCE DEL ADMINISTRADOR DE COMPLEJO
# def reservas_para_informe(usuario):
#     from reservas.models import Reserva
#     from cuentas.permisos import reservas_visibles
#     return reservas_visibles(Reserva.objects.all(), usuario)
# # Las campañas actuales son globales. No atribuir todas las asignaciones de
# # un cliente a un complejo solo porque ese cliente reservó allí alguna vez.
# # Para un informe local de descuentos UTILIZADOS, filtrar por reserva_utilizada.
#
# def descuentos_utilizados_visibles(usuario):
#     from reservas.models import AsignacionPromocion, Reserva
#     from cuentas.permisos import reservas_visibles
#     reservas = reservas_visibles(Reserva.objects.all(), usuario)
#     return AsignacionPromocion.objects.filter(estado="UTILIZADA", reserva_utilizada__in=reservas)
#
# # G04. CSV DESCARGABLE. Este ejemplo exporta el informe de B04.
# def exportar_campanas_csv(request):
#     import csv
#     from django.http import HttpResponse
#     from rest_framework.exceptions import PermissionDenied
#     from cuentas.permisos import es_admin_plataforma
#     if not es_admin_plataforma(request.user):
#         raise PermissionDenied("No tienes permiso para exportar este informe.")
#     respuesta = HttpResponse(content_type="text/csv; charset=utf-8")
#     respuesta["Content-Disposition"] = 'attachment; filename="campanas.csv"'
#     respuesta.write("\ufeff")
#     escritor = csv.writer(respuesta)
#     escritor.writerow(["Campaña", "Usuarios", "Entregadas", "Usadas", "Uso (%)", "Descuento total"])
#     for fila in informe_por_campana():
#         codigo = str(fila["codigo"])
#         # Evita que Excel interprete códigos controlados por usuarios como fórmulas.
#         if codigo.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
#             codigo = "'" + codigo
#         escritor.writerow([codigo, fila["usuarios"], fila["entregadas"], fila["utilizadas"], fila["porcentaje_uso"], fila["descuento_total"]])
#     return respuesta
# # Para una vista Django pura, usar PermissionDenied de django.core.exceptions.
# # El ejemplo anterior está pensado para llamarse desde una vista DRF.
#
# # G05. JSON Y SERIALIZACIÓN
# # Response de DRF serializa datetime/Decimal; declarar serializers de salida
# # si el profesor exige un contrato explícito. Para dinero, mantener Decimal
# # en cálculos y preferir texto decimal al construir manualmente el resultado.
# # No devolver QuerySet de modelos directamente: usar values(), serializer o dicts.
# # No aceptar cliente_id desde React para estadísticas personales: request.user.
#
# # H01. PRUEBA DEL INFORME: DOS ENTREGAS DEL MISMO USUARIO NO SON DOS PERSONAS
# # Copiar B01 y esta clase a un módulo de pruebas, con imports adecuados.
# from django.test import TestCase
#
# class InformeBeneficiadosTests(TestCase):
#     def test_cuenta_personas_distintas_y_no_divide_entre_cero(self):
#         from django.contrib.auth import get_user_model
#         from django.utils import timezone
#         from datetime import timedelta
#         from reservas.models import Promocion, AsignacionPromocion
#         self.assertEqual(informe_beneficiados()["porcentaje_usuarios"], 0)
#         usuario = get_user_model().objects.create_user(username="prueba_informe", email="prueba@example.com")
#         ahora = timezone.now()
#         for codigo in ("PRUEBA_A", "PRUEBA_B"):
#             campana = Promocion.objects.create(codigo=codigo, nombre=codigo, tipo_descuento="PORCENTAJE",
#                 valor_descuento=10, fecha_inicio=ahora-timedelta(days=1), fecha_fin=ahora+timedelta(days=7))
#             AsignacionPromocion.objects.create(cliente=usuario, promocion=campana, motivo_asignacion="Prueba del informe")
#         resultado = informe_beneficiados()
#         self.assertEqual(resultado["usuarios_beneficiados"], 1)
#         self.assertEqual(resultado["usuarios_que_usaron"], 0)
#         self.assertEqual(AsignacionPromocion.objects.count(), 2)
#
# # H02. MATRIZ DE CASOS PARA LOS DEMÁS EJERCICIOS
# # - Sin filas: count=0; sum/avg=None; porcentaje protegido contra división cero.
# # - Un usuario con varias campañas: distinguir personas, entregas y usos.
# # - Dos importes iguales: no eliminarlos con Sum(distinct=True).
# # - Campaña sin entregas: debe aparecer en B04 con cero.
# # - Campaña inactiva/futura/vencida/agotada: no ofrecer como disponible.
# # - Fecha exactamente desde: incluir. Fecha exactamente hasta: excluir en informes.
# # - Cliente ajeno: nunca mezclar estadísticas personales.
# # - Cliente/admin de complejo: impedir informes globales.
# # - Reserva cancelada/futura: excluir de métricas de encuentros finalizados.
# # - No confundir actor de cancelación con propietario de la reserva.
# # - Promedio sin respuestas: desconocido, no una calificación cero.
# # - Regla cumplida sin campaña: auditoría sí, promesa de descuento visible no.
# # - Varios descuentos de reglas distintas: acumulables, una promoción por reserva.
# # - Misma campaña/usuario: nunca duplicar, incluso después de usarla.
# # - Beneficio usado: espera configurable Y evidencia nueva relacionada.
# # - Preferencia: exigir cantidad mínima y comprobar desempates/período.
# #
# # H03. SIMULACROS (INTENTAR RESOLVER ANTES DE LEER LOS BLOQUES)
# # 1. Informe: usuarios beneficiados en diciembre y cuántos usaron ESAS entregas.
# #    Solución base B01. Si el uso también debe ser en diciembre, agregar filtros
# #    fecha_uso al numerador; no cambiar el denominador ni mezclar campañas.
# # 2. Cada cliente, campañas recibidas, utilizadas, reserva y porcentaje personal.
# #    Solución B03; decide si deben aparecer también clientes sin asignaciones.
# # 3. Diez complejos con más encuentros finalizados y su importe registrado.
# #    Solución C04, agrupacion="complejo", limitar el resultado a diez.
# # 4. Campañas sin uso y campañas sin entregas: son preguntas distintas.
# #    B04 permite separar entregadas>0/utilizadas=0 de entregadas=0.
# # 5. Clientes con calificación promedio baja y al menos tres respuestas.
# #    D05 cambiando agrupación a encuesta__reserva__cliente_id y filtrando promedio.
# # 6. Motivo que representa >=60% de respuestas de cancelación con muestra >=3.
# #    D03 y preset precio_recurrente; para pareja motivo+solución usar D04
# #    y programar una métrica específica si se desea utilizarla como condición.
# # 7. Beneficio para fútbol favorito y cinco encuentros, pero SIN limitar su uso.
# #    F02 futbol_frecuente + F03 + F04. Restringir uso a fútbol exige otro cambio
# #    en Promocion y en cotización/confirmación; el código de campaña no lo hace.
# # 8. Beneficio por gasto >=100: integrar la métrica de F06 y luego crear la regla.
# # 9. Comparar reservas finalizadas de dos meses: C09, intervalos del mismo tamaño.
# # 10. Exportar ranking mensual de ahorro solo para plataforma: B08/B10 + G02/G04.
# #
# # NO HAY UNA RECETA QUE CUBRA CUALQUIER ENUNCIADO AUTOMÁTICAMENTE.
# # Identificar: tabla inicial -> universo/fechas -> relaciones -> agrupación ->
# # cálculo/denominador -> permisos -> salida -> pruebas de bordes.
