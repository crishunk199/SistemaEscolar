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
python manage.py datos_demo --forzar   # crea grupos, maestros, alumnos y calificaciones de prueba
python manage.py runserver
```

Abre http://127.0.0.1:8000

| Rol | Usuario | Contraseña |
|---|---|---|
| Administrador general (todo) | `admin` | `admin123` |
| Dirección | `direccion` | `personal123` |
| Control escolar | `control` | `personal123` |
| Coordinación académica | `coordinacion` | `personal123` |
| Recursos materiales | `recursos` | `personal123` |
| Docente | `mtra.lopez` | `maestro123` |
| Alumno (con historial de un ciclo anterior: `26011`…`26020`) | `26001` | `alumno123` |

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

### Opción C – Docker / Coolify (servidor propio con panel)
La carpeta `servidor/` trae un `Dockerfile`. Los datos van en un volumen persistente montado en `/datos`
(variable `ESCUELA_DATOS`). Pasos completos: [`servidor/despliegue/COOLIFY.md`](servidor/despliegue/COOLIFY.md).

### Opción B – Una PC de la escuela con Windows como servidor
Edita `servidor/iniciar_servidor.bat` (nombre de la escuela y `ESCUELA_HOSTS` con la dirección pública) y dale doble clic. La primera vez instala todo y pide crear la cuenta de la dirección.
Para que sea accesible desde internet instala `cloudflared` **en esa misma PC** apuntando a `http://localhost:8000` (el servidor solo confía en el túnel si corre en la misma computadora).
Esa PC debe quedarse encendida.

**Apariencia:** modo claro y oscuro (botón luna/sol; respeta la preferencia del teléfono o PC y se recuerda).
**Diseño:** sigue el lienzo *Portal UPN Huejutla · Chililico*: café del engobe `#4A2418`, crema `#F2E6D0` (modo de noche); de día, «Barro claro»: fondo `#FFFBF5`, tarjetas blancas, café `#5A2C1C` y terracota `#B4532A`,
papel `#FBF6EC`, Montserrat (títulos) y Nunito Sans (texto), botones de píldora, tarjetas con borde de 2 px y las
cenefas (zigzag del jarro, festón del borde, guía del plato). Los motivos (flor-sol, flor de abanico con espiral,
ave con abanico, hoja de pluma, margarita del plato, abanico de la copa) se copiaron tal cual del lienzo en
`servidor/core/templates/core/motivos/`; solo su color sigue el modo claro/oscuro. Los iconos del sistema
siguen siendo Bootstrap Icons.

- **Portal público** (`/` sin sesión y `/entrar/`): la página del lienzo con el acceso real dentro de la flor-sol.
  Datos del pie: `ESCUELA_DIRECCION`, `ESCUELA_TELEFONO`, `ESCUELA_CORREO`. Foto propia para «Nuestra identidad»:
  `ESCUELA_FOTO_IDENTIDAD` (sin ella se muestra el motivo del ave).
- Logotipo oficial UPN en la cabecera, boletas y actas. Colores ajustables: `ESCUELA_COLOR_PRIMARIO`, `ESCUELA_COLOR_ACENTO`.

**Variables de configuración:** `ESCUELA_NOMBRE`, `ESCUELA_HOSTS`, `ESCUELA_SECRET_KEY`, `ESCUELA_DEBUG` (0 en producción), `ESCUELA_HTTPS` (1 si solo se entra por https). En contenedores: `ESCUELA_DATOS` (carpeta de datos persistente), `ESCUELA_PROXIES` (acepta rangos, ej. `172.16.0.0/12`) y `ESCUELA_PROXY_WAITRESS`.

## 4. Roles y uso durante el ciclo escolar

Cada persona entra al mismo sistema y **solo ve las herramientas de su rol** (control de acceso por roles,
como en openSIS, Gibbon u OpenEduCat). Una cuenta puede tener varios roles; por ejemplo, una docente que también coordina.

| Rol | Qué hace |
|---|---|
| **Administrador general** | Todo. Es el único que da de alta al personal y le asigna roles (**Gestión → Personal y roles**), y el único que entra a la configuración técnica (`/administracion/`). |
| **Dirección** | Consulta el panel, el avance, los enterados y las actas, la bitácora y los **resultados de la evaluación docente**. Publica avisos. |
| **Control escolar** | **Prórrogas** de captura, alumnos (alta, importación, ficha, bajas), periodos (abrir y cerrar captura, publicar), enterados presenciales, cierre de actas, rectificaciones, **trámites** (constancias y kárdex ya llenos, tamaño carta), días inhábiles y contraseñas de alumnos y docentes. |
| **Coordinación académica** | Docentes, **asignación de materias**, **horario de clases**, **tutorías**, revisiones escaladas, docentes que no respondieron a tiempo, citas de aclaración y **evaluación docente** (la abre y ve resultados). |
| **Recursos materiales** | **Aulas y espacios**, **mobiliario y equipo** (alta, ubicación, resguardo, traslados, bajas, hoja de resguardo para firmar). |
| **Docente** | Sus materias: captura en pantalla, **por Excel** o con el programa; **prórrogas** para capturar o corregir fuera de tiempo; **aclaraciones y citas**; **tutorías**; su horario. |
| **Alumno** | Inicio con lo que tiene pendiente, calificaciones, **horario de clases y su tutor**, **historial académico** de todos sus ciclos, **trámites** y **citas** con sus docentes. |

