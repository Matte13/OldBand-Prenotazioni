import base64
import hashlib
import hmac
import json
import re
from datetime import date, time, timedelta

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from .booking import SLOTS, BookingError, automatic_reason, cancel_booking, phone_key, save_booking
from .models import Booking, Conversation, Day, Outbox, Receipt, ServiceMode

MENU = "Scrivi PRENOTA per una nuova prenotazione, SPOSTA per cambiarla o CANCELLA per annullarla."


def enqueue(phone, text=None, template=False):
    if template:
        payload = {"type": "template", "template": {"name": settings.WA_TEMPLATE,
            "language": {"code": settings.WA_LANGUAGE}}}
        if settings.WA_QUICK_REPLY:
            payload["template"]["components"] = [{"type": "button", "sub_type": "quick_reply",
                "index": "0", "parameters": [{"type": "payload", "payload": "PRENOTA"}]}]
    else:
        payload = {"type": "text", "text": {"body": text}}
    Outbox.objects.create(phone=phone, payload=payload)


@csrf_exempt
@require_POST
@transaction.atomic
def grandstream(request):
    expected = "Basic " + base64.b64encode(f"{settings.PBX_USER}:{settings.PBX_PASSWORD}".encode()).decode()
    if not settings.PBX_PASSWORD or not hmac.compare_digest(request.headers.get("Authorization", "").encode(), expected.encode()):
        response = JsonResponse({"error": "unauthorized"}, status=401)
        response["WWW-Authenticate"] = 'Basic realm="Old Band"'
        return response
    try:
        event = json.loads(request.body)
        info = event.get("callInfo") or {}
        session = str(info.get("session") or "")
        ivr = str(info.get("action_type") or "")
    except (ValueError, AttributeError):
        return JsonResponse({"error": "invalid payload"}, status=400)
    if event.get("event") == "callDTMF" and str(event.get("eventBody")) == "1" and session and (
            settings.PBX_IVR == ivr or settings.DEBUG and not settings.PBX_IVR):
        try:
            phone = phone_key(str(info.get("caller_num") or ""))
        except BookingError:
            return JsonResponse({"status": 0})
        if phonenumbers_mobile(phone):
            key = "pbx:" + hashlib.sha256(session.encode()).hexdigest()
            mode = ServiceMode.locked()
            _, new = Receipt.objects.get_or_create(key=key)
            if new and not mode.manual_only:
                enqueue(phone, template=True)
    return JsonResponse({"status": 0})


def phonenumbers_mobile(phone):
    from phonenumbers import PhoneNumberType, number_type, parse
    return number_type(parse(phone)) in (PhoneNumberType.MOBILE, PhoneNumberType.FIXED_LINE_OR_MOBILE)


def active(phone):
    today = timezone.localdate()
    now = timezone.localtime().time()
    return Booking.objects.filter(phone=phone, cancelled=False, day_id__gte=today).exclude(
        day_id=today, slot__lte=now).order_by("day_id", "slot", "id")


def respond(chat, message):
    message = message.strip()
    command = message.casefold()
    state, data = chat.state, chat.data
    if command in ("prenota", "start", "inizia", "annulla", "menu", "sposta", "cancella"):
        if command in ("annulla", "menu"):
            chat.state, chat.data = "menu", {}
            return MENU
        if command in ("sposta", "cancella"):
            options = list(active(chat.phone)[:12])
            if not options:
                chat.state, chat.data = "menu", {}
                return "Non trovo prenotazioni future per questo numero. " + MENU
            chat.state, chat.data = "select", {"operation": command, "ids": [b.pk for b in options]}
            return "Scrivi il numero della prenotazione:\n" + "\n".join(
                f"{i}. {b.day_id:%d/%m/%Y} alle {b.slot:%H:%M}, {b.guests} persone"
                for i, b in enumerate(options, 1))
        chat.state, chat.data = "date", {}
        return "Per quale giorno? Scrivi OGGI, DOMANI oppure GG/MM/AAAA."
    if state == "select":
        if not message.isdecimal() or len(message) > 2 or not 1 <= int(message) <= len(data["ids"]):
            return "Scrivi uno dei numeri mostrati, oppure MENU."
        b = active(chat.phone).filter(pk=data["ids"][int(message)-1]).first()
        if not b:
            chat.state, chat.data = "menu", {}
            return "La prenotazione non è più attiva. " + MENU
        data["booking_id"] = b.pk
        if data["operation"] == "cancella":
            chat.state = "cancel_confirm"
            return f"Confermi la cancellazione del {b.day_id:%d/%m/%Y} alle {b.slot:%H:%M}? Scrivi SÌ oppure MENU."
        data.update(name=b.name, guests=b.guests, notes=b.notes)
        chat.state = "date"
        return "Indica il nuovo giorno, con OGGI, DOMANI oppure GG/MM/AAAA."
    if state == "cancel_confirm":
        if command not in ("sì", "si"):
            return "Scrivi SÌ per cancellare, oppure MENU per mantenere la prenotazione."
        result = active(chat.phone).filter(pk=data["booking_id"]).exists() and cancel_booking(data["booking_id"], chat.phone)
        chat.state, chat.data = "menu", {}
        return "Prenotazione cancellata." if result else "La prenotazione non è più attiva."
    if state == "date":
        try:
            today = timezone.localdate()
            if command in ("oggi", "domani"):
                selected = today + timedelta(days=int(command == "domani"))
            else:
                d, m, y = map(int, message.split("/"))
                selected = date(y, m, d)
            if selected < today:
                raise ValueError
        except ValueError:
            return "Inserisci una data futura o di oggi in formato GG/MM/AAAA."
        data["date"] = selected.isoformat()
        if "guests" in data:
            return offer_slots(chat)
        chat.state = "guests"
        return "Quante persone siete?"
    if state == "guests":
        if not re.fullmatch(r"[0-9]{1,2}", message) or not 1 <= int(message) <= 12:
            return "Inserisci un numero da 1 a 12. Per un gruppo più grande, contatta il locale."
        data["guests"] = int(message)
        return offer_slots(chat)
    if state == "slot":
        if message not in data["slots"]:
            return "Scrivi uno degli orari indicati, oppure MENU."
        data["slot"] = message
        if "name" in data:
            return confirm_prompt(chat)
        chat.state = "name"
        return "A che nome prenoto?"
    if state == "name":
        if not 1 <= len(message) <= 100:
            return "Inserisci un nome da 1 a 100 caratteri."
        data["name"] = message
        chat.state = "notes"
        return "Vuoi aggiungere note? Scrivi la nota oppure NO."
    if state == "notes":
        if len(message) > 1000:
            return "La nota può avere al massimo 1.000 caratteri."
        data["notes"] = "" if command == "no" else message
        return confirm_prompt(chat)
    if state == "confirm":
        if command not in ("sì", "si"):
            return "Scrivi SÌ per confermare, oppure MENU."
        booking_id = data.get("booking_id")
        if booking_id and not active(chat.phone).filter(pk=booking_id).exists():
            chat.state, chat.data = "menu", {}
            return "La prenotazione non è più attiva."
        try:
            b = save_booking(date=date.fromisoformat(data["date"]), slot=time.fromisoformat(data["slot"]),
                name=data["name"], phone=chat.phone, guests=data["guests"], notes=data["notes"], booking_id=booking_id)
        except BookingError as err:
            if str(err).startswith("Esiste già"):
                chat.state, chat.data = "menu", {}
                return f"Hai già una prenotazione confermata per il {date.fromisoformat(data['date']):%d/%m/%Y} alle {data['slot']}."
            return f"{err} " + offer_slots(chat)
        chat.state, chat.data = "menu", {}
        return (f"Prenotazione confermata per il {b.day_id:%d/%m/%Y} alle {b.slot:%H:%M}, "
                f"{b.guests} persone. Ti chiediamo di arrivare puntuale e di avvisarci appena possibile "
                "in caso di rinuncia. Grazie, a presto! Per modificare o cancellare, scrivi SPOSTA o CANCELLA.")
    return MENU


