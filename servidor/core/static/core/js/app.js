/* =====================================================================
 * Sistema Escolar — interactividad del sitio (JavaScript sin dependencias
 * además de Bootstrap). Cada función se activa solo si la página tiene
 * los elementos con el atributo data-* correspondiente.
 * ===================================================================== */
(function () {
  "use strict";

  const $ = (sel, raiz = document) => raiz.querySelector(sel);
  const $$ = (sel, raiz = document) => Array.from(raiz.querySelectorAll(sel));
  const guardar = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* modo privado */ } };

  /* ---------- 1. Modo claro / oscuro ---------- */
  function iniciarTema() {
    $$("[data-accion='tema']").forEach((btn) =>
      btn.addEventListener("click", () => {
        const html = document.documentElement;
        const nuevo = html.dataset.bsTheme === "dark" ? "light" : "dark";
        html.dataset.bsTheme = nuevo;
        guardar("tema", nuevo);
      })
    );
  }

  /* ---------- 2. Avisos flotantes (toasts) ---------- */
  function contenedorToasts() {
    let c = $("#toasts");
    if (!c) {
      c = document.createElement("div");
      c.id = "toasts";
      c.className = "toast-container position-fixed bottom-0 end-0 p-3";
      document.body.appendChild(c);
    }
    return c;
  }
  function avisar(texto, tipo = "success") {
    const iconos = { success: "bi-check-circle-fill text-success", error: "bi-exclamation-triangle-fill text-danger",
                     warning: "bi-exclamation-circle-fill text-warning", info: "bi-info-circle-fill text-info" };
    const t = document.createElement("div");
    t.className = "toast align-items-center border-0 shadow";
    t.setAttribute("role", tipo === "error" ? "alert" : "status");
    t.innerHTML = `<div class="d-flex"><div class="toast-body d-flex gap-2"><i class="bi ${iconos[tipo] || iconos.info}"></i>
      <span></span></div><button type="button" class="btn-close me-2 m-auto" data-bs-dismiss="toast" aria-label="Cerrar"></button></div>`;
    $("span", t).textContent = texto;
    contenedorToasts().appendChild(t);
    const toast = new bootstrap.Toast(t, { autohide: tipo !== "error", delay: 5000 });
    t.addEventListener("hidden.bs.toast", () => t.remove());
    toast.show();
  }
  window.avisar = avisar;

  function mostrarMensajesDjango() {
    $$("#mensajes-servidor [data-tipo]").forEach((m) => avisar(m.textContent.trim(), m.dataset.tipo));
  }

  /* ---------- 3. Validación de formularios (estilo Bootstrap) ---------- */
  function iniciarValidacion() {
    document.addEventListener("change", (e) => {
      const f = e.target.closest && e.target.closest("fieldset.falta");
      if (f && e.target.type === "radio") f.classList.remove("falta");
    });
    $$("form.needs-validation").forEach((form) =>
      form.addEventListener("submit", (e) => {
        if (!form.checkValidity()) {
          e.preventDefault(); e.stopPropagation();
          // preguntas de opción (radios con forma de botón): marca el bloque sin contestar y lleva la vista ahí
          $$("fieldset", form).forEach((f) => {
            const radios = $$("input[type=radio][required]", f);
            f.classList.toggle("falta", radios.length > 0 && !radios.some((r) => r.checked));
          });
          const primero = $(":invalid:not(fieldset)", form);
          const destino = (primero && primero.closest("fieldset.falta")) || primero;
          if (destino) destino.scrollIntoView({ behavior: "smooth", block: "center" });
        }
        form.classList.add("was-validated");
      })
    );
  }

  /* ---------- 4. Botón "enviando…" (evita doble envío) ---------- */
  function iniciarEnvio() {
    document.addEventListener("submit", (e) => {
      const form = e.target;
      if (e.defaultPrevented || form.dataset.ajax !== undefined) return;
      const btn = e.submitter || $("button[type=submit], button:not([type])", form);
      if (btn && !btn.dataset.sinSpinner) {
        setTimeout(() => {
          btn.disabled = true;
          btn.dataset.textoOriginal = btn.innerHTML;
          btn.innerHTML = '<span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Enviando…';
        }, 0);
      }
    });
  }

  /* ---------- 5. Mostrar / ocultar contraseña ---------- */
  function iniciarVerContrasena() {
    $$("[data-ver-contrasena]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const input = $(btn.dataset.verContrasena);
        const visible = input.type === "text";
        input.type = visible ? "password" : "text";
        btn.innerHTML = visible ? '<i class="bi bi-eye"></i>' : '<i class="bi bi-eye-slash"></i>';
        btn.setAttribute("aria-label", visible ? "Mostrar contraseña" : "Ocultar contraseña");
      })
    );
  }

  /* ---------- 6. Mostrar campos según la opción elegida ---------- */
  function iniciarMostrarSegun() {
    $$("[data-mostrar-si]").forEach((bloque) => {
      const [nombre, valor] = bloque.dataset.mostrarSi.split("=");
      const radios = $$(`input[name="${nombre}"]`);
      const actualizar = () => {
        const elegido = radios.find((r) => r.checked);
        const ver = elegido && elegido.value === valor;
        bloque.classList.toggle("d-none", !ver);
        $$("textarea, input", bloque).forEach((c) => { if (c.dataset.requeridoSiVisible !== undefined) c.required = ver; });
      };
      radios.forEach((r) => r.addEventListener("change", actualizar));
      actualizar();
    });
  }

  /* ---------- 7. Filtro instantáneo de tablas ---------- */
  function iniciarFiltros() {
    $$("[data-filtrar]").forEach((input) => {
      const tabla = $(input.dataset.filtrar);
      const contador = input.dataset.contador ? $(input.dataset.contador) : null;
      const filtrar = () => {
        const q = input.value.trim().toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
        let visibles = 0;
        $$("tbody tr", tabla).forEach((tr) => {
          const t = tr.textContent.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
          const ok = !q || t.includes(q);
          tr.classList.toggle("fila-oculta", !ok);
          if (ok) visibles++;
        });
        if (contador) contador.textContent = q ? `${visibles} resultado(s)` : "";
      };
      input.addEventListener("input", filtrar);
    });
  }

  /* ---------- 8. Confirmación con ventana modal ----------
   * Delegación de eventos: un solo listener sirve para todos los formularios con
   * data-confirmar, incluso los que llegan después con el auto-refresco. */
  function iniciarConfirmaciones() {
    const modalEl = $("#modal-confirmar");
    if (!modalEl) return;
    const modal = new bootstrap.Modal(modalEl);
    let pendiente = null;
    document.addEventListener("submit", (e) => {
      const form = e.target;
      if (!form.matches("form[data-confirmar]") || form.dataset.confirmado) return;
      e.preventDefault();
      pendiente = form;
      $(".modal-title", modalEl).textContent = form.dataset.confirmarTitulo || "¿Confirmar?";
      $(".modal-body p", modalEl).textContent = form.dataset.confirmar;
      modal.show();
    }, true);
    $("[data-accion='confirmar']", modalEl).addEventListener("click", () => {
      if (!pendiente) return;
      pendiente.dataset.confirmado = "1";
      modal.hide();
      pendiente.requestSubmit();
      pendiente = null;
    });
  }

  /* ---------- 9. Recargar una sección sin recargar la página ---------- */
  function iniciarAutoRefresco() {
    $$("[data-autorefresco]").forEach((seccion) => {
      const segundos = parseInt(seccion.dataset.autorefresco, 10) || 60;
      const marca = seccion.dataset.marcaHora ? $(seccion.dataset.marcaHora) : null;
      async function actualizar() {
        if (document.hidden) return;
        try {
          const r = await fetch(location.href, { headers: { "X-Requested-With": "fetch-fragmento" } });
          if (!r.ok) return;
          const doc = new DOMParser().parseFromString(await r.text(), "text/html");
          const nuevo = doc.getElementById(seccion.id);
          if (nuevo) { seccion.innerHTML = nuevo.innerHTML; iniciarTablasApilables(seccion); }
          if (marca) marca.textContent = "Actualizado " + new Date().toLocaleTimeString("es-MX", { hour: "2-digit", minute: "2-digit" });
        } catch (e) { /* sin conexión: se reintenta en el siguiente ciclo */ }
      }
      setInterval(actualizar, segundos * 1000);
      document.addEventListener("visibilitychange", () => { if (!document.hidden) actualizar(); });
    });
  }

  /* ---------- 10. Captura de calificaciones: validación en vivo y guardado sin recargar ---------- */
  function iniciarCaptura() {
    const form = $("#form-captura");
    if (!form) return;
    const entradas = $$("input.calif:not([disabled])", form);
    const todas = $$("input.calif", form);
    const resumen = $("#resumen-captura");
    const btn = $("#btn-guardar");
    let cambios = false;

    const validar = (input) => {
      const v = input.value.trim().replace(",", ".");
      const fb = input.parentElement.querySelector(".invalid-feedback");
      let msg = "";
      if (v !== "") {
        const n = Number(v);
        if (Number.isNaN(n)) msg = "No es un número";
        else if (n < 5 || n > 10) msg = "Debe estar entre 5 y 10";
        else if (!/^\d+(\.\d)?$/.test(v)) msg = "Máximo un decimal";
      }
      input.classList.toggle("is-invalid", !!msg);
      input.classList.toggle("baja", !msg && v !== "" && Number(v) < 6);
      if (fb) fb.textContent = msg;
      return !msg;
    };

    const actualizarResumen = () => {
      const vals = todas.map((i) => i.value.trim().replace(",", ".")).filter((v) => v !== "" && !Number.isNaN(Number(v)))
        .map(Number).filter((n) => n >= 5 && n <= 10);
      const prom = vals.length ? (vals.reduce((a, b) => a + b, 0) / vals.length).toFixed(1) : "–";
      const repro = vals.filter((n) => n < 6).length;
      resumen.innerHTML = `<span class="me-3"><i class="bi bi-ui-checks"></i> Capturadas <b>${vals.length}/${todas.length}</b></span>
        <span class="me-3"><i class="bi bi-graph-up"></i> Promedio <b>${prom}</b></span>
        <span class="${repro ? "text-danger" : ""}"><i class="bi bi-exclamation-octagon"></i> Reprobados <b>${repro}</b></span>`;
    };

    entradas.forEach((input, i) => {
      input.addEventListener("input", () => {
        validar(input); actualizarResumen();
        cambios = true; input.closest("tr").classList.add("cambiada");
        btn.classList.add("btn-acento"); btn.classList.remove("btn-primary");
      });
      // Enter / flechas: moverse entre alumnos como en Excel
      input.addEventListener("keydown", (e) => {
        const ir = (d) => { const sig = entradas[i + d]; if (sig) { e.preventDefault(); sig.focus(); sig.select(); } };
        if (e.key === "Enter" || e.key === "ArrowDown") ir(1);
        if (e.key === "ArrowUp") ir(-1);
      });
    });
    $$("input.faltas:not([disabled]), input.obs:not([disabled])", form).forEach((x) =>
      x.addEventListener("input", () => { cambios = true; x.closest("tr").classList.add("cambiada"); }));
    todas.forEach(validar);
    actualizarResumen();

    window.addEventListener("beforeunload", (e) => { if (cambios) { e.preventDefault(); e.returnValue = ""; } });
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); form.requestSubmit(); }
    });

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!entradas.every(validar)) {
        avisar("Corrige las calificaciones marcadas en rojo.", "error");
        const malo = entradas.find((x) => x.classList.contains("is-invalid"));
        if (malo) malo.focus();
        return;
      }
      btn.disabled = true;
      const texto = btn.innerHTML;
      btn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Guardando…';
      try {
        const r = await fetch(form.action || location.href, {
          method: "POST", body: new FormData(form), headers: { "X-Requested-With": "fetch" },
        });
        const datos = await r.json();
        if (!datos.ok) throw new Error(datos.error || "No se pudo guardar");
        const conError = new Set((datos.errores || []).map((er) => String(er.alumno_id)));
        $$("tr.cambiada", form).forEach((tr) => {
          tr.classList.remove("cambiada");
          const id = $("input[name=alumno_id]", tr).value;
          const valor = $("input.calif", tr).value.trim();
          if (!conError.has(id)) $("td:last-child", tr).innerHTML = valor
            ? '<span class="small text-success"><i class="bi bi-check2 me-1"></i>Guardada (aún no visible al alumno)</span>'
            : '<span class="small text-body-secondary">Sin capturar</span>';
        });
        (datos.errores || []).forEach((er) => {
          const input = $(`input[name="valor_${er.alumno_id}"]`, form);
          if (input) { input.classList.add("is-invalid"); const fb = input.parentElement.querySelector(".invalid-feedback"); if (fb) fb.textContent = er.error; }
          avisar(`${er.nombre}: ${er.error}`, "error");
        });
        cambios = (datos.errores || []).length > 0;
        avisar(`Se guardaron ${datos.guardadas} calificaciones.`, "success");
        btn.classList.remove("btn-acento"); btn.classList.add("btn-primary");
      } catch (err) {
        avisar(navigator.onLine ? err.message : "Sin conexión: tus cambios siguen en pantalla, vuelve a guardar cuando regrese el internet.", "error");
      } finally {
        btn.disabled = false;
        btn.innerHTML = texto;
      }
    });
  }

  /* ---------- 11. Saludo según la hora ---------- */
  function iniciarSaludo() {
    const s = $("#saludo");
    if (!s) return;
    const h = new Date().getHours();
    s.textContent = h < 12 ? "Buenos días" : h < 19 ? "Buenas tardes" : "Buenas noches";
  }

  /* ---------- 12. Ayudas emergentes (tooltips) ---------- */
  function iniciarTooltips() {
    $$('[data-bs-toggle="tooltip"]').forEach((el) => new bootstrap.Tooltip(el));
  }

  /* ---------- 13. Tablas apilables en teléfonos ----------
   * Copia el texto de cada encabezado a sus celdas (data-label). En pantallas chicas el CSS
   * convierte cada renglón en una tarjeta: "Encabezado ...... valor". */
  function iniciarTablasApilables(raiz = document) {
    $$(".tabla-scroll > table", raiz).forEach((tabla) => {
      const titulos = $$("thead th", tabla).map((th) => th.textContent.trim().replace(/\s+/g, " "));
      // el horario semanal no se apila: en el teléfono se desliza de lado como cuadrícula
      if (titulos.length < 3 || tabla.classList.contains("horario")) return;
      tabla.classList.add("apilable");
      $$("tbody tr", tabla).forEach((tr) => {
        let col = 0;
        $$(":scope > td", tr).forEach((td) => {
          if (td.colSpan > 1) td.classList.add("celda-completa");
          else if (titulos[col] && titulos[col] !== "#") td.dataset.label = titulos[col];
          col += td.colSpan || 1;
        });
      });
    });
  }
  window.iniciarTablasApilables = iniciarTablasApilables;

  document.addEventListener("DOMContentLoaded", () => {
    iniciarTema();
    mostrarMensajesDjango();
    iniciarValidacion();
    iniciarEnvio();
    iniciarVerContrasena();
    iniciarMostrarSegun();
    iniciarFiltros();
    iniciarConfirmaciones();
    iniciarAutoRefresco();
    iniciarCaptura();
    iniciarSaludo();
    iniciarTooltips();
    iniciarTablasApilables();
  });
})();
