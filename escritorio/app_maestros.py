"""
Sistema Escolar – Programa de captura para maestros.

Se instala en las computadoras de la escuela. Se conecta por internet al servidor
donde está publicado el sistema; si se va el internet, guarda la captura en la PC
y la envía sola cuando vuelve la conexión.

Ejecutar:            python app_maestros.py
Crear el .exe:       ver construir_exe.bat
"""
import csv
import tkinter as tk
from decimal import Decimal, InvalidOperation
from tkinter import filedialog, messagebox, ttk

import cliente_api as api

VERDE = "#1f6f5c"
ROJO = "#b3362f"
FONDO = "#f6f8f7"
TITULO = "Sistema Escolar – Captura de calificaciones"


def validar_calificacion(texto):
    """Devuelve (ok, mensaje). Vacío es válido (sin calificación)."""
    t = texto.strip().replace(",", ".")
    if not t:
        return True, ""
    try:
        d = Decimal(t)
    except InvalidOperation:
        return False, "No es un número"
    if d < 5 or d > 10:
        return False, "Debe estar entre 5 y 10"
    return True, ""


class Aplicacion(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(TITULO)
        self.geometry("1000x680")
        self.minsize(820, 520)
        self.configure(bg=FONDO)
        self.config_datos = api.leer_json(api.ARCHIVO_CONFIG, {})
        self.cliente = None
        self.usuario = None
        self.clases = None
        self.filas = []
        self.actual = None  # (asignacion, periodo, datos)
        self.modificado = False
        self._estilos()
        self.protocol("WM_DELETE_WINDOW", self.cerrar)
        self.pantalla_entrar()

    # ------------------------------------------------------------ estilos
    def _estilos(self):
        s = ttk.Style(self)
        try:
            s.theme_use("clam")
        except tk.TclError:
            pass
        s.configure(".", font=("Segoe UI", 10), background=FONDO)
        s.configure("TFrame", background=FONDO)
        s.configure("Tarjeta.TFrame", background="white", relief="solid", borderwidth=1)
        s.configure("Tarjeta.TLabel", background="white")
        s.configure("Titulo.TLabel", font=("Segoe UI", 16, "bold"), background="white", foreground=VERDE)
        s.configure("Encabezado.TLabel", font=("Segoe UI", 10, "bold"), background="#e6f2ee", padding=(6, 5))
        s.configure("Celda.TLabel", background="white", padding=(6, 3))
        s.configure("Sutil.TLabel", foreground="#6b7776")
        s.configure("Barra.TFrame", background=VERDE)
        s.configure("Barra.TLabel", background=VERDE, foreground="white", font=("Segoe UI", 11, "bold"))
        s.configure("BarraSutil.TLabel", background=VERDE, foreground="#d9efe8")
        s.configure("Accent.TButton", background=VERDE, foreground="white", padding=(12, 6))
        s.map("Accent.TButton", background=[("active", "#24816b"), ("disabled", "#9db8b0")])
        s.configure("TButton", padding=(10, 5))

    def limpiar(self):
        for w in self.winfo_children():
            w.destroy()

    # ------------------------------------------------------------ entrar
    def pantalla_entrar(self):
        self.limpiar()
        self.cliente, self.actual, self.modificado = None, None, False
        self.unbind_all("<Control-s>")
        cont = ttk.Frame(self)
        cont.place(relx=0.5, rely=0.5, anchor="center")
        t = ttk.Frame(cont, style="Tarjeta.TFrame", padding=28)
        t.pack()
        ttk.Label(t, text="Captura de calificaciones", style="Titulo.TLabel").grid(row=0, column=0, columnspan=2, pady=(0, 4))
        ttk.Label(t, text="Entra con tu usuario de maestro", style="Tarjeta.TLabel", foreground="#6b7776").grid(row=1, column=0, columnspan=2, pady=(0, 16))

        self.var_url = tk.StringVar(value=self.config_datos.get("servidor", "https://"))
        self.var_usuario = tk.StringVar(value=self.config_datos.get("ultimo_usuario", ""))
        self.var_contra = tk.StringVar()

        campos = [("Dirección del servidor", self.var_url, ""), ("Usuario", self.var_usuario, ""), ("Contraseña", self.var_contra, "•")]
        entradas = []
        for i, (etq, var, oculto) in enumerate(campos):
            ttk.Label(t, text=etq, style="Tarjeta.TLabel").grid(row=2 + i * 2, column=0, sticky="w")
            e = ttk.Entry(t, textvariable=var, width=40, show=oculto)
            e.grid(row=3 + i * 2, column=0, columnspan=2, sticky="ew", pady=(2, 10), ipady=3)
            entradas.append(e)
        self.btn_entrar = ttk.Button(t, text="Entrar", style="Accent.TButton", command=self.entrar)
        self.btn_entrar.grid(row=9, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.lbl_estado_login = ttk.Label(t, text="", style="Tarjeta.TLabel", foreground=ROJO, wraplength=320)
        self.lbl_estado_login.grid(row=10, column=0, columnspan=2, pady=(10, 0))

        n = len(api.pendientes())
        if n:
            ttk.Label(t, text=f"Hay {n} captura(s) guardadas en esta PC sin enviar.\nSe envían cuando entra el maestro que las hizo.",
                      style="Tarjeta.TLabel", foreground="#8a5a00", justify="center").grid(row=11, column=0, columnspan=2, pady=(8, 0))

        self.bind("<Return>", lambda e: self.entrar())
        (entradas[2] if self.var_usuario.get() else entradas[1] if self.var_url.get() != "https://" else entradas[0]).focus_set()

    def entrar(self):
        url = self.var_url.get().strip()
        if not url.startswith(("http://", "https://")) or len(url) < 10:
            self.lbl_estado_login.config(text="Escribe la dirección completa, por ejemplo https://calificaciones.miescuela.mx")
            return
        self.btn_entrar.config(state="disabled", text="Conectando…")
        self.update_idletasks()
        try:
            cliente = api.Cliente(url)
        except api.ErrorServidor as e:
            self.lbl_estado_login.config(text=str(e))
            self.btn_entrar.config(state="normal", text="Entrar")
            return
        if cliente.sin_cifrado and not messagebox.askyesno(TITULO, (
                "Esta dirección usa http:// (sin cifrado) por internet: tu contraseña y las calificaciones "
                "viajarían sin protección.\n\nUsa la dirección https:// del servidor. ¿Continuar de todos modos?")):
            self.btn_entrar.config(state="normal", text="Entrar")
            return
        try:
            r = cliente.entrar(self.var_usuario.get().strip(), self.var_contra.get())
        except (api.SinConexion, api.ErrorServidor) as e:
            self.lbl_estado_login.config(text=str(e))
            self.btn_entrar.config(state="normal", text="Entrar")
            return
        self.cliente = cliente
        self.nombre = r["nombre"]
        self.usuario = self.var_usuario.get().strip()
        self.config_datos.update({"servidor": url, "ultimo_usuario": self.var_usuario.get().strip()})
        api.escribir_json(api.ARCHIVO_CONFIG, self.config_datos)
        self.unbind("<Return>")
        self.pantalla_principal()
        self.after(300, self.enviar_pendientes_silencioso)

    # ------------------------------------------------------------ principal
    def pantalla_principal(self):
        self.limpiar()
        barra = ttk.Frame(self, style="Barra.TFrame", padding=(14, 8))
        barra.pack(fill="x")
        ttk.Label(barra, text="Captura de calificaciones", style="Barra.TLabel").pack(side="left")
        ttk.Button(barra, text="Cerrar sesión", command=self.cerrar_sesion).pack(side="right")
        ttk.Label(barra, text=self.nombre, style="BarraSutil.TLabel").pack(side="right", padx=12)

        sel = ttk.Frame(self, padding=(14, 12, 14, 6))
        sel.pack(fill="x")
        ttk.Label(sel, text="Materia y grupo").grid(row=0, column=0, sticky="w")
        ttk.Label(sel, text="Periodo").grid(row=0, column=1, sticky="w", padx=(12, 0))
        self.cmb_asig = ttk.Combobox(sel, state="readonly", width=42)
        self.cmb_asig.grid(row=1, column=0, sticky="w")
        self.cmb_periodo = ttk.Combobox(sel, state="readonly", width=22)
        self.cmb_periodo.grid(row=1, column=1, sticky="w", padx=(12, 0))
        ttk.Button(sel, text="Abrir lista", style="Accent.TButton", command=self.cargar_lista).grid(row=1, column=2, padx=(12, 0))
        ttk.Button(sel, text="Actualizar", command=self.cargar_clases).grid(row=1, column=3, padx=(6, 0))
        excel = ttk.Frame(sel)
        excel.grid(row=1, column=4, padx=(18, 0))
        ttk.Button(excel, text="Plantilla Excel", command=self.descargar_plantilla).pack(side="left")
        ttk.Button(excel, text="Subir Excel…", command=self.subir_excel).pack(side="left", padx=(6, 0))

        self.lbl_info = ttk.Label(self, text="", padding=(14, 0), style="Sutil.TLabel")
        self.lbl_info.pack(fill="x")

        # tabla con desplazamiento
        marco = ttk.Frame(self, padding=(14, 6))
        marco.pack(fill="both", expand=True)
        self.lienzo = tk.Canvas(marco, bg="white", highlightthickness=1, highlightbackground="#d9e2e0")
        barra_v = ttk.Scrollbar(marco, orient="vertical", command=self.lienzo.yview)
        self.tabla = tk.Frame(self.lienzo, bg="white")
        self.tabla.bind("<Configure>", lambda e: self.lienzo.configure(scrollregion=self.lienzo.bbox("all")))
        self._ventana_tabla = self.lienzo.create_window((0, 0), window=self.tabla, anchor="nw")
        self.lienzo.bind("<Configure>", lambda e: self.lienzo.itemconfigure(self._ventana_tabla, width=e.width))
        self.lienzo.configure(yscrollcommand=barra_v.set)
        self.lienzo.pack(side="left", fill="both", expand=True)
        barra_v.pack(side="right", fill="y")
        self.bind_all("<MouseWheel>", lambda e: self.lienzo.yview_scroll(int(-e.delta / 120), "units"))
        self.bind_all("<Button-4>", lambda e: self.lienzo.yview_scroll(-1, "units"))
        self.bind_all("<Button-5>", lambda e: self.lienzo.yview_scroll(1, "units"))

        pie = ttk.Frame(self, padding=(14, 8))
        pie.pack(fill="x", side="bottom")
        self.lbl_estado = ttk.Label(self, text="", style="Sutil.TLabel", padding=(14, 0))
        self.lbl_estado.pack(fill="x", side="bottom")
        marco.pack_forget()  # se vuelve a empacar al final para que ocupe el espacio restante
        marco.pack(fill="both", expand=True)
        self.btn_guardar = ttk.Button(pie, text="Guardar y enviar", style="Accent.TButton", command=self.guardar, state="disabled")
        self.btn_guardar.pack(side="right")
        ttk.Button(pie, text="Exportar a Excel (CSV)", command=self.exportar_csv).pack(side="right", padx=6)
        ttk.Button(pie, text="Importar de Excel (CSV)", command=self.importar_csv).pack(side="right")
        self.lbl_promedio = ttk.Label(pie, text="", font=("Segoe UI", 10, "bold"))
        self.lbl_promedio.pack(side="left")
        self.btn_pendientes = ttk.Button(pie, text="", command=self.enviar_pendientes)

        self.bind_all("<Control-s>", lambda e: self.guardar())
        self.actualizar_pendientes()
        self.cargar_clases()

    def estado(self, texto, color="#6b7776"):
        self.lbl_estado.config(text=texto, foreground=color)

    def cargar_clases(self):
        try:
            self.clases = self.cliente.mis_clases()
        except api.SinConexion as e:
            self.estado(str(e), ROJO)
            return
        except api.ErrorServidor as e:
            return self._error_servidor(e)
        asigs = self.clases["asignaciones"]
        self.cmb_asig["values"] = [f"{a['materia']} — {a['grupo']} {a['turno']}" +
                                   (f"  ({a['maestro']})" if self.clases.get("ciclo") and len({x['maestro'] for x in asigs}) > 1 else "")
                                   for a in asigs]
        self.cmb_periodo["values"] = [p["nombre"] + ("" if p["captura_abierta"] else " (cerrado)") for p in self.clases["periodos"]]
        if asigs and self.cmb_asig.current() < 0:
            self.cmb_asig.current(0)
        abiertos = [i for i, p in enumerate(self.clases["periodos"]) if p["captura_abierta"]]
        if self.clases["periodos"] and self.cmb_periodo.current() < 0:
            self.cmb_periodo.current(abiertos[0] if abiertos else 0)
        if not asigs:
            self.estado("No tienes materias asignadas. Pide a la dirección que te las asigne.", ROJO)
        else:
            self.estado(f"Ciclo {self.clases['ciclo']} · {len(asigs)} materia(s)")

    def cargar_lista(self):
        if not self.clases or self.cmb_asig.current() < 0 or self.cmb_periodo.current() < 0:
            return
        if self.modificado and not messagebox.askyesno(TITULO, "Hay cambios sin guardar. ¿Abrir otra lista y descartarlos?"):
            return
        asig = self.clases["asignaciones"][self.cmb_asig.current()]
        per = self.clases["periodos"][self.cmb_periodo.current()]
        try:
            datos = self.cliente.lista(asig["id"], per["id"])
        except api.SinConexion as e:
            self.estado(str(e), ROJO)
            return
        except api.ErrorServidor as e:
            return self._error_servidor(e)
        self.actual = (asig, per, datos)
        pend = api.pendiente_de(self.usuario, self.cliente.url, asig["id"], per["id"])
        if pend and datos["captura_abierta"]:
            # mostrar lo que el maestro capturó sin internet, no lo viejo del servidor
            por_id = {c["alumno_id"]: c for c in pend["calificaciones"]}
            for a in datos["alumnos"]:
                c = por_id.get(a["alumno_id"])
                if c:
                    a["valor"], a["faltas"], a["observaciones"] = c["valor"], c["faltas"], c["observaciones"]
        self.dibujar_tabla(datos)
        if datos.get("prorroga_vence"):
            estado = f"Prórroga hasta {datos['prorroga_vence'][8:10]}/{datos['prorroga_vence'][5:7]} {datos['prorroga_vence'][11:16]}"
        else:
            estado = "Captura abierta" if datos["captura_abierta"] else "Captura CERRADA (solo lectura)"
        self.lbl_info.config(text=f"{datos['materia']} · {datos['grupo']} · {datos['periodo']} · {estado} · {len(datos['alumnos'])} alumnos")
        self.btn_guardar.config(state="normal" if datos["captura_abierta"] else "disabled")
        self.modificado = False
        if pend and datos["captura_abierta"]:
            self.estado(f"Esta lista tiene una captura guardada en la PC del {pend['fecha']} que aún no se envía. "
                        "Revisa y pulsa «Guardar y enviar».", "#8a5a00")
        else:
            self.estado("Lista cargada desde el servidor")

    def dibujar_tabla(self, datos):
        for w in self.tabla.winfo_children():
            w.destroy()
        self.filas = []
        enc = ["#", "Matrícula", "Alumno", "Calificación", "Faltas", "Observaciones", "Estado"]
        for c, t in enumerate(enc):
            ttk.Label(self.tabla, text=t, style="Encabezado.TLabel").grid(row=0, column=c, sticky="nsew")
        self.tabla.columnconfigure(2, weight=2)
        self.tabla.columnconfigure(5, weight=3)
        editable = "normal" if datos["captura_abierta"] else "disabled"
        for i, a in enumerate(datos["alumnos"], start=1):
            fondo = "white" if i % 2 else "#f4f8f7"
            for c, t in enumerate([str(i), a["matricula"], a["nombre"]]):
                tk.Label(self.tabla, text=t, bg=fondo, anchor="w", padx=6, pady=3, font=("Segoe UI", 10)).grid(row=i, column=c, sticky="nsew")
            v_cal = tk.StringVar(value=a["valor"])
            v_fal = tk.StringVar(value=str(a["faltas"] or 0))
            v_obs = tk.StringVar(value=a["observaciones"])
            # ya publicada: se cambia solo respondiendo la revisión del alumno (en la web)
            fila_edit = "disabled" if a.get("bloqueada") else editable
            e_cal = tk.Entry(self.tabla, textvariable=v_cal, width=8, justify="center", state=fila_edit, font=("Segoe UI", 11), relief="solid", bd=1)
            e_fal = tk.Entry(self.tabla, textvariable=v_fal, width=6, justify="center", state=fila_edit, font=("Segoe UI", 10), relief="solid", bd=1)
            e_obs = tk.Entry(self.tabla, textvariable=v_obs, state=fila_edit, font=("Segoe UI", 10), relief="solid", bd=1)
            for c, e in [(3, e_cal), (4, e_fal), (5, e_obs)]:
                tk.Frame(self.tabla, bg=fondo).grid(row=i, column=c, sticky="nsew")
                e.grid(row=i, column=c, sticky="ew", padx=4, pady=2)
                e.lift()
            tk.Label(self.tabla, text=a.get("estado_texto", ""), bg=fondo, anchor="w", padx=6,
                     fg="#6b7776" if not a.get("bloqueada") else "#1f6f5c", font=("Segoe UI", 9)).grid(row=i, column=6, sticky="nsew")
            fila = {"id": a["alumno_id"], "matricula": a["matricula"], "nombre": a["nombre"],
                    "cal": v_cal, "faltas": v_fal, "obs": v_obs, "e_cal": e_cal, "bloqueada": a.get("bloqueada", False)}
            self.filas.append(fila)
            v_cal.trace_add("write", lambda *_, f=fila: self._cambio(f))
            v_fal.trace_add("write", lambda *_: self._marcar())
            v_obs.trace_add("write", lambda *_: self._marcar())
            # Enter baja al siguiente alumno, como en Excel
            e_cal.bind("<Return>", lambda ev, n=i: self._siguiente(n))
            e_cal.bind("<Down>", lambda ev, n=i: self._siguiente(n))
            e_cal.bind("<Up>", lambda ev, n=i: self._siguiente(n - 2))
            self._pintar(fila)
        if not datos["alumnos"]:
            tk.Label(self.tabla, text="Este grupo no tiene alumnos.", bg="white", pady=20).grid(row=1, column=0, columnspan=7)
        self.lienzo.yview_moveto(0)
        self._promedio()
        editables = [f for f in self.filas if not f["bloqueada"]]
        if editables and editable == "normal":
            editables[0]["e_cal"].focus_set()
        bloqueadas = len(self.filas) - len(editables)
        if not datos["captura_abierta"]:
            self.after(10, lambda: self.estado(
                "La captura está cerrada. Si necesitas capturar o corregir, pide una prórroga en la página web "
                "(Mis materias → Prórrogas); cuando control escolar la apruebe podrás hacerlo aquí."))
        elif datos.get("prorroga_vence"):
            self.after(10, lambda: self.estado(
                "Tienes prórroga: puedes corregir calificaciones publicadas. Al guardar, el alumno recibe un aviso "
                "y vuelve a dar su enterado.", VERDE))
        elif bloqueadas:
            self.after(10, lambda: self.estado(
                f"{bloqueadas} calificación(es) ya publicadas: no se editan aquí. Para corregirlas pide una prórroga "
                "en la página web; si un alumno pidió revisión, respóndela ahí."))

    def _siguiente(self, n):
        paso = 1 if n >= 0 else -1
        while 0 <= n < len(self.filas) and self.filas[n]["bloqueada"]:
            n += paso
        if 0 <= n < len(self.filas):
            e = self.filas[n]["e_cal"]
            e.focus_set()
            e.select_range(0, "end")
            # mantener visible la fila
            y = e.winfo_y() / max(self.tabla.winfo_height(), 1)
            if y > 0.8 or y < 0.1:
                self.lienzo.yview_moveto(max(0, y - 0.4))
        return "break"

    def _marcar(self):
        self.modificado = True

    def _cambio(self, fila):
        self.modificado = True
        self._pintar(fila)
        self._promedio()

    def _pintar(self, fila):
        ok, _ = validar_calificacion(fila["cal"].get())
        t = fila["cal"].get().strip().replace(",", ".")
        if not ok:
            fila["e_cal"].config(bg="#fbeaea", fg=ROJO)
        elif t and Decimal(t) < 6:
            fila["e_cal"].config(bg="white", fg=ROJO)
        else:
            fila["e_cal"].config(bg="white", fg="#1d2a2a")

    def _promedio(self):
        vals = []
        for f in self.filas:
            t = f["cal"].get().strip().replace(",", ".")
            if t and validar_calificacion(t)[0]:
                vals.append(Decimal(t))
        if vals:
            prom = sum(vals) / len(vals)
            repro = sum(1 for v in vals if v < 6)
            self.lbl_promedio.config(text=f"Capturadas {len(vals)}/{len(self.filas)} · Promedio del grupo {prom:.1f} · Reprobados {repro}")
        else:
            self.lbl_promedio.config(text=f"Capturadas 0/{len(self.filas)}")

    def _renglones(self):
        malos = []
        renglones = []
        for f in self.filas:
            if f["bloqueada"]:
                continue
            ok, msg = validar_calificacion(f["cal"].get())
            faltas = f["faltas"].get().strip() or "0"
            if not faltas.isdigit() or int(faltas) > 999:
                ok, msg = False, "Faltas debe ser un número entero de 0 a 999"
            if not ok:
                malos.append(f"{f['nombre']}: {msg}")
                continue
            renglones.append({"alumno_id": f["id"], "valor": f["cal"].get().strip().replace(",", "."),
                              "faltas": int(faltas), "observaciones": f["obs"].get().strip()})
        return renglones, malos

    def guardar(self):
        if not self.actual or str(self.btn_guardar["state"]) == "disabled":
            return
        renglones, malos = self._renglones()
        if malos:
            messagebox.showerror(TITULO, "Corrige estas calificaciones antes de guardar:\n\n" + "\n".join(malos[:15]))
            return
        asig, per, datos = self.actual
        descripcion = f"{datos['materia']} {datos['grupo']} · {datos['periodo']}"
        try:
            r = self.cliente.guardar(asig["id"], per["id"], renglones)
        except api.ErrorServidor as e:
            if e.status == 401:  # la sesión caducó: no perder lo capturado
                api.agregar_pendiente(self.usuario, self.cliente.url, asig["id"], per["id"], descripcion, renglones)
                self.modificado = False
                messagebox.showwarning(TITULO, "Tu sesión terminó, pero la captura quedó guardada en esta PC.\n"
                                               "Vuelve a entrar y se enviará automáticamente.")
                self.pantalla_entrar()
                return
            return self._error_servidor(e)
        except api.SinConexion:
            api.agregar_pendiente(self.usuario, self.cliente.url, asig["id"], per["id"], descripcion, renglones)
            self.modificado = False
            self.actualizar_pendientes()
            messagebox.showwarning(TITULO, "No hay internet en este momento.\n\nLa captura quedó GUARDADA EN ESTA PC "
                                           "y se enviará sola cuando vuelva la conexión (o con el botón «Enviar pendientes»).")
            self.estado("Guardado en la PC, pendiente de enviar", "#8a5a00")
            return
        self.modificado = False
        if r["errores"]:
            nombres = {f["id"]: f["nombre"] for f in self.filas}
            messagebox.showwarning(TITULO, f"Se guardaron {r['guardadas']}, pero hubo problemas con:\n\n" +
                                   "\n".join(f"{nombres.get(e['alumno_id'], e['alumno_id'])}: {e['error']}" for e in r["errores"]))
        self.estado(f"✔ Enviado al servidor: {r['guardadas']} calificaciones", VERDE)

    # ------------------------------------------------------------ pendientes
    def actualizar_pendientes(self):
        n = len(api.pendientes_de(self.usuario, self.cliente.url)) if self.cliente else 0
        if n:
            self.btn_pendientes.config(text=f"Enviar pendientes ({n})")
            self.btn_pendientes.pack(side="left", padx=(14, 0))
        else:
            self.btn_pendientes.pack_forget()

    def enviar_pendientes(self, silencioso=False):
        if not self.cliente or not api.pendientes_de(self.usuario, self.cliente.url):
            return
        enviados, quedan, mensajes = api.enviar_pendientes(self.cliente, self.usuario)
        self.actualizar_pendientes()
        if mensajes and (not silencioso or any("NO se pudo" in m for m in mensajes)):
            messagebox.showinfo(TITULO, "Capturas que estaban guardadas en la PC:\n\n" + "\n".join(mensajes))
        elif enviados:
            self.estado(f"✔ Se enviaron {enviados} captura(s) que estaban guardadas en la PC", VERDE)
        if quedan and not silencioso:
            self.estado(f"Siguen {quedan} pendientes: no hay conexión", ROJO)

    def enviar_pendientes_silencioso(self):
        if not self.cliente:
            return
        self.enviar_pendientes(silencioso=True)
        if self.cliente and api.pendientes_de(self.usuario, self.cliente.url):
            self.after(60_000, self.enviar_pendientes_silencioso)  # reintenta cada minuto

    # ------------------------------------------------------------ Excel
    def exportar_csv(self):
        if not self.actual:
            return
        _, _, datos = self.actual
        nombre = f"{datos['materia']} {datos['grupo']} {datos['periodo']}.csv".replace("°", "").replace("/", "-")
        ruta = filedialog.asksaveasfilename(defaultextension=".csv", initialfile=nombre, filetypes=[("CSV para Excel", "*.csv")])
        if not ruta:
            return
        with open(ruta, "w", newline="", encoding="utf-8-sig") as fh:
            escritor = csv.writer(fh)

            class _Seguro:  # limpia cada celda para que Excel no ejecute fórmulas
                @staticmethod
                def writerow(fila):
                    escritor.writerow([api.celda_csv(c) for c in fila])
            w = _Seguro
            w.writerow(["matricula", "alumno", "calificacion", "faltas", "observaciones"])
            for f in self.filas:
                w.writerow([f["matricula"], f["nombre"], f["cal"].get(), f["faltas"].get(), f["obs"].get()])
        self.estado(f"Exportado: {ruta}")

    def descargar_plantilla(self):
        """Plantilla .xlsx del periodo elegido con una hoja por cada materia y grupo del docente."""
        if not self.clases or self.cmb_periodo.current() < 0:
            return
        per = self.clases["periodos"][self.cmb_periodo.current()]
        solo = messagebox.askyesnocancel(TITULO, "¿Plantilla de TODAS tus materias en un solo archivo?\n\n"
                                                 "Sí = todas · No = solo la materia elegida")
        if solo is None:
            return
        asig = None if solo or self.cmb_asig.current() < 0 else self.clases["asignaciones"][self.cmb_asig.current()]
        nombre = f"calificaciones {per['nombre']}" + (f" {asig['materia']} {asig['grupo']}" if asig else "")
        ruta = filedialog.asksaveasfilename(defaultextension=".xlsx", initialfile=nombre.replace("°", "") + ".xlsx",
                                            filetypes=[("Libro de Excel", "*.xlsx")])
        if not ruta:
            return
        try:
            datos = self.cliente.excel_plantilla(per["id"], asig["id"] if asig else None)
        except api.SinConexion as e:
            return messagebox.showerror(TITULO, str(e))
        except api.ErrorServidor as e:
            return self._error_servidor(e)
        with open(ruta, "wb") as fh:
            fh.write(datos)
        self.estado(f"Plantilla guardada: {ruta}. Llénala y usa «Subir Excel…».", VERDE)

    def subir_excel(self):
        if not self.cliente:
            return
        ruta = filedialog.askopenfilename(filetypes=[("Libro de Excel", "*.xlsx")])
        if not ruta:
            return
        try:
            with open(ruta, "rb") as fh:
                contenido = fh.read(2 * 1024 * 1024 + 1)
        except OSError as e:
            return messagebox.showerror(TITULO, f"No se pudo abrir el archivo:\n{e}")
        if len(contenido) > 2 * 1024 * 1024:
            return messagebox.showerror(TITULO, "El archivo pesa más de 2 MB.")
        try:
            r = self.cliente.excel_importar(contenido)
        except api.SinConexion as e:
            return messagebox.showerror(TITULO, str(e))
        except api.ErrorServidor as e:
            return self._error_servidor(e) if e.status == 401 else messagebox.showerror(TITULO, str(e))
        self._vista_previa_excel(contenido, r["vista_previa"])

    def _vista_previa_excel(self, contenido, hojas):
        v = tk.Toplevel(self)
        v.title("Vista previa del Excel")
        v.geometry("640x460")
        v.transient(self)
        v.grab_set()
        total = sum(h["por_guardar"] for h in hojas)
        ttk.Label(v, text=f"{total} calificaciones por guardar", font=("Segoe UI", 12, "bold"), padding=(14, 12, 14, 4)).pack(anchor="w")
        texto = tk.Text(v, wrap="word", height=18, relief="flat", bg="#fbf6ec", padx=10, pady=8)
        texto.pack(fill="both", expand=True, padx=14)
        for h in hojas:
            r = h["resumen"]
            texto.insert("end", f"{h['materia']} · {h['grupo']} · {h['periodo']}\n", "titulo")
            texto.insert("end", f"   nuevas {r['nuevo']} · cambian {r['cambio']} · sin cambio {r['igual']} · "
                                f"con aviso {r['error'] + r['bloqueada']}\n")
            if h["captura_cerrada"]:
                texto.insert("end", "   La captura de este periodo está cerrada: no se guardará.\n", "aviso")
            for a in h["avisos"][:20]:
                texto.insert("end", f"   • {a}\n", "aviso")
            texto.insert("end", "\n")
        texto.tag_configure("titulo", font=("Segoe UI", 10, "bold"))
        texto.tag_configure("aviso", foreground=ROJO)
        texto.configure(state="disabled")
        botones = ttk.Frame(v, padding=14)
        botones.pack(fill="x")

        def aplicar():
            try:
                res = self.cliente.excel_importar(contenido, aplicar=True)
            except (api.SinConexion, api.ErrorServidor) as e:
                return messagebox.showerror(TITULO, str(e), parent=v)
            v.destroy()
            errores = res.get("errores") or []
            msg = f"Se guardaron {res.get('guardadas', 0)} calificaciones."
            if errores:
                msg += "\n\nAvisos:\n" + "\n".join(errores[:15])
            messagebox.showinfo(TITULO, msg)
            if self.actual and not self.modificado:
                self.cargar_lista()
        ttk.Button(botones, text="Cancelar", command=v.destroy).pack(side="right")
        ttk.Button(botones, text=f"Guardar {total}", style="Accent.TButton", command=aplicar,
                   state="normal" if total else "disabled").pack(side="right", padx=6)

    def importar_csv(self):
        if not self.actual or str(self.btn_guardar["state"]) == "disabled":
            return
        ruta = filedialog.askopenfilename(filetypes=[("CSV de Excel", "*.csv"), ("Todos", "*.*")])
        if not ruta:
            return
        try:
            with open(ruta, newline="", encoding="utf-8-sig") as fh:
                muestra = fh.read(2048)
                fh.seek(0)
                dialecto = csv.Sniffer().sniff(muestra, delimiters=",;\t")
                lector = csv.DictReader(fh, dialect=dialecto)
                lector.fieldnames = [c.strip().lower() for c in lector.fieldnames or []]
                datos = {r.get("matricula", "").strip(): r for r in lector}
        except (OSError, csv.Error, UnicodeDecodeError) as e:
            messagebox.showerror(TITULO, f"No se pudo leer el archivo:\n{e}")
            return
        n = 0
        for f in self.filas:
            r = datos.get(f["matricula"])
            if r:
                if r.get("calificacion") is not None:
                    f["cal"].set(r["calificacion"].strip())
                if r.get("faltas"):
                    f["faltas"].set(r["faltas"].strip())
                if r.get("observaciones") is not None:
                    f["obs"].set(r["observaciones"].strip())
                n += 1
        self.estado(f"Se llenaron {n} alumnos desde el archivo. Revisa y pulsa «Guardar y enviar».", VERDE)

    # ------------------------------------------------------------ sesión
    def _error_servidor(self, e):
        if e.status == 401:
            messagebox.showwarning(TITULO, "Tu sesión terminó. Vuelve a entrar.")
            self.pantalla_entrar()
        else:
            messagebox.showerror(TITULO, str(e))

    def cerrar_sesion(self):
        if self.modificado and not messagebox.askyesno(TITULO, "Hay cambios sin guardar. ¿Salir de todos modos?"):
            return
        try:
            self.cliente.salir()
        except (api.SinConexion, api.ErrorServidor):
            pass
        self.cliente, self.actual, self.modificado = None, None, False
        self.unbind_all("<Control-s>")
        self.pantalla_entrar()

    def cerrar(self):
        if self.modificado and not messagebox.askyesno(TITULO, "Hay cambios sin guardar. ¿Cerrar el programa?"):
            return
        if self.cliente:
            try:
                self.cliente.salir()
            except (api.SinConexion, api.ErrorServidor):
                pass
        self.destroy()


if __name__ == "__main__":
    Aplicacion().mainloop()
