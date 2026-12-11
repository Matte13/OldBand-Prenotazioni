from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import path
from . import views, integrations

urlpatterns = [
    path("", views.agenda, name="calendar"),
    path("accesso/", auth.LoginView.as_view(template_name="login.html"), name="login"),
    path("esci/", auth.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
    path("prenotazioni/nuova/", views.edit_booking, name="new"),
    path("prenotazioni/<int:pk>/", views.detail, name="detail"),
    path("prenotazioni/<int:pk>/modifica/", views.edit_booking, name="edit"),
    path("prenotazioni/<int:pk>/cancella/", views.cancel, name="cancel"),
    path("statistiche/", views.statistics, name="statistics"),
    path("continuita/", views.continuity, name="continuity"),
    path("chiusure/", views.closures, name="closures"),
    path("chiusure/salva/", views.closure, name="closure"),
    path("pdf/<str:day>/", views.pdf, name="pdf"),
    path("health/", views.health, name="health"),
    path("api/webhooks/grandstream/", integrations.grandstream, name="grandstream"),
    path("api/webhooks/whatsapp/", integrations.whatsapp, name="whatsapp"),
]
