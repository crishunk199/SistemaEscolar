"""
Conexión del programa de escritorio con el servidor del Sistema Escolar.
Solo usa la biblioteca estándar de Python (no hay que instalar nada extra).
"""
import json
import os
import socket
import sys
import time
import ipaddress
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def carpeta_datos():
    """Carpeta donde se guarda la configuración y los envíos pendientes."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home()))
    else:
        base = Path.home() / ".config"
    d = base / "SistemaEscolar"
    d.mkdir(parents=True, exist_ok=True)
    return d


ARCHIVO_CONFIG = carpeta_datos() / "config.json"
ARCHIVO_PENDIENTES = carpeta_datos() / "pendientes.json"


def leer_json(ruta, defecto):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return defecto


def escribir_json(ruta, datos):
    tmp = Path(str(ruta) + ".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(ruta)


def es_red_local(host):
    """True para localhost y direcciones de la red de la escuela (192.168.x.x, 10.x.x.x, ...)."""
    if host in ("localhost",) or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback
    except ValueError:
        return False


def celda_csv(valor):
    """Evita que Excel ejecute fórmulas escritas en una celda (=, +, -, @)."""
    texto = "" if valor is None else str(valor)
    if texto.startswith(("=", "+", "-", "@", "\t", "\r")) and not texto.replace(".", "", 1).lstrip("-+").isdigit():
        return "'" + texto
    return texto


class SinConexion(Exception):
    """No se pudo llegar al servidor (sin internet o servidor apagado)."""


class ErrorServidor(Exception):
    def __init__(self, mensaje, status=None):
        super().__init__(mensaje)
        self.status = status


class Cliente:
    def __init__(self, url_servidor, token=None, tiempo_espera=15):
        url = url_servidor.strip().rstrip("/")
        partes = urllib.parse.urlsplit(url)
        # solo http(s): nunca file:// ni otros esquemas (Bandit B310)
        if partes.scheme not in ("http", "https") or not partes.hostname:
            raise ErrorServidor("La dirección debe empezar con https:// (o http:// dentro de la escuela)")
        self.url = url
        self.sin_cifrado = partes.scheme == "http" and not es_red_local(partes.hostname)
        self.token = token
        self.tiempo_espera = tiempo_espera

    def _pedir(self, metodo, ruta, datos=None):
        cuerpo = json.dumps(datos).encode("utf-8") if datos is not None else None
        req = urllib.request.Request(self.url + ruta, data=cuerpo, method=metodo)
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", "SistemaEscolar-Escritorio/1.0")
        if self.token:
            req.add_header("Authorization", f"Token {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=self.tiempo_espera) as r:  # nosec B310 - esquema validado (solo http/https) en __init__
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode("utf-8")).get("error", str(e))
            except Exception:
                msg = f"El servidor respondió con error {e.code}"
            raise ErrorServidor(msg, e.code)
        except (urllib.error.URLError, socket.timeout, ConnectionError, OSError) as e:
            raise SinConexion(f"No hay conexión con el servidor ({getattr(e, 'reason', e)})")
        except json.JSONDecodeError:
            raise ErrorServidor("La dirección no parece ser un Sistema Escolar")

    # --- llamadas de la API
    def estado(self):
        return self._pedir("GET", "/api/estado")

    def entrar(self, usuario, contrasena):
        r = self._pedir("POST", "/api/login", {
            "usuario": usuario, "contrasena": contrasena, "equipo": socket.gethostname(),
        })
        self.token = r["token"]
        return r

    def salir(self):
        try:
            self._pedir("POST", "/api/logout", {})
        finally:
            self.token = None

    def mis_clases(self):
        return self._pedir("GET", "/api/mis-clases")

    def lista(self, asignacion_id, periodo_id):
        return self._pedir("GET", f"/api/calificaciones/{asignacion_id}/{periodo_id}")

    def _pedir_archivo(self, ruta):
        """GET que devuelve bytes (por ejemplo la plantilla de Excel)."""
        req = urllib.request.Request(self.url + ruta, method="GET")
        req.add_header("User-Agent", "SistemaEscolar-Escritorio/1.0")
        if self.token:
            req.add_header("Authorization", f"Token {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=max(self.tiempo_espera, 60)) as r:  # nosec B310 - esquema validado en __init__
                return r.read()
        except urllib.error.HTTPError as e:
            cuerpo = e.read()
            if e.code == 404 and b"error" not in cuerpo:
                raise ErrorServidor("El servidor es de una versión anterior: actualízalo para usar Excel.", 404)
            try:
                msg = json.loads(cuerpo.decode("utf-8")).get("error", str(e))
            except Exception:
                msg = f"El servidor respondió con error {e.code}"
            raise ErrorServidor(msg, e.code)
        except (urllib.error.URLError, socket.timeout, ConnectionError, OSError) as e:
            raise SinConexion(f"No hay conexión con el servidor ({getattr(e, 'reason', e)})")

    def excel_plantilla(self, periodo_id, asignacion_id=None):
        extra = f"?asignacion={int(asignacion_id)}" if asignacion_id else ""
        return self._pedir_archivo(f"/api/excel/plantilla/{int(periodo_id)}{extra}")

    def excel_importar(self, contenido, aplicar=False):
        """Sube el .xlsx: sin aplicar devuelve la vista previa; con aplicar=True guarda."""
        import base64
        return self._pedir("POST", "/api/excel/importar",
                           {"archivo": base64.b64encode(contenido).decode("ascii"), "aplicar": bool(aplicar)})

    def guardar(self, asignacion_id, periodo_id, calificaciones, capturado_en=None):
        datos = {"calificaciones": calificaciones}
        if capturado_en is not None:
            # captura hecha sin internet: el servidor no pisa cambios hechos después de esta hora
            datos["capturado_en"] = capturado_en
        return self._pedir("POST", f"/api/calificaciones/{asignacion_id}/{periodo_id}", datos)


# --- Envíos pendientes (cuando se cae el internet)

def pendientes():
    return leer_json(ARCHIVO_PENDIENTES, [])


def _es_mio(p, usuario, servidor):
    return p.get("usuario") == usuario and p.get("servidor") == servidor


def pendiente_de(usuario, servidor, asignacion_id, periodo_id):
    """La captura guardada en la PC para esa lista, si existe."""
    for p in pendientes():
        if _es_mio(p, usuario, servidor) and p["asignacion_id"] == asignacion_id and p["periodo_id"] == periodo_id:
            return p
    return None


def agregar_pendiente(usuario, servidor, asignacion_id, periodo_id, descripcion, calificaciones):
    lista = [p for p in pendientes()
             if not (_es_mio(p, usuario, servidor)
                     and p["asignacion_id"] == asignacion_id and p["periodo_id"] == periodo_id)]
    lista.append({
        "usuario": usuario, "servidor": servidor,
        "asignacion_id": asignacion_id, "periodo_id": periodo_id, "descripcion": descripcion,
        "calificaciones": calificaciones, "fecha": time.strftime("%Y-%m-%d %H:%M"),
        "capturado_en": time.time(),
    })
    escribir_json(ARCHIVO_PENDIENTES, lista)


def pendientes_de(usuario, servidor):
    return [p for p in pendientes() if _es_mio(p, usuario, servidor)]


def enviar_pendientes(cliente, usuario):
    """
    Manda las capturas pendientes de ESTE maestro. Las de otros maestros que usaron la misma PC
    se conservan hasta que ellos entren. Devuelve (enviados, quedan_mios, mensajes).
    """
    enviados, mensajes, conservar = 0, [], []
    for p in pendientes():
        if not _es_mio(p, usuario, cliente.url):
            conservar.append(p)
            continue
        try:
            r = cliente.guardar(p["asignacion_id"], p["periodo_id"], p["calificaciones"], p.get("capturado_en"))
            enviados += 1
            msg = f"{p['descripcion']}: {r['guardadas']} guardadas"
            if r.get("errores"):
                conflictos = [e for e in r["errores"] if e.get("conflicto")]
                msg += f", {len(r['errores'])} sin guardar"
                if conflictos:
                    msg += (f" ({len(conflictos)} porque alguien las cambió en el sistema después de tu captura;"
                            " revisa esa lista)")
                # lo que el servidor no aceptó se guarda aparte para no perderlo
                _respaldar_rechazado(dict(p, rechazo=r["errores"]))
                msg += f". Copia en {ARCHIVO_RECHAZADOS.name}"
            mensajes.append(msg)
        except SinConexion:
            conservar.append(p)
        except ErrorServidor as e:
            if e.status in (401, 429) or (e.status or 500) >= 500:
                conservar.append(p)          # problema temporal: se reintenta después
            else:
                # rechazo definitivo (p. ej. captura cerrada): se guarda copia para no perder datos
                p["rechazo"] = str(e)
                _respaldar_rechazado(p)
                mensajes.append(f"{p['descripcion']}: NO se pudo enviar ({e}). Se guardó una copia en {ARCHIVO_RECHAZADOS.name}")
    escribir_json(ARCHIVO_PENDIENTES, conservar)
    return enviados, len([p for p in conservar if _es_mio(p, usuario, cliente.url)]), mensajes


ARCHIVO_RECHAZADOS = carpeta_datos() / "rechazados.json"


def _respaldar_rechazado(p):
    lista = leer_json(ARCHIVO_RECHAZADOS, [])
    lista.append(p)
    escribir_json(ARCHIVO_RECHAZADOS, lista)
