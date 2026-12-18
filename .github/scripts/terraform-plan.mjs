import { spawnSync } from "node:child_process";

// Los logs de Actions son públicos. No reenviar stdout, stderr ni excepciones.
function fail(message) {
  console.error("::error::" + message);
  process.exit(1);
}

function run(program, args, capture = false, captureErrors = false) {
  return spawnSync(program, args, {
    encoding: "utf8",
    stdio: ["ignore", capture ? "pipe" : "ignore", captureErrors ? "pipe" : "ignore"],
    maxBuffer: 32 * 1024 * 1024,
  });
}

const account = /^arn:aws:iam::([0-9]{12}):role\/amadis-github-actions-oidc-probe$/.exec(process.env.PLAN_ROLE_ARN)?.[1];
if (!account) fail("Revisa AWS_OIDC_PROBE_ROLE_ARN.");
if (!process.env.TF_VAR_budget_email?.trim()) fail("Falta TF_VAR_BUDGET_EMAIL.");

const identity = run("aws", ["sts", "get-caller-identity", "--query", "Arn", "--output", "text"], true);
const session = "amadis-plan-" + process.env.GITHUB_RUN_ID + "-" + process.env.GITHUB_RUN_ATTEMPT;
const expected = "arn:aws:sts::" + account + ":assumed-role/amadis-github-actions-oidc-probe/" + session;
if (identity.status !== 0 || identity.stdout.trim() !== expected) fail("Identidad AWS inesperada.");
console.log("Identidad OIDC verificada.");

// Reproducir la convención del bucket de infra/github_plan.tf sin publicar la cuenta.
const bucket = "amadis-tfstate-" + account + "-eu-south-2";
const init = run("terraform", [
  "-chdir=infra", "init", "-input=false", "-lockfile=readonly",
  "-backend-config=bucket=" + bucket, '-backend-config=allowed_account_ids=["' + account + '"]',
]);
if (init.status !== 0) fail("Falló terraform init. Revisa el backend y los proveedores.");
console.log("Terraform inicializado.");

// CI-004.4.1: clasificar el diagnóstico en memoria. Solo se publican etiquetas fijas.
function category(text) {
  if (/inconsistent lock|checksum|dependency lock/i.test(text)) return "Bloqueo de versiones o checksum";
  if (/failed to load plugin schemas|provider schema|plugin did not respond/i.test(text)) return "Esquema o arranque del proveedor";
  if (/missing required provider|provider requirements|provider configuration not present/i.test(text)) return "Proveedor ausente o sin configurar";
  if (/module not installed|module source has changed/i.test(text)) return "Módulo sin inicializar";
  if (/backend initialization|backend configuration/i.test(text)) return "Inicialización del backend";
  if (/unsupported (argument|block)|missing required argument/i.test(text)) return "Argumento o bloque incompatible";
  if (/unsupported attribute|undeclared|invalid reference/i.test(text)) return "Referencia o atributo inválido";
  if (/invalid (expression|character)|unclosed|unterminated|unexpected token/i.test(text)) return "Sintaxis HCL";
  if (/invalid (value|function argument)|incorrect attribute value type/i.test(text)) return "Valor o tipo inválido";
  if (/permission denied|access denied/i.test(text)) return "Acceso denegado";
  return "Sin clasificar";
}

// Evitar rutas privadas, texto libre e inyección de comandos en GitHub Actions.
const publicFiles = new Set([
  "github_oidc.tf", "github_plan.tf", "main.tf", "outputs.tf", "variables.tf", "versions.tf",
]);
function location(range) {
  if (typeof range?.filename !== "string") return "";
  const file = range.filename.replace(/^(?:\.\/|infra\/)/, "");
  if (!publicFiles.has(file)) return "";
  const line = range.start?.line;
  return " — infra/" + file + (Number.isSafeInteger(line) && line > 0 && line <= 100000 ? ":" + line : "");
}

const validation = run("terraform", ["-chdir=infra", "validate", "-json"], true, true);
if (validation.error?.code === "ENOBUFS") fail("Validate superó el límite de salida.");
if (validation.error) fail("No se pudo iniciar terraform validate.");
if (validation.signal) fail("El sistema interrumpió terraform validate.");

let report;
try {
  report = JSON.parse(validation.stdout);
} catch {
  // Terraform puede fallar antes de producir JSON. Nunca imprimir la salida original.
  fail("Validate sin JSON válido. Categoría: " + category(validation.stderr || validation.stdout || ""));
}
if (validation.status !== 0 || report?.valid !== true) {
  const errors = Array.isArray(report?.diagnostics)
    ? report.diagnostics.filter(d => d?.severity === "error")
    : [];
  for (const diagnostic of errors.slice(0, 5)) {
    const summary = typeof diagnostic.summary === "string" ? diagnostic.summary : "";
    console.error("::error::Validate — " + category(summary) + location(diagnostic.range));
  }
  if (!errors.length) fail("Validate sin diagnóstico estructurado. Categoría: " + category(validation.stderr || ""));
  fail("Falló terraform validate. Errores: " + errors.length + " (se muestran hasta 5).");
}
console.log("Configuración válida.");

// Solo el workflow de publicación guarda el plan. CI conserva la consulta sin archivo.
const plan = run("terraform", [
  "-chdir=infra", "plan", "-input=false", "-lock-timeout=60s", "-detailed-exitcode", "-json",
  ...(process.argv[2] === "--save-private-plan" ? ["-out=terraform.tfplan"] : []),
], true);
if (![0, 2].includes(plan.status)) fail("Falló terraform plan. Revisa permisos, variables y bloqueo.");

let counts;
try {
  for (const line of plan.stdout.split("\n")) {
    if (!line.trim()) continue;
    const event = JSON.parse(line);
    if (event.type !== "change_summary" || event.changes?.operation !== "plan") continue;
    counts = ["add", "change", "remove"].map(key => event.changes[key]);
  }
} catch {
  fail("Respuesta de Terraform ilegible.");
}
// Lista cerrada de valores permitidos, incluso si un diagnóstico contiene secretos.
if (!counts?.every(n => Number.isSafeInteger(n) && n >= 0)) fail("Resumen de Terraform inválido.");
console.log(plan.status === 2 ? "Plan con diferencias." : "Plan sin cambios.");
console.log("Crear: %d | Modificar: %d | Eliminar: %d", ...counts);
