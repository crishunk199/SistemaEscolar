"""Portal del alumno: inicio con lo que tiene que hacer, calificaciones, historial (kárdex), trámites y citas."""
from collections import OrderedDict
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from . import citas as servicio_citas
from .flujo import registrar_evento
from .models import Aviso, Calificacion, Cita, SolicitudRevision, Tramite
from .servicios import boleta, entero

C = Calificacion
TRAMITES_ABIERTOS_MAXIMOS = 3


def _alumno(request):
    if not hasattr(request.user, "alumno"):
        raise Http404
    return request.user.alumno


def _visibles(alumno):
    return (Calificacion.objects.filter(alumno=alumno, periodo__publicado=True).exclude(estado=C.CAPTURADA)
            .select_related("asignacion__materia", "asignacion__maestro__usuario", "asignacion__grupo",
                            "periodo__ciclo"))


def _dias_restantes(fecha):
    if not fecha:
        return None
    return (timezone.localdate(fecha) - timezone.localdate()).days


@login_required
def inicio(request):
    alumno = _alumno(request)
    visibles = _visibles(alumno)
    visibles.filter(vista_en__isnull=True).update(vista_en=timezone.now())  # evidencia de que el alumno la vio
    b = boleta(alumno)

    pendientes = []
    for c in visibles.filter(estado=C.PUBLICADA).order_by("vence_en"):
        c.dias = _dias_restantes(c.vence_en)
        pendientes.append(c)
    en_revision = list(visibles.filter(estado__in=[C.EN_REVISION, C.ESCALADA]))

    # tarjeta por materia con el periodo más reciente y la tendencia contra el anterior
    materias = []
    for m in b["materias"]:
        con_valor = [c for c in m["celdas"] if c]
        actual = con_valor[-1] if con_valor else None
        anterior = con_valor[-2] if len(con_valor) > 1 else None
        tendencia = None
        if actual and anterior:
            dif = actual.valor - anterior.valor
            tendencia = "sube" if dif > 0 else ("baja" if dif < 0 else "igual")
        materias.append({**m, "actual": actual, "tendencia": tendencia,
                         "riesgo": bool(m["promedio"] is not None and m["promedio"] < 6)})
    aprobadas = sum(1 for m in materias if m["promedio"] is not None and m["promedio"] >= 6)
    riesgo = [m for m in materias if m["riesgo"]]

    from . import horarios
    from .evaluacion import pendientes_de
    from .models import ClaseHorario
    eval_abierta, eval_faltan = pendientes_de(alumno)
    clases_hoy = horarios.de_hoy(ClaseHorario.objects.filter(asignacion__grupo_id=alumno.grupo_id).select_related(
        "asignacion__materia", "aula"), timezone.localdate()) if alumno.grupo_id else []
    ahora = timezone.now()
    return render(request, "core/alumno/inicio.html", {
        "eval_abierta": eval_abierta, "eval_faltan": eval_faltan, "clases_hoy": clases_hoy, "tutor": tutor_de(alumno),
        "alumno": alumno,
        "b": b,
        "materias": materias,
        "pendientes": pendientes,
        "en_revision": en_revision,
        "aprobadas": aprobadas,
        "riesgo": riesgo,
        "faltas": sum(m["faltas"] for m in materias),
        "ultimo_periodo": b["periodos"][-1] if b["periodos"] else None,
        "citas": Cita.objects.filter(alumno=alumno, estado__in=Cita.ACTIVAS, inicio__gte=ahora)
                 .select_related("maestro__usuario")[:3],
        "tramites": Tramite.objects.filter(alumno=alumno, estado__in=Tramite.ABIERTOS)[:3],
        "avisos": Aviso.objects.filter(visible=True).filter(Q(grupo__isnull=True) | Q(grupo=alumno.grupo))[:3],
    })


@login_required
def calificaciones(request):
    alumno = _alumno(request)
    return render(request, "core/alumno/calificaciones.html", {"alumno": alumno, "b": boleta(alumno)})


