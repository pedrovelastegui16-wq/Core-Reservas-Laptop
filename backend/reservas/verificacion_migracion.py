"""Comprobaciones de esquema y concurrencia para ejecutar en una BD desechable.

Se ejecutan explícitamente con el runner de Django; no reutilizar --keepdb:
TransactionTestCase limpia los datos iniciales al terminar.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

from django.db import connection, connections
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


class VerificacionMigracionTests(TransactionTestCase):
    def test_conserva_registros_antiguos_y_campanas_sin_regla(self):
        anterior = ('reservas', '0007_promocion_regla_objetivo')
        nueva = ('reservas', '0009_condiciones_preferencias')
        executor = MigrationExecutor(connection)
        executor.migrate([anterior])
        apps = executor.loader.project_state([anterior]).apps
        ahora = timezone.now()
        try:
            Usuario = apps.get_model('cuentas', 'Usuario')
            Promocion = apps.get_model('reservas', 'Promocion')
            Recomendacion = apps.get_model('reservas', 'Recomendacion')
            Asignacion = apps.get_model('reservas', 'AsignacionPromocion')
            Ejecucion = apps.get_model('reservas', 'EjecucionRegla')
            usuario = Usuario.objects.create(username='migrado', email='migrado@example.com', rol='CLIENTE')
            recomendacion = Recomendacion.objects.create(cliente=usuario, regla='R01', categoria='PRECIO',
                titulo='Conservar', motivo='Histórico', accion_sugerida='EVALUAR_DESCUENTO', prioridad=2, vence_en=ahora+timedelta(days=3))
            campana = Promocion.objects.create(codigo='ANTIGUA', nombre='Anterior', regla_objetivo='R01',
                tipo_descuento='PORCENTAJE', valor_descuento=10, fecha_inicio=ahora-timedelta(days=1), fecha_fin=ahora+timedelta(days=30))
            sin_regla = Promocion.objects.create(codigo='SINREGLA', nombre='General', regla_objetivo='',
                tipo_descuento='MONTO_FIJO', valor_descuento=5, fecha_inicio=ahora-timedelta(days=1), fecha_fin=ahora+timedelta(days=30))
            asignacion = Asignacion.objects.create(cliente=usuario, promocion=campana, recomendacion=recomendacion)
            ejecucion = Ejecucion.objects.create(cliente=usuario, regla='R01', cumplida=True, detalle='Antes', recomendacion=recomendacion)
            executor = MigrationExecutor(connection)
            executor.migrate([nueva])
            apps = executor.loader.project_state([nueva]).apps
            self.assertEqual(apps.get_model('reservas', 'Recomendacion').objects.get(pk=recomendacion.pk).regla_id, 'R01')
            self.assertEqual(apps.get_model('reservas', 'AsignacionPromocion').objects.get(pk=asignacion.pk).regla_origen_id, 'R01')
            self.assertIsNone(apps.get_model('reservas', 'Promocion').objects.get(pk=sin_regla.pk).regla_objetivo_id)
            self.assertTrue(apps.get_model('reservas', 'EjecucionRegla').objects.get(pk=ejecucion.pk).evaluacion['migrada'])
            self.assertEqual(apps.get_model('reservas', 'Regla').objects.filter(activa=True).count(), 4)
        finally:
            MigrationExecutor(connection).migrate([nueva])


class VerificacionConcurrenciaTests(TransactionTestCase):
    def test_dos_actualizaciones_simultaneas_no_duplican_beneficios(self):
        from cuentas.models import Usuario
        from complejos.models import Complejo, Cancha
        from reservas.models import Regla, CondicionRegla, Reserva, Encuesta, RespuestaEncuesta, Promocion, AsignacionPromocion
        from reservas.services.asignacion_promociones import asignar_promociones_personalizadas
        usuario = Usuario.objects.create_user(username='concurrente', email='concurrente@example.com')
        regla = Regla.objects.create(codigo='CONCURRENTE', nombre='Concurrente', categoria='PRECIO', titulo_recomendacion='Descuento',
            mensaje='Gracias', accion_sugerida='EVALUAR_DESCUENTO', permite_promocion=True)
        CondicionRegla.objects.create(regla=regla, metrica='ultimo_motivo', operador='EQ', valor='PRECIO')
        complejo = Complejo.objects.create(nombre='Concurrente', ciudad='Quito', direccion='Calle 1')
        cancha = Cancha.objects.create(complejo=complejo, nombre='Cancha', deporte='FUTBOL', capacidad=14)
        ahora = timezone.now()
        reserva = Reserva.objects.create(cliente=usuario, cancha=cancha, inicio=ahora-timedelta(days=2), fin=ahora-timedelta(days=2,hours=-1),
            estado='CANCELADA', total=Decimal('40'), clave_solicitud=uuid4(), cancelable_hasta=ahora-timedelta(days=3))
        encuesta = Encuesta.objects.create(reserva=reserva, tipo='CANCELACION')
        RespuestaEncuesta.objects.create(encuesta=encuesta, motivo_cancelacion='PRECIO', hubiera_evitado='DESCUENTO')
        for codigo in ('CONC_A', 'CONC_B'):
            Promocion.objects.create(codigo=codigo, nombre=codigo, regla_objetivo=regla, tipo_descuento='PORCENTAJE',
                valor_descuento=10, fecha_inicio=ahora-timedelta(days=1), fecha_fin=ahora+timedelta(days=30))
        barrera = Barrier(2)
        def actualizar():
            try:
                cliente = Usuario.objects.get(pk=usuario.pk)
                barrera.wait(timeout=10)
                return asignar_promociones_personalizadas(cliente)['nuevas']
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            resultados = list(pool.map(lambda _: actualizar(), range(2)))
        self.assertEqual(sum(resultados), 1)
        self.assertEqual(AsignacionPromocion.objects.filter(cliente=usuario).count(), 1)
