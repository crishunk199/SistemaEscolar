"""
Encabezados de seguridad del sistema.

Content-Security-Policy (CSP): el navegador solo ejecuta scripts del propio sitio y los bloques
<script> que lleven el "nonce" de esa respuesta. Si algún día se colara HTML malicioso en una
página (XSS), su JavaScript no correría.
"""
import secrets

POLITICA_PERMISOS = (
    "camera=(), microphone=(), geolocation=(), payment=(), usb=(), "
    "magnetometer=(), gyroscope=(), accelerometer=(), interest-cohort=()"
)


def nonce_csp(request):
    """Procesador de contexto: {{ CSP_NONCE }} para los <script> en línea de las plantillas."""
    return {"CSP_NONCE": getattr(request, "csp_nonce", "")}


class EncabezadosSeguridadMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.csp_nonce = secrets.token_urlsafe(18)
        respuesta = self.get_response(request)
        if "Content-Security-Policy" not in respuesta:
            respuesta["Content-Security-Policy"] = "; ".join([
                "default-src 'self'",
                f"script-src 'self' 'nonce-{request.csp_nonce}'",
                # estilos en línea: el diseño del portal y Bootstrap los usan (no ejecutan código)
                "style-src 'self' 'unsafe-inline'",
                # data: para los íconos SVG internos de Bootstrap (menú, flechas de listas)
                "img-src 'self' data:",
                "font-src 'self'",
                "connect-src 'self'",
                "form-action 'self'",
                "frame-ancestors 'none'",
                "base-uri 'self'",
                "object-src 'none'",
            ])
        respuesta.setdefault("Permissions-Policy", POLITICA_PERMISOS)
        respuesta.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        respuesta.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        if request.path.startswith(("/alumno", "/maestro", "/panel", "/acta", "/administracion", "/api")):
            # datos personales: que el navegador ni los proxys guarden copia
            respuesta.setdefault("Cache-Control", "no-store")
        return respuesta


# ---------------------------------------------------------------- contraseñas
from django.contrib.auth.hashers import Argon2PasswordHasher  # noqa: E402


class Argon2Escuela(Argon2PasswordHasher):
    """Argon2id con los valores que recomienda OWASP (19 MiB de memoria, 2 pasadas, 1 hilo).

    Es más resistente a tarjetas de video que el PBKDF2 que Django trae por defecto y gasta ~10 veces
    menos procesador por cada inicio de sesión (26 ms contra 264 ms en la prueba). Cuando se publica una
    boleta y entran cientos de alumnos a la vez, eso es lo que más pesa en el servidor.
    Las contraseñas viejas (PBKDF2) siguen funcionando y se convierten solas la próxima vez que esa persona entra.
    """
    time_cost = 2
    memory_cost = 19 * 1024
    parallelism = 1
