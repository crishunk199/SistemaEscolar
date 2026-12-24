"""Cambios a los datos de un alumno: qué se cambió, con el antes y el después, y aviso a su correo anterior."""
from django.db import transaction

from .flujo import FALLOS_SEGUIDOS_MAXIMOS, _correo, en_segundo_plano, enmascarar, registrar_evento

# La bitácora no se puede borrar: de estos datos solo se anota que cambiaron, no su contenido
RESERVADOS = ("curp", "tutor", "telefono_tutor")


def datos_alumno(alumno):
    """Foto de los datos que control escolar puede cambiar."""
    u = alumno.usuario
    return {"nombre": u.first_name, "apellidos": u.last_name, "correo": u.email,
            "grupo": f"{alumno.grupo} ({alumno.grupo.ciclo})" if alumno.grupo else "",
            "curp": alumno.curp, "tutor": alumno.tutor, "telefono_tutor": alumno.telefono_tutor}


def registrar_cambio_alumno(alumno, antes, actor):
    """Anota en la bitácora cada dato que cambió. Si cambió el correo, devuelve el aviso para el correo anterior
    (destinatario, asunto, texto), que se envía con avisar_cambios_de_correo; si no, None."""
    ahora = datos_alumno(alumno)
    cambios = {k: ("modificado" if k in RESERVADOS else {"antes": antes[k], "ahora": ahora[k]})
               for k in ahora if ahora[k] != antes[k]}
    if not cambios:
        return None
    registrar_evento(actor, "alumno_datos", f"alumno:{alumno.matricula}", cambios)
    if not antes["correo"] or "correo" not in cambios:
        return None
    nuevo = enmascarar(ahora["correo"]) if ahora["correo"] else "ninguno (se quitó)"
    return antes["correo"], "Cambió el correo de tu cuenta", (
        f"Hola {alumno.usuario.first_name}:\n\nControl escolar cambió el correo de tu cuenta "
        f"({alumno.matricula}). El nuevo es: {nuevo}\n\nDesde ahora los avisos y los códigos para confirmar tus "
        "calificaciones llegan ahí. Si tú no pediste este cambio, avisa de inmediato a la Dirección.\n")


def avisar_cambios_de_correo(avisos):
    """Escribe a los correos anteriores: ahí llegaban los códigos del enterado, y así el alumno se entera si
    alguien intenta usar su cuenta. Una sola tarea para todos: una importación puede cambiar cientos."""
    avisos = [a for a in avisos if a]
    if avisos:
        transaction.on_commit(lambda: en_segundo_plano(_enviar_varios, avisos))


def _enviar_varios(avisos):
    seguidos = 0
    for aviso in avisos:
        seguidos = 0 if _correo(*aviso) else seguidos + 1
        if seguidos >= FALLOS_SEGUIDOS_MAXIMOS:
            break
