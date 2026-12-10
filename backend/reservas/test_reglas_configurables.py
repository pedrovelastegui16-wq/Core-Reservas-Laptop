from datetime import timedelta
from decimal import Decimal
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from complejos.models import Complejo, Cancha
from reservas.models import (Regla, CondicionRegla, Reserva, Encuesta, RespuestaEncuesta,
                             Promocion, AsignacionPromocion, EjecucionRegla, Recomendacion)
from reservas.forms import CondicionReglaForm
from reservas.services.asignacion_promociones import asignar_promociones_personalizadas
from reservas.services.motor_reglas import generar_recomendaciones
from reservas.services.persistencia_recomendaciones import guardar_recomendaciones
from reservas.services.informe_promociones import obtener_informe_promociones, obtener_informe_por_campaña


class ReglasConfigurablesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user(username="reglas_cliente", email="reglas@example.com", password="ClaveSegura123!")
        cls.admin = get_user_model().objects.create_user(username="reglas_admin", email="adminreglas@example.com", password="ClaveSegura123!", rol="ADMIN_PLATAFORMA")
        cls.complejo = Complejo.objects.create(nombre="Complejo reglas", ciudad="Quito", direccion="Calle 1")
        cls.cancha = Cancha.objects.create(nombre="Cancha reglas", complejo=cls.complejo, deporte="FUTBOL", capacidad=14)

    def respuesta(self, tipo="CANCELACION", nota=5, motivo="PRECIO", solucion="DESCUENTO", dias=1):
        fin = timezone.now() - timedelta(days=dias)
        reserva = Reserva.objects.create(cliente=self.usuario, cancha=self.cancha, inicio=fin-timedelta(hours=1), fin=fin,
            estado="CANCELADA" if tipo == "CANCELACION" else "CONFIRMADA", total=Decimal("40.00"),
            clave_solicitud=uuid4(), cancelable_hasta=fin-timedelta(hours=13))
        encuesta = Encuesta.objects.create(reserva=reserva, tipo=tipo)
        datos = dict(motivo_cancelacion=motivo, hubiera_evitado=solucion) if tipo == "CANCELACION" else dict(calificacion=nota, volveria_reservar=True, aspecto_mejorar="NINGUNO")
        respuesta = RespuestaEncuesta.objects.create(encuesta=encuesta, **datos)
        RespuestaEncuesta.objects.filter(pk=respuesta.pk).update(fecha_respuesta=fin)
        return respuesta

    def campana(self, codigo="PRECIO_A", regla="R01", **cambios):
        datos = dict(nombre=codigo, codigo=codigo, regla_objetivo_id=regla, tipo_descuento="PORCENTAJE",
            valor_descuento=Decimal("10.00"), fecha_inicio=timezone.now()-timedelta(days=100), fecha_fin=timezone.now()+timedelta(days=100))
        datos.update(cambios)
        return Promocion.objects.create(**datos)

    def regla(self, codigo="R_NUEVA", **cambios):
        datos = dict(codigo=codigo, nombre="Nueva regla", categoria="FIDELIZACION", titulo_recomendacion="Tu beneficio",
                     mensaje="Gracias por tu actividad.", accion_sugerida="EVALUAR_DESCUENTO", permite_promocion=True)
        datos.update(cambios)
        return Regla.objects.create(**datos)

    def test_condiciones_numericas_y_opciones_invalidas(self):
        casos = [("calificacion_promedio", "GTE", "10"), ("calificacion_promedio", "GTE", "NaN"),
                 ("reservas_finalizadas", "GTE", "2.5"), ("ultimo_motivo", "GTE", "PRECIO"),
                 ("ultimo_motivo", "EQ", "CARO"), ("porcentaje_precio", "GTE", "101")]
        for metrica, operador, valor in casos:
            with self.subTest(metrica=metrica, valor=valor), self.assertRaises(ValidationError):
                CondicionRegla(regla_id=Regla.objects.first().pk, metrica=metrica, operador=operador, valor=valor).full_clean()

    def test_formulario_valida_y_ofrece_opciones(self):
        regla = Regla.objects.get(codigo="R01")
        condicion = regla.condiciones.get(metrica="ultimo_motivo")
        form = CondicionReglaForm(instance=condicion, data={"regla": regla.pk, "metrica": "ultimo_motivo", "operador": "EQ", "valor": "PRECIO"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIn(("PRECIO", "PRECIO"), list(form.fields["valor"].choices))
        form = CondicionReglaForm(data={"regla": regla.pk, "metrica": "reservas_finalizadas", "operador": "GTE", "valor": "2.5"})
        self.assertFalse(form.is_valid())

    def test_selector_simple_conserva_condiciones_anteriores(self):
        nuevo = CondicionReglaForm()
        opciones = dict(nuevo.fields["metrica"].choices)
        self.assertEqual(len(opciones) - 1, 11)
        self.assertIn("porcentaje_precio", opciones)
        self.assertNotIn("cantidad_cambio_planes", opciones)
        self.assertNotIn("ultimo_motivo", opciones)
        condicion = Regla.objects.get(codigo="R01").condiciones.get(metrica="ultimo_motivo")
        existente = CondicionReglaForm(instance=condicion)
        self.assertIn("ultimo_motivo", dict(existente.fields["metrica"].choices))

    def test_nueva_regla_exige_todas_las_condiciones(self):
        regla = self.regla()
        CondicionRegla.objects.create(regla=regla, metrica="experiencias_respondidas", operador="GTE", valor="2")
        CondicionRegla.objects.create(regla=regla, metrica="calificacion_promedio", operador="GTE", valor="4.5")
        self.respuesta(tipo="EXPERIENCIA", nota=5)
        self.assertNotIn(regla.codigo, [r["regla"] for r in generar_recomendaciones(self.usuario)["recomendaciones"]])
        self.respuesta(tipo="EXPERIENCIA", nota=4, dias=2)
        self.assertIn(regla.codigo, [r["regla"] for r in generar_recomendaciones(self.usuario)["recomendaciones"]])

    def test_regla_sin_condiciones_y_sin_promedio_no_premia(self):
        regla = self.regla()
        self.assertNotIn(regla.codigo, [r["regla"] for r in generar_recomendaciones(self.usuario)["recomendaciones"]])
        CondicionRegla.objects.create(regla=regla, metrica="calificacion_promedio", operador="LTE", valor="2")
        self.assertNotIn(regla.codigo, [r["regla"] for r in generar_recomendaciones(self.usuario)["recomendaciones"]])

    def test_porcentaje_usa_todas_las_respuestas_y_periodo_de_regla(self):
        regla = self.regla(periodo_dias=10)
        CondicionRegla.objects.create(regla=regla, metrica="cancelaciones_respondidas", operador="GTE", valor="3")
        CondicionRegla.objects.create(regla=regla, metrica="porcentaje_precio", operador="GTE", valor="60")
        self.respuesta(dias=3)
        self.respuesta(dias=2)
        self.respuesta(motivo="HORARIO", solucion="CAMBIO_HORARIO", dias=1)
        self.respuesta(motivo="UBICACION", solucion="OTRA_CANCHA", dias=20)
        resultado = generar_recomendaciones(self.usuario)
        evaluacion = next(e for e in resultado["evaluaciones"] if e["regla"] == regla.codigo)
        self.assertTrue(evaluacion["cumplida"])
        self.assertAlmostEqual(evaluacion["condiciones"][1]["actual"], 66.666666, places=4)

    def test_espera_y_evidencia_nueva_son_necesarias_tras_uso(self):
        self.respuesta(dias=50)
        self.campana()
        asignacion = asignar_promociones_personalizadas(self.usuario)["asignaciones"][0]
        self.campana("PRECIO_B")
        # Representar un uso reciente, conservando la evidencia original.
        asignacion.estado = "UTILIZADA"
        asignacion.fecha_uso = timezone.now()-timedelta(days=2)
        asignacion.reserva_utilizada = Reserva.objects.first()
        asignacion.descuento_aplicado = Decimal("4.00")
        asignacion.save()
        self.respuesta(dias=1)
        resultado = asignar_promociones_personalizadas(self.usuario)
        self.assertEqual(resultado["nuevas"], 0)
        self.assertEqual(resultado["bloqueos"][0]["motivo"], "TIEMPO_ESPERA")
        AsignacionPromocion.objects.filter(pk=asignacion.pk).update(fecha_uso=timezone.now()-timedelta(days=31))
        resultado = asignar_promociones_personalizadas(self.usuario)
        self.assertEqual(resultado["nuevas"], 1)
        self.assertEqual(resultado["asignaciones"][0].promocion.codigo, "PRECIO_B")

    def test_sin_evidencia_nueva_no_repite_aunque_pase_espera(self):
        self.respuesta(dias=50)
        self.campana()
        a = asignar_promociones_personalizadas(self.usuario)["asignaciones"][0]
        AsignacionPromocion.objects.filter(pk=a.pk).update(estado="UTILIZADA", fecha_uso=timezone.now()-timedelta(days=31),
            reserva_utilizada=Reserva.objects.first(), descuento_aplicado=Decimal("4"))
        self.campana("PRECIO_B")
        # Una experiencia nueva es ajena a las condiciones de R01.
        self.respuesta(tipo="EXPERIENCIA", dias=1)
        resultado = asignar_promociones_personalizadas(self.usuario)
        self.assertEqual(resultado["nuevas"], 0)
        self.assertEqual(resultado["bloqueos"][0]["motivo"], "SIN_EVIDENCIA_NUEVA")

    def test_beneficio_se_conserva_si_deja_de_cumplir_o_se_desactiva_regla(self):
        self.respuesta(dias=3)
        self.campana()
        a = asignar_promociones_personalizadas(self.usuario)["asignaciones"][0]
        self.respuesta(dias=1, motivo="HORARIO", solucion="CAMBIO_HORARIO")
        asignar_promociones_personalizadas(self.usuario)
        self.assertFalse(Recomendacion.objects.get(pk=a.recomendacion_id).activa)
        Regla.objects.filter(codigo="R01").update(activa=False)
        asignar_promociones_personalizadas(self.usuario)
        a.refresh_from_db()
        self.assertEqual(a.estado, "DISPONIBLE")
        api = APIClient()
        api.force_authenticate(self.usuario)
        self.assertEqual(api.get(reverse("mis-promociones")).data["cantidad_disponibles"], 1)

    def test_solo_un_beneficio_por_regla_y_varias_reglas(self):
        self.respuesta()
        self.campana()
        self.campana("PRECIO_B")
        regla = self.regla()
        CondicionRegla.objects.create(regla=regla, metrica="cancelaciones_respondidas", operador="GTE", valor="1")
        self.campana("OTRA_REGLA", regla=regla.codigo)
        primero = asignar_promociones_personalizadas(self.usuario)
        self.assertEqual(primero["nuevas"], 2)
        self.assertEqual(asignar_promociones_personalizadas(self.usuario)["nuevas"], 0)
        self.assertEqual(AsignacionPromocion.objects.filter(cliente=self.usuario).count(), 2)

    def test_beneficio_vencido_permite_otra_campana_no_la_misma(self):
        self.respuesta()
        campana = self.campana()
        asignar_promociones_personalizadas(self.usuario)
        Promocion.objects.filter(pk=campana.pk).update(fecha_fin=timezone.now()-timedelta(seconds=1))
        self.campana("PRECIO_B")
        self.assertEqual(asignar_promociones_personalizadas(self.usuario)["nuevas"], 1)
        Promocion.objects.filter(pk=campana.pk).update(fecha_fin=timezone.now()+timedelta(days=100))
        self.assertEqual(asignar_promociones_personalizadas(self.usuario)["nuevas"], 0)

    def test_campana_agotada_no_asigna(self):
        self.respuesta()
        self.campana(limite_usos=1)
        a = asignar_promociones_personalizadas(self.usuario)["asignaciones"][0]
        AsignacionPromocion.objects.filter(pk=a.pk).update(estado="UTILIZADA", fecha_uso=timezone.now(),
            reserva_utilizada=Reserva.objects.first(), descuento_aplicado=Decimal("4"))
        otro = get_user_model().objects.create_user(username="otro", email="otro@example.com")
        Reserva.objects.filter(cliente=self.usuario).update(cliente=otro)
        resultado = asignar_promociones_personalizadas(otro)
        self.assertEqual(resultado["nuevas"], 0)
        self.assertEqual(resultado["reglas_sin_campana"], ["R01"])

    def test_ejecucion_conserva_condiciones_antes_de_editar(self):
        self.respuesta()
        guardar_recomendaciones(self.usuario)
        ejecucion = EjecucionRegla.objects.filter(cliente=self.usuario, regla_id="R01").first()
        original = ejecucion.evaluacion
        CondicionRegla.objects.filter(regla__codigo="R01", metrica="ultimo_motivo").update(valor="HORARIO")
        guardar_recomendaciones(self.usuario)
        ejecucion.refresh_from_db()
        self.assertEqual(ejecucion.evaluacion, original)
        self.assertTrue(original["cumplida"])
        self.assertTrue(original["evidencia"])

    def test_api_conserva_codigos_y_reportes(self):
        self.respuesta()
        self.campana()
        asignar_promociones_personalizadas(self.usuario)
        api = APIClient()
        api.force_authenticate(self.usuario)
        self.assertEqual(api.get(reverse("mis-recomendaciones")).data["recomendaciones"][0]["regla"], "R01")
        self.assertEqual(api.get(reverse("mis-promociones")).data["disponibles"][0]["regla_objetivo"], "R01")
        self.assertEqual(obtener_informe_promociones()["usuarios_con_promociones"], 1)
        self.assertEqual(obtener_informe_por_campaña()[0]["usuarios_asignados"], 1)
        self.assertEqual(obtener_informe_por_campaña()[0]["usuarios_utilizaron"], 0)

    def test_admin_plataforma_crea_regla_con_condiciones(self):
        self.client.force_login(self.admin)
        datos = dict(codigo="EXAMEN", nombre="Beneficio examen", categoria="FIDELIZACION", prioridad=2,
            activa="on", periodo_dias=90, titulo_recomendacion="Tu beneficio", mensaje="Gracias por jugar",
            accion_sugerida="EVALUAR_DESCUENTO", permite_promocion="on", vigencia_recomendacion_dias=7,
            espera_dias=30, personalizacion="")
        datos.update({"condiciones-TOTAL_FORMS": "1", "condiciones-INITIAL_FORMS": "0",
            "condiciones-MIN_NUM_FORMS": "0", "condiciones-MAX_NUM_FORMS": "1000",
            "condiciones-0-metrica": "reservas_finalizadas", "condiciones-0-operador": "GTE", "condiciones-0-valor": "5"})
        # Una regla con beneficio no puede crearse activa antes de su campaña.
        self.assertEqual(self.client.post(reverse("admin:reservas_regla_add"), datos).status_code, 200)
        self.assertFalse(Regla.objects.filter(codigo="EXAMEN").exists())
        datos.pop("activa")
        response = self.client.post(reverse("admin:reservas_regla_add"), datos)
        self.assertEqual(response.status_code, 302, response.context and response.context["adminform"].form.errors)
        regla = Regla.objects.get(codigo="EXAMEN")
        self.assertEqual(regla.condiciones.count(), 1)
        self.assertFalse(regla.activa)
        self.campana("EXAMEN10", regla=regla.codigo)
        regla.activa = True
        regla.full_clean()
        regla.save()
        # No permitir una regla activa sin condiciones.
        datos.update(codigo="VACIA", activa="on", permite_promocion="", **{"condiciones-TOTAL_FORMS": "0"})
        self.assertEqual(self.client.post(reverse("admin:reservas_regla_add"), datos).status_code, 200)
        self.assertFalse(Regla.objects.filter(codigo="VACIA").exists())

    def test_cliente_y_admin_complejo_no_gestionan_reglas(self):
        complejo_admin = get_user_model().objects.create_user(username="local_admin", email="local@example.com", rol="ADMIN_COMPLEJO", complejo=self.complejo)
        for usuario in (self.usuario, complejo_admin):
            self.client.force_login(usuario)
            self.assertIn(self.client.get(reverse("admin:reservas_regla_add")).status_code, (302, 403))
            self.assertFalse(usuario.has_perm("reservas.add_regla"))

    def test_no_se_cambia_codigo_ni_regla_de_campana_asignada(self):
        self.respuesta()
        campana = self.campana()
        asignar_promociones_personalizadas(self.usuario)
        campana.regla_objetivo_id = "R05"
        with self.assertRaises(ValidationError):
            campana.full_clean()
        regla = Regla.objects.get(codigo="R01")
        regla.codigo = "OTRO_CODIGO"
        with self.assertRaises(ValidationError):
            regla.full_clean()

    def test_activar_regla_exige_campana_activa_vigente_con_cupo(self):
        regla = self.regla(activa=False)
        regla.full_clean()
        regla.save()
        regla.activa = True
        with self.assertRaises(ValidationError):
            regla.full_clean()
        campana = self.campana(regla=regla.codigo, activa=False)
        with self.assertRaises(ValidationError):
            regla.full_clean()
        campana.activa = True
        campana.fecha_inicio = timezone.now() + timedelta(days=1)
        campana.save()
        with self.assertRaises(ValidationError):
            regla.full_clean()
        campana.fecha_inicio = timezone.now() - timedelta(days=1)
        campana.fecha_fin = timezone.now() - timedelta(seconds=1)
        campana.save()
        with self.assertRaises(ValidationError):
            regla.full_clean()
        campana.fecha_fin = timezone.now() + timedelta(days=10)
        campana.save()
        regla.full_clean()
        regla.save()
        self.assertTrue(Regla.objects.get(pk=regla.pk).activa)

    def test_sin_campana_guarda_auditoria_pero_oculta_promesa(self):
        self.respuesta()
        resultado = asignar_promociones_personalizadas(self.usuario)
        self.assertIn("R01", resultado["reglas_sin_campana"])
        ejecucion = EjecucionRegla.objects.get(cliente=self.usuario, regla_id="R01")
        self.assertTrue(ejecucion.cumplida)
        self.assertEqual(ejecucion.evaluacion["beneficio"]["estado"], "SIN_CAMPANA")
        api = APIClient()
        api.force_authenticate(self.usuario)
        self.assertEqual(api.get(reverse("mis-recomendaciones")).data["cantidad"], 0)
        self.assertFalse(AsignacionPromocion.objects.filter(cliente=self.usuario).exists())
        self.campana()
        self.assertEqual(asignar_promociones_personalizadas(self.usuario)["nuevas"], 1)
        self.assertEqual(api.get(reverse("mis-recomendaciones")).data["cantidad"], 1)

    def test_vencimiento_oculta_recomendacion_sin_otra_actualizacion(self):
        self.respuesta()
        campana = self.campana()
        asignar_promociones_personalizadas(self.usuario)
        api = APIClient()
        api.force_authenticate(self.usuario)
        self.assertEqual(api.get(reverse("mis-recomendaciones")).data["cantidad"], 1)
        Promocion.objects.filter(pk=campana.pk).update(fecha_fin=timezone.now()-timedelta(seconds=1))
        self.assertEqual(api.get(reverse("mis-recomendaciones")).data["cantidad"], 0)
        # Solo se oculta la sugerencia; no se revoca el beneficio entregado.
        self.assertEqual(AsignacionPromocion.objects.get(cliente=self.usuario).estado, "DISPONIBLE")

    def test_regla_sin_descuentos_no_necesita_campana(self):
        regla = self.regla(permite_promocion=False, accion_sugerida="BUSCAR_ALTERNATIVAS")
        regla.full_clean()
        CondicionRegla.objects.create(regla=regla, metrica="experiencias_respondidas", operador="GTE", valor="1")
        self.respuesta(tipo="EXPERIENCIA")
        asignar_promociones_personalizadas(self.usuario)
        api = APIClient()
        api.force_authenticate(self.usuario)
        self.assertIn(regla.codigo, [r["regla"] for r in api.get(reverse("mis-recomendaciones")).data["recomendaciones"]])

    def test_campana_consumida_no_cuenta_para_activacion_ni_visibilidad(self):
        self.respuesta()
        campana = self.campana(limite_usos=1)
        asignacion = asignar_promociones_personalizadas(self.usuario)["asignaciones"][0]
        AsignacionPromocion.objects.filter(pk=asignacion.pk).update(estado="UTILIZADA", fecha_uso=timezone.now(),
            reserva_utilizada=Reserva.objects.first(), descuento_aplicado=Decimal("4"))
        with self.assertRaises(ValidationError):
            Regla.objects.get(codigo="R01").full_clean()
        api = APIClient()
        api.force_authenticate(self.usuario)
        self.assertEqual(api.get(reverse("mis-recomendaciones")).data["cantidad"], 0)