def kardex(alumno):
    """Historial académico completo: todos los ciclos, publicados, agrupados por ciclo y materia.
    Quien cambió de grupo a mitad del ciclo tiene la misma materia en dos grupos: va en un solo renglón."""
    ciclos = OrderedDict()
    cals = sorted(_visibles(alumno).order_by("-periodo__ciclo__nombre", "asignacion__materia__nombre", "periodo__orden"),
                  key=lambda c: c.asignacion.grupo_id == alumno.grupo_id)  # al final, y por eso manda, el grupo actual
    cals.sort(key=lambda c: c.asignacion.materia.nombre)
    cals.sort(key=lambda c: c.periodo.ciclo.nombre, reverse=True)
    for c in cals:
        ciclo = c.periodo.ciclo
        bloque = ciclos.setdefault(ciclo.id, {"ciclo": ciclo, "periodos": OrderedDict(), "materias": OrderedDict(),
                                              "grupo": c.asignacion.grupo})
        if c.asignacion.grupo_id == alumno.grupo_id:
            bloque["grupo"] = c.asignacion.grupo
        bloque["periodos"].setdefault(c.periodo_id, c.periodo)
        m = bloque["materias"].setdefault(c.asignacion.materia_id, {"materia": c.asignacion.materia, "cals": {}})
        m["docente"] = c.asignacion.maestro
        m["cals"][c.periodo_id] = c
    resultado, promedios_ciclo = [], []
    for bloque in ciclos.values():
        periodos = sorted(bloque["periodos"].values(), key=lambda p: p.orden)
        total_periodos = bloque["ciclo"].periodos.count()
        filas, proms = [], []
        for m in bloque["materias"].values():
            valores = [m["cals"][p.id].valor for p in periodos if p.id in m["cals"]]
            prom = (sum(valores) / len(valores)).quantize(Decimal("0.1")) if valores else None
            completo = len(valores) >= total_periodos
            definitivo = all(m["cals"][p.id].estado == C.DEFINITIVA for p in periodos if p.id in m["cals"])
            if prom is None:
                situacion = "Sin calificar"
            elif not completo:
                situacion = "En curso"
            else:
                situacion = "Acreditada" if prom >= 6 else "No acreditada"
            if prom is not None:
                proms.append(prom)
            filas.append({**m, "faltas": sum(c.faltas for c in m["cals"].values()),
                          "celdas": [m["cals"].get(p.id) for p in periodos], "promedio": prom,
                          "situacion": situacion, "definitivo": definitivo})
        prom_ciclo = (sum(proms) / len(proms)).quantize(Decimal("0.1")) if proms else None
        if prom_ciclo is not None:
            promedios_ciclo.append(prom_ciclo)
        resultado.append({**bloque, "periodos": periodos, "filas": filas, "promedio": prom_ciclo,
                          "acreditadas": sum(1 for f in filas if f["situacion"] == "Acreditada"),
                          "no_acreditadas": sum(1 for f in filas if f["situacion"] == "No acreditada")})
    general = (sum(promedios_ciclo) / len(promedios_ciclo)).quantize(Decimal("0.1")) if promedios_ciclo else None
    return {"ciclos": resultado, "promedio_general": general}


@login_required
def historial(request):
    alumno = _alumno(request)
    return render(request, "core/alumno/historial.html", {"alumno": alumno, "k": kardex(alumno),
                                                          "imprimir": request.GET.get("imprimir") == "1"})


