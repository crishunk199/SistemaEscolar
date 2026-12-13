"""Citas de aclaración y asesoría con el docente, a partir de su horario de atención semanal."""
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from .flujo import _correo, registrar_evento
from .models import Asignacion, Cita, DiaInhabil, Maestro

DIAS_A_MOSTRAR = 14          # cuántos días hacia adelante puede agendar el alumno
HORAS_ANTICIPACION = 2       # no se agenda una cita que empieza en menos de 2 horas
CITAS_ACTIVAS_MAXIMAS = 2    # por alumno con el mismo docente


class ErrorCita(Exception):
    pass


def maestros_del_alumno(alumno):
    """Docentes que le dan clase al alumno en su grupo actual, y su tutor del ciclo."""
    if not alumno.grupo_id:
        return Maestro.objects.none()
    from .models import Tutoria
    ids = set(Asignacion.objects.filter(grupo_id=alumno.grupo_id).values_list("maestro_id", flat=True))
    ids |= set(Tutoria.objects.filter(alumno=alumno, ciclo_id=alumno.grupo.ciclo_id).values_list("tutor_id", flat=True))
    return Maestro.objects.filter(pk__in=ids).select_related("usuario").prefetch_related("horarios")


def _aware(dia, hora):
    return timezone.make_aware(datetime.combine(dia, hora), timezone.get_current_timezone())


def espacios_libres(maestro, dias=DIAS_A_MOSTRAR, desde=None):
    """Lista de días con sus espacios libres: [{"fecha", "espacios": [{"inicio", "fin", "lugar"}]}]."""
    ahora = desde or timezone.now()
    primero = timezone.localdate(ahora)
    limite = ahora + timedelta(hours=HORAS_ANTICIPACION)
    horarios = list(maestro.horarios.filter(activo=True))
    if not horarios:
        return []
    inhabiles = set(DiaInhabil.objects.filter(fecha__gte=primero, fecha__lte=primero + timedelta(days=dias))
                    .values_list("fecha", flat=True))
    ocupados = set(Cita.objects.filter(maestro=maestro, estado__in=Cita.ACTIVAS, inicio__gte=ahora)
                   .values_list("inicio", flat=True))
    resultado = []
    for i in range(dias + 1):
        dia = primero + timedelta(days=i)
        if dia in inhabiles:
            continue
        espacios = []
        for h in horarios:
            if h.dia != dia.weekday():
                continue
            inicio, fin_bloque = _aware(dia, h.inicio), _aware(dia, h.fin)
            paso = timedelta(minutes=h.minutos)
            while inicio + paso <= fin_bloque:
                if inicio >= limite and inicio not in ocupados:
                    espacios.append({"inicio": inicio, "fin": inicio + paso, "lugar": h.lugar})
                inicio += paso
        if espacios:
            espacios.sort(key=lambda e: e["inicio"])
            resultado.append({"fecha": dia, "espacios": espacios})
    return resultado


def _buscar_espacio(maestro, inicio):
    for dia in espacios_libres(maestro):
        for e in dia["espacios"]:
            if e["inicio"] == inicio:
                return e
    return None


def _txt(dt):
    return timezone.localtime(dt).strftime("%d/%m/%Y a las %H:%M")


def agendar(alumno, maestro, inicio, motivo, tipo=Cita.ACLARACION, calificacion=None, revision=None,
            por_docente=False, lugar=None, minutos=None):
    """El alumno elige un espacio libre del horario del docente, o el docente cita al alumno."""
    motivo = (motivo or "").strip()
    if len(motivo) < 10:
        raise ErrorCita("Escribe el motivo de la cita (al menos una frase).")
    if tipo not in dict(Cita.TIPOS):
        raise ErrorCita("Tipo de cita inválido.")
    if not maestros_del_alumno(alumno).filter(pk=maestro.pk).exists():
        raise ErrorCita("Solo puedes agendar con docentes que te dan clase.")
    if calificacion and calificacion.alumno_id != alumno.id:
        raise ErrorCita("Calificación inválida.")
    if por_docente:
        if inicio < timezone.now() + timedelta(minutes=30):
            raise ErrorCita("Elige una fecha y hora futura.")
        duracion = timedelta(minutes=minutos or 20)
        espacio = {"inicio": inicio, "fin": inicio + duracion, "lugar": lugar or "Cubículo de docentes"}
    else:
        espacio = _buscar_espacio(maestro, inicio)
        if not espacio:
            raise ErrorCita("Ese horario ya no está disponible. Elige otro.")
        activas = Cita.objects.filter(alumno=alumno, maestro=maestro, estado__in=Cita.ACTIVAS).count()
        if activas >= CITAS_ACTIVAS_MAXIMAS:
            raise ErrorCita("Ya tienes citas pendientes con este docente. Espera a que se atiendan o cancela una.")
    try:
        with transaction.atomic():
            cita = Cita.objects.create(
                maestro=maestro, alumno=alumno, tipo=tipo, inicio=espacio["inicio"], fin=espacio["fin"],
                lugar=espacio["lugar"], motivo=motivo[:2000], calificacion=calificacion, revision=revision,
                estado=Cita.CONFIRMADA if por_docente else Cita.SOLICITADA, citada_por_docente=por_docente)
    except IntegrityError:
        raise ErrorCita("Alguien acaba de tomar ese horario. Elige otro.")
    registrar_evento(maestro.usuario if por_docente else alumno.usuario, "cita_" + ("citar" if por_docente else "solicitar"),
                     f"cita:{cita.id}", {"inicio": cita.inicio.isoformat()})
    if por_docente:
        transaction.on_commit(lambda: _correo(alumno.usuario.email, "Tu docente te citó", (
            f"{maestro} te citó el {_txt(cita.inicio)} en {cita.lugar}.\nAsunto: {cita.motivo}\n\n"
            "Si no puedes asistir, cancélala en el portal y agenda otro horario.\n")))
    else:
        transaction.on_commit(lambda: _correo(maestro.usuario.email, "Nueva solicitud de cita", (
            f"{alumno} pidió una cita el {_txt(cita.inicio)} ({cita.get_tipo_display()}).\n"
            f"Motivo: {cita.motivo}\n\nConfírmala o reprográmala en tu panel de aclaraciones.\n")))
    return cita


