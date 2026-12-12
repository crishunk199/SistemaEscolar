"""
Configuración del Sistema Escolar.

Las opciones sensibles se leen de variables de entorno para no dejarlas en el código:
  ESCUELA_SECRET_KEY   clave secreta (obligatoria en producción)
  ESCUELA_DEBUG        "1" para modo desarrollo, "0" en producción
  ESCUELA_HOSTS        dominios separados por coma, ej. "calificaciones.miescuela.mx,localhost"
  ESCUELA_NOMBRE       nombre de la escuela que aparece en el portal y las boletas
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

def _clave_secreta():
    """Usa ESCUELA_SECRET_KEY o, si no existe, crea una única por instalación en clave_secreta.txt."""
    if os.environ.get("ESCUELA_SECRET_KEY"):
        return os.environ["ESCUELA_SECRET_KEY"]
    archivo = BASE_DIR / "clave_secreta.txt"
    if not archivo.exists():
        import secrets
        archivo.write_text(secrets.token_urlsafe(50), encoding="utf-8")
    return archivo.read_text(encoding="utf-8").strip()


SECRET_KEY = _clave_secreta()
DEBUG = os.environ.get("ESCUELA_DEBUG", "1") == "1"
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ESCUELA_HOSTS", "*").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [
    f"https://{h}" for h in ALLOWED_HOSTS if h not in ("*", "localhost", "127.0.0.1")
]
# Cloudflare Tunnel y Nginx reciben https y le pasan http a Django con este encabezado.
# Sin esto, el inicio de sesión por la dirección pública falla con error 403.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

NOMBRE_ESCUELA = os.environ.get("ESCUELA_NOMBRE", "Escuela de Ejemplo")
# Colores del portal Chililico: café del engobe (principal) y barro rojizo (acento).
# El azul oficial #005cab se conserva solo en el logotipo.
COLOR_PRIMARIO = os.environ.get("ESCUELA_COLOR_PRIMARIO", "#4A2418")
COLOR_ACENTO = os.environ.get("ESCUELA_COLOR_ACENTO", "#9C3E25")
SIGLAS_ESCUELA = os.environ.get("ESCUELA_SIGLAS", "UPN")
# Datos del pie del portal (se ocultan si están vacíos)
DIRECCION_ESCUELA = os.environ.get("ESCUELA_DIRECCION", "")
TELEFONO_ESCUELA = os.environ.get("ESCUELA_TELEFONO", "")
CORREO_ESCUELA = os.environ.get("ESCUELA_CORREO", "")
# Foto de la sección «Nuestra identidad» (ruta o URL de una foto propia). Vacía: se muestra el motivo del ave.
FOTO_IDENTIDAD = os.environ.get("ESCUELA_FOTO_IDENTIDAD", "")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "escuela.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.escuela",
            ],
        },
    },
]

WSGI_APPLICATION = "escuela.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
        "OPTIONS": {
            # Varios maestros guardando a la vez: esperar turno en lugar de fallar con "database is locked"
            "timeout": 30,
            "transaction_mode": "IMMEDIATE",
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
        },
    }
}

# Caché en archivos: la comparten todos los procesos del servidor (sirve para limitar intentos de acceso)
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": BASE_DIR / "cache",
    }
}

# Sesiones: se cierran al cerrar el navegador (importante en las PC compartidas de la escuela)
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_AGE = 8 * 60 * 60

# Correo (avisos de publicación y códigos de confirmación del enterado).
# Sin ESCUELA_SMTP_SERVIDOR los correos se imprimen en la consola del servidor (útil para pruebas).
if os.environ.get("ESCUELA_SMTP_SERVIDOR"):
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = os.environ["ESCUELA_SMTP_SERVIDOR"]          # ej. smtp.gmail.com
    EMAIL_PORT = int(os.environ.get("ESCUELA_SMTP_PUERTO", "587"))
    EMAIL_HOST_USER = os.environ.get("ESCUELA_SMTP_USUARIO", "")
    EMAIL_HOST_PASSWORD = os.environ.get("ESCUELA_SMTP_CONTRASENA", "")  # en Gmail: "contraseña de aplicación"
    EMAIL_USE_TLS = True
    EMAIL_TIMEOUT = 15
else:
    EMAIL_BACKEND = "core.correo_consola.CorreoConsola"
DEFAULT_FROM_EMAIL = os.environ.get("ESCUELA_CORREO_REMITENTE", "calificaciones@localhost")

# Límite de intentos fallidos de contraseña
INTENTOS_MAXIMOS = 5
MINUTOS_BLOQUEO = 15
# Días sin uso tras los cuales el programa de escritorio debe volver a iniciar sesión
DIAS_VIGENCIA_TOKEN = 30

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 6}},
]

LANGUAGE_CODE = "es-mx"
TIME_ZONE = "America/Mexico_City"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "inicio"
LOGOUT_REDIRECT_URL = "login"

# Pon ESCUELA_HTTPS=1 cuando el sistema solo se use por https (Cloudflare Tunnel / Nginx con certificado).
# Si también se entra por http dentro de la red de la escuela, déjalo en 0.
if os.environ.get("ESCUELA_HTTPS", "0") == "1":
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
    SECURE_SSL_REDIRECT = os.environ.get("ESCUELA_REDIRIGIR_HTTPS", "0") == "1"  # Cloudflare/Nginx suelen hacerlo ya
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
