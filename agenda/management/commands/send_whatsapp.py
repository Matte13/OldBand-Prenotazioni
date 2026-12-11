import json
import re
import time
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from agenda.continuity import service_dispatch_lock
from agenda.models import Outbox, ServiceMode


class Command(BaseCommand):
    help = "Elabora la coda WhatsApp. In modalità disattivata lascia i messaggi in attesa."

    def handle(self, *args, **options):
        if not re.fullmatch(r"v\d+\.\d+", settings.WA_GRAPH_VERSION) or (
                settings.WA_ENABLED and not settings.WA_PHONE_ID.isdecimal()):
            raise CommandError("Configurazione Graph non valida")
        while True:
            if not settings.WA_ENABLED or not self.send_one():
                time.sleep(2)

    @staticmethod
    @transaction.atomic
    def claim():
        job = Outbox.objects.select_for_update(skip_locked=True).filter(status="pending",
            available__lte=timezone.now()).order_by("pk").first()
        if job:
            job.status = "sending"
            job.attempts += 1
            job.save(update_fields=["status", "attempts"])
        return job

    def send_one(self):
        with service_dispatch_lock():
            if ServiceMode.is_manual():
                return False
            return self.dispatch()

    def dispatch(self):
        job = self.claim()
        if not job:
            return False
        url = f"https://graph.facebook.com/{settings.WA_GRAPH_VERSION}/{settings.WA_PHONE_ID}/messages"
        payload = {"messaging_product": "whatsapp", "to": job.phone.lstrip("+"), **job.payload}
        status, delay = "sent", 0
        if job.created < timezone.now() - timedelta(minutes=15):
            status = "expired"
        else:
            try:
                request = Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json",
                    "Authorization": "Bearer " + settings.WA_TOKEN})
                with urlopen(request, timeout=12) as result:
                    if not json.load(result).get("messages"):
                        status = "uncertain"
            except HTTPError as err:
                if err.code == 429 and job.attempts < 5:
                    status, delay = "pending", min(120, 10 * 2 ** job.attempts)
                else:
                    status = "uncertain" if err.code >= 500 else "failed"
            except (URLError, TimeoutError, ValueError):
                status = "uncertain"
        Outbox.objects.filter(pk=job.pk).update(status=status, available=timezone.now() + timedelta(seconds=delay))
        if status != "sent":
            self.stderr.write(f"WhatsApp record {job.pk}: {status}")
        return True
