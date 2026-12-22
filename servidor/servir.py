"""
Arranca el sistema en modo producción: Gunicorn con varios procesos en Linux, Waitress en Windows.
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
# En Linux (Docker/Coolify o servidor propio) se usa Gunicorn con varios procesos: Waitress corre todo en un
# solo proceso de Python y solo aprovecha UN núcleo. En la prueba de carga (300 alumnos y 40 docentes a la vez)
# los docentes tardaban casi 2 minutos en poder entrar con Waitress; con Gunicorn, 7 segundos.
# En Windows Gunicorn no funciona y se queda Waitress.
if sys.platform != "win32" and os.environ.get("ESCUELA_SERVIDOR", "gunicorn") == "gunicorn":
    try:
        import gunicorn  # noqa: F401
    except ImportError:
        pass
    else:
        if not os.environ.get("ESCUELA_PROXIES"):
            # Waitress reescribía la IP del cliente él mismo; con Gunicorn lo hace Django (ver ip_real), así que
            # le pasamos los mismos proxies de confianza para que el límite de intentos siga siendo por persona.
            os.environ["ESCUELA_PROXIES"] = "0.0.0.0/0,::/0" if proxy_waitress == "*" else proxy_waitress
        try:
            nucleos = len(os.sched_getaffinity(0))
        except AttributeError:
            nucleos = os.cpu_count() or 2
        procesos = os.environ.get("ESCUELA_PROCESOS") or str(max(2, min(nucleos, 4)))  # ~100 MB de memoria cada uno
        print(f"Gunicorn con {procesos} procesos (cambia el número con ESCUELA_PROCESOS)")
        sys.stdout.flush()
        os.execv(sys.executable, [
            sys.executable, "-m", "gunicorn", "escuela.wsgi:application",
            "--bind", f"0.0.0.0:{puerto}", "--workers", procesos, "--threads", "2",
            "--timeout", "60",
        ])

serve(
    get_wsgi_application(),  # WhiteNoise (en settings) sirve los archivos estáticos comprimidos
    host="0.0.0.0", port=puerto, threads=8,
    trusted_proxy=proxy_waitress,
    trusted_proxy_headers={"x-forwarded-proto", "x-forwarded-for"},
)
