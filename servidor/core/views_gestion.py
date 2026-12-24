"""Pantallas del personal administrativo. Cada una exige la capacidad de su área (ver roles.py)."""
import secrets
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from . import flujo
from .flujo import registrar_evento
from .models import (
    Alumno, Asignacion, Aviso, BitacoraEvento, Calificacion, Cita, CicloEscolar, DiaInhabil, Grupo, Maestro,
    Materia, Periodo, RolPersonal, SolicitudRevision, Tramite,
)
from .roles import DESCRIPCION, ROLES, nombres_roles, puede, requiere
from .alumnos import avisar_cambios_de_correo, datos_alumno, registrar_cambio_alumno
from .servicios import boleta

User = get_user_model()
C = Calificacion

# (capacidad, nombre de url, título, descripción, icono)
HERRAMIENTAS = [
    ("gestionar_alumnos", "gestion_alumnos", "Alumnos", "Buscar, ver su ficha, historial y trámites", "bi-people"),
    ("gestionar_alumnos", "importar_alumnos", "Importar alumnos", "Alta masiva desde Excel (CSV)", "bi-upload"),
    ("resolver_prorrogas", "gestion_prorrogas", "Prórrogas", "Docentes que piden capturar o corregir fuera de tiempo",
     "bi-calendar-plus"),
    ("atender_tramites", "gestion_tramites", "Trámites", "Constancias, kárdex y demás solicitudes", "bi-file-earmark-text"),
    ("gestionar_periodos", "gestion_periodos", "Periodos", "Abrir o cerrar captura y publicar", "bi-calendar-range"),
    ("gestionar_calendario", "gestion_inhabiles", "Días inhábiles", "Para calcular los plazos en días hábiles", "bi-calendar-x"),
    ("restablecer_contrasenas", "restablecer", "Restablecer contraseña", "Alumno o docente que la olvidó", "bi-key"),
    ("gestionar_maestros", "nuevo_maestro", "Docentes", "Alta de docentes y sus cuentas", "bi-person-badge"),
    ("gestionar_asignaciones", "gestion_asignaciones", "Asignación de materias", "Qué docente da qué materia a qué grupo",
     "bi-diagram-3"),
    ("ver_horarios", "gestion_horario_clases", "Horario de clases", "Por grupo, docente o aula; avisa empalmes",
     "bi-calendar-week"),
    ("gestionar_tutorias", "gestion_tutorias", "Tutorías", "Asignar tutores y ver la atención a los alumnos",
     "bi-person-hearts"),
    ("gestionar_aulas", "gestion_aulas", "Aulas y espacios", "Registro de salones, laboratorios y oficinas",
     "bi-door-open"),
    ("ver_inventario", "gestion_inventario", "Mobiliario e inventario", "Alta de bienes, ubicación, resguardo y bajas",
     "bi-box-seam"),
    ("resolver_escaladas", "gestion_revisiones", "Revisiones y citas", "Escaladas, docentes sin responder, citas",
     "bi-chat-square-text"),
    ("ver_evaluacion", "gestion_evaluaciones", "Evaluación docente", "Abrir al fin del semestre y ver resultados",
     "bi-clipboard2-pulse"),
    ("publicar_avisos", "gestion_avisos", "Avisos", "Lo ven los alumnos al entrar", "bi-megaphone"),
    ("ver_bitacora", "gestion_bitacora", "Bitácora", "Quién hizo qué y cuándo; integridad", "bi-shield-check"),
    ("gestionar_personal", "gestion_personal", "Personal y roles", "Cuentas administrativas y sus permisos",
     "bi-person-gear"),
]


def herramientas_de(user):
    return [(reverse(url), titulo, desc, icono) for cap, url, titulo, desc, icono in HERRAMIENTAS if puede(user, cap)]


