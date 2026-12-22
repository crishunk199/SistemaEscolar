"""Panel del docente: materias, captura por Excel, aclaraciones (revisiones + citas) y horario de atención."""
from datetime import time

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from . import citas as servicio_citas
from . import excel
from .models import Alumno, Asignacion, Cita, CicloEscolar, HorarioAtencion, Periodo, SolicitudRevision
from .roles import es_root
from .servicios import asignaciones_de, entero

SESION_EXCEL = "excel_vista_previa"


def _maestro(request):
    if not hasattr(request.user, "maestro"):
        raise Http404
    return request.user.maestro


def _puede_capturar(request):
    if not (hasattr(request.user, "maestro") or es_root(request.user)):
        raise Http404


def _periodo_sugerido(periodos):
    """El periodo que el docente está capturando: abierto y aún sin publicar (o el último abierto)."""
    abiertos = periodos.filter(captura_abierta=True)
    return abiertos.filter(publicado=False).first() or abiertos.last()


def _pendientes_docente(maestro):
    ahora = timezone.now()
    return {
        "revisiones": SolicitudRevision.objects.filter(estado=SolicitudRevision.ABIERTA,
                                                       calificacion__asignacion__maestro=maestro).count(),
        "por_confirmar": Cita.objects.filter(maestro=maestro, estado=Cita.SOLICITADA, inicio__gte=ahora).count(),
        "por_cerrar": Cita.objects.filter(maestro=maestro, estado__in=Cita.ACTIVAS, inicio__lt=ahora).count(),
        "hoy": Cita.objects.filter(maestro=maestro, estado=Cita.CONFIRMADA,
                                   inicio__date=timezone.localdate()).count(),
    }


@login_required
def inicio(request):
    _puede_capturar(request)
    ciclo = CicloEscolar.actual()
    mis = asignaciones_de(request.user)
    maestro = getattr(request.user, "maestro", None)
    return render(request, "core/maestro/inicio.html", {
        "asignaciones": mis,
        "periodos": Periodo.objects.filter(ciclo=ciclo) if ciclo else [],
        "p": _pendientes_docente(maestro) if maestro else {},
        "sin_horario": bool(maestro) and not maestro.horarios.filter(activo=True).exists(),
        "periodo_abierto": _periodo_sugerido(Periodo.objects.filter(ciclo=ciclo)) if ciclo else None,
    })


# ---------------------------------------------------------------- Excel