def _del_docente(cita, maestro):
    if cita.maestro_id != maestro.id:
        raise ErrorCita("Esta cita no es tuya.")


@transaction.atomic
def confirmar(cita, maestro):
    _del_docente(cita, maestro)
    if cita.estado != Cita.SOLICITADA:
        raise ErrorCita("Solo se confirman citas solicitadas.")
    cita.estado = Cita.CONFIRMADA
    cita.save()
    transaction.on_commit(lambda: _correo(cita.alumno.usuario.email, "Cita confirmada", (
        f"{cita.maestro} confirmó tu cita del {_txt(cita.inicio)} en {cita.lugar}.\n")))
    return cita


@transaction.atomic
def reprogramar(cita, maestro, nuevo_inicio, nota=""):
    _del_docente(cita, maestro)
    if not cita.activa:
        raise ErrorCita("La cita ya no está activa.")
    if nuevo_inicio < timezone.now() + timedelta(minutes=30):
        raise ErrorCita("Elige una fecha y hora futura.")
    duracion = cita.fin - cita.inicio
    try:
        with transaction.atomic():
            cita.inicio, cita.fin, cita.estado = nuevo_inicio, nuevo_inicio + duracion, Cita.CONFIRMADA
            if nota.strip():
                cita.nota = nota.strip()
            cita.save()
    except IntegrityError:
        raise ErrorCita("Ya tienes otra cita a esa hora.")
    transaction.on_commit(lambda: _correo(cita.alumno.usuario.email, "Tu cita cambió de horario", (
        f"{cita.maestro} movió tu cita al {_txt(cita.inicio)} en {cita.lugar}.\n{cita.nota}\n")))
    return cita


@transaction.atomic
def cerrar(cita, maestro, estado, nota=""):
    """El docente marca la cita como atendida o como inasistencia."""
    _del_docente(cita, maestro)
    if estado not in (Cita.ATENDIDA, Cita.NO_ASISTIO):
        raise ErrorCita("Estado inválido.")
    if not cita.activa:
        raise ErrorCita("La cita ya no está activa.")
    if cita.inicio > timezone.now():
        raise ErrorCita("La cita todavía no ocurre.")
    cita.estado, cita.nota = estado, (nota.strip() or cita.nota)
    cita.save()
    registrar_evento(maestro.usuario, "cita_" + estado.lower(), f"cita:{cita.id}", {})
    return cita


@transaction.atomic
def cancelar(cita, usuario, motivo=""):
    es_docente = hasattr(usuario, "maestro") and cita.maestro_id == usuario.maestro.id
    es_alumno = hasattr(usuario, "alumno") and cita.alumno_id == usuario.alumno.id
    if not (es_docente or es_alumno):
        raise ErrorCita("No puedes cancelar esta cita.")
    if not cita.activa:
        raise ErrorCita("La cita ya no está activa.")
    if es_alumno and cita.inicio < timezone.now() + timedelta(hours=1):
        raise ErrorCita("Ya falta menos de una hora: avisa directamente a tu docente.")
    cita.estado = Cita.CANCELADA
    if motivo.strip():
        cita.nota = ("Cancelada: " + motivo.strip())[:2000]
    cita.save()
    destino = cita.alumno.usuario.email if es_docente else cita.maestro.usuario.email
    quien = str(cita.maestro) if es_docente else str(cita.alumno)
    transaction.on_commit(lambda: _correo(destino, "Cita cancelada", (
        f"{quien} canceló la cita del {_txt(cita.inicio)}.\n{motivo}\n")))
    return cita


def leer_inicio(texto):
    """Convierte '2026-12-15T10:20' (del formulario) a fecha con zona horaria."""
    try:
        dt = datetime.fromisoformat((texto or "").strip())
    except ValueError:
        raise ErrorCita("Fecha u hora inválida.")
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def validar_horario(inicio, fin, minutos):
    if not inicio or not fin or fin <= inicio:
        raise ErrorCita("La hora de fin debe ser después de la de inicio.")
    total = (datetime.combine(datetime.min, fin) - datetime.combine(datetime.min, inicio)).seconds / 60
    if total < minutos:
        raise ErrorCita("El bloque debe durar al menos una cita.")

