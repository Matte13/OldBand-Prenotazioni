from django.contrib import admin
from .models import Outbox


@admin.register(Outbox)
class OutboxAdmin(admin.ModelAdmin):
    list_display = ("id", "status", "attempts", "created")
    list_filter = ("status",)
    readonly_fields = ("phone", "payload", "status", "attempts", "created", "available")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
