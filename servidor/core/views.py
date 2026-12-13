import csv
import io
import secrets

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from .flujo import registrar_evento
from .models import Alumno, Asignacion, Aviso, Calificacion, CicloEscolar, Grupo, Maestro, Periodo
from .servicios import (
    ErrorCaptura, EscritorCSV, asignaciones_de, boleta, es_admin, guardar_calificaciones, lista_captura,
)

User = get_user_model()
solo_admin = user_passes_test(es_admin)


def inicio(request):
    """Visitantes: portal público con el acceso. Con sesión: su página según su rol."""
    if not request.user.is_authenticated:
        from django.contrib.auth.forms import AuthenticationForm
        return render(request, "core/portal.html", {"form": AuthenticationForm(request)})
    u = request.user
    if es_admin(u):
        return redirect("panel")
    if hasattr(u, "maestro"):
        return redirect("maestro_inicio")
    if hasattr(u, "alumno"):
        return redirect("alumno_inicio")
    messages.error(request, "Tu cuenta no tiene un perfil asignado. Acude a la dirección.")
    return render(request, "core/sin_perfil.html")


# ---------------------------------------------------------------- Alumnos

def _alumno_o_404(request):
    if not hasattr(request.user, "alumno"):
        raise Http404
    return request.user.alumno


@login_required
def alumno_inicio(request):
    alumno = _alumno_o_404(request)
    avisos = Aviso.objects.filter(visible=True).filter(Q(grupo__isnull=True) | Q(grupo=alumno.grupo))
    from .models import Calificacion
    visibles = Calificacion.objects.filter(alumno=alumno, periodo__publicado=True).exclude(estado=Calificacion.CAPTURADA)
    from django.utils import timezone as _tz
    visibles.filter(vista_en__isnull=True).update(vista_en=_tz.now())  # evidencia de que el alumno la vio
    return render(request, "core/alumno_inicio.html", {
        "pendientes": visibles.filter(estado=Calificacion.PUBLICADA).count(),
        "alumno": alumno,
        "b": boleta(alumno),
        "avisos": avisos[:5],
    })


@login_required
def alumno_boleta_imprimir(request):
    alumno = _alumno_o_404(request)
    return render(request, "core/boleta_imprimir.html", {"boletas": [(alumno, boleta(alumno))]})


# ---------------------------------------------------------------- Maestros

def _puede_capturar(user):
    return es_admin(user) or hasattr(user, "maestro")


@login_required
@user_passes_test(_puede_capturar)
def maestro_inicio(request):
    ciclo = CicloEscolar.actual()
    from .models import SolicitudRevision
    mis = asignaciones_de(request.user)
    return render(request, "core/maestro_inicio.html", {
        "revisiones": SolicitudRevision.objects.filter(estado=SolicitudRevision.ABIERTA, calificacion__asignacion__in=mis)
                      .select_related("calificacion__alumno__usuario", "calificacion__asignacion__materia",
                                      "calificacion__asignacion__grupo", "calificacion__periodo"),
        "asignaciones": mis,
        "periodos": Periodo.objects.filter(ciclo=ciclo) if ciclo else [],
    })


@login_required
@user_passes_test(_puede_capturar)
def captura(request, asignacion_id, periodo_id):
    asignacion = get_object_or_404(asignaciones_de(request.user), pk=asignacion_id)
    periodo = get_object_or_404(Periodo, pk=periodo_id, ciclo=asignacion.grupo.ciclo)

    if request.method == "POST":
        renglones = []
        for a_id in request.POST.getlist("alumno_id"):
            renglones.append({
                "alumno_id": a_id,
                "valor": request.POST.get(f"valor_{a_id}", ""),
                "faltas": request.POST.get(f"faltas_{a_id}", "0") or "0",
                "observaciones": request.POST.get(f"obs_{a_id}", ""),
            })
        es_fetch = request.headers.get("X-Requested-With") == "fetch"  # guardado sin recargar (app.js)
        try:
            n, errores = guardar_calificaciones(request.user, asignacion, periodo, renglones)
            nombres = {r["alumno_id"]: r["nombre"] for r in lista_captura(asignacion, periodo)}
            for e in errores:
                e["nombre"] = nombres.get(e["alumno_id"], str(e["alumno_id"]))
            if es_fetch:
                return JsonResponse({"ok": True, "guardadas": n, "errores": errores})
            messages.success(request, f"Se guardaron {n} calificaciones.")
            for e in errores:
                messages.error(request, f"{e['nombre']}: {e['error']}")
        except ErrorCaptura as e:
            if es_fetch:
                return JsonResponse({"ok": False, "error": str(e)}, status=403)
            messages.error(request, str(e))
        return redirect("captura", asignacion_id=asignacion.id, periodo_id=periodo.id)

    return render(request, "core/captura.html", {
        "asignacion": asignacion,
        "periodo": periodo,
        "filas": lista_captura(asignacion, periodo),
        "bloqueado": not periodo.captura_abierta and not es_admin(request.user),
    })


