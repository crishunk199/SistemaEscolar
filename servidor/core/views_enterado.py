"""Pantallas del flujo de enterado, revisión y actas."""
import io
from collections import Counter

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from . import flujo
from .flujo import ErrorFlujo
from .models import Acta, Asignacion, Calificacion, Periodo, SolicitudRevision
from .roles import puede, requiere
from .servicios import asignaciones_de
C = Calificacion


# ================================================================== alumno

def _cal_del_alumno(request, cal_id):
    if not hasattr(request.user, "alumno"):
        raise Http404
    return get_object_or_404(
        Calificacion.objects.select_related("asignacion__materia", "asignacion__grupo", "asignacion__maestro__usuario",
                                            "periodo__ciclo", "alumno__usuario").exclude(estado=C.CAPTURADA),
        pk=cal_id, alumno=request.user.alumno, periodo__publicado=True)


@login_required
def calificacion_alumno(request, cal_id):
    cal = _cal_del_alumno(request, cal_id)
    if not cal.vista_en:
        cal.vista_en = timezone.now()
        cal.save(update_fields=["vista_en"])
    if request.method == "POST":
        tipo = request.POST.get("tipo")
        motivo = request.POST.get("motivo", "").strip()
        try:
            if tipo not in ("enterado", "revision"):
                raise ErrorFlujo("Elige una opción.")
            if tipo == "revision" and len(motivo) < 10:
                raise ErrorFlujo("Explica el motivo de tu solicitud (al menos una frase).")
            flujo.puede_responder(cal, request.user)
            from .servicios import acceso_bloqueado, limpiar_fallos, registrar_fallo
            if acceso_bloqueado(request, request.user.username):
                raise ErrorFlujo("Demasiados intentos fallidos. Espera unos minutos o acude a control escolar.")
            if not request.user.check_password(request.POST.get("contrasena", "")):
                registrar_fallo(request, request.user.username)
                raise ErrorFlujo("Contraseña incorrecta.")
            limpiar_fallos(request, request.user.username)
            destino = flujo.enviar_codigo(request.user, f"acuse:{cal.id}")
            request.session["confirmacion"] = {
                "cal": cal.id, "tipo": tipo, "motivo": motivo,
                "hash": flujo.hash_json(flujo.contenido_mostrado(cal, tipo, motivo)),
            }
            messages.success(request, f"Te enviamos un código de 6 dígitos a {destino}.")
            return redirect("confirmar_acuse", cal_id=cal.id)
        except ErrorFlujo as e:
            messages.error(request, str(e))
    return render(request, "core/calificacion_alumno.html", {
        "cal": cal,
        "decl_enterado": flujo.declaracion(cal, "enterado"),
        "escalaria": flujo._ya_revisada(cal),
        "revisiones": cal.revisiones.all(),
        "acuses": cal.acuses.all(),
        "puede": cal.estado == C.PUBLICADA and (not cal.vence_en or cal.vence_en >= timezone.now()),
    })


@login_required
def confirmar_acuse(request, cal_id):
    cal = _cal_del_alumno(request, cal_id)
    pend = request.session.get("confirmacion")
    if not pend or pend.get("cal") != cal.id:
        return redirect("calificacion_alumno", cal_id=cal.id)
    if request.method == "POST":
        try:
            if request.POST.get("reenviar"):
                destino = flujo.enviar_codigo(request.user, f"acuse:{cal.id}")
                messages.success(request, f"Código reenviado a {destino}.")
                return redirect("confirmar_acuse", cal_id=cal.id)
            flujo.verificar_codigo(request.user, f"acuse:{cal.id}", request.POST.get("codigo", ""))
            acuse, sol = flujo.registrar_respuesta_alumno(cal, request.user, pend["tipo"], pend["motivo"],
                                                          pend["hash"], request, "contraseña+código_correo")
            del request.session["confirmacion"]
            if pend["tipo"] == "enterado":
                messages.success(request, f"Listo: quedó registrado tu enterado de {cal.asignacion.materia}. "
                                          f"Comprobante: {acuse.hash_contenido[:12]}…")
            elif sol.estado == SolicitudRevision.ESCALADA:
                messages.success(request, "Tu inconformidad se envió a coordinación para que la resuelva.")
            else:
                messages.success(request, "Tu solicitud de revisión se envió a tu docente.")
            return redirect("alumno_inicio")
        except ErrorFlujo as e:
            messages.error(request, str(e))
    return render(request, "core/confirmar_acuse.html", {"cal": cal, "pend": pend})


# ================================================================== docente

