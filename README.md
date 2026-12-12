# Sistema Escolar – Calificaciones en línea

Tiene dos partes:

| Parte | Quién la usa | Dónde funciona |
|---|---|---|
| **servidor/** (Django) | Alumnos y padres consultan calificaciones · Dirección administra | En internet: celular o cualquier navegador |
| **escritorio/** (programa `.exe`) | Maestros capturan calificaciones | En las computadoras de la escuela, conectadas a internet |

```
 Alumnos (celular/casa) ──┐
                          ├──► INTERNET ──► Servidor (Django + base de datos)
 PC de la escuela ────────┘                    ▲
 (CapturaCalificaciones.exe)                   └── Dirección: /panel y /administracion
```

Si en la escuela se va el internet, el programa de los maestros **guarda la captura en la PC**
y la envía sola cuando vuelve la conexión.

---

## 1. Probarlo en tu computadora (10 minutos)

```bash
cd servidor
python -m venv venv
venv\Scripts\activate          # en Linux: source venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py datos_demo    # crea grupos, maestros, alumnos y calificaciones de prueba
python manage.py runserver
```

Abre http://127.0.0.1:8000

| Rol | Usuario | Contraseña |
|---|---|---|
| Dirección | `admin` | `admin123` |
| Maestro | `mtra.lopez` | `maestro123` |
| Alumno | `26001` | `alumno123` |

Luego, en otra ventana:

```bash
cd escritorio
python app_maestros.py
```
Dirección del servidor: `http://127.0.0.1:8000` · usuario `mtra.lopez`.

### Probarlo desde internet en una máquina virtual (gratis, sin dominio)
Dentro de una VM con Debian/Ubuntu (VirtualBox, red en *adaptador puente*):
```bash
sudo apt install -y git
git clone https://github.com/crishunk199/SistemaEscolar.git
cd SistemaEscolar/servidor
bash probar_en_internet.sh
```
Instala todo, carga datos de prueba, arranca el sistema y abre un túnel de Cloudflare.
Muestra una dirección `https://....trycloudflare.com` para abrir desde el celular con datos móviles.
`Ctrl+C` apaga todo. La dirección cambia cada vez.

## 2. Crear el ejecutable para las PC de la escuela

En una PC con Windows y Python instalado, doble clic en **`escritorio/construir_exe.bat`**.
Genera `escritorio/dist/CapturaCalificaciones.exe`. Copia ese único archivo a cada computadora
(no necesitan Python). La primera vez el maestro escribe la dirección del servidor; se queda guardada.

> El `.exe` de Windows se tiene que generar en Windows (PyInstaller no hace `.exe` desde Linux).
> Para PC con Linux usa `construir_linux.sh`.

## 3. Publicarlo en internet

### Opción A – Servidor Linux (recomendada)
1. Copia la carpeta a `/opt/SistemaEscolar`, crea el venv e instala `requirements.txt`.
2. `python manage.py migrate && python manage.py collectstatic && python manage.py createsuperuser`
3. Programa el respaldo diario (ver *Respaldo*).
4. Copia `despliegue/sistema-escolar.service` a `/etc/systemd/system/`, edita las variables
   (sobre todo `ESCUELA_SECRET_KEY` y `ESCUELA_HOSTS`) y actívalo:
   `sudo systemctl enable --now sistema-escolar`
5. Nginx con `despliegue/nginx-sistema-escolar.conf`.
6. Para tener dirección pública con HTTPS sin abrir puertos del router:
   `cloudflared tunnel` apuntando a `http://localhost:80`.

### Opción B – Una PC de la escuela con Windows como servidor
Edita `servidor/iniciar_servidor.bat` (nombre de la escuela y `ESCUELA_HOSTS` con la dirección pública) y dale doble clic. La primera vez instala todo y pide crear la cuenta de la dirección.
Para que sea accesible desde internet instala `cloudflared` **en esa misma PC** apuntando a `http://localhost:8000` (el servidor solo confía en el túnel si corre en la misma computadora).
Esa PC debe quedarse encendida.

**Variables de configuración:** `ESCUELA_NOMBRE`, `ESCUELA_HOSTS`, `ESCUELA_SECRET_KEY`, `ESCUELA_DEBUG` (0 en producción), `ESCUELA_HTTPS` (1 si solo se entra por https).

## 4. Uso durante el ciclo escolar

1. **Administración → Ciclos escolares:** crea el ciclo (ej. 2026-2027), márcalo activo y agrega sus periodos (trimestres).
2. **Panel → Importar alumnos:** sube tu lista de Excel guardada como *CSV UTF-8* (ver `servidor/ejemplo_alumnos.csv`).
   Descarga el archivo de contraseñas iniciales para repartirlas.
3. **Panel → Dar de alta maestros.**
4. **Administración → Asignaciones:** qué maestro da qué materia a qué grupo.
5. Los maestros capturan (programa o web). En **Panel** ves el avance por periodo.
6. **Administración → Periodos:** desmarca *captura abierta* para cerrar la captura y marca *publicado*
   para que los alumnos vean ese periodo.
7. **Panel → Boletas:** imprime las boletas del grupo en tamaño carta. Exporta a Excel cuando lo necesites.

## Respaldo (obligatorio)
Toda la información está en `servidor/db.sqlite3`. No lo copies con el sistema encendido; usa:

```bash
python manage.py respaldar          # crea respaldos/escuela_FECHA.sqlite3 y conserva los últimos 30
```
En Windows programa `servidor/respaldar.bat` diario en el **Programador de tareas**; en Linux, con `cron`:
`0 23 * * * cd /opt/SistemaEscolar/servidor && venv/bin/python manage.py respaldar`.
Copia además la carpeta `respaldos/` a una USB o a la nube cada semana.
Para restaurar: detén el servidor y reemplaza `db.sqlite3` por el respaldo.

## Seguridad incluida
- 5 intentos fallidos de contraseña bloquean esa cuenta 15 minutos (web, administración y programa).
- **Panel → Restablecer contraseña** genera una nueva y quita el bloqueo.
- Las sesiones web se cierran al cerrar el navegador (PC compartidas); las del programa caducan tras 30 días sin uso.
- La clave secreta se genera sola por instalación en `servidor/clave_secreta.txt`: no la compartas ni la subas a GitHub
  (ya está en `.gitignore` junto con la base de datos).
- `datos_demo` se niega a correr en producción para no crear `admin/admin123`.

## Si algo falla
| Síntoma | Causa probable |
|---|---|
| Error 403 al entrar por la dirección pública | `ESCUELA_HOSTS` no incluye esa dirección, o el túnel no apunta a esta PC |
| Error 400 "Bad Request" | La dirección no está en `ESCUELA_HOSTS` |
| El programa dice "No hay conexión" | Sin internet o el servidor apagado: la captura se guarda en la PC y se envía después |
| Un maestro "no ve" sus materias | Falta crear la asignación o el ciclo no está marcado como activo |
| Los alumnos no ven calificaciones | El periodo no está marcado como **publicado** |

## Estructura
```
servidor/
  core/models.py       ciclos, periodos, grupos, materias, maestros, alumnos, calificaciones, avisos
  core/servicios.py    reglas de captura (rango 5–10, permisos, captura cerrada) y cálculo de promedios
  core/views.py        portal del alumno, captura web, panel de dirección, importación CSV
  core/api.py          API que usa el programa de escritorio (token por equipo)
escritorio/
  app_maestros.py      interfaz Tkinter
  cliente_api.py       conexión con el servidor y envíos pendientes sin internet
```
