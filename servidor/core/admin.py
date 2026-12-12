from django.contrib import admin

from .models import (
    Alumno, Asignacion, Aviso, Calificacion, CicloEscolar, Grupo, Maestro, Materia, Periodo, TokenAPI,
)

admin.site.site_header = "Sistema Escolar – Administración"
admin.site.site_title = "Sistema Escolar"
admin.site.index_title = "Control escolar"


class PeriodoInline(admin.TabularInline):
    model = Periodo
    extra = 0


@admin.register(CicloEscolar)
class CicloAdmin(admin.ModelAdmin):
    list_display = ["nombre", "activo"]
    inlines = [PeriodoInline]


@admin.register(Periodo)
class PeriodoAdmin(admin.ModelAdmin):
    list_display = ["nombre", "ciclo", "orden", "captura_abierta", "publicado"]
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
    list_display = ["alumno", "materia", "periodo", "valor", "faltas", "capturada_por", "actualizada"]
    list_filter = ["periodo", "asignacion__grupo", "asignacion__materia"]
    search_fields = ["alumno__matricula", "alumno__usuario__last_name"]
    readonly_fields = ["capturada_por", "actualizada"]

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
