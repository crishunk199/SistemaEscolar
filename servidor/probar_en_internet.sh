#!/usr/bin/env bash
# =====================================================================
#  Sistema Escolar – Prueba desde internet (gratis, sin dominio)
#
#  Uso (dentro de la máquina virtual Debian/Ubuntu):
#     cd SistemaEscolar/servidor
#     bash probar_en_internet.sh
#
#  Instala lo necesario, arranca el sistema y abre un túnel de Cloudflare.
#  Te muestra una dirección https://....trycloudflare.com para abrir desde
#  cualquier celular o PC con internet. Ctrl+C apaga todo.
# =====================================================================
set -euo pipefail
cd "$(dirname "$0")"

PUERTO=8000
VERDE='\033[1;32m'; AMARILLO='\033[1;33m'; ROJO='\033[1;31m'; NORMAL='\033[0m'
paso() { echo -e "\n${VERDE}==> $*${NORMAL}"; }

# ---------- 1. Paquetes del sistema
paso "Revisando paquetes del sistema"
FALTAN=()
python3 -c "import venv, ensurepip" 2>/dev/null || FALTAN+=(python3-venv)
command -v curl >/dev/null || FALTAN+=(curl)
if [ ${#FALTAN[@]} -gt 0 ]; then
  echo "Instalando: ${FALTAN[*]} (pedirá tu contraseña)"
  sudo apt-get update -q && sudo apt-get install -y -q "${FALTAN[@]}"
fi

# ---------- 2. Entorno de Python y base de datos
if [ ! -d venv ]; then
  paso "Creando entorno de Python (solo la primera vez)"
  python3 -m venv venv
fi
paso "Instalando dependencias"
venv/bin/pip install -q --upgrade pip
venv/bin/pip install -q -r requirements.txt

paso "Preparando base de datos"
venv/bin/python manage.py migrate -v0
if ! venv/bin/python manage.py shell -v0 -c "from core.models import Alumno; import sys; sys.exit(0 if Alumno.objects.exists() else 1)" 2>/dev/null; then
  echo "Base vacía: cargando datos de prueba"
  venv/bin/python manage.py datos_demo --forzar >/dev/null
fi
# El túnel es público: toda cuenta que siga con la contraseña de ejemplo (admin123, personal123,
# maestro123, alumno123) recibe una al azar. Las cuentas con contraseña propia no se tocan.
venv/bin/python manage.py shell -v0 -c "
import os, secrets
from django.contrib.auth.models import User
archivo = '.credenciales_prueba'
c = {}
if os.path.exists(archivo):
    c = dict(l.split('=', 1) for l in open(archivo).read().split() if '=' in l)
for rol in ('admin', 'personal', 'maestro', 'alumno'):
    c.setdefault(rol, secrets.token_urlsafe(8))
cambiadas = 0
for u in User.objects.all():
    rol = ('admin' if u.is_superuser else 'personal' if u.roles_personal.exists()
           else 'maestro' if hasattr(u, 'maestro') else 'alumno')
    if u.check_password(rol + '123'):
        u.set_password(c[rol]); u.save(); cambiadas += 1
open(archivo, 'w').write(chr(10).join(f'{k}={v}' for k, v in c.items()))
os.chmod(archivo, 0o600)
if cambiadas:
    print(f'Contraseñas de ejemplo reemplazadas por unas al azar en {cambiadas} cuentas')
"
CRED_ADMIN=$(grep '^admin=' .credenciales_prueba | cut -d= -f2- || true)
CRED_PERSONAL=$(grep '^personal=' .credenciales_prueba | cut -d= -f2- || true)
CRED_MAESTRO=$(grep '^maestro=' .credenciales_prueba | cut -d= -f2- || true)
CRED_ALUMNO=$(grep '^alumno=' .credenciales_prueba | cut -d= -f2- || true)

# ---------- 3. cloudflared
if ! command -v cloudflared >/dev/null; then
  paso "Instalando cloudflared"
  case "$(uname -m)" in
    x86_64)        ARQ=amd64 ;;
    aarch64|arm64) ARQ=arm64 ;;
    armv7l)        ARQ=arm ;;
    *) echo -e "${ROJO}Arquitectura $(uname -m) no soportada${NORMAL}"; exit 1 ;;
  esac
  curl -fsSL -o /tmp/cloudflared.deb \
    "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${ARQ}.deb"
  sudo dpkg -i /tmp/cloudflared.deb
fi

# ---------- 4. Arrancar servidor y túnel
LOG_SRV=$(mktemp); LOG_TUN=$(mktemp)
limpiar() {
  echo -e "\n${AMARILLO}Apagando servidor y túnel...${NORMAL}"
  kill "${PID_TUN:-}" "${PID_SRV:-}" "${PID_CORREO:-}" 2>/dev/null || true
  pkill -P $$ 2>/dev/null || true
  wait 2>/dev/null || true
  echo "Listo. El sistema quedó apagado."
}
trap limpiar EXIT INT TERM