@login_required
def revision_responder(request, sol_id):
    sol = get_object_or_404(SolicitudRevision.objects.select_related(
        "calificacion__alumno__usuario", "calificacion__asignacion__materia", "calificacion__asignacion__grupo",
        "calificacion__periodo"), pk=sol_id)
    if not asignaciones_de(request.user).filter(pk=sol.calificacion.asignacion_id).exists():
        raise Http404
    if request.method == "POST":
        try:
            flujo.responder_revision(sol, request.user, request.POST.get("accion"),
                                     request.POST.get("respuesta", ""), request.POST.get("nuevo_valor"))
            messages.success(request, "Respuesta enviada al alumno.")
            return redirect("maestro_aclaraciones")
        except ErrorFlujo as e:
            messages.error(request, str(e))
    return render(request, "core/revision_responder.html", {"sol": sol, "cal": sol.calificacion})


# ================================================================== control escolar

@requiere("ver_seguimiento")
def seguimiento(request, periodo_id):
    periodo = get_object_or_404(Periodo, pk=periodo_id)
    if request.method == "POST" and request.POST.get("publicar_nuevas"):
        if not puede(request.user, "publicar_calificaciones"):
            messages.error(request, "Solo control escolar publica calificaciones.")
        elif not periodo.publicado:
            messages.error(request, "Primero marca el periodo como publicado en Administración → Periodos.")
        else:
            n = flujo.publicar_periodo(periodo, request.user)
            messages.success(request, f"Se publicaron {n} calificaciones nuevas.")
            if n and not flujo.correo_configurado():
                messages.error(request, flujo.AVISO_SIN_CORREO)
        return redirect("seguimiento", periodo_id=periodo.id)

    if request.method == "POST" and request.POST.get("reenviar_avisos"):
        if not puede(request.user, "publicar_calificaciones"):
            messages.error(request, "Solo control escolar envía los avisos.")
        elif not flujo.correo_configurado():
            messages.error(request, "El correo del sistema no está configurado: no se puede avisar a los alumnos.")
        else:
            flujo.en_segundo_plano(flujo.enviar_avisos, periodo)
            messages.success(request, "Se están enviando los avisos pendientes. El resultado aparece aquí en unos minutos.")
        return redirect("seguimiento", periodo_id=periodo.id)

    # todo en 3 consultas (antes eran 2 por materia)
    from django.db.models import Count
    from .models import Alumno
    actas = {a.asignacion_id: a for a in Acta.objects.filter(periodo=periodo)}
    cuentas, listas_grupo, pendientes_fuera = {}, Counter(), Counter()
    for asig_id, grupo_asig, grupo_alumno, estado, n in (
            Calificacion.objects.filter(periodo=periodo, alumno__activo=True)
            .values_list("asignacion", "asignacion__grupo", "alumno__grupo", "estado").annotate(n=Count("id"))):
        cuentas.setdefault(asig_id, Counter())[estado] += n
        # misma regla que flujo.estado_acta: quien ya cambió de grupo también debe tener su enterado
        if estado in C.LISTAS_PARA_CIERRE:
            if grupo_alumno == grupo_asig:
                listas_grupo[asig_id] += n
        elif grupo_alumno != grupo_asig:
            pendientes_fuera[asig_id] += n
    alumnos_grupo = dict(Alumno.objects.filter(activo=True, grupo__ciclo=periodo.ciclo)
                         .values_list("grupo").annotate(n=Count("id")))
    filas = []
    for asig in Asignacion.objects.filter(grupo__ciclo=periodo.ciclo).select_related("materia", "grupo", "maestro__usuario"):
        cuenta = cuentas.get(asig.id, Counter())
        pendientes = max(alumnos_grupo.get(asig.grupo_id, 0) - listas_grupo[asig.id], 0) + pendientes_fuera[asig.id]
        filas.append({"asig": asig, "c": cuenta, "acta": actas.get(asig.id), "lista": bool(cuenta) and not pendientes,
                      "pendientes": pendientes})
    ahora = timezone.now()
    base = Calificacion.objects.filter(periodo=periodo).select_related("alumno__usuario", "asignacion__materia",
                                                                       "asignacion__grupo")
    return render(request, "core/seguimiento.html", {
        "periodo": periodo,
        "filas": filas,
        "avisos": flujo.resumen_avisos(periodo),
        "capturadas_sin_publicar": base.filter(estado=C.CAPTURADA).count(),
        "escaladas": SolicitudRevision.objects.filter(calificacion__periodo=periodo, estado=SolicitudRevision.ESCALADA)
                     .select_related("calificacion__alumno__usuario", "calificacion__asignacion__materia"),
        "revisiones_vencidas": SolicitudRevision.objects.filter(
            calificacion__periodo=periodo, estado=SolicitudRevision.ABIERTA, vence_respuesta__lt=ahora)
            .select_related("calificacion__alumno__usuario", "calificacion__asignacion__materia",
                            "calificacion__asignacion__maestro__usuario"),
        "vencidas": base.filter(estado=C.PUBLICADA, vence_en__lt=ahora),
        "bitacora": flujo.verificar_bitacora(),
    })