def offer_slots(chat):
    data = chat.data
    selected = date.fromisoformat(data["date"])
    day = Day.objects.filter(date=selected).first() or Day(date=selected)
    bookings = list(Booking.objects.filter(day_id=selected, cancelled=False).exclude(pk=data.get("booking_id")))
    options = [slot.strftime("%H:%M") for slot in SLOTS if not automatic_reason(day, slot, data["guests"], bookings)]
    if not options:
        chat.state = "date"
        return "Non ci sono fasce disponibili. Indica un altro giorno (GG/MM/AAAA) oppure scrivi MENU."
    chat.state, data["slots"] = "slot", options
    return "Scegli un orario e scrivilo qui: " + ", ".join(options) + "."


def confirm_prompt(chat):
    chat.state = "confirm"
    data = chat.data
    return (f"Confermi il {date.fromisoformat(data['date']):%d/%m/%Y} alle {data['slot']} "
            f"per {data['guests']} persone, a nome {data['name']}? Scrivi SÌ oppure MENU.")


@transaction.atomic
def receive_message(incoming):
    ident = incoming.get("id")
    if not ident:
        return
    try:
        phone = phone_key("+" + str(incoming["from"]).lstrip("+"))
    except (BookingError, KeyError):
        return
    content = (incoming.get("text") or {}).get("body") or (incoming.get("button") or {}).get("payload")
    interactive = incoming.get("interactive") or {}
    if not content:
        content = (interactive.get("button_reply") or interactive.get("list_reply") or {}).get("id")
    if not isinstance(content, str):
        return
    mode = ServiceMode.locked()
    _, new = Receipt.objects.get_or_create(key="wa:" + hashlib.sha256(ident.encode()).hexdigest())
    if not new or mode.manual_only:
        return
    Conversation.objects.get_or_create(phone=phone)
    chat = Conversation.objects.select_for_update().get(phone=phone)
    if timezone.now() - chat.updated > timedelta(hours=24):
        chat.state, chat.data = "menu", {}
    reply = respond(chat, content)
    chat.save()
    enqueue(phone, text=reply)


@csrf_exempt
@require_http_methods(["GET", "POST"])
def whatsapp(request):
    if request.method == "GET":
        if settings.WA_VERIFY and request.GET.get("hub.mode") == "subscribe" and hmac.compare_digest(
                request.GET.get("hub.verify_token", "").encode(), settings.WA_VERIFY.encode()):
            return HttpResponse(request.GET.get("hub.challenge", ""), content_type="text/plain")
        return HttpResponse(status=403)
    expected = "sha256=" + hmac.new(settings.WA_SECRET.encode(), request.body, hashlib.sha256).hexdigest()
    if not settings.WA_SECRET or not hmac.compare_digest(request.headers.get("X-Hub-Signature-256", "").encode(), expected.encode()):
        return HttpResponse(status=403)
    try:
        payload = json.loads(request.body)
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                if str(value.get("metadata", {}).get("phone_number_id")) != settings.WA_PHONE_ID:
                    continue
                for incoming in value.get("messages", []):
                    receive_message(incoming)
    except (ValueError, AttributeError, TypeError):
        return HttpResponse(status=400)
    return JsonResponse({"status": "ok"})
