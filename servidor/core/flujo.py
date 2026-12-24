"""
Flujo de enterado y revisión de calificaciones (versión universitaria).

Ninguna calificación llega a DEFINITIVA sin una de estas evidencias:
  1. ENTERADO      el alumno confirmó desde su cuenta con contraseña + código enviado a su correo
  2. RESUELTA      el alumno pidió revisión, el docente respondió y coordinación resolvió
  3. ENTERADO_TACITO  venció el plazo, el periodo lo permite y hay prueba de que se le notificó
  4. ENTERADO (presencial)  control escolar registró la firma en papel, con nota

    CAPTURADA ─publicar─► PUBLICADA ─enterado─► ENTERADO ───────────────┐
                              │ └─vence plazo (si se permite)─► ENTERADO_TACITO ─┤
                              └─pide revisión─► EN_REVISION                      ├─cerrar acta─► DEFINITIVA
                                   docente ratifica/modifica ─► PUBLICADA        │      └─rectificación (nueva versión)
                                   2.ª inconformidad ─► ESCALADA ─coordinación─► RESUELTA ┘
"""
import hashlib
import json
import logging
import secrets
import smtplib
import threading
import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.core.mail import get_connection, send_mail
from django.db import connection, transaction
from django.utils import timezone

from .roles import puede
from .models import (
    AcuseCalificacion, Acta, Alumno, BitacoraEvento, Calificacion, CodigoVerificacion, DiaInhabil,
    HistorialCalificacion, SolicitudRevision,
)

C = Calificacion
log = logging.getLogger("core")


class ErrorFlujo(Exception):
    pass


# ------------------------------------------------------------------ utilidades