@requiere("ver_panel")
def panel(request):
    u = request.user
    ciclo = CicloEscolar.actual()
    periodos = list(Periodo.objects.filter(ciclo=ciclo)) if ciclo else []
    activos = Alumno.objects.filter(activo=True, grupo__ciclo=ciclo) if ciclo else Alumno.objects.none()
    por_grupo = dict(activos.values_list("grupo").annotate(n=Count("id")))
    esperadas = sum(por_grupo.get(g, 0) for g in
                    Asignacion.objects.filter(grupo__ciclo=ciclo).values_list("grupo_id", flat=True)) if ciclo else 0
    cifras_periodo = {r["periodo"]: r for r in Calificacion.objects.filter(periodo__in=periodos)
                      .values("periodo").annotate(n=Count("id"), prom=Avg("valor"),
                                                  sin_publicar=Count("id", filter=Q(estado=C.CAPTURADA)))}
    avance = []
    for p in periodos:
        r = cifras_periodo.get(p.id, {"n": 0, "prom": None, "sin_publicar": 0})
        avance.append({"periodo": p, "capturadas": r["n"], "esperadas": esperadas, "sin_publicar": r["sin_publicar"],
                       "pct": min(100, round(100 * r["n"] / esperadas)) if esperadas else 0,
                       "promedio": round(r["prom"], 1) if r["prom"] else None})

    ahora = timezone.now()
    bandeja = []
    if puede(u, "resolver_prorrogas"):
        from .models import Prorroga
        bandeja.append(("Prórrogas por resolver", Prorroga.objects.filter(estado=Prorroga.SOLICITADA).count(),
                        reverse("gestion_prorrogas"), "bi-calendar-plus"))
    if puede(u, "atender_tramites"):
        n = Tramite.objects.filter(estado__in=[Tramite.RECIBIDO, Tramite.EN_PROCESO]).count()
        bandeja.append(("Trámites por atender", n, reverse("gestion_tramites"), "bi-file-earmark-text"))
    if puede(u, "publicar_calificaciones"):
        n = sum(a["sin_publicar"] for a in avance if a["periodo"].publicado)
        p = next((a["periodo"] for a in avance if a["periodo"].publicado and a["sin_publicar"]), None)
        bandeja.append(("Calificaciones nuevas sin publicar", n,
                        reverse("seguimiento", args=[p.id]) if p else reverse("gestion_periodos"), "bi-send"))
    if puede(u, "registrar_presencial"):
        n = Calificacion.objects.filter(estado=C.PUBLICADA, vence_en__lt=ahora).count()
        bandeja.append(("Enterados vencidos sin respuesta", n, reverse("gestion_periodos"), "bi-hourglass-bottom"))
    if puede(u, "resolver_escaladas"):
        bandeja.append(("Revisiones escaladas por resolver",
                        SolicitudRevision.objects.filter(estado=SolicitudRevision.ESCALADA).count(),
                        reverse("gestion_revisiones"), "bi-arrow-up-right-square"))
    if puede(u, "supervisar_citas"):
        bandeja.append(("Docentes con revisiones vencidas",
                        SolicitudRevision.objects.filter(estado=SolicitudRevision.ABIERTA, vence_respuesta__lt=ahora)
                        .values("calificacion__asignacion__maestro").distinct().count(),
                        reverse("gestion_revisiones"), "bi-person-exclamation"))
        bandeja.append(("Citas de aclaración hoy",
                        Cita.objects.filter(estado__in=Cita.ACTIVAS, inicio__date=timezone.localdate()).count(),
                        reverse("gestion_revisiones") + "#citas", "bi-calendar-event"))

    return render(request, "core/gestion/panel.html", {
        "ciclo": ciclo,
        "roles": nombres_roles(u),
        "cifras": [
            ("Ciclo activo", ciclo or "–", "bi-calendar3"),
            ("Alumnos activos", activos.count(), "bi-people"),
            ("Docentes", Maestro.objects.filter(usuario__is_active=True).count(), "bi-person-badge"),
            ("Grupos", len(por_grupo), "bi-diagram-3"),
        ],
        "bandeja": bandeja,
        "avance": avance,
        "grupos": Grupo.objects.filter(ciclo=ciclo).annotate(n=Count("alumnos", filter=Q(alumnos__activo=True)))
                  if ciclo and puede(u, "imprimir_boletas") else [],
        "herramientas": herramientas_de(u),
        "bitacora_ok": flujo.verificar_bitacora() if puede(u, "ver_bitacora") else None,
    })


# ---------------------------------------------------------------- personal y roles (solo administrador general)

