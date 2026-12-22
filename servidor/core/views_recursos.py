"""Horario de clases, aulas y espacios, mobiliario e inventario, y tutorías (lado administrativo)."""
from datetime import date, time
from decimal import Decimal

from django.contrib import messages
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from . import horarios
from .flujo import registrar_evento
from .models import (
    Alumno, Asignacion, Aula, Bien, CicloEscolar, ClaseHorario, Grupo, Maestro, MovimientoBien, SesionTutoria,
    Tutoria,
)
from .roles import puede, requiere
from .servicios import EscritorCSV, entero


def _hora(texto):
    try:
        return time.fromisoformat((texto or "").strip())
    except ValueError:
        return None


# ---------------------------------------------------------------- horario de clases

@requiere("ver_horarios", "gestionar_horarios")
def horario_clases(request):
    ciclo = CicloEscolar.actual()
    grupos = list(Grupo.objects.filter(ciclo=ciclo)) if ciclo else []
    vista = request.GET.get("vista", "grupo")
    if request.method == "POST":
        if not puede(request.user, "gestionar_horarios"):
            messages.error(request, "Tu rol solo puede consultar el horario.")
            return redirect(request.get_full_path())
        if request.POST.get("borrar"):
            c = get_object_or_404(ClaseHorario, pk=request.POST["borrar"])
            registrar_evento(request.user, "horario_quitar", f"clase:{c.id}", {"asignacion": c.asignacion_id})
            c.delete()
            messages.success(request, "Clase quitada del horario.")
        else:
            asig = get_object_or_404(Asignacion, pk=request.POST.get("asignacion"), grupo__ciclo=ciclo)
            aula = Aula.objects.filter(pk=request.POST.get("aula") or None).first()
            dias = [int(d) for d in request.POST.getlist("dia") if d.isdigit()]
            inicio, fin = _hora(request.POST.get("inicio")), _hora(request.POST.get("fin"))
            if not dias:
                messages.error(request, "Elige al menos un día.")
            for d in dias:
                try:
                    c = horarios.agregar(asig, aula, d, inicio, fin)
                    registrar_evento(request.user, "horario_agregar", f"clase:{c.id}", {"asignacion": asig.id})
                    messages.success(request, f"{asig.materia}: {c.get_dia_display()} {c.inicio:%H:%M}-{c.fin:%H:%M}.")
                except horarios.ErrorHorario as e:
                    messages.error(request, f"{dict(horarios.DIAS).get(d, d)}: {e}")
        return redirect(request.get_full_path())

    base = ClaseHorario.objects.filter(asignacion__grupo__ciclo=ciclo).select_related(
        "asignacion__materia", "asignacion__grupo", "asignacion__maestro__usuario", "aula")
    seleccion, titulo, clases = None, "", []
    if vista == "docente":
        opciones = Maestro.objects.filter(asignaciones__grupo__ciclo=ciclo).distinct().select_related("usuario")
        seleccion = opciones.filter(pk=entero(request.GET.get("id"))).first() or opciones.first()
        clases = base.filter(asignacion__maestro=seleccion) if seleccion else []
        titulo = str(seleccion or "")
    elif vista == "aula":
        opciones = Aula.objects.filter(activo=True)
        seleccion = opciones.filter(pk=entero(request.GET.get("id"))).first() or opciones.first()
        clases = base.filter(aula=seleccion) if seleccion else []
        titulo = str(seleccion or "")
    else:
        vista, opciones = "grupo", grupos
        seleccion = next((g for g in grupos if str(g.id) == request.GET.get("id")), grupos[0] if grupos else None)
        clases = base.filter(asignacion__grupo=seleccion) if seleccion else []
        titulo = f"Grupo {seleccion} {seleccion.turno}" if seleccion else ""
    asignaciones_grupo = []
    if vista == "grupo" and seleccion:
        horas = {}
        for c in clases:
            horas[c.asignacion_id] = horas.get(c.asignacion_id, 0) + (
                (c.fin.hour * 60 + c.fin.minute) - (c.inicio.hour * 60 + c.inicio.minute)) / 60
        asignaciones_grupo = [(a, round(horas.get(a.id, 0), 1)) for a in
                              Asignacion.objects.filter(grupo=seleccion).select_related("materia", "maestro__usuario")]
    return render(request, "core/gestion/horario_clases.html", {
        "ciclo": ciclo, "vista": vista, "opciones": opciones, "seleccion": seleccion, "titulo": titulo,
        "tabla": horarios.tabla(clases), "clases": clases, "asignaciones_grupo": asignaciones_grupo,
        "aulas": Aula.objects.filter(activo=True), "dias": horarios.DIAS,
        "puede_editar": puede(request.user, "gestionar_horarios"),
        "sin_horario": ciclo and Asignacion.objects.filter(grupo__ciclo=ciclo, clases_horario__isnull=True).count(),
        "imprimir": request.GET.get("imprimir") == "1",
    })


