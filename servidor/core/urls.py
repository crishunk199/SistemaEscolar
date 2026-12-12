from django.urls import path

from . import api, views, views_enterado as ve

urlpatterns = [
    path("", views.inicio, name="inicio"),
    # Alumnos
    path("alumno/", views.alumno_inicio, name="alumno_inicio"),
    path("alumno/boleta/", views.alumno_boleta_imprimir, name="alumno_boleta"),
    path("alumno/calificacion/<int:cal_id>/", ve.calificacion_alumno, name="calificacion_alumno"),
    path("alumno/calificacion/<int:cal_id>/confirmar/", ve.confirmar_acuse, name="confirmar_acuse"),
    # Maestros (versión web, por si no tienen el programa a la mano)
    path("maestro/", views.maestro_inicio, name="maestro_inicio"),
    path("maestro/captura/<int:asignacion_id>/<int:periodo_id>/", views.captura, name="captura"),
    path("maestro/revision/<int:sol_id>/", ve.revision_responder, name="revision_responder"),
    # Dirección / control escolar
    path("panel/", views.panel, name="panel"),
    path("panel/grupo/<int:grupo_id>/boletas/", views.boletas_grupo, name="boletas_grupo"),
    path("panel/grupo/<int:grupo_id>/exportar/", views.exportar_grupo, name="exportar_grupo"),
    path("panel/importar-alumnos/", views.importar_alumnos, name="importar_alumnos"),
    path("panel/importar-alumnos/contrasenas/", views.descargar_credenciales, name="descargar_credenciales"),
    path("panel/maestros/", views.nuevo_maestro, name="nuevo_maestro"),
    path("panel/restablecer/", views.restablecer_contrasena, name="restablecer"),
    path("panel/seguimiento/<int:periodo_id>/", ve.seguimiento, name="seguimiento"),
    path("panel/calificacion/<int:cal_id>/", ve.calificacion_control, name="calificacion_control"),
    path("panel/escalada/<int:sol_id>/", ve.resolver_escalada, name="resolver_escalada"),
    path("panel/acta/cerrar/<int:asignacion_id>/<int:periodo_id>/", ve.cerrar_acta, name="cerrar_acta"),
    path("acta/<uuid:folio>/", ve.ver_acta, name="ver_acta"),
    path("verificar/<uuid:folio>/", ve.verificar_acta, name="verificar_acta"),
    # API del programa de escritorio
    path("api/estado", api.estado),
    path("api/login", api.login),
    path("api/logout", api.logout),
    path("api/mis-clases", api.mis_clases),
    path("api/calificaciones/<int:asignacion_id>/<int:periodo_id>", api.calificaciones),
]
