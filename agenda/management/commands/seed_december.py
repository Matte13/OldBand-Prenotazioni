from datetime import date

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from agenda.booking import SLOTS
from agenda.models import Booking, Day

FIRST_NAMES = ("Marta", "Luca", "Anna", "Pietro", "Eva", "Giulia", "Dario", "Nina", "Elisa", "Marco")
LAST_NAMES = ("Rossi", "Bianchi", "Villa", "Riva", "Ferro", "Leoni", "Conti", "Sala", "Costa", "Greco")
BUSY_SLOTS = (2, 4, 5, 1, 3, 6, 0, 7, 8, 9, 10, 11, 12, 13)


class Command(BaseCommand):
    help = "Popola l'archivio locale separato con prenotazioni fittizie di dicembre 2026."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.SAMPLE_DATA or not settings.DEBUG or "sqlite3" not in settings.DATABASES["default"]["ENGINE"]:
            raise CommandError("Imposta OLD_BAND_SAMPLE=1 per usare l'archivio SQLite separato.")
        created = 0
        for number in range(1, 32):
            day, new = Day.objects.get_or_create(date=date(2026, 12, number), defaults={"closed": number == 31})
            if not new or day.closed:
                continue
            base = 40 if number <= 13 else 65 if number <= 20 else 90
            total = base + (number % 5) * 2
            teams = (4, 3, 4, 3, 4) if base == 90 else (4, 3, 4) if base == 65 else (3, 2)
            records = []
            for slot_index in BUSY_SLOTS:
                for size in teams:
                    if total == 0:
                        break
                    guests = min(total, size)
                    i = len(records)
                    name = f"{FIRST_NAMES[(i+number) % 10]} {LAST_NAMES[(i//10+number) % 10]}"
                    records.append(Booking(day=day, slot=SLOTS[slot_index], name=name,
                        name_key=name.casefold(), phone=f"+447700900{i:03d}", guests=guests))
                    total -= guests
                if total == 0:
                    break
            Booking.objects.bulk_create(records)
            created += len(records)
        self.stdout.write(self.style.SUCCESS(f"Dicembre 2026: {created} prenotazioni fittizie aggiunte."))