@requiere("gestionar_personal")
def personal(request):
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion == "crear":
            usuario = request.POST.get("usuario", "").strip()
            nombre = request.POST.get("nombre", "").strip()
            roles = [r for r in request.POST.getlist("roles") if r in dict(ROLES)]
            if not usuario or not nombre or not roles:
                messages.error(request, "Usuario, nombre y al menos un rol son obligatorios.")
            elif User.objects.filter(username__iexact=usuario).exists():
                messages.error(request, f"El usuario «{usuario}» ya existe. Para darle un rol, búscalo abajo.")
            else:
                contrasena = secrets.token_urlsafe(9)
                with transaction.atomic():
                    nuevo = User.objects.create_user(usuario, password=contrasena, first_name=nombre,
                                                     last_name=request.POST.get("apellidos", "").strip(),
                                                     email=request.POST.get("correo", "").strip().lower())
                    for r in roles:
                        RolPersonal.objects.create(usuario=nuevo, rol=r, asignado_por=request.user)
                registrar_evento(request.user, "personal_alta", f"usuario:{usuario}", {"roles": roles})
                messages.success(request, f"Cuenta creada. Usuario: {usuario} · Contraseña: {contrasena} "
                                          "(entrégala en persona; no se volverá a mostrar).")
        elif accion in ("roles", "activar", "desactivar"):
            u = get_object_or_404(User, pk=request.POST.get("usuario_id"))
            if u.is_superuser:
                messages.error(request, "Las cuentas de administrador general se administran en el panel técnico.")
            elif accion == "roles":
                nuevos = {r for r in request.POST.getlist("roles") if r in dict(ROLES)}
                actuales = set(u.roles_personal.values_list("rol", flat=True))
                with transaction.atomic():
                    u.roles_personal.filter(rol__in=actuales - nuevos).delete()
                    for r in nuevos - actuales:
                        RolPersonal.objects.create(usuario=u, rol=r, asignado_por=request.user)
                registrar_evento(request.user, "personal_roles", f"usuario:{u.username}",
                                 {"antes": sorted(actuales), "ahora": sorted(nuevos)})
                messages.success(request, f"Roles de {u.get_full_name() or u.username} actualizados.")
            else:
                u.is_active = accion == "activar"
                u.save(update_fields=["is_active"])
                if not u.is_active:
                    u.tokens.all().delete()
                registrar_evento(request.user, "personal_" + accion, f"usuario:{u.username}", {})
                messages.success(request, f"Cuenta {'activada' if u.is_active else 'desactivada'}.")
        elif accion == "agregar_existente":
            u = User.objects.filter(username__iexact=request.POST.get("usuario", "").strip()).first()
            rol = request.POST.get("rol")
            if not u or rol not in dict(ROLES):
                messages.error(request, "No encontré esa cuenta o el rol no es válido.")
            elif hasattr(u, "alumno"):
                messages.error(request, "Una cuenta de alumno no puede tener roles administrativos.")
            else:
                RolPersonal.objects.get_or_create(usuario=u, rol=rol, defaults={"asignado_por": request.user})
                registrar_evento(request.user, "personal_roles", f"usuario:{u.username}", {"agregado": rol})
                messages.success(request, f"{u.get_full_name() or u.username} ahora tiene el rol {dict(ROLES)[rol]}.")
        return redirect("gestion_personal")

    cuentas = (User.objects.filter(Q(is_superuser=True) | Q(roles_personal__isnull=False)).distinct()
               .prefetch_related("roles_personal").order_by("-is_active", "-is_superuser", "last_name", "username"))
    filas = [{"u": c, "roles": {r.rol for r in c.roles_personal.all()}, "es_docente": hasattr(c, "maestro")}
             for c in cuentas]
    return render(request, "core/gestion/personal.html", {
        "filas": filas, "roles": ROLES, "roles_desc": [(k, n, DESCRIPCION[k]) for k, n in ROLES],
        "matriz": _matriz_permisos(),
    })


def _matriz_permisos():
    from .roles import CAPACIDADES
    etiquetas = {
        "ver_panel": "Ver el panel", "ver_reportes": "Ver indicadores", "ver_seguimiento": "Ver enterados y actas",
        "imprimir_boletas": "Imprimir boletas / exportar", "publicar_avisos": "Publicar avisos",
        "ver_bitacora": "Ver bitácora", "gestionar_alumnos": "Alumnos (alta, ficha, importar)",
        "gestionar_periodos": "Abrir/cerrar captura y publicar", "publicar_calificaciones": "Publicar calificaciones",
        "registrar_presencial": "Enterado presencial", "cerrar_actas": "Cerrar actas", "rectificar": "Rectificar",
        "atender_tramites": "Atender trámites", "gestionar_calendario": "Días inhábiles",
        "restablecer_contrasenas": "Restablecer contraseñas", "gestionar_maestros": "Docentes",
        "resolver_prorrogas": "Aprobar prórrogas de captura", "ver_horarios": "Ver horarios de clase",
        "gestionar_horarios": "Armar el horario de clases", "gestionar_tutorias": "Asignar tutores y ver tutorías",
        "gestionar_aulas": "Aulas y espacios", "gestionar_inventario": "Mobiliario e inventario (alta, baja)",
        "ver_inventario": "Consultar inventario",
        "gestionar_asignaciones": "Asignar materias", "resolver_escaladas": "Resolver revisiones escaladas",
        "supervisar_citas": "Supervisar citas", "gestionar_evaluacion": "Abrir/cerrar evaluación docente",
        "ver_evaluacion": "Ver resultados de evaluación docente", "gestionar_personal": "Personal y roles",
        "configurar_sistema": "Configuración técnica",
    }
    return [(etiquetas.get(c, c), [r in roles for r, _ in ROLES]) for c, roles in CAPACIDADES.items()]


