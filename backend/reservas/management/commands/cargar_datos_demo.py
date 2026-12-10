"""Carga escenarios ficticios sin modificar cuentas ni catálogo existentes."""
from datetime import datetime, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from cuentas.models import Usuario
from complejos.models import Complejo, Cancha, HorarioAtencion, Tarifa
from reservas.models import Promocion
from reservas.services.reserva import confirmar_reserva
from reservas.services.cancelacion import cancelar_reserva
from reservas.services.encuestas import (
    generar_encuesta_experiencia, responder_encuesta,
)
from reservas.services.asignacion_promociones import asignar_promociones_personalizadas
from reservas.services.promociones_reserva import confirmar_reserva_con_promocion


class Command(BaseCommand):
    help = "Crea ocho clientes ficticios, dos campañas y actividad de demostración."

    def add_arguments(self, parser):
        parser.add_argument("--password", required=True, help="Contraseña de los clientes demo.")

    @transaction.atomic
    def handle(self, *args, **options):
        perfiles = [
            ("demo_camila", "Camila", "Torres", "Encuestas pendientes"),
            ("demo_mateo", "Mateo", "Vargas", "Precio: listo para actualizar beneficios"),
            ("demo_valentina", "Valentina", "Rojas", "Descuento R01 disponible"),
            ("demo_santiago", "Santiago", "Morales", "Fidelidad R05 disponible"),
            ("demo_luciana", "Luciana", "Castro", "Fidelidad: lista para actualizar beneficios"),
            ("demo_daniel", "Daniel", "Paredes", "Promoción utilizada en una reserva futura"),
            ("demo_isabella", "Isabella", "Mendoza", "Recomendaciones de horario y mala experiencia"),
            ("demo_nicolas", "Nicolás", "Vega", "Actividad insuficiente para promociones"),
        ]
        if Usuario.objects.filter(username__in=[p[0] for p in perfiles]).exists():
            raise CommandError("Ya existen usuarios de esta carga. Se cancela para no duplicar ni sobrescribir datos.")
        if Promocion.objects.filter(codigo__in=["VUELVE10", "FIEL15"]).exists():
            raise CommandError("Ya existe una campaña VUELVE10 o FIEL15. No se sobrescribirá.")

        ahora = timezone.now()
        hoy = timezone.localdate(ahora)
        def fecha(dias, hora=18):
            return timezone.make_aware(datetime.combine(hoy + timedelta(days=dias), time(hora)))

        def guardar(obj):
            obj.full_clean()
            obj.save()
            return obj

        complejo = guardar(Complejo(
            nombre="Parque Deportivo Los Arrayanes (Demo)", ciudad="Quito",
            direccion="Av. de los Deportistas 120 — dirección ficticia",
            descripcion="Complejo ficticio para demostraciones del sistema.",
        ))
        canchas = []
        for nombre, deporte, capacidad, precio in [
            ("Fútbol 7 Los Arrayanes", "FUTBOL", 14, "42.00"),
            ("Cancha de pádel", "PADEL", 4, "24.00"),
            ("Cancha de tenis", "TENIS", 2, "18.00"),
        ]:
            cancha = guardar(Cancha(complejo=complejo, nombre=nombre, deporte=deporte, capacidad=capacidad))
            canchas.append(cancha)
            for dia in range(7):
                guardar(HorarioAtencion(cancha=cancha, dia_semana=dia, apertura=time(7), cierre=time(23)))
                guardar(Tarifa(cancha=cancha, dia_semana=dia, inicio=time(7), fin=time(23), valor_hora=Decimal(precio)))

        for codigo, nombre, regla, valor in [
            ("VUELVE10", "Vuelve a jugar", "R01", "10.00"),
            ("FIEL15", "Premio por fidelidad", "R05", "15.00"),
        ]:
            guardar(Promocion(
                codigo=codigo, nombre=nombre, regla_objetivo_id=regla,
                descripcion="Campaña de demostración: descuento para tu próxima reserva.",
                tipo_descuento="PORCENTAJE", valor_descuento=Decimal(valor),
                fecha_inicio=ahora - timedelta(days=60), fecha_fin=ahora + timedelta(days=90),
                limite_usos=100, activa=True,
            ))

        usuarios = {}
        for username, nombre, apellido, escenario in perfiles:
            usuario = Usuario(username=username, first_name=nombre, last_name=apellido,
                              email=f"{username}@example.com", rol="CLIENTE")
            usuario.set_password(options["password"])
            guardar(usuario)
            usuarios[username] = usuario

        # El reloj simulado permite crear historial usando los servicios reales,
        # con detalles de precio, historial y fechas coherentes de cada evento.
        secuencia = 0
        def reserva(usuario, dia, cancha=0, hora=18, cancelar=False, respuesta=None, experiencia=False):
            nonlocal secuencia
            secuencia += 1
            inicio = fecha(dia, hora)
            with patch("django.utils.timezone.now", return_value=inicio - timedelta(days=3)):
                r = confirmar_reserva(usuario, canchas[cancha], inicio, inicio + timedelta(hours=1))
            if cancelar:
                with patch("django.utils.timezone.now", return_value=inicio - timedelta(days=1)):
                    cancelar_reserva(r, usuario, "Cambio de planes registrado en la demostración")
                    encuesta = r.encuestas.get(tipo="CANCELACION")
                    if respuesta:
                        responder_encuesta(encuesta, usuario, respuesta)
            elif experiencia:
                with patch("django.utils.timezone.now", return_value=r.fin + timedelta(hours=2)):
                    encuesta = generar_encuesta_experiencia(r)
                    if respuesta:
                        responder_encuesta(encuesta, usuario, respuesta)
            return r

        precio = dict(motivo_cancelacion="PRECIO", hubiera_evitado="DESCUENTO",
                      comentario="El grupo era pequeño y el precio total se nos salió del presupuesto.")
        horario = dict(motivo_cancelacion="HORARIO", hubiera_evitado="CAMBIO_HORARIO",
                       comentario="Salí tarde del trabajo; me habría servido una hora más tarde.")
        def buena(nota):
            return dict(calificacion=nota, volveria_reservar=True, aspecto_mejorar="NINGUNO",
                        comentario="La cancha estaba lista a tiempo y nos atendieron bien.")

        u = usuarios["demo_camila"]
        reserva(u, -12, experiencia=True)
        reserva(u, -5, cancha=1, cancelar=True)
        reserva(u, 4, cancha=2)

        for indice, nombre in enumerate(["demo_mateo", "demo_valentina", "demo_daniel"]):
            u = usuarios[nombre]
            reserva(u, -26 + indice, cancha=1, experiencia=True, respuesta=buena(4))
            reserva(u, -9 + indice, cancelar=True, respuesta=precio)
            if nombre != "demo_mateo":
                resultado = asignar_promociones_personalizadas(u)
                if nombre == "demo_daniel":
                    asignacion = resultado["asignaciones"][0]
                    confirmar_reserva_con_promocion(u, canchas[1], fecha(6), fecha(6, 19), asignacion.id)

        for indice, nombre in enumerate(["demo_santiago", "demo_luciana"]):
            u = usuarios[nombre]
            for j, nota in enumerate([5, 4, 5, 4]):
                reserva(u, -40 + j * 7 + indice, cancha=j % 3, hora=9 if j == 0 else 19,
                        experiencia=True, respuesta=buena(nota))
            reserva(u, 8 + indice, cancha=2, hora=10)
            if nombre == "demo_santiago":
                asignar_promociones_personalizadas(u)

        u = usuarios["demo_isabella"]
        reserva(u, -18, cancha=2, experiencia=True, respuesta=buena(4))
        reserva(u, -4, cancha=2, hora=20, experiencia=True, respuesta=dict(
            calificacion=2, volveria_reservar=False, aspecto_mejorar="INSTALACIONES",
            comentario="La iluminación de un sector fallaba y las redes necesitaban mantenimiento."))
        reserva(u, -2, cancha=1, cancelar=True, respuesta=horario)
        asignar_promociones_personalizadas(u)

        u = usuarios["demo_nicolas"]
        reserva(u, -6, cancha=2, hora=9, experiencia=True, respuesta=buena(3))
        reserva(u, 3, cancha=1, hora=10)
        asignar_promociones_personalizadas(u)

        self.stdout.write(self.style.SUCCESS("Carga completada sin modificar usuarios existentes."))
        for username, _, _, escenario in perfiles:
            u = usuarios[username]
            self.stdout.write(f"{username}: {escenario}; reservas={u.reservas.count()}, promociones={u.promociones_asignadas.count()}")
