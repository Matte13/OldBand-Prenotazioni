from django.core.cache.backends.filebased import FileBasedCache
from django.http import HttpResponse


class LoginLimit:
    """Share failed login counts between Gunicorn workers in the app container."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.failures = FileBasedCache("/tmp/oldband-login", {"TIMEOUT": 600})

    def __call__(self, request):
        if request.method != "POST" or request.path not in ("/accesso/", "/admin/login/"):
            return self.get_response(request)

        # Caddy sets X-Forwarded-For. The application port is internal.
        address = request.headers.get("X-Forwarded-For", request.META.get("REMOTE_ADDR", ""))
        key = address.split(",")[-1].strip()
        attempts = self.failures.get(key, 0)
        if attempts >= 10:
            return HttpResponse("Troppi tentativi. Riprova tra 10 minuti.", status=429)

        response = self.get_response(request)
        if response.status_code == 200:
            self.failures.set(key, attempts + 1)
        elif response.status_code == 302:
            self.failures.delete(key)
        return response
