"""
Evaluación docente por los alumnos, anónima por diseño.

Se guardan dos cosas separadas que NO se pueden cruzar:
  1. ParticipacionEvaluacion: qué alumno ya evaluó qué materia (para que evalúe una sola vez y para
     medir la participación). No tiene respuestas.
  2. ResultadoEvaluacion: contadores por pregunta (cuántos marcaron 1, 2, 3, 4 o 5) de cada materia-docente.
     No existe ningún renglón con «la respuesta de un alumno»: cada envío solo suma a los contadores,
     y su comentario y la huella de su comprobante se insertan en una posición al azar.

El alumno recibe un comprobante (clave al azar). Con él puede demostrar que su evaluación se contó;
el sistema solo guarda su huella SHA-256, así que nadie puede usarlo para saber qué contestó.

El docente no ve nada. Los resultados los ve el personal con permiso, solo cuando la evaluación cerró y
solo en materias con un mínimo de respuestas (en un grupo de 2, el promedio delataría a cada alumno).
"""
import hashlib
import secrets
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Asignacion, EvaluacionDocente, ParticipacionEvaluacion, ResultadoEvaluacion

ESCALA = [
    (1, "Totalmente en desacuerdo"),
    (2, "En desacuerdo"),
    (3, "Ni de acuerdo ni en desacuerdo"),
    (4, "De acuerdo"),
    (5, "Totalmente de acuerdo"),
]

# Cuestionario base: dimensiones habituales en la evaluación docente universitaria
CUESTIONARIO = [
    {"id": "planeacion", "dimension": "Planeación",
     "texto": "Al inicio dio a conocer el programa, los propósitos y los criterios de evaluación."},
    {"id": "dominio", "dimension": "Dominio de la materia",
     "texto": "Domina los contenidos y los relaciona con la práctica profesional."},
    {"id": "claridad", "dimension": "Comunicación",
     "texto": "Explica con claridad y resuelve las dudas del grupo."},
    {"id": "estrategias", "dimension": "Estrategias didácticas",
     "texto": "Usa actividades y recursos variados que favorecen mi aprendizaje."},
    {"id": "participacion", "dimension": "Ambiente de aprendizaje",
     "texto": "Promueve la participación, el diálogo y el pensamiento crítico."},
    {"id": "evaluacion", "dimension": "Evaluación",
     "texto": "Evalúa conforme a los criterios acordados y de manera justa."},
    {"id": "retroalimentacion", "dimension": "Retroalimentación",
     "texto": "Entrega resultados a tiempo y con comentarios que me ayudan a mejorar."},
    {"id": "puntualidad", "dimension": "Responsabilidad",
     "texto": "Asiste, es puntual y aprovecha el tiempo de clase."},
    {"id": "trato", "dimension": "Trato",
     "texto": "Su trato es respetuoso e incluyente con todas y todos."},
    {"id": "general", "dimension": "Valoración general",
     "texto": "En general, recomendaría a este docente."},
]


class ErrorEvaluacion(Exception):
    pass


def huella(comprobante):
    return hashlib.sha256(comprobante.strip().upper().encode("utf-8")).hexdigest()


def evaluaciones_abiertas():
    ahora = timezone.now()
    return EvaluacionDocente.objects.filter(abre__lte=ahora, cierra__gte=ahora)


def materias_a_evaluar(alumno, evaluacion):
    """Materias del grupo del alumno en el ciclo de la evaluación, con si ya las evaluó."""
    if not alumno.grupo_id or alumno.grupo.ciclo_id != evaluacion.ciclo_id:
        return []
    hechas = set(ParticipacionEvaluacion.objects.filter(evaluacion=evaluacion, alumno=alumno)
                 .values_list("asignacion_id", flat=True))
    return [{"asignacion": a, "hecha": a.id in hechas}
            for a in Asignacion.objects.filter(grupo_id=alumno.grupo_id).select_related("materia", "maestro__usuario")]


def pendientes_de(alumno):
    """(evaluación abierta, cuántas materias le faltan) para el aviso del inicio del alumno."""
    for ev in evaluaciones_abiertas():
        faltan = sum(1 for m in materias_a_evaluar(alumno, ev) if not m["hecha"])
        if faltan:
            return ev, faltan
    return None, 0


def registrar(evaluacion, alumno, asignacion, respuestas, comentario=""):
    """Suma la evaluación a los contadores y marca la participación. Devuelve el comprobante (solo esta vez)."""
    if evaluacion.estado != "abierta":
        raise ErrorEvaluacion("La evaluación no está abierta.")
    if not alumno.activo:
        raise ErrorEvaluacion("Tu cuenta no está activa.")
    if not any(m["asignacion"].id == asignacion.id for m in materias_a_evaluar(alumno, evaluacion)):
        raise ErrorEvaluacion("Solo puedes evaluar a docentes de tu grupo.")
    valores = {}
    for p in evaluacion.preguntas:
        try:
            v = int(respuestas.get(p["id"], ""))
        except (TypeError, ValueError):
            raise ErrorEvaluacion("Contesta todas las preguntas.")
        if not 1 <= v <= 5:
            raise ErrorEvaluacion("Respuesta fuera de la escala.")
        valores[p["id"]] = v
    comentario = " ".join((comentario or "").split())[:800]
    comprobante = "-".join(secrets.token_hex(2).upper() for _ in range(3))  # ej. 4F2A-9C01-B7E3
    try:
        with transaction.atomic():
            ParticipacionEvaluacion.objects.create(evaluacion=evaluacion, alumno=alumno, asignacion=asignacion)
            res, _ = ResultadoEvaluacion.objects.select_for_update().get_or_create(
                evaluacion=evaluacion, asignacion=asignacion)
            for pid, v in valores.items():
                fila = res.conteos.get(pid) or [0, 0, 0, 0, 0]
                fila[v - 1] += 1
                res.conteos[pid] = fila
            res.respuestas += 1
            if comentario:
                res.comentarios.insert(secrets.randbelow(len(res.comentarios) + 1), comentario)
            res.huellas.insert(secrets.randbelow(len(res.huellas) + 1), huella(comprobante))
            res.save()
    except IntegrityError:
        raise ErrorEvaluacion("Ya evaluaste a este docente en esta materia.")
    return comprobante