# ---------------------------------------------------------------- Administración

@login_required
@solo_admin
def panel(request):
    ciclo = CicloEscolar.actual()
    grupos = Grupo.objects.filter(ciclo=ciclo).annotate(n=Count("alumnos")) if ciclo else []
    periodos = Periodo.objects.filter(ciclo=ciclo) if ciclo else []
    avance = []
    alumnos_por_grupo = dict(
        Alumno.objects.filter(activo=True, grupo__ciclo=ciclo).values_list("grupo").annotate(n=Count("id"))
    ) if ciclo else {}
    esperadas = sum(
        alumnos_por_grupo.get(g, 0)
        for g in Asignacion.objects.filter(grupo__ciclo=ciclo).values_list("grupo_id", flat=True)
    ) if ciclo else 0
    for p in periodos:
        capturadas = Calificacion.objects.filter(periodo=p).count()
        prom = Calificacion.objects.filter(periodo=p).aggregate(x=Avg("valor"))["x"]
        avance.append({
            "periodo": p,
            "capturadas": capturadas,
            "esperadas": esperadas,
            "pct": round(100 * capturadas / esperadas) if esperadas else 0,
            "promedio": round(prom, 1) if prom else None,
        })
    from django.urls import reverse
    return render(request, "core/panel.html", {
        "cifras": [
            ("Ciclo activo", ciclo or "–", "bi-calendar3"),
            ("Alumnos activos", Alumno.objects.filter(activo=True).count(), "bi-people"),
            ("Maestros", Maestro.objects.count(), "bi-person-badge"),
            ("Grupos", len(grupos), "bi-diagram-3"),
        ],
        "herramientas": [
            (reverse("importar_alumnos"), "Importar alumnos", "Desde un archivo CSV de Excel", "bi-upload"),
            (reverse("nuevo_maestro"), "Dar de alta maestros", "Crea su usuario y contraseña", "bi-person-plus"),
            ("/administracion/core/asignacion/", "Asignar materias", "Qué maestro da qué materia a qué grupo", "bi-diagram-2"),
            (reverse("restablecer"), "Restablecer contraseña", "Alumno o maestro que la olvidó o quedó bloqueado", "bi-key"),
            ("/administracion/core/aviso/add/", "Publicar aviso", "Lo ven los alumnos al entrar", "bi-megaphone"),
            ("/administracion/core/diainhabil/", "Días inhábiles", "Para calcular los plazos en días hábiles", "bi-calendar-x"),
        ],
        "ciclo": ciclo,
        "grupos": grupos,
        "avance": avance,
        "periodos": periodos,
        "total_alumnos": Alumno.objects.filter(activo=True).count(),
        "total_maestros": Maestro.objects.count(),
    })


@login_required
@solo_admin
def boletas_grupo(request, grupo_id):
    grupo = get_object_or_404(Grupo, pk=grupo_id)
    incluir_todo = request.GET.get("todo") == "1"
    alumnos = Alumno.objects.filter(grupo=grupo, activo=True).select_related("usuario")
    return render(request, "core/boleta_imprimir.html", {
        "boletas": [(a, boleta(a, solo_publicadas=not incluir_todo)) for a in alumnos],
    })


@login_required
@solo_admin
def exportar_grupo(request, grupo_id):
    grupo = get_object_or_404(Grupo, pk=grupo_id)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="calificaciones_{grupo.grado}{grupo.letra}.csv"'
    resp.write("﻿")  # para que Excel abra bien los acentos
    w = EscritorCSV(resp)
    w.writerow(["matricula", "alumno", "materia", "periodo", "calificacion", "faltas", "observaciones"])
    for c in Calificacion.objects.filter(asignacion__grupo=grupo).select_related(
        "alumno__usuario", "asignacion__materia", "periodo"
    ).order_by("alumno__usuario__last_name", "asignacion__materia__nombre", "periodo__orden"):
        w.writerow([c.alumno.matricula, c.alumno.nombre_completo, c.asignacion.materia.nombre,
                    c.periodo.nombre, c.valor, c.faltas, c.observaciones])
    return resp


