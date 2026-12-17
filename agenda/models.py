from django.db import models
from django.db.models import Q


class Day(models.Model):
    date = models.DateField(primary_key=True)
    closed = models.BooleanField(default=False)


class Booking(models.Model):
    day = models.ForeignKey(Day, on_delete=models.PROTECT)
    slot = models.TimeField()
    name = models.CharField(max_length=100)
    name_key = models.CharField(max_length=400)
    phone = models.CharField(max_length=20)
    guests = models.PositiveSmallIntegerField()
    notes = models.TextField(blank=True, max_length=1000)
    seen_at = models.DateTimeField(null=True, blank=True, editable=False)
    cancelled = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["slot", "id"]
        constraints = [
            models.UniqueConstraint(fields=["day", "slot", "name_key", "phone"],
                condition=Q(cancelled=False), name="unique_active_booking"),
            models.CheckConstraint(condition=Q(guests__gte=1), name="booking_has_guests"),
        ]


class Conversation(models.Model):
    phone = models.CharField(primary_key=True, max_length=20)
    state = models.CharField(max_length=24, default="menu")
    data = models.JSONField(default=dict)
    updated = models.DateTimeField(auto_now=True)


class Receipt(models.Model):
    key = models.CharField(primary_key=True, max_length=180)
    created = models.DateTimeField(auto_now_add=True)


class Outbox(models.Model):
    phone = models.CharField(max_length=20)
    payload = models.JSONField()
    status = models.CharField(max_length=16, default="pending")
    created = models.DateTimeField(auto_now_add=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    available = models.DateTimeField(auto_now_add=True, db_index=True)


class ServiceMode(models.Model):
    """Single database row used to serialize automation and mode changes."""

    manual_only = models.BooleanField(default=False)

    @classmethod
    def locked(cls):
        mode, _ = cls.objects.select_for_update().get_or_create(pk=1)
        return mode

    @classmethod
    def is_manual(cls):
        return cls.objects.filter(pk=1, manual_only=True).exists()
