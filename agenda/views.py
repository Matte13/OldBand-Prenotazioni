import calendar
from collections import Counter
import io
from itertools import groupby
from datetime import date, timedelta
from xml.sax.saxutils import escape

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Sum
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .booking import NIGHT_LIMIT, SLOT_LIMIT, SLOTS, BookingError, cancel_booking, save_booking
from .continuity import set_manual_mode
from .models import Booking, Day, ServiceMode

MONTHS = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()
WEEKDAYS = ("Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom")


def viewer(request):
    if not hasattr(request, "_agenda_viewer"):
        user = request.user
        request._agenda_viewer = user.is_authenticated and user.groups.filter(name="Consultazione").exists()
    return request._agenda_viewer


def record_action(request, booking, flag, description):
    LogEntry.objects.log_actions(
        user_id=request.user.pk, queryset=[booking],
        action_flag=flag, change_message=description,
    )


def version_context(request):
    return {"viewer": viewer(request), "app_version": settings.VERSION, "sample_data": settings.SAMPLE_DATA,
        "manual_only": request.user.is_authenticated and ServiceMode.is_manual()}


def nav_date(value):
    try:
        parsed = date.fromisoformat(value)
        return parsed if 1900 <= parsed.year <= 9998 else timezone.localdate()
    except (ValueError, TypeError):
        return timezone.localdate()


def month_offset(day, delta):
    y, m = divmod(day.year * 12 + day.month - 1 + delta, 12)
    return date(y, m + 1, 1)


def calendar_url(day, mode="day"):
    return reverse("calendar") + f"?view={mode}&date={day.isoformat()}"


def occupancy(guests, capacity, closed=False):
    ratio = 100 * guests / capacity
    status = "closed" if closed else "high" if ratio > 75 else "mid" if ratio >= 50 else "low"
    return {"percent": ratio, "status": status}


@login_required
@never_cache
def agenda(request):
    day = nav_date(request.GET.get("date"))
    mode = request.GET.get("view", "day")
    if mode not in ("year", "month", "week", "day"):
        mode = "day"
    first = day.replace(day=1)
    if mode == "year":
        start, end = date(day.year, 1, 1), date(day.year, 12, 31)
        prev, following = day.replace(year=day.year-1, month=1, day=1), day.replace(year=day.year+1, month=1, day=1)
        title = str(day.year)
    elif mode == "month":
        start, end = first, month_offset(day, 1) - timedelta(days=1)
        prev, following = month_offset(day, -1), month_offset(day, 1)
        title = f"{MONTHS[day.month-1].capitalize()} {day.year}"
    elif mode == "week":
        start = day - timedelta(days=day.weekday())
        end = start + timedelta(days=6)
        prev, following = start - timedelta(days=7), start + timedelta(days=7)
        title = f"{start:%d/%m} – {end:%d/%m/%Y}"
    else:
        start = end = day
        prev, following = day - timedelta(days=1), day + timedelta(days=1)
        title = f"{day.day} {MONTHS[day.month-1]} {day.year}"
    closed = set(Day.objects.filter(date__range=(start, end), closed=True).values_list("date", flat=True))
    groups = {}
    for b in Booking.objects.filter(day_id__gte=start, day_id__lte=end, cancelled=False):
        groups.setdefault(b.day_id, {}).setdefault(b.slot, []).append(b)

    def info(d):
        bookings = groups.get(d, {})
        total = sum(b.guests for g in bookings.values() for b in g)
        return {"date": d, "count": total, **occupancy(total, NIGHT_LIMIT, d in closed),
                "closed": d in closed, "href": calendar_url(d), "week_href": calendar_url(d, "week"),
                "bookings": bookings}

    def month_grid(month):
        return [[info(d) if d.month == month else None for d in row]
                for row in calendar.Calendar().monthdatescalendar(day.year, month)]

    data = {"mode": mode, "day": day, "title": title, "weekdays": WEEKDAYS, "current": info(day),
        "navigation": [(label, calendar_url(day, view), view == mode) for view, label in
                       [("year", "Anno"), ("month", "Mese"), ("week", "Settimana"), ("day", "Giorno")]],
        "previous": calendar_url(prev, mode), "following": calendar_url(following, mode),
        "today": calendar_url(timezone.localdate(), mode)}
    if mode == "year":
        data["months"] = [(MONTHS[m-1], calendar_url(date(day.year,m,1),"month"), month_grid(m)) for m in range(1,13)]
    elif mode == "month":
        data["grid"] = month_grid(day.month)
    else:
        days = [info(start + timedelta(days=i)) for i in range((end-start).days+1)]
        data["days"] = days
        data["rows"] = []
        for slot in SLOTS:
            cells = []
            for entry in days:
                items = entry["bookings"].get(slot, [])
                total = sum(b.guests for b in items)
                cells.append({"date": entry["date"], "items": items, "total": total,
                              "closed": entry["closed"], **occupancy(total, SLOT_LIMIT, entry["closed"]),
                              "href": f'{entry["href"]}#fascia-{slot:%H%M}'})
            data["rows"].append((slot, cells))
    return render(request, "agenda.html", data)


