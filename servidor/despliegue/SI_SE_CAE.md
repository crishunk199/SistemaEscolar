# Qué hacer si se cae el sistema

Guía para la persona encargada del sistema en la Unidad. Va de lo más sencillo a lo más grave:
sigue los pasos en orden y detente en cuanto el sistema vuelva a funcionar.

> **Regla de oro:** antes de cambiar o borrar algo, haz un respaldo (`python manage.py respaldar`).
> Ningún paso de esta guía borra calificaciones; si algo pide borrar la carpeta `/datos`, **no lo hagas**.

Llena esta tabla una vez y tenla impresa junto al servidor:

| Qué | Dato |
|---|---|
| Dirección del sistema | `https://__________________` |
| Dónde corre (Coolify / PC de la escuela) | __________________ |
| Quién tiene acceso a Coolify o a la PC | __________________ |
| Dónde se guardan las copias externas de los respaldos | __________________ |
| A quién avisar en la Dirección | __________________ |

---

## Paso 0. ¿Se cayó para todos o solo para una persona?

1. Abre desde **el celular con datos móviles** (no con el wifi de la escuela): `https://tu-dominio/salud/`
   - Responde `{"ok": true}` → **el sistema funciona.** El problema es la red o el equipo de esa persona
     (prueba otro navegador, borra caché, revisa el wifi). Si es una contraseña o un bloqueo, ve al **Caso 6**.
   - Responde `{"ok": false}` → el sistema corre pero **la base de datos no responde**: ve al **Caso 3**.
   - No carga nada o sale un error de Cloudflare → ve al **Caso 1**.
   - Sale «Error del servidor» → ve al **Caso 2**.

Si tienes un monitor como UptimeRobot vigilando `/salud/`, te avisará por correo antes de que alguien llame.

---

## Caso 1. La página no abre para nadie

**Causas típicas:** se fue la luz o el internet donde está el servidor, se apagó el servidor o se detuvo
el contenedor.

1. Revisa que el servidor tenga luz e internet (desde ese lugar abre cualquier página).
2. **Con Coolify:** entra a Coolify → proyecto `SistemaEscolar` → recurso del sistema.
   - Si dice *Exited* o *Unhealthy*, pulsa **Restart**. Espera 1 minuto y repite el Paso 0.
   - Si sigue igual, abre **Logs** y busca la última línea con `Error` o `Traceback`; anótala.
3. **En la PC de la escuela (Windows):** abre `iniciar_servidor.bat` de nuevo. Si la ventana se cierra
   sola, ábrela desde una terminal (`cmd`) para poder leer el error.
4. **Si usas Cloudflare Tunnel:** en el panel de Cloudflare → *Zero Trust → Networks → Tunnels*, el túnel
   debe decir *Healthy*. Si dice *Down*, reinicia el servicio `cloudflared` en el servidor.

## Caso 2. Abre, pero sale «Error del servidor» (error 500)

1. Busca el detalle en `/datos/logs/errores.log` (en Coolify también en **Logs**). La última entrada dice
   en qué página y por qué falló.
2. **Si empezó justo después de una actualización:** regresa a la versión anterior. En Coolify, pestaña
   **Deployments** (o **Rollback**), elige el despliegue anterior que funcionaba y vuelve a desplegarlo.
   Esto **no** toca la base de datos (está en el volumen `/datos`).
3. Si solo falla una página y el resto funciona, el sistema puede seguir en uso; reporta el error
   con la línea del registro para corregirlo con calma.

## Caso 3. `/salud/` responde `{"ok": false}` (la base de datos no responde)

1. **¿Disco lleno?** En la Terminal del servidor: `df -h`. Si el disco está al 100 %, borra archivos que no
   sean del sistema (imágenes viejas de Docker: `docker image prune`) y **nunca** la carpeta `/datos`.
2. Reinicia el recurso (Caso 1, paso 2).
3. Si sigue fallando, comprueba la base en la **Terminal** del recurso:
   ```bash
   python -c "import sqlite3; print(sqlite3.connect('/datos/db.sqlite3').execute('PRAGMA integrity_check').fetchone())"
   ```
   Si no dice `('ok',)`, la base está dañada: ve al **Caso 4**.

## Caso 4. Hay que volver a un respaldo

Úsalo si la base se dañó o si se borró o alteró información por error. **Lo que se capturó después del
respaldo se pierde**, así que avisa antes a los docentes para que lo revisen.

En la **Terminal** del recurso (Coolify) o en la carpeta `servidor` (Windows, con `venv\Scripts\python`):

```bash
python manage.py restaurar --lista                       # muestra los respaldos, el más reciente arriba
python manage.py restaurar /datos/respaldos/escuela_2026-12-20_0200.sqlite3 --si
```

- El comando **primero comprueba** que el respaldo esté sano; si está dañado se detiene sin cambiar nada.
  Prueba entonces con el anterior.
- **Antes de reemplazar** guarda la base actual como `antes_de_restaurar_<fecha>.sqlite3`. Si te equivocaste
  de respaldo, se deshace restaurando ese archivo.
- Después reinicia el recurso y repite el Paso 0.

## Caso 5. Se perdió el servidor completo

Se puede rehacer en otra máquina con un respaldo **y** el archivo `clave_secreta.txt` (ambos están en
`/datos/respaldos` y en la copia externa de `--copiar-a`).

1. Crea el recurso de nuevo siguiendo `COOLIFY.md` (pasos 1 a 4), con el **mismo volumen** `/datos`.
2. Antes del primer arranque, copia al volumen el respaldo como `/datos/db.sqlite3` y `clave_secreta.txt`
   como `/datos/clave_secreta.txt` (o usa `python manage.py restaurar` una vez que arranque).
3. Despliega y repite el Paso 0. Vuelve a programar el respaldo diario (`COOLIFY.md`, paso 6).

## Caso 6. El sistema funciona pero alguien no puede entrar

- **Olvidó la contraseña o está bloqueado** (5 intentos fallidos bloquean 15 minutos): en el sistema,
  **Panel → Restablecer contraseña** genera una nueva y quita el bloqueo.
- **Nadie de la Dirección puede entrar:** en la Terminal, `python manage.py createsuperuser` crea una cuenta
  de administración nueva sin tocar los datos.

---

## Mientras se arregla

- **Docentes con el programa de escritorio:** pueden seguir capturando. Las calificaciones quedan guardadas
  en su equipo (`pendientes.json` dentro de la carpeta `SistemaEscolar` de su usuario) y se envían solas
  cuando el sistema vuelve. **No deben desinstalar el programa ni borrar esa carpeta.** Si alguna no se pudo
  enviar porque alguien la cambió mientras tanto, queda en `rechazados.json` para revisarla.
- **Alumnos:** las calificaciones no se pierden; avísales por los medios de la escuela que el sistema
  volverá y cuándo.
- **Después:** anota qué pasó, cuánto duró y qué se hizo. Si hubo pérdida de datos personales, informa a la
  Dirección: la ley de datos personales pide documentar los incidentes de seguridad.

## Para que no vuelva a pasar

- Respaldo diario programado y **una copia fuera del servidor** (`--copiar-a`). Revisa cada mes que la
  carpeta tenga respaldos recientes.
- Un monitor gratuito sobre `https://tu-dominio/salud/` y `ESCUELA_CORREO_ERRORES` con tu correo.
- Una vez por semestre, practica el Caso 4 en una copia de prueba para confirmar que los respaldos sirven.
