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
  venv/bin/python manage.py datos_demo
fi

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
  echo "Listo. La dirección pública ya no funciona."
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

paso "Abriendo túnel de Cloudflare (tarda unos segundos)"
cloudflared tunnel --no-autoupdate --url "http://localhost:$PUERTO" >"$LOG_TUN" 2>&1 &
PID_TUN=$!
URL=""
for _ in $(seq 1 45); do
  URL=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' "$LOG_TUN" | head -1 || true)
  [ -n "$URL" ] && break
  kill -0 "$PID_TUN" 2>/dev/null || break
  sleep 1
done
if [ -z "$URL" ]; then
  echo -e "${ROJO}No se obtuvo la dirección del túnel. Revisa que la VM tenga internet.${NORMAL}"
  tail -20 "$LOG_TUN"; exit 1
fi

IP_LOCAL=$(hostname -I 2>/dev/null | awk '{print $1}')
cat <<EOF

$(echo -e "${VERDE}")================================================================
   EL SISTEMA ESTÁ EN INTERNET
================================================================$(echo -e "${NORMAL}")

  Dirección pública (celular con datos, cualquier PC):
      $URL

  En tu red local (wifi de casa / escuela):
      http://$IP_LOCAL:$PUERTO

  Programa de maestros -> "Dirección del servidor": usa la pública
  (o la local si la PC está en la misma red).

  Usuarios de prueba:
      Dirección  admin / admin123
      Maestro    mtra.lopez / maestro123
      Alumno     26001 / alumno123

$(echo -e "${AMARILLO}")  OJO: cualquiera con esta dirección puede entrar con esos usuarios.
  La dirección cambia cada vez y deja de funcionar al cerrar esto.$(echo -e "${NORMAL}")

  Sin servidor de correo configurado, los correos (avisos y CÓDIGOS
  de confirmación del enterado) aparecen aquí abajo.

  Ctrl+C para apagar todo.
EOF

# Muestra los correos de prueba (códigos de confirmación) en esta ventana
if [ -z "${ESCUELA_SMTP_SERVIDOR:-}" ]; then
  tail -n0 -f "$LOG_SRV" 2>/dev/null | grep --line-buffered '^\[CORREO\]' | sed -u 's/^\[CORREO\]/  >> CORREO/' &
  PID_CORREO=$!
fi

# Mantener vivo y avisar si algo se cae
while kill -0 "$PID_SRV" 2>/dev/null && kill -0 "$PID_TUN" 2>/dev/null; do sleep 5; done
echo -e "${ROJO}Algo se detuvo inesperadamente. Últimas líneas:${NORMAL}"
tail -5 "$LOG_SRV"; tail -5 "$LOG_TUN"
