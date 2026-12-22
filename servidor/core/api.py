"""
API JSON que usa el programa de escritorio de los maestros.

Autenticación: POST /api/login con usuario y contraseña devuelve una llave.
Las demás llamadas envían el encabezado  Authorization: Token <llave>
"""
import json
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib.auth import authenticate
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import CicloEscolar, Periodo, TokenAPI
from .roles import es_root
from .servicios import (
    ErrorCaptura, acceso_bloqueado, asignaciones_de, entero, guardar_calificaciones, limpiar_fallos, lista_captura,
    registrar_fallo,
)

VERSION_API = 2


def _error(msg, status=400):
    return JsonResponse({"ok": False, "error": msg}, status=status)


def requiere_token(vista):
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        encabezado = request.headers.get("Authorization", "")
        if not encabezado.startswith("Token "):
            return _error("Falta iniciar sesión", 401)
        token = TokenAPI.buscar(encabezado[6:].strip()[:128])
        if not token or not token.usuario.is_active:
            return _error("La sesión expiró o no es válida. Vuelve a entrar.", 401)
        ultimo = token.ultimo_uso or token.creado
        if timezone.now() - ultimo > timedelta(days=settings.DIAS_VIGENCIA_TOKEN):
            token.delete()
            return _error("La sesión expiró por falta de uso. Vuelve a entrar.", 401)
        token.ultimo_uso = timezone.now()
        token.save(update_fields=["ultimo_uso"])
        request.user = token.usuario
        request.token = token
        return vista(request, *args, **kwargs)
    return envoltura


def _json(request):
    try:
        return json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return None


@require_GET
def estado(request):
    ciclo = CicloEscolar.actual()
    return JsonResponse({"ok": True, "version": VERSION_API, "ciclo": str(ciclo) if ciclo else None})


@csrf_exempt
@require_POST
def login(request):
    datos = _json(request)
    if datos is None:
        return _error("Datos inválidos")
    usuario = str(datos.get("usuario", ""))
    if acceso_bloqueado(request, usuario):
        return _error(f"Demasiados intentos fallidos. Espera {settings.MINUTOS_BLOQUEO} minutos.", 429)
    user = authenticate(request, username=usuario, password=datos.get("contrasena", ""))
    if not user:
        registrar_fallo(request, usuario)
        return _error("Usuario o contraseña incorrectos", 401)
    limpiar_fallos(request, usuario)
    if not (es_root(user) or hasattr(user, "maestro")):
        return _error("Esta cuenta no es de docente", 403)
    token, llave = TokenAPI.emitir(user, str(datos.get("equipo", ""))[:80])
    return JsonResponse({
        "ok": True,
        "token": llave,
        "nombre": user.get_full_name() or user.username,
        "es_admin": es_root(user),
    })


@csrf_exempt
@require_POST
@requiere_token
def logout(request):
    request.token.delete()
    return JsonResponse({"ok": True})


@require_GET
@requiere_token
def mis_clases(request):
    ciclo = CicloEscolar.actual()
    return JsonResponse({
        "ok": True,
        "ciclo": str(ciclo) if ciclo else None,
        "periodos": [
            {"id": p.id, "nombre": p.nombre, "captura_abierta": p.captura_abierta, "publicado": p.publicado}
            for p in (Periodo.objects.filter(ciclo=ciclo) if ciclo else [])
        ],
        "asignaciones": [
            {"id": a.id, "materia": a.materia.nombre, "grupo": str(a.grupo), "turno": a.grupo.turno,
             "maestro": str(a.maestro)}
            for a in asignaciones_de(request.user)
        ],
    })


def _asig_periodo(request, asignacion_id, periodo_id):
    asignacion = asignaciones_de(request.user).filter(pk=asignacion_id).first()
    if not asignacion:
        return None, None, _error("No tienes acceso a esa materia", 404)
    periodo = Periodo.objects.filter(pk=periodo_id, ciclo=asignacion.grupo.ciclo).first()
    if not periodo:
        return None, None, _error("Periodo no encontrado", 404)
    return asignacion, periodo, None