def verificar_comprobante(evaluacion, comprobante):
    """¿Se contó la evaluación con este comprobante? Devuelve la materia, sin decir nada de lo que contestó."""
    h = huella(comprobante)
    for r in ResultadoEvaluacion.objects.filter(evaluacion=evaluacion).select_related("asignacion__materia",
                                                                                       "asignacion__grupo"):
        if h in r.huellas:
            return r.asignacion
    return None


# ---------------------------------------------------------------- resultados

def _promedio(conteo):
    n = sum(conteo)
    if not n:
        return None
    return Decimal(sum((i + 1) * c for i, c in enumerate(conteo)) / n).quantize(Decimal("0.01"))


def porcentaje(promedio):
    """Promedio de 1 a 5 expresado como porcentaje (5 = 100 %)."""
    return None if promedio is None else (promedio / 5 * 100).quantize(Decimal("0.1"))


def resumen(evaluacion, excluir_usuario=None):
    """Resultados por docente y por materia. Las materias con pocas respuestas se ocultan."""
    minimo = evaluacion.minimo_respuestas
    total_alumnos = {}
    esperadas = {}
    for a in Asignacion.objects.filter(grupo__ciclo=evaluacion.ciclo).select_related("materia", "grupo",
                                                                                     "maestro__usuario"):
        n = total_alumnos.setdefault(a.grupo_id, a.grupo.alumnos.filter(activo=True).count())
        esperadas[a.id] = (a, n)
    resultados = {r.asignacion_id: r for r in ResultadoEvaluacion.objects.filter(evaluacion=evaluacion)}
    docentes, incluidas = {}, set()
    for a_id, (a, n_esperadas) in esperadas.items():
        if excluir_usuario is not None and a.maestro.usuario_id == excluir_usuario.id:
            continue  # quien también es docente no ve su propia evaluación
        r = resultados.get(a_id)
        n = r.respuestas if r else 0
        visible = n >= minimo
        preguntas = []
        if visible:
            for p in evaluacion.preguntas:
                conteo = r.conteos.get(p["id"], [0] * 5)
                prom = _promedio(conteo)
                preguntas.append({**p, "conteo": conteo, "promedio": prom, "porcentaje": porcentaje(prom)})
        global_conteo = [0] * 5
        if visible:
            incluidas.add(a_id)
            for c in r.conteos.values():
                global_conteo = [x + y for x, y in zip(global_conteo, c)]
        prom = _promedio(global_conteo) if visible else None
        fila = {"asignacion": a, "respuestas": n, "esperadas": n_esperadas, "visible": visible,
                "participacion": round(100 * n / n_esperadas) if n_esperadas else 0,
                "promedio": prom, "porcentaje": porcentaje(prom), "preguntas": preguntas,
                "comentarios": list(r.comentarios) if (r and visible) else [], "conteo": global_conteo}
        d = docentes.setdefault(a.maestro_id, {"maestro": a.maestro, "materias": [], "conteo": [0] * 5,
                                               "respuestas": 0, "esperadas": 0, "por_pregunta": {}})
        d["materias"].append(fila)
        d["respuestas"] += n
        d["esperadas"] += n_esperadas
        if visible:
            d["conteo"] = [x + y for x, y in zip(d["conteo"], global_conteo)]
            for pid, c in r.conteos.items():
                d["por_pregunta"][pid] = [x + y for x, y in zip(d["por_pregunta"].get(pid, [0] * 5), c)]
    lista = []
    for d in docentes.values():
        d["promedio"] = _promedio(d["conteo"])
        d["porcentaje"] = porcentaje(d["promedio"])
        d["participacion"] = round(100 * d["respuestas"] / d["esperadas"]) if d["esperadas"] else 0
        d["preguntas"] = []
        for p in evaluacion.preguntas:
            prom = _promedio(d["por_pregunta"].get(p["id"], [0] * 5))
            d["preguntas"].append({**p, "promedio": prom, "porcentaje": porcentaje(prom)})
        d["comentarios"] = [(m["asignacion"], c) for m in d["materias"] for c in m["comentarios"]]
        d["materias"].sort(key=lambda m: (str(m["asignacion"].grupo), m["asignacion"].materia.nombre))
        lista.append(d)
    lista.sort(key=lambda d: (d["porcentaje"] is None, -(d["porcentaje"] or 0)))
    conteo_inst = [sum(d["conteo"][i] for d in lista) for i in range(5)]
    por_pregunta = []
    for p in evaluacion.preguntas:
        c = [0] * 5
        for a_id in incluidas:
            c = [x + y for x, y in zip(c, resultados[a_id].conteos.get(p["id"], [0] * 5))]
        prom = _promedio(c)
        por_pregunta.append({**p, "promedio": prom, "porcentaje": porcentaje(prom)})
    respondidas = sum(d["respuestas"] for d in lista)
    total = sum(d["esperadas"] for d in lista)
    return {"docentes": lista, "institucional": porcentaje(_promedio(conteo_inst)), "por_pregunta": por_pregunta,
            "respuestas": respondidas, "esperadas": total,
            "participacion": round(100 * respondidas / total) if total else 0}