# ---------------------------------------------------------------- aulas y espacios

@requiere("gestionar_aulas")
def aulas(request):
    if request.method == "POST":
        if request.POST.get("alternar"):
            a = get_object_or_404(Aula, pk=request.POST["alternar"])
            a.activo = not a.activo
            a.save(update_fields=["activo"])
            messages.success(request, f"{a} {'disponible' if a.activo else 'fuera de servicio'}.")
        else:
            nombre = request.POST.get("nombre", "").strip()[:60]
            datos = {"edificio": request.POST.get("edificio", "").strip()[:60],
                     "tipo": request.POST.get("tipo") if request.POST.get("tipo") in dict(Aula.TIPOS) else "AULA",
                     "capacidad": int(request.POST["capacidad"]) if request.POST.get("capacidad", "").isdigit() else None}
            if not nombre:
                messages.error(request, "Escribe el nombre del espacio.")
            else:
                a, creada = Aula.objects.update_or_create(nombre=nombre, defaults=datos)
                registrar_evento(request.user, "aula_" + ("alta" if creada else "editar"), f"aula:{a.id}", {})
                messages.success(request, f"{a} {'registrada' if creada else 'actualizada'}.")
        return redirect("gestion_aulas")
    return render(request, "core/gestion/aulas.html", {
        "aulas": Aula.objects.annotate(n_bienes=Count("bienes", filter=~Q(bienes__estado=Bien.BAJA), distinct=True),
                                       n_clases=Count("clases", distinct=True)),
        "tipos": Aula.TIPOS,
    })


# ---------------------------------------------------------------- mobiliario e inventario

def _movimiento(bien, usuario, tipo, detalle):
    MovimientoBien.objects.create(bien=bien, usuario=usuario, tipo=tipo, detalle=detalle[:250])
    registrar_evento(usuario, "inventario_" + tipo.lower(), f"bien:{bien.numero_inventario}", {"detalle": detalle[:120]})


@requiere("ver_inventario", "gestionar_inventario")
def inventario(request):
    qs = Bien.objects.select_related("aula")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(numero_inventario__icontains=q) | Q(nombre__icontains=q) | Q(serie__icontains=q)
                       | Q(responsable__icontains=q) | Q(marca__icontains=q))
    for campo in ("categoria", "estado"):
        if request.GET.get(campo):
            qs = qs.filter(**{campo: request.GET[campo]})
    if request.GET.get("aula"):
        qs = qs.filter(aula_id=entero(request.GET["aula"])) if request.GET["aula"] != "0" else qs.filter(aula__isnull=True)
    if request.GET.get("estado") != Bien.BAJA:
        qs = qs.exclude(estado=Bien.BAJA) if not request.GET.get("bajas") else qs
    if request.GET.get("exportar") == "1":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="inventario_{date.today():%Y%m%d}.csv"'
        resp.write("﻿")
        w = EscritorCSV(resp)
        w.writerow(["numero_inventario", "nombre", "categoria", "marca", "modelo", "serie", "ubicacion", "resguardo",
                    "estado", "fecha_adquisicion", "costo", "notas"])
        for b in qs:
            w.writerow([b.numero_inventario, b.nombre, b.get_categoria_display(), b.marca, b.modelo, b.serie,
                        b.aula or "", b.responsable, b.get_estado_display(), b.fecha_adquisicion or "", b.costo or "",
                        b.notas])
        return resp
    resumen = dict(Bien.objects.exclude(estado=Bien.BAJA).values_list("categoria").annotate(n=Count("id")))
    return render(request, "core/gestion/inventario.html", {
        "bienes": qs[:300], "total": qs.count(), "q": q, "f": request.GET,
        "categorias": Bien.CATEGORIAS, "estados": Bien.ESTADOS, "aulas": Aula.objects.all(),
        "resumen": [(n, resumen.get(k, 0)) for k, n in Bien.CATEGORIAS if resumen.get(k)],
        "por_reparar": Bien.objects.filter(estado=Bien.MALO).count(),
        "puede_editar": puede(request.user, "gestionar_inventario"),
    })


