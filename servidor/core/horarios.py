"""Horario de clases: cada materia de un grupo tiene sesiones semanales (día, hora, aula).
Al guardar se revisan los empalmes del grupo, del docente y del aula."""
from datetime import time

from .models import ClaseHorario

DIAS = ClaseHorario.DIAS


class ErrorHorario(Exception):
    pass


def _se_empalman(qs, dia, inicio, fin):
    return qs.filter(dia=dia, inicio__lt=fin, fin__gt=inicio)


def empalmes(asignacion, aula, dia, inicio, fin, excluir_id=None):
    """Lista de textos con cada choque encontrado (vacía si no hay)."""
    ciclo = asignacion.grupo.ciclo_id
    base = ClaseHorario.objects.filter(asignacion__grupo__ciclo_id=ciclo).select_related(
        "asignacion__materia", "asignacion__grupo", "asignacion__maestro__usuario", "aula")
    if excluir_id:
        base = base.exclude(pk=excluir_id)
    choques = []
    for c in _se_empalman(base.filter(asignacion__grupo=asignacion.grupo), dia, inicio, fin):
        choques.append(f"El grupo {c.asignacion.grupo} ya tiene {c.asignacion.materia} de {c.inicio:%H:%M} a {c.fin:%H:%M}")
    for c in _se_empalman(base.filter(asignacion__maestro=asignacion.maestro), dia, inicio, fin):
        if c.asignacion.grupo_id != asignacion.grupo_id:
            choques.append(f"{asignacion.maestro} ya da {c.asignacion.materia} al {c.asignacion.grupo} "
                           f"de {c.inicio:%H:%M} a {c.fin:%H:%M}")
    if aula is not None:
        for c in _se_empalman(base.filter(aula=aula), dia, inicio, fin):
            if c.asignacion.grupo_id != asignacion.grupo_id:
                choques.append(f"{aula} está ocupada por {c.asignacion.grupo} ({c.asignacion.materia}) "
                               f"de {c.inicio:%H:%M} a {c.fin:%H:%M}")
    return choques


def agregar(asignacion, aula, dia, inicio, fin):
    if dia not in dict(DIAS):
        raise ErrorHorario("Día inválido.")
    if not inicio or not fin or fin <= inicio:
        raise ErrorHorario("La hora de fin debe ser después de la de inicio.")
    if inicio < time(6, 0) or fin > time(23, 0):
        raise ErrorHorario("Revisa las horas (entre 6:00 y 23:00).")
    if aula is not None and not aula.activo:
        raise ErrorHorario("Esa aula no está disponible.")
    choques = empalmes(asignacion, aula, dia, inicio, fin)
    if choques:
        raise ErrorHorario("No se puede: " + "; ".join(choques) + ".")
    return ClaseHorario.objects.create(asignacion=asignacion, aula=aula, dia=dia, inicio=inicio, fin=fin)


def tabla(clases):
    """Arma la cuadrícula semanal: filas por franja horaria y una columna por día con clases."""
    clases = list(clases)
    if not clases:
        return None
    for c in clases:
        c.color = c.asignacion.materia_id % 8  # mismo color para la misma materia en todas las vistas
    dias = sorted({c.dia for c in clases} | {0, 1, 2, 3, 4})
    franjas = sorted({(c.inicio, c.fin) for c in clases})
    filas = []
    for inicio, fin in franjas:
        celdas = [[c for c in clases if c.dia == d and c.inicio == inicio and c.fin == fin] for d in dias]
        filas.append({"inicio": inicio, "fin": fin, "celdas": celdas})
    return {"dias": [(d, dict(DIAS)[d]) for d in dias], "filas": filas,
            "horas": round(sum((c.fin.hour * 60 + c.fin.minute - c.inicio.hour * 60 - c.inicio.minute)
                               for c in clases) / 60, 1)}


def de_hoy(clases, hoy):
    dia = hoy.weekday()
    hoy_lista = sorted((c for c in clases if c.dia == dia), key=lambda c: c.inicio)
    for c in hoy_lista:
        c.color = c.asignacion.materia_id % 8
    return hoy_lista