COLUMNAS_ALUMNOS = ["matricula", "nombre", "apellidos", "grado", "grupo", "correo", "curp", "tutor", "telefono_tutor", "contrasena"]


@login_required
@solo_admin
def importar_alumnos(request):
    ciclo = CicloEscolar.actual()
    if request.method == "POST" and request.FILES.get("archivo"):
        from django.conf import settings as conf
        archivo = request.FILES["archivo"]
        if archivo.size > conf.TAMANO_MAXIMO_CSV or not archivo.name.lower().endswith((".csv", ".txt")):
            messages.error(request, "Sube un archivo .csv de máximo 2 MB.")
            return redirect("importar_alumnos")
        if not ciclo:
            messages.error(request, "Primero crea un ciclo escolar activo en Administración.")
            return redirect("importar_alumnos")
        datos = request.FILES["archivo"].read().decode("utf-8-sig", errors="replace")
        lector = csv.DictReader(io.StringIO(datos))
        lector.fieldnames = [(f or "").strip().lower() for f in (lector.fieldnames or [])]
        faltan = {"matricula", "nombre", "apellidos", "grado", "grupo"} - set(lector.fieldnames)
        if faltan:
            messages.error(request, f"Al archivo le faltan columnas: {', '.join(sorted(faltan))}")
            return redirect("importar_alumnos")

        credenciales, creados, actualizados, errores = [], 0, 0, []
        with transaction.atomic():
            for i, fila in enumerate(lector, start=2):
                fila = {k: (v or "").strip() for k, v in fila.items() if k}
                mat = fila.get("matricula")
                if not mat:
                    continue
                try:
                    grado = int(fila["grado"])
                except ValueError:
                    errores.append(f"Renglón {i}: grado '{fila['grado']}' inválido")
                    continue
                grupo, _ = Grupo.objects.get_or_create(
                    ciclo=ciclo, grado=grado, letra=fila["grupo"].upper() or "A",
                    defaults={"turno": "Matutino"},
                )
                alumno = Alumno.objects.filter(matricula=mat).select_related("usuario").first()
                if alumno:
                    u = alumno.usuario
                    actualizados += 1
                else:
                    if User.objects.filter(username=mat).exists():
                        errores.append(f"Renglón {i}: ya existe un usuario '{mat}' que no es alumno")
                        continue
                    contrasena = fila.get("contrasena") or secrets.token_urlsafe(9)
                    try:
                        validate_password(contrasena)
                    except ValidationError as e:
                        errores.append(f"Renglón {i}: contraseña débil para {mat} ({' '.join(e.messages)})")
                        continue
                    u = User.objects.create_user(username=mat, password=contrasena)
                    alumno = Alumno(usuario=u, matricula=mat)
                    credenciales.append([mat, f"{fila['apellidos']} {fila['nombre']}", f"{grado}° {grupo.letra}", contrasena])
                    creados += 1
                u.first_name, u.last_name = fila["nombre"], fila["apellidos"]
                if fila.get("correo"):
                    u.email = fila["correo"].lower()
                u.save()
                alumno.grupo = grupo
                alumno.curp = fila.get("curp", alumno.curp)
                alumno.tutor = fila.get("tutor", alumno.tutor)
                alumno.telefono_tutor = fila.get("telefono_tutor", alumno.telefono_tutor)
                alumno.activo = True
                alumno.save()

        request.session["credenciales"] = credenciales
        for e in errores:
            messages.error(request, e)
        messages.success(request, f"Alumnos nuevos: {creados}. Actualizados: {actualizados}.")
        return redirect("importar_alumnos")

    return render(request, "core/importar_alumnos.html", {
        "columnas": COLUMNAS_ALUMNOS,
        "hay_credenciales": bool(request.session.get("credenciales")),
        "ciclo": ciclo,
    })


