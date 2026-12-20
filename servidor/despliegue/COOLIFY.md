# Publicar el Sistema Escolar con Coolify

Coolify construye la imagen con el `Dockerfile` de la carpeta `servidor/` y la publica detrás de su
proxy (Traefik). Si usas Cloudflare Tunnel con una ruta comodín (`*.tudominio` → `http://localhost:80`),
no hace falta crear rutas nuevas en Cloudflare.

## 1. Crear el recurso
1. **Projects → + New** → nombre `SistemaEscolar` → entorno `production`.
2. **+ New Resource → Public Repository** (o *Private Repository* con la GitHub App si el repo es privado).
3. Repositorio: `https://github.com/crishunk199/SistemaEscolar` · rama `main`.
4. **Build Pack: Dockerfile** · **Base Directory: `/servidor`** · **Ports Exposes: `8000`**.
5. **No** pongas nada en *Ports Mappings*: el contenedor solo debe recibir tráfico a través del proxy.

## 2. Dominio
- **Domains:** `https://escolar.tudominio`
- Con Cloudflare Tunnel en `http://localhost:80`, en la página **Domains** pon
  **Redirect HTTP to HTTPS = Disabled** (el https lo pone Cloudflare; si no, hay un ciclo de redirecciones).

## 3. Volumen persistente (¡obligatorio!)
**Persistent Storage → + Add → Volume Mount**
- Name: `escolar-datos`
- Destination Path: `/datos`

Ahí quedan `db.sqlite3`, la caché, `clave_secreta.txt` y la carpeta `respaldos/`.
Sin este volumen, **cada despliegue borra todas las calificaciones**.

## 4. Variables de entorno
| Variable | Valor | Para qué |
|---|---|---|
| `ESCUELA_HOSTS` | `escolar.tudominio` | Dominio permitido (y origen CSRF https) |
| `ESCUELA_HTTPS` | `1` | Cookies seguras y HSTS |
| `ESCUELA_SECRET_KEY` | texto largo al azar | Clave de Django (márcala como *secreta*) |
| `ESCUELA_PROXIES` | `127.0.0.1,::1,172.16.0.0/12,10.0.0.0/8` | La IP real del alumno llega desde la red interna de Docker |
| `ESCUELA_NOMBRE`, `ESCUELA_SIGLAS`, colores… | los de tu escuela | Personalización |

`ESCUELA_DATOS=/datos` y `ESCUELA_PROXY_WAITRESS=*` ya vienen puestos en el `Dockerfile`.

Para generar la clave secreta en el servidor:
```bash
python3 -c "import secrets; print(secrets.token_urlsafe(50))"
```

## 5. Primer arranque
Dale **Deploy**. Al arrancar, `servir.py` aplica migraciones, junta los archivos estáticos y arranca Gunicorn
con un proceso por núcleo (hasta 4, unos 100 MB de memoria cada uno). En un servidor de 1 GB de RAM pon
`ESCUELA_PROCESOS=2`.
Para crear el administrador o datos de prueba, abre **Terminal** del recurso en Coolify:
```bash
python manage.py createsuperuser
python manage.py datos_demo --forzar      # solo para pruebas
```

## 6. Respaldos de la base de datos
En **Scheduled Tasks** del recurso agrega una tarea diaria:
- Command: `python manage.py respaldar`
- Frequency: `0 2 * * *`

Los respaldos quedan en `/datos/respaldos` (dentro del volumen), junto con `clave_secreta.txt`. Cada uno se
comprueba antes de borrar los viejos. Cópialos también fuera del servidor: si montas otro volumen o una
unidad de red, usa `python manage.py respaldar --copiar-a /ruta/de/esa/unidad`.

## 7. Errores y salud del sistema
- **Registro de errores**: cada error del servidor queda en `/datos/logs/errores.log` (dentro del volumen) y
  también aparece en **Logs** del recurso. Para recibir un correo cuando algo falle, agrega
  `ESCUELA_CORREO_ERRORES=tu_correo@upn.mx` (requiere el correo SMTP configurado).
- **Salud**: la imagen trae un *healthcheck* que consulta `/salud/` cada minuto; si el sistema o la base
  dejan de responder tres veces seguidas, Coolify lo marca como no sano y lo reinicia. Puedes usar la misma
  dirección (`https://tu-dominio/salud/`) en un monitor gratuito como UptimeRobot para que te avise si se cae.

## 8. Si se cae
Sigue la guía [`SI_SE_CAE.md`](SI_SE_CAE.md): revisar, reiniciar, regresar a la versión anterior o
restaurar un respaldo con `python manage.py restaurar`.
