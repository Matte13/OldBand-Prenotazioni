"""Run through manage.py shell on the booking server."""
import os
from datetime import date

from django.db import transaction

from agenda.booking import SLOTS
from agenda.management.commands.seed_december import FIRST_NAMES, LAST_NAMES
from agenda.models import Booking, Day

MARK = "[TEST-DIC26] "


@transaction.atomic
def december():
    if os.getenv("REMOVE_DECEMBER_TEST") == "1":
        samples = Booking.objects.filter(name__startswith=MARK, notes="Prova dicembre 2026",
                                         phone__startswith="+447700900")
        print("Prenotazioni di prova rimosse:", samples.delete()[0])
        return

    created = 0
    for number in range(1, 32):
        day, _ = Day.objects.get_or_create(date=date(2026, 12, number))
        day = Day.objects.select_for_update().get(pk=day.pk)
        if day.closed or Booking.objects.filter(day=day, cancelled=False).exists():
            continue
        target = 40 if number <= 13 else 65 if number <= 20 else 90
        remaining = target + number % 5 * 2
        records = []
        for index in range(42):
            if not remaining:
                break
            slot = SLOTS[(index + number) % len(SLOTS)]
            guests = min(remaining, (2, 4, 3, 5, 2)[index % 5])
            first = FIRST_NAMES[(index + number) % 10]
            last = LAST_NAMES[(index // 10 + number) % 10]
            name = f"{MARK}{first} {last}"
            records.append(Booking(day=day, slot=slot, name=name, name_key=name.casefold(),
                                   phone=f"+447700900{index:03d}", guests=guests,
                                   notes="Prova dicembre 2026"))
            remaining -= guests
        Booking.objects.bulk_create(records)
        created += len(records)
    print("Prenotazioni di prova aggiunte:", created)


december()
