from django.contrib import admin

from .models import (
    Alumno, Asignacion, Aviso, Calificacion, CicloEscolar, Grupo, Maestro, Materia, Periodo, TokenAPI,
)

admin.site.site_header = "Sistema Escolar – Administración"
admin.site.site_title = "Sistema Escolar"
admin.site.index_title = "Configuración técnica (solo administrador general)"
# El panel técnico de Django es solo para el administrador general; el personal usa el Panel por roles
admin.site.has_permission = lambda request: request.user.is_active and request.user.is_superuser


class PeriodoInline(admin.TabularInline):
    model = Periodo
    extra = 0


@admin.register(CicloEscolar)
class CicloAdmin(admin.ModelAdmin):
    list_display = ["nombre", "activo"]
    inlines = [PeriodoInline]


@admin.register(Periodo)
class PeriodoAdmin(admin.ModelAdmin):
    list_display = ["nombre", "ciclo", "orden", "captura_abierta", "publicado", "dias_enterado", "permite_enterado_tacito"]
    list_editable = ["captura_abierta", "publicado"]
    list_filter = ["ciclo"]


@admin.register(Grupo)
class GrupoAdmin(admin.ModelAdmin):
    list_display = ["__str__", "ciclo", "turno", "total_alumnos"]
    list_filter = ["ciclo", "grado", "turno"]

    @admin.display(description="Alumnos")
    def total_alumnos(self, obj):
        return obj.alumnos.filter(activo=True).count()


@admin.register(Materia)
class MateriaAdmin(admin.ModelAdmin):
    list_display = ["nombre", "clave"]
    search_fields = ["nombre", "clave"]


@admin.register(Maestro)
class MaestroAdmin(admin.ModelAdmin):
    list_display = ["__str__", "usuario", "telefono"]
    search_fields = ["usuario__first_name", "usuario__last_name", "usuario__username"]
    autocomplete_fields = ["usuario"]


@admin.register(Alumno)
class AlumnoAdmin(admin.ModelAdmin):
    list_display = ["matricula", "nombre_completo", "grupo", "tutor", "activo"]
    list_filter = ["grupo", "activo"]
    search_fields = ["matricula", "curp", "usuario__first_name", "usuario__last_name"]
    autocomplete_fields = ["usuario"]


@admin.register(Asignacion)
class AsignacionAdmin(admin.ModelAdmin):
    list_display = ["materia", "grupo", "maestro"]
    list_filter = ["grupo", "maestro"]


@admin.register(Calificacion)
class CalificacionAdmin(admin.ModelAdmin):
    list_display = ["alumno", "materia", "periodo", "valor", "version", "estado", "capturada_por", "actualizada"]
    list_filter = ["estado", "periodo", "asignacion__grupo", "asignacion__materia"]
    search_fields = ["alumno__matricula", "alumno__usuario__last_name"]
    # Sin esto cada renglón hace 4 consultas más (alumno, materia, periodo, quién capturó): 428 por página
    list_select_related = ["alumno__usuario", "asignacion__materia", "periodo__ciclo", "capturada_por"]

    # Los cambios pasan por el flujo (revisión / rectificación) para que quede evidencia
    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Materia")
    def materia(self, obj):
        return obj.asignacion.materia


@admin.register(Aviso)
class AvisoAdmin(admin.ModelAdmin):
    list_display = ["titulo", "grupo", "visible", "publicado"]
    list_editable = ["visible"]


@admin.register(TokenAPI)
class TokenAdmin(admin.ModelAdmin):
    list_display = ["usuario", "equipo", "creado", "ultimo_uso"]
    readonly_fields = ["llave", "creado", "ultimo_uso"]


# ---------------------------------------------------------------- flujo de enterado (solo lectura: la evidencia no se edita)
from .models import Acta, AcuseCalificacion, BitacoraEvento, DiaInhabil, HistorialCalificacion, SolicitudRevision  # noqa: E402


class SoloLectura(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AcuseCalificacion)
class AcuseAdmin(SoloLectura):
    list_display = ["creado", "calificacion", "tipo", "version", "metodo_auth", "ip"]
    list_filter = ["tipo", "calificacion__periodo"]
    search_fields = ["calificacion__alumno__matricula", "hash_contenido"]


@admin.register(HistorialCalificacion)
class HistorialAdmin(SoloLectura):
    list_display = ["creado", "calificacion", "version", "valor", "estado", "usuario", "motivo"]
    search_fields = ["calificacion__alumno__matricula"]


@admin.register(BitacoraEvento)
class BitacoraAdmin(SoloLectura):
    list_display = ["creado", "accion", "objeto", "actor"]
    list_filter = ["accion"]
    search_fields = ["objeto", "hash_actual"]


@admin.register(Acta)
class ActaAdmin(SoloLectura):
    list_display = ["asignacion", "periodo", "cerrada_en", "cerrada_por", "folio"]


@admin.register(SolicitudRevision)
class SolicitudAdmin(admin.ModelAdmin):
    list_display = ["creada", "calificacion", "estado", "vence_respuesta", "respondida_por"]
    list_filter = ["estado"]
    readonly_fields = [f.name for f in SolicitudRevision._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DiaInhabil)
class DiaInhabilAdmin(admin.ModelAdmin):
    list_display = ["fecha", "motivo"]


# ---------------------------------------------------------------- roles, citas y trámites
from .models import Cita, HorarioAtencion, RolPersonal, Tramite  # noqa: E402


@admin.register(RolPersonal)
class RolPersonalAdmin(admin.ModelAdmin):
    list_display = ["usuario", "rol", "asignado_por", "creado"]
    list_filter = ["rol"]
    autocomplete_fields = ["usuario"]


@admin.register(HorarioAtencion)
class HorarioAdmin(admin.ModelAdmin):
    list_display = ["maestro", "dia", "inicio", "fin", "minutos", "lugar", "activo"]
    list_filter = ["dia", "activo"]


@admin.register(Cita)
class CitaAdmin(admin.ModelAdmin):
    list_display = ["inicio", "maestro", "alumno", "tipo", "estado"]
    list_filter = ["estado", "tipo"]
    search_fields = ["alumno__matricula", "maestro__usuario__last_name"]


@admin.register(Tramite)
class TramiteAdmin(admin.ModelAdmin):
    list_display = ["folio", "alumno", "tipo", "estado", "creado"]
    list_filter = ["estado", "tipo"]
    search_fields = ["folio", "alumno__matricula"]


from .models import EvaluacionDocente  # noqa: E402


@admin.register(EvaluacionDocente)
class EvaluacionAdmin(admin.ModelAdmin):
    # Solo la campaña. Participaciones y contadores no se exponen aquí: se consultan en el Panel, que oculta
    # las materias con pocas respuestas.
    list_display = ["nombre", "ciclo", "abre", "cierra", "minimo_respuestas"]
    exclude = ["preguntas"]
