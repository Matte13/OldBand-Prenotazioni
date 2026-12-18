import base64
import hashlib
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone as datetime_timezone
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .booking import SLOTS, BookingError, automatic_reason, cancel_booking, save_booking
from .models import Booking, Conversation, Day, Outbox, ServiceMode

PHONE = "+393331234567"


class AgendaTests(TestCase):
    def setUp(self):
        self.day = timezone.localdate() + timedelta(days=3)

    def booking(self, name="Marta Rossi", guests=4, slot=SLOTS[0], **kwargs):
        return save_booking(date=self.day, slot=slot, name=name, phone=PHONE, guests=guests, **kwargs)

    def test_login_limit(self):
        from agenda.login_limit import LoginLimit
        cache = LoginLimit(None).failures
        address = "192.0.2.99"
        self.addCleanup(cache.delete, address)
        cache.set(address, 10)
        for url in ("/admin/login/", "/accesso/"):
            self.assertEqual(self.client.post(url, HTTP_X_FORWARDED_FOR=address).status_code, 429)

    def test_locale_roles(self):
        from django.contrib.admin.models import LogEntry
        from django.core.management import call_command

        with patch("agenda.management.commands.init_locale.getpass", return_value="example-test-9281"):
            call_command("init_locale")
        item = self.booking()
        User = get_user_model()
        self.client.force_login(User.objects.get(username="papa"))
        page = self.client.get("/", {"view": "day", "date": self.day.isoformat()})
        self.assertNotContains(page, "Aggiungi prenotazione")
        self.assertContains(page, "Marta Rossi")
        detail = reverse("detail", args=[item.pk])
        cancel = reverse("cancel", args=[item.pk])
        self.assertNotContains(self.client.get(detail), "Modifica o sposta")
        self.assertEqual(self.client.get(reverse("statistics")).status_code, 200)
        for url in (detail, cancel, reverse("new"), reverse("edit", args=[item.pk]),
                    reverse("closure"), reverse("pdf", args=[self.day.isoformat()])):
            self.assertEqual(self.client.post(url).status_code, 404)
        item.refresh_from_db()
        self.assertIsNone(item.seen_at)
        self.client.force_login(User.objects.get(username="staff"))
        self.assertEqual(self.client.get(reverse("statistics")).status_code, 404)
        self.client.post(detail)
        item.refresh_from_db()
        self.assertIsNotNone(item.seen_at)
        self.assertEqual(self.client.post(cancel).status_code, 302)
        self.assertEqual(LogEntry.objects.get().user.username, "staff")
        self.client.force_login(User.objects.get(username="claudio"))
        self.assertEqual(self.client.get(reverse("closures")).status_code, 200)

    def test_today_opens_current_day_from_all_views(self):
        self.client.force_login(get_user_model().objects.create_user("calendar-reader"))
        for mode in ("month", "year", "week", "day"):
            with self.subTest(mode=mode):
                page = self.client.get("/", {"view": mode, "date": self.day.isoformat()})
                self.assertContains(page, 'href="/">Oggi</a>')
                result = self.client.get(page.context["today"])
                self.assertEqual(result.context["mode"], "day")
                self.assertEqual(result.context["day"], timezone.localdate())

    def test_duplicates_and_cancel(self):
        first = self.booking()
        with self.assertRaisesRegex(BookingError, "già una"):
            self.booking("marta   rossi", guests=5)
        self.assertTrue(cancel_booking(first.pk))
        self.assertNotEqual(first.pk, self.booking().pk)

    def test_tavolate_and_override(self):
        self.booking("A", 10)
        self.booking("B", 11, SLOTS[1])
        with self.assertRaisesRegex(BookingError, "gruppo"):
            self.booking("C", 9, SLOTS[2])
        self.booking("C", 8, SLOTS[2])
        self.booking("D", 10, SLOTS[2], override=True)
        with self.assertRaises(BookingError):
            self.booking("E", 4, SLOTS[2])

    def test_night_and_closed(self):
        for i in range(6):
            self.booking(str(i), 18, SLOTS[i], override=True)
        with self.assertRaisesRegex(BookingError, "serata"):
            self.booking("Altri", 3, SLOTS[7])
        Day.objects.filter(date=self.day).update(closed=True)
        with self.assertRaisesRegex(BookingError, "chiuso"):
            self.booking("Altri", slot=SLOTS[7], override=True)

    def test_failed_move_preserves_original(self):
        original = self.booking()
        self.booking("Gruppo pieno", 20, SLOTS[1], override=True)
        with self.assertRaises(BookingError):
            self.booking(slot=SLOTS[1], booking_id=original.id)
        original.refresh_from_db()
        self.assertEqual(original.slot, SLOTS[0])

    def test_cutoff(self):
        moment = timezone.make_aware(datetime.combine(self.day, SLOTS[0]))
        day = Day(date=self.day)
        self.assertEqual(automatic_reason(day, SLOTS[0], 4, [], now=moment-timedelta(minutes=15)), "")
        self.assertIn("non è più", automatic_reason(day, SLOTS[0], 4, [], now=moment-timedelta(minutes=14)))

    def test_closure_permissions_and_confirmation(self):
        self.booking()
        staff = get_user_model().objects.create_user("staff", is_staff=True)
        other = get_user_model().objects.create_user("other")
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("closures")).status_code, 404)
        self.assertEqual(self.client.post(reverse("closure"), {"date":self.day.isoformat(),"closed":"1"}).status_code, 404)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("closures")).status_code, 200)
        fields = {"date":self.day.isoformat(),"closed":"1"}
        self.client.post(reverse("closure"), fields)
        self.assertFalse(Day.objects.get(date=self.day).closed)
        self.client.post(reverse("closure"), {**fields,"confirm":"1"})
        self.assertTrue(Day.objects.get(date=self.day).closed)
        self.assertEqual(Booking.objects.filter(cancelled=False).count(), 1)

    def test_login_opens_today_in_rome(self):
        get_user_model().objects.create_user("test-login", password="test-pass")
        moment = datetime(2026, 12, 11, 23, 30, tzinfo=datetime_timezone.utc)
        with patch("django.utils.timezone.now", return_value=moment):
            response = self.client.post(reverse("login"),
                {"username": "test-login", "password": "test-pass"}, follow=True)
        self.assertEqual(response.context["mode"], "day")
        self.assertEqual(response.context["day"].isoformat(), "2026-12-12")
        links = {label: url for label, url, selected in response.context["navigation"]}
        for label, mode in (("Settimana", "week"), ("Mese", "month"), ("Anno", "year")):
            selected = self.client.get(links[label])
            self.assertEqual(selected.context["mode"], mode)
            self.assertEqual(selected.context["day"].isoformat(), "2026-12-12")

    def test_statistics_periods_totals_and_staff_access(self):
        day = self.day.replace(year=2027, month=3, day=1)
        first = save_booking(date=day, slot=SLOTS[0], name="Uno", phone=PHONE, guests=5, override=True)
        save_booking(date=day, slot=SLOTS[1], name="Due", phone=PHONE, guests=7, override=True)
        cancel_booking(first.pk)
        Day.objects.create(date=day.replace(day=2), closed=True)
        url = reverse("statistics")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(get_user_model().objects.create_user("ordinary-report"))
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(get_user_model().objects.create_user("staff-report", is_staff=True))
        annual = self.client.get(url, {"date":"2027-03-01"})
        self.assertEqual(len(annual.context["periods"]), 12)
        self.assertEqual(annual.context["periods"][2]["guests"], 7)
        self.assertEqual(annual.context["bookings"], 1)
        self.assertIn("2026", annual.context["previous"])
        march = self.client.get(annual.context["periods"][2]["href"])
        self.assertEqual(march.context["title"], "Marzo 2027")
        self.assertEqual(march.context["periods"][0]["label"], "01–07 mar")
        self.assertEqual(march.context["open_days"], 30)
        self.assertAlmostEqual(march.context["percent"], 700 / 3300)
        self.assertContains(march, "Riempimento per settimana")

    def test_calendar_controls_percentages_and_day_cards(self):
        admin = get_user_model().objects.create_superuser("calendar-admin", password="test-pass")
        self.client.force_login(admin)
        for i in range(5):
            self.booking(f"Prenotazione {i}", 11, SLOTS[i], override=True)
        for mode in ("month", "year", "week", "day"):
            response = self.client.get("/", {"view": mode, "date": self.day.isoformat()})
            self.assertContains(response, "+ Aggiungi prenotazione")
            self.assertNotContains(response, "Chiudi giornata")
            if mode in ("month", "year"):
                self.assertContains(response, "50%")
                self.assertContains(response, reverse("closures"))
                self.assertNotContains(response, "55/110")
            else:
                self.assertNotContains(response, reverse("closures"))
        self.assertContains(response, 'id="fascia-1900"')
        self.assertContains(response, "booking-card")
        self.assertContains(response, "Prenotazione 0")

    def test_occupancy_boundaries(self):
        from .views import occupancy
        self.assertEqual(occupancy(49, 100)["status"], "low")
        self.assertEqual(occupancy(50, 100)["status"], "mid")
        self.assertEqual(occupancy(75, 100)["status"], "mid")
        self.assertEqual(occupancy(76, 100)["status"], "high")
        self.assertEqual(occupancy(110, 110, closed=True)["status"], "closed")

    def test_ui_and_pdf(self):
        self.assertEqual(self.client.get("/").status_code, 302)
        get_user_model().objects.create_superuser("admin", password="admin")
        self.assertEqual(self.client.post("/accesso/", {"username":"admin","password":"admin"}).status_code, 302)
        self.booking()
        for mode in ("year", "month", "week", "day"):
            response = self.client.get("/", {"view":mode, "date":self.day.isoformat()})
            self.assertContains(response, "v" + settings.VERSION)
        self.assertContains(response, "Marta Rossi")
        response = self.client.get(reverse("pdf", args=[self.day.isoformat()]))
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))
        response = self.client.post(reverse("new"), {"date":self.day.isoformat(), "name":"Franco",
            "phone":PHONE, "guests":"3", "slot":"20:15"})
        self.assertEqual(response.status_code, 302)