@login_required
def statistics(request):
    if not (viewer(request) or request.user.is_staff):
        raise Http404

    day = nav_date(request.GET.get("date")).replace(day=1)
    monthly = request.GET.get("view") == "month"
    start = day if monthly else day.replace(month=1)
    stop = month_offset(start, 1 if monthly else 12)

    def report_url(d, month=monthly):
        mode = "month" if month else "year"
        return f'{reverse("statistics")}?view={mode}&date={d.isoformat()}'

    closed = set(Day.objects.filter(date__gte=start, date__lt=stop, closed=True).values_list("date", flat=True))
    totals = {
        row["day_id"]: (row["bookings"], row["guests"])
        for row in Booking.objects.filter(day_id__gte=start, day_id__lt=stop, cancelled=False)
        .order_by().values("day_id").annotate(bookings=Count("pk"), guests=Sum("guests"))
    }
    summary = Counter()
    periods = []
    cursor = start
    while cursor < stop:
        if monthly:
            boundary = min(stop, cursor + timedelta(days=7 - cursor.weekday()))
            last = boundary - timedelta(days=1)
            label = f"{cursor.day:02d}–{last.day:02d} {MONTHS[start.month - 1][:3]}" if cursor != last else f"{cursor.day:02d} {MONTHS[start.month - 1][:3]}"
            href = calendar_url(cursor, "week")
        else:
            boundary = month_offset(cursor, 1)
            label = MONTHS[cursor.month - 1].capitalize()
            href = report_url(cursor, month=True)
        period = Counter()
        for index in range((boundary - cursor).days):
            current = cursor + timedelta(days=index)
            count, guests = totals.get(current, (0, 0))
            period.update(bookings=count, guests=guests)
            if current not in closed:
                period.update(open_days=1, open_guests=guests)
        summary.update(period)
        capacity = period["open_days"] * NIGHT_LIMIT
        percent = 100 * period["open_guests"] / capacity if capacity else None
        periods.append({"label": label, "href": href, **period, "percent": percent,
                        "fill_width": round(min(percent or 0, 100))})
        cursor = boundary

    max_bookings = max(1, *(item["bookings"] for item in periods))
    for item in periods:
        item["booking_width"] = round(100 * item["bookings"] / max_bookings)
    capacity = summary["open_days"] * NIGHT_LIMIT
    return render(request, "statistics.html", {
        "title": f"{MONTHS[day.month - 1].capitalize()} {day.year}" if monthly else str(day.year),
        "monthly": monthly, "periods": periods,
        "bookings": summary["bookings"], "guests": summary["guests"], "open_days": summary["open_days"],
        "percent": 100 * summary["open_guests"] / capacity if capacity else None,
        "previous": report_url(month_offset(start, -1 if monthly else -12)),
        "following": report_url(stop), "today": report_url(timezone.localdate()),
        "annual_url": report_url(day, month=False), "monthly_url": report_url(day, month=True),
        "calendar_href": calendar_url(start, "month" if monthly else "year"),
    })