def hash_json(datos):
    texto = json.dumps(datos, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def sumar_dias_habiles(desde, dias):
    """Fecha y hora límite: fin del día hábil número `dias` después de `desde` (sin fines de semana ni inhábiles)."""
    local = timezone.localtime(desde).date()
    inhabiles = set(DiaInhabil.objects.filter(fecha__gte=local).values_list("fecha", flat=True))
    contados = 0
    fecha = local
    while contados < dias:
        fecha += timedelta(days=1)
        if fecha.weekday() < 5 and fecha not in inhabiles:
            contados += 1
    return timezone.make_aware(datetime.combine(fecha, time(23, 59, 59)))


def ip_de(request):
    from .servicios import ip_real
    return ip_real(request)


def correo_configurado():
    """False si los correos solo se imprimen en la consola del servidor (no hay ESCUELA_SMTP_SERVIDOR)."""
    return settings.EMAIL_BACKEND != "core.correo_consola.CorreoConsola"


def _registrar_correo_fallido(destinatario, error):
    # sin el asunto ni el texto del error: pueden llevar el código de confirmación o la dirección completa
    codigo = getattr(error, "smtp_code", "")
    log.error("No se pudo enviar un correo a %s: %s %s", enmascarar(destinatario), type(error).__name__, codigo)


def _correo(destinatario, asunto, cuerpo):
    if not destinatario:
        return False
    try:
        return send_mail(f"[{settings.NOMBRE_ESCUELA}] {asunto}", cuerpo, None, [destinatario]) > 0
    except Exception as e:  # un correo caído no debe tumbar la operación, pero sí quedar registrado
        _registrar_correo_fallido(destinatario, e)
        return False


def _correo_de_calificacion(cal, asunto, cuerpo):
    """Avisa al alumno de un cambio en su calificación y anota la notificación solo si el correo salió."""
    if _correo(cal.alumno.usuario.email, asunto, cuerpo) and correo_configurado():
        Calificacion.objects.filter(pk=cal.pk, publicada_en=cal.publicada_en).update(notificada_en=timezone.now())


def en_segundo_plano(funcion, *args):
    """Corre una tarea larga (muchos correos) sin dejar esperando a quien usa la página."""
    def tarea():
        try:
            funcion(*args)
        except Exception:
            log.exception("Falló una tarea en segundo plano: %s", funcion.__name__)

    if not settings.AVISOS_EN_SEGUNDO_PLANO:
        return tarea()

    def en_hilo():
        try:
            tarea()
        finally:
            connection.close()  # cada hilo abre su propia conexión a la base

    threading.Thread(target=en_hilo, name=funcion.__name__).start()


# ------------------------------------------------------------------ bitácora encadenada

def registrar_evento(actor, accion, objeto, datos=None):
    with transaction.atomic():
        ultimo = BitacoraEvento.objects.select_for_update().order_by("-id").first()
        prev = ultimo.hash_actual if ultimo else "0" * 64
        creado = timezone.now()
        datos = json.loads(json.dumps(datos or {}, default=str))
        h = hash_json({"prev": prev, "accion": accion, "objeto": objeto, "datos": datos,
                       "actor": actor.pk if actor else None, "creado": creado.isoformat()})
        return BitacoraEvento.objects.create(actor=actor, accion=accion, objeto=objeto, datos=datos,
                                             creado=creado, hash_prev=prev, hash_actual=h)


def verificar_bitacora():
    """Recalcula toda la cadena. Devuelve (ok, total, id_del_primer_evento_alterado)."""
    prev = "0" * 64
    total = 0
    for e in BitacoraEvento.objects.order_by("id").iterator():
        total += 1
        esperado = hash_json({"prev": prev, "accion": e.accion, "objeto": e.objeto, "datos": e.datos,
                              "actor": e.actor_id, "creado": e.creado.isoformat()})
        if e.hash_prev != prev or e.hash_actual != esperado:
            return False, total, e.id
        prev = e.hash_actual
    return True, total, None


def objeto_cal(cal):
    return f"calificacion:{cal.id} {cal.alumno.matricula} {cal.asignacion.materia} {cal.periodo.nombre}"


def guardar_historial(cal, usuario, motivo=""):
    HistorialCalificacion.objects.create(calificacion=cal, version=cal.version, valor=cal.valor, faltas=cal.faltas,
                                         estado=cal.estado, motivo=motivo[:250], usuario=usuario)


# ------------------------------------------------------------------ publicación

def publicar_periodo(periodo, actor=None):
    """Pasa a PUBLICADA todo lo CAPTURADA del periodo, arranca el plazo y avisa por correo a cada alumno.
    Los correos salen después, en segundo plano: su resultado se ve en «Enterados y actas»."""
    ahora = timezone.now()
    vence = sumar_dias_habiles(ahora, periodo.dias_enterado)
    cals = list(Calificacion.objects.filter(periodo=periodo, estado=C.CAPTURADA)
                .select_related("alumno__usuario", "asignacion__materia"))
    if not cals:
        return 0
    with transaction.atomic():
        for cal in cals:
            cal.estado, cal.publicada_en, cal.vence_en = C.PUBLICADA, ahora, vence
            cal.save(update_fields=["estado", "publicada_en", "vence_en", "actualizada"])
            guardar_historial(cal, actor, "Publicada")
        registrar_evento(actor, "publicar", f"periodo:{periodo.id} {periodo}",
                         {"calificaciones": len(cals), "vence": vence.isoformat()})
        transaction.on_commit(lambda: en_segundo_plano(enviar_avisos, periodo))
    return len(cals)


# ------------------------------------------------------------------ avisos por correo de la publicación

AVISO_SIN_CORREO = ("El correo del sistema no está configurado: a los alumnos NO les llegó ningún aviso. "
                    "Avísales por otro medio.")
FALLOS_SEGUIDOS_MAXIMOS = 3  # si el servidor de correo no responde, no se insiste con cientos de alumnos


def _sin_avisar(periodo):
    """Calificaciones que esperan el enterado de un alumno al que no se le ha podido avisar por correo."""
    return Calificacion.objects.filter(periodo=periodo, estado=C.PUBLICADA, notificada_en__isnull=True,
                                       alumno__activo=True)


def resumen_avisos(periodo):
    """Cuántos alumnos están avisados, sin avisar o sin correo registrado, para «Enterados y actas»."""
    pendientes = _sin_avisar(periodo)
    return {
        "configurado": correo_configurado(),
        "enviando": bool(cache.get(f"avisos:{periodo.pk}")),
        "avisados": Calificacion.objects.filter(periodo=periodo, notificada_en__isnull=False)
                    .values("alumno").distinct().count(),
        "sin_avisar": pendientes.exclude(alumno__usuario__email="").values("alumno").distinct().count(),
        "sin_correo": pendientes.filter(alumno__usuario__email="").values("alumno").distinct().count(),
    }


def enviar_avisos(periodo):
    """
    Avisa por correo a los alumnos con calificaciones publicadas que aún no han sido notificados.
    Se puede repetir sin riesgo: a quien ya se le avisó no se le vuelve a escribir. Solo se anota la
    notificación (evidencia para el enterado tácito) cuando el servidor de correo aceptó el mensaje.
    Devuelve {"enviados", "fallidos"} o None si ya había otro envío de este periodo en curso.
    """
    candado = f"avisos:{periodo.pk}"
    if not cache.add(candado, True, 120):
        return None
    enviados = fallidos = seguidos = 0
    intentados = set()
    servidor = get_connection()
    try:
        while seguidos < FALLOS_SEGUIDOS_MAXIMOS:
            por_alumno = {}
            for c in (_sin_avisar(periodo).exclude(alumno__usuario__email="").exclude(pk__in=intentados)
                      .select_related("alumno__usuario", "asignacion__materia")):
                por_alumno.setdefault(c.alumno_id, []).append(c)
                intentados.add(c.pk)
            if not por_alumno:
                break  # la vuelta extra recoge lo que se publicó mientras se enviaban los primeros
            for lista in por_alumno.values():
                cache.set(candado, True, 120)
                try:
                    _avisar_publicacion(periodo, lista, servidor)
                    enviados, seguidos = enviados + 1, 0
                except Exception as e:
                    fallidos += 1
                    _registrar_correo_fallido(lista[0].alumno.usuario.email, e)
                    if isinstance(e, smtplib.SMTPRecipientsRefused):
                        continue  # solo falla esa dirección; el servidor de correo sí funciona
                    seguidos += 1
                    try:
                        servidor.close()
                    except Exception:
                        log.debug("La conexión de correo ya estaba cerrada")
                    servidor = get_connection()
                    if seguidos >= FALLOS_SEGUIDOS_MAXIMOS:
                        log.error("Se detuvo el envío de avisos de %s: el servidor de correo no responde o "
                                  "rechaza los mensajes. Reintenta desde «Enterados y actas».", periodo)
                        break
    finally:
        try:
            servidor.close()
        except Exception:
            log.debug("La conexión de correo ya estaba cerrada")
        cache.delete(candado)
    registrar_evento(None, "avisos_correo", f"periodo:{periodo.pk} {periodo}",
                     {"alumnos_avisados": enviados if correo_configurado() else 0, "fallidos": fallidos,
                      "correo_configurado": correo_configurado()})
    return {"enviados": enviados, "fallidos": fallidos}


def _avisar_publicacion(periodo, lista, servidor):
    alumno = lista[0].alumno
    ahora = timezone.now()
    vence = max(c.vence_en or ahora for c in lista)
    if any(c.publicada_en and timezone.localdate(c.publicada_en) < timezone.localdate(ahora) for c in lista):
        # el aviso sale tarde: el alumno conserva su plazo completo a partir de hoy
        vence = max(vence, sumar_dias_habiles(ahora, periodo.dias_enterado))
    servidor.open()  # si ya está abierta no hace nada: una sola conexión para todos los alumnos
    materias = "\n".join(f"  - {c.asignacion.materia}" for c in lista)
    send_mail(f"[{settings.NOMBRE_ESCUELA}] Tienes calificaciones publicadas", (
        f"Hola {alumno.usuario.first_name}:\n\nSe publicaron tus calificaciones del {periodo.nombre}:\n{materias}\n\n"
        f"Entra al portal para consultarlas y dar tu ENTERADO o pedir REVISIÓN a más tardar el "
        f"{timezone.localtime(vence):%d/%m/%Y}.\n"), None, [alumno.usuario.email], connection=servidor)
    if correo_configurado():
        _sin_avisar(periodo).filter(pk__in=[c.pk for c in lista]).update(notificada_en=timezone.now(), vence_en=vence)


# ------------------------------------------------------------------ códigos de verificación

def enviar_codigo(usuario, proposito):
    if not usuario.email:
        raise ErrorFlujo("No tienes correo registrado. Pide a control escolar que lo agregue para poder confirmar.")
    ahora = timezone.now()
    recientes = CodigoVerificacion.objects.filter(usuario=usuario, creado__gte=ahora - timedelta(hours=1))
    if recientes.count() >= settings.CODIGOS_POR_HORA:
        raise ErrorFlujo("Ya pediste varios códigos en la última hora. Revisa tu correo (y la carpeta de spam) o espera un poco.")
    # la espera mínima es por trámite: así el alumno puede confirmar varias materias seguidas
    ultimo = recientes.filter(proposito=proposito, usado=False).order_by("-creado").first()
    if ultimo and (ahora - ultimo.creado).total_seconds() < settings.SEGUNDOS_ENTRE_CODIGOS:
        raise ErrorFlujo("Espera unos segundos antes de pedir otro código.")
    CodigoVerificacion.objects.filter(usuario=usuario, usado=False).update(usado=True)
    codigo = f"{secrets.randbelow(10**6):06d}"
    CodigoVerificacion.objects.create(
        usuario=usuario, proposito=proposito, codigo_hash=hashlib.sha256(codigo.encode()).hexdigest(),
        vence=timezone.now() + timedelta(minutes=10))
    if not _correo(usuario.email, f"Código de confirmación: {codigo}", (
            f"Tu código para confirmar en el portal de calificaciones es:\n\n    {codigo}\n\n"
            "Vence en 10 minutos. Si tú no lo pediste, ignora este correo y cambia tu contraseña.\n")):
        raise ErrorFlujo("No se pudo enviar el correo con el código. Inténtalo más tarde.")
    return enmascarar(usuario.email)


def enmascarar(correo):
    nombre, _, dominio = correo.partition("@")
    return f"{nombre[:2]}{'•' * max(len(nombre) - 2, 1)}@{dominio}"


def verificar_codigo(usuario, proposito, codigo):
    c = CodigoVerificacion.objects.filter(usuario=usuario, proposito=proposito, usado=False).order_by("-creado").first()
    if not c or c.vence < timezone.now():
        raise ErrorFlujo("El código venció. Pide uno nuevo.")
    if c.intentos >= 5:
        c.usado = True
        c.save(update_fields=["usado"])
        raise ErrorFlujo("Demasiados intentos. Pide un código nuevo.")
    if not secrets.compare_digest(c.codigo_hash, hashlib.sha256(codigo.strip().encode()).hexdigest()):
        c.intentos += 1
        c.save(update_fields=["intentos"])
        raise ErrorFlujo("Código incorrecto.")
    c.usado = True
    c.save(update_fields=["usado"])


# ------------------------------------------------------------------ alumno: enterado o revisión

def declaracion(cal, tipo):
    vence = timezone.localtime(cal.vence_en).strftime("%d/%m/%Y") if cal.vence_en else "—"
    base = (f"Yo, {cal.alumno.nombre_completo} (matrícula {cal.alumno.matricula}), consulté mi calificación de "
            f"{cal.valor} en {cal.asignacion.materia}, grupo {cal.asignacion.grupo}, {cal.periodo.nombre} "
            f"(versión {cal.version}).")
    if tipo == "enterado":
        return base + " Declaro que estoy ENTERADO(A) de ella."
    return base + f" Solicito su REVISIÓN dentro del plazo que vence el {vence}."


def contenido_mostrado(cal, tipo, motivo=""):
    return {
        "matricula": cal.alumno.matricula, "alumno": cal.alumno.nombre_completo,
        "materia": cal.asignacion.materia.nombre, "grupo": str(cal.asignacion.grupo),
        "periodo": cal.periodo.nombre, "ciclo": str(cal.periodo.ciclo),
        "calificacion": str(cal.valor), "faltas": cal.faltas, "version": cal.version,
        "declaracion": declaracion(cal, tipo), "motivo": motivo,
    }


def puede_responder(cal, usuario):
    if not hasattr(usuario, "alumno") or cal.alumno_id != usuario.alumno.id:
        raise ErrorFlujo("Esta calificación no es tuya.")
    if cal.estado != C.PUBLICADA:
        raise ErrorFlujo("Esta calificación ya no espera tu respuesta.")
    if cal.vence_en and timezone.now() > cal.vence_en:
        raise ErrorFlujo("El plazo para responder ya venció. Acude a control escolar.")


def _ya_revisada(cal):
    """True si el docente ya respondió una revisión de esta calificación (la siguiente inconformidad escala)."""
    return cal.revisiones.filter(estado__in=[SolicitudRevision.RATIFICADA, SolicitudRevision.MODIFICADA]).exists()


@transaction.atomic
def registrar_respuesta_alumno(cal, usuario, tipo, motivo, hash_esperado, request, metodo):
    """tipo: 'enterado' o 'revision'. hash_esperado asegura que se firma exactamente lo que se mostró."""
    cal = Calificacion.objects.select_for_update().select_related("alumno__usuario", "asignacion__materia",
                                                                 "asignacion__grupo", "periodo").get(pk=cal.pk)
    puede_responder(cal, usuario)
    contenido = contenido_mostrado(cal, tipo, motivo)
    h = hash_json(contenido)
    if h != hash_esperado:
        raise ErrorFlujo("La calificación cambió mientras confirmabas. Revísala de nuevo.")
    acuse = AcuseCalificacion.objects.create(
        calificacion=cal, version=cal.version,
        tipo=AcuseCalificacion.EXPRESO if tipo == "enterado" else AcuseCalificacion.REVISION,
        usuario=usuario, texto_declaracion=contenido["declaracion"], contenido=contenido, hash_contenido=h,
        metodo_auth=metodo, ip=ip_de(request), user_agent=(request.META.get("HTTP_USER_AGENT", "")[:300] if request else ""))
    if tipo == "enterado":
        cal.estado = C.ENTERADO
        sol = None
    else:
        if not motivo.strip():
            raise ErrorFlujo("Escribe el motivo de tu solicitud.")
        escalar = _ya_revisada(cal)
        cal.estado = C.ESCALADA if escalar else C.EN_REVISION
        sol = SolicitudRevision.objects.create(
            calificacion=cal, version=cal.version, motivo=motivo.strip(),
            estado=SolicitudRevision.ESCALADA if escalar else SolicitudRevision.ABIERTA,
            vence_respuesta=sumar_dias_habiles(timezone.now(), cal.periodo.dias_respuesta_docente))
    cal.save(update_fields=["estado", "actualizada"])
    guardar_historial(cal, usuario, "Enterado del alumno" if tipo == "enterado" else "Solicitud de revisión")
    registrar_evento(usuario, "acuse_" + acuse.tipo.lower(), objeto_cal(cal),
                     {"acuse": acuse.id, "hash": h, "ip": acuse.ip, "metodo": metodo,
                      "solicitud": sol.id if sol else None, "escalada": bool(sol and sol.estado == "ESCALADA")})
    if sol:
        transaction.on_commit(lambda: _avisar_solicitud(sol))
    return acuse, sol


def _avisar_solicitud(sol):
    cal = sol.calificacion
    if sol.estado == SolicitudRevision.ESCALADA:
        return  # la ve control escolar en su panel
    _correo(cal.asignacion.maestro.usuario.email, "Solicitud de revisión de calificación", (
        f"{cal.alumno.nombre_completo} ({cal.alumno.matricula}) pidió revisión de su calificación {cal.valor} en "
        f"{cal.asignacion.materia} {cal.asignacion.grupo}, {cal.periodo.nombre}.\n\nMotivo: {sol.motivo}\n\n"
        f"Responde en el sistema antes del {timezone.localtime(sol.vence_respuesta):%d/%m/%Y}.\n"))


# ------------------------------------------------------------------ docente y coordinación

def _nueva_version(cal, nuevo_valor, usuario, motivo):
    try:
        d = Decimal(str(nuevo_valor).replace(",", ".")).quantize(Decimal("0.1"))
    except Exception:
        raise ErrorFlujo("Calificación nueva inválida.")
    if d < 5 or d > 10:
        raise ErrorFlujo("La calificación debe estar entre 5 y 10.")
    anterior = cal.valor
    if d != anterior:
        cal.valor = d
        cal.version += 1
    return anterior, d


@transaction.atomic
def responder_revision(sol, usuario, accion, respuesta, nuevo_valor=None):
    from .servicios import asignaciones_de
    sol = SolicitudRevision.objects.select_for_update().get(pk=sol.pk)
    cal = Calificacion.objects.select_for_update().select_related("asignacion", "periodo", "alumno__usuario").get(
        pk=sol.calificacion_id)
    if sol.estado != SolicitudRevision.ABIERTA:
        raise ErrorFlujo("Esta solicitud ya fue respondida.")
    if not asignaciones_de(usuario).filter(pk=cal.asignacion_id).exists():
        raise ErrorFlujo("No eres el docente de esta materia.")
    if not respuesta.strip():
        raise ErrorFlujo("Escribe la respuesta motivada para el alumno.")
    anterior = cal.valor
    if accion == "modificar":
        anterior, _ = _nueva_version(cal, nuevo_valor, usuario, respuesta)
        sol.estado = SolicitudRevision.MODIFICADA if cal.valor != anterior else SolicitudRevision.RATIFICADA
    else:
        sol.estado = SolicitudRevision.RATIFICADA
    sol.respuesta, sol.respondida_por, sol.respondida_en = respuesta.strip(), usuario, timezone.now()
    sol.save()
    # vuelve al alumno con plazo nuevo: puede dar enterado o inconformarse otra vez (eso escala)
    cal.estado = C.PUBLICADA
    cal.publicada_en = timezone.now()
    cal.vence_en = sumar_dias_habiles(cal.publicada_en, cal.periodo.dias_enterado)
    cal.notificada_en = cal.vista_en = None  # el aviso anterior no prueba que conozca esta respuesta
    cal.save()
    guardar_historial(cal, usuario, f"Revisión {sol.get_estado_display().lower()}: {respuesta}")
    registrar_evento(usuario, "revision_" + sol.estado.lower(), objeto_cal(cal),
                     {"solicitud": sol.id, "anterior": anterior, "nueva": cal.valor, "version": cal.version})
    transaction.on_commit(lambda: _correo_de_calificacion(cal, "Respuesta a tu solicitud de revisión", (
        f"Tu docente respondió tu solicitud sobre {cal.asignacion.materia}.\nCalificación: {cal.valor}\n"
        f"Respuesta: {sol.respuesta}\n\nEntra al portal para dar tu enterado o, si sigues inconforme, "
        f"pedir que lo revise coordinación, antes del {timezone.localtime(cal.vence_en):%d/%m/%Y}.\n")))
    return sol


@transaction.atomic
def resolver_escalada(sol, usuario, respuesta, nuevo_valor=None):
    if not puede(usuario, "resolver_escaladas"):
        raise ErrorFlujo("Solo coordinación académica puede resolver revisiones escaladas.")
    sol = SolicitudRevision.objects.select_for_update().get(pk=sol.pk)
    cal = Calificacion.objects.select_for_update().select_related("alumno__usuario").get(pk=sol.calificacion_id)
    if sol.estado != SolicitudRevision.ESCALADA:
        raise ErrorFlujo("Esta solicitud no está escalada.")
    if not respuesta.strip():
        raise ErrorFlujo("Escribe el dictamen o resolución.")
    anterior = cal.valor
    if nuevo_valor not in (None, ""):
        _nueva_version(cal, nuevo_valor, usuario, respuesta)
    sol.estado, sol.respuesta, sol.respondida_por, sol.respondida_en = (
        SolicitudRevision.RESUELTA, respuesta.strip(), usuario, timezone.now())
    sol.save()
    cal.estado = C.RESUELTA
    cal.save()
    guardar_historial(cal, usuario, f"Resolución de coordinación: {respuesta}")
    registrar_evento(usuario, "revision_resuelta", objeto_cal(cal),
                     {"solicitud": sol.id, "anterior": anterior, "nueva": cal.valor, "version": cal.version})
    transaction.on_commit(lambda: _correo(cal.alumno.usuario.email, "Resolución de tu solicitud de revisión", (
        f"Coordinación resolvió tu solicitud sobre {cal.asignacion.materia}.\nCalificación final: {cal.valor}\n"
        f"Resolución: {sol.respuesta}\n")))
    return sol


@transaction.atomic
def registrar_presencial(cal, usuario, nota):
    """Control escolar registra que el alumno firmó en papel (o dio su enterado en persona)."""
    if not puede(usuario, "registrar_presencial"):
        raise ErrorFlujo("Solo control escolar puede registrar un enterado presencial.")
    cal = Calificacion.objects.select_for_update().select_related("alumno", "asignacion__materia",
                                                                 "asignacion__grupo", "periodo").get(pk=cal.pk)
    if cal.estado != C.PUBLICADA:
        raise ErrorFlujo("Solo se puede registrar en calificaciones publicadas que esperan enterado.")
    if len(nota.strip()) < 5:
        raise ErrorFlujo("Describe la evidencia (por ejemplo: «firmó acta impresa el 12/12, folio 34»).")
    contenido = contenido_mostrado(cal, "enterado", nota.strip())
    h = hash_json(contenido)
    AcuseCalificacion.objects.create(calificacion=cal, version=cal.version, tipo=AcuseCalificacion.PRESENCIAL,
                                     usuario=usuario, texto_declaracion=contenido["declaracion"], contenido=contenido,
                                     hash_contenido=h, metodo_auth="control_escolar")
    cal.estado = C.ENTERADO
    cal.save(update_fields=["estado", "actualizada"])
    guardar_historial(cal, usuario, f"Enterado presencial: {nota}")
    registrar_evento(usuario, "acuse_presencial", objeto_cal(cal), {"hash": h, "nota": nota})


# ------------------------------------------------------------------ plazos (correr una vez al día)

def aplicar_plazos(ahora=None):
    """Enterado tácito donde proceda y lista de pendientes vencidos. Devuelve un resumen."""
    ahora = ahora or timezone.now()
    resumen = {"tacitos": 0, "sin_evidencia": [], "revisiones_vencidas": []}
    # limpieza: sesiones del programa caducadas y códigos de correo viejos
    from .models import TokenAPI
    limite = ahora - timedelta(days=settings.DIAS_VIGENCIA_TOKEN)
    TokenAPI.objects.filter(ultimo_uso__lt=limite).delete()
    TokenAPI.objects.filter(ultimo_uso__isnull=True, creado__lt=limite).delete()
    CodigoVerificacion.objects.filter(creado__lt=ahora - timedelta(days=1)).delete()
    for cal in Calificacion.objects.filter(estado=C.PUBLICADA, vence_en__lt=ahora).select_related(
            "periodo", "alumno__usuario", "asignacion__materia", "asignacion__grupo"):
        notificado = cal.notificada_en or cal.vista_en
        if cal.periodo.permite_enterado_tacito and notificado:
            with transaction.atomic():
                contenido = contenido_mostrado(cal, "enterado")
                contenido["declaracion"] = (f"Enterado tácito: venció el plazo del {timezone.localtime(cal.vence_en):%d/%m/%Y} "
                                            "sin que el alumno pidiera revisión.")
                contenido["evidencia_notificacion"] = {
                    "correo_enviado": cal.notificada_en.isoformat() if cal.notificada_en else None,
                    "vista_en_portal": cal.vista_en.isoformat() if cal.vista_en else None}
                h = hash_json(contenido)
                AcuseCalificacion.objects.create(calificacion=cal, version=cal.version, tipo=AcuseCalificacion.TACITO,
                                                 texto_declaracion=contenido["declaracion"], contenido=contenido,
                                                 hash_contenido=h, metodo_auth="vencimiento_de_plazo")
                cal.estado = C.ENTERADO_TACITO
                cal.save(update_fields=["estado", "actualizada"])
                guardar_historial(cal, None, "Enterado tácito por vencimiento")
                registrar_evento(None, "acuse_tacito", objeto_cal(cal), {"hash": h})
            resumen["tacitos"] += 1
        else:
            resumen["sin_evidencia"].append(cal.id)
    resumen["revisiones_vencidas"] = list(SolicitudRevision.objects.filter(
        estado=SolicitudRevision.ABIERTA, vence_respuesta__lt=ahora).values_list("id", flat=True))
    # asigna plazo a lo publicado antes de que existiera el flujo
    for cal in Calificacion.objects.filter(estado=C.PUBLICADA, vence_en__isnull=True).select_related("periodo"):
        cal.vence_en = sumar_dias_habiles(ahora, cal.periodo.dias_enterado)
        cal.save(update_fields=["vence_en"])
    return resumen


# ------------------------------------------------------------------ acta y rectificación

def estado_acta(asignacion, periodo):
    """(lista_para_cerrar, pendientes) donde pendientes es una lista de textos.
    Cuenta a los alumnos del grupo y también a quien ya cambió de grupo o de ciclo pero tiene calificación aquí."""
    pendientes = []
    cals = {c.alumno_id: c for c in Calificacion.objects.filter(
        asignacion=asignacion, periodo=periodo, alumno__activo=True).select_related("alumno__usuario")}
    if not cals:
        return False, ["No hay calificaciones en esta acta"]
    for al in Alumno.objects.filter(grupo=asignacion.grupo, activo=True).select_related("usuario"):
        c = cals.pop(al.id, None)
        if not c:
            pendientes.append(f"{al.nombre_completo}: sin calificación")
        elif c.estado not in C.LISTAS_PARA_CIERRE:
            pendientes.append(f"{al.nombre_completo}: {c.get_estado_display()}")
    for c in cals.values():  # los que ya no están en el grupo
        if c.estado not in C.LISTAS_PARA_CIERRE:
            pendientes.append(f"{c.alumno.nombre_completo} (ya no está en el grupo): {c.get_estado_display()}")
    return not pendientes, pendientes


@transaction.atomic
def cerrar_acta(asignacion, periodo, usuario):
    if not puede(usuario, "cerrar_actas"):
        raise ErrorFlujo("Solo control escolar puede cerrar actas.")
    if Acta.objects.filter(asignacion=asignacion, periodo=periodo).exists():
        raise ErrorFlujo("Esta acta ya está cerrada.")
    lista, pendientes = estado_acta(asignacion, periodo)
    if not lista:
        raise ErrorFlujo("No se puede cerrar: " + "; ".join(pendientes[:10]))
    renglones = []
    for c in Calificacion.objects.select_for_update().filter(
            asignacion=asignacion, periodo=periodo, alumno__activo=True).select_related("alumno__usuario"):
        acuse = c.acuses.filter(version=c.version).order_by("-creado").first() or c.acuses.order_by("-creado").first()
        renglones.append({"matricula": c.alumno.matricula, "alumno": c.alumno.nombre_completo,
                          "calificacion": str(c.valor), "faltas": c.faltas, "version": c.version,
                          "estado": c.estado, "acuse": acuse.tipo if acuse else None,
                          "hash_acuse": acuse.hash_contenido if acuse else None})
        c.estado = C.DEFINITIVA
        c.save(update_fields=["estado", "actualizada"])
        guardar_historial(c, usuario, "Acta cerrada")
    renglones.sort(key=lambda r: r["alumno"])
    contenido = {"escuela": settings.NOMBRE_ESCUELA, "ciclo": str(periodo.ciclo), "periodo": periodo.nombre,
                 "materia": asignacion.materia.nombre, "grupo": str(asignacion.grupo),
                 "docente": str(asignacion.maestro), "cerrada_por": usuario.get_full_name() or usuario.username,
                 "cerrada_en": timezone.now().isoformat(), "alumnos": renglones}
    acta = Acta.objects.create(asignacion=asignacion, periodo=periodo, folio=uuid.uuid4(), contenido=contenido,
                               hash_contenido=hash_json(contenido), cerrada_por=usuario)
    registrar_evento(usuario, "cerrar_acta", f"acta:{acta.folio}", {"hash": acta.hash_contenido,
                                                                    "alumnos": len(renglones)})
    return acta


@transaction.atomic
def rectificar(cal, usuario, nuevo_valor, motivo):
    """Cambio a una calificación DEFINITIVA: nueva versión, motivada y registrada. Nunca se borra la anterior."""
    if not puede(usuario, "rectificar"):
        raise ErrorFlujo("Solo control escolar puede autorizar rectificaciones.")
    cal = Calificacion.objects.select_for_update().get(pk=cal.pk)
    if cal.estado != C.DEFINITIVA:
        raise ErrorFlujo("Solo se rectifican calificaciones definitivas (acta cerrada).")
    if len(motivo.strip()) < 10:
        raise ErrorFlujo("Escribe el motivo y la autorización (por ejemplo: «error de captura, oficio 123 de dirección»).")
    anterior, nueva = _nueva_version(cal, nuevo_valor, usuario, motivo)
    if anterior == nueva:
        raise ErrorFlujo("La calificación nueva es igual a la actual.")
    cal.save()
    guardar_historial(cal, usuario, f"Rectificación: {motivo}")
    registrar_evento(usuario, "rectificacion", objeto_cal(cal),
                     {"anterior": anterior, "nueva": nueva, "version": cal.version, "motivo": motivo})
    return cal