# ---------------------------------------------------------------- alumnos (control escolar)

@requiere("gestionar_alumnos")
def alumnos(request):
    q = request.GET.get("q", "").strip()
    grupo = request.GET.get("grupo", "")
    qs = Alumno.objects.select_related("usuario", "grupo__ciclo").order_by("usuario__last_name", "usuario__first_name")
    if q:
        for palabra in q.split()[:4]:
            qs = qs.filter(Q(matricula__icontains=palabra) | Q(usuario__first_name__icontains=palabra)
                           | Q(usuario__last_name__icontains=palabra) | Q(curp__icontains=palabra))
    if grupo.isdigit():
        qs = qs.filter(grupo_id=grupo)
    if request.GET.get("inactivos") != "1":
        qs = qs.filter(activo=True)
    ciclo = CicloEscolar.actual()
    return render(request, "core/gestion/alumnos.html", {
        "alumnos": qs[:200], "total": qs.count(), "q": q, "grupo": grupo,
        "grupos": Grupo.objects.filter(ciclo=ciclo) if ciclo else [],
        "inactivos": request.GET.get("inactivos") == "1",
    })


@requiere("gestionar_alumnos")
def ficha_alumno(request, alumno_id):
    from .views_alumno import kardex, linea_de_tiempo
    alumno = get_object_or_404(Alumno.objects.select_related("usuario", "grupo__ciclo"), pk=alumno_id)
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion == "datos":
            u = alumno.usuario
            antes = datos_alumno(alumno)
            u.first_name = request.POST.get("nombre", u.first_name).strip()[:150]
            u.last_name = request.POST.get("apellidos", u.last_name).strip()[:150]
            u.email = request.POST.get("correo", u.email).strip().lower()[:254]
            u.save()
            alumno.curp = request.POST.get("curp", alumno.curp).strip().upper()[:18]
            alumno.tutor = request.POST.get("tutor", alumno.tutor).strip()[:120]
            alumno.telefono_tutor = request.POST.get("telefono_tutor", alumno.telefono_tutor).strip()[:20]
            grupo = Grupo.objects.filter(pk=request.POST.get("grupo")).first()
            if grupo:
                alumno.grupo = grupo
            alumno.save()
            avisar_cambios_de_correo([registrar_cambio_alumno(alumno, antes, request.user)])
            messages.success(request, "Datos actualizados.")
        elif accion in ("activar", "baja"):
            alumno.activo = accion == "activar"
            alumno.save(update_fields=["activo"])
            alumno.usuario.is_active = alumno.activo
            alumno.usuario.save(update_fields=["is_active"])
            registrar_evento(request.user, "alumno_" + accion, f"alumno:{alumno.matricula}", {})
            messages.success(request, "Alumno reactivado." if alumno.activo else "Alumno dado de baja (no puede entrar).")
        return redirect("gestion_ficha_alumno", alumno_id=alumno.id)
    ciclo = CicloEscolar.actual()
    return render(request, "core/gestion/ficha_alumno.html", {
        "alumno": alumno, "k": kardex(alumno), "eventos": linea_de_tiempo(alumno)[:25],
        "grupos": Grupo.objects.filter(ciclo=ciclo) if ciclo else [],
        "puede_restablecer": puede(request.user, "restablecer_contrasenas"),
    })


# ---------------------------------------------------------------- trámites (control escolar)

@requiere("atender_tramites")
def tramites(request):
    if request.method == "POST":
        t = get_object_or_404(Tramite.objects.select_related("alumno__usuario"), pk=request.POST.get("tramite"))
        estado = request.POST.get("estado")
        if estado not in dict(Tramite.ESTADOS):
            messages.error(request, "Estado inválido.")
        else:
            t.estado = estado
            t.respuesta = request.POST.get("respuesta", t.respuesta).strip()[:1000]
            t.atendido_por = request.user
            t.save()
            registrar_evento(request.user, "tramite_" + estado.lower(), f"tramite:{t.folio}", {})
            if estado in (Tramite.LISTO, Tramite.RECHAZADO):
                aviso = ("ya está listo para recoger en control escolar" if estado == Tramite.LISTO
                         else "no procede")
                transaction.on_commit(lambda: flujo._correo(t.alumno.usuario.email, f"Trámite {t.folio}", (
                    f"Tu trámite «{t.get_tipo_display()}» {aviso}.\n{t.respuesta}\n")))
            messages.success(request, f"Trámite {t.folio}: {t.get_estado_display().lower()}.")
        return redirect(request.get_full_path())
    estado = request.GET.get("estado", "abiertos")
    qs = Tramite.objects.select_related("alumno__usuario", "alumno__grupo", "atendido_por").order_by("creado")
    if estado == "abiertos":
        qs = qs.filter(estado__in=Tramite.ABIERTOS)
    elif estado in dict(Tramite.ESTADOS):
        qs = qs.filter(estado=estado)
    else:
        qs = qs.order_by("-creado")
    conteo = dict(Tramite.objects.values_list("estado").annotate(n=Count("id")))
    return render(request, "core/gestion/tramites.html", {
        "tramites": qs[:200], "estado": estado, "estados": Tramite.ESTADOS, "conteo": conteo,
        "abiertos": sum(conteo.get(e, 0) for e in Tramite.ABIERTOS), "imprimibles": Tramite.IMPRIMIBLES,
    })


