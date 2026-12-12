"""Comprueba que nadie alteró la bitácora:  python manage.py verificar_bitacora"""
from django.core.management.base import BaseCommand, CommandError

from core.flujo import verificar_bitacora


class Command(BaseCommand):
    help = "Recalcula la cadena de hashes de la bitácora"

    def handle(self, *args, **o):
        ok, total, malo = verificar_bitacora()
        if not ok:
            raise CommandError(f"BITÁCORA ALTERADA a partir del evento {malo} ({total} revisados)")
        self.stdout.write(self.style.SUCCESS(f"Bitácora íntegra: {total} eventos"))
