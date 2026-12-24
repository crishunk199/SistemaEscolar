"""
Configuración del Sistema Escolar.

Las opciones sensibles se leen de variables de entorno para no dejarlas en el código:
  ESCUELA_SECRET_KEY   clave secreta (obligatoria en producción)
  ESCUELA_DEBUG        "1" para modo desarrollo. Si no se define, está APAGADO (salvo con "manage.py runserver")
  ESCUELA_PROXIES      IP o rangos (ej. 172.16.0.0/12) de los proxys de confianza (cloudflared/Nginx/Traefik),
                       por defecto 127.0.0.1 y ::1
  ESCUELA_DATOS        carpeta donde se guardan la base de datos, la caché, la clave secreta y los respaldos.
                       Por defecto la carpeta servidor/. En Docker/Coolify: un volumen persistente, ej. /datos
  ESCUELA_HOSTS        dominios separados por coma, ej. "calificaciones.miescuela.mx,localhost"
  ESCUELA_NOMBRE       nombre de la escuela que aparece en el portal y las boletas
  ESCUELA_CORREO_ERRORES  correo(s), separados por coma, que reciben un aviso cuando el sistema falla
                       (requiere ESCUELA_SMTP_SERVIDOR). Los errores siempre quedan en <ESCUELA_DATOS>/logs/
"""
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
# Datos que deben sobrevivir a una actualización (en contenedores: un volumen persistente)
DATOS_DIR = Path(os.environ.get("ESCUELA_DATOS") or BASE_DIR)
DATOS_DIR.mkdir(parents=True, exist_ok=True)

def _clave_secreta():
    """Usa ESCUELA_SECRET_KEY o, si no existe, crea una única por instalación en clave_secreta.txt."""
    if os.environ.get("ESCUELA_SECRET_KEY"):
        return os.environ["ESCUELA_SECRET_KEY"]
    archivo = DATOS_DIR / "clave_secreta.txt"
    if not archivo.exists():
        import secrets
        archivo.write_text(secrets.token_urlsafe(50), encoding="utf-8")
    try:
        if os.name != "nt" and archivo.stat().st_mode & 0o077:
            os.chmod(archivo, 0o600)  # solo el usuario del servidor puede leerla (también instalaciones viejas)
    except OSError:
        pass
    return archivo.read_text(encoding="utf-8").strip()


SECRET_KEY = _clave_secreta()
# Seguro por defecto: el modo de depuración solo se enciende a propósito o con el servidor de desarrollo
DEBUG = os.environ.get("ESCUELA_DEBUG", "1" if "runserver" in sys.argv else "0") == "1"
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
COLOR_PRIMARIO = os.environ.get("ESCUELA_COLOR_PRIMARIO", "#5A2C1C")
COLOR_ACENTO = os.environ.get("ESCUELA_COLOR_ACENTO", "#B4532A")
SIGLAS_ESCUELA = os.environ.get("ESCUELA_SIGLAS", "UPN")
# Datos del pie del portal (se ocultan si están vacíos)
DIRECCION_ESCUELA = os.environ.get("ESCUELA_DIRECCION", "")
TELEFONO_ESCUELA = os.environ.get("ESCUELA_TELEFONO", "")
CORREO_ESCUELA = os.environ.get("ESCUELA_CORREO", "")
# Correo del área que atiende solicitudes de datos personales (derechos ARCO); si no se da, se usa ESCUELA_CORREO
CORREO_PRIVACIDAD = os.environ.get("ESCUELA_CORREO_PRIVACIDAD", "") or CORREO_ESCUELA
AVISO_PRIVACIDAD_FECHA = os.environ.get("ESCUELA_AVISO_FECHA", "20 de diciembre de 2026")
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
    # Comprime las páginas (un HTML de 45 KB viaja en unos 8 KB). Django ≥ 4.2 la protege contra BREACH.
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.security.SecurityMiddleware",
    # Sirve CSS, JS, letras e íconos comprimidos y con caché larga (sin necesitar Nginx)
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.seguridad.EncabezadosSeguridadMiddleware",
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
                "core.context_processors.rol",
                "core.seguridad.nonce_csp",
            ],
        },
    },
]

