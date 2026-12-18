import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

BASE = Path(__file__).resolve().parent.parent
VERSION = (BASE / "VERSION").read_text().strip()
DEBUG = os.getenv("APP_MODE", "local") == "local"
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "local-only-old-band-test-key")
if not DEBUG and len(os.getenv("DJANGO_SECRET_KEY", "")) < 50:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY deve avere almeno 50 caratteri")
ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
CSRF_TRUSTED_ORIGINS = [s for s in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",") if s]
ROOT_URLCONF = "agenda.urls"
WSGI_APPLICATION = "agenda.wsgi.application"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles", "agenda",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware", "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware", "django.contrib.auth.middleware.AuthenticationMiddleware",
    "agenda.login_limit.LoginLimit",
    "django.contrib.messages.middleware.MessageMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True, "OPTIONS": {
    "context_processors": ["django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth", "django.contrib.messages.context_processors.messages",
        "agenda.views.version_context"],
}}]
SAMPLE_DATA = DEBUG and not os.getenv("POSTGRES_HOST") and os.getenv("OLD_BAND_SAMPLE") == "1"
if os.getenv("POSTGRES_HOST"):
    DATABASES = {"default": {"ENGINE": "django.db.backends.postgresql", "HOST": os.environ["POSTGRES_HOST"],
        "NAME": os.getenv("POSTGRES_DB", "oldband"), "USER": os.getenv("POSTGRES_USER", "oldband"),
        "PASSWORD": os.environ["POSTGRES_PASSWORD"], "CONN_MAX_AGE": 60}}
elif DEBUG:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE / ("sample-december.sqlite3" if SAMPLE_DATA else "local.sqlite3")}}
else:
    raise ImproperlyConfigured("PostgreSQL è richiesto sul server")
LANGUAGE_CODE = "it"
TIME_ZONE = "Europe/Rome"
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE / "staticfiles"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "calendar"
LOGOUT_REDIRECT_URL = "login"
AUTH_PASSWORD_VALIDATORS = [{"NAME": f"django.contrib.auth.password_validation.{name}"} for name in (
    "UserAttributeSimilarityValidator", "MinimumLengthValidator", "CommonPasswordValidator", "NumericPasswordValidator")]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 86400 if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG
SECURE_HSTS_PRELOAD = not DEBUG
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 256 * 1024
PBX_USER = os.getenv("PBX_USER", "oldband")
PBX_PASSWORD = os.getenv("PBX_PASSWORD", "")
PBX_IVR = os.getenv("PBX_IVR", "")
WA_ENABLED = not SAMPLE_DATA and os.getenv("WA_ENABLED", "0") == "1"
WA_TOKEN = os.getenv("WA_TOKEN", "")
WA_SECRET = os.getenv("WA_SECRET", "")
WA_VERIFY = os.getenv("WA_VERIFY", "")
WA_PHONE_ID = os.getenv("WA_PHONE_ID", "")
WA_GRAPH_VERSION = os.getenv("WA_GRAPH_VERSION", "v25.0")
WA_TEMPLATE = os.getenv("WA_TEMPLATE", "invito_prenotazione")
WA_LANGUAGE = os.getenv("WA_LANGUAGE", "it")
WA_QUICK_REPLY = os.getenv("WA_QUICK_REPLY", "1") == "1"
if WA_ENABLED and not all((WA_TOKEN, WA_SECRET, WA_VERIFY, WA_PHONE_ID, PBX_PASSWORD, PBX_IVR)):
    raise ImproperlyConfigured("Completare la configurazione dei webhook prima di abilitare WhatsApp")