Orden del ciclo:

1. **Administrador general → Configuración técnica:** crea el ciclo (ej. 2026-2027), márcalo activo y agrega sus periodos.
2. **Control escolar → Alumnos → Importar:** sube la lista como *CSV UTF-8* (ver `servidor/ejemplo_alumnos.csv`) y descarga las contraseñas iniciales.
3. **Coordinación → Docentes** y **Asignación de materias**.
4. **Docentes:** capturan. Lo más rápido es **Mis materias → Descargar plantilla**: un Excel con una hoja por materia y grupo
   (con sus alumnos, validación de 5 a 10 y columnas protegidas). Lo llenan, lo suben, revisan la vista previa y guardan.
   Una celda vacía no borra nada y lo ya publicado no se cambia por Excel. El programa de escritorio tiene los mismos botones.
5. **Control escolar → Periodos:** cierra la captura y **publica** (arranca el plazo de enterado y se avisa por correo).
6. Los alumnos dan su enterado o piden revisión. El docente responde en **Aclaraciones**, y puede **citar** al alumno.
   Los alumnos también pueden **agendar** una cita en el horario de atención que el docente publica en **Mi horario**.
7. **Control escolar → Enterados y actas:** cierra las actas. Imprime boletas o exporta a Excel desde el Panel.

## Prórrogas: subir o corregir calificaciones fuera de tiempo

1. El docente la pide desde la captura de la materia (o en **Prórrogas**), con el motivo.
2. **Control escolar → Prórrogas** la aprueba hasta una fecha (máximo 30 días) o la rechaza con respuesta. Al docente le llega un correo.
3. Mientras está vigente, el docente captura aunque la captura esté cerrada y **corrige calificaciones ya publicadas**,
   en pantalla, por Excel o con el programa. Cada corrección guarda la versión anterior en el historial,
   avisa al alumno por correo (valor anterior y nuevo) y le pide de nuevo su enterado con un plazo nuevo.
4. No sirve para actas cerradas (eso es una rectificación de control escolar) ni para calificaciones con
   revisión abierta (se responden desde la revisión).

## Horario de clases, aulas, mobiliario y tutorías

- **Horario de clases** (coordinación o control escolar): por grupo se agregan las sesiones de cada materia (días, hora, aula).
  El sistema no guarda una clase si el grupo, el docente o el aula ya están ocupados a esa hora, y dice con qué choca.
  Se consulta por grupo, por docente o por aula, y se imprime. Alumnos y docentes ven su horario; el alumno ve sus clases de hoy en su inicio.
- **Aulas y espacios** y **mobiliario e inventario** (recursos materiales): número de inventario, categoría, marca, serie,
  ubicación, resguardo, estado, fecha y costo. Cada traslado, cambio de estado o de resguardo y cada baja queda en el
  historial del bien. Se exporta a Excel y se imprime la **hoja de resguardo** de cada aula para firmar. Dirección solo consulta.
- **Tutorías** (coordinación asigna tutores por grupo o por alumno): el tutor ve a sus tutorados con su promedio, materias en
  riesgo y faltas, registra sesiones individuales o grupales con acuerdos (los ve el alumno), notas privadas (solo el tutor),
  canalización y fecha de seguimiento. El alumno ve a su tutor y puede agendarle cita. Coordinación ve cuántos alumnos
  ha atendido cada tutor y las canalizaciones.

## Evaluación docente (fin de semestre, anónima)

**Coordinación → Evaluación docente:** programa la evaluación con fecha de apertura y cierre. Mientras está abierta,
cada alumno ve en su inicio «Evalúa a tus docentes» y contesta 10 preguntas (escala 1 a 5) por cada docente que le dio
clase, más un comentario opcional.

Cómo se protege el anonimato:

- Se guardan **dos cosas separadas que no se pueden cruzar**: *quién ya evaluó qué materia* (para que lo haga una sola vez
  y medir la participación) y *contadores* por pregunta («8 alumnos marcaron 5, 2 marcaron 4…»). **No existe ningún
  registro con la respuesta de un alumno**, ni siquiera en la base de datos. Los comentarios se guardan en orden al azar.