@requiere("atender_tramites")
def documento_tramite(request, tramite_id):
    """Constancia o kárdex ya llenos, tamaño carta, para imprimir, firmar y sellar."""
    from .views_alumno import kardex
    t = get_object_or_404(Tramite.objects.select_related("alumno__usuario", "alumno__grupo__ciclo"), pk=tramite_id,
                          tipo__in=Tramite.IMPRIMIBLES)
    registrar_evento(request.user, "tramite_imprimir", f"tramite:{t.folio}", {})
    return render(request, "core/gestion/documento_tramite.html", {
        "t": t, "alumno": t.alumno, "b": boleta(t.alumno), "k": kardex(t.alumno), "hoy": timezone.localdate(),
        "firma": request.user.get_full_name() or request.user.username,
    })


# ---------------------------------------------------------------- periodos y calendario (control escolar)

@requiere("gestionar_periodos")
def periodos(request):
    ciclo = CicloEscolar.actual()
    if request.method == "POST":
        p = get_object_or_404(Periodo, pk=request.POST.get("periodo"))
        accion = request.POST.get("accion")
        if accion == "captura":
            p.captura_abierta = not p.captura_abierta
            p.save()
            registrar_evento(request.user, "periodo_captura", f"periodo:{p.id}", {"abierta": p.captura_abierta})
            messages.success(request, f"Captura del {p.nombre} {'abierta' if p.captura_abierta else 'cerrada'}.")
        elif accion == "publicar":
            if not puede(request.user, "publicar_calificaciones"):
                raise PermissionDenied
            if not p.publicado:
                p.publicado = True
                p.save()  # al publicar arranca el plazo de enterado y se avisa a los alumnos
                registrar_evento(request.user, "periodo_publicar", f"periodo:{p.id}", {})
                messages.success(request, f"{p.nombre} publicado: los alumnos ya ven sus calificaciones. "
                                          "Revisa en «Enterados y actas» si los avisos por correo salieron.")
            else:
                n = flujo.publicar_periodo(p, request.user)
                messages.success(request, f"Se publicaron {n} calificaciones nuevas del {p.nombre}.")
            if not flujo.correo_configurado():
                messages.error(request, flujo.AVISO_SIN_CORREO)
        elif accion == "plazos":
            try:
                p.dias_enterado = max(1, min(int(request.POST.get("dias_enterado")), 30))
                p.dias_respuesta_docente = max(1, min(int(request.POST.get("dias_respuesta_docente")), 30))
                p.permite_enterado_tacito = request.POST.get("tacito") == "1"
                p.save()
                messages.success(request, "Plazos actualizados (aplican a lo que se publique desde ahora).")
            except (TypeError, ValueError):
                messages.error(request, "Los plazos deben ser números de días.")
        return redirect("gestion_periodos")
    lista = list(Periodo.objects.filter(ciclo=ciclo)) if ciclo else []
    sin_publicar = dict(Calificacion.objects.filter(periodo__in=lista, estado=C.CAPTURADA)
                        .values_list("periodo").annotate(n=Count("id")))
    vencidas = dict(Calificacion.objects.filter(periodo__in=lista, estado=C.PUBLICADA, vence_en__lt=timezone.now())
                    .values_list("periodo").annotate(n=Count("id")))
    for p in lista:
        p.sin_publicar, p.vencidas = sin_publicar.get(p.id, 0), vencidas.get(p.id, 0)
    return render(request, "core/gestion/periodos.html", {"ciclo": ciclo, "periodos": lista})


