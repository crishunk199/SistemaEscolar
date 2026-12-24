"""
Calificaciones por Excel para docentes.

    plantilla()  -> libro .xlsx con una hoja por materia-grupo (o solo una), listo para llenar:
                    columnas bloqueadas salvo Calificación, Faltas y Observaciones, validación 5-10,
                    y las filas ya publicadas en gris (no se cambian por aquí).
    leer()       -> lee el libro (la plantilla o una hoja propia con columnas matrícula/calificación)
                    y arma una vista previa renglón por renglón SIN guardar nada.
    aplicar()    -> guarda la vista previa ya revisada con la misma regla que la captura en pantalla.

Una celda vacía en Excel significa «no cambiar», nunca «borrar».
"""
import io
import zipfile
from decimal import Decimal
from xml.etree.ElementTree import ParseError

from django.conf import settings

from .models import Alumno
from .servicios import ErrorCaptura, _a_decimal, asignaciones_de, guardar_calificaciones, lista_captura

HOJA_SISTEMA = "_sistema"
FILA_ENCABEZADO = 4
COLUMNAS = ["id", "Matrícula", "Alumno", "Calificación", "Faltas", "Observaciones", "Estado"]
TAMANO_MAXIMO = 2 * 1024 * 1024
TAMANO_DESCOMPRIMIDO_MAXIMO = 20 * 1024 * 1024  # holgado: un libro con todos los grupos pesa unos cuantos MB
PIEZAS_MAXIMAS = 500
# Hasta dónde se lee cada hoja. Una celda suelta muy abajo o muy a la derecha (basta un formato aplicado por
# accidente) haría recorrer millones de celdas vacías y trabaría el servidor.
FILAS_MAXIMAS = 2000
COLUMNAS_MAXIMAS = 50


class ErrorExcel(Exception):
    pass


def _nombre_hoja(asig, usados):
    base = f"{asig.materia.nombre[:22]} {asig.grupo.grado}{asig.grupo.letra}"
    for c in '[]:*?/\\':
        base = base.replace(c, " ")
    nombre, n = base[:31], 2
    while nombre.lower() in usados:
        sufijo = f" ({n})"
        nombre, n = base[:31 - len(sufijo)] + sufijo, n + 1
    usados.add(nombre.lower())
    return nombre


