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