@requiere("gestionar_calendario")
def inhabiles(request):
    if request.method == "POST":
        if request.POST.get("borrar"):
            DiaInhabil.objects.filter(pk=request.POST["borrar"]).delete()
            messages.success(request, "Día eliminado.")
        else:
            from datetime import date
            try:
                fecha = date.fromisoformat(request.POST.get("fecha", ""))
                motivo = request.POST.get("motivo", "").strip()[:120] or "Día inhábil"
                DiaInhabil.objects.update_or_create(fecha=fecha, defaults={"motivo": motivo})
                messages.success(request, f"{fecha:%d/%m/%Y} marcado como inhábil.")
            except ValueError:
                messages.error(request, "Fecha inválida.")
        return redirect("gestion_inhabiles")
    hoy = timezone.localdate()
    return render(request, "core/gestion/inhabiles.html", {
        "proximos": DiaInhabil.objects.filter(fecha__gte=hoy), "pasados": DiaInhabil.objects.filter(fecha__lt=hoy)
        .order_by("-fecha")[:20]})


# ---------------------------------------------------------------- asignaciones (coordinación)

@requiere("gestionar_asignaciones")
def asignaciones(request):
    ciclo = CicloEscolar.actual()
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion == "materia":
            nombre = request.POST.get("nombre", "").strip()[:80]
            if nombre:
                m, creada = Materia.objects.get_or_create(nombre=nombre, defaults={"clave": request.POST.get("clave", "")[:15]})
                messages.success(request, f"Materia «{m}» {'creada' if creada else 'ya existía'}.")
        elif accion == "asignar":
            grupo = get_object_or_404(Grupo, pk=request.POST.get("grupo"), ciclo=ciclo)
            materia = get_object_or_404(Materia, pk=request.POST.get("materia"))
            maestro = get_object_or_404(Maestro, pk=request.POST.get("maestro"), usuario__is_active=True)
            a, creada = Asignacion.objects.update_or_create(grupo=grupo, materia=materia, defaults={"maestro": maestro})
            registrar_evento(request.user, "asignacion", f"asignacion:{a.id}", {"maestro": maestro.id})
            messages.success(request, f"{materia} {grupo}: {maestro}.")
        elif accion == "quitar":
            a = get_object_or_404(Asignacion, pk=request.POST.get("asignacion"))
            if a.calificaciones.exists():
                messages.error(request, "Esa materia ya tiene calificaciones: cambia de docente en lugar de quitarla.")
            else:
                registrar_evento(request.user, "asignacion_quitar", f"asignacion:{a.id}", {})
                a.delete()
                messages.success(request, "Asignación quitada.")
        return redirect("gestion_asignaciones")
    grupos = list(Grupo.objects.filter(ciclo=ciclo)) if ciclo else []
    asigs = Asignacion.objects.filter(grupo__in=grupos).select_related("materia", "grupo", "maestro__usuario") \
        .annotate(n=Count("calificaciones"))
    carga = (Maestro.objects.filter(usuario__is_active=True).select_related("usuario")
             .annotate(n=Count("asignaciones", filter=Q(asignaciones__grupo__ciclo=ciclo))))
    return render(request, "core/gestion/asignaciones.html", {
        "ciclo": ciclo, "grupos": grupos, "asignaciones": asigs, "materias": Materia.objects.all(), "maestros": carga,
    })


# ---------------------------------------------------------------- revisiones y citas (coordinación)

@requiere("resolver_escaladas", "supervisar_citas")
def revisiones(request):
    ahora = timezone.now()
    base = SolicitudRevision.objects.select_related(
        "calificacion__alumno__usuario", "calificacion__asignacion__materia", "calificacion__asignacion__grupo",
        "calificacion__asignacion__maestro__usuario", "calificacion__periodo")
    return render(request, "core/gestion/revisiones.html", {
        "escaladas": base.filter(estado=SolicitudRevision.ESCALADA).order_by("creada"),
        "vencidas": base.filter(estado=SolicitudRevision.ABIERTA, vence_respuesta__lt=ahora).order_by("vence_respuesta"),
        "abiertas": base.filter(estado=SolicitudRevision.ABIERTA, vence_respuesta__gte=ahora).count(),
        "citas": Cita.objects.filter(estado__in=Cita.ACTIVAS, inicio__gte=ahora - timedelta(hours=12))
                 .select_related("alumno__usuario", "maestro__usuario")[:60],
        "por_docente": Maestro.objects.filter(usuario__is_active=True).select_related("usuario").annotate(
            abiertas=Count("asignaciones__calificaciones__revisiones",
                           filter=Q(asignaciones__calificaciones__revisiones__estado=SolicitudRevision.ABIERTA)),
            citas_activas=Count("citas", filter=Q(citas__estado__in=Cita.ACTIVAS, citas__inicio__gte=ahora), distinct=True),
            bloques=Count("horarios", filter=Q(horarios__activo=True), distinct=True)),
        "puede_resolver": puede(request.user, "resolver_escaladas"),
    })


