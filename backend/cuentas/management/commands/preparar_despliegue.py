"""Prepara cuentas ficticias en la base publicada, sin sobrescribirlas al desplegar."""
import os

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError, call_command
from django.db import transaction

from cuentas.models import Usuario


class Command(BaseCommand):
    help = "Crea un administrador inicial y, opcionalmente, los escenarios demo."

    @transaction.atomic
    def handle(self, *args, **options):
        username = os.getenv("DEPLOY_ADMIN_USERNAME", "").strip()
        email = os.getenv("DEPLOY_ADMIN_EMAIL", "").strip().lower()
        password = os.getenv("DEPLOY_ADMIN_PASSWORD", "")
        if any((username, email, password)):
            if not all((username, email, password)):
                raise CommandError("Configura las tres variables DEPLOY_ADMIN_USERNAME, DEPLOY_ADMIN_EMAIL y DEPLOY_ADMIN_PASSWORD.")
            usuario = Usuario.objects.filter(username=username).first()
            if usuario:
                if usuario.email != email or usuario.rol != "ADMIN_PLATAFORMA" or not usuario.is_active:
                    raise CommandError("La cuenta indicada ya existe con otros datos. No se sobrescribirá.")
                self.stdout.write("Administrador existente conservado; su contraseña no se modifica.")
            else:
                usuario = Usuario(username=username, email=email, rol="ADMIN_PLATAFORMA")
                try:
                    validate_password(password, usuario)
                    usuario.set_password(password)
                    usuario.full_clean()
                except ValidationError as error:
                    raise CommandError("; ".join(error.messages)) from error
                usuario.save()
                self.stdout.write(self.style.SUCCESS("Administrador inicial creado."))

        if os.getenv("DEMO_LOAD_DATA", "").lower() not in ("true", "1", "yes"):
            return

        nombres = [f"demo_{nombre}" for nombre in (
            "camila", "mateo", "valentina", "santiago", "luciana", "daniel", "isabella", "nicolas",
        )]
        existentes = list(Usuario.objects.filter(username__in=nombres))
        if existentes:
            if len(existentes) != len(nombres) or any(u.email != f"{u.username}@example.com" for u in existentes):
                raise CommandError("La carga demo está incompleta o sus nombres ya están ocupados. No se sobrescribirá.")
            self.stdout.write("Datos demo existentes conservados; no se duplican ni reinician.")
            return

        demo_password = os.getenv("DEMO_PASSWORD", "")
        if not demo_password:
            raise CommandError("Configura DEMO_PASSWORD para crear los clientes ficticios.")
        try:
            validate_password(demo_password)
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error
        call_command("cargar_datos_demo", password=demo_password, stdout=self.stdout)
