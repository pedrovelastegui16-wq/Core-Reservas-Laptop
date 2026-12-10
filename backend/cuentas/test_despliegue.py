"""Comprueba que el arranque de la demo no sobrescriba cuentas ni repita datos."""
from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import TestCase

from cuentas.models import Usuario


class PrepararDespliegueTests(TestCase):
    def setUp(self):
        entorno = {
            "DEPLOY_ADMIN_USERNAME": "", "DEPLOY_ADMIN_EMAIL": "",
            "DEPLOY_ADMIN_PASSWORD": "", "DEMO_LOAD_DATA": "false", "DEMO_PASSWORD": "",
        }
        self.entorno = patch.dict("os.environ", entorno)
        self.entorno.start()
        self.addCleanup(self.entorno.stop)

    def ejecutar(self):
        call_command("preparar_despliegue", stdout=StringIO())

    def datos_admin(self):
        return patch.dict("os.environ", {
            "DEPLOY_ADMIN_USERNAME": "admin_prueba",
            "DEPLOY_ADMIN_EMAIL": "admin_prueba@example.com",
            "DEPLOY_ADMIN_PASSWORD": "Inicio-Demo-7834!",
        })

    def test_sin_variables_no_crea_cuentas(self):
        self.ejecutar()
        self.assertEqual(Usuario.objects.count(), 0)

    def test_admin_tiene_acceso_y_no_se_reinicia_su_password(self):
        with self.datos_admin():
            self.ejecutar()
            admin = Usuario.objects.get(username="admin_prueba")
            self.assertTrue(admin.is_staff)
            self.assertEqual(admin.rol, "ADMIN_PLATAFORMA")
            self.assertTrue(admin.check_password("Inicio-Demo-7834!"))
            admin.set_password("Cambiada-Despues-5719!")
            admin.save()
            self.ejecutar()
            admin.refresh_from_db()
            self.assertTrue(admin.check_password("Cambiada-Despues-5719!"))
            self.assertEqual(Usuario.objects.count(), 1)

    def test_credenciales_incompletas_no_crean_admin(self):
        with patch.dict("os.environ", {"DEPLOY_ADMIN_USERNAME": "incompleto"}):
            with self.assertRaises(CommandError):
                self.ejecutar()
        self.assertFalse(Usuario.objects.exists())

    def test_no_convierte_un_cliente_existente_en_admin(self):
        cliente = Usuario.objects.create_user(
            username="admin_prueba", email="admin_prueba@example.com", password="Cliente-7834!",
        )
        with self.datos_admin(), self.assertRaises(CommandError):
            self.ejecutar()
        cliente.refresh_from_db()
        self.assertEqual(cliente.rol, "CLIENTE")
        self.assertFalse(cliente.is_staff)

    def test_error_demo_revierte_creacion_admin(self):
        with self.datos_admin(), patch.dict("os.environ", {"DEMO_LOAD_DATA": "true"}):
            with self.assertRaises(CommandError):
                self.ejecutar()
        self.assertFalse(Usuario.objects.exists())

    def test_demo_real_se_carga_una_vez_y_conserva_actividad(self):
        from reservas.models import Reserva, Promocion

        with patch.dict("os.environ", {"DEMO_LOAD_DATA": "true", "DEMO_PASSWORD": "Clientes-Demo-7834!"}):
            self.ejecutar()
            self.assertEqual(Usuario.objects.filter(username__startswith="demo_").count(), 8)
            reservas = Reserva.objects.count()
            promociones = Promocion.objects.count()
            self.assertGreater(reservas, 0)
            self.assertGreater(promociones, 0)
            self.ejecutar()
            self.assertEqual(Reserva.objects.count(), reservas)
            self.assertEqual(Promocion.objects.count(), promociones)
            self.assertEqual(Usuario.objects.filter(username__startswith="demo_").count(), 8)