# ---------------------------------------------------------------- avisos

@requiere("publicar_avisos")
def avisos(request):
    ciclo = CicloEscolar.actual()
    if request.method == "POST":
        if request.POST.get("ocultar"):
            Aviso.objects.filter(pk=request.POST["ocultar"]).update(visible=False)
            messages.success(request, "Aviso retirado.")
        else:
            titulo, texto = request.POST.get("titulo", "").strip()[:120], request.POST.get("texto", "").strip()[:3000]
            if not titulo or not texto:
                messages.error(request, "Escribe el título y el texto.")
            else:
                grupo = Grupo.objects.filter(pk=request.POST.get("grupo"), ciclo=ciclo).first()
                Aviso.objects.create(titulo=titulo, texto=texto, grupo=grupo)
                registrar_evento(request.user, "aviso_publicar", f"aviso:{titulo[:60]}", {})
                messages.success(request, "Aviso publicado.")
        return redirect("gestion_avisos")
    return render(request, "core/gestion/avisos.html", {
        "avisos": Aviso.objects.select_related("grupo")[:50], "grupos": Grupo.objects.filter(ciclo=ciclo) if ciclo else []})


# ---------------------------------------------------------------- bitácora

@requiere("ver_bitacora")
def bitacora(request):
    qs = BitacoraEvento.objects.select_related("actor")
    if request.GET.get("q"):
        qs = qs.filter(Q(accion__icontains=request.GET["q"]) | Q(objeto__icontains=request.GET["q"])
                       | Q(actor__username__icontains=request.GET["q"]))
    return render(request, "core/gestion/bitacora.html", {
        "eventos": qs[:300], "integridad": flujo.verificar_bitacora(), "q": request.GET.get("q", "")})



# ---------------------------------------------------------------- evaluación docente

@requiere("ver_evaluacion", "gestionar_evaluacion")
def evaluaciones(request):
    from datetime import datetime

    from . import evaluacion as ev
    from .models import EvaluacionDocente
    if request.method == "POST":
        if not puede(request.user, "gestionar_evaluacion"):
            raise PermissionDenied
        try:
            tz = timezone.get_current_timezone()
            abre = timezone.make_aware(datetime.fromisoformat(request.POST.get("abre", "")), tz)
            cierra = timezone.make_aware(datetime.fromisoformat(request.POST.get("cierra", "")), tz)
            ciclo = get_object_or_404(CicloEscolar, pk=request.POST.get("ciclo"))
            nombre = request.POST.get("nombre", "").strip()[:120]
            minimo = max(3, min(int(request.POST.get("minimo") or 5), 50))
            if not nombre or cierra <= abre:
                raise ValueError
            e = EvaluacionDocente.objects.create(nombre=nombre, ciclo=ciclo, abre=abre, cierra=cierra,
                                                 preguntas=ev.CUESTIONARIO, minimo_respuestas=minimo,
                                                 creada_por=request.user)
            registrar_evento(request.user, "evaluacion_crear", f"evaluacion:{e.id}", {"nombre": nombre})
            messages.success(request, f"«{nombre}» programada: los alumnos la verán del {abre:%d/%m} al {cierra:%d/%m}.")
        except (ValueError, TypeError):
            messages.error(request, "Revisa el nombre y las fechas (el cierre debe ser después de la apertura).")
        return redirect("gestion_evaluaciones")
    hoy = timezone.localtime()
    return render(request, "core/gestion/evaluaciones.html", {
        "evaluaciones": EvaluacionDocente.objects.select_related("ciclo"),
        "ciclos": CicloEscolar.objects.all(), "ciclo_actual": CicloEscolar.actual(),
        "sugerido_abre": hoy.strftime("%Y-%m-%dT08:00"),
        "sugerido_cierra": (hoy + timedelta(days=14)).strftime("%Y-%m-%dT23:59"),
        "cuestionario": ev.CUESTIONARIO, "escala": ev.ESCALA,
    })


