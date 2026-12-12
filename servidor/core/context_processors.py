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
        "COLOR_PRIMARIO": _color(settings.COLOR_PRIMARIO, "#4A2418"),
        "COLOR_ACENTO": _color(settings.COLOR_ACENTO, "#9C3E25"),
    }
