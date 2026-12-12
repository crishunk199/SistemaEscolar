import re

from django.conf import settings

_HEX = re.compile(r"^#[0-9a-fA-F]{3,8}$")


def _color(valor, defecto):
    return valor if _HEX.match(valor or "") else defecto  # evita inyectar CSS con un valor mal escrito


def escuela(request):
    return {
        "NOMBRE_ESCUELA": settings.NOMBRE_ESCUELA,
        "SIGLAS_ESCUELA": settings.SIGLAS_ESCUELA[:6],
        "COLOR_PRIMARIO": _color(settings.COLOR_PRIMARIO, "#005cab"),
        "COLOR_ACENTO": _color(settings.COLOR_ACENTO, "#b5452b"),
    }
