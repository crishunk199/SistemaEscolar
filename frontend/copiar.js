// Copia el JavaScript de Bootstrap, el nuestro y las fuentes de iconos a la carpeta static de Django.
const fs = require("fs");
const path = require("path");
const destino = path.join(__dirname, "..", "servidor", "core", "static", "core");
const copias = [
  ["node_modules/bootstrap/dist/js/bootstrap.bundle.min.js", "js/bootstrap.bundle.min.js"],
  ["js/app.js", "js/app.js"],
  ["node_modules/bootstrap-icons/font/fonts/bootstrap-icons.woff2", "fonts/bootstrap-icons.woff2"],
  ["node_modules/bootstrap-icons/font/fonts/bootstrap-icons.woff", "fonts/bootstrap-icons.woff"],
  ...["montserrat", "nunito-sans"].flatMap((f) => ["latin", "latin-ext"].map((sub) => [
    `node_modules/@fontsource-variable/${f}/files/${f}-${sub}-wght-normal.woff2`, `fonts/${f}-${sub}-wght-normal.woff2`])),
];
for (const [de, a] of copias) {
  const final = path.join(destino, a);
  fs.mkdirSync(path.dirname(final), { recursive: true });
  if (a.endsWith(".js")) {
    // sin el comentario del mapa de depuración (.map), que no se publica y rompería collectstatic
    const js = fs.readFileSync(path.join(__dirname, de), "utf8").replace(/\n\/\/# sourceMappingURL=.*\s*$/, "\n");
    fs.writeFileSync(final, js);
  } else {
    fs.copyFileSync(path.join(__dirname, de), final);
  }
  console.log("copiado", a);
}
