"""Lógica compartida entre la página web y la API del programa de escritorio."""
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from .models import Alumno, Asignacion, Calificacion, HistorialCalificacion, Periodo


class ErrorCaptura(Exception):
    pass


# ---------------------------------------------------------------- límite de intentos de acceso

_INICIO_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def entero(valor):
    """Número de un parámetro de la URL o formulario; None si viene vacío o no es número (evita errores 500)."""
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return None


def celda_csv(valor):
    """Evita la inyección de fórmulas en Excel: un texto que empieza con = + - @ se guarda como texto."""
    texto = "" if valor is None else str(valor)
    if texto.startswith(_INICIO_FORMULA) and not texto.replace(".", "", 1).lstrip("-+").isdigit():
        return "'" + texto
    return texto


class EscritorCSV:
    """csv.writer que limpia cada celda con celda_csv."""
    def __init__(self, destino):
        import csv
        self._w = csv.writer(destino)

    def writerow(self, fila):
        self._w.writerow([celda_csv(c) for c in fila])

    def writerows(self, filas):
        for f in filas:
            self.writerow(f)


def es_proxy_confiable(ip, confiables):
    """True si la IP es un proxy de confianza. Acepta IP sueltas ("127.0.0.1") y rangos ("172.16.0.0/12")."""
    import ipaddress
    try:
        direccion = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for entrada in confiables:
        try:
            if direccion in ipaddress.ip_network(entrada, strict=False):
                return True
        except ValueError:
            continue
    return False


def ip_real(request):
    """IP del cliente. Los encabezados de reenvío solo cuentan si la conexión viene de un proxy de confianza
    (cloudflared o Nginx en la misma máquina); si no, cualquiera podría inventarlos."""
    from django.conf import settings
    if request is None:
        return None
    remota = request.META.get("REMOTE_ADDR", "")
    if es_proxy_confiable(remota, getattr(settings, "PROXIES_CONFIABLES", [])):
        reenviada = request.META.get("HTTP_CF_CONNECTING_IP") or request.META.get("HTTP_X_FORWARDED_FOR", "")
        reenviada = reenviada.split(",")[0].strip()
        if reenviada:
            return reenviada[:45]
    return remota or None


def _ip(request):
    return ip_real(request) or "?"


def _claves_intento(request, usuario):
    return [f"intentos:u:{(usuario or '').lower()[:60]}", f"intentos:ip:{_ip(request)}"]


def acceso_bloqueado(request, usuario):
    """True si el usuario (o la IP) ya rebasó los intentos fallidos permitidos."""
    from django.conf import settings
    from django.core.cache import cache
    cu, cip = _claves_intento(request, usuario)
    return (cache.get(cu, 0) >= settings.INTENTOS_MAXIMOS
            or cache.get(cip, 0) >= settings.INTENTOS_MAXIMOS * 6)


def registrar_fallo(request, usuario):
    from django.conf import settings
    from django.core.cache import cache
    for clave in _claves_intento(request, usuario):
        cache.set(clave, cache.get(clave, 0) + 1, settings.MINUTOS_BLOQUEO * 60)


def limpiar_fallos(request, usuario):
    from django.core.cache import cache
    cache.delete(_claves_intento(request, usuario)[0])


def es_admin(user):
    """Personal administrativo con algún rol (o el administrador general)."""
    from .roles import es_personal
    return es_personal(user)


def asignaciones_de(user):
    """Asignaciones que el usuario puede capturar: las suyas. El administrador general, todas (emergencias)."""
    from .roles import es_root
    qs = Asignacion.objects.select_related("materia", "grupo", "grupo__ciclo", "maestro__usuario")
    if es_root(user):
        return qs.filter(grupo__ciclo__activo=True)
    if hasattr(user, "maestro"):
        return qs.filter(maestro=user.maestro, grupo__ciclo__activo=True)
    return qs.none()


def lista_captura(asignacion, periodo, user=None):
    """Alumnos del grupo con su calificación actual en ese periodo.
    Con una prórroga vigente del docente, las publicadas (no definitivas ni en revisión) se pueden corregir."""
    from .prorrogas import CORREGIBLES, vigente
    prorroga = vigente(user, asignacion, periodo) if user is not None else None
    existentes = {
        c.alumno_id: c
        for c in Calificacion.objects.filter(asignacion=asignacion, periodo=periodo)
    }
    filas = []
    for a in Alumno.objects.filter(grupo=asignacion.grupo, activo=True).select_related("usuario"):
        c = existentes.get(a.id)
        filas.append({
            "alumno_id": a.id,
            "matricula": a.matricula,
            "nombre": a.nombre_completo,
            "valor": str(c.valor) if c else "",
            "faltas": c.faltas if c else 0,
            "observaciones": c.observaciones if c else "",
            "estado": c.estado if c else "",
            "estado_texto": c.get_estado_display() if c else "Sin capturar",
            "bloqueada": bool(c and c.estado in Calificacion.BLOQUEADAS
                              and not (prorroga and c.estado in CORREGIBLES)),
            "corregible": bool(prorroga and c and c.estado in CORREGIBLES),
        })
    return filas


