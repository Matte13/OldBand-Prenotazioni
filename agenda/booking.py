from datetime import datetime, time, timedelta
from unicodedata import normalize

import phonenumbers
from django.db import transaction
from django.utils import timezone

from .models import Booking, Day

SLOTS = tuple(time(19 + i // 4, i % 4 * 15) for i in range(14))
NIGHT_LIMIT = 110
SLOT_LIMIT = 20
GROUP_LIMIT = 12
LARGE_GROUP = 10
CLOSE_GROUP_LIMIT = 8


class BookingError(ValueError):
    pass


def phone_key(raw):
    try:
        number = phonenumbers.parse(raw, "IT")
        if phonenumbers.is_valid_number(number):
            return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException:
        pass
    raise BookingError("Inserisci un numero di telefono valido.")


def automatic_reason(day, slot, guests, bookings, now=None):
    if day.closed:
        return "Il locale è chiuso in questa data."
    start = timezone.make_aware(datetime.combine(day.date, slot))
    if (now or timezone.now()) > start - timedelta(minutes=15):
        return "La fascia non è più prenotabile."
    index = SLOTS.index(slot)
    prior = SLOTS[max(0, index - 2):index]
    crowded = len(prior) == 2 and all(
        any(b.slot == s and b.guests >= LARGE_GROUP for b in bookings) for s in prior)
    if guests > (CLOSE_GROUP_LIMIT if crowded else GROUP_LIMIT):
        return "Il gruppo supera il limite per questa fascia."
    same = [b for b in bookings if b.slot == slot]
    if guests >= LARGE_GROUP and any(b.guests >= LARGE_GROUP for b in same):
        return "In questa fascia è già presente una tavolata."
    if sum(b.guests for b in same) + guests > SLOT_LIMIT:
        return "La fascia non ha abbastanza posti."
    if sum(b.guests for b in bookings) + guests > NIGHT_LIMIT:
        return "La serata non ha abbastanza posti."
    return ""


@transaction.atomic
def save_booking(*, date, slot, name, phone, guests, notes="", booking_id=None, override=False):
    name = name.strip()
    phone = phone_key(phone)
    if not name or len(name) > 100 or not 1 <= guests <= 32767 or slot not in SLOTS or len(notes) > 1000:
        raise BookingError("Controlla nome, fascia e numero di persone.")
    previous = Booking.objects.filter(pk=booking_id, cancelled=False).values_list("day_id", flat=True).first() if booking_id else None
    if booking_id and previous is None:
        raise BookingError("La prenotazione non è più attiva.")
    for d in sorted({date, previous} - {None}):
        Day.objects.get_or_create(date=d)
        Day.objects.select_for_update().get(date=d)
    day = Day.objects.get(date=date)
    booking = Booking.objects.filter(pk=booking_id, cancelled=False, day_id=previous).first() if booking_id else Booking()
    if booking is None:
        raise BookingError("La prenotazione è stata modificata. Riaprila e riprova.")
    others = list(Booking.objects.filter(day=day, cancelled=False).exclude(pk=booking_id))
    key = normalize("NFKC", " ".join(name.split())).casefold()
    if any(b.slot == slot and b.name_key == key and b.phone == phone for b in others):
        raise BookingError("Esiste già una prenotazione con questo nome e numero nella fascia.")
    if day.closed:
        raise BookingError("Il locale è chiuso in questa data.")
    if not override and (reason := automatic_reason(day, slot, guests, others)):
        raise BookingError(reason)
    booking.day, booking.slot, booking.name, booking.name_key = day, slot, name, key
    booking.phone, booking.guests, booking.notes = phone, guests, notes.strip()
    booking.save()
    return booking


@transaction.atomic
def cancel_booking(booking_id, phone=None):
    matches = Booking.objects.filter(pk=booking_id, cancelled=False)
    if phone:
        matches = matches.filter(phone=phone)
    day = matches.values_list("day_id", flat=True).first()
    if day is None:
        return False
    Day.objects.select_for_update().get(date=day)
    return bool(matches.filter(day_id=day).update(cancelled=True))
