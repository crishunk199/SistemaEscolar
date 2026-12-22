"""
Copia de seguridad de la base de datos (segura aunque el sistema esté en uso).
  python manage.py respaldar                        -> respaldos/escuela_AAAA-MM-DD_HHMM.sqlite3
  python manage.py respaldar --conservar 60
  python manage.py respaldar --copiar-a E:\\Respaldos  -> además deja una copia en otra unidad o carpeta

Cada respaldo se comprueba (integrity_check y que tenga las tablas del sistema) antes de borrar los
viejos: un respaldo dañado nunca reemplaza a los buenos. Junto a la base se guarda clave_secreta.txt
(si existe), porque sin ella las sesiones abiertas se pierden al restaurar.
"""
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


def comprobar(ruta):
    """Devuelve el número de calificaciones del respaldo; lanza CommandError si está dañado."""
    con = sqlite3.connect(ruta)
    try:
        estado = con.execute("PRAGMA integrity_check").fetchone()[0]
        if estado != "ok":
            raise CommandError(f"El respaldo {ruta} está dañado: {estado}")
        return con.execute("SELECT COUNT(*) FROM core_calificacion").fetchone()[0]
    except sqlite3.DatabaseError as e:
        raise CommandError(f"El respaldo {ruta} no sirve: {e}")
    finally:
        con.close()


class Command(BaseCommand):
    help = "Hace un respaldo comprobado de la base de datos y borra los más viejos"

    def add_arguments(self, parser):
        parser.add_argument("--carpeta", default=str(Path(getattr(settings, "DATOS_DIR", settings.BASE_DIR)) / "respaldos"))
        parser.add_argument("--conservar", type=int, default=30, help="Cuántos respaldos guardar")
        parser.add_argument("--copiar-a", dest="copiar_a", default="",
                            help="Otra carpeta (USB, unidad de red) donde dejar también una copia")

    def handle(self, *args, **o):
        if connection.vendor != "sqlite":
            raise CommandError("Este comando respalda SQLite; con otra base usa su propia herramienta.")
        carpeta = Path(o["carpeta"])
        carpeta.mkdir(parents=True, exist_ok=True)
        marca = f"{datetime.now():%Y-%m-%d_%H%M}"
        destino = carpeta / f"escuela_{marca}.sqlite3"
        temporal = destino.with_suffix(".tmp")

        # La conexión de Django sirve también cuando la base es en memoria (pruebas).
        connection.ensure_connection()
        copia = sqlite3.connect(temporal)
        try:
            connection.connection.backup(copia)
        finally:
            copia.close()
        try:
            total = comprobar(temporal)
        except CommandError:
            temporal.unlink(missing_ok=True)
            raise
        temporal.replace(destino)

        clave = Path(getattr(settings, "DATOS_DIR", settings.BASE_DIR)) / "clave_secreta.txt"
        if clave.exists():
            copia_clave = carpeta / "clave_secreta.txt"
            shutil.copy2(clave, copia_clave)
            copia_clave.chmod(0o600)

        # Solo después de tener uno bueno se borran los viejos.
        viejos = sorted(carpeta.glob("escuela_*.sqlite3"))[:-max(o["conservar"], 1)]
        for v in viejos:
            v.unlink()

        if o["copiar_a"]:
            externa = Path(o["copiar_a"])
            try:
                externa.mkdir(parents=True, exist_ok=True)
                shutil.copy2(destino, externa / destino.name)
                if clave.exists():
                    shutil.copy2(clave, externa / "clave_secreta.txt")
            except OSError as e:
                raise CommandError(f"El respaldo local quedó bien, pero no se pudo copiar a {externa}: {e}")

        self.stdout.write(self.style.SUCCESS(
            f"Respaldo listo y comprobado: {destino} ({destino.stat().st_size // 1024} KB, {total} calificaciones)"))
