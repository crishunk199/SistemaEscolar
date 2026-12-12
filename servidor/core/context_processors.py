from django.conf import settings


def escuela(request):
    return {"NOMBRE_ESCUELA": settings.NOMBRE_ESCUELA}
