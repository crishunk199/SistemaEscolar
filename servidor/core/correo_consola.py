"""Correo de prueba: en lugar de enviarlo, lo imprime legible en la consola del servidor."""
import sys

from django.core.mail.backends.base import BaseEmailBackend


class CorreoConsola(BaseEmailBackend):
    def send_messages(self, mensajes):
        for m in mensajes:
            sys.stdout.write(f"\n[CORREO] Para: {', '.join(m.to)} | Asunto: {m.subject}\n{m.body}\n[/CORREO]\n")
            sys.stdout.flush()
        return len(mensajes)
