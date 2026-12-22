"""
Restaura la base de datos desde un respaldo hecho con «respaldar».
  python manage.py restaurar --lista                     -> muestra los respaldos disponibles
  python manage.py restaurar respaldos/escuela_2026-12-20_0200.sqlite3 --si

Antes de tocar nada:
  1. comprueba que el respaldo esté sano (si no, se detiene sin cambiar nada);
  2. guarda la base actual en respaldos/antes_de_restaurar_AAAA-MM-DD_HHMM.sqlite3,
     para poder deshacer la restauración.
Lo que se haya capturado después de la fecha del respaldo se pierde (queda en la copia del punto 2).
"""
import sqlite3
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from .respaldar import comprobar


class Command(BaseCommand):
    help = "Restaura la base de datos desde un respaldo comprobado (guarda antes una copia de la actual)"

    def add_arguments(self, parser):
        parser.add_argument("archivo", nargs="?", help="Respaldo .sqlite3 a restaurar")
        parser.add_argument("--carpeta", default=str(Path(getattr(settings, "DATOS_DIR", settings.BASE_DIR)) / "respaldos"))
        parser.add_argument("--lista", action="store_true", help="Solo muestra los respaldos disponibles")
        parser.add_argument("--si", action="store_true", help="Confirma que quieres reemplazar la base actual")

    def handle(self, *args, **o):
        if connection.vendor != "sqlite":
            raise CommandError("Este comando restaura SQLite; con otra base usa su propia herramienta.")
        carpeta = Path(o["carpeta"])
        if o["lista"] or not o["archivo"]:
            respaldos = sorted(carpeta.glob("*.sqlite3"), reverse=True)
            if not respaldos:
                raise CommandError(f"No hay respaldos en {carpeta}")
            for r in respaldos:
                self.stdout.write(f"{r}  ({r.stat().st_size // 1024} KB)")
            if not o["archivo"]:
                self.stdout.write("Elige uno y corre: python manage.py restaurar <archivo> --si")
            return

        origen = Path(o["archivo"])
        if not origen.is_file():
            raise CommandError(f"No existe el archivo {origen}")
        total = comprobar(origen)  # lanza CommandError si está dañado: no se toca nada
        if not o["si"]:
            raise CommandError(f"El respaldo está sano ({total} calificaciones). Para reemplazar la base actual "
                               f"repite el comando con --si")

        connection.ensure_connection()
        carpeta.mkdir(parents=True, exist_ok=True)
        seguro = carpeta / f"antes_de_restaurar_{datetime.now():%Y-%m-%d_%H%M%S}.sqlite3"
        copia = sqlite3.connect(seguro)
        try:
            connection.connection.backup(copia)
        finally:
            copia.close()

        fuente = sqlite3.connect(origen)
        try:
            fuente.backup(connection.connection)  # copia página por página con los bloqueos de SQLite
        finally:
            fuente.close()

        with connection.cursor() as c:
            c.execute("PRAGMA integrity_check")
            if c.fetchone()[0] != "ok":
                raise CommandError(f"La base quedó dañada; recupera la anterior con: "
                                   f"python manage.py restaurar {seguro} --si")
        self.stdout.write(self.style.SUCCESS(
            f"Base restaurada desde {origen.name} ({total} calificaciones). "
            f"La base anterior quedó guardada en {seguro}"))