@requiere("ver_evaluacion", "gestionar_evaluacion")
def resultados_evaluacion(request, evaluacion_id):
    from . import evaluacion as ev
    from .models import EvaluacionDocente
    from .roles import es_root
    e = get_object_or_404(EvaluacionDocente.objects.select_related("ciclo"), pk=evaluacion_id)
    verificado = None
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion in ("cerrar", "extender") and puede(request.user, "gestionar_evaluacion"):
            if accion == "cerrar":
                e.cierra = timezone.now()
            else:
                e.cierra = max(e.cierra, timezone.now()) + timedelta(days=int(request.POST.get("dias") or 7))
            e.save(update_fields=["cierra"])
            registrar_evento(request.user, "evaluacion_" + accion, f"evaluacion:{e.id}", {"cierra": e.cierra.isoformat()})
            messages.success(request, "Evaluación cerrada." if accion == "cerrar" else f"Nuevo cierre: {timezone.localtime(e.cierra):%d/%m/%Y %H:%M}.")
            return redirect("gestion_resultados_evaluacion", evaluacion_id=e.id)
        if accion == "verificar":
            asig = ev.verificar_comprobante(e, request.POST.get("comprobante", ""))
            verificado = {"clave": request.POST.get("comprobante", "").strip().upper(), "asignacion": asig}
    # quien además es docente no ve su propia evaluación (el administrador general sí ve todo)
    excluir = None if es_root(request.user) or not hasattr(request.user, "maestro") else request.user
    datos = ev.resumen(e, excluir_usuario=excluir)
    if e.estado == "cerrada" and puede(request.user, "ver_evaluacion"):
        registrar_evento(request.user, "evaluacion_consultar", f"evaluacion:{e.id}", {})
    return render(request, "core/gestion/evaluacion_resultados.html", {
        "e": e, "d": datos, "ver": e.estado == "cerrada" and puede(request.user, "ver_evaluacion"),
        "puede_gestionar": puede(request.user, "gestionar_evaluacion"), "verificado": verificado,
        "excluido": excluir is not None, "escala": ev.ESCALA,
    })


@requiere("ver_evaluacion")
def exportar_evaluacion(request, evaluacion_id):
    from django.http import HttpResponse

    from . import evaluacion as ev
    from .models import EvaluacionDocente
    from .roles import es_root
    from .servicios import EscritorCSV
    e = get_object_or_404(EvaluacionDocente, pk=evaluacion_id)
    if e.estado != "cerrada":
        raise PermissionDenied
    excluir = None if es_root(request.user) or not hasattr(request.user, "maestro") else request.user
    datos = ev.resumen(e, excluir_usuario=excluir)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="evaluacion_docente_{e.id}.csv"'
    resp.write("﻿")
    w = EscritorCSV(resp)
    w.writerow(["docente", "materia", "grupo", "respuestas", "alumnos", "participacion_%", "promedio_1_a_5", "resultado_%"]
               + [p["dimension"] for p in e.preguntas])
    for d in datos["docentes"]:
        for m in d["materias"]:
            w.writerow([d["maestro"], m["asignacion"].materia, m["asignacion"].grupo, m["respuestas"], m["esperadas"],
                        m["participacion"], m["promedio"] or "", m["porcentaje"] or "(pocas respuestas)"]
                       + [p["porcentaje"] for p in m["preguntas"]])
    registrar_evento(request.user, "evaluacion_exportar", f"evaluacion:{e.id}", {})
    return resp


# ---------------------------------------------------------------- prórrogas (control escolar)

@requiere("resolver_prorrogas")
def prorrogas(request):
    from datetime import datetime

    from . import prorrogas as servicio
    from .models import Prorroga
    if request.method == "POST":
        p = get_object_or_404(Prorroga, pk=request.POST.get("prorroga"))
        aprobar = request.POST.get("accion") == "aprobar"
        try:
            vence = None
            if aprobar:
                try:
                    vence = timezone.make_aware(datetime.fromisoformat(request.POST.get("vence", "")),
                                                timezone.get_current_timezone())
                except ValueError:
                    raise servicio.ErrorProrroga("Fecha límite inválida.")
            servicio.resolver(p, request.user, aprobar, request.POST.get("respuesta", ""), vence)
            messages.success(request, "Prórroga aprobada; el docente recibirá un correo." if aprobar else "Prórroga rechazada.")
        except servicio.ErrorProrroga as e:
            messages.error(request, str(e))
        return redirect("gestion_prorrogas")
    base = Prorroga.objects.select_related("maestro__usuario", "asignacion__materia", "asignacion__grupo", "periodo",
                                           "resuelta_por")
    ahora = timezone.now()
    return render(request, "core/gestion/prorrogas.html", {
        "pendientes": base.filter(estado=Prorroga.SOLICITADA).order_by("creada"),
        "vigentes": base.filter(estado=Prorroga.APROBADA, vence__gt=ahora).order_by("vence"),
        "historial": base.exclude(estado=Prorroga.SOLICITADA).exclude(estado=Prorroga.APROBADA, vence__gt=ahora)[:40],
        "vence_sugerido": (timezone.localtime() + timedelta(days=5)).strftime("%Y-%m-%dT23:59"),
        "vence_maximo": (timezone.localtime() + timedelta(days=30)).strftime("%Y-%m-%dT23:59"),
    })
