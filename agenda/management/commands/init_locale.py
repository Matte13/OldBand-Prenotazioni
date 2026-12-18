from getpass import getpass

from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Crea gli account mancanti del locale."

    def handle(self, **options):
        User = get_user_model()
        for name in ("claudio", "papa", "staff"):
            if User.objects.filter(username=name).exists():
                self.stdout.write(f"{name} già presente, verifica i permessi in /admin/")
                continue
            user = User(username=name, is_staff=name == "claudio")
            password = getpass(f"Nuova password per {name}: ")
            if password != getpass("Ripeti password: "):
                raise CommandError("Le password non coincidono.")
            try:
                password_validation.validate_password(password, user)
            except ValidationError as error:
                raise CommandError(" ".join(error.messages)) from error
            user.set_password(password)
            with transaction.atomic():
                user.save()
                if name == "papa":
                    group, _ = Group.objects.get_or_create(name="Consultazione")
                    user.groups.add(group)
            self.stdout.write(f"Creato {name}")