WSGI_APPLICATION = "escuela.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATOS_DIR / "db.sqlite3",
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
        "LOCATION": DATOS_DIR / "cache",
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
# Los avisos de publicación (uno por alumno) salen en un hilo aparte para no dejar esperando a control escolar.
# Con los comandos de manage.py (salvo runserver) se envían en el momento, antes de que el comando termine.
AVISOS_EN_SEGUNDO_PLANO = "runserver" in sys.argv or Path(sys.argv[0] or ".").name != "manage.py"
DEFAULT_FROM_EMAIL = os.environ.get("ESCUELA_CORREO_REMITENTE", "calificaciones@localhost")

# Límite de intentos fallidos de contraseña
INTENTOS_MAXIMOS = 5
MINUTOS_BLOQUEO = 15
# Días sin uso tras los cuales el programa de escritorio debe volver a iniciar sesión
DIAS_VIGENCIA_TOKEN = 30

# Primero el que se usa para contraseñas nuevas; los demás solo para leer las que ya existen
PASSWORD_HASHERS = [
    "core.seguridad.Argon2Escuela",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Solo de estas IP o rangos se aceptan los encabezados X-Forwarded-For / CF-Connecting-IP
# (cloudflared o Nginx locales; en Docker/Coolify, la red interna del proxy, ej. 172.16.0.0/12)
PROXIES_CONFIABLES = [p.strip() for p in os.environ.get("ESCUELA_PROXIES", "127.0.0.1,::1").split(",") if p.strip()]

# Cookies y encabezados
CSRF_COOKIE_HTTPONLY = True          # el JavaScript nunca lee la cookie CSRF (usa el campo del formulario)
SESSION_COOKIE_HTTPONLY = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
TAMANO_MAXIMO_CSV = 2 * 1024 * 1024
# Programa de escritorio: sesiones abiertas máximas por usuario
TOKENS_MAXIMOS_POR_USUARIO = 10
# Códigos al correo: máximo por hora y espera mínima entre uno y otro
CODIGOS_POR_HORA = 15  # alcanza para confirmar todas las materias del periodo con algún reintento
SEGUNDOS_ENTRE_CODIGOS = 30

LANGUAGE_CODE = "es-mx"
TIME_ZONE = "America/Mexico_City"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# En producción los archivos llevan una huella en el nombre (app.3f9a1c.css): el celular los guarda
# un año y, al cambiar el diseño, descarga solo el nuevo. En pruebas se usa el almacenamiento simple.
PRUEBAS = len(sys.argv) > 1 and sys.argv[1] == "test"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage" if (DEBUG or PRUEBAS)
                    else "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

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

# ---------------------------------------------------------------- registro de errores
# Todo error del servidor queda en <ESCUELA_DATOS>/logs/errores.log (se rota a los 5 MB, guarda 5 copias)
# y también sale por la consola (en Coolify aparece en "Logs"). Con ESCUELA_CORREO_ERRORES y correo
# configurado, además llega un aviso por correo.
LOGS_DIR = DATOS_DIR / "logs"
LOGS_DIR.mkdir(parents=True, exist_ok=True)
ADMINS = [("Administrador", c.strip()) for c in os.environ.get("ESCUELA_CORREO_ERRORES", "").split(",") if c.strip()]
SERVER_EMAIL = DEFAULT_FROM_EMAIL
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "filters": {
        "sin_debug": {"()": "django.utils.log.RequireDebugFalse"},
    },
    "handlers": {
        "consola": {"class": "logging.StreamHandler", "formatter": "simple"},
        "archivo": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": LOGS_DIR / "errores.log",
            "maxBytes": 5 * 1024 * 1024,
            "backupCount": 5,
            "encoding": "utf-8",
            "formatter": "simple",
            "level": "WARNING",
        },
        "correo": {
            "class": "django.utils.log.AdminEmailHandler",
            "level": "ERROR",
            "filters": ["sin_debug"],
        },
    },
    "root": {"handlers": ["consola", "archivo"], "level": "WARNING"},
    "loggers": {
        "django": {"handlers": ["consola", "archivo"], "level": "INFO" if DEBUG else "WARNING", "propagate": False},
        # solo errores 500 (los 403/404 de bots y enlaces viejos no llenan el registro): archivo + correo
        "django.request": {"handlers": ["consola", "archivo"] + (["correo"] if ADMINS and not PRUEBAS else []),
                           "level": "ERROR", "propagate": False},
        "core": {"handlers": ["consola", "archivo"], "level": "INFO", "propagate": False},
    },
}
