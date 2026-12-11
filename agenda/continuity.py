from contextlib import contextmanager
from threading import RLock

from django.db import connection, transaction

from .models import Conversation, Outbox, ServiceMode

_LOCAL_LOCK = RLock()
_DISPATCH_LOCK = 375165121


@contextmanager
def service_dispatch_lock():
    """Let an already claimed send finish before changing operating mode."""
    if connection.vendor != "postgresql":
        with _LOCAL_LOCK:
            yield
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_lock(%s)", [_DISPATCH_LOCK])
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [_DISPATCH_LOCK])


def set_manual_mode(manual_only):
    with service_dispatch_lock(), transaction.atomic():
        mode = ServiceMode.locked()
        if mode.manual_only == manual_only:
            return
        if manual_only:
            Outbox.objects.filter(status="pending").update(status="suppressed")
            Conversation.objects.update(state="menu", data={})
        mode.manual_only = manual_only
        mode.save(update_fields=["manual_only"])
