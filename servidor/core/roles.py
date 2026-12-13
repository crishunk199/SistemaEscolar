"""
Roles del personal y qué puede hacer cada uno (control de acceso basado en roles, RBAC).

Tomado de cómo lo resuelven los sistemas escolares libres (openSIS, Gibbon, OpenEduCat): el permiso
se da al ROL, no a la persona, y cada rol solo ve los módulos de su área. Una persona puede tener
varios roles (por ejemplo, una docente que además es coordinadora).

    Administrador general (superusuario)  -> todo, incluido dar de alta personal y asignar roles
    Dirección                            -> consulta todo, indicadores, bitácora y avisos
    Control escolar (servicios escolares)-> alumnos, publicación, enterados presenciales, actas,
                                            rectificaciones, trámites, calendario y contraseñas
    Coordinación académica               -> docentes, asignación de materias, horario de clases,
                                            tutorías, revisiones escaladas y evaluación docente
    Recursos materiales                  -> aulas y espacios, mobiliario y equipo
"""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

DIRECCION = "direccion"
CONTROL_ESCOLAR = "control_escolar"
COORDINACION = "coordinacion"
RECURSOS = "recursos_materiales"

ROLES = [
    (DIRECCION, "Dirección"),
    (CONTROL_ESCOLAR, "Control escolar"),
    (COORDINACION, "Coordinación académica"),
    (RECURSOS, "Recursos materiales"),
]
DESCRIPCION = {
    DIRECCION: "Consulta indicadores, seguimiento, bitácora y resultados de la evaluación docente; publica avisos.",
    CONTROL_ESCOLAR: "Alumnos, prórrogas, publicación de calificaciones, actas, trámites, calendario y contraseñas.",
    COORDINACION: "Docentes, materias, horario de clases, tutorías, revisiones escaladas y evaluación docente.",
    RECURSOS: "Aulas y espacios, mobiliario y equipo (inventario, resguardos, bajas).",
}

# capacidad -> roles que la tienen (el administrador general las tiene todas)
CAPACIDADES = {
    "ver_panel": {DIRECCION, CONTROL_ESCOLAR, COORDINACION, RECURSOS},
    "ver_reportes": {DIRECCION, CONTROL_ESCOLAR, COORDINACION},
    "ver_horarios": {DIRECCION, CONTROL_ESCOLAR, COORDINACION, RECURSOS},
    "ver_seguimiento": {DIRECCION, CONTROL_ESCOLAR, COORDINACION},
    "imprimir_boletas": {DIRECCION, CONTROL_ESCOLAR},
    "publicar_avisos": {DIRECCION, CONTROL_ESCOLAR, COORDINACION},
    "ver_bitacora": {DIRECCION},
    # control escolar
    "gestionar_alumnos": {CONTROL_ESCOLAR},
    "gestionar_periodos": {CONTROL_ESCOLAR},
    "publicar_calificaciones": {CONTROL_ESCOLAR},
    "registrar_presencial": {CONTROL_ESCOLAR},
    "cerrar_actas": {CONTROL_ESCOLAR},
    "rectificar": {CONTROL_ESCOLAR},
    "atender_tramites": {CONTROL_ESCOLAR},
    "gestionar_calendario": {CONTROL_ESCOLAR},
    "restablecer_contrasenas": {CONTROL_ESCOLAR},
    "resolver_prorrogas": {CONTROL_ESCOLAR},
    # coordinación
    "gestionar_maestros": {COORDINACION},
    "gestionar_asignaciones": {COORDINACION},
    "resolver_escaladas": {COORDINACION},
    "supervisar_citas": {COORDINACION},
    "gestionar_evaluacion": {COORDINACION},
    "gestionar_horarios": {COORDINACION, CONTROL_ESCOLAR},
    "gestionar_tutorias": {COORDINACION},
    # recursos materiales
    "gestionar_aulas": {RECURSOS, COORDINACION},
    "gestionar_inventario": {RECURSOS},
    "ver_inventario": {RECURSOS, DIRECCION},
    # resultados de la evaluación docente: nunca los ve el docente evaluado
    "ver_evaluacion": {DIRECCION, COORDINACION},
    # solo el administrador general
    "gestionar_personal": set(),
    "configurar_sistema": set(),
}


def roles_de(user):
    """Claves de los roles del usuario (se guardan en el objeto para no repetir la consulta)."""
    if not getattr(user, "is_authenticated", False):
        return frozenset()
    if not hasattr(user, "_roles_cache"):
        user._roles_cache = frozenset(user.roles_personal.values_list("rol", flat=True))
    return user._roles_cache


def es_root(user):
    return getattr(user, "is_authenticated", False) and user.is_superuser and user.is_active


def puede(user, capacidad):
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    if user.is_superuser:
        return True
    return bool(CAPACIDADES.get(capacidad, set()) & roles_de(user))


def es_personal(user):
    """Cualquier persona con un rol administrativo (o el administrador general)."""
    return es_root(user) or bool(roles_de(user))


def capacidades_de(user):
    return {c: True for c in CAPACIDADES if puede(user, c)}


def nombres_roles(user):
    if es_root(user):
        return ["Administrador general"]
    etiquetas = dict(ROLES)
    return [etiquetas[r] for r in sorted(roles_de(user)) if r in etiquetas]


def requiere(*capacidades):
    """Decorador de vista: exige sesión y al menos una de las capacidades."""
    def decorador(vista):
        @wraps(vista)
        @login_required
        def envoltura(request, *args, **kwargs):
            if not any(puede(request.user, c) for c in capacidades):
                raise PermissionDenied
            return vista(request, *args, **kwargs)
        return envoltura
    return decorador
