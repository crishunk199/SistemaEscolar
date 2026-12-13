"""Lógica compartida entre la página web y la API del programa de escritorio."""
from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import Alumno, Asignacion, Calificacion, HistorialCalificacion, Periodo


class ErrorCaptura(Exception):
    pass


# ---------------------------------------------------------------- límite de intentos de acceso

_INICIO_FORMULA = ("=", "+", "-", "@", "\t", "\r")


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


def ip_real(request):
    """IP del cliente. Los encabezados de reenvío solo cuentan si la conexión viene de un proxy de confianza
    (cloudflared o Nginx en la misma máquina); si no, cualquiera podría inventarlos."""
    from django.conf import settings
    if request is None:
        return None
    remota = request.META.get("REMOTE_ADDR", "")
    if remota in getattr(settings, "PROXIES_CONFIABLES", []):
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


def lista_captura(asignacion, periodo):
    """Alumnos del grupo con su calificación actual en ese periodo."""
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
            "bloqueada": bool(c and c.estado in Calificacion.BLOQUEADAS),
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


def guardar_calificaciones(user, asignacion, periodo, renglones):
    """
    renglones: lista de dicts {alumno_id, valor, faltas?, observaciones?}.
    Un valor vacío borra la calificación. Devuelve (guardadas, errores).
    """
    if asignacion not in asignaciones_de(user):
        raise ErrorCaptura("No tienes permiso para capturar en esta materia y grupo")
    if periodo.ciclo_id != asignacion.grupo.ciclo_id:
        raise ErrorCaptura("El periodo no corresponde al ciclo del grupo")
    from .roles import es_root
    if not periodo.captura_abierta and not es_root(user):
        raise ErrorCaptura(f"La captura del {periodo.nombre} está cerrada")

    bloqueadas = dict(
        Calificacion.objects.filter(asignacion=asignacion, periodo=periodo, estado__in=Calificacion.BLOQUEADAS)
        .values_list("alumno_id", "estado")
    )
    ids_validos = set(
        Alumno.objects.filter(grupo=asignacion.grupo, activo=True).values_list("id", flat=True)
    )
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
                # Publicada o posterior: el programa reenvía la fila tal cual; solo es error si intentan cambiarla
                actual = Calificacion.objects.get(alumno_id=alumno_id, asignacion=asignacion, periodo=periodo)
                try:
                    cambio_valor = valor == "" or _a_decimal(valor) != actual.valor
                    cambio_faltas = int(r.get("faltas") or 0) != actual.faltas
                except (ErrorCaptura, ValueError):
                    cambio_valor, cambio_faltas = True, False
                if cambio_valor or cambio_faltas:
                    errores.append({"alumno_id": alumno_id, "error": (
                        "Ya está publicada; solo puede cambiarse respondiendo una solicitud de revisión "
                        "o con una rectificación de control escolar")})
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


def boleta(alumno, solo_publicadas=True):
    """Tabla materia × periodo con promedios, para el portal y la boleta impresa."""
    grupo = alumno.grupo
    if not grupo:
        return {"periodos": [], "materias": [], "promedio_general": None}
    periodos = list(Periodo.objects.filter(ciclo=grupo.ciclo))
    if solo_publicadas:
        periodos = [p for p in periodos if p.publicado]
    qs = Calificacion.objects.filter(alumno=alumno, periodo__in=periodos)
    if solo_publicadas:
        qs = qs.exclude(estado=Calificacion.CAPTURADA)  # lo capturado después de publicar espera nueva publicación
    califs = {(c.asignacion_id, c.periodo_id): c for c in qs}
    materias, promedios = [], []
    for asig in Asignacion.objects.filter(grupo=grupo).select_related("materia", "maestro__usuario"):
        celdas, valores, faltas = [], [], 0
        for p in periodos:
            c = califs.get((asig.id, p.id))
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
