import base64
import hashlib
import hmac
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .booking import SLOTS, BookingError, cancel_booking, save_booking
from .models import Booking, Day, Outbox

PHONE = "+393331234567"


class AgendaTests(TestCase):
    def setUp(self):
        self.day = timezone.localdate() + timedelta(days=3)

    def booking(self, name="Marta Rossi", guests=4, slot=SLOTS[0], **kwargs):
        return save_booking(date=self.day, slot=slot, name=name, phone=PHONE, guests=guests, **kwargs)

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

    def test_ui_and_pdf(self):
        self.assertEqual(self.client.get("/").status_code, 302)
        get_user_model().objects.create_superuser("admin", password="admin")
        self.assertEqual(self.client.post("/accesso/", {"username":"admin","password":"admin"}).status_code, 302)
        self.booking()
        for mode in ("year", "month", "week", "day"):
            response = self.client.get("/", {"view":mode, "date":self.day.isoformat()})
            self.assertContains(response, "v1.0.0")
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
        self.assertEqual(Outbox.objects.get().payload["type"], "template")

    def send(self, index, value):
        url = reverse("whatsapp")
        incoming = {"id":f"test-{index}", "from":PHONE[1:], "text":{"body":value}}
        message = json.dumps({"entry":[{"changes":[{"value":{"metadata":{"phone_number_id":"42"},
            "messages":[incoming]}}]}]})
        signature = hmac.new(b"test-sign", message.encode(), hashlib.sha256).hexdigest()
        return self.client.post(url, message, content_type="application/json",
            headers={"X-Hub-Signature-256":"sha256="+signature})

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
