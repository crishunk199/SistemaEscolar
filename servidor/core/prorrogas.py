"""
Prórrogas: permiso temporal para que un docente capture fuera de tiempo o corrija calificaciones ya publicadas.

    1. El docente la solicita para una materia y un periodo, con el motivo.
    2. Control escolar la aprueba hasta una fecha (o la rechaza con respuesta).
    3. Mientras está vigente, el docente captura aunque la captura esté cerrada y corrige calificaciones
       publicadas (también por Excel o con el programa). Cada corrección:
         - guarda la versión anterior en el historial (nunca se borra),
         - avisa al alumno por correo con el valor anterior y el nuevo,
         - le vuelve a pedir su enterado con un plazo nuevo.
    4. No sirve para actas cerradas (definitivas): eso es una rectificación de control escolar.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .flujo import _correo, _correo_de_calificacion, guardar_historial, objeto_cal, registrar_evento, sumar_dias_habiles
from .models import Calificacion, Prorroga, RolPersonal
from .roles import puede

C = Calificacion
# estados publicados que se pueden corregir con prórroga (no las que están en revisión ni las definitivas)
CORREGIBLES = {C.PUBLICADA, C.ENTERADO, C.ENTERADO_TACITO, C.RESUELTA}
DIAS_MAXIMOS = 30


class ErrorProrroga(Exception):
    pass


def vigente(user, asignacion, periodo):
    maestro = getattr(user, "maestro", None)
    if maestro is None:
        return None
    return (Prorroga.objects.filter(maestro=maestro, asignacion=asignacion, periodo=periodo, estado=Prorroga.APROBADA,
                                    vence__gt=timezone.now()).order_by("-vence").first())


def _correos_control_escolar():
    User = get_user_model()
    ids = RolPersonal.objects.filter(rol="control_escolar").values_list("usuario_id", flat=True)
    return [e for e in User.objects.filter(pk__in=ids, is_active=True).values_list("email", flat=True) if e]


@transaction.atomic
def solicitar(maestro, asignacion, periodo, motivo):
    motivo = (motivo or "").strip()
    if asignacion.maestro_id != maestro.id:
        raise ErrorProrroga("Solo puedes pedir prórroga para tus materias.")
    if periodo.ciclo_id != asignacion.grupo.ciclo_id:
        raise ErrorProrroga("El periodo no corresponde a la materia.")
    if len(motivo) < 15:
        raise ErrorProrroga("Explica el motivo (por ejemplo: «error al capturar a 3 alumnos» o «entregaron trabajos tarde»).")
    abiertas = Prorroga.objects.filter(maestro=maestro, asignacion=asignacion, periodo=periodo)
    if abiertas.filter(estado=Prorroga.SOLICITADA).exists():
        raise ErrorProrroga("Ya tienes una solicitud pendiente para esta materia y periodo.")
    if any(p.vigente for p in abiertas.filter(estado=Prorroga.APROBADA)):
        raise ErrorProrroga("Ya tienes una prórroga vigente para esta materia y periodo.")
    p = Prorroga.objects.create(maestro=maestro, asignacion=asignacion, periodo=periodo, motivo=motivo[:2000])
    registrar_evento(maestro.usuario, "prorroga_solicitar", f"prorroga:{p.id}",
                     {"asignacion": asignacion.id, "periodo": periodo.id})
    destinos = _correos_control_escolar()
    transaction.on_commit(lambda: [_correo(d, "Solicitud de prórroga", (
        f"{maestro} pide prórroga para {asignacion.materia} {asignacion.grupo} · {periodo.nombre}.\n"
        f"Motivo: {motivo}\n\nResuélvela en Panel → Prórrogas.\n")) for d in destinos])
    return p


@transaction.atomic
def resolver(prorroga, usuario, aprobar, respuesta="", vence=None):
    if not puede(usuario, "resolver_prorrogas"):
        raise ErrorProrroga("Solo control escolar resuelve prórrogas.")
    p = Prorroga.objects.select_for_update().get(pk=prorroga.pk)
    if p.estado != Prorroga.SOLICITADA:
        raise ErrorProrroga("Esta solicitud ya fue resuelta.")
    ahora = timezone.now()
    if aprobar:
        if vence is None or vence <= ahora:
            raise ErrorProrroga("Indica hasta cuándo vale la prórroga (una fecha futura).")
        if vence > ahora + timedelta(days=DIAS_MAXIMOS):
            raise ErrorProrroga(f"La prórroga puede ser de máximo {DIAS_MAXIMOS} días.")
        p.estado, p.vence = Prorroga.APROBADA, vence
    else:
        if len((respuesta or "").strip()) < 5:
            raise ErrorProrroga("Explica al docente por qué no procede.")
        p.estado = Prorroga.RECHAZADA
    p.respuesta, p.resuelta_por, p.resuelta_en = (respuesta or "").strip()[:1000], usuario, ahora
    p.save()
    registrar_evento(usuario, "prorroga_" + ("aprobar" if aprobar else "rechazar"), f"prorroga:{p.id}",
                     {"vence": p.vence.isoformat() if p.vence else None})
    texto = (f"Tu prórroga para {p.asignacion.materia} {p.asignacion.grupo} · {p.periodo.nombre} fue "
             + (f"APROBADA hasta el {timezone.localtime(p.vence):%d/%m/%Y %H:%M}. Ya puedes capturar y corregir.\n"
                if aprobar else "rechazada.\n") + (f"\n{p.respuesta}\n" if p.respuesta else ""))
    transaction.on_commit(lambda: _correo(p.maestro.usuario.email, "Respuesta a tu solicitud de prórroga", texto))
    return p


@transaction.atomic
def cancelar(prorroga, maestro):
    if prorroga.maestro_id != maestro.id or prorroga.estado != Prorroga.SOLICITADA:
        raise ErrorProrroga("No se puede cancelar.")
    prorroga.estado = Prorroga.CANCELADA
    prorroga.save(update_fields=["estado"])


def corregir(cal, usuario, valor, faltas, prorroga):
    """Corrige una calificación publicada durante una prórroga vigente (se llama dentro de una transacción)."""
    if cal.estado not in CORREGIBLES:
        raise ErrorProrroga("Esta calificación no se puede corregir con prórroga.")
    anterior = cal.valor
    ahora = timezone.now()
    cal.valor, cal.faltas = valor, faltas
    cal.version += 1
    cal.estado = C.PUBLICADA          # el alumno debe volver a dar su enterado
    cal.publicada_en = ahora
    cal.vence_en = sumar_dias_habiles(ahora, cal.periodo.dias_enterado)
    cal.notificada_en = cal.vista_en = None  # el aviso anterior era de la otra calificación
    cal.capturada_por = usuario
    cal.save()
    guardar_historial(cal, usuario, f"Corrección con prórroga: {prorroga.motivo[:180]}")
    registrar_evento(usuario, "correccion_prorroga", objeto_cal(cal),
                     {"anterior": str(anterior), "nueva": str(valor), "version": cal.version, "prorroga": prorroga.id})
    texto = (f"Tu calificación de {cal.asignacion.materia} ({cal.periodo.nombre}) cambió de {anterior} a {valor}.\n"
             f"Tu docente la corrigió con autorización de control escolar.\n\n"
             f"Revísala y da tu enterado (o pide revisión) antes del {timezone.localtime(cal.vence_en):%d/%m/%Y}.\n")
    transaction.on_commit(lambda: _correo_de_calificacion(cal, "Tu calificación fue corregida", texto))
    return cal
