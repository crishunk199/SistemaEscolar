import re

from django.conf import settings

_HEX = re.compile(r"^#[0-9a-fA-F]{3,8}$")


def _color(valor, defecto):
    return valor if _HEX.match(valor or "") else defecto  # evita inyectar CSS con un valor mal escrito


def escuela(request):
    return {
        "NOMBRE_ESCUELA": settings.NOMBRE_ESCUELA,
        "SIGLAS_ESCUELA": settings.SIGLAS_ESCUELA[:6],
        "DIRECCION_ESCUELA": settings.DIRECCION_ESCUELA,
        "TELEFONO_ESCUELA": settings.TELEFONO_ESCUELA,
        "CORREO_ESCUELA": settings.CORREO_ESCUELA,
        "FOTO_IDENTIDAD": settings.FOTO_IDENTIDAD,
        "CORREO_PRIVACIDAD": settings.CORREO_PRIVACIDAD,
        "AVISO_FECHA": settings.AVISO_PRIVACIDAD_FECHA,
        "COLOR_PRIMARIO": _color(settings.COLOR_PRIMARIO, "#5A2C1C"),
        "COLOR_ACENTO": _color(settings.COLOR_ACENTO, "#B4532A"),
    }


def rol(request):
    """Permisos del usuario para el menú y avisos con número (pendientes del alumno o del docente)."""
    u = getattr(request, "user", None)
    if not u or not u.is_authenticated:
        return {}
    from django.utils import timezone

    from .models import Calificacion, Cita, SolicitudRevision
    from .roles import capacidades_de, es_personal, es_root, nombres_roles
    datos = {"P": capacidades_de(u), "ES_PERSONAL": es_personal(u), "ES_ROOT": es_root(u),
             "ROLES_USUARIO": nombres_roles(u)}
    if hasattr(u, "alumno"):
        from .evaluacion import pendientes_de
        datos["EVAL_ABIERTA"], datos["EVAL_FALTAN"] = pendientes_de(u.alumno)
        datos["PEND_ALUMNO"] = Calificacion.objects.filter(alumno=u.alumno, estado=Calificacion.PUBLICADA,
                                                           periodo__publicado=True).count()
    if hasattr(u, "maestro"):
        datos["PEND_DOCENTE"] = (
            SolicitudRevision.objects.filter(estado=SolicitudRevision.ABIERTA,
                                             calificacion__asignacion__maestro=u.maestro).count()
            + Cita.objects.filter(maestro=u.maestro, estado=Cita.SOLICITADA, inicio__gte=timezone.now()).count())
    return datos