def plantilla(user, periodo, asignaciones):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill, Protection
    from openpyxl.worksheet.datavalidation import DataValidation

    barro, gris = "4A2418", "E7E2DA"
    libro = Workbook()
    libro.remove(libro.active)
    sistema = libro.create_sheet(HOJA_SISTEMA)
    sistema.append(["hoja", "asignacion_id", "periodo_id", "version"])
    usados = set()
    for asig in asignaciones:
        ws = libro.create_sheet(_nombre_hoja(asig, usados))
        sistema.append([ws.title, asig.id, periodo.id, 1])
        ws["A1"] = f"{asig.materia.nombre} · Grupo {asig.grupo} · {periodo.nombre} ({periodo.ciclo})"
        ws["A1"].font = Font(bold=True, size=13, color=barro)
        ws["A2"] = ("Llena solo Calificación (5 a 10), Faltas y Observaciones. Las filas en gris ya están publicadas "
                    "y no se cambian aquí. Una celda vacía no borra nada. Sube el archivo en «Subir Excel».")
        ws["A2"].font = Font(italic=True, size=9, color="6B5A50")
        for col, titulo in enumerate(COLUMNAS, start=1):
            c = ws.cell(row=FILA_ENCABEZADO, column=col, value=titulo)
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=barro)
            c.alignment = Alignment(horizontal="center")
        filas = lista_captura(asig, periodo, user)
        for i, f in enumerate(filas, start=FILA_ENCABEZADO + 1):
            valor = Decimal(f["valor"]) if f["valor"] else None
            ws.append([f["alumno_id"], f["matricula"], f["nombre"], float(valor) if valor is not None else None,
                       f["faltas"] if f["valor"] else None, f["observaciones"] or None, f["estado_texto"]])
            for col in (4, 5, 6):
                ws.cell(row=i, column=col).protection = Protection(locked=bool(f["bloqueada"]))
            if f["bloqueada"]:
                for col in range(1, 8):
                    ws.cell(row=i, column=col).fill = PatternFill("solid", fgColor=gris)
            else:
                for col in (4, 5, 6):
                    ws.cell(row=i, column=col).fill = PatternFill("solid", fgColor="FFFFFF")
            ws.cell(row=i, column=4).number_format = "0.0"
        ultima = FILA_ENCABEZADO + max(len(filas), 1)
        dv_cal = DataValidation(type="decimal", operator="between", formula1="5", formula2="10", allow_blank=True,
                                showErrorMessage=True, errorTitle="Calificación", error="Escribe un número de 5 a 10")
        dv_fal = DataValidation(type="whole", operator="between", formula1="0", formula2="999", allow_blank=True,
                                showErrorMessage=True, errorTitle="Faltas", error="Escribe un número entero de 0 a 999")
        ws.add_data_validation(dv_cal)
        ws.add_data_validation(dv_fal)
        dv_cal.add(f"D{FILA_ENCABEZADO + 1}:D{ultima}")
        dv_fal.add(f"E{FILA_ENCABEZADO + 1}:E{ultima}")
        for col, ancho in zip("ABCDEFG", (6, 13, 38, 13, 9, 40, 30)):
            ws.column_dimensions[col].width = ancho
        ws.column_dimensions["A"].hidden = True  # id interno del alumno
        ws.freeze_panes = f"D{FILA_ENCABEZADO + 1}"
        ws.protection.sheet = True  # sin contraseña: evita mover columnas por accidente
        ws.protection.formatColumns = False
        ws.sheet_properties.tabColor = "9C3E25"
        ws.cell(row=ultima + 2, column=3, value=f"{settings.NOMBRE_ESCUELA} · plantilla generada por el sistema").font = \
            Font(size=8, color="9C8B80")
    sistema.sheet_state = "hidden"
    if not asignaciones:
        libro.create_sheet("Sin materias")
    buf = io.BytesIO()
    libro.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- lectura