@login_required
@solo_admin
def descargar_credenciales(request):
    cred = request.session.pop("credenciales", None)
    if not cred:
        messages.error(request, "Las contraseñas ya se descargaron o no hay nuevas.")
        return redirect("importar_alumnos")
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="contrasenas_alumnos_nuevos.csv"'
    resp.write("﻿")
    w = EscritorCSV(resp)
    w.writerow(["usuario (matrícula)", "alumno", "grupo", "contraseña inicial"])
    w.writerows(cred)
    return resp


def _contrasena_debil(contrasena):
    try:
        validate_password(contrasena)
        return ""
    except ValidationError as e:
        return " ".join(e.messages)


@login_required
@solo_admin
def nuevo_maestro(request):
    if request.method == "POST":
        usuario = request.POST.get("usuario", "").strip()
        nombre = request.POST.get("nombre", "").strip()
        apellidos = request.POST.get("apellidos", "").strip()
        contrasena = request.POST.get("contrasena", "").strip() or secrets.token_urlsafe(9)
        if not usuario or not nombre:
            messages.error(request, "Usuario y nombre son obligatorios.")
        elif User.objects.filter(username=usuario).exists():
            messages.error(request, f"El usuario '{usuario}' ya existe.")
        elif (debil := _contrasena_debil(contrasena)):
            messages.error(request, f"Contraseña débil: {debil}")
        else:
            u = User.objects.create_user(username=usuario, password=contrasena, first_name=nombre,
                                         last_name=apellidos, email=request.POST.get("correo", "").strip().lower())
            Maestro.objects.create(usuario=u, telefono=request.POST.get("telefono", ""))
            messages.success(request, f"Maestro creado. Usuario: {usuario} · Contraseña: {contrasena} "
                                      "(anótala, no se volverá a mostrar).")
            return redirect("nuevo_maestro")
    return render(request, "core/nuevo_maestro.html", {"maestros": Maestro.objects.select_related("usuario")})


# ---------------------------------------------------------------- Acceso con límite de intentos

from django.conf import settings as _settings  # noqa: E402
from django.contrib.auth import views as auth_views  # noqa: E402

from .servicios import acceso_bloqueado, limpiar_fallos, registrar_fallo  # noqa: E402


class EntrarView(auth_views.LoginView):
    template_name = "core/portal.html"  # el acceso está dentro del portal (diseño Chililico)
    redirect_authenticated_user = False  # evita un ciclo si un alumno abre /administracion/

    def post(self, request, *args, **kwargs):
        usuario = request.POST.get("username", "")
        if acceso_bloqueado(request, usuario):
            messages.error(request, f"Demasiados intentos fallidos. Espera {_settings.MINUTOS_BLOQUEO} minutos e inténtalo de nuevo.")
            return self.get(request, *args, **kwargs)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        registrar_fallo(self.request, self.request.POST.get("username", ""))
        return super().form_invalid(form)

    def form_valid(self, form):
        limpiar_fallos(self.request, form.get_user().username)
        return super().form_valid(form)


@login_required
@solo_admin
def restablecer_contrasena(request):
    """Para cuando un alumno o maestro olvida su contraseña o se bloqueó por intentos fallidos."""
    resultado = None
    if request.method == "POST":
        usuario = request.POST.get("usuario", "").strip()
        u = User.objects.filter(username=usuario).first()
        if not u:
            messages.error(request, f"No existe el usuario o matrícula '{usuario}'.")
        elif u != request.user and (u.is_superuser or (u.is_staff and not request.user.is_superuser)):
            # solo un superusuario puede restablecer cuentas del personal; nadie la de otro superusuario
            messages.error(request, "No puedes restablecer la contraseña de otra cuenta de dirección o control escolar.")
            registrar_evento(request.user, "restablecer_denegado", f"usuario:{u.username}", {})
        else:
            nueva = secrets.token_urlsafe(9)
            u.set_password(nueva)
            u.save()
            u.tokens.all().delete()  # cierra las sesiones del programa de escritorio
            from django.core.cache import cache
            cache.delete(f"intentos:u:{u.username.lower()[:60]}")  # quita el bloqueo por intentos
            registrar_evento(request.user, "restablecer_contrasena", f"usuario:{u.username}", {})
            resultado = {"usuario": u.username, "nombre": u.get_full_name(), "contrasena": nueva}
    return render(request, "core/restablecer.html", {"resultado": resultado})