@requiere("ver_seguimiento")
def calificacion_control(request, cal_id):
    cal = get_object_or_404(Calificacion.objects.select_related(
        "alumno__usuario", "asignacion__materia", "asignacion__grupo", "periodo"), pk=cal_id)
    if request.method == "POST":
        try:
            accion = request.POST.get("accion")
            if accion == "presencial":
                flujo.registrar_presencial(cal, request.user, request.POST.get("nota", ""))
                messages.success(request, "Enterado presencial registrado.")
            elif accion == "rectificar":
                flujo.rectificar(cal, request.user, request.POST.get("nuevo_valor"), request.POST.get("motivo", ""))
                messages.success(request, "Rectificación registrada como nueva versión.")
            return redirect("calificacion_control", cal_id=cal.id)
        except ErrorFlujo as e:
            messages.error(request, str(e))
    return render(request, "core/calificacion_control.html", {
        "cal": cal, "historial": cal.historial.select_related("usuario"),
        "acuses": cal.acuses.select_related("usuario"), "revisiones": cal.revisiones.all(),
    })


@requiere("resolver_escaladas")
def resolver_escalada(request, sol_id):
    sol = get_object_or_404(SolicitudRevision.objects.select_related(
        "calificacion__alumno__usuario", "calificacion__asignacion__materia", "calificacion__asignacion__grupo"),
        pk=sol_id)
    if request.method == "POST":
        try:
            flujo.resolver_escalada(sol, request.user, request.POST.get("respuesta", ""), request.POST.get("nuevo_valor"))
            messages.success(request, "Resolución registrada y enviada al alumno.")
            return redirect("seguimiento", periodo_id=sol.calificacion.periodo_id)
        except ErrorFlujo as e:
            messages.error(request, str(e))
    return render(request, "core/resolver_escalada.html", {
        "sol": sol, "cal": sol.calificacion, "anteriores": sol.calificacion.revisiones.exclude(pk=sol.pk)})


@requiere("cerrar_actas")
def cerrar_acta(request, asignacion_id, periodo_id):
    asig = get_object_or_404(Asignacion, pk=asignacion_id)
    periodo = get_object_or_404(Periodo, pk=periodo_id)
    if request.method == "POST":
        try:
            acta = flujo.cerrar_acta(asig, periodo, request.user)
            messages.success(request, "Acta cerrada. Las calificaciones quedaron definitivas.")
            return redirect("ver_acta", folio=acta.folio)
        except ErrorFlujo as e:
            messages.error(request, str(e))
    return redirect("seguimiento", periodo_id=periodo.id)


def _qr_svg(texto):
    import qrcode
    import qrcode.image.svg
    img = qrcode.make(texto, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=1)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8").split("?>", 1)[-1]


@login_required
def ver_acta(request, folio):
    acta = get_object_or_404(Acta.objects.select_related("asignacion__maestro__usuario"), folio=folio)
    if not (puede(request.user, "ver_seguimiento") or acta.asignacion.maestro.usuario_id == request.user.id):
        raise Http404
    url = request.build_absolute_uri(reverse("verificar_acta", args=[acta.folio]))
    rectificadas = acta.asignacion.calificaciones.filter(periodo=acta.periodo).filter(
        historial__motivo__startswith="Rectificación").distinct().count()
    return render(request, "core/acta.html", {"acta": acta, "c": acta.contenido, "qr": _qr_svg(url), "url": url,
                                              "rectificadas": rectificadas})


def verificar_acta(request, folio):
    """Página pública: confirma que el acta existe y no fue alterada, sin mostrar calificaciones de nadie."""
    acta = Acta.objects.filter(folio=folio).select_related("asignacion__materia", "asignacion__grupo", "periodo").first()
    integra = bool(acta) and flujo.hash_json(acta.contenido) == acta.hash_contenido
    rectificadas = 0
    if acta:
        rectificadas = acta.asignacion.calificaciones.filter(periodo=acta.periodo).filter(
            historial__motivo__startswith="Rectificación").distinct().count()
    return render(request, "core/verificar_acta.html", {"acta": acta, "integra": integra, "rectificadas": rectificadas})