paso "Arrancando el Sistema Escolar en el puerto $PUERTO"
ESCUELA_DEBUG=0 ESCUELA_HOSTS='*' PYTHONUNBUFFERED=1 venv/bin/python servir.py "$PUERTO" >"$LOG_SRV" 2>&1 &
PID_SRV=$!
for _ in $(seq 1 30); do
  curl -fs "http://127.0.0.1:$PUERTO/api/estado" >/dev/null 2>&1 && break
  kill -0 "$PID_SRV" 2>/dev/null || { echo -e "${ROJO}El servidor no arrancó:${NORMAL}"; cat "$LOG_SRV"; exit 1; }
  sleep 1
done

# Pide un túnel rápido a Cloudflare. Devuelve 0 y deja la dirección en $URL si lo consigue.
abrir_tunel() {
  kill "${PID_TUN:-}" 2>/dev/null || true
  : >"$LOG_TUN"
  cloudflared tunnel --no-autoupdate --url "http://localhost:$PUERTO" >"$LOG_TUN" 2>&1 &
  PID_TUN=$!
  URL=""
  for _ in $(seq 1 45); do
    URL=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' "$LOG_TUN" | head -1 || true)
    [ -n "$URL" ] && return 0
    kill -0 "$PID_TUN" 2>/dev/null || break
    sleep 1
  done
  kill "$PID_TUN" 2>/dev/null || true
  PID_TUN=""
  return 1
}

explicar_fallo() {
  if grep -q "429" "$LOG_TUN"; then
    echo -e "${AMARILLO}Cloudflare está limitando los túneles gratuitos (error 429). No es problema de tu VM.${NORMAL}"
  else
    echo -e "${AMARILLO}No se pudo abrir el túnel. Últimas líneas:${NORMAL}"; tail -3 "$LOG_TUN"
  fi
}

paso "Abriendo túnel de Cloudflare (tarda unos segundos)"
for espera in 20 60 0; do
  abrir_tunel && break
  explicar_fallo
  [ "$espera" -gt 0 ] && { echo "Reintentando en $espera segundos..."; sleep "$espera"; }
done

IP_LOCAL=$(hostname -I 2>/dev/null | awk '{print $1}')
echo -e "\n${VERDE}================================================================"
if [ -n "$URL" ]; then
  echo "   EL SISTEMA ESTÁ EN INTERNET"
else
  echo "   EL SISTEMA ESTÁ FUNCIONANDO EN TU RED LOCAL"
fi
echo -e "================================================================${NORMAL}"
cat <<FIN

  Dirección pública (celular con datos, cualquier PC):
      ${URL:-(todavía no hay; se reintenta sola cada 3 minutos)}

  En tu red local (PC o celular conectados al mismo wifi):
      http://$IP_LOCAL:$PUERTO

  Programa de maestros -> "Dirección del servidor": usa la pública
  (o la local si la PC está en la misma red).

  Usuarios de prueba (contraseñas al azar de esta instalación):
      Admin general  admin / ${CRED_ADMIN:-admin123}
      Personal       direccion · control · coordinacion / ${CRED_PERSONAL:-personal123}
      Docente        mtra.lopez / ${CRED_MAESTRO:-maestro123}
      Alumno         26001 / ${CRED_ALUMNO:-alumno123}

FIN
echo -e "${AMARILLO}  No compartas estas contraseñas: la dirección pública es accesible para cualquiera."
echo -e "  La dirección cambia cada vez y deja de funcionar al cerrar esto.${NORMAL}"
cat <<FIN

  Sin servidor de correo configurado, los correos (avisos y CÓDIGOS
  de confirmación del enterado) aparecen aquí abajo.

  Ctrl+C para apagar todo.
FIN

# Muestra los correos de prueba (códigos de confirmación) en esta ventana
if [ -z "${ESCUELA_SMTP_SERVIDOR:-}" ]; then
  tail -n0 -f "$LOG_SRV" 2>/dev/null | grep --line-buffered '^\[CORREO\]' | sed -u 's/^\[CORREO\]/  >> CORREO/' &
  PID_CORREO=$!
fi

# Mantener vivo: si no hay túnel, reintentar cada 3 minutos; si el servidor se cae, avisar
ULTIMO_INTENTO=$(date +%s)
while kill -0 "$PID_SRV" 2>/dev/null; do
  sleep 5
  if [ -n "$URL" ] && ! kill -0 "${PID_TUN:-0}" 2>/dev/null; then
    echo -e "\n${AMARILLO}El túnel se cerró. Se reintentará en 3 minutos (la red local sigue funcionando).${NORMAL}"
    URL=""; ULTIMO_INTENTO=$(date +%s)
  fi
  if [ -z "$URL" ] && [ $(( $(date +%s) - ULTIMO_INTENTO )) -ge 180 ]; then
    ULTIMO_INTENTO=$(date +%s)
    if abrir_tunel; then
      echo -e "\n${VERDE}  ¡Ya hay dirección pública!  $URL${NORMAL}\n"
    fi
  fi
done
echo -e "${ROJO}El servidor se detuvo inesperadamente. Últimas líneas:${NORMAL}"
tail -5 "$LOG_SRV"