- El alumno recibe un **comprobante** (ej. `4F2A-9C01-B7E3`). El sistema solo guarda su huella: con él coordinación puede
  confirmar que su evaluación se contó, pero nadie puede saber qué contestó.
- **El docente no ve nada.** Dirección y coordinación ven resultados solo cuando la evaluación **cierra**, y solo de
  materias con un mínimo de respuestas (5 por defecto). Si un coordinador también da clases, no ve su propia evaluación.

## Enterado del alumno y revisión de calificaciones (uso universitario)

Sustituye la lista que los profesores pasaban a firmar. **Ninguna calificación llega a definitiva sin evidencia.**

```
Capturada ─publicar─► Publicada ─(alumno: contraseña + código al correo)─► Enterado ───────┐
                          │  └─vence el plazo (solo si el periodo lo permite y hubo aviso)─► Tácito ─┤
                          └─pide revisión─► En revisión ─docente ratifica o modifica─► Publicada    ├─ cerrar acta ─► Definitiva
                                 2.ª inconformidad ─► Escalada ─coordinación resuelve─► Resuelta ───┘        └─ rectificación (nueva versión)
```

- **Alumno:** abre la materia, elige *Doy mi enterado* o *Solicito revisión* (con motivo), confirma con su contraseña
  y con un código de 6 dígitos que llega a su correo. Esto funciona como **firma electrónica simple**.
- **Evidencia de cada acuse:** lo que vio exactamente (calificación, versión, texto), huella SHA-256, fecha y hora, IP,
  navegador y método. Todo queda en una **bitácora encadenada**: si alguien altera un registro en la base de datos,
  el panel lo detecta (`python manage.py verificar_bitacora`).
- **Docente:** ya no puede editar calificaciones publicadas (ni en la web, ni en el programa, ni por la API).
  Las cambia solo respondiendo la solicitud de revisión, con respuesta motivada.
- **Control escolar:** *Panel → periodo → Enterados y actas*: ve quién falta, resuelve inconformidades escaladas,
  registra enterados presenciales (firma en papel), cierra actas y autoriza rectificaciones (quedan como versión nueva).
- **Acta cerrada:** imprimible tamaño carta, con folio, huella SHA-256 y **código QR** que lleva a `/verificar/<folio>/`,
  una página pública que confirma que el acta es auténtica sin mostrar calificaciones de nadie.
- **Plazos en días hábiles** configurables por periodo (*Administración → Periodos*). Los días inhábiles se registran
  en *Administración → Días inhábiles*.
- **Enterado tácito:** desactivado por defecto. Actívalo en el periodo solo si el reglamento de tu universidad lo prevé
  (por ejemplo, el art. 86 del Reglamento Escolar de la UAEH da por firme la calificación si no se impugna en plazo).

### Requisitos
1. **Correo de cada alumno** (columna `correo` al importar el CSV). Sin correo no pueden confirmar.
2. **Servidor de correo** (si no se configura, los correos solo se imprimen en la consola del servidor):
   ```
   ESCUELA_SMTP_SERVIDOR=smtp.gmail.com
   ESCUELA_SMTP_USUARIO=calificaciones@tuuniversidad.edu.mx
   ESCUELA_SMTP_CONTRASENA=contraseña-de-aplicación
   ESCUELA_CORREO_REMITENTE=calificaciones@tuuniversidad.edu.mx
   ```
   Los avisos de publicación salen en segundo plano. En *Enterados y actas* se ve a cuántos alumnos se avisó, cuántos
   faltan o no tienen correo, y el botón **Enviar los avisos que faltan** por si el servidor de correo falló.
3. **Revisión diaria de plazos** (aplica tácitos y detecta vencidos):
   Linux `5 0 * * * cd /opt/SistemaEscolar/servidor && venv/bin/python manage.py aplicar_plazos`;
   Windows: Programador de tareas con `venv\Scripts\python manage.py aplicar_plazos`.

## Diseño (frontend): Bootstrap + Sass + JavaScript

```
frontend/
  scss/_variables.scss   colores UPN y ajustes de Bootstrap (se aplican ANTES de compilar Bootstrap)
  scss/_marca.scss       variables CSS de marca y modo oscuro (cambiables sin recompilar)
  scss/_componentes.scss botones, barra, etiquetas de estado, captura (mixins, @each, anidación)
  scss/_compat.scss      clases de las plantillas anteriores heredando de Bootstrap con @extend
  scss/_iconos.scss      solo los íconos usados (lo genera iconos.py, no se edita a mano)
  scss/fuentes.scss      Montserrat y Nunito Sans servidas desde el propio sistema
  js/app.js              interactividad (ver abajo)
```

El resultado compilado ya viene en `servidor/core/static/core/` (CSS, JS y fuentes de iconos), así que
**el servidor no necesita Node**. Solo si cambias los `.scss` o `app.js`:

```bash
cd frontend
npm install        # una vez (Bootstrap 5.3, Bootstrap Icons, Sass)
npm run build      # compila scss/app.scss -> static/core/css/app.css y copia los JS
npm run watch      # recompila solo mientras editas
```

**Íconos:** para que el sistema sea ligero solo se incluyen los íconos de Bootstrap Icons que se usan
(unos 100 de 2 000; la fuente pesa 8 KB en lugar de 134 KB). Si usas un ícono nuevo (`bi-algo`), corre
una vez `pip install fonttools brotli` y luego `python iconos.py && npm run css` dentro de `frontend`.
La prueba `test_iconos_usados_existen` avisa si se olvidó.

**Dibujos del portal:** son archivos `.svg` en `static/core/img/portal/` (el navegador los guarda en caché);
los motivos que cambian de color con el tema siguen dentro de las plantillas en `templates/core/motivos/`.

**Qué hace `app.js`:** modo claro/oscuro recordado · avisos flotantes (toasts) · validación de formularios
sin enviar · botón "Enviando…" que evita doble envío · ver/ocultar contraseña · campos que aparecen según
la opción elegida · filtro instantáneo de tablas · ventana de confirmación (en lugar de `confirm()`) ·
sección de seguimiento que se actualiza sola cada minuto · **captura de calificaciones con validación en vivo,
promedio/reprobados al momento, Enter/↓ para avanzar, Ctrl+S y guardado sin recargar la página** ·
saludo según la hora · menú desplegable en teléfonos.

## Respaldo (obligatorio)
Toda la información está en `servidor/db.sqlite3`. No lo copies con el sistema encendido; usa:

```bash
python manage.py respaldar          # crea respaldos/escuela_FECHA.sqlite3 y conserva los últimos 30
```
En Windows programa `servidor/respaldar.bat` diario en el **Programador de tareas**; en Linux, con `cron`:
`0 23 * * * cd /opt/SistemaEscolar/servidor && venv/bin/python manage.py respaldar`.
Copia además la carpeta `respaldos/` a una USB o a la nube cada semana.
Para restaurar: `python manage.py restaurar --lista` y luego `python manage.py restaurar <archivo> --si`
(comprueba el respaldo y guarda antes la base actual). Si el sistema se cae, sigue
[`servidor/despliegue/SI_SE_CAE.md`](servidor/despliegue/SI_SE_CAE.md).

## Seguridad incluida
- 5 intentos fallidos de contraseña bloquean esa cuenta 15 minutos (web, administración y programa).
- **Panel → Restablecer contraseña** genera una nueva y quita el bloqueo.
- Las sesiones web se cierran al cerrar el navegador (PC compartidas); las del programa caducan tras 30 días sin uso.
- La clave secreta se genera sola por instalación en `servidor/clave_secreta.txt`: no la compartas ni la subas a GitHub
  (ya está en `.gitignore` junto con la base de datos).
- `datos_demo` se niega a correr en producción para no crear `admin/admin123`.
- Contraseñas de al menos 8 caracteres, no comunes; política CSP, llaves del programa guardadas como huella,
  CSV sin fórmulas y evidencia con la IP real. Detalle de la auditoría y lista para publicar: **[SEGURIDAD.md](SEGURIDAD.md)**.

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
  core/models.py       ciclos, periodos, grupos, materias, docentes, alumnos, calificaciones, roles,
                       horarios de atención, citas, trámites
  core/roles.py        roles del personal y qué puede hacer cada uno (un solo lugar para los permisos)
  core/servicios.py    reglas de captura (rango 5–10, permisos, captura cerrada) y cálculo de promedios
  core/excel.py        plantilla .xlsx por docente, lectura con vista previa y guardado
  core/prorrogas.py    prórrogas: solicitar, aprobar, corregir publicadas con versión y aviso
  core/horarios.py     horario de clases y revisión de empalmes (grupo, docente, aula)
  core/views_recursos.py horario de clases, aulas, inventario y tutorías (lado administrativo)
  core/citas.py        espacios libres del horario de atención, agendar, confirmar, reprogramar
  core/flujo.py        enterado, revisiones, actas con folio y QR, bitácora encadenada
  core/views_alumno.py portal del alumno: inicio, calificaciones, historial, trámites, citas
  core/views_maestro.py panel del docente: materias, Excel, aclaraciones, horario
  core/views_gestion.py panel por rol: personal, alumnos, trámites, periodos, asignaciones, revisiones…
  core/api.py          API que usa el programa de escritorio (token por equipo; v2 agrega Excel)
escritorio/
  app_maestros.py      interfaz Tkinter
  cliente_api.py       conexión con el servidor y envíos pendientes sin internet
```
