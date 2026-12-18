import { lstatSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

// Ejecutar desde frontend/. Los fallos no imprimen rutas ni contenido del paquete.
function fail(reason) {
  console.error("Validación de dist fallida. " + reason);
  process.exit(1);
}

function validate() {
  const root = "dist";
  if (!lstatSync(root).isDirectory()) fail("Directorio inválido.");
  const files = new Set();

  // Lista cerrada para la salida actual de Vite. Rechaza enlaces, mapas y archivos ocultos.
  function inspect(dir = "") {
    for (const entry of readdirSync(join(root, dir), { withFileTypes: true })) {
      const file = dir + entry.name;
      if (file === "assets" && entry.isDirectory()) {
        inspect("assets/");
        continue;
      }
      if (!entry.isFile() || (file !== "index.html" && !/^assets\/[\w][\w.-]*-[\w-]{8}\.(js|css|png)$/.test(file))) {
        fail("Archivo o directorio no permitido.");
      }
      const data = readFileSync(join(root, file));
      if (!data.length) fail("Archivo vacío.");
      // Detección complementaria de credenciales reconocibles, incluso en datos binarios.
      const sensitive = /(?:AKIA|ASIA)[A-Z0-9]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|github_pat_[\w]{20,}|gh[pousr]_[\w]{20,}|aws_secret_access_key\s*[:=]|arn:aws:iam::\d{12}:|[?&]X-Amz-Signature=[a-f0-9]{64}/i;
      if (sensitive.test(data.toString("latin1"))) fail("Posible credencial o identificador privado.");
      files.add(file);
    }
  }

  inspect();
  if (!files.has("index.html")) fail("Falta index.html.");
  const html = readFileSync(join(root, "index.html"), "utf8");
  if (!html.includes('id="root"')) fail("Falta el contenedor React.");
  const types = new Set();
  for (const [, ref] of html.matchAll(/\b(?:src|href)=["']([^"']*)["']/gi)) {
    const file = ref.replace(/^\.?\//, "");
    if (!files.has(file)) fail("Referencia externa o recurso ausente.");
    types.add(file.split(".").pop());
  }
  if (!["js", "css", "png"].every(type => types.has(type))) fail("Falta el script, el estilo o el icono.");
  console.log("Frontend validado. Archivos comprobados: %d", files.size);
}

try {
  validate();
} catch {
  fail("No se pudo leer la salida de compilación.");
}
