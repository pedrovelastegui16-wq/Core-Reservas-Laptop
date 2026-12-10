from datetime import timedelta
from decimal import Decimal
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.forms.models import inlineformset_factory
from django.test import TestCase
from django.utils import timezone

from complejos.models import Complejo, Cancha
from reservas.models import Regla, CondicionRegla, Reserva, Promocion
from reservas.forms import CondicionReglaForm, CondicionesReglaFormSet
from reservas.services.motor_reglas import generar_recomendaciones
from reservas.services.asignacion_promociones import asignar_promociones_personalizadas


class PreferenciasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user(username="preferencias", email="preferencias@example.com")
        cls.norte = Complejo.objects.create(nombre="Norte", ciudad="Quito", direccion="Calle 1")
        cls.sur = Complejo.objects.create(nombre="Sur", ciudad="Quito", direccion="Calle 2")
        cls.futbol = Cancha.objects.create(nombre="Fútbol", complejo=cls.norte, deporte="FUTBOL", capacidad=14)
        cls.tenis = Cancha.objects.create(nombre="Tenis", complejo=cls.sur, deporte="TENIS", capacidad=2)

    def reserva(self, cancha=None, dias=1, estado="CONFIRMADA", usuario=None):
        fin = timezone.now() - timedelta(days=dias)
        return Reserva.objects.create(cliente=usuario or self.usuario, cancha=cancha or self.futbol,
            inicio=fin-timedelta(hours=1), fin=fin, estado=estado, total=Decimal("30.00"),
            clave_solicitud=uuid4(), cancelable_hasta=fin-timedelta(hours=13))

    def regla(self, **cambios):
        datos = dict(codigo="PREFERENCIA", nombre="Preferencia", categoria="FIDELIZACION", titulo_recomendacion="Vuelve a jugar",
                     mensaje="Un beneficio por tu actividad.", accion_sugerida="BUSCAR_ALTERNATIVAS")
        datos.update(cambios)
        return Regla.objects.create(**datos)

    def condicion(self, regla, metrica, valor, operador="EQ"):
        condicion = CondicionRegla(regla=regla, metrica=metrica, operador=operador, valor=str(valor))
        condicion.full_clean()
        condicion.save()
        return condicion

    def evaluacion(self, regla):
        return next(e for e in generar_recomendaciones(self.usuario)["evaluaciones"] if e["regla"] == regla.codigo)

    def test_selectores_y_validacion_del_deporte_y_complejo(self):
        regla = self.regla()
        form = CondicionReglaForm(data={"regla": regla.pk, "metrica": "deporte_favorito", "operador": "EQ", "valor": "FUTBOL"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIn(("FUTBOL", "Fútbol"), list(form.fields["valor"].choices))
        form = CondicionReglaForm(data={"regla": regla.pk, "metrica": "complejo_favorito", "operador": "EQ", "valor": str(self.norte.pk)})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIn(str(self.norte.pk), dict(form.fields["valor"].choices))
        self.assertIn("data-preferencias", form.fields["metrica"].widget.attrs)
        for metrica, operador, valor in [("deporte_favorito", "EQ", "AJEDREZ"), ("complejo_favorito", "EQ", "9999999"),
            ("deporte_favorito", "GTE", "FUTBOL"), ("complejo_favorito", "EQ", "-1"),
            ("reservas_deporte_favorito", "GTE", "0")]:
            with self.subTest(metrica=metrica, valor=valor), self.assertRaises(ValidationError):
                CondicionRegla(regla=regla, metrica=metrica, operador=operador, valor=valor).full_clean()

    def test_favoritos_y_cantidades_evaluan_todas_las_condiciones(self):
        for dias in (1, 2, 3):
            self.reserva(dias=dias)
        self.reserva(cancha=self.tenis, dias=4)
        regla = self.regla()
        deporte = self.condicion(regla, "deporte_favorito", "FUTBOL")
        self.condicion(regla, "reservas_deporte_favorito", 3, "GTE")
        self.condicion(regla, "complejo_favorito", self.norte.pk)
        cantidad = self.condicion(regla, "reservas_complejo_favorito", 3, "GTE")
        evaluacion = self.evaluacion(regla)
        self.assertTrue(evaluacion["cumplida"])
        self.assertEqual(evaluacion["condiciones"][1]["actual"], 3)
        self.assertEqual(evaluacion["condiciones"][2]["actual"], str(self.norte.pk))
        cantidad.valor = "4"
        cantidad.save()
        self.assertFalse(self.evaluacion(regla)["cumplida"])
        cantidad.valor = "3"
        cantidad.save()
        deporte.valor = "TENIS"
        deporte.save()
        self.assertFalse(self.evaluacion(regla)["cumplida"])

    def test_periodo_canceladas_futuras_y_otros_clientes_no_cuentan(self):
        regla = self.regla(periodo_dias=10)
        self.condicion(regla, "deporte_favorito", "FUTBOL")
        self.condicion(regla, "reservas_deporte_favorito", 2, "GTE")
        self.reserva(dias=1)
        self.reserva(dias=20)
        self.reserva(dias=-3)
        self.reserva(dias=2, estado="CANCELADA")
        otro = get_user_model().objects.create_user(username="otra_preferencia", email="otra@example.com")
        self.reserva(dias=3, usuario=otro)
        evaluacion = self.evaluacion(regla)
        self.assertFalse(evaluacion["cumplida"])
        self.assertEqual(evaluacion["condiciones"][1]["actual"], 1)
        self.assertEqual(len(evaluacion["evidencia"]["reservas"]), 1)

    def test_sin_reservas_no_hay_favorito(self):
        regla = self.regla()
        self.condicion(regla, "complejo_favorito", self.norte.pk)
        self.condicion(regla, "reservas_complejo_favorito", 1, "GTE")
        evaluacion = self.evaluacion(regla)
        self.assertFalse(evaluacion["cumplida"])
        self.assertIsNone(evaluacion["condiciones"][0]["actual"])

    def test_desempates_conservan_el_criterio_actual(self):
        self.reserva()
        self.reserva(cancha=self.tenis, dias=2)
        regla = self.regla()
        self.condicion(regla, "deporte_favorito", "FUTBOL")
        self.condicion(regla, "reservas_deporte_favorito", 1, "GTE")
        self.condicion(regla, "complejo_favorito", min(self.norte.pk, self.sur.pk))
        self.condicion(regla, "reservas_complejo_favorito", 1, "GTE")
        self.assertTrue(self.evaluacion(regla)["cumplida"])

    def test_admin_y_motor_exigen_minimo_al_seleccionar_preferencia(self):
        regla = self.regla(activa=False)
        FormSet = inlineformset_factory(Regla, CondicionRegla, form=CondicionReglaForm,
            formset=CondicionesReglaFormSet, fields=("metrica", "operador", "valor"), extra=0)
        datos = {"condiciones-TOTAL_FORMS": "1", "condiciones-INITIAL_FORMS": "0",
            "condiciones-0-metrica": "deporte_favorito", "condiciones-0-operador": "EQ", "condiciones-0-valor": "FUTBOL"}
        formset = FormSet(data=datos, instance=regla)
        self.assertFalse(formset.is_valid())
        self.assertTrue(formset.non_form_errors())
        self.condicion(regla, "deporte_favorito", "FUTBOL")
        self.reserva()
        regla.activa = True
        regla.save()
        evaluacion = self.evaluacion(regla)
        self.assertFalse(evaluacion["cumplida"])
        self.assertIn("mínima", evaluacion["error_configuracion"])

    def test_preferencia_asigna_campana_y_guarda_evidencia(self):
        self.reserva()
        self.reserva(dias=2)
        regla = self.regla(permite_promocion=True, accion_sugerida="EVALUAR_DESCUENTO", activa=False)
        self.condicion(regla, "deporte_favorito", "FUTBOL")
        self.condicion(regla, "reservas_deporte_favorito", 2, "GTE")
        ahora = timezone.now()
        Promocion.objects.create(codigo="FUTBOL15", nombre="Fútbol 15", regla_objetivo=regla, tipo_descuento="PORCENTAJE",
            valor_descuento=15, fecha_inicio=ahora-timedelta(days=1), fecha_fin=ahora+timedelta(days=10))
        regla.activa = True
        regla.full_clean()
        regla.save()
        resultado = asignar_promociones_personalizadas(self.usuario)
        self.assertEqual(resultado["nuevas"], 1)
        asignacion = resultado["asignaciones"][0]
        self.assertEqual(asignacion.promocion.codigo, "FUTBOL15")
        self.assertEqual(len(asignacion.evidencia["reservas"]), 2)
        self.assertEqual(asignar_promociones_personalizadas(self.usuario)["nuevas"], 0)

    def test_complejo_eliminado_no_interrumpe_la_evaluacion(self):
        vacio = Complejo.objects.create(nombre="Temporal", ciudad="Quito", direccion="Calle 3")
        regla = self.regla()
        self.condicion(regla, "complejo_favorito", vacio.pk)
        self.condicion(regla, "reservas_complejo_favorito", 1, "GTE")
        vacio.delete()
        self.reserva()
        evaluacion = self.evaluacion(regla)
        self.assertFalse(evaluacion["cumplida"])
        self.assertIn("error", evaluacion["condiciones"][0])
