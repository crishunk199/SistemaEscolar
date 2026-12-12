"""Crea datos de prueba para conocer el sistema:  python manage.py datos_demo"""
import random
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from core.models import Alumno, Asignacion, Calificacion, CicloEscolar, Grupo, Maestro, Materia, Periodo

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
        ciclo, _ = CicloEscolar.objects.get_or_create(nombre="2026-2027", defaults={"activo": True})
        ciclo.activo = True
        ciclo.save()
        periodos = []
        for i, n in enumerate(["1er trimestre", "2do trimestre", "3er trimestre"], start=1):
            p, _ = Periodo.objects.get_or_create(ciclo=ciclo, orden=i, defaults={"nombre": n})
            periodos.append(p)

        if not User.objects.filter(username="admin").exists():
            User.objects.create_superuser("admin", password="admin123", first_name="Dirección")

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

        self.stdout.write(self.style.SUCCESS(
            "Listo. Usuarios de prueba:\n"
            "  Dirección: admin / admin123\n"
            "  Maestros:  mtra.lopez / maestro123   ·   mtro.reyes / maestro123\n"
            "  Alumnos:   26001 … 26020 / alumno123"))
