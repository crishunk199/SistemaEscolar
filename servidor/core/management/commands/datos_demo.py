"""Crea datos de prueba para conocer el sistema:  python manage.py datos_demo"""
import random
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from datetime import time, timedelta

from django.utils import timezone

from core.models import (
    Alumno, Asignacion, Calificacion, Cita, CicloEscolar, Grupo, HorarioAtencion, Maestro, Materia, Periodo,
    RolPersonal, Tramite,
)

User = get_user_model()

MATERIAS = ["Español", "Matemáticas", "Ciencias", "Historia", "Geografía", "Formación Cívica y Ética", "Inglés", "Educación Física"]
NOMBRES = ["Ana", "Luis", "María", "José", "Fernanda", "Diego", "Valeria", "Carlos", "Sofía", "Miguel", "Ximena", "Juan"]
APELLIDOS = ["Hernández", "Martínez", "González", "Bautista", "Cruz", "Reyes", "Santiago", "Ramírez", "López", "Mendoza"]


class Command(BaseCommand):
    help = "Crea un ciclo, grupos, maestros, alumnos y calificaciones de ejemplo"

    def add_arguments(self, parser):
        parser.add_argument("--forzar", action="store_true", help="Permite correrlo aunque DEBUG esté apagado")

    def handle(self, *args, **opts):
        from django.conf import settings
        if not settings.DEBUG and not opts["forzar"]:
            raise CommandError("Este comando crea usuarios con contraseñas conocidas (admin/admin123). "
                               "No lo uses en el servidor real. Si de verdad quieres, agrega --forzar.")
        random.seed(7)
        CicloEscolar.objects.get_or_create(nombre="2025-2026", defaults={"activo": False})
        ciclo, _ = CicloEscolar.objects.get_or_create(nombre="2026-2027", defaults={"activo": True})
        ciclo.activo = True
        ciclo.save()
        periodos = []
        for i, n in enumerate(["1er trimestre", "2do trimestre", "3er trimestre"], start=1):
            p, _ = Periodo.objects.get_or_create(ciclo=ciclo, orden=i, defaults={"nombre": n})
            periodos.append(p)

        if not User.objects.filter(username="admin").exists():
            User.objects.create_superuser("admin", password="admin123", first_name="Administrador", last_name="General")
        # personal administrativo, un rol cada quien (la contraseña de ejemplo es personal123)
        for u, nom, ap, rol in [("direccion", "Martha", "Bautista Hernández", "direccion"),
                                ("control", "Julio", "Cruz Santiago", "control_escolar"),
                                ("coordinacion", "Elena", "Ramírez Reyes", "coordinacion")]:
            user = User.objects.filter(username=u).first() or User.objects.create_user(
                u, password="personal123", first_name=nom, last_name=ap, email=f"{u}@escuela.demo")
            RolPersonal.objects.get_or_create(usuario=user, rol=rol)

        maestros = []
        for u, nom, ap in [("mtra.lopez", "Rosa", "López Cruz"), ("mtro.reyes", "Pedro", "Reyes Santiago")]:
            user = User.objects.filter(username=u).first() or User.objects.create_user(
                u, password="maestro123", first_name=nom, last_name=ap, email=f"{u}@escuela.demo")
            maestros.append(Maestro.objects.get_or_create(usuario=user)[0])

        materias = [Materia.objects.get_or_create(nombre=m)[0] for m in MATERIAS]
        matricula = 26001
        for grado, letra in [(1, "A"), (2, "A")]:
            grupo, _ = Grupo.objects.get_or_create(ciclo=ciclo, grado=grado, letra=letra)
            for i, mat in enumerate(materias):
                Asignacion.objects.get_or_create(materia=mat, grupo=grupo, defaults={"maestro": maestros[i % 2]})
            for _ in range(10):
                mat = str(matricula); matricula += 1
                if Alumno.objects.filter(matricula=mat).exists():
                    continue
                user = User.objects.create_user(mat, password="alumno123", email=f"{mat}@alumnos.escuela.demo",
                                                first_name=random.choice(NOMBRES),
                                                last_name=f"{random.choice(APELLIDOS)} {random.choice(APELLIDOS)}")
                Alumno.objects.create(usuario=user, matricula=mat, grupo=grupo, tutor="Tutor de ejemplo")

        for asig in Asignacion.objects.filter(grupo__ciclo=ciclo):
            for al in Alumno.objects.filter(grupo=asig.grupo):
                Calificacion.objects.get_or_create(
                    alumno=al, asignacion=asig, periodo=periodos[0],
                    defaults={"valor": Decimal(random.choice(["6", "7", "7.5", "8", "8.5", "9", "9.5", "10", "5"])),
                              "faltas": random.randint(0, 3)})

        # al publicar arranca el plazo de enterado y se "envían" los avisos (en pruebas salen en la consola)
        periodos[0].publicado = True
        periodos[0].save()

        # ciclo anterior: los de 2° cursaron 1° el año pasado (así el historial académico tiene contenido)
        anterior = CicloEscolar.objects.get(nombre="2025-2026")
        if not anterior.periodos.exists():
            viejos = [Periodo.objects.create(ciclo=anterior, orden=i, nombre=n, captura_abierta=False)
                      for i, n in enumerate(["1er trimestre", "2do trimestre", "3er trimestre"], start=1)]
            grupo_ant, _ = Grupo.objects.get_or_create(ciclo=anterior, grado=1, letra="A")
            asigs_ant = [Asignacion.objects.get_or_create(materia=m, grupo=grupo_ant,
                                                          defaults={"maestro": maestros[i % 2]})[0]
                         for i, m in enumerate(materias)]
            for al in Alumno.objects.filter(grupo__ciclo=ciclo, grupo__grado=2):
                for asig in asigs_ant:
                    for p in viejos:
                        Calificacion.objects.create(
                            alumno=al, asignacion=asig, periodo=p, estado=Calificacion.DEFINITIVA,
                            valor=Decimal(random.choice(["6", "7", "7.5", "8", "8.5", "9", "9.5", "10"])),
                            faltas=random.randint(0, 2), publicada_en=timezone.now() - timedelta(days=200))
            Periodo.objects.filter(ciclo=anterior).update(publicado=True)  # sin volver a avisar a nadie

        # horario de atención de los docentes y ejemplos de cita y trámite
        for i, m in enumerate(maestros):
            if not m.horarios.exists():
                HorarioAtencion.objects.create(maestro=m, dia=1 + i, inicio=time(12, 0), fin=time(13, 40), minutos=20,
                                               lugar=f"Cubículo {3 + i}, edificio B")
                HorarioAtencion.objects.create(maestro=m, dia=3, inicio=time(16, 0), fin=time(17, 0), minutos=20,
                                               lugar=f"Cubículo {3 + i}, edificio B")
        # evaluación docente: una cerrada con respuestas simuladas (para ver resultados) y una abierta
        from core import evaluacion as ev
        from core.models import EvaluacionDocente
        if not EvaluacionDocente.objects.exists():
            ahora = timezone.now()
            cerrada = EvaluacionDocente.objects.create(
                nombre="Evaluación docente · ejemplo cerrado", ciclo=ciclo, abre=ahora - timedelta(days=1),
                cierra=ahora + timedelta(days=1), preguntas=ev.CUESTIONARIO, minimo_respuestas=5)
            tendencia = {maestros[0].id: [3, 4, 5, 5, 5], maestros[1].id: [2, 3, 4, 4, 5]}
            comentarios = ["Explica muy bien, pero a veces va muy rápido.", "Me gustaría más retroalimentación de los trabajos.",
                           "Excelente trato con el grupo.", "Llega tarde algunas veces."]
            for asig in Asignacion.objects.filter(grupo__ciclo=ciclo):
                for i, alumno in enumerate(Alumno.objects.filter(grupo=asig.grupo)[:8]):
                    opciones = tendencia[asig.maestro_id]
                    ev.registrar(cerrada, alumno, asig, {p["id"]: random.choice(opciones) for p in ev.CUESTIONARIO},
                                 random.choice(comentarios) if i % 3 == 0 else "")
            cerrada.cierra = ahora - timedelta(hours=1)
            cerrada.save()
            EvaluacionDocente.objects.create(
                nombre="Evaluación docente · fin de semestre", ciclo=ciclo, abre=ahora - timedelta(hours=1),
                cierra=ahora + timedelta(days=14), preguntas=ev.CUESTIONARIO, minimo_respuestas=5)

        al = Alumno.objects.filter(matricula="26002").first()
        if al and not al.tramites.exists():
            Tramite.objects.create(alumno=al, tipo="CONSTANCIA_ESTUDIOS", detalle="Para la beca Benito Juárez")
        if al and not al.citas.exists():
            from core.citas import espacios_libres
            dias = espacios_libres(maestros[0])
            if dias:
                e = dias[0]["espacios"][0]
                Cita.objects.create(maestro=maestros[0], alumno=al, inicio=e["inicio"], fin=e["fin"], lugar=e["lugar"],
                                    motivo="Quiero revisar cómo se calificó mi proyecto de Español.")

        self.stdout.write(self.style.SUCCESS(
            "Listo. Usuarios de prueba:\n"
            "  Administrador general: admin / admin123\n"
            "  Dirección: direccion · Control escolar: control · Coordinación: coordinacion  (personal123)\n"
            "  Maestros:  mtra.lopez / maestro123   ·   mtro.reyes / maestro123\n"
            "  Alumnos:   26001 … 26020 / alumno123"))
