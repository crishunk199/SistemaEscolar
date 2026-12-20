@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Sistema Escolar - Servidor
if not exist venv (
  echo Creando entorno de Python por primera vez...
  python -m venv venv || (echo Instala Python 3.11 o mas nuevo desde python.org & pause & exit /b)
  venv\Scripts\python -m pip install -r requirements.txt
)
if not exist db.sqlite3 (
  venv\Scripts\python manage.py migrate
  echo.
  echo === Crea la cuenta de la DIRECCION (administrador) ===
  venv\Scripts\python manage.py createsuperuser
)
REM === Cambia estos valores por los de tu escuela ===
set ESCUELA_NOMBRE=Escuela de Ejemplo
REM Colores institucionales (formato #RRGGBB) y siglas del sello:
set ESCUELA_COLOR_PRIMARIO=#5A2C1C
set ESCUELA_COLOR_ACENTO=#B4532A
set ESCUELA_SIGLAS=UPN
REM Dirección pública (la de Cloudflare Tunnel) y la IP de esta PC en la red de la escuela, separadas por coma:
set ESCUELA_HOSTS=*
REM Correo para avisos y codigos de enterado (quita REM y llena tus datos):
REM set ESCUELA_SMTP_SERVIDOR=smtp.gmail.com
REM set ESCUELA_SMTP_USUARIO=calificaciones@tuuniversidad.edu.mx
REM set ESCUELA_SMTP_CONTRASENA=contrasena-de-aplicacion
REM La clave secreta se genera sola en clave_secreta.txt (no la compartas ni la borres).
venv\Scripts\python servir.py 8000
pause