@requiere("gestionar_inventario")
def bien(request, bien_id=None):
    b = get_object_or_404(Bien, pk=bien_id) if bien_id else None
    if request.method == "POST":
        accion = request.POST.get("accion", "guardar")
        if b and accion == "baja":
            motivo = request.POST.get("motivo", "").strip()
            if len(motivo) < 5:
                messages.error(request, "Escribe el motivo de la baja.")
            else:
                b.estado = Bien.BAJA
                b.save()
                _movimiento(b, request.user, "BAJA", motivo)
                messages.success(request, f"{b} dado de baja.")
            return redirect("gestion_bien", bien_id=b.id)
        p = request.POST
        numero = p.get("numero_inventario", "").strip().upper()[:40]
        nombre = p.get("nombre", "").strip()[:120]
        if not numero or not nombre:
            messages.error(request, "El número de inventario y el nombre son obligatorios.")
            return redirect(request.path)
        if Bien.objects.filter(numero_inventario=numero).exclude(pk=b.pk if b else None).exists():
            messages.error(request, f"Ya existe un bien con el número {numero}.")
            return redirect(request.path)
        nuevo = b is None
        antes = (b.aula_id, b.estado, b.responsable) if b else None
        b = b or Bien()
        b.numero_inventario, b.nombre = numero, nombre
        b.categoria = p.get("categoria") if p.get("categoria") in dict(Bien.CATEGORIAS) else "OTRO"
        b.marca, b.modelo, b.serie = p.get("marca", "")[:60], p.get("modelo", "")[:60], p.get("serie", "")[:80]
        b.aula = Aula.objects.filter(pk=p.get("aula") or None).first()
        b.responsable = p.get("responsable", "").strip()[:120]
        if p.get("estado") in dict(Bien.ESTADOS) and p.get("estado") != Bien.BAJA:
            b.estado = p["estado"]
        try:
            b.fecha_adquisicion = date.fromisoformat(p["fecha_adquisicion"]) if p.get("fecha_adquisicion") else None
            b.costo = Decimal(p["costo"].replace(",", "").replace("$", "").strip()) if p.get("costo") else None
            if b.costo is not None and (b.costo < 0 or b.costo >= Decimal("1e10")):
                raise ValueError
        except (ValueError, ArithmeticError):
            messages.error(request, "Revisa la fecha y el costo.")
            return redirect(request.path)
        b.notas = p.get("notas", "")[:2000]
        b.save()
        if nuevo:
            _movimiento(b, request.user, "ALTA", f"Alta en {b.aula or 'sin ubicación'}")
        else:
            if antes[0] != b.aula_id:
                _movimiento(b, request.user, "TRASLADO", f"Ahora en {b.aula or 'sin ubicación'}")
            if antes[1] != b.estado:
                _movimiento(b, request.user, "ESTADO", f"Estado: {b.get_estado_display()}")
            if antes[2] != b.responsable:
                _movimiento(b, request.user, "RESGUARDO", f"Resguardo: {b.responsable or 'sin asignar'}")
        messages.success(request, f"{b} {'registrado' if nuevo else 'actualizado'}.")
        if nuevo and p.get("otro"):
            return redirect("gestion_bien_nuevo")
        return redirect("gestion_bien", bien_id=b.id)
    return render(request, "core/gestion/bien.html", {
        "b": b, "categorias": Bien.CATEGORIAS, "estados": [e for e in Bien.ESTADOS if e[0] != Bien.BAJA],
        "aulas": Aula.objects.filter(activo=True), "movimientos": b.movimientos.select_related("usuario") if b else [],
        "siguiente": _siguiente_numero(),
    })


