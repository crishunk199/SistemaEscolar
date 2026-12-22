"""
Recorta Bootstrap Icons a solo los íconos que usa el sistema.

La fuente completa trae más de 2 000 íconos (134 KB) y su CSS otros 2 000 estilos;
el sistema usa alrededor de cien. Este programa:
  1. busca "bi-nombre" en las plantillas, el Python y el JavaScript;
  2. escribe scss/_iconos.scss solo con esos íconos;
  3. guarda una fuente recortada en servidor/core/static/core/fonts/iconos.woff2.

Cuándo correrlo: al usar un ícono nuevo (la prueba test_iconos_usados_existen avisa si falta).
    cd frontend
    pip install fonttools brotli      (solo una vez, en la PC de desarrollo)
    python iconos.py
    npm run css
"""
import json
import re
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
ICONOS = AQUI / "node_modules" / "bootstrap-icons" / "font"
DONDE_BUSCAR = [
    (RAIZ / "servidor", ("*.html", "*.py")),
    (AQUI / "js", ("*.js",)),
    (AQUI / "scss", ("*.scss",)),
]
SALIDA_SCSS = AQUI / "scss" / "_iconos.scss"
SALIDA_FUENTE = RAIZ / "servidor" / "core" / "static" / "core" / "fonts" / "iconos.woff2"
IGNORAR = {"staticfiles", "static", "migrations", "__pycache__"}


def iconos_usados(mapa):
    usados = set()
    for carpeta, patrones in DONDE_BUSCAR:
        for patron in patrones:
            for archivo in carpeta.rglob(patron):
                if IGNORAR & set(archivo.relative_to(carpeta).parts) or archivo == SALIDA_SCSS:
                    continue
                for nombre in re.findall(r"\bbi-([a-z0-9-]+)", archivo.read_text(encoding="utf-8", errors="ignore")):
                    if nombre in mapa:
                        usados.add(nombre)
    return sorted(usados)


def main():
    mapa = json.loads((ICONOS / "bootstrap-icons.json").read_text())
    usados = iconos_usados(mapa)
    if not usados:
        sys.exit("No encontré íconos; ¿se corre desde la carpeta frontend?")

    lineas = [
        "// ARCHIVO GENERADO por frontend/iconos.py: no editar a mano.",
        f"// {len(usados)} íconos de Bootstrap Icons (MIT) que usa el sistema.",
        "@font-face {",
        "  font-display: block;",
        '  font-family: "bootstrap-icons";',
        '  src: url("../fonts/iconos.woff2") format("woff2");',
        "}",
        '.bi::before, [class^="bi-"]::before, [class*=" bi-"]::before {',
        "  display: inline-block; font-family: \"bootstrap-icons\" !important; font-style: normal;",
        "  font-weight: normal !important; font-variant: normal; text-transform: none; line-height: 1;",
        "  vertical-align: -.125em; -webkit-font-smoothing: antialiased; -moz-osx-font-smoothing: grayscale;",
        "}",
    ]
    lineas += [f'.bi-{n}::before {{ content: "\\{mapa[n]:x}"; }}' for n in usados]
    SALIDA_SCSS.write_text("\n".join(lineas) + "\n", encoding="utf-8")

    from fontTools import subset  # pip install fonttools brotli

    opciones = subset.Options()
    opciones.flavor = "woff2"
    opciones.layout_features = []
    opciones.name_IDs = [0, 1, 2, 13, 14]  # conserva copyright y licencia
    fuente = subset.load_font(str(ICONOS / "fonts" / "bootstrap-icons.woff2"), opciones)
    recortador = subset.Subsetter(opciones)
    recortador.populate(unicodes=[mapa[n] for n in usados])
    recortador.subset(fuente)
    SALIDA_FUENTE.parent.mkdir(parents=True, exist_ok=True)
    subset.save_font(fuente, str(SALIDA_FUENTE), opciones)
    print(f"{len(usados)} íconos -> {SALIDA_SCSS.name} y {SALIDA_FUENTE.name} ({SALIDA_FUENTE.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