def linea_de_tiempo(alumno):
    """Trámites, revisiones de calificación y citas en un solo historial, del más reciente al más antiguo."""
    eventos = []
    for t in Tramite.objects.filter(alumno=alumno):
        eventos.append({"fecha": t.creado, "tipo": "tramite", "icono": "bi-file-earmark-text", "titulo": t.get_tipo_display(),
                        "detalle": t.respuesta or t.detalle, "estado": t.get_estado_display(), "clave": t.estado,
                        "folio": t.folio})
    for s in SolicitudRevision.objects.filter(calificacion__alumno=alumno).select_related(
            "calificacion__asignacion__materia", "calificacion__periodo"):
        eventos.append({"fecha": s.creada, "tipo": "revision", "icono": "bi-chat-square-text",
                        "titulo": f"Revisión de {s.calificacion.asignacion.materia} · {s.calificacion.periodo.nombre}",
                        "detalle": s.respuesta or s.motivo, "estado": s.get_estado_display(), "clave": s.estado,
                        "url_cal": s.calificacion_id})
    for c in Cita.objects.filter(alumno=alumno).select_related("maestro__usuario"):
        eventos.append({"fecha": c.creada, "tipo": "cita", "icono": "bi-calendar-event",
                        "titulo": f"Cita con {c.maestro} · {timezone.localtime(c.inicio):%d/%m/%Y %H:%M}",
                        "detalle": c.nota or c.motivo, "estado": c.get_estado_display(), "clave": c.estado})
    eventos.sort(key=lambda e: e["fecha"], reverse=True)
    return eventos


@login_required
def tramites(request):
    alumno = _alumno(request)
    if request.method == "POST":
        tipo = request.POST.get("tipo", "")
        detalle = request.POST.get("detalle", "").strip()[:1000]
        abiertos = Tramite.objects.filter(alumno=alumno, estado__in=Tramite.ABIERTOS)
        if tipo not in dict(Tramite.TIPOS):
            messages.error(request, "Elige el tipo de trámite.")
        elif tipo == "OTRO" and len(detalle) < 10:
            messages.error(request, "Describe qué necesitas.")
        elif abiertos.filter(tipo=tipo).exists():
            messages.error(request, "Ya tienes ese trámite en proceso. Revisa su estado abajo.")
        elif abiertos.count() >= TRAMITES_ABIERTOS_MAXIMOS:
            messages.error(request, f"Tienes {TRAMITES_ABIERTOS_MAXIMOS} trámites en proceso; espera a que se atiendan.")
        else:
            t = Tramite.objects.create(alumno=alumno, tipo=tipo, detalle=detalle)
            registrar_evento(request.user, "tramite_solicitar", f"tramite:{t.folio}", {"tipo": tipo})
            messages.success(request, f"Trámite recibido con folio {t.folio}. Te avisaremos cuando esté listo.")
            return redirect("alumno_tramites")
    return render(request, "core/alumno/tramites.html", {
        "alumno": alumno,
        "tipos": Tramite.TIPOS,
        "abiertos": Tramite.objects.filter(alumno=alumno, estado__in=Tramite.ABIERTOS),
        "eventos": linea_de_tiempo(alumno),
    })


@login_required
def citas(request):
    alumno = _alumno(request)
    if request.method == "POST" and request.POST.get("cancelar"):
        cita = get_object_or_404(Cita, pk=request.POST["cancelar"], alumno=alumno)
        try:
            servicio_citas.cancelar(cita, request.user, request.POST.get("motivo", ""))
            messages.success(request, "Cita cancelada.")
        except servicio_citas.ErrorCita as e:
            messages.error(request, str(e))
        return redirect("alumno_citas")
    ahora = timezone.now()
    mis = Cita.objects.filter(alumno=alumno).select_related("maestro__usuario", "calificacion__asignacion__materia")
    return render(request, "core/alumno/citas.html", {
        "alumno": alumno,
        "proximas": mis.filter(estado__in=Cita.ACTIVAS, inicio__gte=ahora),
        "anteriores": mis.exclude(estado__in=Cita.ACTIVAS, inicio__gte=ahora).order_by("-inicio")[:20],
        "docentes": servicio_citas.maestros_del_alumno(alumno),
    })