def _siguiente_numero():
    ultimo = Bien.objects.filter(numero_inventario__startswith="INV-").order_by("-numero_inventario").first()
    try:
        n = int(ultimo.numero_inventario.split("-")[-1]) + 1 if ultimo else 1
    except ValueError:
        n = Bien.objects.count() + 1
    return f"INV-{n:05d}"


@requiere("ver_inventario", "gestionar_inventario")
def resguardo_aula(request, aula_id):
    """Hoja de resguardo de un espacio (tamaño carta) para firmar."""
    aula = get_object_or_404(Aula, pk=aula_id)
    return render(request, "core/gestion/resguardo.html", {
        "aula": aula, "bienes": aula.bienes.exclude(estado=Bien.BAJA), "hoy": timezone.localdate(),
        "firma": request.user.get_full_name() or request.user.username})


# ---------------------------------------------------------------- tutorías (coordinación)

@requiere("gestionar_tutorias")
def tutorias(request):
    ciclo = CicloEscolar.actual()
    if request.method == "POST" and ciclo:
        tutor = get_object_or_404(Maestro, pk=request.POST.get("tutor"), usuario__is_active=True)
        if request.POST.get("grupo"):
            alumnos = Alumno.objects.filter(grupo_id=request.POST["grupo"], grupo__ciclo=ciclo, activo=True)
        else:
            alumnos = Alumno.objects.filter(pk__in=request.POST.getlist("alumnos"), activo=True)
        n = 0
        for al in alumnos:
            Tutoria.objects.update_or_create(alumno=al, ciclo=ciclo, defaults={"tutor": tutor})
            n += 1
        registrar_evento(request.user, "tutoria_asignar", f"tutor:{tutor.id}", {"alumnos": n})
        messages.success(request, f"{tutor} es tutor de {n} alumno{'s' if n != 1 else ''}.")
        return redirect("gestion_tutorias")
    asignadas = Tutoria.objects.filter(ciclo=ciclo) if ciclo else Tutoria.objects.none()
    sesiones = SesionTutoria.objects.filter(ciclo=ciclo) if ciclo else SesionTutoria.objects.none()
    atendidos = set(sesiones.values_list("alumnos", flat=True))
    por_tutor = []
    for m in Maestro.objects.filter(usuario__is_active=True).select_related("usuario"):
        ids = set(asignadas.filter(tutor=m).values_list("alumno_id", flat=True))
        s = sesiones.filter(tutor=m)
        if ids or s.exists():
            por_tutor.append({"tutor": m, "tutorados": len(ids), "atendidos": len(ids & atendidos),
                              "sesiones": s.count(), "canalizaciones": s.exclude(canalizacion="").count()})
    sin_tutor = Alumno.objects.filter(grupo__ciclo=ciclo, activo=True).exclude(tutorias__ciclo=ciclo) \
        .select_related("usuario", "grupo") if ciclo else []
    return render(request, "core/gestion/tutorias.html", {
        "ciclo": ciclo, "por_tutor": por_tutor, "sin_tutor": sin_tutor,
        "maestros": Maestro.objects.filter(usuario__is_active=True).select_related("usuario"),
        "grupos": Grupo.objects.filter(ciclo=ciclo) if ciclo else [],
        "canalizaciones": sesiones.exclude(canalizacion="").values("canalizacion").annotate(n=Count("id")),
        "etiquetas_canal": dict(SesionTutoria.CANALIZACIONES),
        "total_sesiones": sesiones.count(),
        "sesiones_recientes": sesiones.select_related("tutor__usuario").prefetch_related("alumnos")[:15],
    })
