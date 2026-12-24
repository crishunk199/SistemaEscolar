# Seguridad del Sistema Escolar

Auditoría del 12 de diciembre de 2026: revisión manual del código, `manage.py check --deploy`,
Bandit (análisis estático), pip-audit (dependencias con fallas conocidas) y un script de ataque
que intentó explotar cada hallazgo antes y después del parche.

## Hallazgos y parches

| # | Riesgo | Qué podía pasar | Parche |
|---|--------|-----------------|--------|
| 1 | **Alto** | `requirements.txt` permitía versiones de Django con 45 fallas conocidas y waitress con 2 | Versiones mínimas corregidas: Django ≥ 5.2.17 (LTS) / ≥ 6.1.4, waitress ≥ 3.0.2. `pip-audit`: 0 fallas |
| 2 | **Alto** | Un usuario de personal (secretaria, coordinación) podía restablecer la contraseña de otro personal o del director y entrar con su cuenta | Solo el administrador general restablece cuentas de personal; los intentos negados quedan en la bitácora |
| 3 | **Alto** | En el *enterado* se podía adivinar la contraseña del alumno sin límite (por ejemplo con la sesión abierta en una PC de la escuela) | El mismo bloqueo del inicio de sesión: 5 intentos fallidos → 15 minutos |
| 4 | **Alto** | `DEBUG` quedaba encendido si no se configuraba: ante un error mostraba código y configuración | Apagado por defecto; solo se enciende solo con `runserver` (desarrollo) |
| 5 | Medio | Un CSV exportado podía ejecutar fórmulas en Excel (`=HYPERLINK(...)`) escritas en nombres u observaciones | Toda celda que empieza con `= + - @` se exporta como texto, en el servidor y en el programa de maestros |
| 6 | Medio | Las llaves del programa de escritorio se guardaban tal cual: quien copiara la base podía hacerse pasar por maestros | Se guarda solo su huella SHA-256 (las existentes se convirtieron con una migración); máximo 10 sesiones por usuario; las caducadas se borran |
| 7 | Medio | La IP que se guarda como evidencia del enterado se podía falsificar con el encabezado `X-Forwarded-For` | Solo se cree a ese encabezado si viene del proxy local (Nginx/Cloudflare, `ESCUELA_PROXIES`) |
| 8 | Medio | Sin Content-Security-Policy: un XSS podía cargar scripts de otros sitios | CSP con *nonce* por página, Permissions-Policy, COOP/CORP, y `no-store` en las páginas con datos personales |
| 9 | Medio | Se aceptaban contraseñas como `123456` | Validadores de Django: mínimo 8, no comunes, no solo números, no parecidas al usuario |
| 10 | Medio | Se podían pedir códigos por correo sin límite (llenar el buzón, gastar el SMTP) | 15 códigos por hora y 30 s antes de reenviar el mismo |
| 11 | Bajo | Se aceptaban 99 999 faltas | Faltas entre 0 y 999 en servidor y escritorio |
| 12 | Bajo | `clave_secreta.txt` era legible por otros usuarios del servidor | Permisos 600 (se corrigen solos al arrancar) |
| 13 | Bajo | El programa de escritorio abría cualquier esquema de URL (`file://`) y no avisaba al usar `http://` por internet | Solo `http/https`; aviso si la contraseña viajaría sin cifrado fuera de la red de la escuela |
| 14 | Bajo | El túnel público de prueba exponía `admin/admin123` | `probar_en_internet.sh` pone contraseñas al azar y las muestra en pantalla |

Ya estaba bien y se comprobó: cada alumno solo ve lo suyo, un maestro no ve grupos ajenos
(pruebas de IDOR), CSRF, X-Frame-Options, bloqueo de inicio de sesión, bitácora encadenada.

Las pruebas `PruebasSeguridad` en `servidor/core/tests.py` repiten cada ataque; corre
`python manage.py test core` después de cualquier cambio.

### Revisión del 19 de diciembre de 2026
- **Matriz de acceso** (`PruebasMatrizAcceso`): entra con los 8 tipos de usuario (administrador,
  dirección, control escolar, coordinación, recursos materiales, docente, alumno y sin sesión) a
  todas las páginas y comprueba que solo los roles autorizados las abren. Si se agrega una ruta
  nueva sin declarar quién la puede ver, la prueba falla. No se encontraron accesos indebidos.
- **Respaldos**: el respaldo de prueba copiaba un archivo vacío sin que nadie lo notara. Ahora cada
  respaldo se comprueba (`integrity_check` y conteo de calificaciones) antes de borrar los viejos,
  guarda también `clave_secreta.txt` y con `--copiar-a` deja otra copia fuera del servidor.
- **Programa de maestros**: `escritorio/pruebas_cliente.py` comprueba que una captura sin internet
  se conserva, se envía al volver la conexión, se reintenta ante errores temporales y se respalda
  si el servidor la rechaza.
- **Registro de errores** en `<ESCUELA_DATOS>/logs/errores.log` (rotado) y aviso por correo opcional
  (`ESCUELA_CORREO_ERRORES`). Ruta `/salud/` para Coolify y monitores externos.
- **Capturas sin internet**: el programa manda la hora de la captura; si la calificación cambió en el
  sistema después de esa hora, el servidor no la sobrescribe y el programa avisa y guarda una copia.
- **Excel**: antes de abrirlo se revisa su tamaño descomprimido (bomba zip) y se lee con `defusedxml`.
  Solo se recorren las primeras 2,000 filas y 50 columnas de cada hoja: una celda perdida muy lejos no traba el servidor.
- **Actas**: no se cierran mientras falte el enterado de un alumno que cambió de grupo o de ciclo.
- **Correos que fallan**: quedan en el registro de errores (sin el código ni la dirección completa) y el alumno no se
  marca como notificado, así que no cuenta para el enterado tácito.
- **Datos de alumnos**: la bitácora guarda el antes y el después de nombre, grupo y correo (de CURP y tutor, solo que
  cambiaron). Si cambia el correo se avisa al anterior. Esto deja evidencia; no impide que control escolar lo cambie.
- **Parámetros inválidos en la URL** (`?asignacion=abc`) ya no provocan errores 500 (5 lugares corregidos).
- **Rendimiento**: páginas comprimidas con gzip; CSS, JS, letras e íconos servidos por WhiteNoise
  comprimidos y con caché de un año (nombres con huella). Boletas de un grupo: de 3 consultas por alumno
  a 11 en total.
- **Revisión automática en GitHub** (`.github/workflows/pruebas.yml`): en cada cambio y cada lunes
  corre las pruebas, `pip-audit`, `check --deploy` y revisa que no falten migraciones.

## Lista para publicar en internet

- [ ] `ESCUELA_HOSTS=calificaciones.tuescuela.edu.mx` (sin esto acepta cualquier dominio)
- [ ] `ESCUELA_HTTPS=1` cuando ya tengas https (cookies seguras y HSTS)
- [ ] Nunca `ESCUELA_DEBUG=1` en el servidor real
- [ ] Correo real (`ESCUELA_SMTP_*`) para los códigos del enterado
- [ ] Cambiar la contraseña de `admin` y no usar `datos_demo`
- [ ] Respaldo diario: `python manage.py respaldar --copiar-a <carpeta fuera del servidor>` (guarda la base y `clave_secreta.txt`)
- [ ] Cada mes: `pip install -U -r requirements.txt` y `pip-audit -r requirements.txt`
- [ ] Cada semana: `python manage.py verificar_bitacora`