@login_required
def agendar(request, maestro_id):
    alumno = _alumno(request)
    maestro = get_object_or_404(servicio_citas.maestros_del_alumno(alumno), pk=maestro_id)
    cal = None
    if request.GET.get("cal") or request.POST.get("cal"):
        cal = _visibles(alumno).filter(pk=entero(request.GET.get("cal") or request.POST.get("cal")),
                                       asignacion__maestro=maestro).first()
    if request.method == "POST":
        try:
            inicio = servicio_citas.leer_inicio(request.POST.get("inicio"))
            revision = cal.revisiones.order_by("-creada").first() if cal else None
            cita = servicio_citas.agendar(alumno, maestro, inicio, request.POST.get("motivo", ""),
                                          request.POST.get("tipo", Cita.ACLARACION), calificacion=cal, revision=revision)
            messages.success(request, f"Cita solicitada para el {timezone.localtime(cita.inicio):%d/%m/%Y a las %H:%M}. "
                                      "Tu docente la confirmará.")
            return redirect("alumno_citas")
        except servicio_citas.ErrorCita as e:
            messages.error(request, str(e))
    return render(request, "core/alumno/agendar.html", {
        "alumno": alumno, "maestro": maestro, "cal": cal,
        "dias": servicio_citas.espacios_libres(maestro),
        "tipos": Cita.TIPOS,
        "materias": _visibles(alumno).filter(asignacion__maestro=maestro).order_by("asignacion__materia__nombre", "periodo__orden"),
    })



# ---------------------------------------------------------------- evaluación docente

@login_required
def evaluacion(request):
    from . import evaluacion as ev
    alumno = _alumno(request)
    abiertas = []
    for e in ev.evaluaciones_abiertas():
        materias = ev.materias_a_evaluar(alumno, e)
        if materias:
            abiertas.append({"ev": e, "materias": materias, "faltan": sum(1 for m in materias if not m["hecha"])})
    return render(request, "core/alumno/evaluacion.html", {
        "alumno": alumno, "abiertas": abiertas,
        "comprobantes": request.session.get("comprobantes_evaluacion", []),
    })


@login_required
def evaluar(request, evaluacion_id, asignacion_id):
    from . import evaluacion as ev
    alumno = _alumno(request)
    e = get_object_or_404(ev.evaluaciones_abiertas(), pk=evaluacion_id)
    materia = next((m for m in ev.materias_a_evaluar(alumno, e) if m["asignacion"].id == asignacion_id), None)
    if not materia:
        raise Http404
    if materia["hecha"]:
        messages.info(request, "Ya evaluaste esta materia.")
        return redirect("alumno_evaluacion")
    if request.method == "POST":
        try:
            comprobante = ev.registrar(e, alumno, materia["asignacion"],
                                       {p["id"]: request.POST.get(p["id"]) for p in e.preguntas},
                                       request.POST.get("comentario", ""))
            # el comprobante solo vive en la sesión del alumno: el sistema guarda únicamente su huella
            guardados = request.session.get("comprobantes_evaluacion", [])
            guardados.append({"materia": str(materia["asignacion"].materia), "docente": str(materia["asignacion"].maestro),
                              "clave": comprobante})
            request.session["comprobantes_evaluacion"] = guardados[-20:]
            messages.success(request, f"¡Gracias! Tu evaluación es anónima. Comprobante: {comprobante}")
            return redirect("alumno_evaluacion")
        except ev.ErrorEvaluacion as err:
            messages.error(request, str(err))
    return render(request, "core/alumno/evaluar.html", {
        "alumno": alumno, "ev": e, "asig": materia["asignacion"], "escala": ev.ESCALA,
    })


def tutor_de(alumno):
    from .models import Tutoria
    if not alumno.grupo_id:
        return None
    t = Tutoria.objects.filter(alumno=alumno, ciclo_id=alumno.grupo.ciclo_id).select_related("tutor__usuario").first()
    return t.tutor if t else None


@login_required
def horario(request):
    from . import horarios
    from .models import ClaseHorario, SesionTutoria
    alumno = _alumno(request)
    clases = list(ClaseHorario.objects.filter(asignacion__grupo_id=alumno.grupo_id).select_related(
        "asignacion__materia", "asignacion__maestro__usuario", "aula")) if alumno.grupo_id else []
    tutor = tutor_de(alumno)
    return render(request, "core/alumno/horario.html", {
        "alumno": alumno, "tabla": horarios.tabla(clases), "hoy": horarios.de_hoy(clases, timezone.localdate()),
        "tutor": tutor, "horario_tutor": tutor.horarios.filter(activo=True) if tutor else [],
        "sesiones": SesionTutoria.objects.filter(alumnos=alumno).select_related("tutor__usuario")[:10],
    })
