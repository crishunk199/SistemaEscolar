"""
Revisión diaria de plazos. Prográmalo una vez al día:
  Linux (cron):  5 0 * * * cd /opt/SistemaEscolar/servidor && venv/bin/python manage.py aplicar_plazos
  Windows: Programador de tareas -> venv\\Scripts\\python manage.py aplicar_plazos
"""
from django.core.management.base import BaseCommand

from core.flujo import aplicar_plazos


class Command(BaseCommand):
    help = "Aplica enterado tácito donde el periodo lo permita y reporta plazos vencidos"

    def handle(self, *args, **o):
        r = aplicar_plazos()
        self.stdout.write(f"Enterados tácitos aplicados: {r['tacitos']}")
        self.stdout.write(f"Vencidas sin enterado (requieren atención): {len(r['sin_evidencia'])}")
        self.stdout.write(f"Revisiones sin respuesta del docente: {len(r['revisiones_vencidas'])}")