@override_settings(PBX_USER="pbx", PBX_PASSWORD="unique-test", PBX_IVR="IVR[7000]",
    WA_SECRET="test-sign", WA_VERIFY="test-verify", WA_PHONE_ID="42")
class WebhookTests(TestCase):
    def test_grandstream_key_auth_and_duplicate(self):
        url = reverse("grandstream")
        data = {"event":"callDTMF","eventBody":"1","callInfo":{"caller_num":PHONE,
            "session":"123","action_type":"IVR[7000]"}}
        self.assertEqual(self.client.post(url, data, content_type="application/json").status_code, 401)
        auth = "Basic " + base64.b64encode(b"pbx:unique-test").decode()
        for key in ("2","1","1"):
            data["eventBody"] = key
            self.assertEqual(self.client.post(url, data, content_type="application/json",
                headers={"Authorization":auth}).status_code, 200)
        self.assertEqual(Outbox.objects.count(), 1)
        payload = Outbox.objects.get().payload
        self.assertEqual(payload["type"], "template")
        self.assertEqual(payload["template"]["components"][0]["parameters"][0]["payload"], "PRENOTA")

    def send(self, index, value):
        url = reverse("whatsapp")
        incoming = {"id":f"test-{index}", "from":PHONE[1:], "text":{"body":value}}
        message = json.dumps({"entry":[{"changes":[{"value":{"metadata":{"phone_number_id":"42"},
            "messages":[incoming]}}]}]})
        signature = hmac.new(b"test-sign", message.encode(), hashlib.sha256).hexdigest()
        return self.client.post(url, message, content_type="application/json",
            headers={"X-Hub-Signature-256":"sha256="+signature})

    def test_manual_mode_preserves_agenda_and_suppresses_automation(self):
        admin = get_user_model().objects.create_user("staff", is_staff=True)
        other = get_user_model().objects.create_user("other")
        self.send(10, "PRENOTA")
        url = reverse("continuity")
        self.client.force_login(other)
        self.assertEqual(self.client.post(url, {"mode": "manual"}).status_code, 404)
        self.client.force_login(admin)
        self.assertEqual(self.client.post(url, {"mode": "manual"}).status_code, 302)
        self.assertTrue(ServiceMode.is_manual())
        self.assertEqual(Outbox.objects.get().status, "suppressed")
        self.assertEqual(Conversation.objects.get().state, "menu")
        self.assertContains(self.client.get("/"), "Solo prenotazioni manuali")
        self.send(11, "PRENOTA")
        self.assertEqual(Outbox.objects.count(), 1)
        payload = {"event": "callDTMF", "eventBody": "1", "callInfo": {
            "caller_num": PHONE, "session": "paused", "action_type": "IVR[7000]"}}
        auth = "Basic " + base64.b64encode(b"pbx:unique-test").decode()
        def pbx():
            return self.client.post(reverse("grandstream"), payload, content_type="application/json",
                headers={"Authorization": auth})
        self.assertEqual(pbx().status_code, 200)
        self.assertEqual(Outbox.objects.count(), 1)
        date = timezone.localdate() + timedelta(days=3)
        response = self.client.post(reverse("new"), {"date":date.isoformat(), "name":"Manuela",
            "phone":PHONE, "guests":"3", "slot":"20:15"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Booking.objects.count(), 1)
        self.client.post(url, {"mode":"auto"})
        self.assertFalse(ServiceMode.is_manual())
        self.send(11, "PRENOTA")
        pbx()
        self.assertEqual(Outbox.objects.count(), 1)
        self.send(12, "PRENOTA")
        self.assertEqual(Outbox.objects.filter(status="pending").count(), 1)

    def test_whatsapp_booking_move_cancel(self):
        url = reverse("whatsapp")
        self.assertEqual(self.client.post(url, "{}", content_type="application/json").status_code, 403)
        self.assertContains(self.client.get(url, {"hub.mode":"subscribe","hub.challenge":"123",
            "hub.verify_token":"test-verify"}), "123")
        for i, value in enumerate(("PRENOTA","DOMANI","4","19:30","Marta Rossi","NO","SÌ")):
            self.assertEqual(self.send(i,value).status_code, 200)
        self.send(6,"SÌ")
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(Outbox.objects.count(), 7)
        for i,value in enumerate(("SPOSTA","1","DOMANI","20:30","SÌ","CANCELLA","1","SÌ"), start=10):
            self.assertEqual(self.send(i,value).status_code, 200)
        b = Booking.objects.get()
        self.assertEqual(b.slot.hour, 20)
        self.assertTrue(b.cancelled)


@skipUnless(connection.vendor == "postgresql", "Richiede i lock di PostgreSQL.")
class ConcurrentBookingTests(TransactionTestCase):
    def test_only_one_request_can_take_the_last_places(self):
        day = timezone.localdate() + timedelta(days=2)
        save_booking(date=day, slot=SLOTS[0], name="Già presente", phone=PHONE, guests=16, override=True)
        barrier = Barrier(2, timeout=5)

        def reserve(name):
            close_old_connections()
            try:
                barrier.wait()
                save_booking(date=day, slot=SLOTS[0], name=name, phone=PHONE, guests=4)
                return "accepted"
            except BookingError:
                return "full"
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(reserve, ("Cliente A", "Cliente B")))
        self.assertCountEqual(result, ["accepted", "full"])
        self.assertEqual(sum(b.guests for b in Booking.objects.all()), 20)