class BookingForm(forms.Form):
    name = forms.CharField(label="Nome", max_length=100)
    phone = forms.CharField(label="Telefono", max_length=35)
    guests = forms.IntegerField(label="Persone", min_value=1, max_value=32767)
    date = forms.DateField(label="Giorno", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    slot = forms.TypedChoiceField(label="Fascia oraria", choices=[(x.strftime("%H:%M"), x.strftime("%H:%M")) for x in SLOTS],
        coerce=lambda x: SLOTS[[s.strftime("%H:%M") for s in SLOTS].index(x)])
    notes = forms.CharField(label="Note", max_length=1000, required=False, widget=forms.Textarea(attrs={"rows": 3}))
    override = forms.BooleanField(label="Conferma eccezione manuale per limiti e preavviso", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = ("form-check-input" if isinstance(field.widget, forms.CheckboxInput)
                else "form-select" if isinstance(field.widget, forms.Select) else "form-control")


@login_required
def edit_booking(request, pk=None):
    if viewer(request):
        raise Http404
    item = get_object_or_404(Booking, pk=pk, cancelled=False) if pk else None
    initial = {"date": nav_date(request.GET.get("date")), "guests": 2, "slot": "19:00"}
    if item:
        initial = {"date": item.day_id, "name": item.name, "phone": item.phone, "guests": item.guests,
                   "slot": item.slot.strftime("%H:%M"), "notes": item.notes}
    form = BookingForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                saved = save_booking(**form.cleaned_data, booking_id=pk)
                record_action(request, saved, CHANGE if pk else ADDITION,
                              "Modifica prenotazione" if pk else "Nuova prenotazione")
        except BookingError as err:
            form.add_error(None, str(err))
        else:
            messages.success(request, "Prenotazione salvata.")
            return redirect("detail", pk=saved.pk)
    return render(request, "form.html", {"form": form, "item": item, "return_date": initial["date"]})


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def detail(request, pk):
    item = get_object_or_404(Booking, pk=pk, cancelled=False)
    if request.method == "POST":
        if viewer(request):
            raise Http404
        Booking.objects.filter(pk=item.pk, cancelled=False, seen_at__isnull=True).update(seen_at=timezone.now())
        return redirect("detail", pk=item.pk)
    return render(request, "detail.html", {"item": item})


@login_required
@require_POST
def cancel(request, pk):
    if viewer(request):
        raise Http404
    b = get_object_or_404(Booking, pk=pk, cancelled=False)
    with transaction.atomic():
        if cancel_booking(pk):
            record_action(request, b, DELETION, "Cancellazione prenotazione")
    messages.success(request, "Prenotazione cancellata.")
    return redirect(calendar_url(b.day_id))


@login_required
def continuity(request):
    if viewer(request) or not request.user.is_staff:
        raise Http404
    if request.method == "POST":
        choice = request.POST.get("mode")
        if choice not in {"manual", "auto"}:
            return JsonResponse({"error": "Scelta non valida."}, status=400)
        set_manual_mode(choice == "manual")
        messages.success(request, "Modalità di servizio aggiornata.")
        return redirect("continuity")
    return render(request, "continuity.html", {"wa_enabled": settings.WA_ENABLED})


@login_required
def closures(request):
    if viewer(request) or not request.user.is_staff:
        raise Http404
    day = nav_date(request.GET.get("date")).replace(day=1)
    end = month_offset(day, 1)
    statuses = dict(Day.objects.filter(date__gte=day, date__lt=end).values_list("date", "closed"))
    counts = set(Booking.objects.filter(day_id__gte=day, day_id__lt=end, cancelled=False).values_list("day_id", flat=True))
    days = [(day + timedelta(days=i), statuses.get(day + timedelta(days=i), False),
             day + timedelta(days=i) in counts) for i in range((end-day).days)]
    return render(request, "closures.html", {"day": day, "days": days,
        "previous": month_offset(day, -1), "following": end})


@login_required
@require_POST
@transaction.atomic
def closure(request):
    if viewer(request) or not request.user.is_staff:
        raise Http404
    day = nav_date(request.POST.get("date"))
    redirect_to = (reverse("closures") + f"?date={day.isoformat()}"
                   if request.POST.get("from_month") == "1" else calendar_url(day))
    row, _ = Day.objects.get_or_create(date=day)
    row = Day.objects.select_for_update().get(pk=row.pk)
    close = request.POST.get("closed") == "1"
    if close and Booking.objects.filter(day=row, cancelled=False).exists() and request.POST.get("confirm") != "1":
        messages.error(request, "Ci sono prenotazioni. Conferma la chiusura mantenendo quelle esistenti.")
    else:
        row.closed = close
        row.save(update_fields=["closed"])
        messages.success(request, "Chiusura aggiornata.")
    return redirect(redirect_to)


@login_required
def pdf(request, day):
    if viewer(request):
        raise Http404
    day = nav_date(day)
    bookings = Booking.objects.filter(day_id=day, cancelled=False)
    styles = getSampleStyleSheet()
    styles["BodyText"].fontSize = 10
    logo = Image(str(settings.BASE / "agenda/static/brand/logo.png"), width=86, height=60, kind="proportional")
    logo.hAlign = "CENTER"
    body = [logo, Paragraph(f"Old Band | Prenotazioni {day:%d/%m/%Y}", styles["Title"]), Spacer(1, 10)]
    for slot, members in groupby(bookings, key=lambda booking: booking.slot):
        rows = [[slot.strftime("%H:%M"), "Telefono", "Posti"]]
        total = 0
        for booking in members:
            total += booking.guests
            name = Paragraph(escape(booking.name), styles["BodyText"])
            rows.append([name, booking.phone, str(booking.guests)])
        rows.append(["Totale", "", str(total)])
        table = Table(rows, colWidths=[270, 160, 80], repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eff2f8")),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("ALIGN", (2, 0), (2, -1), "RIGHT"),
            ("NOSPLIT", (0, -2), (-1, -1)),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f5f7fa")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LINEBELOW", (0, 1), (-1, -1), .25, colors.lightgrey),
        ]))
        body += [table, Spacer(1, 9)]
    if len(body) == 3:
        body.append(Paragraph("Nessuna prenotazione.", styles["BodyText"]))
    output = io.BytesIO()
    SimpleDocTemplate(output, pagesize=A4, leftMargin=35, rightMargin=35).build(body)
    output.seek(0)
    return FileResponse(output, as_attachment=True, filename=f"old-band-{day}.pdf")


def health(request):
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok", "version": settings.VERSION})
