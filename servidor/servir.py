"""
Arranca el sistema en modo producción con Waitress (funciona en Windows y Linux).
  python servir.py            -> escucha en el puerto 8000 (o $PORT) de todas las interfaces
"""
import os
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "escuela.settings")
os.environ.setdefault("ESCUELA_DEBUG", "0")

from django.core.management import call_command  # noqa: E402
import django  # noqa: E402

django.setup()
call_command("migrate", interactive=False, verbosity=0)
call_command("collectstatic", interactive=False, verbosity=0)

from django.contrib.staticfiles.handlers import StaticFilesHandler  # noqa: E402
from django.core.wsgi import get_wsgi_application  # noqa: E402
from waitress import serve  # noqa: E402

puerto = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("PORT", "8000"))
# De quién se aceptan los encabezados https/IP. En la misma PC: 127.0.0.1 (cloudflared / Nginx locales).
# En Docker/Coolify el proxy (Traefik) es otro contenedor: usa ESCUELA_PROXY_WAITRESS="*"
# (solo si el puerto del contenedor NO está publicado directo a internet).
proxy_waitress = os.environ.get("ESCUELA_PROXY_WAITRESS", "127.0.0.1")
print(f"Sistema Escolar en http://0.0.0.0:{puerto}  (Ctrl+C para detener)")
from django.conf import settings  # noqa: E402
if "*" in settings.ALLOWED_HOSTS and not settings.DEBUG:
    print("AVISO DE SEGURIDAD: define ESCUELA_HOSTS con el dominio real (p. ej. calificaciones.miescuela.edu.mx)")
if not os.environ.get("ESCUELA_HTTPS") and not settings.DEBUG:
    print("AVISO DE SEGURIDAD: si el sistema se publica con https, define ESCUELA_HTTPS=1 (cookies seguras y HSTS)")
datos = os.environ.get("ESCUELA_DATOS")
if datos:
    print(f"Datos (base de datos, cache, clave, respaldos) en: {datos}")
serve(
    StaticFilesHandler(get_wsgi_application()),
    host="0.0.0.0", port=puerto, threads=8,
    trusted_proxy=proxy_waitress,
    trusted_proxy_headers={"x-forwarded-proto", "x-forwarded-for"},
)