def _a_decimal(valor):
    try:
        d = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        raise ErrorCaptura(f"'{valor}' no es un número válido")
    if d < 5 or d > 10:
        raise ErrorCaptura(f"{d} está fuera del rango 5 a 10")
    return d.quantize(Decimal("0.1"))


def guardar_calificaciones(user, asignacion, periodo, renglones, capturado_en=None):
    """
    renglones: lista de dicts {alumno_id, valor, faltas?, observaciones?}.
    Un valor vacío borra la calificación. Devuelve (guardadas, errores).

    capturado_en: cuándo se hizo la captura, si llega tarde (el programa de maestros la guardó sin internet).
    Si la calificación cambió en el sistema DESPUÉS de esa hora, no se sobrescribe con el valor viejo:
    se devuelve como error para que el docente decida.
    """
    if asignacion not in asignaciones_de(user):
        raise ErrorCaptura("No tienes permiso para capturar en esta materia y grupo")
    if periodo.ciclo_id != asignacion.grupo.ciclo_id:
        raise ErrorCaptura("El periodo no corresponde al ciclo del grupo")
    from . import prorrogas
    from .roles import es_root
    prorroga = prorrogas.vigente(user, asignacion, periodo)
    if not periodo.captura_abierta and not es_root(user) and not prorroga:
        raise ErrorCaptura(f"La captura del {periodo.nombre} está cerrada. Si necesitas capturar o corregir, "
                           "pide una prórroga a control escolar.")

    bloqueadas = dict(
        Calificacion.objects.filter(asignacion=asignacion, periodo=periodo, estado__in=Calificacion.BLOQUEADAS)
        .values_list("alumno_id", "estado")
    )
    ids_validos = set(
        Alumno.objects.filter(grupo=asignacion.grupo, activo=True).values_list("id", flat=True)
    )
    cambios_posteriores = {}
    if capturado_en is not None:
        from django.db.models import Max
        cambios_posteriores = {
            fila["calificacion__alumno_id"]: fila["ultimo"]
            for fila in HistorialCalificacion.objects.filter(
                calificacion__asignacion=asignacion, calificacion__periodo=periodo)
            .values("calificacion__alumno_id").annotate(ultimo=Max("creado"))
            if fila["ultimo"] > capturado_en
        }
    guardadas, errores = 0, []
    with transaction.atomic():
        for r in renglones:
            try:
                alumno_id = int(r.get("alumno_id"))
            except (TypeError, ValueError):
                errores.append({"alumno_id": r.get("alumno_id"), "error": "Alumno inválido"})
                continue
            if alumno_id not in ids_validos:
                errores.append({"alumno_id": alumno_id, "error": "El alumno no pertenece al grupo"})
                continue
            valor = str(r.get("valor", "")).strip()
            if alumno_id in bloqueadas:
                # Publicada o posterior: el programa reenvía la fila tal cual; solo cuenta si intentan cambiarla
                actual = Calificacion.objects.select_for_update().select_related("periodo", "asignacion__materia",
                                                                                  "alumno__usuario").get(
                    alumno_id=alumno_id, asignacion=asignacion, periodo=periodo)
                try:
                    cambio_valor = valor == "" or _a_decimal(valor) != actual.valor
                    cambio_faltas = int(r.get("faltas") or 0) != actual.faltas
                except (ErrorCaptura, ValueError):
                    cambio_valor, cambio_faltas = True, False
                if not (cambio_valor or cambio_faltas):
                    continue
                if prorroga and actual.estado in prorrogas.CORREGIBLES:
                    try:
                        if valor == "":
                            raise ErrorCaptura("Una calificación publicada no se puede borrar, solo corregir")
                        d = _a_decimal(valor)
                        faltas = int(r.get("faltas") or 0)
                        if not 0 <= faltas <= 999:
                            raise ErrorCaptura("Las faltas deben estar entre 0 y 999")
                    except (ErrorCaptura, ValueError) as e:
                        errores.append({"alumno_id": alumno_id, "error": str(e)})
                        continue
                    prorrogas.corregir(actual, user, d, faltas, prorroga)
                    guardadas += 1
                    continue
                if actual.estado == Calificacion.DEFINITIVA:
                    msg = "El acta ya está cerrada: el cambio es una rectificación de control escolar"
                elif actual.estado in (Calificacion.EN_REVISION, Calificacion.ESCALADA):
                    msg = "El alumno pidió revisión: cámbiala respondiendo su solicitud"
                else:
                    msg = "Ya está publicada: para corregirla pide una prórroga a control escolar"
                errores.append({"alumno_id": alumno_id, "error": msg})
                continue
            if alumno_id in cambios_posteriores:
                actual = Calificacion.objects.filter(alumno_id=alumno_id, asignacion=asignacion, periodo=periodo).first()
                try:
                    igual = (actual is not None and valor != "" and _a_decimal(valor) == actual.valor
                             and int(r.get("faltas") or 0) == actual.faltas)
                except (ErrorCaptura, ValueError):
                    igual = False
                if not igual:
                    hora = timezone.localtime(cambios_posteriores[alumno_id]).strftime("%d/%m %H:%M")
                    ahora_vale = f"vale {actual.valor}" if actual else "se borró"
                    errores.append({"alumno_id": alumno_id, "conflicto": True, "error":
                                    f"Se cambió en el sistema el {hora}, después de esta captura sin internet "
                                    f"(ahora {ahora_vale}). No se sobrescribió: revísala y captúrala de nuevo si hace falta."})
                continue
            if valor == "":
                # solo llega aquí si nunca se publicó; su historial de captura se borra con ella
                borrar = Calificacion.objects.filter(alumno_id=alumno_id, asignacion=asignacion, periodo=periodo)
                HistorialCalificacion.objects.filter(calificacion__in=borrar).delete()
                borrar.delete()
                continue
            try:
                d = _a_decimal(valor)
                faltas = int(r.get("faltas") or 0)
                if faltas < 0 or faltas > 999:
                    raise ErrorCaptura("Las faltas deben estar entre 0 y 999")
            except (ErrorCaptura, ValueError) as e:
                errores.append({"alumno_id": alumno_id, "error": str(e)})
                continue
            cal, creada = Calificacion.objects.update_or_create(
                alumno_id=alumno_id, asignacion=asignacion, periodo=periodo,
                defaults={
                    "valor": d,
                    "faltas": faltas,
                    "observaciones": str(r.get("observaciones", ""))[:250],
                    "capturada_por": user,
                },
            )
            ultimo = cal.historial.order_by("-id").first()
            if creada or not ultimo or ultimo.valor != cal.valor or ultimo.faltas != cal.faltas:
                from .flujo import guardar_historial
                guardar_historial(cal, user, "Captura")
            guardadas += 1
    return guardadas, errores