def _texto(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _encabezados(ws):
    """Busca la fila de encabezados (plantilla del sistema u hoja propia del docente)."""
    claves = {"matricula": "matricula", "matrícula": "matricula", "id": "id", "calificacion": "valor",
              "calificación": "valor", "calif": "valor", "faltas": "faltas", "observaciones": "observaciones",
              "obs": "observaciones"}
    for n, fila in enumerate(ws.iter_rows(min_row=1, max_row=12, max_col=COLUMNAS_MAXIMAS, values_only=True), start=1):
        mapa = {}
        for col, v in enumerate(fila):
            k = claves.get(_texto(v).lower())
            if k and k not in mapa:
                mapa[k] = col
        if "valor" in mapa and ("matricula" in mapa or "id" in mapa):
            return n, mapa
    return None, None


def _abrir(contenido):
    from openpyxl import load_workbook
    if len(contenido) > TAMANO_MAXIMO:
        raise ErrorExcel("El archivo pesa más de 2 MB.")
    if not contenido.startswith(b"PK"):
        raise ErrorExcel("El archivo no es un Excel .xlsx (guárdalo como «Libro de Excel»).")
    # Un .xlsx es un zip: uno de 2 MB puede "inflarse" a varios GB y agotar la memoria del servidor.
    # Se revisa el tamaño real ANTES de abrirlo. Una plantilla normal descomprimida pesa menos de 1 MB.
    try:
        with zipfile.ZipFile(io.BytesIO(contenido)) as z:
            piezas = z.infolist()
            descomprimido = sum(i.file_size for i in piezas)
    except (zipfile.BadZipFile, ValueError):
        raise ErrorExcel("No se pudo leer el archivo de Excel. ¿Está dañado o protegido con contraseña?")
    if len(piezas) > PIEZAS_MAXIMAS or descomprimido > TAMANO_DESCOMPRIMIDO_MAXIMO:
        raise ErrorExcel("El archivo de Excel es demasiado grande. Usa la plantilla del sistema.")
    try:
        # read_only: lee fila por fila y se detiene donde se le pide, sin armar todas las celdas en memoria
        return load_workbook(io.BytesIO(contenido), data_only=True, read_only=True)
    except Exception:
        raise ErrorExcel("No se pudo leer el archivo de Excel. ¿Está dañado o protegido con contraseña?")


def leer(user, contenido, periodo=None, asignacion=None):
    """
    Devuelve una lista de bloques (uno por hoja reconocida):
    {asignacion, periodo, hoja, renglones: [{alumno_id, matricula, nombre, valor, faltas, observaciones,
     estado: nuevo|cambio|igual|error|bloqueada, mensaje}], resumen}
    """
    try:
        return _leer_libro(user, _abrir(contenido), periodo, asignacion)
    except ErrorExcel:
        raise
    except (ParseError, zipfile.BadZipFile, LookupError, ValueError, TypeError, ArithmeticError):
        # como se lee fila por fila, el daño de una hoja aparece hasta que se llega a ella
        raise ErrorExcel("No se pudo leer el archivo de Excel. ¿Está dañado o protegido con contraseña?")


def _leer_libro(user, libro, periodo, asignacion):
    mias = {a.id: a for a in asignaciones_de(user)}
    destinos = []  # (hoja, asignacion, periodo)
    ya = set()  # cada materia y periodo se lee una sola vez, aunque la hoja oculta la repita
    if HOJA_SISTEMA in libro.sheetnames:
        from .models import Periodo
        for fila in libro[HOJA_SISTEMA].iter_rows(min_row=2, max_row=FILAS_MAXIMAS, max_col=4, values_only=True):
            if not fila or not fila[0]:
                continue
            try:
                a_id, p_id = int(fila[1]), int(fila[2])
            except (TypeError, ValueError):
                continue
            asig = mias.get(a_id)
            per = Periodo.objects.filter(pk=p_id).first()
            if asig is None:
                raise ErrorExcel(f"La hoja «{fila[0]}» es de una materia que no tienes asignada.")
            if not per or per.ciclo_id != asig.grupo.ciclo_id:
                raise ErrorExcel(f"La hoja «{fila[0]}» es de un periodo que ya no existe.")
            if asignacion and asig.id != asignacion.id:
                continue  # subida desde la pantalla de un solo grupo: solo esa hoja
            if fila[0] in libro.sheetnames and (a_id, p_id) not in ya:
                ya.add((a_id, p_id))
                destinos.append((libro[fila[0]], asig, per))
    else:
        if not (periodo and asignacion):
            raise ErrorExcel("Este archivo no es la plantilla del sistema: súbelo desde la pantalla de captura del "
                             "grupo, o descarga la plantilla y copia ahí tus calificaciones.")
        if asignacion.id not in mias:
            raise ErrorExcel("No tienes asignada esa materia.")
        destinos.append((libro.worksheets[0], asignacion, periodo))
    if not destinos:
        raise ErrorExcel("No se encontró ninguna hoja de tus materias en el archivo.")

    bloques = []
    for ws, asig, per in destinos:
        n_enc, mapa = _encabezados(ws)
        if not mapa:
            raise ErrorExcel(f"En la hoja «{ws.title}» no encontré las columnas Matrícula y Calificación.")
        actuales = {f["alumno_id"]: f for f in lista_captura(asig, per, user)}
        por_matricula = {f["matricula"].lower(): f for f in actuales.values()}
        renglones, vistos = [], set()
        for fila in ws.iter_rows(min_row=n_enc + 1, max_row=FILAS_MAXIMAS, max_col=COLUMNAS_MAXIMAS, values_only=True):
            def celda(k):
                i = mapa.get(k)
                return fila[i] if i is not None and i < len(fila) else None
            f = None
            if celda("id") not in (None, ""):
                try:
                    f = actuales.get(int(celda("id")))
                except (TypeError, ValueError):
                    f = None
            if f is None and _texto(celda("matricula")):
                f = por_matricula.get(_texto(celda("matricula")).lower())
            valor, faltas, obs = _texto(celda("valor")), _texto(celda("faltas")), _texto(celda("observaciones"))
            if f is None:
                if _texto(celda("matricula")) and valor:
                    renglones.append({"alumno_id": None, "matricula": _texto(celda("matricula")), "nombre": "",
                                      "valor": valor, "faltas": faltas, "observaciones": obs, "estado": "error",
                                      "mensaje": "La matrícula no está en este grupo"})
                continue
            if f["alumno_id"] in vistos or not valor:
                continue  # repetido o vacío: no cambia nada
            vistos.add(f["alumno_id"])
            r = {"alumno_id": f["alumno_id"], "matricula": f["matricula"], "nombre": f["nombre"],
                 "valor": valor, "faltas": faltas or "0", "observaciones": obs[:250], "estado": "", "mensaje": "",
                 "anterior": f["valor"]}
            try:
                d = _a_decimal(valor)
                n_faltas = int(Decimal(r["faltas"]))
                if not 0 <= n_faltas <= 999:
                    raise ErrorCaptura("Las faltas deben estar entre 0 y 999")
                r["valor"], r["faltas"] = str(d), str(n_faltas)
            except (ErrorCaptura, ArithmeticError, ValueError) as e:
                r["estado"], r["mensaje"] = "error", str(e) if isinstance(e, ErrorCaptura) else "Faltas inválidas"
                renglones.append(r)
                continue
            mismo_valor = bool(f["valor"]) and Decimal(f["valor"]) == d and int(f["faltas"]) == n_faltas
            if f["bloqueada"]:
                # publicada: solo es aviso si intentan cambiarla (las observaciones no cuentan)
                r["estado"] = "igual" if mismo_valor else "bloqueada"
                r["mensaje"] = "" if mismo_valor else "Ya publicada: se cambia respondiendo una revisión"
            elif mismo_valor and (f["observaciones"] or "") == r["observaciones"]:
                r["estado"] = "igual"
            else:
                r["estado"] = "cambio" if f["valor"] else "nuevo"
            renglones.append(r)
        cuenta = {k: sum(1 for r in renglones if r["estado"] == k) for k in ("nuevo", "cambio", "igual", "error", "bloqueada")}
        bloques.append({"asignacion": asig, "periodo": per, "hoja": ws.title, "renglones": renglones,
                        "resumen": cuenta, "por_guardar": cuenta["nuevo"] + cuenta["cambio"],
                        "captura_cerrada": not per.captura_abierta})
    return bloques


def para_sesion(bloques):
    """Versión serializable de la vista previa (para guardarla en la sesión entre la vista previa y el guardado)."""
    return [{"asignacion_id": b["asignacion"].id, "periodo_id": b["periodo"].id,
             "renglones": [{k: r[k] for k in ("alumno_id", "valor", "faltas", "observaciones")}
                           for r in b["renglones"] if r["estado"] in ("nuevo", "cambio")]} for b in bloques]


def aplicar(user, guardados):
    """Guarda lo que se vio en la vista previa. Devuelve (total_guardadas, errores[str])."""
    from .models import Periodo
    mias = {a.id: a for a in asignaciones_de(user)}
    total, errores = 0, []
    nombres = dict(Alumno.objects.filter(pk__in=[r["alumno_id"] for b in guardados for r in b["renglones"]])
                   .values_list("pk", "matricula"))
    for b in guardados:
        asig = mias.get(b["asignacion_id"])
        per = Periodo.objects.filter(pk=b["periodo_id"]).first()
        if not asig or not per or not b["renglones"]:
            continue
        try:
            n, errs = guardar_calificaciones(user, asig, per, b["renglones"])
        except ErrorCaptura as e:
            errores.append(f"{asig.materia} {asig.grupo}: {e}")
            continue
        total += n
        errores += [f"{asig.materia} {asig.grupo} · {nombres.get(e['alumno_id'], e['alumno_id'])}: {e['error']}"
                    for e in errs]
    return total, errores