@login_required
def excel_plantilla(request, periodo_id):
    _puede_capturar(request)
    periodo = get_object_or_404(Periodo, pk=periodo_id)
    asignaciones = asignaciones_de(request.user).filter(grupo__ciclo=periodo.ciclo)
    if request.GET.get("asignacion"):
        asignaciones = asignaciones.filter(pk=entero(request.GET["asignacion"]))
        if not asignaciones:
            raise Http404
    datos = excel.plantilla(request.user, periodo, list(asignaciones))
    nombre = f"calificaciones_{periodo.nombre}".replace(" ", "_")
    if len(asignaciones) == 1:
        a = asignaciones[0]
        nombre += f"_{a.materia.nombre}_{a.grupo.grado}{a.grupo.letra}".replace(" ", "_")
    resp = HttpResponse(datos, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{nombre}.xlsx"'
    return resp


@login_required
def excel_subir(request):
    """Paso 1: subir el archivo -> vista previa. Paso 2: confirmar -> guardar."""
    _puede_capturar(request)
    ciclo = CicloEscolar.actual()
    periodos = Periodo.objects.filter(ciclo=ciclo) if ciclo else Periodo.objects.none()
    asignacion = periodo = None
    if request.GET.get("asignacion") or request.POST.get("asignacion"):
        asignacion = asignaciones_de(request.user).filter(
            pk=entero(request.GET.get("asignacion") or request.POST.get("asignacion"))).first()
    if request.GET.get("periodo") or request.POST.get("periodo"):
        periodo = periodos.filter(pk=entero(request.GET.get("periodo") or request.POST.get("periodo"))).first()

    if request.method == "POST" and request.POST.get("accion") == "aplicar":
        guardado = request.session.pop(SESION_EXCEL, None)
        if not guardado:
            messages.error(request, "La vista previa expiró. Sube el archivo otra vez.")
            return redirect("maestro_excel")
        total, errores = excel.aplicar(request.user, guardado)
        for e in errores[:15]:
            messages.error(request, e)
        if len(errores) > 15:
            messages.error(request, f"… y {len(errores) - 15} avisos más.")
        messages.success(request, f"Listo: se guardaron {total} calificaciones desde Excel.")
        return redirect("maestro_inicio")

    bloques = None
    if request.method == "POST" and request.FILES.get("archivo"):
        archivo = request.FILES["archivo"]
        if archivo.size > excel.TAMANO_MAXIMO or not archivo.name.lower().endswith(".xlsx"):
            messages.error(request, "Sube un archivo de Excel .xlsx de máximo 2 MB.")
        else:
            try:
                bloques = excel.leer(request.user, archivo.read(), periodo=periodo, asignacion=asignacion)
                request.session[SESION_EXCEL] = excel.para_sesion(bloques)
            except excel.ErrorExcel as e:
                messages.error(request, str(e))
    return render(request, "core/maestro/excel.html", {
        "periodos": periodos, "asignacion": asignacion, "periodo": periodo or _periodo_sugerido(periodos),
        "bloques": bloques,
        "por_guardar": sum(b["por_guardar"] for b in bloques) if bloques else 0,
        "errores": sum(b["resumen"]["error"] for b in bloques) if bloques else 0,
    })


# ---------------------------------------------------------------- aclaraciones y citas

@login_required
def aclaraciones(request):
    maestro = _maestro(request)
    if request.method == "POST":
        cita = get_object_or_404(Cita, pk=request.POST.get("cita"), maestro=maestro)
        accion = request.POST.get("accion")
        try:
            if accion == "confirmar":
                servicio_citas.confirmar(cita, maestro)
                messages.success(request, "Cita confirmada; el alumno recibirá un aviso.")
            elif accion == "reprogramar":
                servicio_citas.reprogramar(cita, maestro, servicio_citas.leer_inicio(request.POST.get("inicio")),
                                           request.POST.get("nota", ""))
                messages.success(request, "Cita reprogramada; el alumno recibirá un aviso.")
            elif accion == "cancelar":
                servicio_citas.cancelar(cita, request.user, request.POST.get("nota", ""))
                messages.success(request, "Cita cancelada.")
            elif accion in ("atendida", "no_asistio"):
                servicio_citas.cerrar(cita, maestro, Cita.ATENDIDA if accion == "atendida" else Cita.NO_ASISTIO,
                                      request.POST.get("nota", ""))
                messages.success(request, "Cita registrada.")
        except servicio_citas.ErrorCita as e:
            messages.error(request, str(e))
        return redirect("maestro_aclaraciones")

    ahora = timezone.now()
    citas = Cita.objects.filter(maestro=maestro).select_related(
        "alumno__usuario", "alumno__grupo", "calificacion__asignacion__materia", "calificacion__periodo")
    revisiones = list(SolicitudRevision.objects.filter(estado=SolicitudRevision.ABIERTA,
                                                       calificacion__asignacion__maestro=maestro)
                      .select_related("calificacion__alumno__usuario", "calificacion__asignacion__materia",
                                      "calificacion__asignacion__grupo", "calificacion__periodo")
                      .prefetch_related("citas").order_by("vence_respuesta"))
    for s in revisiones:
        s.vencida = bool(s.vence_respuesta and s.vence_respuesta < ahora)
    return render(request, "core/maestro/aclaraciones.html", {
        "revisiones": revisiones,
        "por_confirmar": citas.filter(estado=Cita.SOLICITADA, inicio__gte=ahora),
        "proximas": citas.filter(estado=Cita.CONFIRMADA, inicio__gte=ahora),
        "por_cerrar": citas.filter(estado__in=Cita.ACTIVAS, inicio__lt=ahora),
        "historial": citas.exclude(estado__in=Cita.ACTIVAS).order_by("-inicio")[:30],
        "espacios": servicio_citas.espacios_libres(maestro, dias=14),
        "sin_horario": not maestro.horarios.filter(activo=True).exists(),
        "p": _pendientes_docente(maestro),
    })


@login_required
def citar(request):
    """El docente cita a un alumno (por una revisión o por cualquier asunto)."""
    maestro = _maestro(request)
    sol = None
    if request.GET.get("revision") or request.POST.get("revision"):
        sol = get_object_or_404(SolicitudRevision.objects.select_related("calificacion__alumno__usuario"),
                                pk=request.GET.get("revision") or request.POST.get("revision"),
                                calificacion__asignacion__maestro=maestro)
    grupos = Asignacion.objects.filter(maestro=maestro, grupo__ciclo__activo=True).values_list("grupo_id", flat=True)
    alumnos = Alumno.objects.filter(grupo_id__in=grupos, activo=True).select_related("usuario", "grupo")
    if request.method == "POST":
        try:
            alumno = alumnos.filter(pk=request.POST.get("alumno")).first() or (sol.calificacion.alumno if sol else None)
            if not alumno:
                raise servicio_citas.ErrorCita("Elige al alumno.")
            inicio = servicio_citas.leer_inicio(request.POST.get("inicio"))
            minutos = int(request.POST.get("minutos") or 20)
            servicio_citas.agendar(alumno, maestro, inicio, request.POST.get("motivo", ""),
                                   Cita.ACLARACION if sol else request.POST.get("tipo", Cita.ASESORIA),
                                   calificacion=sol.calificacion if sol else None, revision=sol, por_docente=True,
                                   lugar=request.POST.get("lugar", "").strip()[:120] or None,
                                   minutos=max(10, min(minutos, 120)))
            messages.success(request, f"Cita registrada; {alumno} recibirá un aviso.")
            return redirect("maestro_aclaraciones")
        except (servicio_citas.ErrorCita, ValueError) as e:
            messages.error(request, str(e))
    lugar = maestro.horarios.filter(activo=True).values_list("lugar", flat=True).first() or "Cubículo de docentes"
    return render(request, "core/maestro/citar.html", {
        "sol": sol, "alumnos": alumnos, "espacios": servicio_citas.espacios_libres(maestro, dias=14),
        "lugar": lugar, "tipos": Cita.TIPOS,
    })


@login_required
def horario(request):
    maestro = _maestro(request)
    if request.method == "POST":
        if request.POST.get("borrar"):
            HorarioAtencion.objects.filter(pk=request.POST["borrar"], maestro=maestro).delete()
            messages.success(request, "Bloque eliminado. Las citas ya agendadas se conservan.")
            return redirect("maestro_horario")
        try:
            dia = int(request.POST.get("dia"))
            inicio = time.fromisoformat(request.POST.get("inicio", ""))
            fin = time.fromisoformat(request.POST.get("fin", ""))
            minutos = int(request.POST.get("minutos") or 20)
            if dia not in dict(HorarioAtencion.DIAS) or not 10 <= minutos <= 120:
                raise ValueError
            servicio_citas.validar_horario(inicio, fin, minutos)
            if maestro.horarios.filter(dia=dia, inicio__lt=fin, fin__gt=inicio).exists():
                raise servicio_citas.ErrorCita("Ese bloque se empalma con otro que ya tienes ese día.")
            HorarioAtencion.objects.create(maestro=maestro, dia=dia, inicio=inicio, fin=fin, minutos=minutos,
                                           lugar=request.POST.get("lugar", "").strip()[:120] or "Cubículo de docentes")
            messages.success(request, "Horario agregado. Los alumnos ya pueden agendar en él.")
            return redirect("maestro_horario")
        except servicio_citas.ErrorCita as e:
            messages.error(request, str(e))
        except (TypeError, ValueError):
            messages.error(request, "Revisa el día, las horas y la duración.")
    from . import horarios as servicio_horarios
    from .models import ClaseHorario
    clases = ClaseHorario.objects.filter(asignacion__maestro=maestro, asignacion__grupo__ciclo__activo=True) \
        .select_related("asignacion__materia", "asignacion__grupo", "aula")
    return render(request, "core/maestro/horario.html", {
        "horarios": maestro.horarios.all(), "dias": HorarioAtencion.DIAS,
        "espacios": servicio_citas.espacios_libres(maestro, dias=7),
        "tabla": servicio_horarios.tabla(clases),
    })


# ---------------------------------------------------------------- prórrogas

@login_required
def prorrogas(request):
    from . import prorrogas as servicio
    from .models import Prorroga
    maestro = _maestro(request)
    if request.method == "POST":
        try:
            if request.POST.get("cancelar"):
                servicio.cancelar(get_object_or_404(Prorroga, pk=request.POST["cancelar"], maestro=maestro), maestro)
                messages.success(request, "Solicitud cancelada.")
            else:
                asig = get_object_or_404(Asignacion, pk=request.POST.get("asignacion"), maestro=maestro)
                periodo = get_object_or_404(Periodo, pk=request.POST.get("periodo"), ciclo=asig.grupo.ciclo)
                servicio.solicitar(maestro, asig, periodo, request.POST.get("motivo", ""))
                messages.success(request, "Solicitud enviada a control escolar. Te llegará la respuesta por correo.")
        except servicio.ErrorProrroga as e:
            messages.error(request, str(e))
        siguiente = request.POST.get("siguiente", "")
        return redirect(siguiente if siguiente.startswith("/maestro/") else "maestro_prorrogas")
    ciclo = CicloEscolar.actual()
    return render(request, "core/maestro/prorrogas.html", {
        "prorrogas": Prorroga.objects.filter(maestro=maestro).select_related("asignacion__materia", "asignacion__grupo",
                                                                             "periodo")[:50],
        "asignaciones": Asignacion.objects.filter(maestro=maestro, grupo__ciclo=ciclo).select_related("materia", "grupo")
                        if ciclo else [],
        "periodos": Periodo.objects.filter(ciclo=ciclo) if ciclo else [],
    })


# ---------------------------------------------------------------- tutorías

@login_required
def tutorias(request):
    from datetime import date

    from .models import SesionTutoria
    from .servicios import boleta
    maestro = _maestro(request)
    ciclo = CicloEscolar.actual()
    tutorados = Alumno.objects.filter(tutorias__tutor=maestro, tutorias__ciclo=ciclo).select_related("usuario", "grupo") \
        if ciclo else Alumno.objects.none()
    if request.method == "POST":
        if request.POST.get("borrar"):
            SesionTutoria.objects.filter(pk=request.POST["borrar"], tutor=maestro).delete()
            messages.success(request, "Sesión eliminada.")
            return redirect("maestro_tutorias")
        ids = request.POST.getlist("alumnos")
        elegidos = list(tutorados.filter(pk__in=ids))
        tema = request.POST.get("tema", "").strip()[:160]
        try:
            fecha = date.fromisoformat(request.POST.get("fecha", ""))
            seguimiento = date.fromisoformat(request.POST["seguimiento"]) if request.POST.get("seguimiento") else None
        except ValueError:
            fecha = None
        if not elegidos or not tema or not fecha:
            messages.error(request, "Elige al menos un tutorado, la fecha y el tema.")
        elif fecha > timezone.localdate():
            messages.error(request, "Registra sesiones que ya ocurrieron (para agendar usa Aclaraciones y citas).")
        else:
            canal = request.POST.get("canalizacion", "")
            s = SesionTutoria.objects.create(
                tutor=maestro, ciclo=ciclo, fecha=fecha, tema=tema,
                modalidad=SesionTutoria.GRUPAL if len(elegidos) > 1 else SesionTutoria.INDIVIDUAL,
                acuerdos=request.POST.get("acuerdos", "")[:3000], notas_privadas=request.POST.get("notas", "")[:3000],
                canalizacion=canal if canal in dict(SesionTutoria.CANALIZACIONES) else "", seguimiento=seguimiento)
            s.alumnos.set(elegidos)
            messages.success(request, f"Sesión registrada con {len(elegidos)} tutorado{'s' if len(elegidos) > 1 else ''}.")
            return redirect("maestro_tutorias")
    sesiones = SesionTutoria.objects.filter(tutor=maestro, ciclo=ciclo).prefetch_related("alumnos__usuario") if ciclo else []
    ultima = {}
    for s in sesiones:
        for a in s.alumnos.all():
            ultima.setdefault(a.id, s.fecha)
    filas = []
    for a in tutorados:
        b = boleta(a)
        riesgo = [str(m["materia"]) for m in b["materias"] if m["promedio"] is not None and m["promedio"] < 6]
        filas.append({"alumno": a, "promedio": b["promedio_general"], "riesgo": riesgo, "ultima": ultima.get(a.id),
                      "faltas": sum(m["faltas"] for m in b["materias"])})
    return render(request, "core/maestro/tutorias.html", {
        "filas": filas, "sesiones": sesiones, "canalizaciones": SesionTutoria.CANALIZACIONES,
        "hoy": timezone.localdate(),
        "pendientes_seguimiento": [s for s in sesiones if s.seguimiento and s.seguimiento <= timezone.localdate()][:10],
    })
