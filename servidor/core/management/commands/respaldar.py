"""
Copia de seguridad de la base de datos (segura aunque el sistema esté en uso).
  python manage.py respaldar               -> respaldos/escuela_AAAA-MM-DD_HHMM.sqlite3
  python manage.py respaldar --conservar 60
"""
import sqlite3
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Hace un respaldo de la base de datos y borra los más viejos"

    def add_arguments(self, parser):
        parser.add_argument("--carpeta", default=str(Path(getattr(settings, "DATOS_DIR", settings.BASE_DIR)) / "respaldos"))
        parser.add_argument("--conservar", type=int, default=30, help="Cuántos respaldos guardar")

    def handle(self, *args, **o):
        carpeta = Path(o["carpeta"])
        carpeta.mkdir(parents=True, exist_ok=True)
        destino = carpeta / f"escuela_{datetime.now():%Y-%m-%d_%H%M}.sqlite3"
        origen = sqlite3.connect(settings.DATABASES["default"]["NAME"])
        copia = sqlite3.connect(destino)
        with copia:
            origen.backup(copia)
        copia.close()
        origen.close()
        viejos = sorted(carpeta.glob("escuela_*.sqlite3"))[:-o["conservar"]]
        for v in viejos:
            v.unlink()
        self.stdout.write(self.style.SUCCESS(f"Respaldo listo: {destino} ({destino.stat().st_size // 1024} KB)"))
