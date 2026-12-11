import os
from django.conf import settings
from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Crea l'amministratore iniziale se non esiste."

    def handle(self, *args, **options):
        User = get_user_model()
        name = os.getenv("ADMIN_USERNAME", "admin")
        if User.objects.filter(username=name).exists():
            return
        password = os.getenv("ADMIN_PASSWORD") or ("admin" if settings.DEBUG else "")
        if not settings.DEBUG:
            try:
                password_validation.validate_password(password, User(username=name))
            except ValidationError as err:
                raise CommandError(" ".join(err.messages)) from err
        User.objects.create_superuser(username=name, email="", password=password)
        self.stdout.write(f"Amministratore creato: {name}")