def _periodos_boleta(grupo, solo_publicadas):
    periodos = list(Periodo.objects.filter(ciclo=grupo.ciclo))
    return [p for p in periodos if p.publicado] if solo_publicadas else periodos


def _calificaciones_boleta(solo_publicadas, periodos, **filtro):
    qs = Calificacion.objects.filter(periodo__in=periodos, **filtro).select_related(
        "asignacion__materia", "asignacion__maestro__usuario")
    if solo_publicadas:
        qs = qs.exclude(estado=Calificacion.CAPTURADA)  # lo capturado después de publicar espera nueva publicación
    return qs


def _armar_boleta(periodos, asignaciones, califs):
    """asignaciones: las del grupo actual. califs: calificaciones de UN alumno en el ciclo, también las de
    otro grupo si lo cambiaron: la misma materia queda en un solo renglón y, si un periodo está calificado
    en los dos grupos, cuenta la del actual."""
    actuales = {a.id for a in asignaciones}
    renglones = {a.materia_id: a for a in asignaciones}
    por_celda = {}
    for c in sorted(califs, key=lambda c: (c.asignacion_id in actuales, c.asignacion_id)):
        renglones.setdefault(c.asignacion.materia_id, c.asignacion)
        por_celda[(c.asignacion.materia_id, c.periodo_id)] = c
    materias, promedios = [], []
    for asig in sorted(renglones.values(), key=lambda a: (a.id not in actuales, a.materia.nombre)):
        celdas, valores, faltas = [], [], 0
        for p in periodos:
            c = por_celda.get((asig.materia_id, p.id))
            celdas.append(c)
            if c:
                valores.append(c.valor)
                faltas += c.faltas
        prom = (sum(valores) / len(valores)).quantize(Decimal("0.1")) if valores else None
        if prom is not None:
            promedios.append(prom)
        materias.append({
            "materia": asig.materia.nombre,
            "maestro": str(asig.maestro),
            "celdas": celdas,
            "promedio": prom,
            "faltas": faltas,
        })
    general = (sum(promedios) / len(promedios)).quantize(Decimal("0.1")) if promedios else None
    return {"periodos": periodos, "materias": materias, "promedio_general": general}


def _asignaciones_boleta(grupo):
    return list(Asignacion.objects.filter(grupo=grupo).select_related("materia", "maestro__usuario"))


def boleta(alumno, solo_publicadas=True):
    """Tabla materia × periodo con promedios, para el portal y la boleta impresa."""
    grupo = alumno.grupo
    if not grupo:
        return {"periodos": [], "materias": [], "promedio_general": None}
    periodos = _periodos_boleta(grupo, solo_publicadas)
    califs = _calificaciones_boleta(solo_publicadas, periodos, alumno=alumno)
    return _armar_boleta(periodos, _asignaciones_boleta(grupo), califs)


def boletas_de_grupo(grupo, alumnos, solo_publicadas=True):
    """Las boletas de todo un grupo con 3 consultas en total (antes eran 3 por alumno)."""
    periodos = _periodos_boleta(grupo, solo_publicadas)
    asignaciones = _asignaciones_boleta(grupo)
    por_alumno = {}
    for c in _calificaciones_boleta(solo_publicadas, periodos, alumno__in=alumnos):
        por_alumno.setdefault(c.alumno_id, []).append(c)
    return [(a, _armar_boleta(periodos, asignaciones, por_alumno.get(a.id, []))) for a in alumnos]
