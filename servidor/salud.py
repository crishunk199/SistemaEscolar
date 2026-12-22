"""
Revisión de salud para Docker/Coolify: sale con 0 si el sistema responde, 1 si no.
Usa el primer dominio de ESCUELA_HOSTS como encabezado Host, para no tener que abrir ALLOWED_HOSTS.
"""
import os
import sys
import urllib.request

host = next((h.strip() for h in os.environ.get("ESCUELA_HOSTS", "localhost").split(",")
             if h.strip() and h.strip() != "*"), "localhost")
req = urllib.request.Request(f"http://127.0.0.1:{os.environ.get('PORT', '8000')}/salud/", headers={
    "Host": host, "X-Forwarded-Proto": "https"})
try:
    with urllib.request.urlopen(req, timeout=4) as r:  # nosec B310 - URL fija a localhost
        sys.exit(0 if r.status == 200 else 1)
except Exception:
    sys.exit(1)