@csrf_exempt
@requiere_token
def calificaciones(request, asignacion_id, periodo_id):
    asignacion, periodo, err = _asig_periodo(request, asignacion_id, periodo_id)
    if err:
        return err

    if request.method == "GET":
        from .prorrogas import vigente
        prorroga = vigente(request.user, asignacion, periodo)
        return JsonResponse({
            "ok": True,
            "materia": asignacion.materia.nombre,
            "grupo": str(asignacion.grupo),
            "periodo": periodo.nombre,
            "captura_abierta": periodo.captura_abierta or es_root(request.user) or bool(prorroga),
            "prorroga_vence": prorroga.vence.isoformat() if prorroga else None,
            "alumnos": lista_captura(asignacion, periodo, request.user),
        })

    if request.method == "POST":
        datos = _json(request)
        if datos is None or not isinstance(datos.get("calificaciones"), list):
            return _error("Formato inválido: se esperaba una lista 'calificaciones'")
        capturado_en = None
        if datos.get("capturado_en") is not None:
            # captura que el programa guardó sin internet: segundos desde 1970 (UTC)
            try:
                from datetime import datetime, timezone as tz
                capturado_en = datetime.fromtimestamp(float(datos["capturado_en"]), tz=tz.utc)
            except (TypeError, ValueError, OverflowError, OSError):
                return _error("Fecha de captura inválida")
        try:
            n, errores = guardar_calificaciones(request.user, asignacion, periodo, datos["calificaciones"],
                                                capturado_en=capturado_en)
        except ErrorCaptura as e:
            return _error(str(e), 403)
        return JsonResponse({"ok": True, "guardadas": n, "errores": errores})

    return _error("Método no permitido", 405)


# ---------------------------------------------------------------- Excel (versión 2 de la API)

@require_GET
@requiere_token
def excel_plantilla(request, periodo_id):
    from django.http import HttpResponse
    from . import excel
    periodo = Periodo.objects.filter(pk=periodo_id).first()
    if not periodo:
        return _error("Periodo no encontrado", 404)
    asignaciones = asignaciones_de(request.user).filter(grupo__ciclo=periodo.ciclo)
    if request.GET.get("asignacion"):
        asignaciones = asignaciones.filter(pk=entero(request.GET["asignacion"]))
    if not asignaciones:
        return _error("No tienes materias en ese periodo", 404)
    resp = HttpResponse(excel.plantilla(request.user, periodo, list(asignaciones)),
                        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="calificaciones_{periodo.id}.xlsx"'
    return resp


@csrf_exempt
@require_POST
@requiere_token
def excel_importar(request):
    """{"archivo": base64 del .xlsx, "aplicar": false} -> vista previa;  con "aplicar": true -> guarda."""
    import base64
    import binascii
    from . import excel
    datos = _json(request)
    if datos is None or not isinstance(datos.get("archivo"), str):
        return _error("Falta el archivo")
    try:
        contenido = base64.b64decode(datos["archivo"], validate=True)
    except (binascii.Error, ValueError):
        return _error("Archivo mal codificado")
    try:
        bloques = excel.leer(request.user, contenido)
    except excel.ErrorExcel as e:
        return _error(str(e), 422)
    vista = [{"hoja": b["hoja"], "materia": b["asignacion"].materia.nombre, "grupo": str(b["asignacion"].grupo),
              "periodo": b["periodo"].nombre, "resumen": b["resumen"], "por_guardar": b["por_guardar"],
              "captura_cerrada": b["captura_cerrada"],
              "avisos": [f"{r['matricula']} {r['nombre']}: {r['mensaje']}" for r in b["renglones"]
                         if r["estado"] in ("error", "bloqueada")]} for b in bloques]
    if not datos.get("aplicar"):
        return JsonResponse({"ok": True, "vista_previa": vista})
    total, errores = excel.aplicar(request.user, excel.para_sesion(bloques))
    return JsonResponse({"ok": True, "vista_previa": vista, "guardadas": total, "errores": errores})
